"""Testes do spec 025: a rotina como processo próprio."""

import json
import signal
import sqlite3
import time
from contextlib import closing

import pytest

from apoio_sincronizar import (  # noqa: F401 (as fixtures são usadas pelo nome)
    DANTAS,
    agora,
    aguardar,
    caminho,
    configuracao,
    criar_servidor,
    fotos,
    gravar_e_prender,
    matriculas,
    pacote,
    pendentes,
    prender,
    rede,
    registro_do_log,
    responder_erro,
    semear,
    servidor,
    sudo,
)
from test_base_do_terminal import (  # noqa: F401 (abrir_processo é fixture)
    PRAZO,
    abrir_processo,
    aceita_conexao,
    esperar,
    porta_livre,
)
from test_registro_do_aluno import apagar_banco

# Encurta os prazos e segue como `python -m refeitorio_terminal.sincronizar`.
COM_PRAZOS = """
import json, sys
from refeitorio_terminal import sincronizar
for nome, valor in json.loads(sys.argv[1]).items():
    assert hasattr(sincronizar, nome), nome
    setattr(sincronizar, nome, valor)
sincronizar.principal()
"""
NUNCA = 300


@pytest.fixture
def rotina(abrir_processo, configuracao, servidor):  # noqa: F811
    """Abre a rotina. Sem prazos, é o comando de verdade."""
    abertas = []

    def abrir(ambiente=None, **prazos):
        argumentos = ["-m", "refeitorio_terminal.sincronizar"]
        if prazos:
            argumentos = ["-c", COM_PRAZOS, json.dumps(prazos)]
        abertas.append(abrir_processo(*argumentos, **configuracao | (ambiente or {})))
        return abertas[-1]

    yield abrir
    # `abrir_processo` mata, logo depois, as que ainda estão abertas.
    for processo, _ in abertas:
        if processo.poll() is None:
            servidor.anunciar_morte()


def interromper(servidor, processo, sinal=signal.SIGKILL):  # noqa: F811
    """Todo sinal passa por aqui, para o servidor saber que foi de propósito."""
    servidor.anunciar_morte()
    processo.send_signal(sinal)


def esperar_saida(processo, registro):
    try:
        processo.wait(timeout=PRAZO)
    except Exception:
        pytest.fail(f"A rotina não terminou:\n{registro.read_text()}")


def conferir_integro(caminho):
    with closing(sqlite3.connect(caminho)) as conexao:
        assert conexao.execute("PRAGMA integrity_check").fetchone() == ("ok",)


# --- Quando roda ---------------------------------------------------------


def test_contrato_o_comando_sincroniza_ao_iniciar(caminho, servidor, rotina):
    ids = semear(caminho, 3)
    servidor.publicar(pacote())

    aberta = rotina()

    esperar(lambda: not pendentes(caminho), *aberta, "enviar os registros")
    esperar(lambda: DANTAS in matriculas(caminho), *aberta, "receber os alunos")
    assert set(servidor.registros) == set(ids)


def test_contrato_repete_a_cada_intervalo_e_se_recupera_da_falha(
    caminho, servidor, rotina
):
    ids = semear(caminho)
    servidor.falhas = [responder_erro(500), responder_erro(500)]

    aberta = rotina(INTERVALO=0.2, ESPERA_DO_REGISTRO=NUNCA)

    esperar(lambda: len(servidor.envios) >= 5, *aberta, "repetir os ciclos")
    assert set(servidor.registros) == set(ids)


def test_contrato_registro_novo_vai_sem_esperar_o_intervalo(caminho, servidor, rotina):
    aberta = rotina(INTERVALO=NUNCA, ESPERA_DO_REGISTRO=0.2)
    esperar(lambda: servidor.envios, *aberta, "sincronizar ao iniciar")

    for _ in range(2):
        ids = semear(caminho, inicio=agora())
        esperar(lambda: set(ids) <= set(servidor.registros), *aberta, "enviar o novo")


def test_contrato_depois_de_uma_falha_espera_o_proximo_intervalo(
    caminho, servidor, rotina
):
    semear(caminho)
    servidor.sempre = responder_erro(500)
    aberta = rotina(INTERVALO=NUNCA, ESPERA_DO_REGISTRO=0.1)
    esperar(lambda: servidor.envios, *aberta, "sincronizar ao iniciar")

    semear(caminho, inicio=agora())
    time.sleep(1.5)

    assert len(servidor.envios) == 1
    assert aberta[0].poll() is None


