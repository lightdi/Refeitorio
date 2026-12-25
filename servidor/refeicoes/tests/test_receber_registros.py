"""Spec 022: API que recebe os registros. Todos os dados são fictícios.

Tudo passa pelas rotas. O token do terminal é gravado aqui pelo resumo SHA-256,
sem depender das telas do spec 021.
"""

import hashlib
import json
import logging
import re
import uuid
from datetime import date, datetime, timedelta, timezone as fuso

import pytest
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import DatabaseError, connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from cadastros.models import Aluno, Turma
from refeicoes.models import Registro, RegistroIncerto, Terminal
from test_modelos_refeicoes import (
    criar_aluno,
    criar_refeitorio,
    criar_terminal,
    criar_turma,
    gravar,
)

pytestmark = pytest.mark.django_db

HORA = "/api/v1/hora"
SINCRONIZAR = "/api/v1/sincronizar"
ROTAS = pytest.mark.parametrize(
    ("metodo", "rota"), [("get", HORA), ("post", SINCRONIZAR)], ids=["hora", "sincronizar"]
)

MATRICULA_DESCONHECIDA = "matricula desconhecida"
TURMA_DESCONHECIDA = "turma desconhecida"
VALOR_INVALIDO = "valor invalido"
DATA_DIFERENTE = "data diferente do dia do registro"
ID_JA_USADO = "id ja usado"
INCERTO_RESOLVIDO = "registro incerto ja resolvido"

FORTALEZA = fuso(timedelta(hours=-3))
DIA = date(2026, 3, 10)
MEIO_DIA = datetime(2026, 3, 10, 12, 0, tzinfo=FORTALEZA)
MINUTO = timedelta(minutes=1)
TOKEN = "token-ficticio-da-fila-um"
OUTRO_TOKEN = "token-ficticio-da-fila-dois"


# Apoio, usado também por test_receber_simultaneo.py


def resumo(token):
    return hashlib.sha256(token.encode()).hexdigest()


def terminal_com_token(token, nome="Terminal Exemplo", **campos):
    return criar_terminal(
        nome,
        criar_refeitorio(f"Refeitório do {nome}"),
        resumo_do_token=resumo(token),
        **campos,
    )


def registro(aluno, em=MEIO_DIA, **trocas):
    """Um registro como o terminal envia. `data` sai do dia de `em` em Fortaleza."""
    return {
        "id": str(uuid.uuid4()),
        "matricula": aluno.matricula,
        "turma_id": aluno.turma_id,
        "data": em.astimezone(FORTALEZA).date().isoformat(),
        "refeicao": "almoco",
        "tipo": "presenca",
        "vai_comer": True,
        "registrado_em": em.isoformat(),
        "data_incerta": False,
        **trocas,
    }


