"""Spec 037: tela de relatórios e Excel. Todos os dados são fictícios.

As contas são do spec 035 e têm testes próprios. Aqui se prova que cada uma chega certa à
tela e ao Excel. O que o spec deixou livre e estes testes fixam:

Parâmetros: `inicio` e `fim` em AAAA-MM-DD, `refeicao` (`cafe`, `almoco` ou `janta`),
`refeitorio`, `curso` e `turma` com o id, e `agrupar` (`dia`, `semana` ou `mes`).

Marcas no HTML. O texto do elemento marcado é o que se confere.

- `data-resumo="refeicoes"`, `"dias"`, `"media_por_dia"`, `"adesao"`, `"media_por_aluno"`:
  só o número.
- `<table id="..." data-conta="por_curso">`, com o nome da função de `services.py`. Das três
  por data, só a de `agrupar`.
- `data-linha="<chave>"` em cada linha: a data em AAAA-MM-DD, o dia da semana de 0 a 6, a
  hora como `11:00`, o nome do refeitório, do curso ou do item, `Curso, Turma` ou a matrícula.
- `data-campo="total"` em cada valor, com o nome do atributo em `services.py`; ver CAMPOS_NA_TELA.
  Em `quase_nunca`, `refeicoes` pode ser "0" ou "0 de 5", e `turma` é `Curso, Turma`.
- Gráfico como em `graficos.js`: `data-grafico` com o id do `json_script` e `data-tabela` com
  o id da tabela. `valores` tem um número por linha da tabela, na mesma ordem. O resumo e
  `quase_nunca` ficam sem gráfico, como na imagem.
- `data-aviso="adesao-antiga"`, `"sem-refeicao"` e `"dados-de-menores"`, só quando valem. A
  recusa do filtro sai em um elemento com `role="alert"`.
- `data-exportar` no link do Excel, que leva os filtros.

Números na tela: milhar com ponto, porcentagem inteira com `%`. Média com uma casa, como 2,5,
ou inteira, como na imagem; a média por aluno, sempre com uma casa.

Excel: abas e colunas em ABAS, cabeçalho na linha 1 e dados a partir da 2. Número é número,
sem arredondar, com porcentagem de 0 a 100. Data é data; a hora pode ser texto `11:00` ou hora.
O que não dá para calcular fica vazio ou "–". A aba "Por dia" pode ou não ter os dias zerados.

Log: `relatorios.views` (`logging.getLogger(__name__)`), uma linha por exportação que inclui
os alunos, com o login, o início e o fim em AAAA-MM-DD e a quantidade de alunos. Tem de sair
em INFO com o `LOGGING` do servidor.
"""

import json
import re
import uuid
from datetime import UTC, date, datetime, time
from decimal import ROUND_HALF_DOWN, ROUND_HALF_UP, Decimal
from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook

from cadastros.models import Aluno, Curso, Refeitorio, Turma
from cardapios.models import Item
from contas.tests.test_cadastro_de_usuarios import cliente_de, confere_ida_para, pessoa
from contas.tests.test_entrar_e_menu import menu_da_pagina
from contas.tests.test_painel_do_dia import LeitorDoPainel
from refeicoes.models import Registro, Terminal
from test_contas_dos_relatorios import (  # noqa: F401
    ESPERADOS,
    FORTALEZA,
    OUTRA_SEGUNDA,
    SEXTA,
    base,
    cenario,
    comer,
    criar_aluno,
    filtros_do,
    servir,
    simples,
)

pytestmark = pytest.mark.django_db

TELA = "/relatorios/"
EXCEL = "/relatorios/excel/"
ITEM_DO_MENU = ("Relatórios", TELA)

HOJE = date(2026, 8, 10)
# Em UTC já é dia 11: "hoje" tem de ser o dia de Fortaleza.
AGORA = datetime(2026, 8, 10, 22, 30, tzinfo=FORTALEZA).astimezone(UTC)
PERIODO = f"inicio={SEXTA}&fim={OUTRA_SEGUNDA}"
VAZIO = "inicio=2026-08-05&fim=2026-08-05"

