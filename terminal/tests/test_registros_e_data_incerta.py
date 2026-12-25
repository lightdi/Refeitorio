"""Testes do spec 024: preparo dos registros e data incerta.

As proteções do spec 018 valem aqui: a fixture `sudo` é automática, e o comando
que ajusta o relógio é sempre um substituto. Todos os alunos são inventados.
"""

import importlib
import sqlite3
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from itertools import count
from pathlib import Path

import pytest

from test_data_ao_ligar import (  # noqa: F401 (as fixtures são usadas pelo nome)
    AGORA,
    CENTO_E_VINTE_DIAS,
    DATA_FIXA,
    FORTALEZA,
    MINUTO,
    SEGUNDO,
    SEM_BATERIA,
    ULTIMO,
    ajustador,
    ajustar,
    boot,
    caminho,
    cliente,
    conferir_liberado,
    conferir_pede_volta,
    conferir_sucesso,
    conferir_travado,
    confirmar,
    escrever,
    hora,
    ler_limites,
    ler_relogio,
    ligar,
    modulo,
    registrar_em,
    religar,
    sincronizar_em,
    sudo,
    voltar,
)
from test_registro_do_aluno import (
    ALMEIDA,
    BARBOSA,
    PRAZO,
    conferir_erro,
    conferir_instante,
    consultar,
    executar,
    inserir,
    postar,
    situacoes,
)

UM_DIA = timedelta(days=1)
# O exemplo do CA-01: alguém confirmou 24/01 quando ainda era 15/12.
ENGANO = datetime(2027, 1, 24, 12, 0, tzinfo=FORTALEZA)
CERTA = datetime(2026, 12, 15, 12, 0, tzinfo=FORTALEZA)
PARADO = ULTIMO + timedelta(days=121)
# 5 anos têm de 1825 a 1827 dias: estes ficam com folga dos dois lados.
DENTRO_DE_5_ANOS = timedelta(days=1825)
ALEM_DE_5_ANOS = timedelta(days=1828)

COLUNAS = (
    "id", "matricula", "turma_id", "data", "refeicao", "tipo", "vai_comer",
    "registrado_em", "enviado", "boot_id", "segundos_ligado",
)


# --- Apoio ---------------------------------------------------------------


def ler(caminho, tabela):
    linhas = consultar(
        caminho, f"SELECT {', '.join(COLUNAS)} FROM {tabela} ORDER BY registrado_em, id"
    )
    return [dict(zip(COLUNAS, linha)) for linha in linhas]


def ler_tudo(caminho):
    return ler(caminho, "registro"), ler(caminho, "registro_incerto")


def ids(registros):
    return {registro["id"] for registro in registros}


def conferir_pede_parada(resposta, ate=None):
    assert resposta.status_code == 409, resposta.get_data(as_text=True)
    corpo = resposta.get_json()
    assert set(corpo) == {"erro", "precisa_confirmar", "motivo", "ate"}
    assert corpo["precisa_confirmar"] is True
    assert corpo["motivo"] == "parada_longa"
    assert isinstance(corpo["erro"], str) and corpo["erro"].strip()
    if ate is not None:
        conferir_instante(corpo["ate"], ate)


def religar_em(boot, hora, instante):  # noqa: F811
    """O `religar` do 018 repete o `boot_id` quando a hora se repete."""
    religar(boot, hora, instante)
    boot["id"] = str(uuid.uuid4())


def fazer_falhar(caminho, operacao, tabela, quando=""):
    """Com FAIL, o que já mudou só volta atrás se a transação for desfeita."""
    executar(
        caminho,
        f"CREATE TRIGGER falha_{operacao}_{tabela} AFTER {operacao} ON {tabela} "
        f"{quando} BEGIN SELECT RAISE(FAIL, 'falha simulada'); END",
    )


@pytest.fixture
def tempo(modulo, monkeypatch):  # noqa: F811
    """Troca o tempo desde que o aparelho ligou, em `tempo["segundos"]`."""
    atual = {"segundos": 61.5}
    # Sem raising=False: a função está no contrato.
    monkeypatch.setattr(modulo, "ler_tempo_ligado", lambda: atual["segundos"])
    return atual


@pytest.fixture
def colega(caminho):  # noqa: F811
    inserir(
        caminho, "aluno", matricula=BARBOSA, nome="Aluna Exemplo Barbosa", turma_id=1
    )


@pytest.fixture
def almocar(ligar, boot, hora):  # noqa: F811
    """Religa em `instante`, confirma a data se preciso e registra quem almoçou."""

    def almocar(instante, *matriculas):
        religar_em(boot, hora, instante)
        aberto = ligar()
        conferir_sucesso(confirmar(aberto))
        for matricula in matriculas:
            assert postar(aberto, matricula).status_code == 200
        return aberto

    return almocar


