"""Testes do spec 018: data e hora ao ligar, sem internet.

Nenhum teste chega ao `timedatectl` nem ao `sudo` de verdade: o comando que
ajusta é um substituto, e o script roda numa cópia que aponta para outro.
`relogio` é importado dentro das fixtures, para cada critério falhar por si.
"""

import builtins
import importlib
import io
import json
import os
import re
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import pytest

from test_base_do_terminal import PASTA_TERMINAL, PRAZO, esperar
from test_registro_do_aluno import (
    ALMEIDA,
    conferir_erro,
    conferir_instante,
    consultar,
    executar,
    inserir,
    ler_json,
    ler_registros,
    ler_um_registro,
    postar,
)

FORTALEZA = ZoneInfo("America/Fortaleza")
DATA_FIXA = datetime(2026, 12, 1, 0, 0, 0, tzinfo=FORTALEZA)
ULTIMO = datetime(2027, 2, 10, 12, 0, 0, tzinfo=FORTALEZA)
AGORA = ULTIMO + timedelta(days=1)
# Como liga um TV Box sem bateria no relógio.
SEM_BATERIA = datetime(1970, 1, 1, 0, 0, 30, tzinfo=timezone.utc)
CENTO_E_VINTE_DIAS = timedelta(days=120)
# Dos 120 dias até 5 anos, pede confirmação: está nos testes do spec 024.
ALEM_DE_5_ANOS = timedelta(days=1828)
SEGUNDO = timedelta(seconds=1)
MINUTO = timedelta(minutes=1)

BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
SCRIPT = PASTA_TERMINAL / "instalacao" / "ajustar-relogio"


# --- Apoio ---------------------------------------------------------------


class Substituto:
    """Executável que anota os argumentos de cada chamada."""

    def __init__(self, pasta, nome, corpo="exit 0"):
        pasta.mkdir(exist_ok=True)
        self.caminho = pasta / nome
        self._anotacoes = pasta / f"{nome}.chamadas"
        self.responder(corpo)

    def responder(self, corpo):
        # Separadores que não aparecem em argumento, para enxergar espaço e \n.
        self.caminho.write_text(
            "#!/bin/sh\n"
            f"{{ printf '%s\\037' \"$@\"; printf '\\036'; }} >> '{self._anotacoes}'\n"
            f"{corpo}\n"
        )
        self.caminho.chmod(0o755)

    @property
    def chamadas(self):
        if not self._anotacoes.exists():
            return []
        texto = self._anotacoes.read_bytes().decode()
        return [chamada.split("\037")[:-1] for chamada in texto.split("\036")[:-1]]


@pytest.fixture(autouse=True)
def sudo(tmp_path, monkeypatch):
    """Proteção: `sudo`, `timedatectl` e a configuração da máquina não valem aqui."""
    falso = Substituto(tmp_path / "protecao", "sudo")
    Substituto(tmp_path / "protecao", "timedatectl", "exit 1")
    monkeypatch.setenv("PATH", f"{falso.caminho.parent}:{os.environ['PATH']}")
    monkeypatch.delenv("TERMINAL_AJUSTAR_RELOGIO", raising=False)
    return falso


@pytest.fixture
def ajustador(tmp_path):
    """No lugar de `sudo -n /usr/local/sbin/ajustar-relogio`."""
    return Substituto(tmp_path / "ajustador", "ajustador")


@pytest.fixture
def modulo():
    return importlib.import_module("refeitorio_terminal.relogio")


@pytest.fixture
def boot(modulo, monkeypatch):
    """Troca o `boot_id`; o teste religa o aparelho mudando `boot["id"]`."""
    atual = {"id": "11111111-aaaa-4aaa-8aaa-111111111111"}
    # Sem raising=False: a função está no contrato.
    monkeypatch.setattr(modulo, "ler_boot_id", lambda: atual["id"])
    return atual


@pytest.fixture
def hora(monkeypatch):
    """Troca o relógio das rotas; o teste muda a hora em `hora["agora"]`."""
    rotas = importlib.import_module("refeitorio_terminal.rotas")
    atual = {"agora": AGORA}
    monkeypatch.setattr(rotas, "agora", lambda: atual["agora"])
    return atual


@pytest.fixture
def caminho(tmp_path):
    """Banco com um aluno, sem registro e sem data confirmada."""
    from refeitorio_terminal import banco

    caminho = tmp_path / "terminal.sqlite3"
    banco.preparar(str(caminho))
    inserir(caminho, "curso", id=1, nome="Curso Exemplo")
    inserir(caminho, "turma", id=1, curso_id=1, nome="1º ano", ordem=1)
    inserir(
        caminho, "aluno", matricula=ALMEIDA, nome="Aluno Exemplo Almeida", turma_id=1
    )
    return caminho


@pytest.fixture
def ligar(caminho, hora, ajustador):
    """Inicia o serviço sobre o mesmo banco."""

    def ligar(**configuracao):
        from refeitorio_terminal import criar_app

        padrao = {
            "TERMINAL_BANCO": str(caminho),
            "TERMINAL_AJUSTAR_RELOGIO": [str(ajustador.caminho)],
        }
        return criar_app(padrao | configuracao).test_client()

    return ligar


@pytest.fixture
def cliente(boot, ligar):
    return ligar()


def registrar_em(caminho, instante, **outros):
    campos = {
        "id": f"registro-{instante.isoformat()}", "matricula": ALMEIDA, "turma_id": 1,
        "data": instante.astimezone(FORTALEZA).date().isoformat(),
        "refeicao": "almoco", "tipo": "presenca", "vai_comer": 1,
        "registrado_em": instante.isoformat(), "enviado": 0,
    }
    inserir(caminho, "registro", **campos | outros)


def sincronizar_em(caminho, valor):
    texto = valor.isoformat() if isinstance(valor, datetime) else valor
    inserir(caminho, "configuracao", chave="ultima_sincronizacao", valor=texto)


def ler_relogio(cliente):
    return conferir_situacao(cliente.get("/api/relogio"))


def conferir_situacao(resposta):
    corpo = ler_json(resposta)
    # `procurando` é do spec 026 e tem testes próprios.
    assert set(corpo) - {"procurando"} == {
        "agora", "confirmado", "pode_confirmar", "minima", "maxima",
    }
    assert type(corpo["confirmado"]) is bool
    assert type(corpo["pode_confirmar"]) is bool
    return corpo


def ler_limites(cliente):
    corpo = ler_relogio(cliente)
    limites = [datetime.fromisoformat(corpo[nome]) for nome in ("minima", "maxima")]
    assert all(limite.utcoffset() is not None for limite in limites)
    return limites


def confirmar(cliente):
    return cliente.post("/api/relogio/confirmar", json={})


def ajustar(cliente, nova, **outros):
    if isinstance(nova, datetime):
        nova = escrever(nova)
    return cliente.post("/api/relogio/ajustar", json={"nova": nova} | outros)


def voltar(cliente, nova):
    return ajustar(cliente, nova, confirmar_volta=True)


def escrever(instante):
    return instante.astimezone(FORTALEZA).strftime("%Y-%m-%dT%H:%M")


def conferir_sucesso(resposta):
    assert conferir_situacao(resposta)["confirmado"] is True


def conferir_pede_volta(resposta, ate):
    assert resposta.status_code == 409, resposta.get_data(as_text=True)
    corpo = resposta.get_json()
    assert set(corpo) == {"erro", "precisa_confirmar", "motivo", "ate"}
    assert corpo["motivo"] == "volta"
    assert corpo["precisa_confirmar"] is True
    assert isinstance(corpo["erro"], str) and corpo["erro"].strip()
    conferir_instante(corpo["ate"], ate)


def conferir_travado(cliente):
    assert ler_relogio(cliente)["confirmado"] is False
    conferir_erro(postar(cliente, ALMEIDA), 409)


def conferir_liberado(cliente):
    assert ler_relogio(cliente)["confirmado"] is True
    assert postar(cliente, ALMEIDA).status_code == 200


