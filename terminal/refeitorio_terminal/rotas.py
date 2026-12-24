import sqlite3
from contextlib import closing
from datetime import datetime

from flask import Blueprint, current_app, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from . import banco, excecoes, services

rotas = Blueprint("rotas", __name__)

SITUACOES = {
    excecoes.PedidoInvalido: 400,
    excecoes.AlunoDesconhecido: 404,
    excecoes.TurmaDesconhecida: 404,
    excecoes.SemRegistroHoje: 409,
}

# A tela só carrega e só chama o próprio terminal.
POLITICA_DE_CONTEUDO = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'"
)


def agora():
    return datetime.now(services.FORTALEZA)


@rotas.get("/")
def tela_do_aluno():
    # A tela repete este pedido (HEAD) para saber se o dia virou no relógio do
    # terminal. Por isso ele não consulta o banco.
    return render_template("tela.html"), {
        "Content-Security-Policy": POLITICA_DE_CONTEUDO,
        "X-Hoje": agora().date().isoformat(),
    }


@rotas.get("/saude/")
def saude():
    try:
        with closing(banco.conectar(_caminho())) as conexao:
            # Lê uma tabela: abrir a conexão não prova que o banco está inteiro.
            conexao.execute("SELECT chave FROM configuracao LIMIT 1").fetchone()
    except (sqlite3.Error, OSError):
        return {"situacao": "erro"}, 503
    return {"situacao": "ok"}


@rotas.get("/api/turmas")
def listar_turmas():
    return jsonify(services.listar_turmas(_caminho()))


@rotas.get("/api/turmas/<int:turma_id>/alunos")
def listar_alunos(turma_id):
    return jsonify(services.listar_alunos(_caminho(), turma_id, agora()))


@rotas.post("/api/registros")
def mudar_registro():
    matricula = _ler_campo("matricula", str)
    vai_comer = _ler_campo("vai_comer", bool)
    mudar = services.registrar if vai_comer else services.desfazer
    mudar(_caminho(), matricula, agora())
    return {"matricula": matricula, "registrado": vai_comer}


@rotas.get("/api/cardapio")
def cardapio():
    return jsonify(services.cardapio_do_dia(_caminho(), agora()))


@rotas.get("/api/escolha")
def ultima_escolha():
    return {"turma_id": services.ultima_escolha(_caminho())}


@rotas.put("/api/escolha")
def guardar_escolha():
    turma_id = _ler_campo("turma_id", int)
    services.guardar_escolha(_caminho(), turma_id)
    return {"turma_id": turma_id}


@rotas.errorhandler(excecoes.ErroDeRegra)
def responder_erro_de_regra(erro):
    return {"erro": erro.mensagem}, SITUACOES[type(erro)]


@rotas.errorhandler(sqlite3.Error)
@rotas.errorhandler(OSError)
def responder_falha_no_banco(erro):
    # Só o tipo: a mensagem do SQLite pode trazer o conteúdo de uma coluna.
    current_app.logger.error(
        "Falha no banco local: %s",
        getattr(erro, "sqlite_errorname", type(erro).__name__),
    )
    return {"erro": "O sistema falhou agora. Tente de novo."}, 503


@rotas.app_errorhandler(HTTPException)
def responder_erro_http(erro):
    """Endereço que não existe e falha inesperada também respondem em JSON."""
    return {"erro": "Não deu certo. Tente de novo."}, erro.code


def _caminho():
    return current_app.config["TERMINAL_BANCO"]


def _ler_campo(nome, tipo):
    # silent: JSON quebrado ou corpo de outro tipo vira None, em vez de 415.
    corpo = request.get_json(silent=True)
    valor = corpo.get(nome) if isinstance(corpo, dict) else None
    # Tipo exato, porque em Python True também é int.
    if type(valor) is not tipo:
        raise excecoes.PedidoInvalido
    return valor