def chamar(metodo, rota, token=TOKEN, corpo=None, tipo="application/json", **extra):
    """Sempre exige CSRF de quem não o dispensa, e devolve o 500 em vez do erro."""
    navegador = extra.pop("navegador", None) or Client(enforce_csrf_checks=True)
    navegador.raise_request_exception = False
    if token is not None:
        extra["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    extra["CONTENT_TYPE"] = tipo  # o cliente de teste o omite com o corpo vazio
    return navegador.generic(metodo.upper(), rota, corpo or b"", content_type=tipo, **extra)


def corpo_com(*registros):
    return json.dumps({"versao_dados": None, "registros": registros}).encode()


def enviar(*registros, token=TOKEN):
    return chamar("post", SINCRONIZAR, token, corpo_com(*registros))


def do_json(resposta, status=200):
    assert resposta.status_code == status, resposta.content[:300]
    assert resposta["Content-Type"].split(";")[0] == "application/json"
    return resposta.json()


def ids(*registros):
    return {r["id"] for r in registros}


def conferir(resposta, aceitos=(), recusados=None):
    """Confere a resposta inteira. `recusados` vai de `id` a motivo."""
    lido = do_json(resposta)
    assert {r["id"]: r["motivo"] for r in lido["recusados"]} == (recusados or {})
    assert set(lido["aceitos"]) == ids(*aceitos)
    return lido


def linhas(modelo=Registro):
    return list(modelo.objects.order_by("pk").values())


def tudo():
    return linhas(Registro), linhas(RegistroIncerto), linhas(Terminal)


def gravado(aluno, terminal, em=MEIO_DIA, modelo=Registro, **trocas):
    """Grava direto no banco, como se tivesse chegado antes."""
    campos = {
        "id": uuid.uuid4(),
        "aluno": aluno,
        "turma": aluno.turma,
        "refeitorio": terminal.refeitorio,
        "terminal": terminal,
        "data": em.astimezone(FORTALEZA).date(),
        "refeicao": "almoco",
        "tipo": "presenca",
        "vai_comer": True,
        "registrado_em": em,
        "recebido_em": em + MINUTO,
        **trocas,
    }
    return gravar(modelo, **campos)


def grava_registro(sql):
    """O comando escreve na tabela de registros, e não na de incertos."""
    return re.match(r"\s*(INSERT|UPDATE|MERGE|WITH)\b", sql, re.IGNORECASE) and re.search(
        rf"\b{Registro._meta.db_table}\b", sql
    )


@pytest.fixture
def terminal():
    return terminal_com_token(TOKEN)


@pytest.fixture
def outro_terminal():
    return terminal_com_token(OUTRO_TOKEN, "Outro Terminal")


@pytest.fixture
def turma():
    return criar_turma()


@pytest.fixture
def aluno(turma):
    return criar_aluno(turma)


@pytest.fixture
def bia(turma):
    return criar_aluno(turma, "00456", "Aluna Exemplo Barros")


@pytest.fixture
def caio(turma):
    return criar_aluno(turma, "00789", "Aluno Exemplo Cunha")


# Formato da resposta


def test_contrato_hora_do_servidor_com_fuso(terminal):
    antes = timezone.now()
    lido = do_json(chamar("get", HORA))
    depois = timezone.now()

    assert set(lido) == {"agora"}
    agora = datetime.fromisoformat(lido["agora"])
    assert agora.utcoffset() is not None
    assert antes - timedelta(seconds=1) <= agora <= depois


def test_contrato_resposta_da_sincronizacao(terminal, aluno):
    enviado = registro(aluno)
    antes = timezone.now()

    lido = conferir(enviar(enviado), aceitos=[enviado])

    assert set(lido) == {"agora", "aceitos", "recusados", "versao_dados", "dados"}
    agora = datetime.fromisoformat(lido["agora"])
    assert agora.utcoffset() is not None
    assert antes - timedelta(seconds=1) <= agora <= timezone.now()


def test_contrato_grava_todos_os_campos_com_o_refeitorio_do_terminal(
    terminal, outro_terminal, aluno
):
    enviado = registro(aluno, refeicao="janta", tipo="intencao", vai_comer=False)
    antes = timezone.now()

    conferir(enviar(enviado, token=OUTRO_TOKEN), aceitos=[enviado])

    [linha] = linhas()
    assert antes <= linha.pop("recebido_em") <= timezone.now()
    assert linha == {
        "id": uuid.UUID(enviado["id"]),
        "aluno_id": aluno.pk,
        "turma_id": aluno.turma_id,
        "refeitorio_id": outro_terminal.refeitorio_id,
        "terminal_id": outro_terminal.pk,
        "data": DIA,
        "refeicao": "janta",
        "tipo": "intencao",
        "vai_comer": False,
        "registrado_em": MEIO_DIA,
    }


def test_contrato_versao_dos_dados_enviada_nao_muda_o_recebimento(terminal, aluno):
    """O que volta em `versao_dados` e `dados` está em test_pacote_de_dados.py."""
    enviado = registro(aluno)
    corpo = json.dumps({"versao_dados": "a" * 64, "registros": [enviado]})

    conferir(chamar("post", SINCRONIZAR, corpo=corpo), aceitos=[enviado])

    assert Registro.objects.get().pk == uuid.UUID(enviado["id"])


@pytest.mark.parametrize(
    "forma", [str.upper, lambda i: i.replace("-", "")], ids=["maiusculo", "sem-hifen"]
)
def test_contrato_id_volta_como_foi_enviado(terminal, aluno, forma):
    """O terminal procura pelo texto que tem no banco dele."""
    enviado = registro(aluno)
    enviado["id"] = forma(enviado["id"])

    conferir(enviar(enviado), aceitos=[enviado])

    assert Registro.objects.get().pk == uuid.UUID(enviado["id"])


# CA-01: envio repetido


def test_ca01_envio_repetido_volta_aceito_e_nao_duplica(terminal, aluno, bia, caio):
    lote = [registro(aluno), registro(bia, vai_comer=False), registro(caio, data_incerta=True)]
    conferir(enviar(*lote), aceitos=lote)
    antes = linhas(Registro), linhas(RegistroIncerto)

    for _ in range(2):
        conferir(enviar(*lote), aceitos=lote)

    assert (linhas(Registro), linhas(RegistroIncerto)) == antes
    assert [len(tabela) for tabela in antes] == [2, 1]


def test_ca01_repetido_depois_de_trocar_o_refeitorio_do_terminal_nada_muda(terminal, aluno):
    enviado = registro(aluno)
    conferir(enviar(enviado), aceitos=[enviado])
    antes = linhas()
    Terminal.objects.update(refeitorio=criar_refeitorio("Refeitório Novo"))

    conferir(enviar(enviado), aceitos=[enviado])

    assert linhas() == antes


def test_ca01_mesmo_id_repetido_no_lote_grava_um(terminal, aluno, bia):
    repetido = registro(aluno)
    lote = [repetido, registro(bia), dict(repetido)]

    conferir(enviar(*lote), aceitos=lote)

    assert {r["id"] for r in linhas()} == {uuid.UUID(i) for i in ids(*lote)}


@pytest.mark.parametrize("ordem", [1, -1], ids=["antigo-primeiro", "novo-primeiro"])
def test_ca01_mesmo_id_no_lote_com_o_desfazer_vale_o_mais_recente(terminal, aluno, ordem):
    almocou = registro(aluno)
    desfez = registro(aluno, MEIO_DIA + MINUTO, id=almocou["id"], vai_comer=False)

    conferir(enviar(*[almocou, desfez][::ordem]), aceitos=[almocou])

    lido = Registro.objects.get()
    assert (lido.vai_comer, lido.registrado_em) == (False, MEIO_DIA + MINUTO)


# CA-03: o mais recente vale


@pytest.mark.parametrize("mesmo_id", [True, False], ids=["mesmo-id", "outro-id"])
@pytest.mark.parametrize("vai_comer", [True, False], ids=["almocar", "desfazer"])
def test_ca03_mais_antigo_e_aceito_e_o_gravado_nao_muda(terminal, aluno, vai_comer, mesmo_id):
    atual = gravado(aluno, terminal, vai_comer=not vai_comer)
    antes = linhas()
    antigo = registro(aluno, MEIO_DIA - timedelta(microseconds=1), vai_comer=vai_comer)
    if mesmo_id:
        antigo["id"] = str(atual.pk)

    conferir(enviar(antigo), aceitos=[antigo])

    assert linhas() == antes


@pytest.mark.parametrize("mesmo_id", [True, False], ids=["mesmo-id", "outro-id"])
@pytest.mark.parametrize("vai_comer", [True, False], ids=["almocar", "desfazer"])
def test_ca03_mais_recente_atualiza_o_registro_e_o_recebido_em(
    terminal, aluno, vai_comer, mesmo_id
):
    atual = gravado(aluno, terminal, vai_comer=not vai_comer)
    novo = registro(aluno, MEIO_DIA + timedelta(microseconds=1), vai_comer=vai_comer)
    if mesmo_id:
        novo["id"] = str(atual.pk)
    antes = timezone.now()

    conferir(enviar(novo), aceitos=[novo])

    lido = Registro.objects.get()
    assert lido.vai_comer is vai_comer
    assert lido.registrado_em == MEIO_DIA + timedelta(microseconds=1)
    assert antes <= lido.recebido_em <= timezone.now()


def test_ca03_hora_empatada_nada_muda(terminal, outro_terminal, aluno):
    gravado(aluno, terminal)
    antes = linhas()
    # A mesma hora, escrita em outro fuso.
    empatado = registro(aluno, MEIO_DIA.astimezone(fuso.utc), vai_comer=False)

    conferir(enviar(empatado, token=OUTRO_TOKEN), aceitos=[empatado])

    assert linhas() == antes


def test_ca03_a_comparacao_e_da_hora_e_nao_do_texto(terminal, aluno):
    gravado(aluno, terminal)
    antes = linhas()
    # "14:59" em UTC é 11:59 em Fortaleza: parece maior, mas é mais antigo.
    antigo = registro(aluno, (MEIO_DIA - MINUTO).astimezone(fuso.utc), vai_comer=False)

    conferir(enviar(antigo), aceitos=[antigo])

    assert linhas() == antes


@pytest.mark.parametrize("ordem", [1, -1], ids=["antigo-primeiro", "novo-primeiro"])
@pytest.mark.parametrize("ja_gravado", [False, True], ids=["novo-no-banco", "ja-no-banco"])
def test_ca03_mesmo_aluno_duas_vezes_no_lote_vale_o_mais_recente(
    terminal, aluno, bia, ja_gravado, ordem
):
    if ja_gravado:
        gravado(aluno, terminal, MEIO_DIA - MINUTO)
    par = [registro(aluno), registro(aluno, MEIO_DIA + MINUTO, vai_comer=False)]
    lote = [*par[::ordem], registro(bia)]

    conferir(enviar(*lote), aceitos=lote)

    lido = Registro.objects.get(aluno=aluno)
    assert (lido.vai_comer, lido.registrado_em) == (False, MEIO_DIA + MINUTO)
    assert Registro.objects.count() == 2


def test_ca03_mesmo_aluno_e_mesma_hora_no_lote_grava_um(terminal, aluno):
    lote = [registro(aluno), registro(aluno, vai_comer=False)]

    conferir(enviar(*lote), aceitos=lote)

    assert Registro.objects.count() == 1


@pytest.mark.parametrize(
    "trocas",
    [{"refeicao": "janta"}, {"tipo": "intencao"}, {"em": MEIO_DIA + timedelta(days=1)}],
    ids=["refeicao", "tipo", "data"],
)
def test_ca03_outra_refeicao_tipo_ou_dia_e_outro_registro(terminal, aluno, trocas):
    lote = [registro(aluno), registro(aluno, **trocas)]

    conferir(enviar(*lote), aceitos=lote)

    assert {r["id"] for r in linhas()} == {uuid.UUID(i) for i in ids(*lote)}


# CA-04: nos dois refeitórios


@pytest.mark.parametrize("mais_novo_chega", ["primeiro", "depois"])
def test_ca04_aluno_nos_dois_refeitorios_conta_no_do_mais_recente(
    terminal, outro_terminal, aluno, mais_novo_chega
):
    antigo = registro(aluno)
    novo = registro(aluno, MEIO_DIA + MINUTO)
    envios = [(antigo, TOKEN), (novo, OUTRO_TOKEN)]
    if mais_novo_chega == "primeiro":
        envios.reverse()

    for enviado, token in envios:
        conferir(enviar(enviado, token=token), aceitos=[enviado])

    lido = Registro.objects.get()
    assert lido.terminal == outro_terminal
    assert lido.refeitorio == outro_terminal.refeitorio
    assert lido.registrado_em == MEIO_DIA + MINUTO


# CA-05: cada registro é avaliado sozinho


def confere_recusa(aluno, bia, ruim, motivos):
    """O ruim fica entre dois válidos: só ele volta, com um dos `motivos`."""
    lote = [registro(aluno), ruim, registro(bia)]

    lido = do_json(enviar(*lote))

    assert [r["id"] for r in lido["recusados"]] == [ruim["id"]]
    assert lido["recusados"][0]["motivo"] in motivos
    assert set(lido["aceitos"]) == ids(lote[0], lote[2])
    assert {r["id"] for r in linhas()} == {uuid.UUID(i) for i in ids(lote[0], lote[2])}
    assert linhas(RegistroIncerto) == []
    assert Terminal.objects.get().recusados == 1


@pytest.mark.parametrize("incerta", [False, True], ids=["certo", "incerto"])
def test_ca05_matricula_desconhecida(terminal, aluno, bia, caio, incerta):
    ruim = registro(caio, matricula="99999", data_incerta=incerta)
    confere_recusa(aluno, bia, ruim, {MATRICULA_DESCONHECIDA})


@pytest.mark.parametrize("incerta", [False, True], ids=["certo", "incerto"])
def test_ca05_turma_desconhecida(terminal, aluno, bia, caio, incerta):
    inexistente = Turma.objects.order_by("-pk").first().pk + 1000
    ruim = registro(caio, turma_id=inexistente, data_incerta=incerta)
    confere_recusa(aluno, bia, ruim, {TURMA_DESCONHECIDA})


INVALIDOS = [
    ("matricula", [None, "", ["00789"], {"a": 1}, True]),
    ("turma_id", [None, "", True, 1.5, [1], {"id": 1}]),
    ("refeicao", [None, "", "lanche", "ALMOCO", "almoço", 1, ["almoco"], {"a": 1}]),
    ("tipo", [None, "", "falta", 1, ["presenca"], {"a": 1}]),
    ("vai_comer", [None, "", "true", "false", "nao", 0, 1, [], {}]),
    ("data_incerta", [None, "", "true", "false", 0, 1, []]),
    (
        "data",
        [None, "", "10/03/2026", "2026-02-30", "2026-13-01", "0000-01-01", "10000-01-01",
         "-2026-03-10", "2026-03-10T12:00:00-03:00", 20260310, ["2026-03-10"], "ontem"],
    ),
    (
        "registrado_em",
        [None, "", "2026-03-10", "2026-03-10T12:00:00", "2026-03-10T25:00:00-03:00",
         "10000-03-10T12:00:00-03:00", "12:00", 1773154800, ["2026"], "agora"],
    ),
]  # fmt: skip


@pytest.mark.parametrize(
    ("campo", "valor"),
    [pytest.param(c, v, id=f"{c}-{json.dumps(v)}") for c, valores in INVALIDOS for v in valores],
)
def test_ca05_valor_invalido(terminal, aluno, bia, caio, campo, valor):
    ruim = {**registro(caio), campo: valor}
    motivos = {VALOR_INVALIDO}
    if valor == "" and campo == "matricula":
        motivos.add(MATRICULA_DESCONHECIDA)
    confere_recusa(aluno, bia, ruim, motivos)


def test_ca05_matricula_como_numero_nao_vira_a_de_outro_aluno(terminal, aluno, bia, turma):
    """Um número perdeu os zeros: poderia ser de "123" ou de "00123"."""
    outro = criar_aluno(turma, "123", "Aluno Exemplo Dantas")
    confere_recusa(aluno, bia, registro(outro, matricula=123), {VALOR_INVALIDO})


def test_ca05_turma_existente_como_texto_e_recusada(terminal, aluno, bia, caio):
    ruim = registro(caio, turma_id=str(caio.turma_id))
    confere_recusa(aluno, bia, ruim, {VALOR_INVALIDO})


@pytest.mark.parametrize("turma_id", [0, -1, 2**31, 2**63, 10**30])
def test_ca05_numero_de_turma_fora_do_intervalo(terminal, aluno, bia, caio, turma_id):
    ruim = registro(caio, turma_id=turma_id)
    confere_recusa(aluno, bia, ruim, {TURMA_DESCONHECIDA, VALOR_INVALIDO})


@pytest.mark.parametrize("campo", ["matricula", "refeicao", "tipo", "data", "registrado_em"])
@pytest.mark.parametrize(
    "texto", ["00\x00789", "\x00", "\ud800", "x" * 100_000], ids=lambda t: ascii(t[:8])
)
def test_ca05_nulo_unicode_invalido_e_texto_enorme(terminal, aluno, bia, caio, campo, texto):
    confere_recusa(
        aluno, bia, registro(caio, **{campo: texto}), {VALOR_INVALIDO, MATRICULA_DESCONHECIDA}
    )


@pytest.mark.parametrize(
    ("data", "registrado_em"),
    [
        pytest.param("0001-01-01", "0001-01-01T00:00:00+14:00", id="antes-do-ano-1"),
        pytest.param("9999-12-31", "9999-12-31T23:59:59-03:00", id="depois-de-9999-em-utc"),
    ],
)
@pytest.mark.parametrize("incerta", [False, True], ids=["certo", "incerto"])
def test_ca05_hora_que_nao_cabe_em_outro_fuso(
    terminal, aluno, bia, caio, data, registrado_em, incerta
):
    """O PostgreSQL até guarda o ano 10000, mas depois ninguém consegue ler a tabela."""
    ruim = registro(caio, data=data, registrado_em=registrado_em, data_incerta=incerta)
    confere_recusa(aluno, bia, ruim, {VALOR_INVALIDO, DATA_DIFERENTE})


@pytest.mark.parametrize("campo", [c for c, _ in INVALIDOS])
def test_ca05_campo_faltando(terminal, aluno, bia, caio, campo):
    ruim = registro(caio)
    del ruim[campo]
    confere_recusa(aluno, bia, ruim, {VALOR_INVALIDO})


def test_contrato_campo_a_mais_e_ignorado(terminal, aluno):
    """Inclusive os que tentam escolher o que vem do token."""
    enviado = registro(
        aluno, boot_id="abc", terminal=999, refeitorio_id=999, recebido_em="2020-01-01"
    )
    corpo = json.dumps({"versao_dados": None, "registros": [enviado], "novidade": {"a": [1]}})

    conferir(chamar("post", SINCRONIZAR, corpo=corpo), aceitos=[enviado])

    lido = Registro.objects.get()
    assert (lido.terminal, lido.refeitorio) == (terminal, terminal.refeitorio)
    assert lido.recebido_em.year > 2020


@pytest.mark.parametrize(
    "valor", [None, "", "abc", 1, [], {}, "\x00", "\ud800", "FALTA"], ids=ascii
)
def test_ca05_id_ausente_ou_invalido_recusa_so_aquele(terminal, aluno, bia, caio, valor):
    lote = [registro(aluno), registro(caio, id=valor), registro(bia)]
    bons = [lote[0], lote[2]]
    if valor == "FALTA":
        del lote[1]["id"]

    lido = do_json(enviar(*lote))

    assert [r["motivo"] for r in lido["recusados"]] == [VALOR_INVALIDO]
    assert set(lido["aceitos"]) == ids(*bons)
    assert {str(r["id"]) for r in linhas()} == ids(*bons)
    assert Terminal.objects.get().recusados == 1


@pytest.mark.parametrize(
    ("registrado_em", "data", "aceito"),
    [
        ("2026-03-10T22:30:00-03:00", "2026-03-10", True),
        ("2026-03-10T22:30:00-03:00", "2026-03-11", False),
        ("2026-03-11T01:30:00Z", "2026-03-10", True),
        ("2026-03-11T01:30:00Z", "2026-03-11", False),
        ("2026-03-11T00:30:00-03:00", "2026-03-11", True),
        ("2026-03-11T00:30:00-03:00", "2026-03-10", False),
        ("2026-03-11T03:30:00+00:00", "2026-03-11", True),
        ("2026-03-10T23:59:59.999999-03:00", "2026-03-10", True),
        ("2026-03-11T00:00:00-03:00", "2026-03-10", False),
    ],
)
def test_ca05_data_e_a_do_dia_em_fortaleza(
    terminal, aluno, bia, caio, registrado_em, data, aceito
):
    enviado = registro(caio, registrado_em=registrado_em, data=data)
    if not aceito:
        confere_recusa(aluno, bia, enviado, {DATA_DIFERENTE})
        return

    conferir(enviar(enviado), aceitos=[enviado])

    lido = Registro.objects.get()
    assert lido.data.isoformat() == data
    assert lido.registrado_em == datetime.fromisoformat(registrado_em)


# `id` já usado por outra chave


def outra_chave(campo, bia):
    """O que muda no registro para ele ter outra chave."""
    return {
        "matricula": {"matricula": bia.matricula},
        "data": {
            "data": (DIA + timedelta(days=1)).isoformat(),
            "registrado_em": (MEIO_DIA + timedelta(days=1)).isoformat(),
        },
        "refeicao": {"refeicao": "janta"},
        "tipo": {"tipo": "intencao"},
    }[campo]


CHAVE = pytest.mark.parametrize("campo", ["matricula", "data", "refeicao", "tipo"])
INCERTA = pytest.mark.parametrize("incerta", [False, True], ids=["chega-certo", "chega-incerto"])


@INCERTA
@pytest.mark.parametrize(
    ("modelo", "campo"),
    [
        *((Registro, campo) for campo in ("matricula", "data", "refeicao", "tipo")),
        # No incerto, a data pode mudar: veja os testes de "Incerto que volta".
        *((RegistroIncerto, campo) for campo in ("matricula", "refeicao", "tipo")),
    ],
)
def test_ca05_id_usado_no_banco_com_outra_chave(
    terminal, aluno, bia, caio, modelo, incerta, campo
):
    usado = gravado(aluno, terminal, modelo=modelo)
    antes = tudo()[:2]
    ruim = registro(aluno, id=str(usado.pk), data_incerta=incerta)
    ruim.update(outra_chave(campo, bia))
    # Mais novo que o gravado: não pode tomar o lugar dele.
    ruim["registrado_em"] = (
        datetime.fromisoformat(ruim["registrado_em"]) + MINUTO
    ).isoformat()
    bom = registro(caio)

    conferir(enviar(ruim, bom), aceitos=[bom], recusados={ruim["id"]: ID_JA_USADO})

    Registro.objects.filter(pk=bom["id"]).delete()
    assert tudo()[:2] == antes


@CHAVE
@pytest.mark.parametrize(
    "incertas", [(False, False), (True, True), (False, True), (True, False)], ids=str
)
def test_ca05_id_com_duas_chaves_no_mesmo_lote(terminal, aluno, bia, caio, incertas, campo):
    """O spec não diz qual das duas fica. Nunca ficam as duas, e a recusa aparece."""
    um = registro(aluno, data_incerta=incertas[0])
    dois = {**um, **outra_chave(campo, bia), "data_incerta": incertas[1]}
    bom = registro(caio)

    lido = do_json(enviar(um, dois, bom))

    assert {(r["id"], r["motivo"]) for r in lido["recusados"]} == {(um["id"], ID_JA_USADO)}
    assert bom["id"] in lido["aceitos"]
    assert Registro.objects.filter(pk=bom["id"]).exists()
    guardados = [r["id"] for r in linhas(Registro) + linhas(RegistroIncerto)]
    assert guardados.count(uuid.UUID(um["id"])) <= 1


def test_ca05_id_usado_nao_toma_o_lugar_do_registro_de_outra_chave(terminal, aluno, bia):
    usado = gravado(aluno, terminal)
    gravado(bia, terminal)
    antes = linhas()
    ruim = registro(bia, MEIO_DIA + MINUTO, id=str(usado.pk), vai_comer=False)

    conferir(enviar(ruim), recusados={ruim["id"]: ID_JA_USADO})

    assert linhas() == antes


def test_ca05_id_do_mais_recente_passa_a_ser_o_usado(terminal, aluno, bia):
    gravado(aluno, terminal)
    novo = registro(aluno, MEIO_DIA + MINUTO)
    conferir(enviar(novo), aceitos=[novo])
    antes = linhas()
    ruim = registro(bia, id=novo["id"])

    conferir(enviar(ruim), recusados={ruim["id"]: ID_JA_USADO})

    assert linhas() == antes


# Incerto que volta


RESULTADOS = ["aceito", "repetido", "descartado"]
SITUACOES = pytest.mark.parametrize("resultado", [None, *RESULTADOS])
AMANHA = MEIO_DIA + timedelta(days=1)


def resolver(resultado):
    """Resolve todos os incertos, como a tela do spec 028 fará."""
    pessoa, _ = get_user_model().objects.get_or_create(username="pessoa.exemplo")
    RegistroIncerto.objects.update(
        resolvido_em=timezone.now(), resolvido_por=pessoa, resultado=resultado
    )


def incerto_guardado(aluno, terminal, resultado=None):
    """Com "aceito", o dia certo fica em `Registro`, e pode ter o mesmo `id`."""
    guardado = gravado(aluno, terminal, modelo=RegistroIncerto)
    if resultado:
        resolver(resultado)
    if resultado == "aceito":
        gravado(aluno, terminal, MEIO_DIA - timedelta(days=9), id=guardado.pk)
    return guardado


MUDANCAS = {
    "mais-novo": MEIO_DIA + MINUTO,
    "mais-novo-de-outro-dia": AMANHA,
    "mais-antigo": MEIO_DIA - MINUTO,
    "mais-antigo-de-outro-dia": MEIO_DIA - timedelta(days=1),
}
OUTRA_HORA = pytest.mark.parametrize("em", MUDANCAS.values(), ids=MUDANCAS)


@SITUACOES
@pytest.mark.parametrize("em", list(MUDANCAS.values())[2:], ids=list(MUDANCAS)[2:])
def test_ca01_incerto_mais_antigo_que_o_guardado_e_aceito_e_nada_muda(
    terminal, aluno, em, resultado
):
    guardado = incerto_guardado(aluno, terminal, resultado)
    antes = tudo()[:2]
    enviado = registro(aluno, em, id=str(guardado.pk), data_incerta=True, vai_comer=False)

    conferir(enviar(enviado), aceitos=[enviado])

    assert tudo()[:2] == antes


@SITUACOES
@INCERTA
@pytest.mark.parametrize("escrito_em", [FORTALEZA, fuso.utc], ids=["fortaleza", "utc"])
def test_ca06_mesma_hora_reenviada_quando_o_dia_errado_chega_nao_conta(
    terminal, aluno, escrito_em, incerta, resultado
):
    """Gravado com a data de 24/01 por engano e reenviado em 24/01.

    A hora já não está no futuro, mas o dia continua errado.
    """
    # Chegou um mês antes da hora que o terminal gravou.
    guardado = gravado(
        aluno, terminal, modelo=RegistroIncerto, recebido_em=MEIO_DIA - timedelta(days=30)
    )
    if resultado:
        resolver(resultado)
    antes = tudo()[:2]
    enviado = registro(
        aluno, MEIO_DIA.astimezone(escrito_em), id=str(guardado.pk), data_incerta=incerta
    )

    for _ in range(2):
        conferir(enviar(enviado), aceitos=[enviado])

    assert tudo()[:2] == antes


def test_ca06_relogio_adiantado_e_depois_corrigido_para_tras(terminal, aluno):
    """O caminho inteiro pela API: a hora certa é menor que a errada."""
    agora = timezone.now()
    adiantado = registro(aluno, agora + timedelta(days=30))
    conferir(enviar(adiantado), aceitos=[adiantado])
    assert linhas() == []
    corrigido = registro(aluno, agora - MINUTO, id=adiantado["id"])

    conferir(enviar(corrigido), aceitos=[corrigido])

    assert linhas(RegistroIncerto) == []
    lido = Registro.objects.get()
    assert (str(lido.pk), lido.registrado_em) == (adiantado["id"], agora - MINUTO)
    assert lido.data.isoformat() == corrigido["data"]


@pytest.mark.parametrize("em", [MEIO_DIA + MINUTO, AMANHA], ids=["mesmo-dia", "outro-dia"])
def test_ca06_incerto_mais_novo_atualiza_o_guardado(terminal, aluno, em):
    guardado = incerto_guardado(aluno, terminal)
    enviado = registro(aluno, em, id=str(guardado.pk), data_incerta=True, vai_comer=False)
    enviado["turma_id"] = criar_turma("2º ano").pk
    antes = timezone.now()

    conferir(enviar(enviado), aceitos=[enviado])

    assert linhas() == []
    lido = RegistroIncerto.objects.get()
    assert lido.pk == guardado.pk
    assert (lido.registrado_em, lido.data.isoformat()) == (em, enviado["data"])
    assert (lido.vai_comer, lido.turma_id) == (False, enviado["turma_id"])
    assert antes <= lido.recebido_em <= timezone.now()
    assert (lido.resolvido_em, lido.resultado) == (None, "")


def test_ca06_guardado_que_volta_no_futuro_continua_incerto(terminal, aluno):
    """Sem `data_incerta`, mas adiantado: também chega incerto."""
    guardado = incerto_guardado(aluno, terminal)
    em = timezone.now() + timedelta(days=2)
    enviado = registro(aluno, em, id=str(guardado.pk))

    conferir(enviar(enviado), aceitos=[enviado])

    assert linhas() == []
    assert RegistroIncerto.objects.get().registrado_em == em


@OUTRA_HORA
def test_ca06_guardado_que_volta_certo_com_outra_hora_vai_para_registro(
    terminal, aluno, bia, em
):
    guardado = incerto_guardado(aluno, terminal)
    da_bia = incerto_guardado(bia, terminal)
    enviado = registro(aluno, em, id=str(guardado.pk), vai_comer=False)

    for _ in range(2):  # o reenvio não o devolve para os incertos
        conferir(enviar(enviado), aceitos=[enviado])

        lido = Registro.objects.get()
        assert (lido.pk, lido.registrado_em) == (guardado.pk, em)
        assert (lido.data.isoformat(), lido.vai_comer) == (enviado["data"], False)
        assert RegistroIncerto.objects.get() == da_bia


@pytest.mark.parametrize(
    "em", [AMANHA, MEIO_DIA - timedelta(days=1)], ids=["hora-maior", "hora-menor"]
)
@pytest.mark.parametrize(
    "diferenca", [-MINUTO, 0 * MINUTO, MINUTO], ids=["antigo", "igual", "novo"]
)
def test_ca06_guardado_que_volta_certo_e_ja_ha_registro_na_chave(
    terminal, outro_terminal, aluno, diferenca, em
):
    """Sai dos incertos nos três casos. Em `Registro`, vale o mais recente."""
    guardado = incerto_guardado(aluno, terminal)
    gravado(aluno, outro_terminal, em + diferenca)
    antes = linhas()
    enviado = registro(aluno, em, id=str(guardado.pk), vai_comer=False)

    conferir(enviar(enviado), aceitos=[enviado])

    assert linhas(RegistroIncerto) == []
    if diferenca < 0 * MINUTO:
        lido = Registro.objects.get()
        assert (lido.registrado_em, lido.vai_comer) == (em, False)
        assert (lido.terminal, lido.refeitorio) == (terminal, terminal.refeitorio)
    else:
        assert linhas() == antes


@pytest.mark.parametrize(
    ("incerta", "em"),
    [
        *(pytest.param(False, em, id=f"certo-{nome}") for nome, em in MUDANCAS.items()),
        *(
            pytest.param(True, em, id=f"incerto-{nome}")
            for nome, em in list(MUDANCAS.items())[:2]
        ),
    ],
)
@pytest.mark.parametrize("resultado", RESULTADOS)
def test_ca05_resolvido_que_volta_mudado_e_recusado(
    terminal, aluno, bia, em, incerta, resultado
):
    guardado = incerto_guardado(aluno, terminal, resultado)
    antes = tudo()[:2]
    ruim = registro(aluno, em, id=str(guardado.pk), data_incerta=incerta, vai_comer=False)
    bom = registro(bia)

    conferir(enviar(ruim, bom), aceitos=[bom], recusados={ruim["id"]: INCERTO_RESOLVIDO})

    Registro.objects.filter(pk=bom["id"]).delete()
    assert tudo()[:2] == antes


@pytest.mark.parametrize("resultado", RESULTADOS)
def test_ca05_id_de_incerto_resolvido_de_outro_aluno(terminal, aluno, bia, resultado):
    guardado = incerto_guardado(aluno, terminal, resultado)
    antes = tudo()[:2]
    ruim = registro(bia, MEIO_DIA + MINUTO, id=str(guardado.pk))

    conferir(enviar(ruim), recusados={ruim["id"]: ID_JA_USADO})

    assert tudo()[:2] == antes


@pytest.mark.parametrize(
    ("trocas", "motivo"),
    [
        ({"turma_id": 10**6}, TURMA_DESCONHECIDA),
        ({"data": "2026-03-20"}, DATA_DIFERENTE),
        ({"vai_comer": "false"}, VALOR_INVALIDO),
    ],
    ids=["turma", "data", "valor"],
)
def test_ca05_guardado_que_volta_invalido_continua_nos_incertos(
    terminal, aluno, trocas, motivo
):
    guardado = incerto_guardado(aluno, terminal)
    antes = tudo()[:2]
    ruim = {**registro(aluno, AMANHA, id=str(guardado.pk)), **trocas}

    conferir(enviar(ruim), recusados={ruim["id"]: motivo})

    assert tudo()[:2] == antes


# Registro já recebido que volta incerto


@pytest.mark.parametrize("vai_comer", [True, False], ids=["almocar", "desfazer"])
def test_ca06_recebido_que_volta_incerto_com_a_mesma_hora_nada_muda(
    terminal, aluno, vai_comer
):
    usado = gravado(aluno, terminal)
    antes = tudo()[:2]
    enviado = registro(aluno, id=str(usado.pk), data_incerta=True, vai_comer=vai_comer)

    conferir(enviar(enviado), aceitos=[enviado])

    assert tudo()[:2] == antes


@pytest.mark.parametrize("diferenca", [-MINUTO, MINUTO], ids=["hora-menor", "hora-maior"])
def test_ca06_recebido_que_volta_incerto_com_outra_hora_cria_um_incerto(
    terminal, aluno, diferenca
):
    usado = gravado(aluno, terminal)
    antes = linhas()
    enviado = registro(
        aluno, MEIO_DIA + diferenca, id=str(usado.pk), data_incerta=True, vai_comer=False
    )

    for _ in range(2):  # o reenvio não cria outro
        conferir(enviar(enviado), aceitos=[enviado])

        assert linhas() == antes
        lido = RegistroIncerto.objects.get()
        assert (lido.pk, lido.aluno, lido.data) == (usado.pk, aluno, DIA)
        assert (lido.registrado_em, lido.vai_comer) == (MEIO_DIA + diferenca, False)
        assert (lido.resolvido_em, lido.resultado) == (None, "")


@pytest.mark.parametrize("dias", [-1, 1], ids=["dia-anterior", "dia-seguinte"])
def test_ca05_recebido_e_tambem_incerto_que_chega_certo_em_outro_dia(
    terminal, aluno, bia, dias
):
    usado = gravado(aluno, terminal)
    gravado(aluno, terminal, MEIO_DIA + MINUTO, modelo=RegistroIncerto, id=usado.pk)
    antes = tudo()[:2]
    ruim = registro(aluno, MEIO_DIA + timedelta(days=dias), id=str(usado.pk), vai_comer=False)
    bom = registro(bia)

    conferir(enviar(ruim, bom), aceitos=[bom], recusados={ruim["id"]: ID_JA_USADO})

    Registro.objects.filter(pk=bom["id"]).delete()
    assert tudo()[:2] == antes


# Aluno e turma que mudaram


def test_contrato_aluno_inativo_e_aceito(terminal, aluno):
    Aluno.objects.update(ativo=False)
    enviado = registro(aluno)

    conferir(enviar(enviado), aceitos=[enviado])

    assert Registro.objects.get().aluno == aluno


@pytest.mark.parametrize("ativa", [True, False], ids=["turma-ativa", "turma-inativa"])
def test_contrato_vale_a_turma_enviada(terminal, aluno, ativa):
    antiga = aluno.turma
    Turma.objects.update(ativa=ativa)
    Aluno.objects.update(turma=criar_turma("2º ano"))
    enviado = registro(aluno)
    assert enviado["turma_id"] == antiga.pk

    conferir(enviar(enviado), aceitos=[enviado])

    assert Registro.objects.get().turma == antiga


def test_contrato_a_turma_do_mais_recente_substitui_a_anterior(terminal, aluno):
    gravado(aluno, terminal)
    nova = criar_turma("2º ano")
    enviado = registro(aluno, MEIO_DIA + MINUTO, turma_id=nova.pk)

    conferir(enviar(enviado), aceitos=[enviado])

    assert Registro.objects.get().turma == nova


# CA-06: data incerta ou no futuro


def test_ca06_data_incerta_vai_para_a_outra_tabela_com_tudo(terminal, aluno, bia):
    incerto, certo = registro(aluno, data_incerta=True, vai_comer=False), registro(bia)
    antes = timezone.now()

    conferir(enviar(incerto, certo), aceitos=[incerto, certo])

    assert Registro.objects.get().aluno == bia
    [linha] = linhas(RegistroIncerto)
    assert antes <= linha.pop("recebido_em") <= timezone.now()
    assert linha == {
        "id": uuid.UUID(incerto["id"]),
        "aluno_id": aluno.pk,
        "turma_id": aluno.turma_id,
        "refeitorio_id": terminal.refeitorio_id,
        "terminal_id": terminal.pk,
        "data": DIA,
        "refeicao": "almoco",
        "tipo": "presenca",
        "vai_comer": False,
        "registrado_em": MEIO_DIA,
        "resolvido_em": None,
        "resolvido_por_id": None,
        "resultado": "",
    }


def test_ca06_incerto_nao_muda_o_registro_do_mesmo_dia(terminal, aluno):
    gravado(aluno, terminal)
    antes = linhas()
    lote = [
        registro(aluno, MEIO_DIA + MINUTO * n, data_incerta=True, vai_comer=False)
        for n in (1, 2)
    ]

    conferir(enviar(*lote), aceitos=lote)

    assert linhas() == antes
    # Sem chave única: cada incerto fica até alguém informar o dia.
    assert RegistroIncerto.objects.count() == 2


@pytest.mark.parametrize(
    ("segundos", "tabela"),
    [(5 * 60 - 1, Registro), (5 * 60 + 1, RegistroIncerto), (400 * 86400, RegistroIncerto)],
    ids=["um-segundo-antes", "um-segundo-depois", "mais-de-um-ano"],
)
def test_ca06_limite_de_cinco_minutos_a_frente(terminal, aluno, segundos, tabela):
    # Com o relógio de verdade: se a chamada demorar 1 segundo, a medida não vale.
    for _ in range(10):
        Registro.objects.all().delete()
        RegistroIncerto.objects.all().delete()
        inicio = timezone.now()
        enviado = registro(aluno, inicio + timedelta(seconds=segundos))
        resposta = enviar(enviado)
        if timezone.now() - inicio < timedelta(seconds=0.9):
            break
    else:
        pytest.fail("a máquina está lenta demais para medir o limite")

    conferir(resposta, aceitos=[enviado])

    outra = RegistroIncerto if tabela is Registro else Registro
    assert tabela.objects.get().registrado_em == inicio + timedelta(seconds=segundos)
    assert not outra.objects.exists()


def test_ca06_futuro_nao_toma_o_lugar_do_registro_valido(terminal, aluno):
    agora = timezone.now()
    gravado(aluno, terminal, agora - MINUTO)
    antes = linhas()
    # Só 10 minutos à frente, para cair quase sempre no mesmo dia.
    futuro = registro(aluno, agora + MINUTO * 10, vai_comer=False)

    conferir(enviar(futuro), aceitos=[futuro])

    assert linhas() == antes
    assert RegistroIncerto.objects.count() == 1


# CA-07: token


@ROTAS
@pytest.mark.parametrize(
    "cabecalho",
    [
        None,
        "",
        "Bearer",
        "Bearer ",
        "Bearer errado",
        TOKEN,
        f"Basic {TOKEN}",
        f"Token {TOKEN}",
        f"Bearer {TOKEN}x",
        f"Bearer {TOKEN} {TOKEN}",
        f"Bearer {TOKEN.upper()}",
        f"Bearer {resumo(TOKEN)}",
        "Bearer ção\x00",
        "Bearer " + "x" * 100_000,
    ],
    ids=lambda c: ascii(c)[:40],
)
def test_ca07_token_ausente_ou_errado_responde_401(terminal, aluno, metodo, rota, cabecalho):
    # Um terminal sem token, e outro com o resumo do texto vazio, não abrem a porta.
    criar_terminal("Terminal sem Token", terminal.refeitorio)
    criar_terminal("Terminal Vazio", terminal.refeitorio, resumo_do_token=resumo(""))
    antes = tudo()
    extra = {} if cabecalho is None else {"HTTP_AUTHORIZATION": cabecalho}

    resposta = chamar(metodo, rota, None, corpo_com(registro(aluno)), **extra)

    do_json(resposta, 401)
    assert tudo() == antes


@ROTAS
@pytest.mark.parametrize(
    "mudanca",
    [{"resumo_do_token": ""}, {"resumo_do_token": resumo(OUTRO_TOKEN)}, {"ativo": False}],
    ids=["revogado", "trocado", "inativo"],
)
def test_ca07_token_que_deixou_de_valer_responde_401(terminal, aluno, metodo, rota, mudanca):
    corpo = corpo_com(registro(aluno))
    do_json(chamar(metodo, rota, corpo=corpo))
    Terminal.objects.update(**mudanca)
    antes = tudo()

    do_json(chamar(metodo, rota, corpo=corpo_com(registro(aluno, vai_comer=False))), 401)

    assert tudo() == antes


@ROTAS
def test_ca07_token_fora_do_cabecalho_nao_vale(terminal, aluno, metodo, rota):
    navegador = Client(enforce_csrf_checks=True)
    for nome in ("token", "Authorization", "access_token"):
        navegador.cookies[nome] = TOKEN
    corpo = json.dumps({"token": TOKEN, "access_token": TOKEN, "registros": [registro(aluno)]})
    endereco = f"{rota}?token={TOKEN}&access_token={TOKEN}&Authorization=Bearer%20{TOKEN}"

    do_json(chamar(metodo, endereco, None, corpo, navegador=navegador), 401)

    assert linhas() == []


@ROTAS
def test_ca07_sessao_do_superusuario_nao_substitui_o_token(terminal, aluno, metodo, rota):
    navegador = Client(enforce_csrf_checks=True)
    navegador.force_login(
        get_user_model().objects.create_user("chefe.exemplo", is_superuser=True)
    )

    do_json(chamar(metodo, rota, None, corpo_com(registro(aluno)), navegador=navegador), 401)

    assert linhas() == []


@pytest.mark.parametrize(
    ("corpo", "tipo"),
    [
        pytest.param(b"{", "application/json", id="json-quebrado"),
        pytest.param(b" " * 1_100_000, "application/json", id="corpo-grande"),
        pytest.param(b"a=1", "application/x-www-form-urlencoded", id="outro-tipo"),
    ],
)
def test_ca07_sem_token_o_corpo_nem_e_avaliado(terminal, corpo, tipo):
    do_json(chamar("post", SINCRONIZAR, None, corpo, tipo), 401)


@ROTAS
def test_contrato_sem_sessao_sem_cookie_e_sem_csrf(terminal, aluno, metodo, rota):
    for token, status in ((TOKEN, 200), ("errado", 401)):
        resposta = chamar(metodo, rota, token, corpo_com(registro(aluno)))
        do_json(resposta, status)
        assert not resposta.cookies

    assert not Session.objects.exists()


# CA-08: situação do terminal


def test_ca08_sincronizacao_atualiza_so_o_proprio_terminal(
    terminal, outro_terminal, aluno, bia, caio
):
    do_outro = linhas(Terminal)[1]
    lote = [registro(aluno), registro(bia, matricula="99999"), registro(caio, refeicao="lanche")]
    antes = timezone.now()

    do_json(enviar(*lote))

    lido = Terminal.objects.get(pk=terminal.pk)
    assert antes <= lido.ultima_sincronizacao <= timezone.now()
    assert lido.recusados == 2
    assert (lido.nome, lido.ativo, lido.resumo_do_token) == (terminal.nome, True, resumo(TOKEN))
    assert linhas(Terminal)[1] == do_outro


@pytest.mark.parametrize("vazio", [False, True], ids=["com-registro", "lista-vazia"])
def test_ca08_recusados_volta_a_zero_sem_recusa(terminal, aluno, vazio):
    do_json(enviar(registro(aluno, matricula="99999")))
    primeira = Terminal.objects.get()
    assert primeira.recusados == 1

    lote = [] if vazio else [registro(aluno)]
    conferir(enviar(*lote), aceitos=lote)

    lido = Terminal.objects.get()
    assert lido.recusados == 0
    assert lido.ultima_sincronizacao > primeira.ultima_sincronizacao


# Limites e formato do envio


def alunos_ficticios(turma, quantos, letra="F"):
    return Aluno.objects.bulk_create(
        Aluno(matricula=f"{letra}{n:04}", nome=f"Aluno Exemplo {n}", turma=turma)
        for n in range(quantos)
    )


def test_contrato_500_registros_sao_aceitos(terminal, turma):
    lote = [registro(a) for a in alunos_ficticios(turma, 500)]

    conferir(enviar(*lote), aceitos=lote)

    assert Registro.objects.count() == 500


def test_contrato_501_registros_dao_413_e_nada_e_gravado(terminal, turma):
    antes = tudo()

    do_json(enviar(*[registro(a) for a in alunos_ficticios(turma, 501)]), 413)

    assert tudo() == antes


@pytest.mark.parametrize(
    ("tamanho", "status"), [(1_000_000, 200), (1024 * 1024 + 1, 413), (3_000_000, 413)]
)
def test_contrato_corpo_de_ate_1_mb(terminal, aluno, tamanho, status):
    corpo = corpo_com(registro(aluno)).ljust(tamanho)

    do_json(chamar("post", SINCRONIZAR, corpo=corpo), status)

    assert Registro.objects.count() == (1 if status == 200 else 0)


FORA_DO_FORMATO = {
    "vazio": b"",
    "cortado": b'{"versao_dados": null, "registros": [BOM',
    "sobra-no-fim": b'{"versao_dados": null, "registros": [BOM]} x',
    "nulo": b"null",
    "numero": b"1",
    "texto": b'"registros"',
    "lista": b"[BOM]",
    "sem-registros": b'{"versao_dados": null}',
    "registros-nulo": b'{"versao_dados": null, "registros": null}',
    "registros-objeto": b'{"versao_dados": null, "registros": BOM}',
    "registros-texto": b'{"versao_dados": null, "registros": "abc"}',
    "registro-nulo": b'{"versao_dados": null, "registros": [BOM, null]}',
    "registro-texto": b'{"versao_dados": null, "registros": [BOM, "abc"]}',
    "registro-lista": b'{"versao_dados": null, "registros": [BOM, [BOM]]}',
    "nan": b'{"versao_dados": null, "registros": [BOM], "x": NaN}',
    "infinito": b'{"versao_dados": null, "registros": [BOM], "x": -Infinity}',
    "utf-8-invalido": b'{"versao_dados": "\xff\xfe", "registros": [BOM]}',
    "listas-aninhadas": b'{"registros": [BOM], "x": ' + b"[" * 200_000 + b"]" * 200_000 + b"}",
    "objetos-aninhados": b'{"registros": [BOM], "x": ' + b'{"a":' * 90_000 + b"1" + b"}" * 90_001,
    "so-abre-listas": b"[" * 900_000,
}


@pytest.mark.parametrize("nome", FORA_DO_FORMATO)
def test_contrato_json_fora_do_formato_da_400_e_nada_e_gravado(terminal, aluno, nome):
    bom = json.dumps(registro(aluno)).encode()
    antes = tudo()

    do_json(chamar("post", SINCRONIZAR, corpo=FORA_DO_FORMATO[nome].replace(b"BOM", bom)), 400)

    assert tudo() == antes


@pytest.mark.parametrize("numero", ["NaN", "Infinity", "1e400", "9" * 5000], ids=lambda n: n[:9])
@pytest.mark.parametrize("campo", ["turma_id", "matricula", "vai_comer"])
def test_contrato_numero_estranho_no_registro_nao_da_erro(terminal, aluno, campo, numero):
    """Pode ser JSON inválido ou valor inválido, conforme o número."""
    enviado = registro(aluno, **{campo: "AQUI"})
    corpo = corpo_com(enviado).replace(b'"AQUI"', numero.encode())

    resposta = chamar("post", SINCRONIZAR, corpo=corpo)

    if resposta.status_code == 400:
        do_json(resposta, 400)
    else:
        [recusa] = do_json(resposta)["recusados"]
        assert recusa["id"] == enviado["id"]
        assert recusa["motivo"] in {VALOR_INVALIDO, TURMA_DESCONHECIDA}
    assert linhas() == linhas(RegistroIncerto) == []


@pytest.mark.parametrize(
    ("tipo", "status"),
    [
        ("application/json", 200),
        ("application/json; charset=utf-8", 200),
        ("text/plain", 415),
        ("application/x-www-form-urlencoded", 415),
        ("multipart/form-data; boundary=x", 415),
        ("", 415),
    ],
)
def test_contrato_so_aceita_content_type_json(terminal, aluno, tipo, status):
    do_json(chamar("post", SINCRONIZAR, corpo=corpo_com(registro(aluno)), tipo=tipo), status)

    assert Registro.objects.count() == (1 if status == 200 else 0)


# Tudo em JSON


@pytest.mark.parametrize(
    ("metodo", "rota"),
    [
        ("post", HORA),
        ("put", HORA),
        ("delete", HORA),
        ("get", SINCRONIZAR),
        ("put", SINCRONIZAR),
        ("delete", SINCRONIZAR),
    ],
)
def test_contrato_metodo_errado_da_405_em_json(terminal, aluno, metodo, rota):
    antes = tudo()

    resposta = chamar(metodo, rota, corpo=corpo_com(registro(aluno)))

    do_json(resposta, 405)
    assert ("GET" if rota == HORA else "POST") in resposta["Allow"]
    assert tudo() == antes


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ["/api/v1/nao-existe", "/api/v1/", "/api/v2/hora", "/api/"])
def test_contrato_endereco_inexistente_na_api_da_404_em_json(terminal, metodo, rota):
    do_json(chamar(metodo, rota, corpo=b"{}"), 404)


