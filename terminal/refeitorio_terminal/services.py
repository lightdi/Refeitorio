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
# Em segundos ligados: com mais que isto entre dois toques, já é o almoço de outro dia.
MESMO_ALMOCO = 12 * 60 * 60
# Gravada pela rotina de sincronização: "ok" ou "falhou".
CHAVE_TENTATIVA = "ultima_tentativa"


def situacao_dos_dados(caminho):
    """A versão, vazia antes da primeira sincronização, 1 se há algum aluno, ou 0, a
    hora da última sincronização, ou None se não houver uma hora válida, e o resultado
    da última tentativa, "ok", "falhou" ou vazio.
    """
    with _ler(caminho) as conexao:
        versao, tem_alunos, sincronizacao, tentativa = conexao.execute(
            "SELECT COALESCE((SELECT valor FROM configuracao WHERE chave = ?), ''), "
            "EXISTS (SELECT 1 FROM aluno), "
            "(SELECT valor FROM configuracao WHERE chave = ?), "
            "(SELECT valor FROM configuracao WHERE chave = ?)",
            (CHAVE_VERSAO, relogio.CHAVE_SINCRONIZACAO, CHAVE_TENTATIVA),
        ).fetchone()
    if tentativa not in ("ok", "falhou"):
        tentativa = ""
    return versao, tem_alunos, relogio.ler_instante(sincronizacao), tentativa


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
    _mudar_registro(caminho, matricula, agora, vai_comer=True)


def desfazer(caminho, matricula, agora):
    """Volta o aluno a pendente, sem apagar: o registro pode já ter sido enviado.

    `agora` é uma função.
    """
    _mudar_registro(caminho, matricula, agora, vai_comer=False)


def _mudar_registro(caminho, matricula, agora, vai_comer):
    with _gravar(caminho) as conexao:
        novo = _ler_momento(agora) | {
            "id": str(uuid.uuid4()),
            "matricula": matricula,
            "turma_id": _obter_turma_do_aluno(conexao, matricula),
            "refeicao": REFEICAO,
            "tipo": TIPO,
            "vai_comer": int(vai_comer),
        }
        antigo = conexao.execute(
            "SELECT id, registrado_em, boot_id, segundos_ligado FROM registro "
            "WHERE data = :data AND refeicao = :refeicao AND tipo = :tipo "
            "AND matricula = :matricula",
            novo,
        ).fetchone()
        if antigo:
            _substituir(conexao, novo, *antigo)
        elif not vai_comer:
            raise SemRegistroHoje
        else:
            _inserir(conexao, novo)


def _substituir(conexao, novo, id_antigo, registrado_em, boot_id, segundos_ligado):
    """Muda a mesma linha, ou a troca por outra se ela pode ser de outro dia."""
    novo["registrado_em"] = relogio.nao_voltar(
        relogio.ler_instante(novo["registrado_em"]), relogio.ler_instante(registrado_em)
    ).isoformat()
    desta_ligada = (
        boot_id is not None and boot_id == novo["boot_id"] and segundos_ligado is not None
    )
    if desta_ligada and novo["segundos_ligado"] - segundos_ligado < MESMO_ALMOCO:
        conexao.execute(
            "UPDATE registro SET vai_comer = :vai_comer, registrado_em = :registrado_em, "
            "enviado = 0, boot_id = :boot_id, segundos_ligado = :segundos_ligado "
            "WHERE id = :id",
            novo | {"id": id_antigo},
        )
        return
    # Com o relógio errado, o antigo pode ser de ontem, e o servidor recusaria o `id`
    # dele em outro dia. O desta ligada ainda volta ao dia certo pela correção.
    if desta_ligada:
        relogio.separar(conexao, [id_antigo])
    conexao.execute("DELETE FROM registro WHERE id = ?", (id_antigo,))
    _inserir(conexao, novo)


def _inserir(conexao, novo):
    conexao.execute(
        "INSERT INTO registro (id, matricula, turma_id, data, refeicao, tipo, "
        "vai_comer, registrado_em, enviado, boot_id, segundos_ligado) "
        "VALUES (:id, :matricula, :turma_id, :data, :refeicao, :tipo, "
        ":vai_comer, :registrado_em, 0, :boot_id, :segundos_ligado)",
        novo,
    )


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