@pytest.fixture
def corrigir(ligar, boot, hora):  # noqa: F811
    """Religa sem bateria e volta para a data certa, com a confirmação."""

    def corrigir(nova):
        religar_em(boot, hora, SEM_BATERIA)
        aberto = ligar()
        conferir_sucesso(voltar(aberto, nova))
        hora["agora"] = nova
        return aberto

    return corrigir


# --- Contrato: o que cada registro guarda --------------------------------


def test_contrato_registro_guarda_o_boot_id_e_o_tempo_ligado(
    caminho, cliente, boot, tempo
):
    conferir_sucesso(confirmar(cliente))

    assert postar(cliente, ALMEIDA).status_code == 200

    (registro,) = ler(caminho, "registro")
    assert (registro["boot_id"], registro["segundos_ligado"]) == (boot["id"], 61.5)


@pytest.mark.parametrize("vai_comer", [True, False], ids=["registrar", "desfazer"])
def test_contrato_mudar_o_registro_em_outra_ligada_troca_o_boot_id_e_o_tempo(
    caminho, almocar, ligar, boot, hora, tempo, vai_comer
):
    almocar(AGORA, ALMEIDA)
    (primeiro,) = ler(caminho, "registro")
    religar_em(boot, hora, AGORA + MINUTO)
    tempo["segundos"] = 20.25
    religado = ligar()
    conferir_sucesso(confirmar(religado))

    assert postar(religado, ALMEIDA, vai_comer).status_code == 200

    (registro,) = ler(caminho, "registro")
    # `id` novo: o antigo pode estar no servidor com outro dia (spec 026).
    assert registro["id"] != primeiro["id"]
    assert registro["vai_comer"] == int(vai_comer)
    assert (registro["boot_id"], registro["segundos_ligado"]) == (boot["id"], 20.25)


def test_contrato_tempo_ligado_e_o_do_aparelho_e_nao_depende_do_relogio(
    modulo, monkeypatch
):
    def do_linux():
        return float(Path("/proc/uptime").read_text().split()[0])

    certo = time.time
    # O relógio pula um dia; o tempo ligado não pode acompanhar.
    monkeypatch.setattr(time, "time", lambda: certo() + 86400)

    antes = do_linux()
    lido = modulo.ler_tempo_ligado()
    depois = do_linux()

    # O /proc/uptime tem só duas casas.
    assert antes - 0.1 <= lido <= depois + 0.1


def test_contrato_relogio_que_pula_no_meio_nao_muda_o_tempo_ligado(
    caminho, colega, cliente, hora
):
    conferir_sucesso(confirmar(cliente))
    inicio = time.monotonic()
    assert postar(cliente, ALMEIDA).status_code == 200
    hora["agora"] = AGORA + timedelta(days=10)
    assert postar(cliente, BARBOSA).status_code == 200
    passou = time.monotonic() - inicio

    primeiro, segundo = ler(caminho, "registro")
    assert 0 <= segundo["segundos_ligado"] - primeiro["segundos_ligado"] <= passou + 0.1


def test_contrato_procurar_os_nao_enviados_usa_um_indice(caminho):
    plano = " ".join(
        linha[-1]
        for linha in consultar(
            caminho, "EXPLAIN QUERY PLAN SELECT * FROM registro WHERE enviado = 0"
        )
    )

    assert "INDEX" in plano, plano
    assert "autoindex" not in plano, plano


def test_contrato_registro_incerto_tem_os_mesmos_campos_do_registro(caminho):
    def campos(tabela):
        return consultar(
            caminho,
            "SELECT name, type, \"notnull\" FROM pragma_table_info(?) ORDER BY name",
            (tabela,),
        )

    assert campos("registro_incerto") == campos("registro")
    assert {nome for nome, *_ in campos("registro")} == set(COLUNAS)


# --- CA-01: chega o dia do engano ----------------------------------------


def test_ca01_no_dia_do_engano_os_alunos_aparecem_como_pendentes(
    colega, almocar, corrigir
):
    almocar(ENGANO, ALMEIDA, BARBOSA)
    corrigir(CERTA)

    no_dia = almocar(ENGANO - timedelta(hours=1))

    assert sorted(situacoes(no_dia)) == [(ALMEIDA, False), (BARBOSA, False)]
    # Nada do engano pode ser desfeito como se fosse de hoje.
    conferir_erro(postar(no_dia, ALMEIDA, False), 409)


