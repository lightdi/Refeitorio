"""Regras do terminal. Toda função recebe o caminho do banco local."""

import json
import unicodedata
import uuid
from contextlib import closing, contextmanager
from zoneinfo import ZoneInfo

from . import banco, relogio
from .excecoes import AlunoDesconhecido, SemRegistroHoje, TurmaDesconhecida
from .pacote import CHAVE_VERSAO

FORTALEZA = ZoneInfo("America/Fortaleza")
# A tela só usa a presença no almoço por enquanto.
REFEICAO = "almoco"
TIPO = "presenca"
CHAVE_ESCOLHA = "ultima_turma"


def situacao_dos_dados(caminho):
    """A versão, vazia antes da primeira sincronização, e 1 se há algum aluno, ou 0."""
    with _ler(caminho) as conexao:
        return conexao.execute(
            "SELECT COALESCE((SELECT valor FROM configuracao WHERE chave = ?), ''), "
            "EXISTS (SELECT 1 FROM aluno)",
            (CHAVE_VERSAO,),
        ).fetchone()


def listar_turmas(caminho):
    """Cursos por id, cada um com as suas turmas na ordem do cadastro."""
    with _ler(caminho) as conexao:
        linhas = conexao.execute(
            "SELECT curso.id, curso.nome, turma.id, turma.nome "
            "FROM curso LEFT JOIN turma ON turma.curso_id = curso.id "
            "ORDER BY curso.id, turma.ordem, turma.id"
        ).fetchall()
    cursos = {}
    for curso_id, nome_curso, turma_id, nome_turma in linhas:
        curso = cursos.setdefault(
            curso_id, {"id": curso_id, "nome": nome_curso, "turmas": []}
        )
        if turma_id is not None:
            curso["turmas"].append({"id": turma_id, "nome": nome_turma})
    return list(cursos.values())


def listar_alunos(caminho, turma_id, agora):
    """Pendentes primeiro, depois quem registrou, cada grupo em ordem alfabética."""
    with _ler(caminho) as conexao:
        _conferir_turma(conexao, turma_id)
        linhas = conexao.execute(
            "SELECT aluno.matricula, aluno.nome, COALESCE(registro.vai_comer, 0) "
            "FROM aluno LEFT JOIN registro ON registro.matricula = aluno.matricula "
            "AND registro.data = ? AND registro.refeicao = ? AND registro.tipo = ? "
            "WHERE aluno.turma_id = ?",
            (_data(agora), REFEICAO, TIPO, turma_id),
        ).fetchall()
    alunos = [
        {
            "matricula": matricula,
            "final": matricula[-4:],
            "nome": nome,
            "registrado": bool(vai_comer),
        }
        for matricula, nome, vai_comer in linhas
    ]
    return sorted(
        alunos,
        key=lambda aluno: (
            aluno["registrado"], _ordem_alfabetica(aluno["nome"]), aluno["matricula"]
        ),
    )


def registrar(caminho, matricula, agora):
    """Quando retorna, o registro já está no disco. `agora` é uma função."""
    with _gravar(caminho) as conexao:
        momento = _ler_momento(agora)
        turma_id = _obter_turma_do_aluno(conexao, matricula)
        conexao.execute(
            "INSERT INTO registro (id, matricula, turma_id, data, refeicao, tipo, "
            "vai_comer, registrado_em, enviado, boot_id, segundos_ligado) "
            "VALUES (:id, :matricula, :turma_id, :data, :refeicao, :tipo, "
            "1, :registrado_em, 0, :boot_id, :segundos_ligado) "
            "ON CONFLICT (data, refeicao, tipo, matricula) DO UPDATE SET "
            "vai_comer = 1, registrado_em = excluded.registrado_em, enviado = 0, "
            "boot_id = excluded.boot_id, segundos_ligado = excluded.segundos_ligado",
            momento | {
                "id": str(uuid.uuid4()), "matricula": matricula, "turma_id": turma_id,
                "refeicao": REFEICAO, "tipo": TIPO,
            },
        )


