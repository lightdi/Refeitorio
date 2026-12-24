import sqlite3
from contextlib import closing
from pathlib import Path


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
        conexao.execute(
            "CREATE TABLE IF NOT EXISTS configuracao ("
            "chave TEXT NOT NULL PRIMARY KEY, valor TEXT)"
        )