@pytest.mark.parametrize("situacao", ["recusado", "sem-resposta"])
def test_ca06_pendente_que_ja_foi_nao_conta_como_registro_novo(
    caminho, servidor, rotina, situacao
):
    ids = semear(caminho)
    if situacao == "recusado":
        servidor.recusar = dict.fromkeys(ids, "valor inválido")
    else:
        servidor.ignorar = set(ids)
    aberta = rotina(INTERVALO=NUNCA, ESPERA_DO_REGISTRO=0.1)
    esperar(lambda: servidor.envios, *aberta, "sincronizar ao iniciar")

    time.sleep(1.5)

    # Tolera um ciclo a mais, logo depois do primeiro.
    assert len(servidor.envios) <= 2


# --- Configuração e banco ------------------------------------------------


@pytest.mark.parametrize(
    "ambiente",
    [
        {"TERMINAL_SERVIDOR_URL": ""}, {"TERMINAL_TOKEN": ""},
        {"TERMINAL_SERVIDOR_URL": "http://refeitorio.invalid"},
    ],
    ids=["sem-endereco", "sem-token", "sem-https"],
)
def test_contrato_sem_configuracao_avisa_e_nao_faz_nada(
    caminho, servidor, rotina, ambiente
):
    ids = semear(caminho)

    processo, registro = rotina(ambiente)

    # Pode sair ou ficar parada: o spec não diz.
    aguardar(
        lambda: registro.read_text().strip() or processo.poll() is not None,
        "avisar no log",
    )
    aguardar(lambda: registro.read_text().strip(), "avisar no log", limite=1)
    assert "No module named" not in registro.read_text()
    assert "Traceback" not in registro.read_text()
    assert servidor.pedidos == []
    assert pendentes(caminho) == set(ids)


@pytest.mark.parametrize("situacao", ["faltando", "corrompido"])
def test_contrato_sem_banco_a_rotina_espera_e_segue_quando_ele_volta(
    caminho, servidor, rotina, situacao
):
    from refeitorio_terminal import banco

    apagar_banco(caminho)
    estragado = b"isto nao e um banco" * 500
    if situacao == "corrompido":
        caminho.write_bytes(estragado)

    # O banco novo volta sem a data confirmada: vale o intervalo do spec 026.
    aberta = rotina(INTERVALO=0.1, INTERVALO_SEM_DATA=0.1, ESPERA_DO_REGISTRO=0.1)
    esperar(lambda: aberta[1].read_text().strip(), *aberta, "avisar no log")
    time.sleep(0.5)

    assert aberta[0].poll() is None
    if situacao == "corrompido":
        assert caminho.read_bytes() == estragado
        assert not list(caminho.parent.glob("*corrompido-*"))
    else:
        assert not caminho.exists()

    # O Flask liga e cuida do banco.
    banco.abrir_ou_recuperar(str(caminho))
    ids = semear(caminho)
    esperar(lambda: set(servidor.registros) == set(ids), *aberta, "enviar do banco novo")
    esperar(lambda: not pendentes(caminho), *aberta, "marcar como enviado")


def test_contrato_na_primeira_ligada_o_flask_sempre_sobe_e_a_rotina_segue_viva(
    tmp_path, servidor, rotina, abrir_processo  # noqa: F811
):
    # Vários pares ao mesmo tempo, cada um com o seu banco, que ainda não existe.
    pares = []
    for numero in range(6):
        pasta = tmp_path / f"terminal-{numero}"
        pasta.mkdir()
        banco, porta = pasta / "terminal.sqlite3", porta_livre()
        ambiente = {"TERMINAL_BANCO": str(banco), "TERMINAL_PORTA": str(porta)}
        # Tenta sem parar, para cair bem na hora em que o Flask cria o banco.
        aberta = rotina(
            ambiente, INTERVALO=0.002, INTERVALO_SEM_DATA=0.002, ESPERA_DO_REGISTRO=0.002
        )
        flask = abrir_processo("-m", "refeitorio_terminal", **ambiente)
        pares.append((banco, porta, aberta, flask))

    enviados = set()
    for banco, porta, aberta, flask in pares:
        esperar(lambda: aceita_conexao("127.0.0.1", porta), *flask, "o Flask subir")
        # Só depois do Flask: o apoio também abre o banco.
        ids = set(semear(banco))
        enviados |= ids
        esperar(lambda: ids <= set(servidor.registros), *aberta, "enviar o registro")
    for _, _, (processo, _), (flask, _) in pares:
        assert processo.poll() is None
        assert flask.poll() is None
    assert set(servidor.registros) == enviados


