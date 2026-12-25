"""Testes do spec 025: envio dos registros, falhas da rede e endereço do servidor.

O servidor é falso, mas de verdade na rede: escuta em 127.0.0.1. O módulo é
importado dentro das fixtures, para cada critério falhar por si.
"""

import ast
import os
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from apoio_sincronizar import (  # noqa: F401 (as fixtures são usadas pelo nome)
    CAMPOS_ENVIADOS,
    FORTALEZA,
    MEGA,
    TOKEN,
    agora,
    aguardar,
    avisos,
    caminho,
    ciclo,
    conferir_banco_livre,
    configuracao,
    cortar_no_meio,
    criar_servidor,
    demorar,
    dias_atras,
    encher,
    fotos,
    gotejar,
    gotejar_o_cabecalho,
    gravar_e_sumir,
    guardados,
    iniciar_ciclo,
    ler_configuracao,
    ler_dados,
    pacote,
    pendentes,
    prazos,
    prender,
    rede,
    registro_do_log,
    responder,
    responder_erro,
    semear,
    servidor,
    sudo,
)
from test_base_do_terminal import PASTA_TERMINAL
from test_registro_do_aluno import (
    ALMEIDA,
    BARBOSA,
    conferir_instante,
    consultar,
    executar,
    inserir,
    postar,
)


def registrar(caminho, matricula=ALMEIDA, vai_comer=True):
    from refeitorio_terminal import services

    mudar = services.registrar if vai_comer else services.desfazer
    mudar(str(caminho), matricula, agora)


def ler_unico(caminho, tabela="registro"):
    colunas = ("id", "vai_comer", "registrado_em", "enviado")
    (linha,) = consultar(caminho, f"SELECT {', '.join(colunas)} FROM {tabela}")
    return dict(zip(colunas, linha))


def conferir_nada_mudou(caminho, ids, dados):
    assert pendentes(caminho) == set(ids)
    assert ler_dados(caminho) == dados
    assert ler_configuracao(caminho, "ultima_sincronizacao") is None


@pytest.fixture
def cliente(caminho):
    from refeitorio_terminal import criar_app

    return criar_app({"TERMINAL_BANCO": str(caminho)}).test_client()


# --- Contrato ------------------------------------------------------------


def test_contrato_prazos_e_intervalos_de_verdade():
    from refeitorio_terminal import sincronizar

    assert sincronizar.PRAZO_DA_REDE == 10
    assert sincronizar.PRAZO_DO_CICLO == 60
    assert sincronizar.INTERVALO == 300
    assert sincronizar.ESPERA_DO_REGISTRO == 10


def test_contrato_a_rotina_usa_so_a_biblioteca_padrao():
    arquivo = PASTA_TERMINAL / "refeitorio_terminal" / "sincronizar.py"
    modulos = set()
    for no in ast.walk(ast.parse(arquivo.read_text())):
        if isinstance(no, ast.Import):
            modulos |= {nome.name.split(".")[0] for nome in no.names}
        elif isinstance(no, ast.ImportFrom) and no.level == 0:
            modulos.add(no.module.split(".")[0])

    assert modulos <= sys.stdlib_module_names


def test_contrato_o_app_le_o_token_e_a_pasta_das_fotos_do_ambiente(caminho, monkeypatch):
    from refeitorio_terminal import criar_app

    monkeypatch.setenv("TERMINAL_BANCO", str(caminho))
    monkeypatch.setenv("TERMINAL_TOKEN", TOKEN)
    monkeypatch.setenv("TERMINAL_FOTOS", "/pasta/das/fotos")

    configurado = criar_app().config

    assert configurado["TERMINAL_TOKEN"] == TOKEN
    assert configurado["TERMINAL_FOTOS"] == "/pasta/das/fotos"


def test_contrato_o_exemplo_do_ambiente_tem_as_variaveis_novas_e_nenhum_token():
    linhas = (PASTA_TERMINAL / ".env.exemplo").read_text().splitlines()

    assert "TERMINAL_TOKEN=" in linhas
    assert any(linha.startswith("TERMINAL_FOTOS=") for linha in linhas)


