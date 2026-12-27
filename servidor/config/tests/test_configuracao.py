"""Spec 004: chave secreta obrigatória fora do desenvolvimento.

Usa um subprocesso porque `config.settings_teste` já define uma chave.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

PASTA_SERVIDOR = Path(__file__).resolve().parents[2]

# Outro erro qualquer sai com código diferente de zero e aparece no teste.
CARREGA_O_DJANGO = """
import django
from django.core.exceptions import ImproperlyConfigured

try:
    django.setup()
except ImproperlyConfigured as erro:
    print("ImproperlyConfigured:", erro)
else:
    print("carregou")
"""


def carregar_django(**ambiente):
    base = {
        nome: valor
        for nome, valor in os.environ.items()
        if nome not in ("CHAVE_SECRETA", "DEPURAR")
    }
    processo = subprocess.run(
        [sys.executable, "-c", CARREGA_O_DJANGO],
        cwd=PASTA_SERVIDOR,
        env={**base, "DJANGO_SETTINGS_MODULE": "config.settings", **ambiente},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert processo.returncode == 0, processo.stderr
    return processo.stdout.strip()


@pytest.mark.parametrize(
    "ambiente",
    [
        pytest.param({"DEPURAR": "0", "CHAVE_SECRETA": ""}, id="chave-vazia"),
        pytest.param({"DEPURAR": "0"}, id="chave-ausente"),
        pytest.param({"CHAVE_SECRETA": ""}, id="depurar-ausente"),
    ],
)
def test_ca03_sem_depurar_e_sem_chave_nao_carrega_e_diz_o_motivo(ambiente):
    saida = carregar_django(**ambiente)

    assert saida.startswith("ImproperlyConfigured:")
    assert "CHAVE_SECRETA" in saida


def test_ca03_sem_depurar_e_com_chave_carrega():
    saida = carregar_django(DEPURAR="0", CHAVE_SECRETA="chave-ficticia-de-teste")

    assert saida == "carregou"


def test_ca03_com_depurar_e_sem_chave_carrega():
    assert carregar_django(DEPURAR="1", CHAVE_SECRETA="") == "carregou"