def test_ca01_o_aluno_registra_no_dia_certo_e_depois_no_dia_do_engano(
    caminho, almocar, corrigir
):
    almocar(ENGANO, ALMEIDA)
    (errado,) = ler(caminho, "registro")

    certo = corrigir(CERTA)
    assert situacoes(certo) == [(ALMEIDA, False)]
    assert postar(certo, ALMEIDA).status_code == 200
    no_dia = almocar(ENGANO - timedelta(hours=1), ALMEIDA)

    assert situacoes(no_dia) == [(ALMEIDA, True)]
    registros, incertos = ler_tudo(caminho)
    assert [registro["data"] for registro in registros] == ["2026-12-15", "2027-01-24"]
    assert errado["id"] not in ids(registros)
    assert incertos == [errado]


def test_ca01_engano_so_na_hora_do_mesmo_dia_tambem_deixa_pendente(
    caminho, almocar, corrigir
):
    almocar(CERTA + timedelta(hours=3), ALMEIDA)

    certo = corrigir(CERTA)

    assert situacoes(certo) == [(ALMEIDA, False)]
    assert postar(certo, ALMEIDA).status_code == 200
    registros, incertos = ler_tudo(caminho)
    assert [registro["data"] for registro in registros + incertos] == ["2026-12-15"] * 2


# --- CA-02: o que vai para registro_incerto ------------------------------


def test_ca02_a_volta_move_so_os_nao_enviados_que_ficaram_a_frente(caminho, cliente):
    em_utc = timezone.utc
    ficam = {
        "de-antes": {"instante": CERTA - UM_DIA},
        "no-proprio-instante": {"instante": CERTA},
        # O texto é maior que o da data certa, e o instante é menor.
        "antes-em-utc": {
            "instante": (CERTA - timedelta(hours=1)).astimezone(em_utc),
            "tipo": "intencao",
        },
        "enviado-a-frente": {"instante": ENGANO, "enviado": 1},
    }
    vao = {
        "um-segundo-a-frente": {
            "instante": (CERTA + SEGUNDO).astimezone(em_utc), "refeicao": "janta",
        },
        "desfeito": {"instante": ENGANO - UM_DIA, "vai_comer": 0},
        "outra-refeicao": {
            "instante": ENGANO + SEGUNDO, "refeicao": "cafe", "turma_id": 7,
            "boot_id": "boot-de-exemplo", "segundos_ligado": 12.75,
        },
    }
    for nome, campos in (ficam | vao).items():
        registrar_em(caminho, campos.pop("instante"), id=nome, **campos)
    antes = {registro["id"]: registro for registro in ler(caminho, "registro")}
    assert ler(caminho, "registro_incerto") == []

    conferir_sucesso(voltar(cliente, CERTA))

    registros, incertos = ler_tudo(caminho)
    assert ids(registros) == set(ficam)
    assert ids(incertos) == set(vao)
    # Nenhum campo mudou, dos que ficaram nem dos que foram.
    assert {registro["id"]: registro for registro in registros + incertos} == antes


def test_ca02_depois_da_volta_a_minima_e_a_data_aceita_e_a_maxima_conta_tudo(
    caminho, cliente
):
    registrar_em(caminho, ENGANO)
    registrar_em(caminho, ENGANO - UM_DIA, enviado=1)

    conferir_sucesso(voltar(cliente, CERTA))

    assert len(ler(caminho, "registro_incerto")) == 1
    assert ler_limites(cliente) == [CERTA, ENGANO + CENTO_E_VINTE_DIAS]


def test_ca02_so_a_sincronizacao_a_frente_nao_move_nada(caminho, cliente):
    registrar_em(caminho, CERTA - UM_DIA)
    sincronizar_em(caminho, ENGANO)
    antes = ler(caminho, "registro")

    conferir_pede_volta(ajustar(cliente, CERTA), ENGANO)
    conferir_sucesso(voltar(cliente, CERTA))

    assert ler_tudo(caminho) == (antes, [])
    assert ler_limites(cliente) == [CERTA, ENGANO + CENTO_E_VINTE_DIAS]


def test_ca02_a_sincronizacao_entre_a_data_certa_e_o_engano_sai_da_minima(
    caminho, cliente
):
    registrar_em(caminho, ENGANO)
    sincronizar_em(caminho, ENGANO - UM_DIA)

    conferir_pede_volta(ajustar(cliente, CERTA), ENGANO)
    conferir_sucesso(voltar(cliente, CERTA))

    assert len(ler(caminho, "registro_incerto")) == 1
    assert ler_limites(cliente) == [CERTA, ENGANO + CENTO_E_VINTE_DIAS]


def test_ca02_pedir_a_confirmacao_nao_move_nada(caminho, cliente):
    registrar_em(caminho, ENGANO)
    antes = ler_tudo(caminho)

    conferir_pede_volta(ajustar(cliente, CERTA), ENGANO)

    assert ler_tudo(caminho) == antes