def test_contrato_o_corpo_enviado_segue_o_formato(caminho, servidor, ciclo):
    registrar(caminho)
    (incerto,) = semear(caminho, tabela="registro_incerto", vai_comer=0)
    (certo,) = pendentes(caminho)

    assert ciclo() is True

    (corpo,) = [envio for envio in servidor.envios if envio["registros"]]
    assert set(corpo) == {"versao_dados", "registros"}
    assert corpo["versao_dados"] == "versao-antiga"
    recebidos = {registro["id"]: registro for registro in corpo["registros"]}
    assert set(recebidos) == {certo, incerto}
    for registro in recebidos.values():
        assert set(registro) == CAMPOS_ENVIADOS
        assert (registro["refeicao"], registro["tipo"]) == ("almoco", "presenca")
        assert registro["turma_id"] == 1
        assert datetime.fromisoformat(registro["registrado_em"]).tzinfo
    assert recebidos[certo]["matricula"] == ALMEIDA
    assert recebidos[certo]["vai_comer"] is True
    assert recebidos[certo]["data_incerta"] is False
    assert recebidos[incerto]["vai_comer"] is False
    assert recebidos[incerto]["data_incerta"] is True
    assert not pendentes(caminho) and not pendentes(caminho, "registro_incerto")


def test_contrato_sem_registro_pendente_ainda_pergunta_pelos_dados(servidor, ciclo):
    assert ciclo() is True

    assert servidor.envios[0]["registros"] == []


def test_contrato_todo_pedido_leva_o_token(caminho, servidor, ciclo):
    nome = servidor.publicar_foto(b"foto inventada")
    dados = pacote()
    dados["cardapios"][0]["foto"] = nome
    servidor.publicar(dados)

    assert ciclo() is True

    assert servidor.fotos_pedidas == [nome]
    assert {p["autorizacao"] for p in servidor.pedidos} == {f"Bearer {TOKEN}"}


@pytest.mark.parametrize("quantidade", [500, 501, 1200])
def test_contrato_lotes_de_ate_500_do_mais_antigo_ao_mais_novo(
    caminho, servidor, ciclo, quantidade
):
    metade = quantidade // 2
    inicio = agora() - timedelta(hours=2)
    # Intercalados: um segundo de cada tabela.
    ids = semear(caminho, quantidade - metade, inicio=inicio, passo=2)
    ids += semear(
        caminho, metade, "registro_incerto", inicio + timedelta(seconds=1), passo=2
    )

    assert ciclo() is True

    tamanhos = [len(lote) for lote in servidor.lotes]
    assert tamanhos == [500] * (quantidade // 500) + [quantidade % 500] * (
        quantidade % 500 > 0
    )
    horas = [registro["registrado_em"] for lote in servidor.lotes for registro in lote]
    assert horas == sorted(horas)
    assert set(servidor.registros) == set(ids)
    assert not pendentes(caminho) and not pendentes(caminho, "registro_incerto")


def test_contrato_ultima_sincronizacao_e_a_hora_do_servidor(caminho, servidor, ciclo):
    servidor.agora = agora() + timedelta(days=3)

    assert ciclo() is True

    conferir_instante(ler_configuracao(caminho, "ultima_sincronizacao"), servidor.agora)


def test_contrato_nenhuma_transacao_aberta_durante_a_rede(caminho, servidor, ciclo):
    nome = servidor.publicar_foto(b"foto inventada")
    dados = pacote()
    dados["cardapios"][0]["foto"] = nome
    servidor.publicar(dados)
    semear(caminho, 501)
    # A falha da conferência aparece no fim, em `servidor.erros`.
    servidor.antes = lambda corpo: conferir_banco_livre(caminho)
    servidor.antes_da_foto = lambda nome: conferir_banco_livre(caminho)

    assert ciclo() is True

    assert servidor.fotos_pedidas == [nome]


# --- CA-01: servidor fora do ar ------------------------------------------


def test_ca01_35_registros_sem_servidor_chegam_uma_vez_so(
    caminho, servidor, ciclo, cliente
):
    turma = [f"FICT07{numero:02}" for numero in range(35)]
    for matricula in turma:
        inserir(caminho, "aluno", matricula=matricula, nome="Aluno Exemplo", turma_id=1)
    servidor.parar()

    for numero, matricula in enumerate(turma):
        assert postar(cliente, matricula).status_code == 200
        if numero % 17 == 0:
            assert ciclo() is False
    assert ler_configuracao(caminho, "ultima_sincronizacao") is None
    assert len(pendentes(caminho)) == 35

    servidor.voltar()
    assert ciclo() is True
    assert ciclo() is True

    assert {r["matricula"] for r in servidor.registros.values()} == set(turma)
    assert len(servidor.registros) == 35
    assert set(servidor.chegadas.values()) == {1}
    assert not pendentes(caminho)
    assert len(guardados(caminho)) == 35


def test_ca01_falha_no_segundo_lote_mantem_o_primeiro_enviado(caminho, servidor, ciclo):
    ids = semear(caminho, 501)
    servidor.antes = lambda corpo: servidor.falhas.extend(
        [responder_erro(500)] if len(servidor.envios) == 2 else []
    )

    assert ciclo() is False

    assert pendentes(caminho) == {ids[-1]}
    servidor.antes = lambda corpo: None
    assert ciclo() is True
    assert not pendentes(caminho)
    assert set(servidor.chegadas.values()) == {1}


