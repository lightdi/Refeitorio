import os

from . import banco


def ler_ambiente():
    """A configuração do Flask e da rotina de sincronização."""
    return {
        "TERMINAL_BANCO": os.environ.get("TERMINAL_BANCO", "terminal.sqlite3"),
        "TERMINAL_PORTA": int(os.environ.get("TERMINAL_PORTA", "8000")),
        "TERMINAL_AJUSTAR_RELOGIO": os.environ.get(
            "TERMINAL_AJUSTAR_RELOGIO", "sudo -n /usr/local/sbin/ajustar-relogio"
        ),
        "TERMINAL_SERVIDOR_URL": os.environ.get("TERMINAL_SERVIDOR_URL", ""),
        "TERMINAL_TOKEN": os.environ.get("TERMINAL_TOKEN", ""),
        "TERMINAL_FOTOS": os.environ.get("TERMINAL_FOTOS", "fotos"),
        # Ainda sem uso: o backup entra depois do piloto.
        "TERMINAL_BACKUP_HABILITADO": (
            os.environ.get("TERMINAL_BACKUP_HABILITADO", "0") == "1"
        ),
        "TERMINAL_BACKUP_URL": os.environ.get("TERMINAL_BACKUP_URL", ""),
    }


def criar_app(configuracao=None):
    # Aqui dentro para a rotina de sincronização, que não usa o Flask, gastar menos memória.
    from flask import Flask

    from .rotas import rotas

    app = Flask(__name__)
    app.config.update(ler_ambiente())
    app.config.update(configuracao or {})
    banco.abrir_ou_recuperar(app.config["TERMINAL_BANCO"])
    app.register_blueprint(rotas)
    return app