# --- CA-01: recém-ligado -------------------------------------------------


def test_ca01_recem_ligado_a_raiz_leva_a_data(cliente):
    resposta = cliente.get("/")

    assert resposta.status_code in (302, 303, 307)
    assert urlsplit(resposta.headers["Location"]).path == "/relogio"


def test_ca01_recem_ligado_o_registro_responde_409_e_nada_e_gravado(caminho, cliente):
    conferir_travado(cliente)

    assert ler_registros(caminho) == []


def test_ca01_recem_ligado_desfazer_responde_409_e_mantem_o_registro(caminho, cliente):
    # Com registro de hoje: sem a trava, desfazer responderia 200.
    registrar_em(caminho, AGORA)
    antes = ler_registros(caminho)

    conferir_erro(postar(cliente, ALMEIDA, False), 409)

    assert ler_registros(caminho) == antes


def test_ca01_tela_da_data_abre_antes_de_confirmar(cliente):
    resposta = cliente.get("/relogio")

    assert resposta.status_code == 200
    assert resposta.mimetype == "text/html"


@pytest.mark.parametrize(
    "rota",
    ["/saude/", "/api/turmas", "/api/turmas/1/alunos", "/api/cardapio", "/api/escolha"],
)
def test_ca01_rotas_de_leitura_ficam_livres_antes_de_confirmar(cliente, rota):
    assert ler_relogio(cliente)["confirmado"] is False

    assert cliente.get(rota).status_code == 200


def test_ca01_situacao_mostra_a_hora_do_aparelho_e_os_limites(caminho, cliente):
    registrar_em(caminho, ULTIMO)

    corpo = ler_relogio(cliente)

    assert (corpo["confirmado"], corpo["pode_confirmar"]) == (False, True)
    conferir_instante(corpo["agora"], AGORA)
    conferir_instante(corpo["minima"], ULTIMO)
    conferir_instante(corpo["maxima"], ULTIMO + CENTO_E_VINTE_DIAS)


# --- CA-02: até religar --------------------------------------------------


def test_ca02_confirmar_libera_o_registro(caminho, cliente):
    registrar_em(caminho, ULTIMO)

    conferir_sucesso(confirmar(cliente))

    conferir_liberado(cliente)
    linhas = consultar(
        caminho, "SELECT valor FROM configuracao WHERE chave = 'relogio_confirmado'"
    )
    assert len(linhas) == 1


def test_ca02_reiniciar_so_o_servico_nao_pergunta_de_novo(cliente, ligar):
    conferir_sucesso(confirmar(cliente))

    conferir_liberado(ligar())


def test_ca02_com_outro_boot_id_pergunta_de_novo(cliente, ligar, boot):
    conferir_sucesso(confirmar(cliente))
    boot["id"] = "22222222-bbbb-4bbb-8bbb-222222222222"

    religado = ligar()

    conferir_travado(religado)
    assert urlsplit(religado.get("/").headers["Location"]).path == "/relogio"
    conferir_sucesso(confirmar(religado))
    conferir_liberado(religado)


def test_ca02_confirmar_pela_funcao_vale_para_as_rotas(caminho, cliente, modulo):
    modulo.confirmar(str(caminho), AGORA)

    conferir_liberado(cliente)


def test_ca02_confirmar_de_novo_responde_409_e_continua_liberado(cliente):
    conferir_sucesso(confirmar(cliente))

    conferir_erro(confirmar(cliente), 409)

    conferir_liberado(cliente)


def test_ca02_ajustar_depois_de_confirmar_responde_409_e_nao_muda_o_relogio(
    cliente, ajustador
):
    conferir_sucesso(confirmar(cliente))

    conferir_erro(ajustar(cliente, AGORA + MINUTO), 409)

    assert ajustador.chamadas == []
    conferir_liberado(cliente)


def test_ca02_ler_boot_id_devolve_o_do_linux(modulo):
    assert modulo.ler_boot_id().strip() == BOOT_ID.read_text().strip()


def test_ca02_sem_conseguir_ler_o_boot_id_responde_503_e_continua_travado(
    caminho, ligar, modulo, monkeypatch
):
    registrar_em(caminho, ULTIMO)
    cliente = ligar()
    conferir_sucesso(confirmar(cliente))
    conferir_liberado(cliente)
    abrir = io.open

    def recusar_boot_id(arquivo, *argumentos, **opcoes):
        if str(arquivo) == str(BOOT_ID):
            raise PermissionError(13, "falha simulada", str(arquivo))
        return abrir(arquivo, *argumentos, **opcoes)

    # `open` e `Path.read_text` passam por nomes diferentes da mesma função.
    monkeypatch.setattr(builtins, "open", recusar_boot_id)
    monkeypatch.setattr(io, "open", recusar_boot_id)

    conferir_travado(cliente)
    # "Não lido" igual a "não lido" não pode valer como o mesmo boot.
    conferir_erro(confirmar(cliente), 503)
    conferir_erro(ajustar(cliente, AGORA), 503)
    conferir_erro(voltar(cliente, ULTIMO - timedelta(days=1)), 503)
    conferir_travado(cliente)
    # Sem confirmação guardada, a volta também não fica: vale o registro acima.
    assert ler_limites(cliente)[0] == AGORA


TIPOS_RECUSADOS = pytest.mark.parametrize(
    "tipo",
    ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data", None],
)


@TIPOS_RECUSADOS
def test_ca02_confirmar_sem_ser_em_json_da_400_e_continua_travado(cliente, tipo):
    corpo = None if tipo is None else "{}"
    resposta = cliente.post(
        "/api/relogio/confirmar", data=corpo, content_type=tipo
    )

    conferir_erro(resposta, 400)
    conferir_travado(cliente)


def test_ca02_confirmar_devolve_a_mesma_situacao_da_leitura(cliente):
    resposta = confirmar(cliente)

    assert conferir_situacao(resposta) == ler_relogio(cliente)


@pytest.mark.parametrize("valor", [None, "", "lixo", "\x00", "{", "1"])
def test_ca02_confirmacao_ilegivel_conta_como_ausente(caminho, cliente, valor):
    inserir(caminho, "configuracao", chave="relogio_confirmado", valor=valor)

    conferir_travado(cliente)
    conferir_sucesso(confirmar(cliente))
    conferir_liberado(cliente)


def test_ca02_falha_ao_gravar_a_confirmacao_responde_503_e_continua_travado(
    caminho, cliente
):
    for operacao in ("INSERT", "UPDATE"):
        executar(
            caminho,
            f"CREATE TRIGGER falha_{operacao} AFTER {operacao} ON configuracao "
            "BEGIN SELECT RAISE(FAIL, 'falha simulada'); END",
        )

    conferir_erro(confirmar(cliente), 503)

    conferir_travado(cliente)


# --- CA-03: "Está certo" -------------------------------------------------


@pytest.mark.parametrize(
    "antes",
    [SEGUNDO, timedelta(hours=2), timedelta(days=1), ULTIMO - SEM_BATERIA],
    ids=["um_segundo", "mesmo_dia", "vespera", "1970"],
)
@pytest.mark.parametrize("origem", [registrar_em, sincronizar_em])
def test_ca03_data_anterior_a_minima_nao_pode_ser_confirmada(
    caminho, cliente, hora, origem, antes
):
    origem(caminho, ULTIMO)
    hora["agora"] = ULTIMO - antes

    assert ler_relogio(cliente)["pode_confirmar"] is False
    conferir_erro(confirmar(cliente), 409)

    conferir_travado(cliente)


@pytest.mark.parametrize("origem", [registrar_em, sincronizar_em])
def test_ca03_data_depois_da_maxima_nao_pode_ser_confirmada(
    caminho, cliente, hora, origem
):
    origem(caminho, ULTIMO)
    hora["agora"] = ULTIMO + ALEM_DE_5_ANOS

    assert ler_relogio(cliente)["pode_confirmar"] is False
    conferir_erro(confirmar(cliente), 409)

    conferir_travado(cliente)