# --- CA-02: registro mudado durante a chamada ----------------------------


@pytest.mark.parametrize("vai_comer", [False, True], ids=["desfazer", "de-novo"])
def test_ca02_mudanca_durante_o_envio_vai_depois(caminho, servidor, ciclo, vai_comer):
    registrar(caminho)
    original = ler_unico(caminho)

    def mudar(corpo):
        if len(servidor.envios) == 1:
            registrar(caminho, vai_comer=vai_comer)

    servidor.antes = mudar
    ciclo()

    mudado = ler_unico(caminho)
    assert mudado["registrado_em"] != original["registrado_em"]
    # Pendente ou já reenviada no mesmo ciclo: marcada sem ter ido é que não pode.
    assert mudado["enviado"] == 0 or (
        servidor.registros[original["id"]]["registrado_em"] == mudado["registrado_em"]
    )

    assert ciclo() is True

    recebido = servidor.registros[original["id"]]
    assert recebido["registrado_em"] == mudado["registrado_em"]
    assert recebido["vai_comer"] is vai_comer
    assert len(servidor.registros) == 1
    assert ler_unico(caminho)["enviado"] == 1


def test_ca02_registro_que_virou_incerto_durante_o_envio_continua_pendente(
    caminho, servidor, ciclo
):
    # A volta da data (spec 024) pode acontecer no meio da chamada.
    (id_registro,) = semear(caminho)

    def mover(corpo):
        if len(servidor.envios) == 1:
            executar(caminho, "INSERT INTO registro_incerto SELECT * FROM registro")
            executar(caminho, "DELETE FROM registro")

    servidor.antes = mover
    ciclo()
    assert ciclo() is True

    ultimo = [r for lote in servidor.lotes for r in lote if r["id"] == id_registro][-1]
    assert ultimo["data_incerta"] is True
    assert guardados(caminho, "registro_incerto") == {id_registro}
    assert not pendentes(caminho, "registro_incerto")


def test_ca02_registro_novo_durante_o_envio_nao_e_marcado_sem_ir(
    caminho, servidor, ciclo
):
    registrar(caminho)

    def registrar_outro(corpo):
        if len(servidor.envios) == 1:
            registrar(caminho, BARBOSA)

    servidor.antes = registrar_outro
    ciclo()
    assert ciclo() is True

    assert {r["matricula"] for r in servidor.registros.values()} == {ALMEIDA, BARBOSA}
    assert not pendentes(caminho)


def test_ca02_id_que_nao_foi_enviado_e_ignorado_na_resposta(caminho, servidor, ciclo):
    registrar(caminho)
    (primeiro,) = pendentes(caminho)

    def responder_com_outros(servidor, pedido, corpo):
        # Registrado durante a chamada: não foi, e a resposta diz que foi.
        registrar(caminho, BARBOSA)
        (outro,) = pendentes(caminho) - {primeiro}
        servidor.processar(corpo)
        responder(200, {
            "agora": servidor.agora.isoformat(),
            "aceitos": [primeiro, outro, "id-que-ninguem-conhece"],
            "recusados": [{"id": "outro-id-desconhecido", "motivo": "valor inválido"}],
            "versao_dados": None, "dados": None,
        })(servidor, pedido, corpo)

    servidor.falhas = [responder_com_outros]
    ciclo()
    assert ciclo() is True

    assert {r["matricula"] for r in servidor.registros.values()} == {ALMEIDA, BARBOSA}
    assert len(guardados(caminho)) == 2
    assert consultar(caminho, "SELECT id FROM recusa") == []


# --- CA-03: a resposta se perde ------------------------------------------


@pytest.mark.parametrize(
    "falha", [gravar_e_sumir, cortar_no_meio], ids=["sem-resposta", "resposta-cortada"]
)
def test_ca03_reenvio_depois_da_resposta_perdida_nao_duplica(
    caminho, servidor, ciclo, falha
):
    ids = semear(caminho, 35)
    servidor.falhas = [falha]

    assert ciclo() is False

    assert len(servidor.registros) == 35
    assert pendentes(caminho) == set(ids)
    assert ler_configuracao(caminho, "ultima_sincronizacao") is None

    assert ciclo() is True

    assert set(servidor.registros) == set(ids)
    assert not pendentes(caminho)


# --- CA-06: recusados ----------------------------------------------------