def test_contrato_404_fora_da_api_continua_em_html():
    resposta = Client().get("/nao-existe/")

    assert resposta.status_code == 404
    assert resposta["Content-Type"].startswith("text/html")


@ROTAS
def test_contrato_erro_inesperado_da_500_em_json_sem_detalhe(terminal, aluno, metodo, rota):
    def falhar(execute, sql, params, many, context):
        raise DatabaseError("falha fictícia")

    with connection.execute_wrapper(falhar):
        resposta = chamar(metodo, rota, corpo=corpo_com(registro(aluno)))

    do_json(resposta, 500)
    assert "falha" not in resposta.content.decode()


# Nada de pessoal no log


SEGREDOS = {
    "nome": "Aluno Exemplo Almeida",
    "matrícula": "MAT-FICTICIA-31",
    "matrícula desconhecida": "MAT-FICTICIA-99",
    "token": TOKEN,
    "token errado": "token-ficticio-errado",
}


def lote_para_o_log(turma):
    aluno = criar_aluno(turma, SEGREDOS["matrícula"], SEGREDOS["nome"])
    return [
        registro(aluno),
        registro(aluno, data_incerta=True),
        registro(aluno, matricula=SEGREDOS["matrícula desconhecida"]),
        registro(aluno, refeicao=SEGREDOS["nome"]),
        registro(aluno, data="2026-03-11"),
    ]


