"""Testes do spec 026: a tela `/relogio` procurando a internet.

Abre a tela num Chrome sem janela, com o tempo adiantado por ele: 30 segundos passam num
instante. O Flask é o de verdade, em 127.0.0.1. Sem Chrome na máquina, são pulados.
"""

import html
import json
import re
import shutil
import subprocess
import threading

import pytest

from apoio_relogio import (  # noqa: F401 (as fixtures são usadas pelo nome)
    ajustador,
    ajustes,
    aparelho,
    configuracao,
    servidor,
)
from apoio_sincronizar import caminho, rede, registro_do_log, sudo  # noqa: F401

CHROME = next(
    filter(None, map(shutil.which, ("google-chrome", "chromium", "chromium-browser"))), None
)
pytestmark = pytest.mark.skipif(not CHROME, reason="sem Chrome para abrir a tela")

# Anota a cada meio segundo o que se vê e aperta um botão na hora pedida.
VIGIA = """
<pre id="anotado" hidden></pre><script>
const visto = [], toque = %s, comeco = performance.now();
setInterval(() => {
  const texto = document.body.innerText;
  const botoes = [...document.querySelectorAll("button")]
    .filter((b) => b.offsetParent && !b.disabled).map((b) => b.textContent.trim());
  const agora = (performance.now() - comeco) / 1000;
  visto.push([agora, texto.includes("Procurando a internet"), botoes]);
  document.getElementById("anotado").textContent = JSON.stringify(visto);
  if (toque.nome && agora >= toque.quando) {
    [...document.querySelectorAll("button")]
      .find((b) => b.textContent.trim() === toque.nome).click();
    toque.nome = null;
  }
}, 500);
</script></body>"""


@pytest.fixture
def abrir_tela(configuracao, tmp_path):  # noqa: F811
    """Abre `/relogio` por `segundos` e devolve o que se viu e onde a tela parou."""
    abertos = []

    def abrir(segundos, toque=None, quando=0, ao_ler=lambda vezes: None, **ambiente):
        from werkzeug.serving import make_server

        from refeitorio_terminal import criar_app

        app = criar_app(configuracao | ambiente)
        leituras = []

        @app.before_request
        def contar():
            from flask import request

            if request.path == "/api/relogio":
                leituras.append(1)
                ao_ler(len(leituras))

        @app.after_request
        def vigiar(resposta):
            from flask import request

            resposta.headers.pop("Content-Security-Policy", None)
            if request.path == "/relogio":
                resposta.direct_passthrough = False
                vigia = VIGIA % json.dumps({"nome": toque, "quando": quando})
                texto = resposta.get_data(as_text=True)
                resposta.set_data(texto.replace("</body>", vigia))
            elif request.path == "/" and resposta.status_code == 200:
                resposta.set_data("<title>chegou na tela do aluno</title>")
            return resposta

        servidor_da_tela = make_server("127.0.0.1", 0, app, threaded=True)
        abertos.append(servidor_da_tela)
        threading.Thread(target=servidor_da_tela.serve_forever, daemon=True).start()
        fim = subprocess.run(
            [
                CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-proxy-server",
                "--no-first-run", "--disable-background-networking",
                "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
                f"--user-data-dir={tmp_path / 'chrome'}",
                f"--virtual-time-budget={segundos * 1000}", "--dump-dom",
                f"http://127.0.0.1:{servidor_da_tela.server_port}/relogio",
            ],
            capture_output=True, text=True, timeout=60,
        )
        chegou = "chegou na tela do aluno" in fim.stdout
        anotado = re.search(r'<pre id="anotado"[^>]*>(.*?)</pre>', fim.stdout, re.S)
        assert chegou or (anotado and anotado[1]), fim.stdout[-500:] + fim.stderr[-500:]
        visto = json.loads(html.unescape(anotado[1])) if not chegou else []
        return visto, chegou, len(leituras)

    yield abrir
    for aberto in abertos:
        aberto.shutdown()


def conferir_momentos(visto, procura_ate):
    """Procura até `procura_ate`, e só depois pergunta. Um segundo de folga."""
    assert visto[-1][0] > procura_ate + 2
    for quando, procurando, botoes in visto:
        if 1 <= quando <= procura_ate - 1:
            assert procurando and botoes == ["Não esperar"], (quando, procurando, botoes)
        elif quando >= procura_ate + 1.5:
            assert not procurando, quando
            assert sorted(botoes) == ["Ajustar", "Está certo"], (quando, botoes)


def test_ca06_procura_por_30_segundos_e_depois_pergunta(aparelho, abrir_tela):
    visto, chegou, leituras = abrir_tela(35)

    assert not chegou
    conferir_momentos(visto, 30)
    # Confere a situação a cada segundo enquanto procura.
    assert leituras >= 25


def test_ca06_nao_esperar_pergunta_na_hora(aparelho, abrir_tela):
    visto, chegou, _ = abrir_tela(12, "Não esperar", 5)

    assert not chegou
    conferir_momentos(visto, 5.5)


@pytest.mark.parametrize("falta", ["TERMINAL_SERVIDOR_URL", "TERMINAL_TOKEN"])
def test_ca06_sem_servidor_configurado_pergunta_logo(aparelho, abrir_tela, falta):
    visto, chegou, _ = abrir_tela(6, **{falta: ""})

    assert not chegou
    conferir_momentos(visto, 0)
    assert not any(procurando for _, procurando, _ in visto)


def test_ca01_confirmada_pela_rotina_a_tela_segue_sozinha(aparelho, abrir_tela):
    visto, chegou, leituras = abrir_tela(
        15, ao_ler=lambda vezes: vezes == 5 and aparelho.confirmar()
    )

    assert chegou
    assert leituras <= 6


@pytest.mark.parametrize("toque", [None, "Não esperar"], ids=["esperou", "nao-esperou"])
def test_ca01_se_a_internet_volta_depois_da_pergunta_a_tela_tambem_segue(
    aparelho, abrir_tela, toque
):
    # Só confirma bem depois de a pergunta aparecer.
    depois_de = 3 if toque else 32
    _, chegou, _ = abrir_tela(
        75, toque, 1,
        ao_ler=lambda vezes: vezes == depois_de and aparelho.confirmar(),
    )

    assert chegou
