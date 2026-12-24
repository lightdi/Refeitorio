"""Testes do spec 018: data e hora ao ligar, sem internet.

Nenhum teste chega ao `timedatectl` nem ao `sudo` de verdade: o comando que
ajusta é um substituto, e o script roda numa cópia que aponta para outro.
`relogio` é importado dentro das fixtures, para cada critério falhar por si.
"""

import builtins
import importlib
import io
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import pytest

from test_base_do_terminal import PASTA_TERMINAL, PRAZO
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
ULTIMO = datetime(2027, 2, 10, 12, 0, 0, tzinfo=FORTALEZA)
AGORA = ULTIMO + timedelta(days=1)
# Como liga um TV Box sem bateria no relógio.
SEM_BATERIA = datetime(1970, 1, 1, 0, 0, 30, tzinfo=timezone.utc)
CENTO_E_VINTE_DIAS = timedelta(days=120)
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
    corpo = ler_json(cliente.get("/api/relogio"))
    assert set(corpo) == {"agora", "confirmado", "pode_confirmar", "minima", "maxima"}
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


def ajustar(cliente, nova):
    if isinstance(nova, datetime):
        nova = escrever(nova)
    return cliente.post("/api/relogio/ajustar", json={"nova": nova})


def escrever(instante):
    return instante.astimezone(FORTALEZA).strftime("%Y-%m-%dT%H:%M")


def conferir_sucesso(resposta):
    # O spec não fixa o corpo da resposta.
    assert resposta.status_code in (200, 204), resposta.get_data(as_text=True)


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


def test_ca02_sem_conseguir_ler_o_boot_id_conta_como_nao_confirmado(
    ligar, modulo, monkeypatch
):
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
    confirmar(cliente)
    conferir_travado(cliente)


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
    hora["agora"] = ULTIMO + CENTO_E_VINTE_DIAS + SEGUNDO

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


def test_ca03_registro_anterior_a_data_fixa_nao_baixa_a_minima(caminho, cliente):
    data_fixa, _ = ler_limites(cliente)

    registrar_em(caminho, data_fixa - timedelta(days=30))

    assert ler_limites(cliente)[0] == data_fixa


# --- CA-04: ajuste recusado ----------------------------------------------


@pytest.mark.parametrize("origem", [registrar_em, sincronizar_em])
@pytest.mark.parametrize(
    "nova",
    [
        ULTIMO - MINUTO,
        ULTIMO - timedelta(days=1),
        ULTIMO + CENTO_E_VINTE_DIAS + MINUTO,
        ULTIMO + timedelta(days=365),
    ],
    ids=["minuto_antes", "vespera", "minuto_depois", "ano_errado"],
)
def test_ca04_ajuste_fora_dos_limites_e_recusado_e_o_relogio_nao_muda(
    caminho, cliente, ajustador, origem, nova
):
    origem(caminho, ULTIMO)

    conferir_erro(ajustar(cliente, nova), 409)

    assert ajustador.chamadas == []
    conferir_travado(cliente)


def test_ca04_ajuste_para_o_mesmo_minuto_antes_do_registro_e_recusado(
    caminho, cliente, ajustador
):
    # O registro foi às 12:00:30; o ajuste para 12:00 vale 12:00:00.
    registrar_em(caminho, ULTIMO + timedelta(seconds=30))

    conferir_erro(ajustar(cliente, ULTIMO), 409)

    assert ajustador.chamadas == []
    conferir_sucesso(ajustar(cliente, ULTIMO + MINUTO))


def test_ca04_sem_historico_o_ajuste_respeita_a_data_fixa_e_os_cinco_anos(
    cliente, ajustador
):
    minima, maxima = ler_limites(cliente)

    conferir_erro(ajustar(cliente, minima - timedelta(days=1)), 409)
    conferir_erro(ajustar(cliente, maxima + timedelta(days=1)), 409)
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


def test_ca05_registro_no_futuro_por_engano_ainda_deixa_ajustar(
    caminho, cliente, hora, ajustador
):
    # O contrato não deixa voltar à data certa, mas o terminal não fica sem saída.
    engano = ULTIMO + timedelta(days=4 * 365)
    registrar_em(caminho, engano)

    conferir_travado(cliente)
    assert ler_relogio(cliente)["pode_confirmar"] is False
    assert ler_limites(cliente) == [engano, engano + CENTO_E_VINTE_DIAS]
    conferir_sucesso(ajustar(cliente, engano + MINUTO))

    assert ajustador.chamadas == [[escrever(engano + MINUTO)]]
    hora["agora"] = engano + MINUTO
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


def test_ca06_script_preso_e_interrompido_pelo_tempo_limite(cliente, ajustador):
    # O spec não fixa o limite: basta ser bem menor que a espera do script.
    ajustador.responder("exec sleep 60")
    inicio = time.monotonic()

    resposta = ajustar(cliente, AGORA)

    assert time.monotonic() - inicio < 50
    conferir_erro(resposta, 503)
    conferir_travado(cliente)


# --- CA-07: o script -----------------------------------------------------


@pytest.fixture
def timedatectl(tmp_path):
    return Substituto(tmp_path / "sistema", "timedatectl")


@pytest.fixture
def rodar_script(tmp_path, timedatectl):
    """Roda uma cópia do script em que todo `timedatectl` é o substituto."""

    def rodar(*argumentos):
        assert SCRIPT.is_file(), f"falta criar {SCRIPT.relative_to(PASTA_TERMINAL)}"
        texto = SCRIPT.read_text()
        assert re.match(r"#!/bin/sh\b", texto), "o script não é em sh"
        assert re.search(r"/usr/bin/timedatectl\b", texto), "sem caminho fixo"
        comandos = re.sub(r"^\s*#.*$", "", texto, flags=re.MULTILINE)
        # Nada mais aqui pode mudar o relógio da máquina que roda os testes.
        proibido = re.search(
            r"\b(sudo|hwclock|busctl)\b|\bdate\b[^\n]*\s(-\w*s|--set)", comandos
        )
        assert proibido is None, f"comando proibido no teste: {proibido.group()}"

        copia = tmp_path / "ajustar-relogio"
        copia.write_text(
            re.sub(r"[\w./-]*\btimedatectl\b", str(timedatectl.caminho), texto)
        )
        copia.chmod(0o755)
        pasta = tmp_path / "execucao"
        pasta.mkdir(exist_ok=True)
        resultado = subprocess.run(
            [str(copia), *argumentos], cwd=pasta, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=PRAZO,
        )
        assert list(pasta.iterdir()) == [], "o argumento foi executado"
        return resultado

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


def test_ca07_falha_no_ajuste_religa_a_hora_automatica_e_sai_com_erro(
    rodar_script, timedatectl
):
    timedatectl.responder('case "$*" in *set-time*) exit 1 ;; esac')

    resultado = rodar_script("2027-02-10T07:30")

    assert resultado.returncode != 0
    mudancas = ler_mudancas(timedatectl)
    assert "set-time" in [comando for comando, *_ in mudancas]
    conferir_ntp(mudancas[0], False)
    conferir_ntp(mudancas[-1], True)


def test_ca07_falha_ao_desligar_a_hora_automatica_sai_com_erro(
    rodar_script, timedatectl
):
    timedatectl.responder('case "$*" in *set-ntp*) exit 1 ;; esac')

    assert rodar_script("2027-02-10T07:30").returncode != 0
