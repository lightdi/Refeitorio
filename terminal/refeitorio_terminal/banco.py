import sqlite3
from contextlib import closing
from pathlib import Path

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
    """CREATE TABLE IF NOT EXISTS registro (
        id TEXT NOT NULL PRIMARY KEY,
        matricula TEXT NOT NULL,
        turma_id INTEGER NOT NULL,
        data TEXT NOT NULL,
        refeicao TEXT NOT NULL,
        tipo TEXT NOT NULL,
        vai_comer INTEGER NOT NULL,
        registrado_em TEXT NOT NULL,
        enviado INTEGER NOT NULL DEFAULT 0,
        UNIQUE (data, refeicao, tipo, matricula)
    )""",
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
    """Cria as tabelas que faltarem, sem mexer nos dados."""
    with closing(conectar(caminho)) as conexao, conexao:
        # Uma transação só: cada commit espera o disco, que é lento no TV Box.
        conexao.execute("BEGIN")
        for comando in ESTRUTURA:
            conexao.execute(comando)