def test_contrato_foto_que_nao_coube_no_disco_nao_vale_e_e_baixada_depois(
    caminho, servidor, fotos, rotina, abrir_processo, configuracao  # noqa: F811
):
    foto = b"foto inventada" * 200_000
    nome = servidor.publicar_foto(foto)
    dados = pacote()
    dados["cardapios"][0]["foto"] = nome
    servidor.publicar(dados)
    # No lugar do disco cheio: nenhum arquivo do processo passa de 1 MB.
    limite = "import resource\nresource.setrlimit(resource.RLIMIT_FSIZE, (2**20, 2**20))"
    apertada = abrir_processo(
        "-c", f"{limite}\n{COM_PRAZOS}",
        json.dumps({"INTERVALO": 0.2, "ESPERA_DO_REGISTRO": NUNCA}), **configuracao,
    )
    esperar(
        lambda: len(servidor.fotos_pedidas) >= 2, *apertada, "tentar a foto de novo"
    )
    assert not (fotos / nome).exists()
    assert DANTAS in matriculas(caminho)
    interromper(servidor, apertada[0])
    apertada[0].wait(timeout=PRAZO)

    com_espaco = rotina()

    esperar((fotos / nome).exists, *com_espaco, "baixar a foto")
    assert (fotos / nome).read_bytes() == foto


# --- Uma rotina por banco ------------------------------------------------


def test_contrato_a_segunda_rotina_do_mesmo_banco_avisa_e_sai(caminho, servidor, rotina):
    primeira = rotina()
    esperar(lambda: servidor.envios, *primeira, "sincronizar ao iniciar")
    envios = len(servidor.envios)

    segunda, registro = rotina()
    esperar_saida(segunda, registro)

    assert registro.read_text().strip()
    assert "Traceback" not in registro.read_text()
    assert len(servidor.envios) == envios
    assert primeira[0].poll() is None


def test_contrato_rotina_morta_nao_impede_a_proxima(caminho, servidor, rotina):
    # Tomada puxada: nada foi desfeito com calma.
    primeira = rotina()
    esperar(lambda: servidor.envios, *primeira, "sincronizar ao iniciar")
    interromper(servidor, primeira[0])
    primeira[0].wait(timeout=PRAZO)
    ids = semear(caminho)

    segunda = rotina()

    esperar(lambda: set(servidor.registros) == set(ids), *segunda, "enviar o registro")


# --- Interrompida no meio ------------------------------------------------


@pytest.mark.parametrize("sinal", [signal.SIGTERM, signal.SIGKILL], ids=["TERM", "KILL"])
@pytest.mark.parametrize("falha", [prender, gravar_e_prender], ids=["antes", "gravou"])
def test_ca03_interrompida_no_meio_do_ciclo_o_reenvio_nao_perde_nem_duplica(
    caminho, servidor, rotina, sinal, falha
):
    ids = semear(caminho, 35)
    servidor.falhas = [falha]
    processo, registro = rotina(PRAZO_DA_REDE=3, INTERVALO=NUNCA)
    esperar(lambda: servidor.envios, processo, registro, "chamar o servidor")

    interromper(servidor, processo, sinal)
    esperar_saida(processo, registro)

    assert "Traceback" not in registro.read_text()
    conferir_integro(caminho)
    assert pendentes(caminho) == set(ids)

    # O processo antigo pode ter tentado o fim do ciclo: a nova começa do zero.
    servidor.falhas = []
    nova = rotina()
    esperar(lambda: not pendentes(caminho), *nova, "reenviar")
    assert set(servidor.registros) == set(ids)


def test_contrato_sigterm_entre_ciclos_encerra_logo(servidor, rotina):
    processo, registro = rotina()
    esperar(lambda: servidor.envios, processo, registro, "sincronizar ao iniciar")
    time.sleep(0.3)

    comeco = time.monotonic()
    interromper(servidor, processo, signal.SIGTERM)
    esperar_saida(processo, registro)

    assert time.monotonic() - comeco < 3
    assert "Traceback" not in registro.read_text()