@pytest.mark.parametrize(
    "agora", [ULTIMO, ULTIMO + CENTO_E_VINTE_DIAS], ids=["minima", "maxima"]
)
def test_ca03_os_proprios_limites_podem_ser_confirmados(caminho, cliente, hora, agora):
    registrar_em(caminho, ULTIMO)
    hora["agora"] = agora

    assert ler_relogio(cliente)["pode_confirmar"] is True
    conferir_sucesso(confirmar(cliente))

    assert ler_relogio(cliente)["confirmado"] is True


@pytest.mark.parametrize(
    "agora",
    [ULTIMO - SEGUNDO, ULTIMO + CENTO_E_VINTE_DIAS + SEGUNDO],
    ids=["antes_da_minima", "depois_da_maxima"],
)
def test_ca03_confirmar_pela_funcao_usa_excecao_do_pacote(
    caminho, cliente, modulo, agora
):
    registrar_em(caminho, ULTIMO)

    # O contrato fixa o módulo das exceções, não os nomes.
    with pytest.raises(Exception) as erro:
        modulo.confirmar(str(caminho), agora)

    assert erro.type.__module__ == "refeitorio_terminal.excecoes"
    assert ler_relogio(cliente)["confirmado"] is False


@pytest.mark.parametrize(
    ("registro", "sincronizacao"),
    [
        (ULTIMO, ULTIMO - timedelta(days=200)),
        (ULTIMO - timedelta(days=200), ULTIMO),
        # 14h em UTC são 11h em Fortaleza: o texto é maior, o instante é menor.
        (ULTIMO, datetime(2027, 2, 10, 14, 0, tzinfo=timezone.utc)),
    ],
    ids=["registro", "sincronizacao", "registro_com_sincronizacao_em_utc"],
)
def test_ca03_os_limites_saem_do_mais_recente(
    caminho, cliente, registro, sincronizacao
):
    registrar_em(caminho, registro)
    sincronizar_em(caminho, sincronizacao)

    assert ler_limites(cliente) == [ULTIMO, ULTIMO + CENTO_E_VINTE_DIAS]


def test_ca03_registro_desfeito_e_ja_enviado_tambem_conta(caminho, cliente):
    registrar_em(caminho, ULTIMO - timedelta(days=3))
    registrar_em(caminho, ULTIMO, vai_comer=0, enviado=1)

    assert ler_limites(cliente)[0] == ULTIMO


@pytest.mark.parametrize(
    "valor",
    [None, "", "lixo", "2027-02-31T12:00:00-03:00", "2027-02-10T12:00:00"],
    ids=["nula", "vazia", "lixo", "dia_impossivel", "sem_fuso"],
)
def test_ca03_sincronizacao_ilegivel_conta_como_ausente(caminho, cliente, valor):
    sem_historico = ler_limites(cliente)
    sincronizar_em(caminho, valor)

    assert ler_limites(cliente) == sem_historico
    registrar_em(caminho, ULTIMO)
    assert ler_limites(cliente) == [ULTIMO, ULTIMO + CENTO_E_VINTE_DIAS]


def test_ca03_sem_historico_vale_a_data_fixa_e_ate_cinco_anos(cliente, hora):
    minima, maxima = ler_limites(cliente)
    assert minima == DATA_FIXA
    hora["agora"] = SEM_BATERIA
    assert ler_limites(cliente) == [minima, maxima], "a data fixa mudou com o relógio"

    # O spec não diz como contar os anos: 5 anos têm de 1825 a 1827 dias.
    assert timedelta(days=1825) <= maxima - minima <= timedelta(days=1827)
    for agora, pode in (
        (minima - SEGUNDO, False), (minima, True), (maxima, True),
        (maxima + SEGUNDO, False),
    ):
        hora["agora"] = agora
        assert ler_relogio(cliente)["pode_confirmar"] is pode, agora


@pytest.mark.parametrize("origem", [registrar_em, sincronizar_em])
def test_ca03_com_historico_antigo_os_120_dias_contam_da_data_fixa(
    caminho, cliente, ajustador, origem
):
    origem(caminho, DATA_FIXA - timedelta(days=200))

    maxima = DATA_FIXA + CENTO_E_VINTE_DIAS
    assert ler_limites(cliente) == [DATA_FIXA, maxima]
    # Um minuto a mais já é parada longa (spec 024).
    recusa = ajustar(cliente, maxima + MINUTO)
    assert (recusa.status_code, recusa.get_json()["motivo"]) == (409, "parada_longa")
    assert ajustador.chamadas == []
    conferir_sucesso(ajustar(cliente, maxima))
    assert ajustador.chamadas == [[escrever(maxima)]]


# --- CA-04: ajuste recusado ----------------------------------------------


@pytest.mark.parametrize("origem", [registrar_em, sincronizar_em])
@pytest.mark.parametrize(
    "nova",
    [
        DATA_FIXA - MINUTO,
        DATA_FIXA - timedelta(days=365),
        ULTIMO + ALEM_DE_5_ANOS,
        ULTIMO + timedelta(days=3650),
    ],
    ids=["minuto_antes", "ano_anterior", "alem_de_5_anos", "decada_errada"],
)
@pytest.mark.parametrize(
    "outros", [{}, {"confirmar_volta": False}, {"confirmar_volta": True}],
    ids=["sem_campo", "sem_volta", "com_volta"],
)
def test_ca04_ajuste_fora_dos_limites_e_recusado_e_o_relogio_nao_muda(
    caminho, cliente, ajustador, origem, nova, outros
):
    origem(caminho, ULTIMO)

    # `conferir_erro` também garante que não vem `precisa_confirmar`.
    conferir_erro(ajustar(cliente, nova, **outros), 409)

    assert ajustador.chamadas == []
    conferir_travado(cliente)


def test_ca04_ajuste_para_o_mesmo_minuto_antes_do_registro_pede_confirmacao(
    caminho, cliente, ajustador
):
    # O registro foi às 12:00:30; o ajuste para 12:00 vale 12:00:00.
    registrar_em(caminho, ULTIMO + timedelta(seconds=30))

    conferir_pede_volta(ajustar(cliente, ULTIMO), ULTIMO + timedelta(seconds=30))

    assert ajustador.chamadas == []
    conferir_travado(cliente)
    conferir_sucesso(ajustar(cliente, ULTIMO + MINUTO))


def test_ca04_sem_historico_o_ajuste_respeita_a_data_fixa_e_os_cinco_anos(
    cliente, ajustador
):
    minima, maxima = ler_limites(cliente)

    for pedir in (ajustar, voltar):
        conferir_erro(pedir(cliente, minima - MINUTO), 409)
        conferir_erro(pedir(cliente, maxima + timedelta(days=1)), 409)
    assert ajustador.chamadas == []

    conferir_sucesso(ajustar(cliente, minima + timedelta(days=1)))
    assert ajustador.chamadas == [[escrever(minima + timedelta(days=1))]]


NOVAS_INVALIDAS = {
    "vazia": "",
    "nula": None,
    "numero": 20270211,
    "lista": ["2027-02-11T07:30"],
    "so_data": "2027-02-11",
    "com_segundos": "2027-02-11T07:30:00",
    "com_utc": "2027-02-11T07:30Z",
    "com_fuso": "2027-02-11T07:30-03:00",
    "com_espaco_no_meio": "2027-02-11 07:30",
    "sem_zeros": "2027-2-11T7:30",
    "semana_iso": "2027-W06-4T07:30",
    "sem_separador": "20270211T0730",
    "ordem_brasileira": "11/02/2027 07:30",
    "algarismos_de_outra_escrita": "２０２７-02-11T07:30",
    "espaco_no_fim": "2027-02-11T07:30 ",
    "quebra_de_linha_no_fim": "2027-02-11T07:30\n",
    "comando_junto": "2027-02-11T07:30; touch invadido",
    "opcao": "--help",
    "31_de_fevereiro": "2027-02-31T07:30",
    "29_de_fevereiro_em_ano_comum": "2027-02-29T07:30",
    "mes_13": "2027-13-01T07:30",
    "dia_zero": "2027-03-00T07:30",
    "hora_24": "2027-02-11T24:00",
    "minuto_60": "2027-02-11T07:60",
}