def test_ca06_recusado_fica_no_banco_e_nao_trava_os_outros(
    caminho, servidor, ciclo, avisos
):
    ids = semear(caminho, 3)
    (incerto,) = semear(caminho, tabela="registro_incerto")
    # O motivo do servidor também pode citar o aluno: não vai para o log.
    motivo = f"matricula desconhecida: {ALMEIDA} Aluno Exemplo Almeida"
    servidor.recusar = {ids[0]: motivo, incerto: motivo}

    assert ciclo() is True

    assert set(servidor.registros) == {ids[1], ids[2]}
    assert pendentes(caminho) == {ids[0]}
    assert pendentes(caminho, "registro_incerto") == {incerto}
    assert avisos().strip(), "o recusado aparece no log"
    recusas = consultar(caminho, "SELECT id, registrado_em, recusado_em FROM recusa")
    assert {recusa[0] for recusa in recusas} == {ids[0], incerto}
    assert ler_configuracao(caminho, "ultima_sincronizacao")


def test_ca06_no_mesmo_dia_o_recusado_nao_volta_a_ser_enviado(caminho, servidor, ciclo):
    recusado, _ = semear(caminho, 2)
    servidor.recusar = {recusado: "valor inválido"}

    assert ciclo() is True
    (outro,) = semear(caminho, inicio=agora())
    assert ciclo() is True

    enviados = [registro["id"] for lote in servidor.lotes for registro in lote]
    assert enviados.count(recusado) == 1
    assert outro in servidor.registros


@pytest.mark.parametrize(
    "recusado_em",
    [dias_atras(2), dias_atras(-30)],
    # O relógio estava adiantado na recusa: não pode segurar o registro até lá.
    ids=["dias-antes", "com-o-relogio-adiantado"],
)
def test_ca06_em_outro_dia_o_recusado_vai_de_novo_uma_vez(
    caminho, servidor, ciclo, recusado_em
):
    (id_registro,) = semear(caminho)
    servidor.recusar = {id_registro: "turma desconhecida"}
    assert ciclo() is True
    executar(caminho, "UPDATE recusa SET recusado_em = ?", (recusado_em.isoformat(),))

    assert ciclo() is True
    assert ciclo() is True

    assert len(servidor.lotes) == 2
    assert pendentes(caminho) == {id_registro}

    executar(caminho, "UPDATE recusa SET recusado_em = ?", (recusado_em.isoformat(),))
    servidor.recusar = {}
    assert ciclo() is True
    assert set(servidor.registros) == {id_registro}
    assert not pendentes(caminho)


def test_ca06_recusado_que_mudou_vai_no_mesmo_dia(caminho, servidor, ciclo):
    registrar(caminho)
    (id_registro,) = pendentes(caminho)
    servidor.recusar = {id_registro: "valor inválido"}
    assert ciclo() is True
    servidor.recusar = {}

    registrar(caminho, vai_comer=False)
    assert ciclo() is True

    assert servidor.registros[id_registro]["vai_comer"] is False
    assert not pendentes(caminho)


def test_ca06_mudanca_durante_a_recusa_vale_como_registro_novo(caminho, servidor, ciclo):
    registrar(caminho)
    (id_registro,) = pendentes(caminho)
    servidor.recusar = {id_registro: "valor inválido"}

    def mudar(corpo):
        if len(servidor.envios) == 1:
            registrar(caminho, vai_comer=False)
        else:
            servidor.recusar = {}

    servidor.antes = mudar
    ciclo()
    assert ciclo() is True

    assert servidor.registros[id_registro]["vai_comer"] is False
    assert not pendentes(caminho)


@pytest.mark.parametrize("situacao", ["recusados", "sem-resposta"])
def test_ca06_um_lote_inteiro_sem_aceite_nao_trava_os_mais_novos(
    caminho, servidor, ciclo, situacao
):
    *antigos, novo = semear(caminho, 501)
    if situacao == "recusados":
        servidor.recusar = dict.fromkeys(antigos, "valor inválido")
    else:
        servidor.ignorar = set(antigos)

    ciclo()

    assert set(servidor.registros) == {novo}
    assert pendentes(caminho) == set(antigos)
    # Cada um foi uma vez só: o ciclo não insiste sem parar.
    assert set(servidor.chegadas.values()) == {1}


def test_ca06_id_sem_resposta_continua_pendente_e_vai_no_proximo_ciclo(
    caminho, servidor, ciclo
):
    sem_resposta, aceito = semear(caminho, 2)
    servidor.ignorar = {sem_resposta}

    ciclo()

    assert pendentes(caminho) == {sem_resposta}
    servidor.ignorar = set()
    assert ciclo() is True
    assert set(servidor.registros) == {sem_resposta, aceito}
    assert not pendentes(caminho)


# --- CA-07 e outras respostas de erro ------------------------------------


