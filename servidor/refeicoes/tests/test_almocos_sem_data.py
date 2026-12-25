"""Spec 028: almoços com a data errada. Todos os dados são fictícios.

Tudo passa pela rota `/almocos-sem-data/`. Os testes leem os formulários da página e
os enviam como o navegador faria, sem JavaScript. Fixam só:

- um formulário por grupo, com o texto do grupo dentro dele ou logo antes;
- o campo `dia` e os botões `acao` = `informar`, `descartar` e, no segundo passo,
  `confirmar`. Os campos escondidos são livres.

O relógio fica parado às 22h30 em Fortaleza, quando em UTC já é o dia seguinte.
"""

import html
import itertools
import logging
import re
import uuid
from datetime import UTC, date, datetime, time, timedelta
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.models import Group
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext

from contas.tests.test_cadastro_de_usuarios import (
    cliente_de,
    confere_ida_para,
    pessoa,
    senhas_rapidas,  # noqa: F401
)
from contas.tests.test_entrar_e_menu import menu_da_pagina
from refeicoes.models import Registro, RegistroIncerto
from test_modelos_refeicoes import criar_aluno, criar_refeitorio, criar_turma
from test_receber_registros import (
    OUTRO_TOKEN,
    TOKEN,
    alunos_ficticios,
    conferir,
    enviar,
    gravado,
    linhas,
    registro,
    terminal_com_token,
)

pytestmark = pytest.mark.django_db

ROTA = "/almocos-sem-data/"
ITEM_DO_MENU = ("Almoços sem data", ROTA)

FORTALEZA = ZoneInfo("America/Fortaleza")
AGORA = datetime(2026, 8, 10, 22, 30, tzinfo=FORTALEZA).astimezone(UTC)
HOJE = date(2026, 8, 10)
CERTO = date(2026, 8, 5)  # quarta-feira
ERRADO = datetime(2019, 1, 15, 11, 30, 7, 123456, tzinfo=FORTALEZA)
CHEGOU = datetime(2026, 8, 7, 22, 10, tzinfo=FORTALEZA)  # em UTC, dia 8
UM_DIA = timedelta(days=1)
MINUTO = timedelta(minutes=1)

MESES = (
    "janeiro fevereiro março abril maio junho julho agosto setembro outubro"
    " novembro dezembro"
).split()


# Apoio, usado também por test_almocos_sem_data_simultaneo.py


@pytest.fixture(autouse=True)
def relogio(monkeypatch):
    """Para o relógio do servidor. Devolve a função que o acerta para outra hora."""

    def acertar(agora):
        monkeypatch.setattr("django.utils.timezone.now", lambda: agora)

    acertar(AGORA)
    return acertar


@pytest.fixture
def quem():
    Group.objects.get_or_create(name="Alunos")
    return pessoa("pessoa.alunos", "Alunos")


@pytest.fixture
def cliente(quem):
    return cliente_de(quem)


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


def incerto(aluno, terminal, em=ERRADO, **trocas):
    campos = {"recebido_em": CHEGOU, **trocas}
    return gravado(
        aluno,
        terminal,
        em,
        modelo=RegistroIncerto,
        **{"data": em.astimezone(FORTALEZA).date(), **campos},
    )


def guardar_grupo(alunos, terminal, em=ERRADO, **trocas):
    """Um incerto por aluno, cada um com a sua hora."""
    turmas = {aluno.turma_id for aluno in alunos}
    assert len(turmas) == 1
    campos = {
        "turma_id": turmas.pop(),
        "refeitorio_id": terminal.refeitorio_id,
        "terminal": terminal,
        "data": em.astimezone(FORTALEZA).date(),
        "refeicao": "almoco",
        "tipo": "presenca",
        "vai_comer": True,
        "recebido_em": CHEGOU,
        **trocas,
    }
    return RegistroIncerto.objects.bulk_create(
        RegistroIncerto(
            id=uuid.uuid4(), aluno=aluno, registrado_em=em + timedelta(seconds=n), **campos
        )
        for n, aluno in enumerate(alunos)
    )


class Formulario:
    def __init__(self, atributos):
        self.rota = atributos.get("action") or ROTA
        self.metodo = (atributos.get("method") or "get").lower()
        self.campos = {}  # nome -> valores preenchidos
        self.tipos = {}
        self.obrigatorios = set()
        self.botoes = {}  # valor de `acao` -> atributos
        self.texto = ""


