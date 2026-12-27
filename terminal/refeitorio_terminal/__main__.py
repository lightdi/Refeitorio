from waitress import serve

from . import criar_app


def principal():
    app = criar_app()
    serve(app, host="127.0.0.1", port=app.config["TERMINAL_PORTA"])


if __name__ == "__main__":
    principal()
