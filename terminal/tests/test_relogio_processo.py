"""Testes do spec 026: a rotina de verdade, como processo, e a morte dela no meio.

Aqui o tempo ligado e o `boot_id` são os da máquina. O relógio errado é só um `datetime`
trocado dentro do processo, e o script que ajusta é um substituto.
"""

import json
import signal
import time
from datetime import timedelta

import pytest

from apoio_relogio import (  # noqa: F401 (as fixtures são usadas pelo nome)
    UM_DIA,
    Aparelho,
    ServidorFiel,
    Toque,
    ajustador,
    ajustes,
    conferir_tudo,
    turma,
)
from apoio_sincronizar import (  # noqa: F401
    TOKEN,
    agora,
    caminho,
    gravar_e_prender,
    pendentes,
    prender,
    rede,
    registro_do_log,
    responder,
    semear,
    sudo,
)
from test_base_do_terminal import PASTA_TERMINAL, PRAZO, abrir_processo, esperar  # noqa: F401
from test_registro_do_aluno import executar

NUNCA = 300
# Relógio errado, prazos curtos e, se pedido, `kill -9` antes de um comando no banco.
ROTINA = """
import importlib, json, os, signal, sqlite3, sys
from datetime import datetime, timedelta
from pathlib import Path
dados = json.loads(sys.argv[1])
sys.path.insert(0, dados["testes"])
from apoio_relogio import MODULOS, criar_datetime
from refeitorio_terminal import sincronizar
FUSO = importlib.import_module("refeitorio_terminal.banco").FUSO
ajustes = Path(dados["ajustes"])

def ler_relogio():
    agora = datetime.now(FUSO)
    if not ajustes.exists():
        return agora + timedelta(seconds=dados["erro"])
    nova = datetime.fromisoformat(ajustes.read_text().split()[-1]).replace(tzinfo=FUSO)
    return nova + (agora - datetime.fromtimestamp(ajustes.stat().st_mtime, FUSO))

falso = criar_datetime(ler_relogio)
for nome in MODULOS:
    modulo = sys.modules.get(f"refeitorio_terminal.{nome}")
    if getattr(modulo, "datetime", None) is datetime:
        modulo.datetime = falso
contagem = 0
conectar = sqlite3.connect

def contar(sql):
    global contagem
    contagem += 1
    if contagem == dados["matar_no"]:
        os.kill(os.getpid(), signal.SIGKILL)

def conectar_contando(*argumentos, **outros):
    conexao = conectar(*argumentos, **outros)
    conexao.set_trace_callback(contar)
    return conexao

if dados["matar_no"]:
    sqlite3.connect = conectar_contando
for nome, valor in dados["prazos"].items():
    assert hasattr(sincronizar, nome), nome
    setattr(sincronizar, nome, valor)
sincronizar.principal()
"""


class AparelhoReal(Aparelho):
    """A hora certa é a da máquina, e o erro só existe nos toques."""

    def __init__(self, caminho, erro=timedelta(0)):  # noqa: F811
        self.caminho, self.erro_dos_toques, self.toques = str(caminho), erro, []

    def tocar(self, matricula, vai_comer=True):
        from refeitorio_terminal import relogio, services

        mudar = services.registrar if vai_comer else services.desfazer
        instante = agora()
        mudar(self.caminho, matricula, lambda: instante + self.erro_dos_toques)
        self.toques.append(
            Toque(matricula, instante, vai_comer, relogio.ler_boot_id())
        )


@pytest.fixture
def servidor():
    servidor = ServidorFiel(agora)
    yield servidor
    servidor.fechar()
    assert servidor.erros == []


@pytest.fixture
def rotina(abrir_processo, caminho, tmp_path, servidor, ajustador, ajustes):  # noqa: F811
    def abrir(erro=timedelta(0), matar_no=0, **prazos):
        dados = {
            "testes": str(PASTA_TERMINAL / "tests"), "ajustes": str(ajustes),
            "erro": erro.total_seconds(), "matar_no": matar_no, "prazos": prazos,
        }
        return abrir_processo(
            "-c", ROTINA, json.dumps(dados),
            TERMINAL_BANCO=str(caminho), TERMINAL_FOTOS=str(tmp_path / "fotos"),
            TERMINAL_SERVIDOR_URL=servidor.url, TERMINAL_TOKEN=TOKEN,
            TERMINAL_AJUSTAR_RELOGIO=str(ajustador.caminho),
        )

    return abrir


@pytest.fixture
def recem_ligado(caminho):  # noqa: F811
    """A data ainda não foi confirmada nesta ligada."""
    executar(caminho, "DELETE FROM configuracao WHERE chave = 'relogio_confirmado'")


def confirmado(caminho):  # noqa: F811
    from refeitorio_terminal import relogio

    return relogio.esta_confirmado(str(caminho))


# --- De quanto em quanto tempo ---------------------------------------------


def test_contrato_sem_data_confirmada_o_intervalo_e_de_5_segundos():
    from refeitorio_terminal import sincronizar

    assert sincronizar.INTERVALO_SEM_DATA == 5


def test_ca01_ao_ligar_a_rotina_acerta_e_confirma(
    caminho, servidor, rotina, recem_ligado, ajustador
):
    aberta = rotina(UM_DIA)

    esperar(lambda: confirmado(caminho), *aberta, "confirmar a data")

    assert len(ajustador.chamadas) == 1
    esperar(lambda: servidor.envios, *aberta, "sincronizar ao iniciar")