@pytest.mark.parametrize("nova", NOVAS_INVALIDAS.values(), ids=NOVAS_INVALIDAS)
def test_ca04_ajuste_em_formato_invalido_da_400_e_o_relogio_nao_muda(
    caminho, cliente, ajustador, nova
):
    registrar_em(caminho, ULTIMO)

    conferir_erro(ajustar(cliente, nova), 400)

    assert ajustador.chamadas == []
    conferir_travado(cliente)


@pytest.mark.parametrize(
    ("corpo", "tipo"),
    [
        ('{"nova": ', "application/json"),
        ("", "application/json"),
        ("null", "application/json"),
        ('["2027-02-11T07:30"]', "application/json"),
        ("{}", "application/json"),
        ('{"nova": "2027-02-11T07:30"}', "text/plain"),
        ("nova=2027-02-11T07:30", "application/x-www-form-urlencoded"),
    ],
    ids=["quebrado", "vazio", "nulo", "lista", "sem_nova", "texto", "formulario"],
)
def test_ca04_corpo_invalido_da_400_e_o_relogio_nao_muda(
    caminho, cliente, ajustador, corpo, tipo
):
    registrar_em(caminho, ULTIMO)

    conferir_erro(
        cliente.post("/api/relogio/ajustar", data=corpo, content_type=tipo), 400
    )

    assert ajustador.chamadas == []


@TIPOS_RECUSADOS
def test_ca04_ajustar_sem_ser_em_json_da_400_e_o_relogio_nao_muda(
    cliente, ajustador, tipo
):
    corpo = None if tipo is None else json.dumps({"nova": escrever(AGORA)})

    conferir_erro(
        cliente.post("/api/relogio/ajustar", data=corpo, content_type=tipo), 400
    )

    assert ajustador.chamadas == []


@pytest.mark.parametrize(
    "valor", ["true", "", 1, 0, None, [], {}, [True]],
    ids=["texto", "vazio", "um", "zero", "nulo", "lista", "objeto", "lista_com_sim"],
)
@pytest.mark.parametrize(
    "nova", [AGORA, ULTIMO - timedelta(days=1)], ids=["sem_volta", "volta"]
)
def test_ca04_confirmar_volta_que_nao_e_booleano_da_400(
    caminho, cliente, ajustador, valor, nova
):
    registrar_em(caminho, ULTIMO)

    conferir_erro(ajustar(cliente, nova, confirmar_volta=valor), 400)

    assert ajustador.chamadas == []
    conferir_travado(cliente)


# --- CA-05: ajuste válido ------------------------------------------------


def test_ca05_ajuste_valido_chama_o_script_com_a_data_e_libera(
    caminho, cliente, hora, ajustador
):
    registrar_em(caminho, ULTIMO - timedelta(days=1))
    executar(caminho, "UPDATE registro SET matricula = 'FICT0102'")
    hora["agora"] = SEM_BATERIA
    assert ler_relogio(cliente)["pode_confirmar"] is False

    conferir_sucesso(ajustar(cliente, "2027-02-11T07:05"))

    # Um argumento só, sem nada a mais.
    assert ajustador.chamadas == [["2027-02-11T07:05"]]
    hora["agora"] = datetime(2027, 2, 11, 7, 5, 1, tzinfo=FORTALEZA)
    conferir_liberado(cliente)
    assert ler_registros(caminho)[-1]["data"] == "2027-02-11"


def test_ca05_ajuste_vale_depois_de_reiniciar_o_servico_e_nao_depois_de_religar(
    cliente, ligar, boot
):
    conferir_sucesso(ajustar(cliente, AGORA))
    assert ler_relogio(ligar())["confirmado"] is True

    boot["id"] = "22222222-bbbb-4bbb-8bbb-222222222222"

    conferir_travado(ligar())


@pytest.mark.parametrize(
    "nova", [ULTIMO, ULTIMO + CENTO_E_VINTE_DIAS], ids=["minima", "maxima"]
)
def test_ca05_ajuste_aceita_os_proprios_limites(caminho, cliente, ajustador, nova):
    registrar_em(caminho, ULTIMO)

    conferir_sucesso(ajustar(cliente, nova))

    assert ajustador.chamadas == [[escrever(nova)]]


def test_ca05_ajuste_aceita_29_de_fevereiro_em_ano_bissexto(
    caminho, cliente, ajustador
):
    registrar_em(caminho, datetime(2028, 2, 1, 12, 0, tzinfo=FORTALEZA))

    conferir_sucesso(ajustar(cliente, "2028-02-29T07:30"))

    assert ajustador.chamadas == [["2028-02-29T07:30"]]


def test_ca05_ajustar_de_novo_responde_409_e_nao_chama_o_script(cliente, ajustador):
    conferir_sucesso(ajustar(cliente, AGORA))

    conferir_erro(ajustar(cliente, AGORA + MINUTO), 409)

    assert len(ajustador.chamadas) == 1


def test_ca05_sucesso_devolve_a_situacao_com_a_hora_ja_ajustada(
    cliente, ajustador, monkeypatch
):
    rotas = importlib.import_module("refeitorio_terminal.rotas")
    # O relógio só muda quando o script é chamado, como no aparelho.
    monkeypatch.setattr(
        rotas, "agora", lambda: AGORA if ajustador.chamadas else SEM_BATERIA
    )

    corpo = conferir_situacao(ajustar(cliente, AGORA))

    conferir_instante(corpo["agora"], AGORA)
    assert corpo == ler_relogio(cliente)


@pytest.mark.parametrize("como_texto", [False, True], ids=["lista", "texto"])
def test_ca05_ajustar_pela_funcao_vale_para_as_rotas(
    caminho, cliente, modulo, ajustador, como_texto
):
    comando = str(ajustador.caminho) if como_texto else [str(ajustador.caminho)]

    modulo.ajustar(str(caminho), escrever(AGORA), SEM_BATERIA, comando)

    assert ajustador.chamadas == [[escrever(AGORA)]]
    conferir_liberado(cliente)


def test_ca05_comando_padrao_usa_sudo_sem_senha(caminho, boot, hora, sudo):
    from refeitorio_terminal import criar_app

    app = criar_app({"TERMINAL_BANCO": str(caminho)})
    comando = app.config["TERMINAL_AJUSTAR_RELOGIO"]
    comando = comando.split() if isinstance(comando, str) else list(comando)
    # Conferido antes do pedido: só `sudo` sem caminho cai no substituto do PATH.
    assert comando == ["sudo", "-n", "/usr/local/sbin/ajustar-relogio"]

    conferir_sucesso(ajustar(app.test_client(), AGORA))

    assert sudo.chamadas == [
        ["-n", "/usr/local/sbin/ajustar-relogio", escrever(AGORA)]
    ]


def test_ca05_comando_do_ambiente_e_texto_separado_por_espacos(
    caminho, boot, hora, ajustador, monkeypatch
):
    from refeitorio_terminal import criar_app

    monkeypatch.setenv("TERMINAL_AJUSTAR_RELOGIO", f"{ajustador.caminho} -n outro")
    cliente = criar_app({"TERMINAL_BANCO": str(caminho)}).test_client()

    conferir_sucesso(ajustar(cliente, AGORA))

    assert ajustador.chamadas == [["-n", "outro", escrever(AGORA)]]


def test_ca05_comando_e_chamado_sem_shell(boot, ligar, ajustador, tmp_path):
    invadido = tmp_path / "invadido"
    cliente = ligar(TERMINAL_AJUSTAR_RELOGIO=f"{ajustador.caminho} ; touch {invadido}")

    conferir_sucesso(ajustar(cliente, AGORA))

    assert ajustador.chamadas == [[";", "touch", str(invadido), escrever(AGORA)]]
    assert not invadido.exists()


# --- CA-06: o script falhou ----------------------------------------------