class LeitorDosFormularios(HTMLParser):
    """Os formulários do conteúdo que têm botão `acao`."""

    def __init__(self, resposta):
        super().__init__()
        self.achados = []
        self.texto = ""  # todo o conteúdo
        self._pendente = ""  # o que se leu desde o último formulário com `acao`
        self._form = None
        self._no_conteudo = self._oculto = False
        self.feed(resposta.content.decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "main":
            self._no_conteudo = True
        elif tag in ("script", "style"):
            self._oculto = True
        elif not self._no_conteudo:
            return
        elif tag == "form":
            self._form = Formulario(attrs)
        elif self._form and tag in ("input", "button"):
            self._campo(tag, attrs)
        self._somar(" ")

    def _campo(self, tag, attrs):
        nome, tipo = attrs.get("name"), attrs.get("type")
        if tag == "button" or tipo == "submit":
            if nome == "acao":
                self._form.botoes[attrs.get("value")] = attrs
            return
        self._form.tipos[nome] = tipo
        if "required" in attrs:
            self._form.obrigatorios.add(nome)
        if tipo not in ("checkbox", "radio") or "checked" in attrs:
            self._form.campos.setdefault(nome, []).append(attrs.get("value") or "")

    def handle_endtag(self, tag):
        if tag == "main":
            self._no_conteudo = False
        elif tag in ("script", "style"):
            self._oculto = False
        elif tag == "form" and self._form:
            if self._form.botoes:
                self._form.texto = " ".join(self._pendente.split())
                self.achados.append(self._form)
                self._pendente = ""
            self._form = None

    def handle_data(self, data):
        self._somar(data)

    def _somar(self, texto):
        if self._no_conteudo and not self._oculto:
            self.texto += texto
            self._pendente += texto


def texto(resposta):
    return " ".join(LeitorDosFormularios(resposta).texto.split())


def contagens(escrito):
    """Os números do texto, fora os de datas e horas."""
    for padrao in (
        r"\d{1,2}/\d{1,2}(/\d{2,4})?",
        r"\d{4}-\d{2}-\d{2}",
        r"\d{1,2}(:|h)\d{2}(:\d{2})?",
        rf"\d{{1,2}}º? de ({'|'.join(MESES)})( de \d{{4}})?",
    ):
        escrito = re.sub(padrao, " ", escrito, flags=re.IGNORECASE)
    return {int(numero) for numero in re.findall(r"\b\d+\b", escrito)}


def mostra_dia(escrito, dia):
    por_extenso = f"{dia.day} de {MESES[dia.month - 1]} de {dia.year}"
    return f"{dia:%d/%m/%Y}" in escrito or por_extenso in escrito.lower()


def abrir(cliente):
    """Os grupos pendentes na tela."""
    resposta = cliente.get(ROTA)
    assert resposta.status_code == 200, f"{ROTA} respondeu {resposta.status_code}"
    grupos = LeitorDosFormularios(resposta).achados
    for grupo in grupos:
        assert grupo.metodo == "post"
        assert set(grupo.botoes) == {"informar", "descartar"}
        assert "dia" in grupo.tipos
    return grupos


def o_grupo(cliente):
    grupos = abrir(cliente)
    assert len(grupos) == 1
    return grupos[0]


def grupo_com(grupos, quantos):
    achados = [grupo for grupo in grupos if quantos in contagens(grupo.texto)]
    assert len(achados) == 1, f"nenhum grupo, ou mais de um, mostra {quantos}"
    return achados[0]


def mandar(cliente, formulario, acao, **trocas):
    """Envia o formulário pelo botão `acao` e segue até a página final."""
    campos = {**formulario.campos, "acao": acao, **trocas}
    return cliente.post(formulario.rota, campos, follow=True)


def confirmacao(resposta):
    assert resposta.status_code == 200
    achados = LeitorDosFormularios(resposta).achados
    assert [set(f.botoes) for f in achados] == [{"confirmar"}], "não é o segundo passo"
    assert achados[0].metodo == "post"
    return achados[0]


def pedir(cliente, grupo, dia):
    """Primeiro passo. `dia` None descarta. Devolve o formulário da confirmação."""
    if dia is None:
        return confirmacao(mandar(cliente, grupo, "descartar"))
    return confirmacao(mandar(cliente, grupo, "informar", dia=dia.isoformat()))


def confirmar(cliente, formulario, **trocas):
    resposta = mandar(cliente, formulario, "confirmar", **trocas)
    assert resposta.status_code == 200
    return resposta


def resolver(cliente, grupo, dia=CERTO):
    """Os dois passos, até a mensagem de que deu certo. Devolve a mensagem."""
    resposta = confirmar(cliente, pedir(cliente, grupo, dia))
    assert deu_certo(resposta), "sem mensagem de sucesso"
    return mensagem(resposta)


def mensagens(resposta):
    """Pares (nível, texto) das mensagens que `base.html` mostra.

    Lidas da página: com duas threads, o cliente de teste mistura o `context` de uma
    resposta com o da outra.
    """
    return [
        (nivel, html.unescape(escrito))
        for nivel, escrito in re.findall(
            r'<div class="alert alert-(\w+)" role="status">(.*?)</div>',
            resposta.content.decode(),
            re.DOTALL,
        )
    ]


def niveis(resposta):
    return {nivel for nivel, _ in mensagens(resposta)}


def deu_certo(resposta):
    return "success" in niveis(resposta)


def mensagem(resposta):
    return " ".join(escrito for _, escrito in mensagens(resposta))


def confere_aviso(resposta):
    """Mensagem de aviso ou de erro, e nenhuma de sucesso."""
    assert niveis(resposta) & {"warning", "danger"}, "a pessoa não foi avisada"
    assert not deu_certo(resposta)


def tudo():
    return linhas(Registro), linhas(RegistroIncerto)


def como_chegaram():
    """Os incertos sem os campos da resolução: nunca mudam."""
    fora = ("resolvido_em", "resolvido_por_id", "resultado")
    return [
        {campo: valor for campo, valor in linha.items() if campo not in fora}
        for linha in linhas(RegistroIncerto)
    ]


def resultados():
    return dict(RegistroIncerto.objects.values_list("pk", "resultado"))


def no_dia(dia, em):
    """A hora de Fortaleza de `em`, em outro dia."""
    return datetime.combine(dia, em.astimezone(FORTALEZA).time(), FORTALEZA)


# CA-01: o grupo passa a contar


def test_ca01_grupo_de_35_passa_a_contar_no_dia_informado(cliente, quem, terminal, turma):
    guardados = guardar_grupo(alunos_ficticios(turma, 35), terminal)
    antes = como_chegaram()

    aviso = resolver(cliente, grupo_com(abrir(cliente), 35))

    assert 35 in contagens(aviso)
    assert {r.pk: r for r in Registro.objects.all()}.keys() == {g.pk for g in guardados}
    for guardado in guardados:
        lido = Registro.objects.get(pk=guardado.pk)
        assert (lido.data, lido.registrado_em) == (
            CERTO,
            no_dia(CERTO, guardado.registrado_em),
        )
        for campo in (
            "aluno_id", "turma_id", "refeitorio_id", "terminal_id",
            "refeicao", "tipo", "vai_comer",
        ):
            assert getattr(lido, campo) == getattr(guardado, campo)
    assert como_chegaram() == antes, "o incerto guarda a data errada"
    assert set(
        RegistroIncerto.objects.values_list("resultado", "resolvido_por", "resolvido_em")
    ) == {("aceito", quem.pk, AGORA)}
    assert abrir(cliente) == []


def test_ca01_refeitorio_do_registro_mesmo_se_o_terminal_mudou_depois(
    cliente, terminal, aluno
):
    antigo = terminal.refeitorio
    incerto(aluno, terminal)
    terminal.refeitorio = criar_refeitorio("Refeitório Novo")
    terminal.save()

    resolver(cliente, o_grupo(cliente))

    assert Registro.objects.get().refeitorio == antigo


@pytest.mark.parametrize(
    "em",
    [
        pytest.param(datetime(2019, 1, 15, 0, 0, tzinfo=FORTALEZA), id="meia-noite"),
        pytest.param(datetime(2019, 1, 15, 0, 10, tzinfo=FORTALEZA), id="logo-depois"),
        pytest.param(datetime(2019, 1, 15, 20, 59, tzinfo=FORTALEZA), id="antes-da-utc"),
        pytest.param(datetime(2019, 1, 15, 21, 0, tzinfo=FORTALEZA), id="meia-noite-utc"),
        pytest.param(
            datetime(2019, 1, 15, 23, 59, 59, 999999, tzinfo=FORTALEZA), id="logo-antes"
        ),
        # Fortaleza estava a -2 horas de UTC: vale a hora lida no aparelho.
        pytest.param(datetime(2001, 12, 10, 11, 30, tzinfo=FORTALEZA), id="horario-de-verao"),
        pytest.param(datetime(2027, 3, 1, 11, 30, tzinfo=FORTALEZA), id="data-no-futuro"),
    ],
)
def test_ca01_a_hora_fica_e_o_dia_troca_em_fortaleza(cliente, terminal, aluno, em):
    incerto(aluno, terminal, em)
    grupo = o_grupo(cliente)
    assert mostra_dia(grupo.texto, em.date())

    resolver(cliente, grupo)

    lido = Registro.objects.get()
    local = lido.registrado_em.astimezone(FORTALEZA)
    assert lido.data == local.date() == CERTO
    assert local.time() == em.time()


def test_ca01_vale_a_turma_gravada_mesmo_com_aluno_inativo_e_em_outra_turma(
    cliente, terminal, turma, aluno
):
    incerto(aluno, terminal)
    aluno.turma = criar_turma("2º ano")
    aluno.ativo = False
    aluno.save()

    resolver(cliente, o_grupo(cliente))

    lido = Registro.objects.get()
    assert (lido.aluno, lido.turma) == (aluno, turma)


def test_ca01_cancelamento_vai_para_registro_como_cancelamento(cliente, terminal, turma):
    comer, desfazer = alunos_ficticios(turma, 2)
    incerto(comer, terminal)
    incerto(desfazer, terminal, vai_comer=False)

    resolver(cliente, o_grupo(cliente))

    assert dict(Registro.objects.values_list("aluno", "vai_comer")) == {
        comer.pk: True,
        desfazer.pk: False,
    }


def test_ca01_grupo_com_mais_de_mil_almocos(cliente, terminal, turma):
    """O Django recusa formulário com mais de 1000 campos."""
    guardar_grupo(alunos_ficticios(turma, 1100), terminal)

    aviso = resolver(cliente, grupo_com(abrir(cliente), 1100))

    assert 1100 in contagens(aviso)
    assert Registro.objects.filter(data=CERTO).count() == 1100


# CA-02: quem já tem registro, e repetidos


@pytest.mark.parametrize("vai_comer", [True, False], ids=["almocou", "desfez"])
@pytest.mark.parametrize("hora", [time(8), time(20)], ids=["mais-antigo", "mais-novo"])
def test_ca02_registro_do_dia_nao_duplica_nem_muda(
    cliente, quem, terminal, outro_terminal, turma, hora, vai_comer
):
    alunos = alunos_ficticios(turma, 5)
    guardados = guardar_grupo(alunos, terminal)
    for aluno in alunos[:2]:
        em = datetime.combine(CERTO, hora, FORTALEZA)
        gravado(aluno, outro_terminal, em, vai_comer=vai_comer)
    antes = linhas()

    aviso = resolver(cliente, o_grupo(cliente))

    assert {3, 2} <= contagens(aviso)
    lidos = linhas()
    assert [linha for linha in antes if linha not in lidos] == []
    assert len(lidos) == 5
    assert resultados() == {
        g.pk: "repetido" if n < 2 else "aceito" for n, g in enumerate(guardados)
    }
    assert set(RegistroIncerto.objects.values_list("resolvido_por", "resolvido_em")) == {
        (quem.pk, AGORA)
    }


@pytest.mark.parametrize(
    "trocas",
    [{"refeicao": "janta"}, {"tipo": "intencao"}, {"em": no_dia(CERTO - UM_DIA, ERRADO)}],
    ids=["refeicao", "tipo", "dia"],
)
def test_ca02_registro_de_outra_refeicao_tipo_ou_dia_nao_e_repetido(
    cliente, terminal, aluno, trocas
):
    guardado = incerto(aluno, terminal)
    gravado(aluno, terminal, **{"em": no_dia(CERTO, ERRADO), **trocas})

    resolver(cliente, o_grupo(cliente))

    assert Registro.objects.count() == 2
    assert resultados() == {guardado.pk: "aceito"}


@pytest.mark.parametrize("vai_comer", [True, False], ids=["almocar", "desfazer"])
def test_ca02_mesmo_aluno_repetido_no_grupo_vale_o_mais_recente(
    cliente, terminal, turma, vai_comer
):
    repetido, sozinho = alunos_ficticios(turma, 2)
    # Nem a ordem de chegada nem a do `id` dizem qual é o mais recente.
    ordem = [(2, 1), (4, 9), (1, 0), (3, 4)]
    guardados = {
        minutos: incerto(
            repetido,
            terminal,
            ERRADO + MINUTO * minutos,
            id=uuid.UUID(int=numero),
            vai_comer=vai_comer if minutos == 9 else not vai_comer,
            recebido_em=CHEGOU - MINUTO * minutos,
        )
        for numero, minutos in ordem
    }
    outro = incerto(sozinho, terminal)

    aviso = resolver(cliente, o_grupo(cliente))

    assert 3 in contagens(aviso)
    lido = Registro.objects.get(aluno=repetido)
    assert (lido.pk, lido.vai_comer) == (guardados[9].pk, vai_comer)
    assert lido.registrado_em == no_dia(CERTO, ERRADO + MINUTO * 9)
    assert resultados() == {
        outro.pk: "aceito",
        **{g.pk: "aceito" if m == 9 else "repetido" for m, g in guardados.items()},
    }


@pytest.mark.parametrize("mesmo_dia", [True, False], ids=["mesmo-dia", "outro-dia"])
def test_ca02_id_que_ja_existe_em_registro_vira_repetido(
    cliente, terminal, turma, mesmo_dia
):
    alunos = alunos_ficticios(turma, 5)
    guardados = guardar_grupo(alunos, terminal)
    dia = CERTO if mesmo_dia else CERTO - UM_DIA
    gravado(alunos[0], terminal, no_dia(dia, ERRADO - MINUTO), id=guardados[0].pk)
    antes = linhas()

    aviso = resolver(cliente, o_grupo(cliente))

    assert {4, 1} <= contagens(aviso)
    assert antes[0] in linhas()
    assert Registro.objects.count() == 5
    assert resultados() == {
        g.pk: "aceito" if n else "repetido" for n, g in enumerate(guardados)
    }


@pytest.mark.parametrize("dia_livre", [True, False], ids=["dia-livre", "dia-ocupado"])
def test_ca02_repetido_no_grupo_com_o_mais_recente_ja_em_registro(
    cliente, terminal, aluno, dia_livre
):
    """O que já está em `Registro` sai primeiro. Vale o mais recente dos que sobram."""
    antigo, meio, recente = (
        incerto(aluno, terminal, ERRADO + MINUTO * n, id=uuid.UUID(int=numero))
        for n, numero in enumerate((2, 1, 3))
    )
    dia = CERTO - UM_DIA if dia_livre else CERTO
    gravado(aluno, terminal, no_dia(dia, ERRADO), id=recente.pk)
    antes = linhas()

    aviso = resolver(cliente, o_grupo(cliente))

    assert (2 if dia_livre else 3) in contagens(aviso)
    assert resultados() == {
        antigo.pk: "repetido",
        meio.pk: "aceito" if dia_livre else "repetido",
        recente.pk: "repetido",
    }
    lidos = linhas()
    assert antes[0] in lidos
    assert len(lidos) == (2 if dia_livre else 1)
    if dia_livre:
        lido = Registro.objects.get(pk=meio.pk)
        assert lido.registrado_em == no_dia(CERTO, ERRADO + MINUTO)


def test_contrato_mensagem_conta_almocos_cancelamentos_e_repetidos_a_parte(
    cliente, terminal, turma
):
    alunos = alunos_ficticios(turma, 45)
    guardar_grupo(alunos[:26], terminal)  # 3 deles repetidos
    guardar_grupo(alunos[26:], terminal, vai_comer=False)  # 2 deles repetidos
    for repetido in alunos[23:28]:
        gravado(repetido, terminal, no_dia(CERTO, ERRADO))

    aviso = resolver(cliente, o_grupo(cliente))

    assert {23, 17, 5} <= contagens(aviso)
    assert not {26, 19} & contagens(aviso), "os repetidos foram contados duas vezes"
    assert "17 cancelamento" in aviso
    assert "repetido" in aviso


def test_ca02_grupo_so_de_repetidos(cliente, terminal, turma):
    alunos = alunos_ficticios(turma, 4)
    guardar_grupo(alunos, terminal)
    for aluno in alunos:
        gravado(aluno, terminal, no_dia(CERTO, ERRADO))
    antes = linhas()

    resposta = confirmar(cliente, pedir(cliente, o_grupo(cliente), CERTO))

    assert 4 in contagens(mensagem(resposta))
    assert linhas() == antes
    assert set(resultados().values()) == {"repetido"}
    assert abrir(cliente) == []


# Grupos


DIFERENCAS = pytest.mark.parametrize(
    "diferenca", ["terminal", "refeitorio", "data", "refeicao", "tipo"]
)


def do_segundo_grupo(diferenca, terminal, outro_terminal):
    """Os argumentos de `guardar_grupo` para o grupo que só difere em um campo."""
    trocas = {
        "terminal": {"refeitorio_id": terminal.refeitorio_id},
        "refeitorio": {"refeitorio_id": outro_terminal.refeitorio_id},
        "data": {"em": ERRADO + UM_DIA},
        "refeicao": {"refeicao": "janta"},
        "tipo": {"tipo": "intencao"},
    }[diferenca]
    return {"terminal": outro_terminal if diferenca == "terminal" else terminal, **trocas}


@DIFERENCAS
def test_contrato_cada_grupo_se_resolve_sozinho(
    cliente, terminal, outro_terminal, turma, diferenca
):
    guardar_grupo(alunos_ficticios(turma, 43, "A"), terminal)
    outros = guardar_grupo(
        alunos_ficticios(turma, 54, "B"),
        **do_segundo_grupo(diferenca, terminal, outro_terminal),
    )
    grupos = abrir(cliente)
    assert len(grupos) == 2
    grupo_com(grupos, 54)

    resolver(cliente, grupo_com(grupos, 43))

    assert Registro.objects.count() == 43
    pendentes = RegistroIncerto.objects.filter(resolvido_em=None)
    assert {r.pk for r in pendentes} == {r.pk for r in outros}
    assert set(pendentes.values_list("resultado", "resolvido_por")) == {("", None)}
    assert 54 in contagens(o_grupo(cliente).texto)


@DIFERENCAS
def test_contrato_mesmos_alunos_em_dois_grupos_levados_ao_mesmo_dia(
    cliente, terminal, outro_terminal, turma, diferenca
):
    """Só refeição e tipo fazem outro registro no mesmo dia."""
    alunos = alunos_ficticios(turma, 3)
    guardar_grupo(alunos, terminal)
    guardar_grupo(alunos, **do_segundo_grupo(diferenca, terminal, outro_terminal))

    for _ in range(2):
        grupo = abrir(cliente)[0]
        confirmar(cliente, pedir(cliente, grupo, CERTO))

    contam = diferenca in ("refeicao", "tipo")
    assert Registro.objects.count() == (6 if contam else 3)
    assert sorted(resultados().values()) == ["aceito"] * 3 + [
        "aceito" if contam else "repetido"
    ] * 3


def test_contrato_tela_mostra_o_grupo(cliente, terminal, turma):
    alunos = alunos_ficticios(turma, 40)
    guardar_grupo(alunos[:23], terminal)
    guardar_grupo(alunos[23:], terminal, vai_comer=False)

    grupo = o_grupo(cliente)

    assert terminal.refeitorio.nome in grupo.texto
    assert mostra_dia(grupo.texto, ERRADO.date())
    assert mostra_dia(grupo.texto, CHEGOU.date()), "quando chegou, em Fortaleza"
    assert {23, 17} <= contagens(grupo.texto), "almoços e cancelamentos à parte"


def test_contrato_tela_diz_a_refeicao_e_o_tipo(cliente, terminal, aluno):
    incerto(aluno, terminal, refeicao="janta", tipo="intencao")

    escrito = o_grupo(cliente).texto.lower()

    assert "janta" in escrito
    assert "intenção" in escrito


def test_contrato_sem_pendencia_a_tela_abre_sem_grupo(cliente, terminal, aluno):
    assert abrir(cliente) == []
    incerto(aluno, terminal)
    resolver(cliente, o_grupo(cliente), None)
    assert abrir(cliente) == []


# Os dois passos


def test_contrato_formulario_funciona_sem_javascript(cliente, terminal, aluno):
    incerto(aluno, terminal)

    grupo = o_grupo(cliente)

    assert grupo.tipos["dia"] == "date"
    if "dia" in grupo.obrigatorios:
        # Sem isto, o navegador exige o dia de quem quer descartar.
        assert "formnovalidate" in grupo.botoes["descartar"]
    passos = [
        cliente.get(ROTA),
        mandar(cliente, grupo, "informar", dia=CERTO.isoformat()),
    ]
    for resposta in passos:
        assert "<script" not in resposta.content.decode().lower()


def test_contrato_confirmacao_mostra_quantos_e_o_dia_e_ainda_nao_grava(
    cliente, terminal, turma
):
    alunos = alunos_ficticios(turma, 40)
    guardar_grupo(alunos[:23], terminal)
    guardar_grupo(alunos[23:], terminal, vai_comer=False)
    antes = tudo()

    resposta = mandar(cliente, o_grupo(cliente), "informar", dia=CERTO.isoformat())

    confirmacao(resposta)
    assert 23 in contagens(texto(resposta))
    assert mostra_dia(texto(resposta), CERTO)
    assert "quarta" in texto(resposta).lower()
    assert tudo() == antes


@pytest.mark.parametrize("dia", ["", CERTO.isoformat(), "nada"], ids=["vazio", "dia", "lixo"])
def test_contrato_descartar_pede_confirmacao_e_nao_apaga(
    cliente, quem, terminal, turma, dia
):
    alunos = alunos_ficticios(turma, 23)
    guardar_grupo(alunos, terminal)
    gravado(alunos[0], terminal, no_dia(CERTO, ERRADO))
    antes, chegaram = tudo(), como_chegaram()

    resposta = mandar(cliente, o_grupo(cliente), "descartar", dia=dia)

    segundo = confirmacao(resposta)
    assert 23 in contagens(texto(resposta))
    assert tudo() == antes

    assert deu_certo(confirmar(cliente, segundo))

    assert linhas() == antes[0]
    assert como_chegaram() == chegaram
    assert set(
        RegistroIncerto.objects.values_list("resultado", "resolvido_por", "resolvido_em")
    ) == {("descartado", quem.pk, AGORA)}


def test_contrato_depois_de_confirmar_volta_para_a_lista(cliente, terminal, aluno):
    """Recarregar a página final não envia de novo."""
    incerto(aluno, terminal)
    segundo = pedir(cliente, o_grupo(cliente), CERTO)

    resposta = cliente.post(segundo.rota, {**segundo.campos, "acao": "confirmar"})

    confere_ida_para(resposta, ROTA)


# O dia


@pytest.mark.parametrize(
    "dia",
    [
        pytest.param("2026-08-11", id="amanha"),  # em UTC, já é hoje
        pytest.param("2027-08-05", id="ano-que-vem"),
        pytest.param("9999-12-31", id="ultimo-dia"),
        pytest.param("2025-08-09", id="mais-de-um-ano"),
        pytest.param("2019-01-15", id="a-data-errada"),
        pytest.param("0001-01-01", id="primeiro-dia"),
        pytest.param("2026-02-30", id="dia-inexistente"),
        pytest.param("0000-00-00", id="zeros"),
        pytest.param("", id="vazio"),
        pytest.param("   ", id="espacos"),
        pytest.param("ontem", id="texto"),
        pytest.param("\x00", id="nulo"),
        pytest.param(None, id="ausente"),
    ],
)
def test_contrato_dia_recusado(cliente, terminal, aluno, dia):
    incerto(aluno, terminal)
    grupo = o_grupo(cliente)
    antes = tudo()
    grupo.campos.pop("dia", None)
    trocas = {} if dia is None else {"dia": dia}

    resposta = mandar(cliente, grupo, "informar", **trocas)

    assert resposta.status_code == 200
    formularios = LeitorDosFormularios(resposta).achados
    assert not any("confirmar" in f.botoes for f in formularios)
    avisos = "alert-danger|alert-warning|errorlist|invalid-feedback"
    assert re.search(avisos, resposta.content.decode()), "não diz que o dia não vale"
    assert tudo() == antes


@pytest.mark.parametrize(
    "dia", [HOJE, HOJE - UM_DIA, date(2025, 8, 10)], ids=["hoje", "ontem", "um-ano"]
)
def test_contrato_dia_aceito(cliente, terminal, aluno, dia):
    incerto(aluno, terminal)

    resolver(cliente, o_grupo(cliente), dia)

    lido = Registro.objects.get()
    assert (lido.data, lido.registrado_em) == (dia, no_dia(dia, ERRADO))


# Hoje, com hora que ainda não chegou


def hoje_as(hora, minuto, segundo=0):
    return datetime(2026, 8, 10, hora, minuto, segundo, tzinfo=FORTALEZA)


@pytest.fixture
def grupo_adiantado(terminal, turma):
    """Agora são 22h30: duas horas já chegaram. A última, de um cancelamento, decide."""
    alunos = alunos_ficticios(turma, 4)

    def guardar(ultima):
        for aluno, hora in zip(alunos, (time(11, 30), time(22, 30), time(22, 40)), strict=False):
            incerto(aluno, terminal, datetime.combine(ERRADO.date(), hora, FORTALEZA))
        em = datetime.combine(ERRADO.date(), ultima, FORTALEZA)
        incerto(alunos[3], terminal, em, vai_comer=False)

    return guardar


def confere_recusa_de_hoje(resposta, *horas):
    assert resposta.status_code == 200
    formularios = LeitorDosFormularios(resposta).achados
    assert not any("confirmar" in f.botoes for f in formularios)
    assert not deu_certo(resposta)
    escrito = texto(resposta).replace("h", ":")
    assert any(hora in escrito for hora in horas), "não diz a partir de que hora pode"


@pytest.mark.parametrize(
    ("ultima", "horas", "ainda_nao", "ja_pode"),
    [
        (time(22, 45), ["22:45"], hoje_as(22, 44, 59), hoje_as(22, 45)),
        # Com segundos, 22:45 seria cedo demais.
        (time(22, 45, 30), ["22:46", "22:45:30"], hoje_as(22, 45, 29), hoje_as(22, 46)),
    ],
    ids=["minuto-exato", "com-segundos"],
)
def test_contrato_hoje_com_hora_que_nao_chegou_recusa_o_grupo_nos_dois_passos(
    cliente, grupo_adiantado, relogio, ultima, horas, ainda_nao, ja_pode
):
    grupo_adiantado(ultima)
    grupo = o_grupo(cliente)
    antes = tudo()
    for agora in (AGORA, ainda_nao):
        relogio(agora)
        resposta = mandar(cliente, grupo, "informar", dia=HOJE.isoformat())
        confere_recusa_de_hoje(resposta, *horas)
        assert tudo() == antes

    relogio(ja_pode)
    segundo = pedir(cliente, grupo, HOJE)
    # O relógio do servidor foi acertado para trás entre os dois passos.
    relogio(ainda_nao)
    resposta = confirmar(cliente, segundo)
    confere_recusa_de_hoje(resposta, *horas)
    confere_aviso(resposta)
    assert tudo() == antes

    relogio(ja_pode)
    resolver(cliente, o_grupo(cliente), HOJE)
    assert Registro.objects.filter(data=HOJE).count() == 4
    assert set(resultados().values()) == {"aceito"}


def test_contrato_hora_do_ultimo_minuto_so_passa_no_dia_seguinte(
    cliente, grupo_adiantado, relogio
):
    grupo_adiantado(time(23, 59, 30))
    grupo = o_grupo(cliente)
    antes = tudo()

    resposta = mandar(cliente, grupo, "informar", dia=HOJE.isoformat())

    assert resposta.status_code == 200
    formularios = LeitorDosFormularios(resposta).achados
    assert not any("confirmar" in f.botoes for f in formularios)
    assert tudo() == antes
    relogio(hoje_as(0, 0) + UM_DIA)
    resolver(cliente, o_grupo(cliente), HOJE)
    assert Registro.objects.filter(data=HOJE).count() == 4


@pytest.mark.parametrize("dia", [HOJE - UM_DIA, None], ids=["ontem", "descartar"])
def test_contrato_hora_que_nao_chegou_so_impede_o_dia_de_hoje(
    cliente, grupo_adiantado, dia
):
    grupo_adiantado(time(22, 45))

    resolver(cliente, o_grupo(cliente), dia)

    assert Registro.objects.count() == (4 if dia else 0)
    assert set(resultados().values()) == {"aceito" if dia else "descartado"}


def test_contrato_um_ano_atras_em_29_de_fevereiro(cliente, terminal, turma, relogio):
    relogio(datetime(2028, 2, 29, 12, 0, tzinfo=FORTALEZA))
    cliente = cliente_de(pessoa("outra.alunos", "Alunos"))
    incerto(criar_aluno(turma), terminal)
    grupo = o_grupo(cliente)

    resposta = mandar(cliente, grupo, "informar", dia="2027-02-27")
    formularios = LeitorDosFormularios(resposta).achados
    assert not any("confirmar" in f.botoes for f in formularios)

    resolver(cliente, grupo, date(2027, 3, 1))
    assert Registro.objects.get().data == date(2027, 3, 1)


# Só o que a pessoa viu


@pytest.mark.parametrize("dia", [CERTO, None], ids=["informar", "descartar"])
@pytest.mark.parametrize("quando", ["antes-de-escolher", "antes-de-confirmar"])
def test_contrato_registro_que_chega_depois_de_abrir_continua_pendente(
    cliente, terminal, turma, dia, quando
):
    """`recebido_em` é anterior ao da tela: o envio começou antes e só terminou depois."""
    alunos = alunos_ficticios(turma, 24)
    guardar_grupo(alunos[:23], terminal)
    grupo = o_grupo(cliente)
    if quando == "antes-de-escolher":
        novo = incerto(alunos[23], terminal, recebido_em=CHEGOU - MINUTO)
    segundo = pedir(cliente, grupo, dia)
    assert 23 in contagens(segundo.texto)
    assert 24 not in contagens(segundo.texto)
    if quando == "antes-de-confirmar":
        novo = incerto(alunos[23], terminal, recebido_em=CHEGOU - MINUTO)

    aviso = mensagem(confirmar(cliente, segundo))

    assert 23 in contagens(aviso)
    assert Registro.objects.count() == (23 if dia else 0)
    pendente = RegistroIncerto.objects.get(resolvido_em=None)
    assert pendente.pk == novo.pk
    assert 1 in contagens(o_grupo(cliente).texto)


@pytest.mark.parametrize("dia", [CERTO, None], ids=["informar", "descartar"])
def test_contrato_incerto_mudado_pelo_terminal_depois_de_abrir_continua_pendente(
    cliente, terminal, turma, dia
):
    """A pessoa viu um almoço, e o terminal o trocou por um cancelamento."""
    parado, mudou = alunos_ficticios(turma, 2)
    fica = incerto(parado, terminal)
    guardado = incerto(mudou, terminal)
    segundo = pedir(cliente, o_grupo(cliente), dia)
    enviado = registro(
        mudou, ERRADO + MINUTO, id=str(guardado.pk), data_incerta=True, vai_comer=False
    )
    conferir(enviar(enviado), aceitos=[enviado])

    confirmar(cliente, segundo)

    assert resultados() == {fica.pk: "aceito" if dia else "descartado", guardado.pk: ""}
    assert {r["id"] for r in linhas()} == ({fica.pk} if dia else set())
    lido = RegistroIncerto.objects.get(pk=guardado.pk)
    assert (lido.registrado_em, lido.vai_comer) == (ERRADO + MINUTO, False)


@pytest.mark.parametrize("dia", [CERTO, None], ids=["informar", "descartar"])
def test_contrato_incerto_que_o_terminal_corrigiu_depois_de_abrir_nao_muda(
    cliente, terminal, turma, dia
):
    parado, corrigido = alunos_ficticios(turma, 2)
    fica = incerto(parado, terminal)
    guardado = incerto(corrigido, terminal)
    segundo = pedir(cliente, o_grupo(cliente), dia)
    certo = no_dia(CERTO - UM_DIA, ERRADO)
    enviado = registro(corrigido, certo, id=str(guardado.pk))
    conferir(enviar(enviado), aceitos=[enviado])

    confirmar(cliente, segundo)

    assert resultados() == {fica.pk: "aceito" if dia else "descartado"}
    assert Registro.objects.get(aluno=corrigido).registrado_em == certo
    assert Registro.objects.count() == (2 if dia else 1)


def avisos(resposta):
    return [escrito for nivel, escrito in mensagens(resposta) if nivel == "warning"]


@pytest.mark.parametrize("dia", [CERTO, None], ids=["informar", "descartar"])
@pytest.mark.parametrize("quem_mudou", ["outra-pessoa", "terminal"])
@pytest.mark.parametrize("quantos", [1, 2])
def test_contrato_avisa_quantos_dos_vistos_ficaram_de_fora(
    cliente, terminal, turma, dia, quem_mudou, quantos
):
    alunos = alunos_ficticios(turma, 9)
    mudam = guardar_grupo(alunos[:quantos], terminal)
    if quem_mudou == "outra-pessoa":  # abriu a tela quando só havia estes
        outra = cliente_de(pessoa("segunda.pessoa", "Alunos"))
        da_outra = pedir(outra, o_grupo(outra), None)
    guardar_grupo(alunos[quantos:], terminal)
    segundo = pedir(cliente, o_grupo(cliente), dia)
    if quem_mudou == "outra-pessoa":
        assert deu_certo(confirmar(outra, da_outra))
    else:
        lote = [
            registro(g.aluno, no_dia(CERTO - UM_DIA, ERRADO), id=str(g.pk)) for g in mudam
        ]
        conferir(enviar(*lote), aceitos=lote)

    resposta = confirmar(cliente, segundo)

    assert deu_certo(resposta)
    assert 9 - quantos in contagens(mensagem(resposta))
    assert [contagens(aviso) for aviso in avisos(resposta)] == [{quantos}]


@pytest.mark.parametrize("dia", [CERTO, None], ids=["informar", "descartar"])
def test_contrato_nao_avisa_se_tudo_o_que_a_pessoa_viu_foi_resolvido(
    cliente, terminal, turma, dia
):
    """Repetido também foi resolvido, e o que chegou depois a pessoa não viu."""
    alunos = alunos_ficticios(turma, 5)
    guardar_grupo(alunos[:4], terminal)
    gravado(alunos[0], terminal, no_dia(CERTO, ERRADO))
    segundo = pedir(cliente, o_grupo(cliente), dia)
    incerto(alunos[4], terminal)

    resposta = confirmar(cliente, segundo)

    assert deu_certo(resposta)
    assert avisos(resposta) == []


# CA-03: duas pessoas. Ao mesmo tempo, em test_almocos_sem_data_simultaneo.py


@pytest.mark.parametrize("da_primeira", [CERTO, None], ids=["informou", "descartou"])
@pytest.mark.parametrize("da_segunda", [CERTO - UM_DIA, None], ids=["informa", "descarta"])
@pytest.mark.parametrize("passo", ["escolher", "confirmar"])
def test_ca03_segunda_pessoa_com_a_tela_antiga_e_avisada(
    cliente, terminal, turma, da_primeira, da_segunda, passo
):
    guardar_grupo(alunos_ficticios(turma, 3), terminal)
    segunda = cliente_de(pessoa("segunda.pessoa", "Alunos"))
    grupo = o_grupo(segunda)
    if passo == "confirmar":
        segundo = pedir(segunda, grupo, da_segunda)
    resolver(cliente, o_grupo(cliente), da_primeira)
    antes = tudo()

    if passo == "confirmar":
        resposta = confirmar(segunda, segundo)
    elif da_segunda:
        resposta = mandar(segunda, grupo, "informar", dia=da_segunda.isoformat())
    else:
        resposta = mandar(segunda, grupo, "descartar")

    assert resposta.status_code == 200
    confere_aviso(resposta)
    assert LeitorDosFormularios(resposta).achados == []
    assert tudo() == antes


def test_ca03_confirmar_duas_vezes_vale_uma(cliente, terminal, turma):
    guardar_grupo(alunos_ficticios(turma, 3), terminal)
    segundo = pedir(cliente, o_grupo(cliente), CERTO)
    assert deu_certo(confirmar(cliente, segundo))
    antes = tudo()

    confere_aviso(confirmar(cliente, segundo))

    assert tudo() == antes


# CA-04: reenvio depois de resolvido


@pytest.mark.parametrize("incerta", [True, False], ids=["incerto", "certo"])
@pytest.mark.parametrize("resultado", ["aceito", "repetido", "descartado"])
def test_ca04_reenvio_do_incerto_resolvido_nao_muda_nada(
    cliente, terminal, aluno, resultado, incerta
):
    guardado = incerto(aluno, terminal)
    if resultado == "repetido":
        gravado(aluno, terminal, no_dia(CERTO, ERRADO - MINUTO))
    dia = None if resultado == "descartado" else CERTO
    confirmar(cliente, pedir(cliente, o_grupo(cliente), dia))
    assert resultados() == {guardado.pk: resultado}
    antes = tudo()
    enviado = registro(aluno, ERRADO, id=str(guardado.pk), data_incerta=incerta)

    for _ in range(2):
        conferir(enviar(enviado), aceitos=[enviado])

    assert tudo() == antes
    assert abrir(cliente) == []


# CA-05: permissões


@pytest.fixture
def passos(cliente, terminal, turma):
    """Tudo o que quem tem o perfil enviaria: rota e campos de cada passo."""
    guardar_grupo(alunos_ficticios(turma, 3), terminal)
    grupo = o_grupo(cliente)
    dia = CERTO.isoformat()
    envios = [
        (grupo.rota, {**grupo.campos, "acao": "informar", "dia": dia}),
        (grupo.rota, {**grupo.campos, "acao": "descartar"}),
    ]
    for escolhido in (CERTO, None):
        segundo = pedir(cliente, grupo, escolhido)
        envios.append((segundo.rota, {**segundo.campos, "acao": "confirmar"}))
    return envios


@pytest.mark.parametrize("grupos", [["Cardápio"], []], ids=["cardapio", "sem-perfil"])
def test_ca05_sem_o_perfil_recebe_403(passos, grupos):
    navegador = cliente_de(pessoa("sem.acesso", *grupos))
    antes = tudo()

    for rota in {ROTA, *(rota for rota, _ in passos)}:
        assert navegador.get(rota).status_code == 403
        assert navegador.post(rota).status_code == 403
    for rota, campos in passos:
        assert navegador.post(rota, campos).status_code == 403

    assert tudo() == antes


def test_ca05_sem_entrar_vai_para_o_login(passos):
    antes = tudo()

    for rota in {ROTA, *(rota for rota, _ in passos)}:
        confere_ida_para(Client().get(rota), "/entrar/")
    for rota, campos in passos:
        confere_ida_para(Client().post(rota, campos), "/entrar/")

    assert tudo() == antes


def test_ca05_perfil_retirado_entre_os_passos(cliente, quem, passos):
    quem.groups.clear()
    antes = tudo()

    for rota, campos in passos:
        assert cliente.post(rota, campos).status_code == 403

    assert tudo() == antes


def test_contrato_superusuario_resolve(terminal, aluno):
    chefe = pessoa("chefe.exemplo", is_superuser=True)
    navegador = cliente_de(chefe)
    incerto(aluno, terminal)

    resolver(navegador, o_grupo(navegador))

    assert Registro.objects.count() == 1
    assert RegistroIncerto.objects.get().resolvido_por == chefe


def test_contrato_todos_os_passos_exigem_csrf(quem, passos):
    navegador = Client(enforce_csrf_checks=True)
    navegador.force_login(quem)
    antes = tudo()

    for rota, campos in passos:
        campos = {c: v for c, v in campos.items() if c != "csrfmiddlewaretoken"}
        assert navegador.post(rota, campos).status_code == 403
    assert tudo() == antes

    resolver(navegador, o_grupo(navegador))
    assert Registro.objects.count() == 3


# Confirmação forjada


def test_contrato_confirmar_sem_o_primeiro_passo_nao_vale(cliente, terminal, turma):
    guardar_grupo(alunos_ficticios(turma, 3), terminal)
    grupo = o_grupo(cliente)
    antes = tudo()

    for dia in (CERTO.isoformat(), ""):
        for campos in (grupo.campos, {}):
            campos = {**campos, "acao": "confirmar", "dia": dia}
            resposta = cliente.post(grupo.rota, campos, follow=True)
            assert resposta.status_code < 500
            assert tudo() == antes
            assert not deu_certo(resposta)


def test_contrato_acao_desconhecida_ou_ausente_nao_muda_nada(cliente, terminal, turma):
    guardar_grupo(alunos_ficticios(turma, 3), terminal)
    grupo = o_grupo(cliente)
    segundo = pedir(cliente, grupo, CERTO)
    antes = tudo()

    for formulario in (grupo, segundo):
        for acao in ({}, {"acao": ""}, {"acao": "apagar"}):
            campos = {**formulario.campos, **acao}
            assert cliente.post(formulario.rota, campos, follow=True).status_code < 500
            assert tudo() == antes


def depois_de(cliente, formulario, campos):
    """O que ficaria gravado: (`id`, dia ou None se descartado). Desfaz tudo em seguida."""
    with transaction.atomic():
        resposta = cliente.post(
            formulario.rota, {**campos, "acao": "confirmar"}, follow=True
        )
        assert resposta.status_code < 500
        gravados = dict(Registro.objects.values_list("pk", "data"))
        assert gravados.keys() == {pk for pk, r in resultados().items() if r == "aceito"}
        ficou = {
            (pk, gravados.get(pk)) for pk, resultado in resultados().items() if resultado
        }
        transaction.set_rollback(True)
    return ficou


@pytest.mark.parametrize("mistura", ["outro-grupo", "outro-dia", "descarte"])
def test_contrato_confirmacao_misturada_com_outra_nao_vale(
    cliente, terminal, turma, mistura
):
    """Trocar parte dos campos escondidos nunca grava o que nenhuma tela mostrou."""
    guardar_grupo(alunos_ficticios(turma, 43, "A"), terminal)
    guardar_grupo(alunos_ficticios(turma, 54, "B"), terminal, ERRADO + UM_DIA)
    grupos = abrir(cliente)
    um = pedir(cliente, grupo_com(grupos, 43), CERTO)
    outro = pedir(
        cliente,
        grupo_com(grupos, 54 if mistura == "outro-grupo" else 43),
        {"outro-grupo": CERTO, "outro-dia": HOJE, "descarte": None}[mistura],
    )
    mostrados = [set(), *(depois_de(cliente, f, f.campos) for f in (um, outro))]
    assert mostrados[1] and mostrados[2] and mostrados[1] != mostrados[2]

    nomes = sorted((um.campos.keys() | outro.campos.keys()) - {"csrfmiddlewaretoken"})
    for quantos in range(1, len(nomes)):
        for trocados in itertools.combinations(nomes, quantos):
            campos = {
                nome: valor
                for nome in nomes
                if (valor := (outro if nome in trocados else um).campos.get(nome))
            }
            assert depois_de(cliente, um, campos) in mostrados


def test_contrato_confirmacao_adulterada_nao_vale(cliente, terminal, turma):
    guardar_grupo(alunos_ficticios(turma, 3), terminal)
    segundo = pedir(cliente, o_grupo(cliente), CERTO)
    certo = depois_de(cliente, segundo, segundo.campos)
    assert len(certo) == 3
    amanha = (HOJE + UM_DIA).isoformat()

    # Um `dia` a mais, ou trocado, não muda o que a tela mostrou.
    for dia in (amanha, HOJE.isoformat(), "nada"):
        assert depois_de(cliente, segundo, {**segundo.campos, "dia": dia}) in (set(), certo)
    for nome, valores in segundo.campos.items():
        if nome == "csrfmiddlewaretoken":
            continue
        trocas = [[], [""], ["lixo"], ["\x00"], [str(uuid.uuid4())]]
        trocas.append([v.replace(CERTO.isoformat(), amanha) for v in valores])
        trocas.append([v[:-1] + ("A" if v[-1:] != "A" else "B") for v in valores])
        for troca in trocas:
            campos = {**segundo.campos, nome: troca}
            assert depois_de(cliente, segundo, campos) in (set(), certo)


def test_contrato_primeiro_passo_adulterado_nao_da_erro(cliente, terminal, turma):
    guardar_grupo(alunos_ficticios(turma, 3), terminal)
    grupo = o_grupo(cliente)
    antes = tudo()

    for nome in grupo.campos.keys() - {"csrfmiddlewaretoken", "dia"}:
        for troca in ([], [""], ["lixo"], ["\x00"], ["9" * 30], [str(uuid.uuid4())]):
            for acao in ("informar", "descartar"):
                campos = {nome: troca, "dia": CERTO.isoformat()}
                resposta = mandar(cliente, grupo, acao, **campos)
                assert resposta.status_code < 500
                assert tudo() == antes


# Menu


def no_menu(navegador, rota="/"):
    return ITEM_DO_MENU in menu_da_pagina(navegador.get(rota))


@pytest.mark.parametrize(
    ("grupos", "campos"),
    [(["Alunos"], {}), ([], {"is_superuser": True})],
    ids=["alunos", "superusuario"],
)
def test_contrato_item_do_menu_so_com_pendencia(terminal, aluno, grupos, campos):
    navegador = cliente_de(pessoa("pessoa.exemplo", *grupos, **campos))
    assert not no_menu(navegador)

    incerto(aluno, terminal)
    assert no_menu(navegador)
    assert no_menu(navegador, ROTA)

    resolver(navegador, o_grupo(navegador), None)
    assert not no_menu(navegador)


def consultas_de_incertos(navegador, rota="/"):
    with CaptureQueriesContext(connection) as capturadas:
        assert navegador.get(rota).status_code == 200
    assert capturadas or rota != "/"
    tabela = RegistroIncerto._meta.db_table
    return len([c for c in capturadas if tabela in c["sql"]])


@pytest.mark.parametrize("grupos", [["Cardápio"], []], ids=["cardapio", "sem-perfil"])
def test_contrato_sem_o_perfil_o_menu_nao_mostra_nem_consulta(
    cliente, terminal, aluno, grupos
):
    incerto(aluno, terminal)
    navegador = cliente_de(pessoa("sem.acesso", *grupos))

    assert consultas_de_incertos(cliente) == 1, "quem tem o perfil faz uma consulta"
    assert not no_menu(navegador)
    assert consultas_de_incertos(navegador) == 0
    assert consultas_de_incertos(Client(), "/entrar/") == 0


# Dados pessoais


def test_contrato_nome_e_matricula_nao_vao_a_tela_nem_ao_log(
    cliente, terminal, turma, caplog, capfd
):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="django")
    pessoais = ["MAT-FICTICIA-31", "MAT-FICTICIA-32", "Exemplo Almeida", "Exemplo Barros"]
    ana = criar_aluno(turma, pessoais[0], "Aluna Exemplo Almeida")
    bia = criar_aluno(turma, pessoais[1], "Aluna Exemplo Barros")
    incerto(ana, terminal)
    incerto(bia, terminal)
    gravado(bia, terminal, no_dia(CERTO, ERRADO))

    grupo = o_grupo(cliente)
    paginas = [
        cliente.get(ROTA),
        mandar(cliente, grupo, "informar", dia="2026-08-11"),
        mandar(cliente, grupo, "descartar"),
        mandar(cliente, grupo, "informar", dia=CERTO.isoformat()),
    ]
    segundo = confirmacao(paginas[-1])
    paginas += [confirmar(cliente, segundo), confirmar(cliente, segundo)]
    assert sorted(resultados().values()) == ["aceito", "repetido"]

    escrito = "".join(pagina.content.decode() for pagina in paginas)
    escrito += caplog.text + "".join(capfd.readouterr())
    assert [dado for dado in pessoais if dado in escrito] == []


