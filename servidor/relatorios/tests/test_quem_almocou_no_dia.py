"""Spec 038: quem almoçou no dia. Todos os dados são fictícios.

O que o spec deixou livre e estes testes fixam:

- Parâmetros, iguais em `/almocos/` e `/almocos/excel/`: `dia` (AAAA-MM-DD), `refeicao`
  (`cafe`, `almoco` ou `janta`), `refeitorio` e `turma` (o id de cada um).
- Tela: uma `<table>` só, com os alunos no `<tbody>` e as colunas nome, matrícula, curso,
  turma, refeitório e hora (`HH:MM`). O total vem antes dela, dentro de `<main>`. Sem
  ninguém, pode não haver tabela.
- Dia anterior e seguinte são links, com `dia=AAAA-MM-DD` no endereço.
- A mensagem do dia recusado sai em um elemento com `role="alert"`.
- Excel: a primeira planilha, com o cabeçalho na linha 1, os alunos a partir da 2 e as
  mesmas colunas. A hora pode ser texto ou hora do Excel.
- Log: logger `relatorios.views_dia` (`logging.getLogger(__name__)`), uma linha por
  exportação, com o login, o dia em AAAA-MM-DD e a quantidade de linhas. O teste não
  baixa o nível do log: a linha tem de sair com a configuração do servidor, e hoje, sem
  `LOGGING`, o Python descarta o que for menor que WARNING.
"""

import re
from datetime import UTC, date, datetime, time
from html.parser import HTMLParser
from io import BytesIO
from types import SimpleNamespace

import pytest
from django.test import Client
from openpyxl import load_workbook

from cadastros.models import Aluno, Curso, Refeitorio, Turma
from contas.tests.test_cadastro_de_usuarios import cliente_de, confere_ida_para, pessoa
from contas.tests.test_entrar_e_menu import menu_da_pagina
from refeicoes.models import RegistroIncerto
from test_contas_dos_relatorios import FORTALEZA, base, comer, criar_aluno  # noqa: F401

pytestmark = pytest.mark.django_db

TELA = "/almocos/"
EXCEL = "/almocos/excel/"
ITEM_DO_MENU = ("Quem almoçou", TELA)

ONTEM = date(2026, 8, 9)
HOJE = date(2026, 8, 10)
# Em UTC já é dia 11: "hoje" tem de ser o dia de Fortaleza.
AGORA = datetime(2026, 8, 10, 22, 30, tzinfo=FORTALEZA).astimezone(UTC)


# Apoio


