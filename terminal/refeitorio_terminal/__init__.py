import os

from flask import Flask

from . import banco
from .rotas import rotas


def criar_app(configuracao=None):
    app = Flask(__name__)
    app.config["TERMINAL_BANCO"] = os.environ.get("TERMINAL_BANCO", "terminal.sqlite3")
    app.config["TERMINAL_PORTA"] = int(os.environ.get("TERMINAL_PORTA", "8000"))
    app.config["TERMINAL_AJUSTAR_RELOGIO"] = os.environ.get(
        "TERMINAL_AJUSTAR_RELOGIO", "sudo -n /usr/local/sbin/ajustar-relogio"
    )
    # Ainda sem uso: a sincronização entra na fase 3, e o backup, depois do piloto.
    app.config["TERMINAL_SERVIDOR_URL"] = os.environ.get("TERMINAL_SERVIDOR_URL", "")
    app.config["TERMINAL_BACKUP_HABILITADO"] = (
        os.environ.get("TERMINAL_BACKUP_HABILITADO", "0") == "1"
    )
    app.config["TERMINAL_BACKUP_URL"] = os.environ.get("TERMINAL_BACKUP_URL", "")
    app.config.update(configuracao or {})
    banco.abrir_ou_recuperar(app.config["TERMINAL_BANCO"])
    app.register_blueprint(rotas)
    return app