def test_ca07_token_recusado_o_terminal_continua_e_o_log_diz_o_motivo(
    caminho, servidor, ciclo, cliente, avisos
):
    assert postar(cliente, ALMEIDA).status_code == 200

    assert ciclo(TERMINAL_TOKEN="outro-token") is False

    assert "401" in avisos() or "token" in avisos().lower()
    assert "outro-token" not in avisos()
    assert postar(cliente, BARBOSA).status_code == 200
    assert len(pendentes(caminho)) == 2
    assert ler_configuracao(caminho, "ultima_sincronizacao") is None

    assert ciclo() is True
    assert len(servidor.registros) == 2


@pytest.mark.parametrize("situacao", [400, 401, 413, 500])
def test_ca07_resposta_de_erro_nao_muda_nada(caminho, servidor, ciclo, avisos, situacao):
    ids, dados = semear(caminho, 2), ler_dados(caminho)
    servidor.sempre = responder_erro(situacao)

    assert ciclo() is False

    conferir_nada_mudou(caminho, ids, dados)
    assert avisos().strip()
    servidor.sempre = None
    assert ciclo() is True
    assert not pendentes(caminho)


@pytest.mark.parametrize("situacao", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("para_fora", [True, False], ids=["outro", "o-mesmo"])
def test_ca07_redirecionamento_nao_e_seguido(
    caminho, servidor, criar_servidor, ciclo, situacao, para_fora
):
    destino = criar_servidor()
    ids, dados = semear(caminho, 2), ler_dados(caminho)
    alvo = destino if para_fora else servidor
    servidor.sempre = responder_erro(situacao, Location=f"{alvo.url}/outra/rota")

    assert ciclo() is False

    assert destino.pedidos == []
    assert "/outra/rota" not in [pedido["rota"] for pedido in servidor.pedidos]
    conferir_nada_mudou(caminho, ids, dados)


RESPOSTAS_SEM_ACEITE = {
    "vazia": b"",
    "html": b"<html><body>Portal da rede</body></html>",
    "json-pela-metade": b'{"agora": "2027-02-10T11:45:00-03:00", "aceitos": ["',
    "nao-e-utf8": b"\xff\xfe\x00{",
    "aninhada-demais": b"[" * 200_000,
    "nulo": b"null",
    "lista": b"[]",
    "texto": b'"ok"',
    "objeto-vazio": b"{}",
}


@pytest.mark.parametrize("conteudo", RESPOSTAS_SEM_ACEITE.values(), ids=RESPOSTAS_SEM_ACEITE)
def test_ca04_resposta_200_que_nao_e_o_contrato_nao_muda_nada(
    caminho, servidor, ciclo, avisos, conteudo
):
    ids, dados = semear(caminho, 2), ler_dados(caminho)
    servidor.falhas = [responder(200, conteudo)]

    assert ciclo() is False

    conferir_nada_mudou(caminho, ids, dados)
    assert avisos().strip()
    assert ciclo() is True
    assert not pendentes(caminho)


ACEITOS_ERRADOS = {
    "sem-o-campo": None,
    "nulo": lambda id_registro: None,
    # `id in texto` e `id in dicionario` dariam verdadeiro.
    "texto": lambda id_registro: id_registro,
    "dicionario": lambda id_registro: {id_registro: True},
    "numeros": lambda id_registro: [1, 2],
    "listas": lambda id_registro: [[id_registro]],
}


@pytest.mark.parametrize("aceitos", ACEITOS_ERRADOS.values(), ids=ACEITOS_ERRADOS)
def test_ca04_aceitos_com_formato_errado_nao_marcam_nada(
    caminho, servidor, ciclo, aceitos
):
    ids, dados = semear(caminho), ler_dados(caminho)

    def errar(servidor, pedido, corpo):
        resposta = {
            "agora": servidor.agora.isoformat(), "recusados": [],
            "versao_dados": None, "dados": None,
        }
        if aceitos:
            resposta["aceitos"] = aceitos(ids[0])
        responder(200, resposta)(servidor, pedido, corpo)

    servidor.falhas = [errar]

    assert ciclo() is False

    conferir_nada_mudou(caminho, ids, dados)


HORAS_ERRADAS = {
    "nula": None,
    "numero": 1,
    "texto": "ontem",
    "sem-fuso": "2027-02-10T11:45:00",
    "relogio-zerado": "1970-01-01T00:00:30+00:00",
    "um-segundo-antes": "2026-11-30T23:59:59-03:00",
    # Já é dezembro em UTC, mas ainda não em Fortaleza.
    "antes-em-outro-fuso": "2026-12-01T02:59:59+00:00",
    "depois-de-2100": "2101-01-02T00:00:00-03:00",
    # Trocar o fuso destas passa do limite do Python.
    "fim-dos-tempos": "9999-12-31T23:59:59-03:00",
    "comeco-dos-tempos": "0001-01-01T00:00:00+14:00",
}


@pytest.mark.parametrize("hora", [*HORAS_ERRADAS.values(), ...], ids=[*HORAS_ERRADAS, "ausente"])
def test_ca04_hora_errada_do_servidor_invalida_a_resposta_inteira(
    caminho, servidor, ciclo, avisos, hora
):
    aceito, recusado = semear(caminho, 2)
    dados = ler_dados(caminho)
    servidor.recusar = {recusado: "valor inválido"}
    com_foto = pacote()
    com_foto["cardapios"][0]["foto"] = servidor.publicar_foto(b"foto inventada")
    servidor.publicar(com_foto)

    def errar(servidor, pedido, corpo):
        resposta = servidor.processar(corpo) | {"agora": hora}
        if hora is ...:
            del resposta["agora"]
        responder(200, resposta)(servidor, pedido, corpo)

    servidor.falhas = [errar]

    assert ciclo() is False

    conferir_nada_mudou(caminho, [aceito, recusado], dados)
    assert servidor.fotos_pedidas == []
    assert avisos().strip()
    # A recusa também não valeu: os dois vão de novo no mesmo dia.
    servidor.recusar = {}
    assert ciclo() is True
    assert set(servidor.registros) == {aceito, recusado}
    assert not pendentes(caminho)


@pytest.mark.parametrize(
    "hora",
    [
        datetime(2026, 12, 1, tzinfo=FORTALEZA), datetime(2099, 12, 31, tzinfo=FORTALEZA),
    ],
    ids=["data-fixa", "fim-de-2099"],
)
def test_contrato_hora_do_servidor_dentro_dos_limites_vale(
    caminho, servidor, ciclo, hora
):
    semear(caminho)
    servidor.agora = hora

    assert ciclo() is True

    conferir_instante(ler_configuracao(caminho, "ultima_sincronizacao"), hora)
    assert not pendentes(caminho)


@pytest.mark.parametrize(
    "recusados",
    [None, ["id"], [{"motivo": "x"}], [{"id": ["lista"], "motivo": "x"}]],
    ids=str,
)
def test_ca04_recusados_com_formato_errado_nao_contam_como_sucesso(
    caminho, servidor, ciclo, recusados
):
    ids = semear(caminho)
    servidor.falhas = [
        lambda servidor, pedido, corpo: responder(
            200, servidor.processar(corpo) | {"recusados": recusados}
        )(servidor, pedido, corpo)
    ]

    assert ciclo() is False

    assert ler_configuracao(caminho, "ultima_sincronizacao") is None
    assert guardados(caminho) == set(ids)
    assert ciclo() is True
    assert set(servidor.registros) == set(ids)


# --- Tamanho da resposta -------------------------------------------------


def test_contrato_resposta_grande_abaixo_de_10_mb_vale(caminho, servidor, ciclo):
    servidor.publicar(pacote())
    servidor.falhas = [encher(9 * 1000 * 1000)]

    assert ciclo() is True

    assert ler_configuracao(caminho, "versao_dados") == servidor.versao


def test_contrato_resposta_acima_de_10_mb_e_descartada(caminho, servidor, ciclo):
    dados = ler_dados(caminho)
    servidor.publicar(pacote())
    servidor.falhas = [encher(11 * MEGA)]

    assert ciclo() is False

    assert ler_dados(caminho) == dados
    assert ciclo() is True


def test_contrato_resposta_sem_fim_e_abandonada_no_limite(servidor, ciclo, prazos):
    prazos(PRAZO_DA_REDE=8, PRAZO_DO_CICLO=8)
    mandado = []

    def sem_fim(servidor, pedido, corpo):
        # Sem Content-Length: só dá para descobrir o tamanho lendo.
        pedido.send_response(200)
        pedido.end_headers()
        while sum(mandado) < 200 * MEGA:
            pedido.wfile.write(b" " * MEGA)
            mandado.append(MEGA)

    servidor.falhas = [sem_fim]

    assert ciclo() is False

    # Folga para o que cabe nas filas da rede.
    assert sum(mandado) < 60 * MEGA


# --- CA-08: servidor lento ou preso --------------------------------------


@pytest.mark.parametrize(
    "falha", [prender, gotejar, gotejar_o_cabecalho],
    ids=["preso", "byte-a-byte", "cabecalho-byte-a-byte"],
)
def test_ca08_registrar_nao_espera_a_rotina_presa_na_rede(
    caminho, servidor, iniciar_ciclo, prazos, cliente, falha
):
    prazos(PRAZO_DA_REDE=1.5, PRAZO_DO_CICLO=1.5)
    semear(caminho)
    servidor.falhas = [falha]
    esperar_fim = iniciar_ciclo()
    aguardar(lambda: servidor.envios, "a rotina chamar o servidor")

    for vai_comer in (True, False, True):
        comeco = time.monotonic()
        assert postar(cliente, ALMEIDA, vai_comer).status_code == 200
        assert time.monotonic() - comeco < 0.7

    assert esperar_fim() is False
    assert iniciar_ciclo.duracao < 6
    assert len(pendentes(caminho)) == 2
    assert iniciar_ciclo()() is True
    assert not pendentes(caminho)


def test_ca08_o_prazo_do_ciclo_vale_para_a_soma_dos_lotes(
    caminho, servidor, ciclo, iniciar_ciclo, prazos
):
    prazos(PRAZO_DA_REDE=5, PRAZO_DO_CICLO=1)
    ids = semear(caminho, 3000)
    servidor.sempre = demorar(0.4)

    assert ciclo() is False

    assert iniciar_ciclo.duracao < 4
    assert len(servidor.envios) < 6
    # O que foi aceito a tempo não se perde.
    assert len(pendentes(caminho)) < 3000
    prazos(PRAZO_DO_CICLO=20)
    servidor.sempre = None
    assert ciclo() is True
    assert set(servidor.registros) == set(ids)
    assert not pendentes(caminho)


# --- Endereço do servidor ------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "", "127.0.0.1", "ftp://127.0.0.1", "file:///etc/hostname",
        "http://refeitorio.invalid", "http://192.0.2.1", "http://10.0.0.1:8000",
        "http://127.0.0.1.refeitorio.invalid", "http://localhost.refeitorio.invalid",
        "http://127.0.0.1@refeitorio.invalid", "http://localhost:80@refeitorio.invalid",
    ],
)
def test_contrato_endereco_recusado_avisa_e_nao_chama_ninguem(
    caminho, ciclo, avisos, rede, url
):
    ids, dados = semear(caminho), ler_dados(caminho)

    assert ciclo(TERMINAL_SERVIDOR_URL=url) is False

    assert rede == []
    assert avisos().strip()
    conferir_nada_mudou(caminho, ids, dados)


