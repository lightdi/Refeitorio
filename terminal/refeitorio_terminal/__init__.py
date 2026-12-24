import os

from flask import Flask


def criar_app(configuracao=None):
    app = Flask(__name__)
    app.config["TERMINAL_BANCO"] = os.environ.get("TERMINAL_BANCO", "terminal.sqlite3")
    app.config["TERMINAL_PORTA"] = int(os.environ.get("TERMINAL_PORTA", "8000"))
    app.config.update(configuracao or {})
    return app