def test_ca02_script_que_falha_nao_move_nada(caminho, cliente, ajustador):
    registrar_em(caminho, ENGANO)
    antes = ler_tudo(caminho)
    assert len(antes[0]) == 1
    ajustador.responder("exit 1")

    conferir_erro(voltar(cliente, CERTA), 503)

    assert len(ajustador.chamadas) == 1
    assert ler_tudo(caminho) == antes
    conferir_travado(cliente)
    # Na segunda tentativa, tudo vai de uma vez.
    ajustador.responder("exit 0")
    conferir_sucesso(voltar(cliente, CERTA))
    assert ler_tudo(caminho) == ([], antes[0])


@pytest.mark.parametrize(
    ("operacao", "tabela", "quando"),
    [
        ("INSERT", "configuracao", "WHEN NEW.chave = 'relogio_confirmado'"),
        ("INSERT", "registro_incerto", ""),
        ("DELETE", "registro", ""),
    ],
    ids=["ao_confirmar", "ao_guardar_o_incerto", "ao_tirar_do_registro"],
)
def test_ca02_mover_e_confirmar_sao_uma_transacao_so(
    caminho, cliente, operacao, tabela, quando
):
    registrar_em(caminho, ENGANO - UM_DIA)
    registrar_em(caminho, ENGANO)
    antes = ler_tudo(caminho)
    fazer_falhar(caminho, operacao, tabela, quando)

    conferir_erro(voltar(cliente, CERTA), 503)

    assert ler_tudo(caminho) == antes
    conferir_travado(cliente)
    assert ler_limites(cliente)[0] == ENGANO


def test_ca02_registro_enviado_durante_o_ajuste_fica_onde_esta(
    caminho, cliente, ajustador, tmp_path
):
    # A sincronização (025) é outro processo e não espera o script terminar.
    registrar_em(caminho, ENGANO, id="enviado-no-meio")
    registrar_em(caminho, ENGANO - UM_DIA, id="nao-enviado")
    envio = tmp_path / "envio.py"
    envio.write_text(
        "import sqlite3, sys\n"
        "with sqlite3.connect(sys.argv[1]) as conexao:\n"
        "    conexao.execute(\n"
        "        \"UPDATE registro SET enviado = 1 WHERE id = 'enviado-no-meio'\")\n"
    )
    ajustador.responder(f"exec '{sys.executable}' '{envio}' '{caminho}'")

    conferir_sucesso(voltar(cliente, CERTA))

    registros, incertos = ler_tudo(caminho)
    assert (ids(registros), ids(incertos)) == ({"enviado-no-meio"}, {"nao-enviado"})
    assert ler_limites(cliente)[0] == CERTA


def test_ca02_o_mesmo_engano_duas_vezes_guarda_os_dois_registros(
    caminho, almocar, corrigir
):
    almocar(ENGANO, ALMEIDA)
    corrigir(CERTA)
    almocar(ENGANO + MINUTO, ALMEIDA)

    corrigir(CERTA + UM_DIA)

    registros, incertos = ler_tudo(caminho)
    assert registros == []
    # Mesmo aluno, dia e refeição: a chave única do registro não vale aqui.
    assert [(i["matricula"], i["data"]) for i in incertos] == [
        (ALMEIDA, "2027-01-24")
    ] * 2
    assert len(ids(incertos)) == 2


def test_ca02_segunda_volta_mais_para_tras_leva_o_que_foi_feito_no_meio(
    caminho, almocar, corrigir
):
    almocar(ENGANO, ALMEIDA)
    no_meio = corrigir(CERTA + timedelta(days=5))
    assert postar(no_meio, ALMEIDA).status_code == 200

    de_volta = corrigir(CERTA)

    registros, incertos = ler_tudo(caminho)
    assert registros == []
    assert [incerto["data"] for incerto in incertos] == ["2026-12-20", "2027-01-24"]
    assert ler_limites(de_volta) == [CERTA, ENGANO + CENTO_E_VINTE_DIAS]


def test_ca02_ajustar_para_a_frente_nao_move_nada(caminho, cliente):
    registrar_em(caminho, ULTIMO)
    antes = ler_tudo(caminho)

    conferir_sucesso(voltar(cliente, ULTIMO + UM_DIA))

    assert ler_tudo(caminho) == antes


# --- CA-03: parada longa -------------------------------------------------


def ajustar_para(cliente, hora, instante, **outros):  # noqa: F811
    return ajustar(cliente, instante, **outros)


def dizer_que_esta_certo(cliente, hora, instante, **outros):  # noqa: F811
    hora["agora"] = instante
    return cliente.post("/api/relogio/confirmar", json=outros)


CAMINHOS = pytest.mark.parametrize(
    "pedir", [ajustar_para, dizer_que_esta_certo], ids=["ajustar", "esta_certo"]
)