def test_contrato_sem_token_avisa_e_nao_chama_ninguem(caminho, servidor, ciclo, avisos):
    ids, dados = semear(caminho), ler_dados(caminho)

    assert ciclo(TERMINAL_TOKEN="") is False

    assert servidor.pedidos == []
    assert avisos().strip()
    conferir_nada_mudou(caminho, ids, dados)


def test_contrato_http_vale_para_localhost(servidor, ciclo):
    url = servidor.url.replace("127.0.0.1", "localhost")

    assert ciclo(TERMINAL_SERVIDOR_URL=url) is True

    assert servidor.envios


def test_contrato_https_comeca_pelo_tls_sem_mostrar_o_token(ciclo):
    recebido = []
    with socket.create_server(("127.0.0.1", 0)) as escuta:

        def atender():
            conexao, _ = escuta.accept()
            with conexao:
                conexao.settimeout(5)
                recebido.append(conexao.recv(65536))

        linha = threading.Thread(target=atender, daemon=True)
        linha.start()

        url = f"https://127.0.0.1:{escuta.getsockname()[1]}"
        assert ciclo(TERMINAL_SERVIDOR_URL=url) is False
        linha.join(5)

    assert recebido and recebido[0][:1] == b"\x16", "não é o começo de um TLS"
    assert TOKEN.encode() not in recebido[0]