def vazou(texto, *chaves):
    return [chave for chave in chaves or SEGREDOS if SEGREDOS[chave] in texto]


def test_contrato_nada_pessoal_no_log(terminal, turma, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="django")
    lote = lote_para_o_log(turma)

    lido = do_json(enviar(*lote))
    assert len(lido["recusados"]) == 3
    do_json(enviar(*lote))
    do_json(enviar(*lote, token=SEGREDOS["token errado"]), 401)
    do_json(chamar("post", SINCRONIZAR, corpo=corpo_com(*lote)[:-5]), 400)
    do_json(chamar("get", f"{HORA}?token={TOKEN}", None), 401)

    assert not vazou(caplog.text)
    assert not vazou("".join(capfd.readouterr()))


def test_contrato_token_e_nome_nao_vao_ao_sql(terminal, turma, caplog):
    """A matrícula é a chave e vai como parâmetro. Este log só existe com `DEPURAR=1`."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="django")
    lote = lote_para_o_log(turma)[:3]

    with CaptureQueriesContext(connection) as consultas:
        do_json(enviar(*lote))
        do_json(enviar(*lote, token=SEGREDOS["token errado"]), 401)

    sql = "\n".join(consulta["sql"] for consulta in consultas)
    assert resumo(TOKEN) in sql, "o SQL não foi capturado"
    assert not vazou(sql + caplog.text, "nome", "token", "token errado")


def test_contrato_erro_do_banco_nao_leva_a_matricula_ao_log(terminal, turma, caplog, capfd):
    """O PostgreSQL põe a chave recusada no texto do erro."""
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="django")
    lote = lote_para_o_log(turma)[:1]

    def falhar(execute, sql, params, many, context):
        if grava_registro(sql):
            raise DatabaseError(
                f"DETAIL: Key (aluno_id)=({SEGREDOS['matrícula']}), {SEGREDOS['nome']}"
            )
        return execute(sql, params, many, context)

    with connection.execute_wrapper(falhar):
        resposta = enviar(*lote)

    do_json(resposta, 500)
    assert [r for r in caplog.records if r.levelno >= logging.ERROR], "o erro sumiu do log"
    assert not vazou(caplog.text + resposta.content.decode())
    assert not vazou("".join(capfd.readouterr()))
    assert linhas() == []


# Consultas


@pytest.mark.parametrize(
    "caso",
    [
        "novos", "atualizados", "antigos", "incertos", "recusados",
        "incertos-atualizados", "incertos-que-viram-certos",
    ],
)
def test_contrato_consultas_nao_crescem_com_os_registros(terminal, turma, caso):
    def consultas(quantos, letra):
        alunos = alunos_ficticios(turma, quantos, letra)
        if caso in ("atualizados", "antigos"):
            em = MEIO_DIA + MINUTO * (1 if caso == "antigos" else -1)
            for aluno in alunos:
                gravado(aluno, terminal, em)
        trocas = {
            "incertos": {"data_incerta": True},
            "recusados": {"matricula": "99999"},
        }.get(caso, {})
        lote = [registro(aluno, **trocas) for aluno in alunos]
        if caso.startswith("incertos-"):
            for aluno, enviado in zip(alunos, lote, strict=True):
                antigo = incerto_guardado(aluno, terminal)
                enviado["id"] = str(antigo.pk)
                enviado["registrado_em"] = (MEIO_DIA + MINUTO).isoformat()
                enviado["data_incerta"] = caso == "incertos-atualizados"
        with CaptureQueriesContext(connection) as capturadas:
            lido = do_json(enviar(*lote))
        assert len(lido["recusados" if caso == "recusados" else "aceitos"]) == quantos
        return len(capturadas)

    consultas(3, "A")  # aquece o que o Django guarda em memória
    poucos, muitos = consultas(5, "B"), consultas(200, "C")

    assert muitos <= poucos + 5
