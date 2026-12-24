import sqlite3
from contextlib import closing

from flask import Blueprint, current_app

from . import banco

rotas = Blueprint("rotas", __name__)


@rotas.get("/saude/")
def saude():
    try:
        with closing(banco.conectar(current_app.config["TERMINAL_BANCO"])) as conexao:
            # Lê uma tabela: abrir a conexão não prova que o banco está inteiro.
            conexao.execute("SELECT chave FROM configuracao LIMIT 1").fetchone()
    except (sqlite3.Error, OSError):
        return {"situacao": "erro"}, 503
    return {"situacao": "ok"}
