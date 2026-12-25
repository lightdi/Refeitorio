import logging
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from itertools import count
from pathlib import Path
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Fortaleza")
# O banco fica por último: é a ordem em que `_guardar` renomeia.
SUFIXOS = ("-wal", "-shm", "")
# TOOBIG: o tamanho declarado no esquema estragado passa do limite do SQLite.
CODIGOS_DE_CORRUPCAO = (
    sqlite3.SQLITE_CORRUPT,
    sqlite3.SQLITE_NOTADB,
    sqlite3.SQLITE_TOOBIG,
)
FORMATO_INVALIDO = "unsupported file format"

log = logging.getLogger(__name__)

# Em que ligada do aparelho o registro mudou, e quantos segundos depois de ligar.
# Nulas nos registros de antes do spec 024.
COLUNAS_NOVAS = ("boot_id TEXT", "segundos_ligado REAL")
# Iguais em `registro` e em `registro_incerto`.
CAMPOS_DO_REGISTRO = f"""
        id TEXT NOT NULL PRIMARY KEY,
        matricula TEXT NOT NULL,
        turma_id INTEGER NOT NULL,
        data TEXT NOT NULL,
        refeicao TEXT NOT NULL,
        tipo TEXT NOT NULL,
        vai_comer INTEGER NOT NULL,
        registrado_em TEXT NOT NULL,
        enviado INTEGER NOT NULL DEFAULT 0,
        {", ".join(COLUNAS_NOVAS)}"""

ESTRUTURA = (
    """CREATE TABLE IF NOT EXISTS configuracao (
        chave TEXT NOT NULL PRIMARY KEY,
        valor TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS curso (
        id INTEGER PRIMARY KEY,
        nome TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS turma (
        id INTEGER PRIMARY KEY,
        curso_id INTEGER NOT NULL REFERENCES curso (id),
        nome TEXT NOT NULL,
        ordem INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS aluno (
        matricula TEXT NOT NULL PRIMARY KEY,
        nome TEXT NOT NULL,
        turma_id INTEGER NOT NULL REFERENCES turma (id)
    )""",
    # A tela lista uma turma por vez.
    "CREATE INDEX IF NOT EXISTS aluno_por_turma ON aluno (turma_id)",
    # itens: lista de textos em JSON. foto: só o nome do arquivo.
    """CREATE TABLE IF NOT EXISTS cardapio (
        data TEXT NOT NULL,
        refeicao TEXT NOT NULL,
        foto TEXT,
        itens TEXT NOT NULL,
        PRIMARY KEY (data, refeicao)
    )""",
    # Sem chave estrangeira: a sincronização troca aluno e turma, e o registro fica.
    # A data vem primeiro na chave única para ela servir de índice do dia.
    f"""CREATE TABLE IF NOT EXISTS registro ({CAMPOS_DO_REGISTRO},
        UNIQUE (data, refeicao, tipo, matricula)
    )""",
    # Só os não enviados: o índice fica pequeno. A consulta precisa dizer `enviado = 0`.
    "CREATE INDEX IF NOT EXISTS registro_nao_enviado ON registro (enviado) "
    "WHERE enviado = 0",
    # Feitos com a data adiantada por engano. O mesmo engano pode se repetir, por isso
    # só o id é único.
    f"CREATE TABLE IF NOT EXISTS registro_incerto ({CAMPOS_DO_REGISTRO})",
)


def conectar(caminho):
    """Abre o banco local. Quem chama fecha a conexão."""
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    conexao = sqlite3.connect(caminho)
    try:
        conexao.execute("PRAGMA journal_mode = WAL")
        # FULL grava no disco a cada commit: protege da queda de energia.
        conexao.execute("PRAGMA synchronous = FULL")
        conexao.execute("PRAGMA foreign_keys = ON")
    except BaseException:
        conexao.close()
        raise
    return conexao


def preparar(caminho):
    """Cria as tabelas e as colunas que faltarem, sem mexer nos dados."""
    with closing(conectar(caminho)) as conexao, conexao:
        # Uma transação só: cada commit espera o disco, que é lento no TV Box.
        # Trava antes de conferir as colunas: dois processos podem abrir juntos.
        conexao.execute("BEGIN IMMEDIATE")
        for comando in ESTRUTURA:
            conexao.execute(comando)
        _completar_registro(conexao)


def _completar_registro(conexao):
    """Banco criado antes do spec 024 não tem as colunas novas."""
    existentes = {
        nome for _, nome, *_ in conexao.execute("PRAGMA table_info(registro)")
    }
    for coluna in COLUNAS_NOVAS:
        if coluna.split()[0] not in existentes:
            conexao.execute(f"ALTER TABLE registro ADD COLUMN {coluna}")


def abrir_ou_recuperar(caminho):
    """Prepara o banco. Se estiver corrompido, guarda o arquivo e cria um novo."""
    if os.path.exists(caminho) and _corrompido(caminho):
        guardado = _guardar(caminho)
        log.error(
            "Banco corrompido, guardado como %s. O terminal segue com um banco novo.",
            os.path.basename(guardado),
        )
    preparar(caminho)


def _corrompido(caminho):
    """Só corrupção devolve True. Os outros erros sobem para quem chamou."""
    # Só leitura: ao fechar, uma conexão comum juntaria o -wal ao banco estragado.
    # Com -journal, uma escrita parou no meio, e só com "rw" o SQLite a desfaz.
    modo = "rw" if os.path.exists(f"{caminho}-journal") else "ro"
    endereco = f"{Path(caminho).absolute().as_uri()}?mode={modo}"
    with closing(sqlite3.connect(endereco, uri=True)) as conexao:
        # O resultado pode citar texto estragado, que não é UTF-8.
        conexao.text_factory = bytes
        try:
            return conexao.execute("PRAGMA quick_check(1)").fetchone()[0] != b"ok"
        except UnicodeDecodeError:
            # A mensagem de erro do SQLite citava um esquema que não é UTF-8.
            return True
        except sqlite3.DatabaseError as erro:
            # O byte baixo é o código principal: SQLITE_CORRUPT tem variações.
            codigo = getattr(erro, "sqlite_errorcode", 0) & 0xFF
            if codigo in CODIGOS_DE_CORRUPCAO:
                return True
            # SQLITE_ERROR é genérico: só a mensagem diz que o formato é o problema.
            if codigo == sqlite3.SQLITE_ERROR and str(erro) == FORMATO_INVALIDO:
                return True
            raise


def _guardar(caminho):
    """Renomeia o banco e os auxiliares, sem sobrescrever. Devolve o novo caminho."""
    guardado = _nome_livre(
        f"{caminho}.corrompido-{datetime.now(FUSO):%Y%m%d-%H%M%S}"
    )
    # O banco vai por último: se a energia cair no meio, ele ainda está no lugar
    # e a corrupção é detectada de novo na próxima ligada.
    for sufixo in SUFIXOS:
        if os.path.exists(f"{caminho}{sufixo}"):
            os.rename(f"{caminho}{sufixo}", f"{guardado}{sufixo}")
    return guardado


def _nome_livre(base):
    nome = base
    for numero in count(2):
        if not any(os.path.lexists(f"{nome}{sufixo}") for sufixo in SUFIXOS):
            return nome
        nome = f"{base}-{numero}"