INTEIRO, MEDIA, PORCENTO, TEXTO = "inteiro", "media", "porcento", "texto"
RESUMO = {
    "refeicoes": INTEIRO,
    "dias": INTEIRO,
    "media_por_dia": MEDIA,
    "adesao": PORCENTO,
    "media_por_aluno": "uma casa",
}
# O primeiro campo é o do gráfico.
CAMPOS_NA_TELA = {
    "por_dia": {"total": INTEIRO},
    "por_semana": {"total": INTEIRO},
    "por_mes": {"total": INTEIRO},
    "por_dia_da_semana": {"media": MEDIA},
    "por_refeitorio": {"total": INTEIRO, "participacao": PORCENTO, "cursos": TEXTO},
    "por_curso": {"total": INTEIRO, "participacao": PORCENTO},
    "por_turma": {"adesao": PORCENTO, "refeicoes": INTEIRO, "ativos": INTEIRO},
    "por_item_principal": {"media": MEDIA, "dias": INTEIRO},
    "por_horario": {"media": MEDIA},
}
POR_DATA = {"dia": "por_dia", "semana": "por_semana", "mes": "por_mes"}
EM_ORDEM = {*POR_DATA.values(), "por_dia_da_semana", "por_horario"}

ABAS = {
    "resumo": (
        "Resumo",
        ["Refeições", "Dias com refeição", "Média por dia", "Adesão (%)", "Média por aluno"],
    ),
    "por_dia": ("Por dia", ["Dia", "Refeições"]),
    "por_semana": ("Por semana", ["Semana", "Refeições"]),
    "por_mes": ("Por mês", ["Mês", "Refeições"]),
    "por_dia_da_semana": ("Por dia da semana", ["Dia da semana", "Média"]),
    "por_refeitorio": (
        "Por refeitório",
        ["Refeitório", "Refeições", "Participação (%)", "Cursos"],
    ),
    "por_curso": ("Por curso", ["Curso", "Refeições", "Participação (%)"]),
    "por_turma": (
        "Adesão por turma",
        ["Curso", "Turma", "Refeições", "Alunos ativos", "Adesão (%)"],
    ),
    "por_item_principal": ("Cardápio e adesão", ["Item", "Média", "Dias"]),
    "por_horario": ("Horário de pico", ["Horário", "Média"]),
    "quase_nunca": (
        "Quase nunca almoçam",
        ["Matrícula", "Nome", "Curso", "Turma", "Refeições", "Percentual (%)"],
    ),
}
DIAS_DA_SEMANA = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]


# Apoio