@pytest.fixture(autouse=True)
def relogio(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.now", lambda: AGORA)


@pytest.fixture
def cliente():
    return cliente_de(pessoa("pessoa.exemplo", "Alunos"))


class LeitorDaTela(HTMLParser):
    """As linhas do `<tbody>`, os links, os avisos e o texto que vem antes da tabela."""

    def __init__(self, resposta):
        super().__init__()
        self.linhas, self.links, self.avisos = [], [], []
        self.antes = ""
        self._no_conteudo = self._no_corpo = self._na_celula = False
        self._viu_tabela = False
        self._aviso = None  # tag do aviso aberto
        self.feed(resposta.content.decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "main":
            self._no_conteudo = True
        elif tag == "table":
            self._viu_tabela = True
        elif tag == "tbody":
            self._no_corpo = True
        elif tag == "tr" and self._no_corpo:
            self.linhas.append([])
        elif tag in ("td", "th") and self._no_corpo:
            self.linhas[-1].append("")
            self._na_celula = True
        elif tag == "a":
            self.links.append(attrs.get("href") or "")
        if attrs.get("role") == "alert":
            self._aviso = tag
            self.avisos.append("")

    def handle_endtag(self, tag):
        if tag == "main":
            self._no_conteudo = False
        elif tag == "tbody":
            self._no_corpo = False
        elif tag in ("td", "th"):
            self._na_celula = False
        if tag == self._aviso:
            self._aviso = None

    def handle_data(self, texto):
        if self._na_celula:
            self.linhas[-1][-1] += texto
        if self._no_conteudo and not self._viu_tabela:
            self.antes += texto
        if self._aviso:
            self.avisos[-1] += texto


def ler_tela(resposta):
    assert resposta.status_code == 200
    return [
        tuple(" ".join(celula.split()) for celula in linha)
        for linha in LeitorDaTela(resposta).linhas
        if len(linha) > 1  # a linha única de "ninguém almoçou" não é aluno
    ]


def celulas_do_excel(resposta):
    """As células dos alunos, sem o cabeçalho."""
    assert resposta.status_code == 200
    livro = load_workbook(BytesIO(b"".join(resposta)))
    return list(livro.worksheets[0].iter_rows(min_row=2))


def ler_excel(resposta):
    def simples(valor):
        return valor.strftime("%H:%M") if isinstance(valor, time | datetime) else valor

    return [
        tuple(simples(celula.value) for celula in linha)
        for linha in celulas_do_excel(resposta)
    ]


@pytest.fixture
def cenario(base):  # noqa: F811
    """Almeida almoçou ontem no Info e hoje já é do Agro. Fora da ordem de nome."""
    c = SimpleNamespace(sede=base.sede.pk, info=base.info_1.pk)
    cavalcante = criar_aluno(3, "Cavalcante", base.agro_1)
    almeida = criar_aluno(1, "Almeida", base.agro_1)
    barbosa = criar_aluno(2, "Barbosa", base.info_1)
    comer(cavalcante, ONTEM, "11:15", base.sede)
    comer(barbosa, ONTEM, "12:00", base.sao_goncalo)
    comer(almeida, ONTEM, "23:55", base.sede, turma=base.info_1)  # em UTC, já é hoje
    comer(barbosa, ONTEM, "18:10", base.sede, refeicao="janta")
    comer(almeida, HOJE, "11:05", base.sede)

    def linha(numero, sobrenome, curso, refeitorio, hora):
        nome = f"Aluno Exemplo {sobrenome}"
        return (nome, f"TESTE{numero:03}", curso, "1º ano", refeitorio, hora)

    c.linhas = {
        "almeida": linha(1, "Almeida", "Informática", "Sede", "23:55"),
        "barbosa": linha(2, "Barbosa", "Informática", "São Gonçalo", "12:00"),
        "cavalcante": linha(3, "Cavalcante", "Agropecuária", "Sede", "11:15"),
        "barbosa_janta": linha(2, "Barbosa", "Informática", "Sede", "18:10"),
        "almeida_hoje": linha(1, "Almeida", "Agropecuária", "Sede", "11:05"),
    }
    return c


# CA-01


@pytest.mark.parametrize(
    ("filtros", "esperados"),
    [
        pytest.param("", ["almeida_hoje"], id="sem-nada-e-hoje-no-almoco"),
        pytest.param(
            "dia=2026-08-09", ["almeida", "barbosa", "cavalcante"], id="outro-dia"
        ),
        pytest.param(
            "dia=2026-08-09&refeitorio={c.sede}", ["almeida", "cavalcante"], id="refeitorio"
        ),
        pytest.param(
            "dia=2026-08-09&turma={c.info}", ["almeida", "barbosa"], id="turma-do-dia"
        ),
        pytest.param(
            "dia=2026-08-09&refeitorio={c.sede}&turma={c.info}", ["almeida"], id="os-dois"
        ),
        pytest.param("dia=2026-08-09&refeicao=janta", ["barbosa_janta"], id="refeicao"),
        pytest.param("dia=2026-08-08", [], id="dia-sem-ninguem"),
    ],
)
def test_ca01_tela_e_excel_mostram_so_o_dia_e_o_filtro(
    cliente, cenario, filtros, esperados
):
    filtros = filtros.format(c=cenario)
    linhas = [cenario.linhas[nome] for nome in esperados]

    tela, excel = (cliente.get(f"{rota}?{filtros}") for rota in (TELA, EXCEL))

    assert ler_tela(tela) == linhas
    assert ler_excel(excel) == linhas
    for resposta in (tela, excel):
        assert "no-store" in resposta["Cache-Control"]


def test_ca01_total_e_botoes_de_dia_anterior_e_seguinte(cliente, cenario):
    tela = LeitorDaTela(cliente.get(f"{TELA}?dia=2026-08-09"))

    assert re.search(r"\b3\b", tela.antes)
    for vizinho in ("2026-08-08", "2026-08-10"):
        assert any(f"dia={vizinho}" in link for link in tela.links)


# CA-02


def test_ca02_desfeito_e_sem_data_certa_nao_aparecem(cliente, base):  # noqa: F811
    almeida, barbosa, dantas = (
        criar_aluno(numero, sobrenome, base.info_1)
        for numero, sobrenome in enumerate(("Almeida", "Barbosa", "Dantas"), start=1)
    )
    comer(almeida, HOJE, "11:05", base.sede)
    comer(barbosa, HOJE, "11:06", base.sede, vai_comer=False)
    comer(dantas, HOJE, "11:07", base.sede, modelo=RegistroIncerto)

    tela = cliente.get(TELA)

    assert [linha[0] for linha in ler_tela(tela)] == ["Aluno Exemplo Almeida"]
    for ausente in ("Barbosa", "Dantas"):
        assert ausente not in tela.content.decode()
    excel = ler_excel(cliente.get(EXCEL))
    assert [linha[0] for linha in excel] == ["Aluno Exemplo Almeida"]


# CA-03


@pytest.mark.parametrize(
    ("grupos", "campos", "pode"),
    [
        pytest.param(["Alunos"], {}, True, id="alunos"),
        pytest.param([], {"is_superuser": True}, True, id="superusuario"),
        pytest.param(["Cardápio"], {}, False, id="cardapio"),
        pytest.param([], {}, False, id="sem-perfil"),
    ],
)
def test_ca03_so_o_perfil_alunos_e_o_superusuario_abrem(cenario, grupos, campos, pode):
    navegador = cliente_de(pessoa("pessoa.exemplo", *grupos, **campos))

    for rota in (TELA, EXCEL):
        resposta = navegador.get(rota)
        assert resposta.status_code == (200 if pode else 403)
        if not pode:
            assert "Almeida" not in resposta.content.decode()
    assert (ITEM_DO_MENU in menu_da_pagina(navegador.get("/"))) is pode


@pytest.mark.parametrize("rota", [TELA, EXCEL])
def test_ca03_quem_nao_entrou_vai_para_entrar(cenario, rota):
    confere_ida_para(Client().get(rota), "/entrar/")


# CA-04


@pytest.mark.parametrize("sinal", ["=", "+", "-", "@"])
def test_ca04_excel_guarda_tudo_como_texto_e_nunca_como_formula(cliente, sinal):
    curso = Curso.objects.create(nome=f"{sinal}1+1")
    turma = Turma.objects.create(curso=curso, nome=f"{sinal}2+2")
    refeitorio = Refeitorio.objects.create(nome=f"{sinal}3+3")
    esperados = [
        (f"{sinal}4+4", "0001234"),
        ("Aluno Exemplo Almeida", f"{sinal}0005678"),
    ]
    for nome, matricula in esperados:
        aluno = Aluno.objects.create(matricula=matricula, nome=nome, turma=turma)
        comer(aluno, HOJE, "11:05", refeitorio)

    linhas = [linha[:5] for linha in celulas_do_excel(cliente.get(EXCEL))]

    assert {tuple(celula.value for celula in linha) for linha in linhas} == {
        (nome, matricula, curso.nome, turma.nome, refeitorio.nome)
        for nome, matricula in esperados
    }
    # `f` é fórmula e `n` é número.
    assert {celula.data_type for linha in linhas for celula in linha} == {"s"}


# CA-05


def test_ca05_log_diz_quem_exportou_sem_dado_de_aluno(cliente, cenario, caplog):
    resposta = cliente.get(f"{EXCEL}?dia=2026-08-09&refeitorio={cenario.sede}")

    assert len(ler_excel(resposta)) == 2
    do_spec = [r for r in caplog.records if r.name == "relatorios.views_dia"]
    assert len(do_spec) == 1
    mensagem = do_spec[0].getMessage()
    assert "pessoa.exemplo" in mensagem
    assert "2026-08-09" in mensagem
    assert re.search(r"\b2\b", mensagem)
    # Também os campos extras, que não saem na mensagem.
    tudo = caplog.text + "".join(str(vars(r)) for r in caplog.records)
    for dado in ("Almeida", "Cavalcante", "Barbosa", "TESTE00"):
        assert dado not in tudo


# CA-06


@pytest.mark.parametrize(
    "dia",
    [
        pytest.param("abc", id="texto"),
        pytest.param("2026-02-30", id="dia-que-nao-existe"),
        pytest.param("2026-08-09%00", id="caractere-nulo"),
        pytest.param("2026-08-11", id="amanha-em-fortaleza"),
        pytest.param("9999-12-31", id="ultimo-dia-possivel"),
    ],
)
def test_ca06_dia_invalido_ou_no_futuro_e_explicado(cliente, cenario, dia):
    normal = LeitorDaTela(cliente.get(TELA)).avisos

    resposta = cliente.get(f"{TELA}?dia={dia}")

    assert resposta.status_code in (200, 400)
    novos = [a for a in LeitorDaTela(resposta).avisos if a.strip() and a not in normal]
    assert novos, "a tela não explicou"
    excel = cliente.get(f"{EXCEL}?dia={dia}")
    assert excel.status_code == 302
    assert excel.url.startswith(f"{TELA}?")


@pytest.mark.parametrize(
    "filtro",
    ["refeicao=lanche", "turma=999999", "turma={info}&turma=", "refeitorio={sede}&refeitorio="],
)
def test_ca06_filtro_recusado_nao_lista_nem_exporta_ninguem(cliente, cenario, filtro):
    parametros = f"dia=2026-08-09&{filtro.format(**vars(cenario))}"

    assert "TESTE00" not in cliente.get(f"{TELA}?{parametros}").content.decode()
    excel = cliente.get(f"{EXCEL}?{parametros}")
    assert excel.status_code == 302
    assert excel.url.startswith(f"{TELA}?")


@pytest.mark.parametrize("rota", [TELA, EXCEL])
@pytest.mark.parametrize(
    "filtro",
    [
        "dia=0001-01-01",  # é válido, mas não tem dia anterior
        "refeicao=lanche",
        "refeicao=%00",
        *(
            f"{campo}={valor}"
            for campo in ("refeitorio", "turma")
            for valor in ("999999", "abc", "-1", "9" * 30, "%00", "%C2%B2")
        ),
    ],
)
def test_ca06_outro_filtro_estranho_nao_da_erro_500(cliente, cenario, rota, filtro):
    # Sem a rota, o 404 passaria à toa.
    assert cliente.get(rota).status_code == 200
    assert cliente.get(f"{rota}?{filtro}").status_code < 500