@pytest.mark.parametrize("codigo", [1, 2, 127])
def test_ca06_script_com_erro_responde_503_e_continua_travado(
    cliente, ajustador, codigo
):
    ajustador.responder(f"echo 'falha simulada' >&2; exit {codigo}")

    conferir_erro(ajustar(cliente, AGORA), 503)

    assert len(ajustador.chamadas) == 1
    conferir_travado(cliente)
    # Depois da falha, dá para tentar de novo.
    ajustador.responder("exit 0")
    conferir_sucesso(ajustar(cliente, AGORA))
    conferir_liberado(cliente)


def test_ca06_script_que_nao_existe_responde_503_e_continua_travado(
    boot, ligar, tmp_path
):
    cliente = ligar(TERMINAL_AJUSTAR_RELOGIO=[str(tmp_path / "nao-existe")])

    conferir_erro(ajustar(cliente, AGORA), 503)

    conferir_travado(cliente)


@pytest.mark.parametrize("encerra", [True, False], ids=["encerra", "sem_permissao"])
def test_ca06_script_preso_responde_503_depois_de_30_segundos(
    cliente, ajustador, monkeypatch, encerra
):
    # Os 30 segundos viram meio: o teste confere o limite pedido, sem esperar.
    limites = []

    def encurtar(original):
        def esperar_menos(processo, *argumentos, timeout=None, **opcoes):
            if timeout is not None:
                limites.append(timeout)
                timeout = min(timeout, 0.5)
            return original(processo, *argumentos, timeout=timeout, **opcoes)

        return esperar_menos

    for nome in ("communicate", "wait"):
        original = getattr(subprocess.Popen, nome)
        monkeypatch.setattr(subprocess.Popen, nome, encurtar(original))
    if not encerra:
        # O script roda como root, e o Flask não.
        def recusar(processo, *argumentos):
            raise PermissionError(1, "falha simulada")

        for nome in ("kill", "terminate", "send_signal"):
            monkeypatch.setattr(subprocess.Popen, nome, recusar)
    ajustador.responder("exec sleep 2")

    resposta = ajustar(cliente, AGORA)

    conferir_erro(resposta, 503)
    assert max(limites) == 30
    conferir_travado(cliente)


# --- CA-07: o script -----------------------------------------------------


@pytest.fixture
def timedatectl(tmp_path):
    return Substituto(tmp_path / "sistema", "timedatectl")


def copiar_script(timedatectl):
    """Cópia do script em que todo `timedatectl` é o substituto."""
    assert SCRIPT.is_file(), f"falta criar {SCRIPT.relative_to(PASTA_TERMINAL)}"
    texto = SCRIPT.read_text()
    assert re.match(r"#!/bin/sh\b", texto), "o script não é em sh"
    assert re.search(r"/usr/bin/timedatectl\b", texto), "sem caminho fixo"
    comandos = re.sub(r"^\s*#.*$", "", texto, flags=re.MULTILINE)
    # Nada mais aqui pode mudar o relógio da máquina que roda os testes.
    proibido = re.search(
        r"\b(sudo|hwclock|busctl|systemctl)\b|\bdate\b[^\n]*\s(-\w*s|--set)",
        comandos,
    )
    assert proibido is None, f"comando proibido no teste: {proibido.group()}"

    copia = timedatectl.caminho.parent / "ajustar-relogio"
    copia.write_text(
        re.sub(r"[\w./-]*\btimedatectl\b", str(timedatectl.caminho), texto)
    )
    copia.chmod(0o755)
    return copia


@pytest.fixture
def abrir_script(tmp_path):
    abertos = []

    def abrir(timedatectl, *argumentos):
        copia = copiar_script(timedatectl)
        pasta = tmp_path / "execucao"
        pasta.mkdir(exist_ok=True)
        processo = subprocess.Popen(
            [str(copia), *argumentos], cwd=pasta, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        )
        abertos.append(processo)
        return processo

    yield abrir

    for processo in abertos:
        if processo.poll() is None:
            processo.kill()
        processo.wait(timeout=PRAZO)
        processo.stderr.close()


@pytest.fixture
def rodar_script(tmp_path, abrir_script, timedatectl):
    def rodar(*argumentos):
        processo = abrir_script(timedatectl, *argumentos)
        _, erros = processo.communicate(timeout=PRAZO)
        assert list((tmp_path / "execucao").iterdir()) == [], "o argumento foi executado"
        return subprocess.CompletedProcess(
            argumentos, processo.returncode, stderr=erros
        )

    return rodar


def ler_mudancas(timedatectl):
    """Só o que muda o relógio, sem as opções que começam com `--`."""
    mudancas = []
    for chamada in timedatectl.chamadas:
        comando, *valores = [parte for parte in chamada if not parte.startswith("--")]
        if comando.startswith("set-"):
            mudancas.append((comando, *valores))
    return mudancas


def conferir_ntp(mudanca, ligado):
    aceitos = ("true", "1", "yes", "on") if ligado else ("false", "0", "no", "off")
    comando, valor = mudanca
    assert comando == "set-ntp"
    assert valor in aceitos


@pytest.mark.parametrize(
    "data",
    [
        "2027-02-10T07:30",
        # 08 e 09 são octais inválidos na conta do sh.
        "2027-08-09T08:09",
        "2028-02-29T00:00",
        "2027-04-30T12:00",
        "2026-12-31T23:59",
    ],
)
def test_ca07_script_desliga_a_hora_automatica_ajusta_e_religa(
    rodar_script, timedatectl, data
):
    resultado = rodar_script(data)

    assert resultado.returncode == 0, resultado.stderr
    desligar, mudar, religar = ler_mudancas(timedatectl)
    conferir_ntp(desligar, False)
    assert mudar in (
        ("set-time", data.replace("T", " ")),
        ("set-time", data.replace("T", " ") + ":00"),
    )
    conferir_ntp(religar, True)


ARGUMENTOS_RECUSADOS = {
    "nenhum": [],
    "vazio": [""],
    "dois": ["2027-02-10T07:30", "2027-02-10T07:30"],
    "data_e_hora_separadas": ["2027-02-10", "07:30"],
    "31_de_fevereiro": ["2027-02-31T07:30"],
    "29_de_fevereiro_em_ano_comum": ["2027-02-29T07:30"],
    "29_de_fevereiro_em_2100": ["2100-02-29T07:30"],
    "31_de_abril": ["2027-04-31T07:30"],
    "mes_zero": ["2027-00-10T07:30"],
    "mes_13": ["2027-13-10T07:30"],
    "dia_zero": ["2027-02-00T07:30"],
    "dia_32": ["2027-01-32T07:30"],
    "hora_24": ["2027-02-10T24:00"],
    "minuto_60": ["2027-02-10T07:60"],
    "so_data": ["2027-02-10"],
    "com_segundos": ["2027-02-10T07:30:00"],
    "com_utc": ["2027-02-10T07:30Z"],
    "com_fuso": ["2027-02-10T07:30-03:00"],
    "sem_zeros": ["2027-2-10T7:30"],
    "letra_no_lugar_de_numero": ["2027-02-1aT07:30"],
    "coringa": ["????-??-??T??:??"],
    "texto_que_o_date_entende": ["tomorrow"],
    "espaco_no_meio": ["2027-02-10 07:30"],
    "espaco_no_inicio": [" 2027-02-10T07:30"],
    "espaco_no_fim": ["2027-02-10T07:30 "],
    "ponto_e_virgula": ["2027-02-10T07:30;touch invadido"],
    "e_comercial": ["2027-02-10T07:30&&touch invadido"],
    "substituicao": ["$(touch invadido)"],
    "crase": ["`touch invadido`"],
    "conta_do_sh": ["2027-02-10T07:$((30))"],
    "quebra_no_inicio": ["\n2027-02-10T07:30"],
    "quebra_no_fim": ["2027-02-10T07:30\n"],
    # Quem confere linha por linha aceita estes.
    "segunda_linha": ["2027-02-10T07:30\nset-ntp false"],
    "primeira_linha": ["touch invadido\n2027-02-10T07:30"],
    "opcao_curta": ["-s"],
    "opcao_longa": ["--help"],
    "opcao_com_data": ["--set=2027-02-10T07:30"],
    "fim_das_opcoes": ["--", "2027-02-10T07:30"],
    "comando_do_timedatectl": ["set-ntp", "false"],
}