@pytest.fixture(autouse=True)
def relogio(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.now", lambda: AGORA)


@pytest.fixture
def cliente():
    return cliente_de(pessoa("pessoa.exemplo", "Alunos"))


def aceitos(valor, tipo):
    """Os textos que a tela pode mostrar. O spec não diz como arredondar a metade."""
    if valor is None:
        return {"–"}
    if tipo == TEXTO:
        return {", ".join(valor)}
    casas = {MEDIA: ["1", "0.1"], "uma casa": ["0.1"]}.get(tipo, ["1"])
    numeros = {
        f"{Decimal(str(valor)).quantize(Decimal(casa), rounding=modo):,}"
        for casa in casas
        for modo in (ROUND_HALF_UP, ROUND_HALF_DOWN)
    }
    sinal = "%" if tipo == PORCENTO else ""
    return {n.translate(str.maketrans(",.", ".,")) + sinal for n in numeros}


class LeitorDosRelatorios(LeitorDoPainel):
    """`resumo`: texto por nome. `contas`: {conta: [(chave, {campo: texto})]}."""

    def __init__(self, resposta):
        assert resposta.status_code == 200
        super().__init__(resposta.content.decode())
        self.resumo = {
            nome: " ".join(e.texto.split()) for nome, e in self.com("data-resumo").items()
        }
        self.contas = {}
        self.com("data-conta")  # nenhuma repetida
        for elemento in self.elementos:
            attrs = elemento.attrs
            if "data-conta" in attrs:
                linhas = self.contas[attrs["data-conta"]] = []
            elif "data-linha" in attrs:
                linhas.append((attrs["data-linha"], {}))
            elif "data-campo" in attrs:
                linhas[-1][1][attrs["data-campo"]] = " ".join(elemento.texto.split())
        self.avisos = {e.attrs["data-aviso"] for e in self.elementos if "data-aviso" in e.attrs}
        self.recusas = [
            " ".join(e.texto.split())
            for e in self.elementos
            if e.attrs.get("role") == "alert" and e.texto.strip()
        ]

    def valores_do_grafico(self, conta):
        tabela = self.com("data-conta")[conta].attrs["id"]
        grafico = self.com("data-tabela")[tabela].attrs["data-grafico"]
        (dados,) = (e.texto for e in self.elementos if e.attrs.get("id") == grafico)
        return json.loads(dados)["valores"]


def confere_resumo(tela, esperado):
    assert set(tela.resumo) == set(RESUMO)
    for (nome, tipo), valor in zip(RESUMO.items(), esperado, strict=True):
        assert tela.resumo[nome] in aceitos(valor, tipo), nome


def confere_conta(tela, conta, esperadas):
    """`esperadas`: {chave: {campo: valor}}, na ordem de `services.py`."""
    linhas = tela.contas[conta]
    chaves = [chave for chave, _ in linhas]
    if conta in EM_ORDEM:
        assert chaves == list(esperadas), conta
    else:  # na imagem, as outras vão da maior para a menor
        assert sorted(chaves) == sorted(esperadas), conta
    campos = CAMPOS_NA_TELA[conta]
    for chave, textos in linhas:
        for campo, tipo in campos.items():
            assert textos[campo] in aceitos(esperadas[chave][campo], tipo), (conta, chave)
    principal = next(iter(campos))
    no_grafico = [esperadas[chave][principal] for chave in chaves]
    # O gráfico pode arredondar como a tabela.
    assert tela.valores_do_grafico(conta) == pytest.approx(no_grafico, abs=0.5), conta


def esperadas_na_tela(conta, linhas):
    if conta == "por_turma":
        return {
            f"{curso}, {turma}": {"refeicoes": refeicoes, "ativos": ativos, "adesao": adesao}
            for curso, turma, refeicoes, ativos, adesao in linhas
        }
    if conta == "por_item_principal":
        return {item: {"media": media, "dias": dias} for item, media, dias in linhas}
    if conta == "por_horario":
        linhas = [(f"{inicio:%H:%M}", media) for inicio, media in linhas]
    if conta == "por_dia":
        # Quarta, quinta e sexta sem refeição aparecem. O fim de semana vazio, não.
        zerados = [(date(2026, 8, dia), 0) for dia in (4, 5, 6, 7)]
        linhas = sorted((dict(zerados) | dict(linhas)).items())
    return {
        str(chave): dict(zip(CAMPOS_NA_TELA[conta], valores, strict=True))
        for chave, *valores in linhas
    }


def abrir_excel(resposta):
    assert resposta.status_code == 200
    return load_workbook(BytesIO(resposta.content))


def ler_abas(resposta):
    """{conta: linhas}, depois de conferir os nomes das abas e os cabeçalhos."""

    def celula(valor):
        if isinstance(valor, datetime):
            return valor.date()
        if isinstance(valor, time):
            return f"{valor:%H:%M}"
        return None if valor in ("", "–") else simples(valor)

    livro = abrir_excel(resposta)
    contas = {titulo: conta for conta, (titulo, _) in ABAS.items()}
    lidas = {}
    for aba in livro.worksheets:
        cabecalho, *linhas = aba.iter_rows(values_only=True)
        conta = contas[aba.title]
        assert list(cabecalho) == ABAS[conta][1]
        lidas[conta] = [tuple(celula(valor) for valor in linha) for linha in linhas]
    return lidas


def esperadas_no_excel(conta, linhas):
    if conta == "resumo":
        return [linhas]
    if conta == "por_dia_da_semana":
        return [(DIAS_DA_SEMANA[dia], media) for dia, media in linhas]
    if conta == "por_horario":
        return [(f"{inicio:%H:%M}", media) for inicio, media in linhas]
    if conta == "por_refeitorio":
        return [(*resto, ", ".join(cursos)) for *resto, cursos in linhas]
    return linhas


def endereco(cenario, qual):  # noqa: F811
    escolhidos = filtros_do(cenario, qual)
    return "&".join([PERIODO, *(f"{nome}={obj.pk}" for nome, obj in escolhidos.items())])


# CA-01


@pytest.mark.parametrize("qual", ESPERADOS)
def test_ca01_tela_mostra_os_numeros_contados_a_mao(cliente, cenario, qual):  # noqa: F811
    filtros = endereco(cenario, qual)
    esperados = ESPERADOS[qual]

    resposta = cliente.get(f"{TELA}?{filtros}")

    tela = LeitorDosRelatorios(resposta)
    confere_resumo(tela, esperados["resumo"])
    contas = set(CAMPOS_NA_TELA) - {"por_semana", "por_mes"}
    if qual == "refeitorio":
        contas.remove("por_turma")
    assert set(tela.contas) - {"quase_nunca"} == contas
    for conta in contas:
        confere_conta(tela, conta, esperadas_na_tela(conta, esperados[conta]))

    alunos = tela.contas.get("quase_nunca", [])
    assert [chave for chave, _ in alunos] == [linha[0] for linha in esperados["quase_nunca"]]
    for _, textos in alunos:
        assert textos["nome"] == "Aluno Exemplo Dantas"
        assert textos["turma"] == "Agropecuária, 1º ano"
        assert re.fullmatch(r"0( de 5)?", textos["refeicoes"])

    assert "no-store" in resposta["Cache-Control"]
    # Sem os filtros no link, sairiam mais alunos do que os pedidos.
    (link,) = (e.attrs["href"] for e in tela.elementos if "data-exportar" in e.attrs)
    assert urlsplit(link).path == EXCEL
    assert parse_qs(filtros).items() <= parse_qs(urlsplit(link).query).items()


@pytest.mark.parametrize("qual", ESPERADOS)
def test_ca01_excel_mostra_os_mesmos_numeros(cliente, cenario, qual):  # noqa: F811
    resposta = cliente.get(f"{EXCEL}?{endereco(cenario, qual)}")

    abas = ler_abas(resposta)
    assert set(abas) == set(ABAS) - ({"por_turma"} if qual == "refeitorio" else set())
    abas["por_dia"] = [linha for linha in abas["por_dia"] if linha[1] != 0]
    for conta, linhas in abas.items():
        esperadas = esperadas_no_excel(conta, ESPERADOS[qual][conta])
        assert sorted(linhas, key=str) == sorted(esperadas, key=str), conta
    assert "no-store" in resposta["Cache-Control"]


@pytest.mark.parametrize("agrupar", ["semana", "mes"])
def test_ca01_agrupar_escolhe_a_conta_por_data(cliente, cenario, agrupar):  # noqa: F811
    tela = LeitorDosRelatorios(cliente.get(f"{TELA}?{PERIODO}&agrupar={agrupar}"))

    conta = POR_DATA[agrupar]
    assert set(tela.contas) & set(POR_DATA.values()) == {conta}
    confere_conta(tela, conta, esperadas_na_tela(conta, ESPERADOS["sem_filtro"][conta]))


def test_ca01_sem_filtro_sao_os_30_dias_ate_hoje_no_almoco(cliente, cenario):  # noqa: F811
    comer(cenario.dantas, date(2026, 7, 11), "11:00", cenario.sede)  # o 31º dia
    comer(cenario.dantas, date(2026, 7, 12), "11:00", cenario.sede)
    comer(cenario.dantas, HOJE, "18:00", cenario.sede, refeicao="janta")

    # Os 10 do cenário, o de 30/7 e o de 12/7. O de 11/8 é amanhã em Fortaleza.
    tela = LeitorDosRelatorios(cliente.get(TELA))
    assert tela.resumo["refeicoes"] == "12"
    dias = [chave for chave, _ in tela.contas["por_dia"]]
    assert (dias[0], dias[-1]) == ("2026-07-12", "2026-08-10")
    assert ler_abas(cliente.get(EXCEL))["resumo"][0][0] == 12


def test_ca01_milhar_com_ponto_na_tela_e_numero_no_excel(cliente, base):  # noqa: F811
    terminal = Terminal.objects.create(nome="Terminal Exemplo", refeitorio=base.sede)
    alunos = Aluno.objects.bulk_create(
        Aluno(matricula=f"TESTE{n}", nome=f"Aluno Exemplo {n}", turma=base.info_1)
        for n in range(1200)
    )
    Registro.objects.bulk_create(
        Registro(
            id=uuid.uuid4(),
            aluno=aluno,
            turma=base.info_1,
            refeitorio=base.sede,
            terminal=terminal,
            data=SEXTA,
            refeicao="almoco",
            tipo="presenca",
            vai_comer=True,
            registrado_em=datetime.combine(SEXTA, time(11), FORTALEZA),
        )
        for aluno in alunos
    )
    filtros = f"inicio={SEXTA}&fim={SEXTA}"

    tela = LeitorDosRelatorios(cliente.get(f"{TELA}?{filtros}"))

    confere_resumo(tela, (1200, 1, 1200, 100, 1))
    confere_conta(tela, "por_dia", {str(SEXTA): {"total": 1200}})
    assert ler_abas(cliente.get(f"{EXCEL}?{filtros}"))["por_dia"] == [(SEXTA, 1200)]


@pytest.mark.parametrize(
    ("inicio", "avisa"), [("2026-01-10", True), ("2026-03-10", False)]
)
def test_ca01_periodo_antigo_avisa_sobre_a_adesao(cliente, cenario, inicio, avisa):  # noqa: F811
    tela = LeitorDosRelatorios(cliente.get(f"{TELA}?inicio={inicio}&fim={HOJE}"))

    assert ("adesao-antiga" in tela.avisos) is avisa


# CA-02


@pytest.mark.parametrize(
    ("grupos", "campos", "pode"),
    [
        pytest.param(["Cardápio"], {}, False, id="cardapio"),
        pytest.param(["Alunos"], {}, True, id="alunos"),
        pytest.param([], {"is_superuser": True}, True, id="superusuario"),
    ],
)
def test_ca02_perfil_cardapio_nao_recebe_nome_nem_matricula(
    cenario,  # noqa: F811
    grupos,
    campos,
    pode,
):
    navegador = cliente_de(pessoa("pessoa.exemplo", *grupos, **campos))
    enderecos = [
        f"{rota}?{filtros}"
        for rota in (TELA, EXCEL)
        for filtros in (
            PERIODO,
            f"{PERIODO}&turma={cenario.agro_1.pk}",
            f"{PERIODO}&agrupar=quase_nunca",
            "inicio=abc",
        )
    ]

    with CaptureQueriesContext(connection) as consultas:
        respostas = [navegador.get(url) for url in enderecos]

    recebido = ""
    for resposta in respostas:
        assert resposta.status_code < 500
        recebido += str(resposta.headers)
        if resposta.content.startswith(b"PK"):
            # Todas as partes do arquivo: abas ocultas, textos e propriedades.
            with ZipFile(BytesIO(resposta.content)) as arquivo:
                recebido += "".join(arquivo.read(n).decode() for n in arquivo.namelist())
        else:
            recebido += resposta.content.decode()
    # O nome do aluno só sai do banco para a conta `quase_nunca`.
    leu_nomes = any(f'"{Aluno._meta.db_table}"."nome"' in c["sql"] for c in consultas)
    tela = LeitorDosRelatorios(respostas[0])
    abas = ler_abas(respostas[4])

    # Com quem pode, tudo isto aparece: é o que garante que a procura funciona.
    assert ("Aluno Exemplo Dantas" in recebido) is pode
    assert ("TESTE004" in recebido) is pode
    assert leu_nomes is pode
    assert ("quase_nunca" in tela.contas) is pode
    assert ("quase_nunca" in abas) is pode
    if pode:
        marcas = [e.attrs for e in tela.elementos]
        lembrete = next(
            n for n, a in enumerate(marcas) if a.get("data-aviso") == "dados-de-menores"
        )
        assert lembrete < next(n for n, a in enumerate(marcas) if "data-exportar" in a)
    else:
        assert not re.search(r"Aluno Exemplo|TESTE\d", recebido)


def test_ca02_log_da_exportacao_com_alunos_nao_tem_dado_deles(cliente, cenario, caplog):  # noqa: F811
    assert len(ler_abas(cliente.get(f"{EXCEL}?{PERIODO}"))["quase_nunca"]) == 1

    (registro,) = (r for r in caplog.records if r.name == "relatorios.views")
    mensagem = registro.getMessage()
    for dado in ("pessoa.exemplo", str(SEXTA), str(OUTRA_SEGUNDA)):
        assert dado in mensagem
    sem_datas = re.sub(r"\d{4}-\d{2}-\d{2}", "", mensagem)
    assert re.search(r"\b1\b", sem_datas)
    # Também os campos extras, que não saem na mensagem.
    tudo = caplog.text + "".join(str(vars(r)) for r in caplog.records)
    assert not re.search(r"Dantas|TESTE\d", tudo)


# CA-03


@pytest.mark.parametrize(
    ("grupos", "campos", "pode"),
    [
        pytest.param(["Cardápio"], {}, True, id="cardapio"),
        pytest.param(["Alunos"], {}, True, id="alunos"),
        pytest.param([], {"is_superuser": True}, True, id="superusuario"),
        pytest.param([], {}, False, id="sem-perfil"),
    ],
)
def test_ca03_so_quem_tem_perfil_abre_e_ve_no_menu(grupos, campos, pode):
    navegador = cliente_de(pessoa("pessoa.exemplo", *grupos, **campos))

    for rota in (TELA, EXCEL):
        assert navegador.get(rota).status_code == (200 if pode else 403)
    assert (ITEM_DO_MENU in menu_da_pagina(navegador.get("/"))) is pode


@pytest.mark.parametrize("rota", [TELA, EXCEL])
def test_ca03_quem_nao_entrou_vai_para_entrar(rota):
    confere_ida_para(Client().get(rota), "/entrar/")


# CA-04


@pytest.mark.parametrize(
    "filtros",
    [
        pytest.param("inicio=abc&fim=2026-08-10", id="data-que-e-texto"),
        pytest.param("inicio=2026-08-01&fim=2026-02-30", id="dia-que-nao-existe"),
        pytest.param("inicio=2026-08-10&fim=2026-08-09", id="fim-antes-do-inicio"),
        pytest.param("inicio=2025-08-09&fim=2026-08-10", id="367-dias"),
        pytest.param(f"{PERIODO}&refeicao=lanche", id="refeicao"),
        *(
            pytest.param(f"{PERIODO}&{campo}={valor}", id=f"{campo}-{caso}")
            for campo in ("refeitorio", "curso", "turma")
            for caso, valor in {
                "que-nao-existe": "999999",
                "texto": "abc",
                "enorme": "9" * 30,
                "nulo": "%00",
            }.items()
        ),
        pytest.param(
            f"{PERIODO}&curso={{c.agro.pk}}&turma={{c.info_1.pk}}", id="turma-de-outro-curso"
        ),
    ],
)
def test_ca04_filtro_invalido_e_explicado_sem_conta_nenhuma(cliente, cenario, filtros):  # noqa: F811
    filtros = filtros.format(c=cenario)

    tela = LeitorDosRelatorios(cliente.get(f"{TELA}?{filtros}"))

    assert tela.recusas, "a tela não explicou"
    assert not tela.resumo
    assert not tela.contas
    assert not tela.com("data-grafico")
    volta = cliente.get(f"{EXCEL}?{filtros}")
    confere_ida_para(volta, TELA)
    assert LeitorDosRelatorios(cliente.get(volta["Location"])).recusas == tela.recusas


# CA-05


@pytest.mark.parametrize("sinal", ["=", "+", "-", "@"])
def test_ca05_excel_guarda_todo_nome_como_texto(cliente, sinal):
    curso = Curso.objects.create(nome=f"{sinal}1+1")
    turma = Turma.objects.create(curso=curso, nome=f"{sinal}2+2")
    refeitorio = Refeitorio.objects.create(nome=f"{sinal}3+3")
    item = Item.objects.create(nome=f"{sinal}4+4", principal=True)
    servir(SEXTA, item)
    comer(criar_aluno(1, "Almeida", turma), SEXTA, "11:00", refeitorio)
    # Quem nunca almoçou é quem sai com nome e matrícula.
    ausente = Aluno.objects.create(matricula=f"{sinal}0001", nome=f"{sinal}5+5", turma=turma)
    zeros = Aluno.objects.create(matricula="0001234", nome="Aluno Exemplo Dantas", turma=turma)

    livro = abrir_excel(cliente.get(f"{EXCEL}?{PERIODO}"))

    celulas = [c for aba in livro.worksheets for linha in aba.iter_rows() for c in linha]
    textos = {c.value for c in celulas if c.data_type == "s"}
    assert "f" not in {c.data_type for c in celulas}
    assert textos >= {curso.nome, turma.nome, refeitorio.nome, item.nome}
    assert textos >= {ausente.nome, ausente.matricula, zeros.matricula}


# CA-06


def test_ca06_periodo_sem_refeicao_e_dito_e_o_excel_abre(cliente, cenario):  # noqa: F811
    assert "sem-refeicao" in LeitorDosRelatorios(cliente.get(f"{TELA}?{VAZIO}")).avisos
    com_refeicao = LeitorDosRelatorios(cliente.get(f"{TELA}?{PERIODO}"))
    assert "sem-refeicao" not in com_refeicao.avisos

    abas = ler_abas(cliente.get(f"{EXCEL}?{VAZIO}"))
    assert set(abas) == set(ABAS)
    assert abas.pop("resumo") == [(0, 0, None, None, None)]
    assert all(linha[1] == 0 for linha in abas.pop("por_dia"))
    assert not any(abas.values())
