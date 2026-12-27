"""Spec 036: painel do dia. Todos os dados são fictícios.

Marcas no HTML que o spec deixou livres. O texto do elemento marcado é o que se confere.

- `data-painel="almocaram"`, `"porcentagem"` e `"sem-registro"`: só o número no texto, que
  na porcentagem pode ter o `%`.
- `data-terminal="<nome>"`, um por terminal ativo, com `data-situacao="conectado"`,
  `"desconectado"` ou `"nunca"`. O texto traz a hora da última sincronização, como 12:25.
- `data-refeicoes-em="2026-12-11"`: a célula da tabela ao lado do gráfico com o total do dia.
- `data-painel="falta-cardapio"`: o aviso. Dentro dele, `data-painel="cadastrar-cardapio"`
  é o link do botão.

A hora do sistema é a de `django.utils.timezone`, parada em cada teste.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client

from cadastros.models import Aluno, Curso, Refeitorio, Turma
from cardapios.models import Cardapio
from refeicoes.models import Registro, RegistroIncerto, Terminal

pytestmark = pytest.mark.django_db

FORTALEZA = ZoneInfo("America/Fortaleza")
UM_DIA = timedelta(days=1)

HOJE = date(2026, 12, 11)  # sexta-feira
PROXIMA_SEGUNDA = date(2026, 12, 14)
MEIO_DIA = datetime(2026, 12, 11, 12, 40, tzinfo=FORTALEZA)
SEXTA_A_NOITE = datetime(2026, 12, 11, 22, 30, tzinfo=FORTALEZA)  # em UTC, já é sábado
DOMINGO_A_NOITE = datetime(2026, 12, 13, 22, 30, tzinfo=FORTALEZA)  # em UTC, segunda

NUMEROS = {"almocaram", "porcentagem", "sem-registro"}
SEM_FECHAMENTO = {"br", "hr", "img", "input", "link", "meta", "source", "wbr"}


# Apoio


class LeitorDoPainel(HTMLParser):
    """Guarda atributos e texto de cada elemento da página."""

    def __init__(self, pagina):
        super().__init__()
        self.elementos = []
        self._abertos = []
        self.feed(pagina)

    def handle_starttag(self, tag, attrs):
        elemento = SimpleNamespace(tag=tag, attrs=dict(attrs), texto="")
        self.elementos.append(elemento)
        if tag not in SEM_FECHAMENTO:
            self._abertos.append(elemento)

    def handle_data(self, data):
        for elemento in self._abertos:
            elemento.texto += data

    def handle_endtag(self, tag):
        if any(elemento.tag == tag for elemento in self._abertos):
            while self._abertos.pop().tag != tag:
                pass

    def com(self, marca):
        """Os elementos com o atributo, pelo valor dele. Nenhum valor se repete."""
        achados = [e for e in self.elementos if marca in e.attrs]
        por_valor = {e.attrs[marca]: e for e in achados}
        assert len(por_valor) == len(achados), f"{marca} repetido"
        return por_valor

    def numero(self, nome):
        partes = self.com("data-painel")
        assert nome in partes, f'falta data-painel="{nome}"'
        return int(partes[nome].texto.strip().removesuffix("%"))


@pytest.fixture
def parar_relogio(monkeypatch):
    def parar(momento):
        em_utc = momento.astimezone(UTC)
        monkeypatch.setattr("django.utils.timezone.now", lambda: em_utc)

    return parar


def abrir(*grupos, superusuario=False):
    usuario = get_user_model().objects.create_user(
        username=f"pessoa.{uuid.uuid4().hex[:8]}", is_superuser=superusuario
    )
    usuario.groups.set([Group.objects.get(name=nome) for nome in grupos])
    navegador = Client()
    navegador.force_login(usuario)
    resposta = navegador.get("/")
    assert resposta.status_code == 200
    return LeitorDoPainel(resposta.content.decode())


@pytest.fixture
def base():
    b = SimpleNamespace()
    b.sede = Refeitorio.objects.create(nome="Sede")
    b.sao_goncalo = Refeitorio.objects.create(nome="São Gonçalo")
    curso = Curso.objects.create(nome="Curso Exemplo")
    b.turma = Turma.objects.create(curso=curso, nome="1º ano")
    b.terminal = Terminal.objects.create(nome="Terminal Exemplo", refeitorio=b.sede)

    def aluno(numero, sobrenome, ativo=True):
        return Aluno.objects.create(
            matricula=f"TESTE{numero:03}",
            nome=f"Aluno Exemplo {sobrenome}",
            turma=b.turma,
            ativo=ativo,
        )

    def registrar(aluno, dia, modelo=Registro, **campos):
        dados = {
            "id": uuid.uuid4(),
            "aluno": aluno,
            "turma": b.turma,
            "refeitorio": b.sede,
            "terminal": b.terminal,
            "data": dia,
            "refeicao": "almoco",
            "tipo": "presenca",
            "vai_comer": True,
            "registrado_em": datetime(
                dia.year, dia.month, dia.day, 11, 30, tzinfo=FORTALEZA
            ),
        }
        modelo.objects.create(**dados | campos)

    b.aluno, b.registrar = aluno, registrar
    return b


def cadastrar_semana(segunda, menos=None):
    for n in range(5):
        if n != menos:
            Cardapio.objects.create(data=segunda + n * UM_DIA, refeicao="almoco")


# CA-01


@pytest.mark.parametrize(
    "agora", [MEIO_DIA, SEXTA_A_NOITE], ids=["meio-dia", "utc-ja-virou-o-dia"]
)
def test_ca01_numeros_batem_com_a_contagem_a_mao(parar_relogio, base, agora):
    parar_relogio(agora)
    almeida, barbosa, cavalcante, dantas, estrela = (
        base.aluno(numero, sobrenome)
        for numero, sobrenome in enumerate(
            ["Almeida", "Barbosa", "Cavalcante", "Dantas", "Estrela"], start=1
        )
    )
    inativo = base.aluno(6, "Farias", ativo=False)
    base.registrar(almeida, HOJE)
    base.registrar(barbosa, HOJE, refeitorio=base.sao_goncalo)
    # Nenhum destes conta como almoço de hoje.
    base.registrar(cavalcante, HOJE, vai_comer=False)
    base.registrar(dantas, HOJE, tipo="intencao")
    base.registrar(dantas, HOJE, refeicao="janta")
    base.registrar(estrela, HOJE, modelo=RegistroIncerto)
    base.registrar(inativo, HOJE)
    # Dias anteriores, só para o gráfico. O último já passou das duas semanas.
    ontem, segunda, antigo = date(2026, 12, 10), date(2026, 11, 30), date(2026, 11, 27)
    for aluno in (almeida, cavalcante, estrela):
        base.registrar(aluno, ontem)
    base.registrar(barbosa, ontem, vai_comer=False)
    base.registrar(almeida, segunda)
    base.registrar(almeida, antigo)

    painel = abrir("Alunos")

    assert {nome: painel.numero(nome) for nome in NUMEROS} == {
        "almocaram": 2,
        "porcentagem": 40,
        "sem-registro": 3,
    }
    dias = {
        dia: int(celula.texto) for dia, celula in painel.com("data-refeicoes-em").items()
    }
    # O spec não diz se a barra de hoje conta o inativo, nem se dia sem refeição aparece.
    assert dias.pop(str(HOJE), 0) > 0
    assert {dia: total for dia, total in dias.items() if total} == {
        str(ontem): 3,
        str(segunda): 1,
    }


# CA-02


def test_ca02_cada_terminal_na_sua_situacao(parar_relogio):
    parar_relogio(MEIO_DIA)
    sede = Refeitorio.objects.create(nome="Sede")
    for nome, ha, ativo in [
        ("Terminal Recente", timedelta(minutes=15), True),
        ("Terminal Antigo", timedelta(minutes=15, seconds=1), True),
        ("Terminal Novo", None, True),
        ("Terminal Inativo", timedelta(minutes=1), False),
    ]:
        Terminal.objects.create(
            nome=nome,
            refeitorio=sede,
            ativo=ativo,
            resumo_do_token=uuid.uuid4().hex,
            ultima_sincronizacao=ha and MEIO_DIA - ha,
        )

    terminais = abrir("Alunos").com("data-terminal")

    assert {nome: e.attrs.get("data-situacao") for nome, e in terminais.items()} == {
        "Terminal Recente": "conectado",
        "Terminal Antigo": "desconectado",
        "Terminal Novo": "nunca",
    }
    assert "12:25" in terminais["Terminal Recente"].texto
    assert "12:24" in terminais["Terminal Antigo"].texto


# CA-03


@pytest.mark.parametrize("agora", [MEIO_DIA, DOMINGO_A_NOITE], ids=["sexta", "domingo"])
@pytest.mark.parametrize("falta", [0, 4, None], ids=["segunda", "sexta", "nenhum"])
def test_ca03_aviso_so_quando_falta_almoco_em_dia_util(parar_relogio, agora, falta):
    parar_relogio(agora)
    cadastrar_semana(PROXIMA_SEGUNDA, menos=falta)
    if falta is not None:  # A janta não supre o almoço.
        Cardapio.objects.create(
            data=PROXIMA_SEGUNDA + falta * UM_DIA, refeicao="janta"
        )

    painel = abrir("Cardápio")

    assert NUMEROS <= set(painel.com("data-painel"))  # É mesmo o painel novo.
    assert ("falta-cardapio" in painel.com("data-painel")) is (falta is not None)


@pytest.mark.parametrize(
    ("grupos", "superusuario", "tem_botao"),
    [(["Cardápio"], False, True), ([], True, True), (["Alunos"], False, False)],
    ids=["cardapio", "superusuario", "alunos"],
)
def test_ca03_botao_so_para_quem_abre_o_cardapio(
    parar_relogio, grupos, superusuario, tem_botao
):
    parar_relogio(MEIO_DIA)

    partes = abrir(*grupos, superusuario=superusuario).com("data-painel")

    assert "falta-cardapio" in partes
    assert ("cadastrar-cardapio" in partes) is tem_botao
    if tem_botao:
        assert partes["cadastrar-cardapio"].attrs["href"].startswith("/cardapio/")


# CA-04


@pytest.mark.parametrize("grupo", [None, "Grupo Exemplo"], ids=["sem-grupo", "outro"])
def test_ca04_quem_nao_tem_perfil_nao_recebe_nenhum_numero(parar_relogio, base, grupo):
    """Um grupo que não é perfil também não libera."""
    parar_relogio(MEIO_DIA)
    base.registrar(base.aluno(1, "Almeida"), HOJE)
    if grupo:
        Group.objects.create(name=grupo)

    def dados(painel):
        marcas = ("data-painel", "data-terminal", "data-refeicoes-em")
        achados = {marca for marca in marcas if painel.com(marca)}
        if any(e.attrs.get("type") == "application/json" for e in painel.elementos):
            achados.add("json_script")
        if any(base.terminal.nome in e.texto for e in painel.elementos):
            achados.add("nome do terminal")
        return achados

    # Com perfil, tudo isto está na página. Assim o teste não passa à toa.
    assert len(dados(abrir("Alunos"))) == 5

    assert dados(abrir(*[grupo] if grupo else [])) == set()