# Consultas


def test_contrato_consultas_nao_crescem(cliente, terminal, outro_terminal, turma):
    def consultas(funcao):
        with CaptureQueriesContext(connection) as capturadas:
            resultado = funcao()
        return len(capturadas), resultado

    def medir(quantos, letra, dia):
        """Um grupo a mais a cada vez, com parte dos alunos já registrada no dia."""
        alunos = alunos_ficticios(turma, quantos, letra)
        for n in range(quantos // 10):
            guardar_grupo(alunos[:1], outro_terminal, ERRADO + UM_DIA * (n + 1))
        guardar_grupo(alunos, terminal)
        for aluno in alunos[: quantos // 3]:
            gravado(aluno, outro_terminal, no_dia(CERTO, ERRADO))
        lista, grupos = consultas(lambda: abrir(cliente))
        grupo = grupo_com(grupos, quantos)
        escolha, segundo = consultas(lambda: pedir(cliente, grupo, dia))
        campos = {**segundo.campos, "acao": "confirmar"}
        gravacao, resposta = consultas(lambda: cliente.post(segundo.rota, campos))
        confere_ida_para(resposta, ROTA)
        assert not RegistroIncerto.objects.filter(
            resolvido_em=None, terminal=terminal
        ).exists()
        return lista, escolha, gravacao

    for dia in (CERTO, None):
        letras = "ABC" if dia else "DEF"
        medir(13, letras[0], dia)  # aquece o que o Django guarda em memória
        poucos, muitos = medir(17, letras[1], dia), medir(230, letras[2], dia)
        assert muitos == poucos