@CAMINHOS
@pytest.mark.parametrize("origem", [registrar_em, sincronizar_em])
@pytest.mark.parametrize(
    "outros",
    [{}, {"confirmar_parada": False}, {"confirmar_volta": True}],
    ids=["sem_campo", "falso", "com_a_confirmacao_da_volta"],
)
def test_ca03_parado_ha_121_dias_sem_a_confirmacao_certa_e_recusado(
    caminho, cliente, hora, ajustador, pedir, origem, outros
):
    origem(caminho, ULTIMO)

    conferir_pede_parada(pedir(cliente, hora, PARADO, **outros), ULTIMO)

    assert ajustador.chamadas == []
    conferir_travado(cliente)


@CAMINHOS
@pytest.mark.parametrize("origem", [registrar_em, sincronizar_em])
def test_ca03_parado_ha_121_dias_com_a_confirmacao_e_aceito(
    caminho, cliente, hora, ajustador, pedir, origem
):
    origem(caminho, ULTIMO)
    antes = ler_tudo(caminho)

    conferir_sucesso(pedir(cliente, hora, PARADO, confirmar_parada=True))

    assert ajustador.chamadas == ([[escrever(PARADO)]] if pedir is ajustar_para else [])
    assert ler_tudo(caminho) == antes
    hora["agora"] = PARADO
    conferir_liberado(cliente)
    assert ler(caminho, "registro")[-1]["data"] == PARADO.date().isoformat()


@CAMINHOS
def test_ca03_a_parada_longa_comeca_logo_depois_dos_120_dias(
    caminho, cliente, hora, pedir
):
    registrar_em(caminho, ULTIMO)
    limite = ULTIMO + CENTO_E_VINTE_DIAS

    conferir_pede_parada(pedir(cliente, hora, limite + MINUTO), ULTIMO)
    conferir_sucesso(pedir(cliente, hora, limite))


def test_ca03_esta_certo_aparece_para_quem_ficou_parado(caminho, cliente, hora):
    registrar_em(caminho, ULTIMO)
    hora["agora"] = PARADO

    # Sem isto, a tela esconde o botão e o caminho não existe.
    assert ler_relogio(cliente)["pode_confirmar"] is True


@CAMINHOS
@pytest.mark.parametrize("origem", [registrar_em, sincronizar_em])
def test_ca03_aceita_ate_5_anos_depois_do_ultimo_uso(
    caminho, cliente, hora, pedir, origem
):
    origem(caminho, ULTIMO)
    nova = ULTIMO + DENTRO_DE_5_ANOS

    conferir_pede_parada(pedir(cliente, hora, nova), ULTIMO)
    conferir_sucesso(pedir(cliente, hora, nova, confirmar_parada=True))


@CAMINHOS
def test_ca03_com_uso_antigo_os_5_anos_contam_da_data_fixa(
    caminho, cliente, hora, pedir
):
    registrar_em(caminho, DATA_FIXA - timedelta(days=200))
    nova = DATA_FIXA + DENTRO_DE_5_ANOS

    conferir_pede_parada(pedir(cliente, hora, nova))
    conferir_sucesso(pedir(cliente, hora, nova, confirmar_parada=True))


@CAMINHOS
def test_ca03_ultimo_uso_em_29_de_fevereiro_nao_quebra_a_conta(
    caminho, cliente, hora, pedir
):
    bissexto = datetime(2028, 2, 29, 12, 0, tzinfo=FORTALEZA)
    registrar_em(caminho, bissexto)

    conferir_sucesso(
        pedir(cliente, hora, bissexto + DENTRO_DE_5_ANOS, confirmar_parada=True)
    )


def test_ca03_script_que_falha_na_parada_longa_continua_travado(
    caminho, cliente, ajustador
):
    registrar_em(caminho, ULTIMO)
    ajustador.responder("exit 1")

    conferir_erro(ajustar(cliente, PARADO, confirmar_parada=True), 503)

    conferir_travado(cliente)
    conferir_pede_parada(ajustar(cliente, PARADO), ULTIMO)


def test_ca03_confirmar_parada_nao_serve_para_voltar(
    caminho, cliente, hora, ajustador
):
    registrar_em(caminho, ENGANO)
    antes = ler_tudo(caminho)

    conferir_pede_volta(ajustar(cliente, CERTA, confirmar_parada=True), ENGANO)
    # "Está certo" nunca volta a data, nem com a confirmação.
    for outros in ({"confirmar_parada": True}, {"confirmar_volta": True}):
        conferir_erro(dizer_que_esta_certo(cliente, hora, CERTA, **outros), 409)

    assert ajustador.chamadas == []
    assert ler_tudo(caminho) == antes
    conferir_travado(cliente)