@pytest.mark.parametrize(
    "argumentos", ARGUMENTOS_RECUSADOS.values(), ids=ARGUMENTOS_RECUSADOS
)
def test_ca07_script_recusa_sem_chamar_o_timedatectl(
    rodar_script, timedatectl, argumentos
):
    resultado = rodar_script(*argumentos)

    assert resultado.returncode != 0
    assert timedatectl.chamadas == []


SO_AO_DESLIGAR = (
    'case "$*" in *set-ntp*false|*set-ntp*0|*set-ntp*no|*set-ntp*off) {} ;; esac'
)
SO_AO_RELIGAR = 'case "$*" in *set-ntp*true|*set-ntp*1|*set-ntp*yes|*set-ntp*on) {} ;; esac'


def test_ca07_falha_so_ao_religar_avisa_e_sai_com_0(rodar_script, timedatectl):
    timedatectl.responder(SO_AO_RELIGAR.format("exit 1"))

    resultado = rodar_script("2027-02-10T07:30")

    # A data já está certa: o terminal pode ser liberado.
    assert resultado.returncode == 0
    assert resultado.stderr.strip()
    assert [comando for comando, *_ in ler_mudancas(timedatectl)][:2] == [
        "set-ntp", "set-time"
    ]


def test_ca07_falha_ao_desligar_avisa_e_ajusta_assim_mesmo(rodar_script, timedatectl):
    # Como num aparelho sem serviço de hora automática.
    timedatectl.responder(SO_AO_DESLIGAR.format("exit 1"))

    resultado = rodar_script("2027-02-10T07:30")

    assert resultado.returncode == 0
    assert resultado.stderr.strip()
    desligar, (comando, _), religar = ler_mudancas(timedatectl)
    conferir_ntp(desligar, False)
    assert comando == "set-time"
    conferir_ntp(religar, True)


# --- CA-07: recusas e chamadas presas ------------------------------------

NO_AJUSTE = 'case "$*" in *set-time*) {} ;; esac'
# Mensagem do systemd até a versão 255, com a hora automática ainda parando.
RECUSAR = "echo 'Previous request is not finished, refusing.' >&2; exit 1"
PRESO = "exec sleep 60"
# Nem o SIGTERM encerra: o `sleep` herda o sinal ignorado.
SURDO = "trap '' TERM; exec sleep 60"
# Conta as chamadas de set-time num arquivo ao lado do substituto.
CONTAR = 'echo x >> "$0.vezes"; vezes=$(wc -l < "$0.vezes")'
# Segundos, com casas, desde o primeiro set-time.
CRONOMETRAR = (
    'agora=$(date +%s%3N); [ -f "$0.inicio" ] || echo "$agora" > "$0.inicio"; '
    'passou=$((agora - $(cat "$0.inicio")))'
)

DEMORADOS = {
    "recusa_3_vezes": NO_AJUSTE.format(f"{CONTAR}; [ $vezes -gt 3 ] || {{ {RECUSAR}; }}"),
    "recusa_sempre": NO_AJUSTE.format(RECUSAR),
    "recusa_sempre_e_demora": NO_AJUSTE.format(f"sleep 2; {RECUSAR}"),
    "recusa_sempre_e_nao_religa": "\n".join(
        [NO_AJUSTE.format(RECUSAR), SO_AO_RELIGAR.format("exit 1")]
    ),
    "recusa_sempre_e_nao_desliga": "\n".join(
        [SO_AO_DESLIGAR.format("exit 1"), NO_AJUSTE.format(RECUSAR)]
    ),
    "ajuste_preso": NO_AJUSTE.format(PRESO),
    "ajuste_surdo": NO_AJUSTE.format(SURDO),
    "recusa_e_depois_prende": NO_AJUSTE.format(
        f"{CONTAR}; [ $vezes -gt 1 ] || {{ {RECUSAR}; }}; {PRESO}"
    ),
    "ajuste_lento": NO_AJUSTE.format("sleep 3"),
    "religar_preso": SO_AO_RELIGAR.format(PRESO),
    "tudo_preso": SURDO,
    # O caso mais longo: recusa quase até o fim e prende na última tentativa.
    "recusa_e_prende_no_fim": "\n".join(
        [
            NO_AJUSTE.format(
                f"{CRONOMETRAR}; [ $passou -ge 9000 ] || {{ {RECUSAR}; }}"
            ),
            SURDO,
        ]
    ),
}


@pytest.fixture(scope="module")
def demorados(tmp_path_factory):
    """Roda todos ao mesmo tempo, para a espera ser só a do mais longo."""
    pasta = tmp_path_factory.mktemp("demorados")
    falsos = {
        nome: Substituto(pasta / nome, "timedatectl", corpo)
        for nome, corpo in DEMORADOS.items()
    }
    # Todos escritos antes de rodar o primeiro: um processo criado no meio da
    # escrita herda o arquivo aberto, e executá-lo dá "Text file busy".
    copias = {nome: copiar_script(falso) for nome, falso in falsos.items()}

    def rodar(nome):
        erros = pasta / nome / "erros"
        inicio = time.monotonic()
        # Em arquivo: quem ficasse preso seguraria um pipe aberto.
        with erros.open("w") as saida:
            try:
                codigo = subprocess.run(
                    [str(copias[nome]), "2027-02-10T07:30"], cwd=pasta / nome, timeout=35,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=saida,
                ).returncode
            except subprocess.TimeoutExpired:
                codigo = None
        return {
            "codigo": codigo,
            "duracao": time.monotonic() - inicio,
            "erros": erros.read_text().strip(),
            "mudancas": ler_mudancas(falsos[nome]),
        }

    with ThreadPoolExecutor(len(DEMORADOS)) as executor:
        return dict(zip(DEMORADOS, executor.map(rodar, DEMORADOS)))


def conferir_erro_do_script(caso):
    assert caso["codigo"] is not None, "o script não terminou"
    assert caso["codigo"] != 0


def conferir_ajustes(caso):
    """Desliga, tenta sempre a mesma data e religa uma vez. Devolve as tentativas."""
    desligar, *ajustes, religar = caso["mudancas"]
    conferir_ntp(desligar, False)
    conferir_ntp(religar, True)
    assert set(ajustes) in (
        {("set-time", "2027-02-10 07:30")}, {("set-time", "2027-02-10 07:30:00")}
    )
    return len(ajustes)


def test_ca07_ajuste_recusado_no_comeco_e_repetido_ate_ser_aceito(demorados):
    caso = demorados["recusa_3_vezes"]

    assert caso["codigo"] == 0, caso["erros"]
    assert conferir_ajustes(caso) == 4
    assert caso["duracao"] < 10


@pytest.mark.parametrize(
    ("nome", "tentativas"),
    [
        # Pausa curta, mas sem ocupar o processador o tempo todo.
        ("recusa_sempre", range(5, 111)),
        ("recusa_sempre_e_nao_religa", range(5, 111)),
        ("recusa_sempre_e_nao_desliga", range(5, 111)),
        # O tempo de cada recusa também conta nos 10 segundos.
        ("recusa_sempre_e_demora", range(2, 7)),
    ],
)
def test_ca07_ajuste_sempre_recusado_desiste_em_10_segundos_religa_e_da_erro(
    demorados, nome, tentativas
):
    caso = demorados[nome]

    conferir_erro_do_script(caso)
    assert conferir_ajustes(caso) in tentativas
    assert 8 <= caso["duracao"] <= 14
    assert caso["erros"]