def desfazer(caminho, matricula, agora):
    """Volta o aluno a pendente, no mesmo registro: ele pode já ter sido enviado.

    `agora` é uma função.
    """
    with _gravar(caminho) as conexao:
        momento = _ler_momento(agora)
        _obter_turma_do_aluno(conexao, matricula)
        mudanca = conexao.execute(
            "UPDATE registro SET vai_comer = 0, registrado_em = :registrado_em, "
            "enviado = 0, boot_id = :boot_id, segundos_ligado = :segundos_ligado "
            "WHERE data = :data AND refeicao = :refeicao AND tipo = :tipo "
            "AND matricula = :matricula",
            momento | {"refeicao": REFEICAO, "tipo": TIPO, "matricula": matricula},
        )
        if mudanca.rowcount == 0:
            raise SemRegistroHoje


def cardapio_do_dia(caminho, agora):
    with _ler(caminho) as conexao:
        linha = conexao.execute(
            "SELECT itens, foto FROM cardapio WHERE data = ? AND refeicao = ?",
            (_data(agora), REFEICAO),
        ).fetchone()
    if linha is None:
        return None
    itens, foto = linha
    return {"itens": json.loads(itens), "foto": foto}


def ultima_escolha(caminho):
    """A turma guardada ou, se ela não existe mais, a primeira da lista."""
    with _ler(caminho) as conexao:
        linha = conexao.execute(
            "SELECT turma.id FROM turma JOIN configuracao "
            "ON turma.id = CAST(configuracao.valor AS INTEGER) "
            "WHERE configuracao.chave = ?",
            (CHAVE_ESCOLHA,),
        ).fetchone() or conexao.execute(
            "SELECT id FROM turma ORDER BY curso_id, ordem, id LIMIT 1"
        ).fetchone()
    return linha[0] if linha else None


def guardar_escolha(caminho, turma_id):
    with _gravar(caminho) as conexao:
        _conferir_turma(conexao, turma_id)
        conexao.execute(
            "INSERT INTO configuracao (chave, valor) VALUES (?, ?) "
            "ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
            (CHAVE_ESCOLHA, str(turma_id)),
        )


@contextmanager
def _transacao(caminho, inicio):
    """Confirma ao sair do bloco; com qualquer erro, desfaz tudo."""
    with closing(banco.conectar(caminho)) as conexao, conexao:
        conexao.execute(inicio)
        yield conexao


def _ler(caminho):
    # Todas as consultas do bloco veem o mesmo momento do banco.
    return _transacao(caminho, "BEGIN")


def _gravar(caminho):
    # Trava a escrita antes de ler, para nada mudar entre a leitura e a gravação.
    return _transacao(caminho, "BEGIN IMMEDIATE")


def _conferir_turma(conexao, turma_id):
    try:
        linha = conexao.execute(
            "SELECT 1 FROM turma WHERE id = ?", (turma_id,)
        ).fetchone()
    except OverflowError:  # número que não cabe no SQLite
        linha = None
    if linha is None:
        raise TurmaDesconhecida


def _obter_turma_do_aluno(conexao, matricula):
    linha = conexao.execute(
        "SELECT turma_id FROM aluno WHERE matricula = ?", (matricula,)
    ).fetchone()
    if linha is None:
        raise AlunoDesconhecido
    return linha[0]


def _data(agora):
    return agora.astimezone(FORTALEZA).date().isoformat()


def _ler_momento(agora):
    """Só dentro de `_gravar`: assim a última mudança tem sempre a maior hora."""
    instante = agora()
    return {
        "data": _data(instante),
        "registrado_em": instante.astimezone(FORTALEZA).isoformat(),
        "boot_id": relogio.ler_boot_id(),
        "segundos_ligado": relogio.ler_tempo_ligado(),
    }


def _ordem_alfabetica(nome):
    """Compara sem acento nem maiúscula; o acento só desempata."""
    separado = unicodedata.normalize("NFD", nome.casefold())
    sem_acento = "".join(
        letra for letra in separado if not unicodedata.combining(letra)
    )
    return sem_acento, separado
