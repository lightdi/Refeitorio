"""Spec 011: o log do PostgreSQL não guarda nome nem matrícula de aluno.

Lê o arquivo como texto: o projeto não tem leitor de YAML entre as dependências.
"""

import re
from pathlib import Path

import pytest

COMPOSE = Path(__file__).resolve().parents[2] / "compose.yaml"


def bloco(texto, chave, recuo):
    """O valor de `chave`: o resto da linha e as linhas mais recuadas que ela."""
    margem = " " * recuo
    achado = re.search(
        rf"^{margem}{chave}:(.*(?:\n(?:{margem} .*|{margem}- .*|[ \t]*$))*)", texto, re.MULTILINE
    )
    return achado.group(1) if achado else ""


@pytest.mark.parametrize(
    ("opcao", "valor"),
    [("log_min_error_statement", "panic"), ("log_error_verbosity", "terse")],
)
def test_contrato_log_do_banco_nao_guarda_os_valores_recusados(opcao, valor):
    texto = re.sub(r"(?m)(^|\s)#.*$", "", COMPOSE.read_text(encoding="utf-8"))
    banco = bloco(texto, "banco", recuo=2)
    assert "postgres" in banco

    # O PostgreSQL aceita `-c nome=valor` e `--nome=valor`, com hífen ou sublinhado.
    comando = bloco(banco, "command", recuo=4).lower().replace("-", "_")

    assert re.findall(rf"{opcao}\s*=\s*[\"']?(\w+)", comando) == [valor]