@pytest.mark.parametrize(
    ("nome", "tentativas"),
    [("ajuste_preso", 1), ("ajuste_surdo", 1), ("recusa_e_depois_prende", 2)],
)
def test_ca07_ajuste_preso_e_interrompido_em_5_segundos_e_nao_repete(
    demorados, nome, tentativas
):
    caso = demorados[nome]

    conferir_erro_do_script(caso)
    assert conferir_ajustes(caso) == tentativas
    assert caso["duracao"] < 10


def test_ca07_ajuste_lento_dentro_do_limite_e_aceito(demorados):
    caso = demorados["ajuste_lento"]

    assert caso["codigo"] == 0, caso["erros"]
    assert conferir_ajustes(caso) == 1


def test_ca07_religar_preso_e_interrompido_avisa_e_sai_com_0(demorados):
    caso = demorados["religar_preso"]

    assert caso["codigo"] == 0
    assert caso["erros"]
    assert conferir_ajustes(caso) == 1
    assert caso["duracao"] < 10


@pytest.mark.parametrize("nome", ["tudo_preso", "recusa_e_prende_no_fim"])
def test_ca07_no_pior_caso_o_script_termina_em_menos_de_30_segundos(demorados, nome):
    caso = demorados[nome]

    conferir_erro_do_script(caso)
    assert caso["duracao"] < 30
    tentativas = conferir_ajustes(caso)
    assert tentativas == 1 if nome == "tudo_preso" else tentativas > 1


@pytest.mark.parametrize("sinal", [signal.SIGTERM, signal.SIGHUP])
def test_ca07_sinal_na_pausa_entre_tentativas_religa_e_para_de_tentar(
    abrir_script, timedatectl, tmp_path, sinal
):
    timedatectl.responder(NO_AJUSTE.format(RECUSAR))
    processo = abrir_script(timedatectl, "2027-02-10T07:30")
    sem_saida = tmp_path / "sem-saida.log"
    sem_saida.touch()
    esperar(
        lambda: len(ler_mudancas(timedatectl)) >= 2, processo, sem_saida,
        "chamar o set-time",
    )
    # A recusa é imediata: logo depois dela, o script está na pausa.
    time.sleep(0.1)
    assert processo.poll() is None, "o script terminou sem repetir o ajuste"

    processo.send_signal(sinal)
    inicio = time.monotonic()
    processo.wait(timeout=PRAZO)

    assert time.monotonic() - inicio < 4
    assert processo.returncode != 0
    mudancas = ler_mudancas(timedatectl)
    conferir_ntp(mudancas[0], False)
    conferir_ntp(mudancas[-1], True)
    assert [comando for comando, _ in mudancas].count("set-ntp") == 2


@pytest.mark.parametrize("sinal", [signal.SIGTERM, signal.SIGHUP])
def test_ca07_interrompido_no_meio_religa_a_hora_automatica_antes_de_sair(
    abrir_script, timedatectl, tmp_path, sinal
):
    timedatectl.responder('case "$*" in *set-time*) exec sleep 1 ;; esac')
    processo = abrir_script(timedatectl, "2027-02-10T07:30")
    sem_saida = tmp_path / "sem-saida.log"
    sem_saida.touch()
    esperar(
        lambda: len(ler_mudancas(timedatectl)) == 2, processo, sem_saida,
        "chamar o set-time",
    )

    processo.send_signal(sinal)
    processo.wait(timeout=PRAZO)

    mudancas = ler_mudancas(timedatectl)
    conferir_ntp(mudancas[0], False)
    conferir_ntp(mudancas[-1], True)


# --- CA-09: voltar a data ------------------------------------------------

ENGANO = ULTIMO + timedelta(days=60)
CERTA = ULTIMO + timedelta(days=1)


@pytest.fixture
def enganado(caminho, cliente, hora):
    """Um registro de antes, dois na data adiantada e o aparelho religado."""
    registrar_em(caminho, ULTIMO, enviado=1)
    registrar_em(caminho, ENGANO - timedelta(days=1), vai_comer=0)
    registrar_em(caminho, ENGANO, enviado=1)
    hora["agora"] = SEM_BATERIA
    return cliente


def religar(boot, hora, agora):
    boot["id"] = f"religado-em-{agora.isoformat()}"
    hora["agora"] = agora


@pytest.mark.parametrize("outros", [{}, {"confirmar_volta": False}])
@pytest.mark.parametrize("origem", [registrar_em, sincronizar_em])
def test_ca09_voltar_sem_confirmar_diz_ate_que_dia_e_nao_muda_o_relogio(
    caminho, cliente, ajustador, origem, outros
):
    origem(caminho, ENGANO)

    for nova in (ENGANO - MINUTO, CERTA, DATA_FIXA):
        conferir_pede_volta(ajustar(cliente, nova, **outros), ENGANO)

    assert ajustador.chamadas == []
    conferir_travado(cliente)
    # O aviso sozinho não guarda nada.
    assert ler_limites(cliente) == [ENGANO, ENGANO + CENTO_E_VINTE_DIAS]


@pytest.mark.parametrize("nova", [ENGANO - MINUTO, CERTA, DATA_FIXA])
@pytest.mark.parametrize("origem", [registrar_em, sincronizar_em])
def test_ca09_voltar_confirmando_ajusta_libera_e_muda_so_a_minima(
    caminho, cliente, hora, ajustador, origem, nova
):
    origem(caminho, ENGANO)

    conferir_sucesso(voltar(cliente, nova))

    assert ajustador.chamadas == [[escrever(nova)]]
    # A máxima continua contando tudo.
    assert ler_limites(cliente) == [nova, ENGANO + CENTO_E_VINTE_DIAS]
    hora["agora"] = nova + MINUTO
    conferir_liberado(cliente)


def test_ca09_voltar_nao_altera_registro_enviado_nem_sincronizacao(
    caminho, enganado
):
    # Os não enviados vão para `registro_incerto`: testes do spec 024.
    sincronizar_em(caminho, ENGANO)
    enviados = [r for r in ler_registros(caminho) if r["enviado"]]
    assert len(enviados) == 2

    conferir_pede_volta(ajustar(enganado, CERTA), ENGANO)
    conferir_sucesso(voltar(enganado, CERTA))

    assert ler_registros(caminho) == enviados
    assert consultar(
        caminho, "SELECT valor FROM configuracao WHERE chave = 'ultima_sincronizacao'"
    ) == [(ENGANO.isoformat(),)]


def test_ca09_confirmar_volta_sem_haver_volta_nao_muda_a_minima(caminho, cliente):
    registrar_em(caminho, ULTIMO)

    conferir_sucesso(voltar(cliente, ULTIMO + timedelta(days=5)))

    assert ler_limites(cliente) == [ULTIMO, ULTIMO + CENTO_E_VINTE_DIAS]


def test_ca09_voltar_pela_funcao_exige_confirmar(caminho, enganado, modulo, ajustador):
    pedido = (
        str(caminho), escrever(CERTA), SEM_BATERIA, [str(ajustador.caminho)]
    )

    with pytest.raises(Exception) as erro:
        modulo.ajustar(*pedido)
    assert erro.type.__module__ == "refeitorio_terminal.excecoes"
    assert ajustador.chamadas == []

    modulo.ajustar(*pedido, confirmar_volta=True)
    assert ajustador.chamadas == [[escrever(CERTA)]]
    assert ler_limites(enganado)[0] == CERTA


# --- CA-10: depois da volta ----------------------------------------------


def test_ca10_no_dia_seguinte_esta_certo_aparece(enganado, ligar, boot, hora):
    conferir_sucesso(voltar(enganado, CERTA))
    religar(boot, hora, CERTA + timedelta(days=1))
    cliente = ligar()

    corpo = ler_relogio(cliente)
    assert (corpo["confirmado"], corpo["pode_confirmar"]) == (False, True)
    conferir_sucesso(confirmar(cliente))

    conferir_liberado(cliente)


def test_ca10_antes_da_data_aceita_continua_sem_esta_certo(
    enganado, ligar, boot, hora
):
    conferir_sucesso(voltar(enganado, CERTA))
    religar(boot, hora, CERTA - SEGUNDO)
    cliente = ligar()

    assert ler_relogio(cliente)["pode_confirmar"] is False
    conferir_erro(confirmar(cliente), 409)
    conferir_pede_volta(ajustar(cliente, CERTA - MINUTO), CERTA)