def test_contrato_certificado_que_ninguem_garante_e_recusado(
    tmp_path, criar_servidor, caminho, ciclo
):
    if not shutil.which("openssl"):
        pytest.skip("sem openssl para criar o certificado de teste")
    chave, certificado = tmp_path / "teste.key", tmp_path / "teste.pem"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
            "-keyout", str(chave), "-out", str(certificado), "-subj", "/CN=localhost",
            "-addext", "subjectAltName=IP:127.0.0.1",
        ],
        check=True, capture_output=True,
    )
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(certificado, chave)
    impostor = criar_servidor(contexto_tls=contexto)
    ids, dados = semear(caminho), ler_dados(caminho)

    assert ciclo(TERMINAL_SERVIDOR_URL=impostor.url) is False

    assert impostor.pedidos == []
    conferir_nada_mudou(caminho, ids, dados)


# --- Limpeza dos 30 dias -------------------------------------------------


def test_contrato_so_o_enviado_ha_mais_de_30_dias_e_apagado(caminho, servidor, ciclo):
    semear(caminho, inicio=dias_atras(32), enviado=1)
    recente = semear(caminho, inicio=dias_atras(28), enviado=1)
    de_hoje = semear(caminho, inicio=agora(), enviado=1)

    assert ciclo() is True

    assert guardados(caminho) == {*recente, *de_hoje}