def test_ca06_sem_data_confirmada_e_sem_servidor_so_pede_a_hora_varias_vezes(
    caminho, servidor, rotina, recem_ligado
):
    semear(caminho)
    servidor.hora_sempre = responder(500, {})
    aberta = rotina(INTERVALO=NUNCA, INTERVALO_SEM_DATA=0.05)

    esperar(lambda: len(servidor.horas_pedidas) >= 5, *aberta, "tentar de novo")
    assert servidor.envios == []
    assert not confirmado(caminho)

    # A internet voltou: confirma, envia e para de insistir.
    servidor.hora_sempre = None
    esperar(lambda: not pendentes(caminho), *aberta, "enviar")
    assert confirmado(caminho)
    time.sleep(0.3)
    pedidas = len(servidor.horas_pedidas)
    time.sleep(0.6)
    assert len(servidor.horas_pedidas) <= pedidas + 1


def test_contrato_com_a_data_confirmada_a_falha_espera_o_intervalo_comum(
    servidor, rotina
):
    servidor.hora_sempre = responder(500, {})
    aberta = rotina(INTERVALO=NUNCA, INTERVALO_SEM_DATA=0.05, ESPERA_DO_REGISTRO=0.05)
    esperar(lambda: servidor.horas_pedidas, *aberta, "pedir a hora")

    time.sleep(1)

    assert len(servidor.horas_pedidas) == 1
    assert aberta[0].poll() is None


def test_ca04_script_falhando_sem_confirmar_so_envia_se_houver_pendente(
    caminho, servidor, rotina, recem_ligado, ajustador
):
    ajustador.responder("exit 1")
    aberta = rotina(UM_DIA, INTERVALO=NUNCA, INTERVALO_SEM_DATA=0.05)

    esperar(lambda: len(ajustador.chamadas) >= 6, *aberta, "tentar o ajuste de novo")
    # Pode sincronizar ao ligar, mas não a cada tentativa.
    assert len(servidor.envios) <= 1
    assert not confirmado(caminho)

    semear(caminho)
    esperar(lambda: not pendentes(caminho), *aberta, "enviar o pendente")
    assert len(servidor.envios) <= 3


def test_ca04_script_falhando_sem_confirmar_ainda_sincroniza_no_intervalo(
    caminho, servidor, rotina, recem_ligado, ajustador
):
    ajustador.responder("exit 1")
    aberta = rotina(UM_DIA, INTERVALO=0.3, INTERVALO_SEM_DATA=0.02)

    esperar(lambda: len(servidor.envios) >= 3, *aberta, "sincronizar a cada intervalo")

    assert len(servidor.horas_pedidas) > len(servidor.envios)


# --- `kill -9` --------------------------------------------------------------


def esperar_morte(processo, registro):
    try:
        processo.wait(timeout=PRAZO)
    except Exception:
        pytest.fail(f"A rotina não morreu:\n{registro.read_text()}")
    assert processo.returncode == -signal.SIGKILL, registro.read_text()


def conferir_recomeco(aparelho, servidor, rotina, caminho, erro):  # noqa: F811
    aberta = rotina(erro, INTERVALO=0.2, INTERVALO_SEM_DATA=0.05)
    esperar(lambda: not pendentes(caminho), *aberta, "reenviar")
    aberta[0].kill()
    aberta[0].wait(timeout=PRAZO)
    conferir_tudo(aparelho, servidor)
    assert len(aparelho.ler()) == 10
    assert aparelho.ler("registro_incerto") == []


@pytest.mark.parametrize("onde", ["hora", "script", "depois-do-ajuste", "envio"])
def test_contrato_kill_9_nas_esperas_nao_perde_nem_duplica(
    caminho, servidor, rotina, ajustador, turma, tmp_path, onde
):
    aparelho = AparelhoReal(caminho, UM_DIA)
    for matricula in turma:
        aparelho.tocar(matricula)
    comecou = tmp_path / "comecou"
    if onde == "hora":
        servidor.falhas_da_hora = [prender]
    elif onde == "envio":
        servidor.falhas = [gravar_e_prender]
    else:
        mudou = ajustador.acerta if onde == "depois-do-ajuste" else ":"
        # `$PPID` é a rotina: morre com o script ainda rodando.
        ajustador.responder(f"{mudou}\ntouch '{comecou}'\nkill -9 $PPID\nexit 0")
    processo, registro = rotina(UM_DIA, INTERVALO=NUNCA)
    if onde == "hora":
        esperar(lambda: servidor.horas_pedidas, processo, registro, "pedir a hora")
        processo.kill()
    elif onde == "envio":
        esperar(lambda: servidor.certos, processo, registro, "enviar")
        processo.kill()
    esperar_morte(processo, registro)
    assert comecou.exists() is (onde in ("script", "depois-do-ajuste"))

    ajustador.responder(ajustador.acerta)
    conferir_recomeco(aparelho, servidor, rotina, caminho, UM_DIA)


@pytest.mark.parametrize("matar_no", [3, 8, 14, 20, 26, 32])
def test_contrato_kill_9_no_meio_das_gravacoes_nao_perde_nem_duplica(
    caminho, servidor, rotina, turma, matar_no
):
    # Todos os pontos, um a um, estão em `test_relogio_pelo_servidor.py`.
    aparelho = AparelhoReal(caminho, UM_DIA)
    for matricula in turma:
        aparelho.tocar(matricula)

    esperar_morte(*rotina(UM_DIA, matar_no=matar_no, INTERVALO=0.2))

    conferir_recomeco(aparelho, servidor, rotina, caminho, UM_DIA)
