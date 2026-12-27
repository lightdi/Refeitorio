import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from flask import (
    Blueprint, abort, current_app, jsonify, redirect, render_template, request, send_file,
    url_for,
)
from werkzeug.exceptions import HTTPException

from . import banco, excecoes, fotos, rede, relogio, services

rotas = Blueprint("rotas", __name__)

SITUACOES = {
    excecoes.PedidoInvalido: 400,
    excecoes.AlunoDesconhecido: 404,
    excecoes.TurmaDesconhecida: 404,
    excecoes.SemRegistroHoje: 409,
    excecoes.DataNaoConfirmada: 409,
    excecoes.DataJaConfirmada: 409,
    excecoes.DataNaoPodeSerConfirmada: 409,
    excecoes.DataForaDosLimites: 409,
    excecoes.VoltaPrecisaConfirmar: 409,
    excecoes.ParadaPrecisaConfirmar: 409,
    excecoes.AparelhoNaoReconhecido: 503,
    excecoes.AjusteFalhou: 503,
}

# A tela só carrega e só chama o próprio terminal.
POLITICA_DE_CONTEUDO = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'"
)
# no-store: ao religar, o navegador não pode reabrir a tela guardada e pular a data.
CABECALHOS_DA_TELA = {
    "Content-Security-Policy": POLITICA_DE_CONTEUDO,
    "Cache-Control": "no-store",
}
# O nome da foto muda com o conteúdo: a guardada no navegador nunca fica velha.
CACHE_DA_FOTO = 365 * 24 * 60 * 60  # segundos


def agora():
    return datetime.now(services.FORTALEZA)


@rotas.get("/")
def tela_do_aluno():
    if not _data_confirmada():
        return redirect(url_for("rotas.tela_da_data"))
    # A tela repete este pedido (HEAD) para saber se o dia virou no relógio do
    # terminal e se chegaram dados novos.
    instante = agora()
    return render_template("tela.html"), CABECALHOS_DA_TELA | {
        "X-Hoje": instante.date().isoformat(),
        # O relógio da tela anda a partir desta hora, e não da do navegador.
        "X-Agora": instante.isoformat(),
    } | _cabecalhos_dos_dados()


def _cabecalhos_dos_dados():
    """Sem eles, a tela sabe que o banco falhou e não recarrega nada."""
    try:
        situacao = services.situacao_dos_dados(_caminho())
    except (sqlite3.Error, OSError):
        return {}
    versao, tem_alunos, sincronizacao, tentativa = situacao
    return {
        "X-Dados": versao,
        "X-Tem-Alunos": str(tem_alunos),
        "X-Atualizado-Em": sincronizacao.isoformat() if sincronizacao else "",
        "X-Ultima-Tentativa": tentativa,
    }


@rotas.get("/fotos/<nome>")
def foto(nome):
    # Absoluto: o Flask leria o relativo a partir da pasta do pacote.
    arquivo = Path(current_app.config["TERMINAL_FOTOS"]).absolute() / nome
    # A rotina não cria links: um deles aqui levaria para fora da pasta.
    if not fotos.NOME.fullmatch(nome) or arquivo.is_symlink():
        abort(404)
    try:
        resposta = send_file(arquivo, mimetype="image/jpeg", max_age=CACHE_DA_FOTO)
    except OSError:
        abort(404)
    resposta.headers["X-Content-Type-Options"] = "nosniff"
    return resposta


def _data_confirmada():
    """Consulta o banco só até a data ser confirmada nesta ligada do aparelho.

    Serve só para escolher a tela: quem impede o registro confere sempre no banco.
    """
    boot_id = relogio.ler_boot_id()
    if boot_id is None:
        return False
    if current_app.extensions.get("boot_confirmado") != boot_id:
        try:
            if not relogio.esta_confirmado(_caminho()):
                return False
        except (sqlite3.Error, OSError):
            # A tela da data avisa da falha e tenta de novo sozinha.
            return False
        current_app.extensions["boot_confirmado"] = boot_id
    return True


@rotas.get("/relogio")
def tela_da_data():
    return render_template("relogio.html"), CABECALHOS_DA_TELA


@rotas.get("/api/relogio")
def ver_relogio():
    return relogio.situacao(_caminho(), agora()) | {"procurando": _tem_servidor()}


def _tem_servidor():
    """Se a rotina de sincronização pode achar a hora certa sozinha.

    Confere uma vez só: ler os certificados do sistema é lento.
    """
    if "tem_servidor" not in current_app.extensions:
        try:
            rede.Servidor(
                current_app.config["TERMINAL_SERVIDOR_URL"],
                current_app.config["TERMINAL_TOKEN"],
            )
            tem = True
        except rede.ConfiguracaoInvalida:
            tem = False
        current_app.extensions["tem_servidor"] = tem
    return current_app.extensions["tem_servidor"]


@rotas.post("/api/relogio/confirmar")
def confirmar_relogio():
    relogio.confirmar(_caminho(), agora(), _ler_confirmacao("confirmar_parada"))
    return ver_relogio()


@rotas.post("/api/relogio/ajustar")
def ajustar_relogio():
    nova = _ler_campo("nova", str)
    confirmacoes = {
        nome: _ler_confirmacao(nome) for nome in ("confirmar_volta", "confirmar_parada")
    }
    comando = current_app.config["TERMINAL_AJUSTAR_RELOGIO"]
    relogio.ajustar(_caminho(), nova, agora(), comando, **confirmacoes)
    return ver_relogio()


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
    relogio.exigir_confirmado(_caminho())
    mudar = services.registrar if vai_comer else services.desfazer
    # A função, e não a hora: ela é lida só depois da trava do banco.
    mudar(_caminho(), matricula, agora)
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
    return {"erro": erro.mensagem} | erro.detalhes, SITUACOES[type(erro)]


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
    # no-store: a foto que falta agora pode chegar logo.
    return {"erro": "Não deu certo. Tente de novo."}, erro.code, {"Cache-Control": "no-store"}


def _caminho():
    return current_app.config["TERMINAL_BANCO"]


def _ler_corpo():
    # silent: JSON quebrado ou corpo de outro tipo vira None, em vez de 415.
    corpo = request.get_json(silent=True)
    if not isinstance(corpo, dict):
        raise excecoes.PedidoInvalido
    return corpo


def _ler_confirmacao(nome):
    """Campo opcional: sem ele, não está confirmado."""
    return nome in _ler_corpo() and _ler_campo(nome, bool)


def _ler_campo(nome, tipo):
    valor = _ler_corpo().get(nome)
    # Tipo exato, porque em Python True também é int.
    if type(valor) is not tipo:
        raise excecoes.PedidoInvalido
    return valor