@CAMINHOS
@pytest.mark.parametrize(
    "valor", ["true", "", 1, 0, None, [], {}, [True]],
    ids=["texto", "vazio", "um", "zero", "nulo", "lista", "objeto", "lista_com_sim"],
)
@pytest.mark.parametrize("instante", [AGORA, PARADO], ids=["sem_parada", "parada"])
def test_ca03_confirmar_parada_que_nao_e_booleano_da_400(
    caminho, cliente, hora, ajustador, pedir, valor, instante
):
    registrar_em(caminho, ULTIMO)

    conferir_erro(pedir(cliente, hora, instante, confirmar_parada=valor), 400)

    assert ajustador.chamadas == []
    conferir_travado(cliente)


@CAMINHOS
def test_ca03_confirmar_parada_sem_haver_parada_nao_atrapalha(
    caminho, cliente, hora, pedir
):
    registrar_em(caminho, ULTIMO)

    conferir_sucesso(pedir(cliente, hora, AGORA, confirmar_parada=True))


def test_ca03_pelas_funcoes_a_parada_exige_confirmar(
    caminho, cliente, modulo, ajustador, boot
):
    registrar_em(caminho, ULTIMO)
    comando = [str(ajustador.caminho)]
    chamadas = (
        (modulo.confirmar, (str(caminho), PARADO)),
        (modulo.ajustar, (str(caminho), escrever(PARADO), SEM_BATERIA, comando)),
    )

    for funcao, pedido in chamadas:
        boot["id"] = f"boot-{funcao.__name__}"
        with pytest.raises(Exception) as erro:
            funcao(*pedido)
        assert erro.type.__module__ == "refeitorio_terminal.excecoes"
        assert ler_relogio(cliente)["confirmado"] is False

        funcao(*pedido, confirmar_parada=True)
        assert ler_relogio(cliente)["confirmado"] is True


# --- CA-04: além dos 5 anos ----------------------------------------------


@CAMINHOS
@pytest.mark.parametrize("origem", [None, registrar_em, sincronizar_em])
@pytest.mark.parametrize(
    "outros",
    [
        {},
        {"confirmar_parada": True},
        {"confirmar_parada": True, "confirmar_volta": True},
    ],
    ids=["sem_confirmar", "com_parada", "com_as_duas"],
)
def test_ca04_alem_dos_5_anos_e_recusado_mesmo_confirmando(
    caminho, cliente, hora, ajustador, pedir, origem, outros
):
    ultimo_uso = DATA_FIXA
    if origem:
        origem(caminho, ULTIMO)
        ultimo_uso = ULTIMO

    for nova in (ultimo_uso + ALEM_DE_5_ANOS, ultimo_uso.replace(year=2099)):
        # `conferir_erro` também garante que não vem `precisa_confirmar`.
        conferir_erro(pedir(cliente, hora, nova, **outros), 409)

    assert ajustador.chamadas == []
    conferir_travado(cliente)


# --- CA-05: banco criado antes deste spec --------------------------------

# Como o spec 018 deixava as tabelas.
ESTRUTURA_ANTIGA = """
    CREATE TABLE configuracao (chave TEXT NOT NULL PRIMARY KEY, valor TEXT);
    CREATE TABLE curso (id INTEGER PRIMARY KEY, nome TEXT NOT NULL);
    CREATE TABLE turma (
        id INTEGER PRIMARY KEY,
        curso_id INTEGER NOT NULL REFERENCES curso (id),
        nome TEXT NOT NULL,
        ordem INTEGER NOT NULL
    );
    CREATE TABLE aluno (
        matricula TEXT NOT NULL PRIMARY KEY,
        nome TEXT NOT NULL,
        turma_id INTEGER NOT NULL REFERENCES turma (id)
    );
    CREATE INDEX aluno_por_turma ON aluno (turma_id);
    CREATE TABLE cardapio (
        data TEXT NOT NULL,
        refeicao TEXT NOT NULL,
        foto TEXT,
        itens TEXT NOT NULL,
        PRIMARY KEY (data, refeicao)
    );
    CREATE TABLE registro (
        id TEXT NOT NULL PRIMARY KEY,
        matricula TEXT NOT NULL,
        turma_id INTEGER NOT NULL,
        data TEXT NOT NULL,
        refeicao TEXT NOT NULL,
        tipo TEXT NOT NULL,
        vai_comer INTEGER NOT NULL,
        registrado_em TEXT NOT NULL,
        enviado INTEGER NOT NULL DEFAULT 0,
        UNIQUE (data, refeicao, tipo, matricula)
    );
    INSERT INTO curso VALUES (1, 'Curso Exemplo');
    INSERT INTO turma VALUES (1, 1, '1º ano', 1);
    INSERT INTO aluno VALUES ('FICT0101', 'Aluno Exemplo Almeida', 1);
    INSERT INTO registro VALUES
        ('antigo-enviado', 'FICT0101', 1, '2026-12-14', 'almoco', 'presenca', 1,
         '2026-12-14T12:00:00-03:00', 1),
        ('antigo-pendente', 'FICT0101', 1, '2027-01-24', 'almoco', 'presenca', 1,
         '2027-01-24T12:00:00-03:00', 0);
"""