def test_ca10_volta_com_script_falho_nao_e_guardada(
    enganado, ligar, boot, hora, ajustador
):
    ajustador.responder("exit 1")
    conferir_erro(voltar(enganado, CERTA), 503)
    conferir_travado(enganado)

    assert ler_limites(enganado) == [ENGANO, ENGANO + CENTO_E_VINTE_DIAS]
    religar(boot, hora, CERTA + timedelta(days=1))
    cliente = ligar()
    assert ler_relogio(cliente)["pode_confirmar"] is False
    ajustador.responder("exit 0")
    conferir_pede_volta(ajustar(cliente, CERTA), ENGANO)
    conferir_sucesso(voltar(cliente, CERTA))


def test_ca10_volta_nao_fica_se_a_confirmacao_nao_for_gravada(caminho, enganado):
    for operacao in ("INSERT", "UPDATE"):
        executar(
            caminho,
            f"CREATE TRIGGER falha_{operacao} AFTER {operacao} ON configuracao "
            "WHEN NEW.chave = 'relogio_confirmado' "
            "BEGIN SELECT RAISE(FAIL, 'falha simulada'); END",
        )

    conferir_erro(voltar(enganado, CERTA), 503)

    conferir_travado(enganado)
    assert ler_limites(enganado)[0] == ENGANO


def conferir_minima_nova(cliente, hora, minima):
    """O que veio depois da volta conta, mesmo anterior ao engano."""
    assert ler_limites(cliente) == [minima, ENGANO + CENTO_E_VINTE_DIAS]
    hora["agora"] = minima - SEGUNDO
    assert ler_relogio(cliente)["pode_confirmar"] is False
    conferir_erro(confirmar(cliente), 409)
    conferir_pede_volta(ajustar(cliente, minima - MINUTO), minima)
    hora["agora"] = minima + timedelta(days=1)
    conferir_sucesso(confirmar(cliente))


def test_ca10_registro_novo_depois_da_volta_sobe_a_minima(
    enganado, ligar, boot, hora
):
    conferir_sucesso(voltar(enganado, CERTA))
    novo = CERTA + timedelta(hours=1)
    hora["agora"] = novo
    conferir_liberado(enganado)
    religar(boot, hora, novo)

    conferir_minima_nova(ligar(), hora, novo)


@pytest.mark.parametrize("vai_comer", [True, False], ids=["registrar", "desfazer"])
@pytest.mark.parametrize("horas", [-1, 1], ids=["mais_cedo", "mais_tarde"])
def test_ca10_registro_refeito_no_mesmo_dia_sobe_a_minima(
    caminho, enganado, ligar, boot, hora, horas, vai_comer
):
    # Chegou de verdade o dia em que alguém já tinha registrado por engano.
    # Enviado, porque só esse continua em `registro` depois da volta (spec 024).
    executar(caminho, "UPDATE registro SET enviado = 1")
    refeito = ENGANO - timedelta(days=1) + timedelta(hours=horas)
    conferir_sucesso(voltar(enganado, CERTA))
    ids = [registro["id"] for registro in ler_registros(caminho)]
    hora["agora"] = refeito
    assert postar(enganado, ALMEIDA, vai_comer).status_code == 200
    # Feito em outra ligada, ganha `id` novo no lugar do antigo (spec 026).
    refeitos = [registro["id"] for registro in ler_registros(caminho)]
    assert len(refeitos) == len(ids) and len(set(refeitos) - set(ids)) == 1
    religar(boot, hora, refeito)

    conferir_minima_nova(ligar(), hora, refeito)


@pytest.mark.parametrize("anterior", [None, ENGANO], ids=["primeira", "substitui"])
def test_ca10_sincronizacao_nova_depois_da_volta_sobe_a_minima(
    caminho, enganado, ligar, boot, hora, anterior
):
    if anterior is not None:
        sincronizar_em(caminho, anterior)
    conferir_sucesso(voltar(enganado, CERTA))
    nova = CERTA + timedelta(hours=2)
    executar(
        caminho, "DELETE FROM configuracao WHERE chave = 'ultima_sincronizacao'"
    )
    sincronizar_em(caminho, nova)
    religar(boot, hora, nova)

    conferir_minima_nova(ligar(), hora, nova)


def test_ca10_segunda_volta_dentro_do_intervalo_da_primeira(
    caminho, enganado, ligar, boot, hora
):
    conferir_sucesso(voltar(enganado, CERTA))
    outro_engano = ENGANO - timedelta(days=20)
    registrar_em(caminho, outro_engano)
    outra_certa = CERTA + timedelta(days=3)
    religar(boot, hora, outra_certa)
    cliente = ligar()

    conferir_pede_volta(ajustar(cliente, outra_certa), outro_engano)
    conferir_sucesso(voltar(cliente, outra_certa))

    # Os dois enganos ficam de fora, não só o último.
    assert ler_limites(cliente) == [outra_certa, ENGANO + CENTO_E_VINTE_DIAS]


def test_ca10_registro_posterior_ao_engano_volta_a_contar(
    caminho, enganado, ligar, boot, hora
):
    conferir_sucesso(voltar(enganado, CERTA))
    novo = ENGANO + timedelta(days=2)
    registrar_em(caminho, novo)
    religar(boot, hora, novo - timedelta(days=1))
    cliente = ligar()

    assert ler_limites(cliente) == [novo, novo + CENTO_E_VINTE_DIAS]
    assert ler_relogio(cliente)["pode_confirmar"] is False


def test_ca10_segundo_engano_e_segunda_volta(caminho, enganado, ligar, boot, hora):
    conferir_sucesso(voltar(enganado, CERTA))
    outro_engano = ENGANO + timedelta(days=30)
    registrar_em(caminho, outro_engano)
    outra_certa = CERTA + timedelta(days=3)
    religar(boot, hora, outra_certa)
    cliente = ligar()

    conferir_pede_volta(ajustar(cliente, outra_certa), outro_engano)
    conferir_sucesso(voltar(cliente, outra_certa))

    limites = [outra_certa, outro_engano + CENTO_E_VINTE_DIAS]
    assert ler_limites(cliente) == limites
    religar(boot, hora, outra_certa + timedelta(days=1))
    assert ler_limites(ligar()) == limites
    conferir_sucesso(confirmar(cliente))


def test_ca10_voltar_mais_ainda_mantem_o_primeiro_engano_de_fora(
    enganado, ligar, boot, hora
):
    conferir_sucesso(voltar(enganado, CERTA))
    religar(boot, hora, SEM_BATERIA)
    cliente = ligar()
    mais_cedo = ULTIMO - timedelta(days=10)

    conferir_pede_volta(ajustar(cliente, mais_cedo), CERTA)
    conferir_sucesso(voltar(cliente, mais_cedo))

    assert ler_limites(cliente) == [mais_cedo, ENGANO + CENTO_E_VINTE_DIAS]


@pytest.mark.parametrize(
    ("registro", "sincronizacao"),
    [(ENGANO, ULTIMO), (ULTIMO, ENGANO), (ENGANO, ENGANO - timedelta(days=1))],
    ids=["so_o_registro", "so_a_sincronizacao", "os_dois"],
)
def test_ca10_volta_vale_para_o_registro_e_para_a_sincronizacao(
    caminho, cliente, ligar, boot, hora, registro, sincronizacao
):
    registrar_em(caminho, registro)
    sincronizar_em(caminho, sincronizacao)

    conferir_pede_volta(ajustar(cliente, CERTA), ENGANO)
    conferir_sucesso(voltar(cliente, CERTA))

    religar(boot, hora, CERTA + timedelta(days=1))
    cliente = ligar()
    assert ler_limites(cliente) == [CERTA, ENGANO + CENTO_E_VINTE_DIAS]
    conferir_sucesso(confirmar(cliente))