@pytest.mark.parametrize("tabela", ["registro", "registro_incerto"])
@pytest.mark.parametrize("situacao", ["recusado", "sem-resposta"])
def test_contrato_nao_enviado_nunca_e_apagado(caminho, servidor, ciclo, tabela, situacao):
    ids = semear(caminho, 2, tabela, inicio=dias_atras(400))
    if situacao == "recusado":
        servidor.recusar = dict.fromkeys(ids, "matricula desconhecida")
    else:
        servidor.ignorar = set(ids)

    ciclo()
    ciclo()

    assert guardados(caminho, tabela) == pendentes(caminho, tabela) == set(ids)


# --- Banco ---------------------------------------------------------------


def test_contrato_banco_faltando_avisa_e_nao_e_criado(tmp_path, ciclo, avisos):
    falta = tmp_path / "pasta que falta" / "terminal.sqlite3"

    assert ciclo(TERMINAL_BANCO=str(falta)) is False

    assert not falta.parent.exists()
    assert avisos().strip()


@pytest.mark.parametrize("estrago", ["inteiro", "no-meio"])
def test_contrato_banco_corrompido_fica_como_esta(tmp_path, caminho, ciclo, avisos, estrago):
    semear(caminho, 200)
    conteudo = caminho.read_bytes()
    if estrago == "inteiro":
        conteudo = b"isto nao e um banco" * 500
    else:
        conteudo = conteudo[:4096] + b"\xa5" * (len(conteudo) - 4096)
    caminho.write_bytes(conteudo)
    antes = sorted(os.listdir(tmp_path))

    assert ciclo() is False

    assert caminho.read_bytes() == conteudo
    assert [n for n in sorted(os.listdir(tmp_path)) if "corrompido" in n] == []
    assert set(antes) <= set(os.listdir(tmp_path)) | {
        f"{caminho.name}-wal", f"{caminho.name}-shm"
    }
    assert avisos().strip()


def test_contrato_banco_que_some_durante_a_rede_nao_e_recriado(caminho, servidor, ciclo):
    # O Flask renomeia o corrompido ao ligar, e a rotina pode estar no meio.
    ids = semear(caminho)
    guardado = f"{caminho}.guardado"

    def renomear(corpo):
        for sufixo in ("-wal", "-shm", ""):
            if os.path.exists(f"{caminho}{sufixo}"):
                os.rename(f"{caminho}{sufixo}", f"{guardado}{sufixo}")

    servidor.antes = renomear
    ciclo()

    assert not caminho.exists()
    assert guardados(guardado) == set(ids)


def test_contrato_banco_trocado_entre_ciclos_e_reaberto(caminho, servidor, ciclo):
    from refeitorio_terminal import banco

    assert ciclo() is True
    os.rename(caminho, f"{caminho}.guardado")
    banco.abrir_ou_recuperar(str(caminho))
    ids = semear(caminho)

    assert ciclo() is True

    assert set(servidor.registros) == set(ids)
    assert not pendentes(caminho)


def rodar_direto(caminho, sql):
    """Sem `banco.conectar`, que muda o modo do diário."""
    with closing(sqlite3.connect(caminho)) as conexao, conexao:
        return conexao.execute(sql).fetchall()


def test_contrato_a_rotina_nao_muda_o_modo_do_diario(caminho, servidor, ciclo):
    ids = semear(caminho)
    assert rodar_direto(caminho, "PRAGMA journal_mode = DELETE") == [("delete",)]

    assert ciclo() is True

    assert rodar_direto(caminho, "PRAGMA journal_mode") == [("delete",)]
    assert set(servidor.registros) == set(ids)


@pytest.mark.parametrize("situacao", ["arquivo-vazio", "sem-tabelas", "antes-do-024"])
def test_contrato_sem_as_tabelas_a_rotina_espera_e_nao_as_cria(
    tmp_path, caminho, servidor, ciclo, avisos, situacao
):
    if situacao == "antes-do-024":
        rodar_direto(caminho, "DROP TABLE registro_incerto")
    else:
        caminho = tmp_path / "novo.sqlite3"
        caminho.touch()
        if situacao == "sem-tabelas":
            rodar_direto(caminho, "PRAGMA journal_mode = WAL")
    estrutura = "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
    antes = rodar_direto(caminho, estrutura)

    assert ciclo(TERMINAL_BANCO=str(caminho)) is False

    assert rodar_direto(caminho, estrutura) == antes
    assert servidor.pedidos == []
    assert avisos().strip()