@pytest.fixture
def antigo(tmp_path):
    """Banco no formato de antes, no lugar do que a fixture `caminho` prepararia."""
    antigo = tmp_path / "antigo.sqlite3"
    with closing(sqlite3.connect(antigo)) as conexao:
        conexao.execute("PRAGMA journal_mode = WAL")
        conexao.executescript(ESTRUTURA_ANTIGA)
    return antigo


def ler_sem_as_colunas_novas(caminho):
    colunas = ", ".join(COLUNAS[:9])
    with closing(sqlite3.connect(caminho)) as conexao:
        return conexao.execute(f"SELECT {colunas} FROM registro ORDER BY id").fetchall()


def test_ca05_banco_antigo_mantem_os_registros_e_aceita_novos(
    antigo, boot, ligar, hora
):
    antes = ler_sem_as_colunas_novas(antigo)
    assert len(antes) == 2

    aberto = ligar(TERMINAL_BANCO=str(antigo))

    assert ler_sem_as_colunas_novas(antigo) == antes
    # Não dá para saber em que ligada foram feitos.
    assert [(r["boot_id"], r["segundos_ligado"]) for r in ler(antigo, "registro")] == [
        (None, None)
    ] * 2
    assert ler(antigo, "registro_incerto") == []
    hora["agora"] = ENGANO + UM_DIA
    conferir_sucesso(confirmar(aberto))
    assert postar(aberto, ALMEIDA).status_code == 200
    novo = ler(antigo, "registro")[-1]
    assert (novo["data"], novo["boot_id"]) == ("2027-01-25", boot["id"])
    assert novo["segundos_ligado"] is not None
    # Banco antigo não é banco corrompido.
    assert list(antigo.parent.glob("*.corrompido*")) == []


def test_ca05_abrir_de_novo_nao_falha_nem_muda_nada(antigo, boot, ligar, hora):
    aberto = ligar(TERMINAL_BANCO=str(antigo))
    hora["agora"] = ENGANO + UM_DIA
    conferir_sucesso(confirmar(aberto))
    assert postar(aberto, ALMEIDA).status_code == 200
    antes = ler_tudo(antigo)

    de_novo = ligar(TERMINAL_BANCO=str(antigo))

    assert ler_tudo(antigo) == antes
    assert situacoes(de_novo) == [(ALMEIDA, True)]


def test_ca05_mudar_registro_antigo_completa_as_colunas(antigo, boot, ligar, hora):
    aberto = ligar(TERMINAL_BANCO=str(antigo))
    hora["agora"] = ENGANO + MINUTO
    conferir_sucesso(confirmar(aberto))

    assert postar(aberto, ALMEIDA, False).status_code == 200

    registros = ler(antigo, "registro")
    mudado = registros[-1]
    # Sem `boot_id`, conta como de outra ligada e ganha outro `id` (spec 026).
    assert len(registros) == 2 and "antigo-pendente" not in ids(registros)
    assert mudado["vai_comer"] == 0
    assert mudado["boot_id"] == boot["id"]
    assert mudado["segundos_ligado"] is not None


def test_ca05_registro_antigo_sem_boot_id_tambem_vai_para_o_incerto(
    antigo, boot, ligar
):
    aberto = ligar(TERMINAL_BANCO=str(antigo))
    enviado, pendente = ler(antigo, "registro")
    assert pendente["boot_id"] is None

    conferir_sucesso(voltar(aberto, CERTA))

    assert ler_tudo(antigo) == ([enviado], [pendente])


def test_ca05_volta_feita_antes_deste_spec_continua_valendo(antigo, boot, ligar):
    # A volta do 018 deixava o registro no lugar e o anotava na configuração.
    executar(
        antigo,
        "INSERT INTO configuracao VALUES ('relogio_volta', ?)",
        (
            '{"aceita": "2026-12-15T12:00:00-03:00", "registros": '
            '{"antigo-pendente": "2027-01-24T12:00:00-03:00"}, "sincronizacao": null}',
        ),
    )

    aberto = ligar(TERMINAL_BANCO=str(antigo))

    assert len(ler(antigo, "registro")) == 2
    assert ler_limites(aberto) == [CERTA, ENGANO + CENTO_E_VINTE_DIAS]


# --- CA-06: a hora acompanha a ordem da gravação -------------------------


@pytest.mark.parametrize("vai_comer", [True, False], ids=["registrar", "desfazer"])
def test_ca06_a_hora_e_lida_depois_da_trava_do_banco(
    caminho, cliente, hora, tempo, vai_comer
):
    """Outra conexão segura a trava e grava o toque oposto antes deste."""
    conferir_sucesso(confirmar(cliente))
    assert postar(cliente, ALMEIDA).status_code == 200
    do_oposto = AGORA + timedelta(seconds=5)
    depois = AGORA + timedelta(seconds=6)

    with (
        closing(sqlite3.connect(caminho, isolation_level=None)) as outra,
        ThreadPoolExecutor(1) as executor,
    ):
        outra.execute("BEGIN IMMEDIATE")
        toque = executor.submit(postar, cliente, ALMEIDA, vai_comer)
        # Tempo de sobra para o toque chegar à trava. Se ele se atrasar, o código
        # certo passa do mesmo jeito.
        time.sleep(0.5)
        assert not toque.done(), "o toque não esperou a trava"
        outra.execute(
            "UPDATE registro SET vai_comer = ?, registrado_em = ?",
            (int(not vai_comer), do_oposto.isoformat()),
        )
        hora["agora"] = depois
        tempo["segundos"] = 67.5
        outra.execute("COMMIT")
        assert toque.result(timeout=PRAZO).status_code == 200

    (registro,) = ler(caminho, "registro")
    assert registro["vai_comer"] == int(vai_comer)
    conferir_instante(registro["registrado_em"], depois)
    # O 026 corrige a hora por este tempo: ele tem de ser do mesmo momento.
    assert registro["segundos_ligado"] == 67.5


def test_ca06_o_dia_tambem_sai_da_hora_lida_depois_da_trava(caminho, cliente, hora):
    conferir_sucesso(confirmar(cliente))
    hora["agora"] = datetime(2027, 2, 11, 23, 59, 59, tzinfo=FORTALEZA)

    with (
        closing(sqlite3.connect(caminho, isolation_level=None)) as outra,
        ThreadPoolExecutor(1) as executor,
    ):
        outra.execute("BEGIN IMMEDIATE")
        toque = executor.submit(postar, cliente, ALMEIDA)
        time.sleep(0.5)
        hora["agora"] = meia_noite = datetime(2027, 2, 12, 0, 0, 0, tzinfo=FORTALEZA)
        outra.execute("COMMIT")
        assert toque.result(timeout=PRAZO).status_code == 200

    (registro,) = ler(caminho, "registro")
    assert registro["data"] == "2027-02-12"
    conferir_instante(registro["registrado_em"], meia_noite)


def test_ca06_toques_opostos_ao_mesmo_tempo_gravam_horas_crescentes(
    caminho, cliente, monkeypatch
):
    conferir_sucesso(confirmar(cliente))
    assert postar(cliente, ALMEIDA).status_code == 200
    # A ordem de verdade das gravações, anotada pelo próprio banco.
    executar(
        caminho,
        "CREATE TABLE gravacao (ordem INTEGER PRIMARY KEY, vai_comer, registrado_em)",
    )
    executar(
        caminho,
        "CREATE TRIGGER anotar AFTER UPDATE ON registro BEGIN "
        "INSERT INTO gravacao (vai_comer, registrado_em) "
        "VALUES (NEW.vai_comer, NEW.registrado_em); END",
    )
    # Cada leitura do relógio vale um segundo a mais que a anterior.
    segundos, trava = count(1), threading.Lock()

    def ler_a_hora():
        with trava:
            return AGORA + timedelta(seconds=next(segundos))

    rotas = importlib.import_module("refeitorio_terminal.rotas")
    monkeypatch.setattr(rotas, "agora", ler_a_hora)
    aplicativo = cliente.application
    toques = [True, False] * 3

    with (
        closing(sqlite3.connect(caminho, isolation_level=None)) as outra,
        ThreadPoolExecutor(len(toques)) as executor,
    ):
        outra.execute("BEGIN IMMEDIATE")
        pedidos = [
            executor.submit(postar, aplicativo.test_client(), ALMEIDA, vai_comer)
            for vai_comer in toques
        ]
        time.sleep(0.5)
        outra.execute("COMMIT")
        assert [pedido.result(timeout=PRAZO).status_code for pedido in pedidos] == [
            200
        ] * len(toques)

    gravadas = consultar(
        caminho, "SELECT vai_comer, registrado_em FROM gravacao ORDER BY ordem"
    )
    horas = [datetime.fromisoformat(texto) for _, texto in gravadas]
    assert len(horas) == len(toques)
    assert horas == sorted(horas)
    (registro,) = ler(caminho, "registro")
    assert (registro["vai_comer"], registro["registrado_em"]) == gravadas[-1]
