"""Spec 035: contas dos relatórios. Todos os dados são fictícios.

Forma do retorno, que o spec deixou livre e as telas dos specs 036 a 038 vão usar.
Cada linha é uma dataclass com estes atributos; toda lista já vem na ordem indicada.

- `resumo`: um objeto com `refeicoes`, `dias`, `media_por_dia`, `adesao` e
  `media_por_aluno`.
- `por_dia`, `por_semana`, `por_mes`: `inicio` (date: o dia, a segunda-feira ou o dia 1º,
  mesmo que caia antes do período) e `total`. Em ordem de data, só com total acima de zero.
- `por_dia_da_semana`: `dia` (0 = segunda a 6 = domingo, como `date.weekday()`) e `media`.
- `por_refeitorio`: `refeitorio`, `total`, `participacao` e `cursos` (nomes, em ordem).
- `por_curso`: `curso`, `total` e `participacao`.
- `por_turma`: `curso`, `turma`, `refeicoes`, `ativos` e `adesao`. Em ordem de curso e turma.
- `por_item_principal`: `item`, `media` e `dias`.
- `por_horario`: `inicio` (time, começo dos 10 minutos) e `media`. Só faixas com refeição.
- `quase_nunca`: `matricula`, `nome`, `curso`, `turma` (atuais), `refeicoes` e `percentual`.
- `quem_comeu`: `matricula`, `nome`, `curso`, `turma` (do dia), `refeitorio` e `hora`
  (time, em Fortaleza).

Refeitório, curso, turma e item saem como nome (texto) e, sem ordem indicada, a lista vem
em ordem de nome, a do banco (`order_by`), em que São Gonçalo vem antes de Sede.
Porcentagens vão de 0 a 100, sem arredondar. O que não dá para calcular
é `None`; com filtro de refeitório, a adesão também é `None` (docs/regras-e-dados.md).
`Filtro` e `quem_comeu` recebem os objetos Refeitorio, Curso e Turma, e é a criação do
`Filtro` que recusa o período. O limite fica em `settings.RELATORIO_LIMITE_QUASE_NUNCA`.
"""

import uuid
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from cadastros.excecoes import RegraDeCadastro
from cadastros.models import Aluno, Curso, Refeitorio, Turma
from cardapios.models import Cardapio, Item, ItemDoCardapio
from refeicoes.models import Registro, RegistroIncerto, Terminal

pytestmark = pytest.mark.django_db

FORTALEZA = ZoneInfo("America/Fortaleza")

CAMPOS = {
    "resumo": "refeicoes dias media_por_dia adesao media_por_aluno",
    "por_dia": "inicio total",
    "por_semana": "inicio total",
    "por_mes": "inicio total",
    "por_dia_da_semana": "dia media",
    "por_refeitorio": "refeitorio total participacao cursos",
    "por_curso": "curso total participacao",
    "por_turma": "curso turma refeicoes ativos adesao",
    "por_item_principal": "item media dias",
    "por_horario": "inicio media",
    "quase_nunca": "matricula nome curso turma refeicoes percentual",
    "quem_comeu": "matricula nome curso turma refeitorio hora",
}
COM_FILTRO = [nome for nome in CAMPOS if nome != "quem_comeu"]

SEXTA = date(2026, 7, 31)
DOMINGO = date(2026, 8, 2)
SEGUNDA = date(2026, 8, 3)
TERCA = date(2026, 8, 4)
QUARTA = date(2026, 8, 5)  # tem cardápio, mas ninguém comeu
OUTRA_SEGUNDA = date(2026, 8, 10)


# Apoio


@pytest.fixture
def servico():
    # Aqui dentro, para cada critério falhar por si.
    from relatorios import services

    return services


def simples(valor):
    if isinstance(valor, float | Decimal):
        return round(float(valor), 3)
    return tuple(valor) if isinstance(valor, list | tuple) else valor


def ler(nome, retorno):
    """O retorno em tuplas, na ordem de CAMPOS e com três casas."""

    def linha(objeto):
        return tuple(simples(getattr(objeto, campo)) for campo in CAMPOS[nome].split())

    return linha(retorno) if nome == "resumo" else [linha(objeto) for objeto in retorno]


def chamar(servico, nome, inicio=SEXTA, fim=OUTRA_SEGUNDA, **filtros):
    filtro = servico.Filtro(inicio, fim, "almoco", **filtros)
    return ler(nome, getattr(servico, nome)(filtro))


def tudo(servico):
    contas = {nome: chamar(servico, nome) for nome in COM_FILTRO}
    for dia in (SEGUNDA, QUARTA):
        contas[dia] = ler("quem_comeu", servico.quem_comeu(dia, "almoco"))
    return contas


def criar_aluno(numero, sobrenome, turma, ativo=True):
    return Aluno.objects.create(
        matricula=f"TESTE{numero:03}",
        nome=f"Aluno Exemplo {sobrenome}",
        turma=turma,
        ativo=ativo,
    )


def comer(aluno, dia, hora, refeitorio, modelo=Registro, **campos):
    terminal, _ = Terminal.objects.get_or_create(
        nome=f"Terminal {refeitorio.nome}", defaults={"refeitorio": refeitorio}
    )
    dados = {
        "id": uuid.uuid4(),
        "aluno": aluno,
        "turma": aluno.turma,
        "refeitorio": refeitorio,
        "terminal": terminal,
        "data": dia,
        "refeicao": "almoco",
        "tipo": "presenca",
        "vai_comer": True,
        "registrado_em": datetime.combine(dia, time.fromisoformat(hora), FORTALEZA),
    }
    return modelo.objects.create(**dados | campos)


def servir(dia, *itens, refeicao="almoco"):
    cardapio = Cardapio.objects.create(data=dia, refeicao=refeicao)
    for ordem, item in enumerate(itens, start=1):
        ItemDoCardapio.objects.create(cardapio=cardapio, item=item, ordem=ordem)


@pytest.fixture
def base():
    """Dois refeitórios e duas turmas de mesmo nome, em cursos diferentes."""
    b = SimpleNamespace()
    b.sede = Refeitorio.objects.create(nome="Sede")
    b.sao_goncalo = Refeitorio.objects.create(nome="São Gonçalo")
    b.info = Curso.objects.create(nome="Informática")
    b.agro = Curso.objects.create(nome="Agropecuária")
    b.info_1 = Turma.objects.create(curso=b.info, nome="1º ano", ordem=1)
    b.agro_1 = Turma.objects.create(curso=b.agro, nome="1º ano", ordem=1)
    return b


@pytest.fixture
def cenario(base):
    """Dez almoços em cinco dias, com quatro alunos ativos.

              sex 31/7   dom 2/8    seg 3/8    ter 4/8    seg 10/8
    Almeida   Sede 11:05 Sede 11:00 Sede 11:05 SG 11:25   Sede 12:05   Info 1º ano
    Barbosa   Sede 11:09                                               Info 1º ano
    Cavalcante SG 11:10             SG 12:00   SG 11:29                Agro 1º ano
    Dantas                                                             Agro 1º ano
    Estrela                         Sede 11:15                         Info 2º ano, inativo
    """
    b = base
    b.info_2 = Turma.objects.create(curso=b.info, nome="2º ano", ordem=2)
    b.almeida = criar_aluno(1, "Almeida", b.info_1)
    barbosa = criar_aluno(2, "Barbosa", b.info_1)
    cavalcante = criar_aluno(3, "Cavalcante", b.agro_1)
    b.dantas = criar_aluno(4, "Dantas", b.agro_1)
    estrela = criar_aluno(5, "Estrela", b.info_2, ativo=False)

    comer(b.almeida, SEXTA, "11:05", b.sede)
    comer(barbosa, SEXTA, "11:09", b.sede)
    comer(cavalcante, SEXTA, "11:10", b.sao_goncalo)
    comer(b.almeida, DOMINGO, "11:00", b.sede)
    comer(b.almeida, SEGUNDA, "11:05", b.sede)
    comer(cavalcante, SEGUNDA, "12:00", b.sao_goncalo)
    comer(estrela, SEGUNDA, "11:15", b.sede)
    comer(b.almeida, TERCA, "11:25", b.sao_goncalo)
    comer(cavalcante, TERCA, "11:29", b.sao_goncalo)
    comer(b.almeida, OUTRA_SEGUNDA, "12:05", b.sede)
    # Um dia antes e um depois do período.
    comer(b.almeida, date(2026, 7, 30), "11:05", b.sede)
    comer(b.almeida, date(2026, 8, 11), "11:05", b.sede)

    frango = Item.objects.create(nome="Frango", principal=True)
    carne = Item.objects.create(nome="Carne", principal=True)
    arroz = Item.objects.create(nome="Arroz")
    servir(SEXTA, frango, arroz)
    servir(SEGUNDA, frango, carne)
    servir(TERCA, carne)
    servir(QUARTA, frango)
    servir(OUTRA_SEGUNDA, frango, refeicao="janta")
    return b


# Contados à mão na tabela do cenário. As colunas estão em CAMPOS.
ESPERADOS = {
    "sem_filtro": {
        "resumo": (10, 5, 2, 50, 2.5),
        "por_dia": [(SEXTA, 3), (DOMINGO, 1), (SEGUNDA, 3), (TERCA, 2), (OUTRA_SEGUNDA, 1)],
        "por_semana": [(date(2026, 7, 27), 4), (SEGUNDA, 5), (OUTRA_SEGUNDA, 1)],
        "por_mes": [(date(2026, 7, 1), 3), (date(2026, 8, 1), 7)],
        "por_dia_da_semana": [(0, 2), (1, 2), (4, 3), (6, 1)],
        "por_refeitorio": [
            ("São Gonçalo", 4, 40, ("Agropecuária", "Informática")),
            ("Sede", 6, 60, ("Informática",)),
        ],
        "por_curso": [("Agropecuária", 3, 30), ("Informática", 7, 70)],
        "por_turma": [
            ("Agropecuária", "1º ano", 3, 2, 30),
            ("Informática", "1º ano", 6, 2, 60),
        ],
        "por_item_principal": [("Carne", 2.5, 2), ("Frango", 3, 2)],
        "por_horario": [
            (time(11, 0), 0.8),
            (time(11, 10), 0.4),
            (time(11, 20), 0.4),
            (time(12, 0), 0.4),
        ],
        # Barbosa comeu em exatos 20% dos dias: não entra.
        "quase_nunca": [
            ("TESTE004", "Aluno Exemplo Dantas", "Agropecuária", "1º ano", 0, 0),
        ],
    },
    "refeitorio": {
        "resumo": (6, 4, 1.5, None, 2),
        "por_dia": [(SEXTA, 2), (DOMINGO, 1), (SEGUNDA, 2), (OUTRA_SEGUNDA, 1)],
        "por_semana": [(date(2026, 7, 27), 3), (SEGUNDA, 2), (OUTRA_SEGUNDA, 1)],
        "por_mes": [(date(2026, 7, 1), 2), (date(2026, 8, 1), 4)],
        "por_dia_da_semana": [(0, 1.5), (4, 2), (6, 1)],
        "por_refeitorio": [("Sede", 6, 100, ("Informática",))],
        "por_curso": [("Informática", 6, 100)],
        "por_turma": [
            ("Agropecuária", "1º ano", 0, 2, None),
            ("Informática", "1º ano", 5, 2, None),
        ],
        "por_item_principal": [("Carne", 2, 1), ("Frango", 2, 2)],
        "por_horario": [(time(11, 0), 1), (time(11, 10), 0.25), (time(12, 0), 0.25)],
        # Cavalcante só come em São Gonçalo, e mesmo assim não entra: conta o que o aluno
        # comeu em qualquer refeitório.
        "quase_nunca": [
            ("TESTE004", "Aluno Exemplo Dantas", "Agropecuária", "1º ano", 0, 0),
        ],
    },
    "curso": {
        "resumo": (7, 5, 1.4, 70, 2.333),
        "por_dia": [(SEXTA, 2), (DOMINGO, 1), (SEGUNDA, 2), (TERCA, 1), (OUTRA_SEGUNDA, 1)],
        "por_semana": [(date(2026, 7, 27), 3), (SEGUNDA, 3), (OUTRA_SEGUNDA, 1)],
        "por_mes": [(date(2026, 7, 1), 2), (date(2026, 8, 1), 5)],
        "por_dia_da_semana": [(0, 1.5), (1, 1), (4, 2), (6, 1)],
        "por_refeitorio": [
            ("São Gonçalo", 1, 14.286, ("Informática",)),
            ("Sede", 6, 85.714, ("Informática",)),
        ],
        "por_curso": [("Informática", 7, 100)],
        "por_turma": [("Informática", "1º ano", 6, 2, 60)],
        "por_item_principal": [("Carne", 1.5, 2), ("Frango", 2, 2)],
        "por_horario": [
            (time(11, 0), 0.8),
            (time(11, 10), 0.2),
            (time(11, 20), 0.2),
            (time(12, 0), 0.2),
        ],
        "quase_nunca": [],
    },
    "turma": {
        "resumo": (6, 5, 1.2, 60, 3),
        "por_dia": [(SEXTA, 2), (DOMINGO, 1), (SEGUNDA, 1), (TERCA, 1), (OUTRA_SEGUNDA, 1)],
        "por_semana": [(date(2026, 7, 27), 3), (SEGUNDA, 2), (OUTRA_SEGUNDA, 1)],
        "por_mes": [(date(2026, 7, 1), 2), (date(2026, 8, 1), 4)],
        "por_dia_da_semana": [(0, 1), (1, 1), (4, 2), (6, 1)],
        "por_refeitorio": [
            ("São Gonçalo", 1, 16.667, ("Informática",)),
            ("Sede", 5, 83.333, ("Informática",)),
        ],
        "por_curso": [("Informática", 6, 100)],
        "por_turma": [("Informática", "1º ano", 6, 2, 60)],
        "por_item_principal": [("Carne", 1, 2), ("Frango", 1.5, 2)],
        "por_horario": [(time(11, 0), 0.8), (time(11, 20), 0.2), (time(12, 0), 0.2)],
        "quase_nunca": [],
    },
}


def filtros_do(cenario, qual):
    return {
        "sem_filtro": {},
        "refeitorio": {"refeitorio": cenario.sede},
        "curso": {"curso": cenario.info},
        "turma": {"turma": cenario.info_1},
    }[qual]


# CA-01


@pytest.mark.parametrize(
    ("qual", "nome"),
    [(qual, nome) for qual, contas in ESPERADOS.items() for nome in contas],
)
def test_ca01_numeros_batem_com_a_contagem_a_mao(servico, cenario, qual, nome):
    assert chamar(servico, nome, **filtros_do(cenario, qual)) == ESPERADOS[qual][nome]


def test_ca01_limite_de_quase_nunca_e_configuravel(servico, cenario, settings):
    settings.RELATORIO_LIMITE_QUASE_NUNCA = 50

    assert chamar(servico, "quase_nunca", curso=cenario.info) == [
        ("TESTE002", "Aluno Exemplo Barbosa", "Informática", "1º ano", 1, 20)
    ]


def test_ca03_quase_nunca_conta_o_almoco_da_turma_antiga(servico, cenario):
    cenario.almeida.turma = cenario.agro_1
    cenario.almeida.save()

    assert chamar(servico, "quase_nunca", turma=cenario.agro_1) == [
        ("TESTE004", "Aluno Exemplo Dantas", "Agropecuária", "1º ano", 0, 0)
    ]


@pytest.mark.parametrize(
    ("qual", "sobrenomes"),
    [
        ("sem_filtro", ["Almeida", "Cavalcante", "Estrela"]),
        ("refeitorio", ["Almeida", "Estrela"]),
        ("turma", ["Almeida"]),
    ],
)
def test_ca01_quem_comeu_no_dia(servico, cenario, qual, sobrenomes):
    linhas = {
        "Almeida": ("TESTE001", "Informática", "1º ano", "Sede", time(11, 5)),
        "Cavalcante": ("TESTE003", "Agropecuária", "1º ano", "São Gonçalo", time(12, 0)),
        "Estrela": ("TESTE005", "Informática", "2º ano", "Sede", time(11, 15)),
    }

    retorno = servico.quem_comeu(SEGUNDA, "almoco", **filtros_do(cenario, qual))

    assert ler("quem_comeu", retorno) == [
        (linhas[s][0], f"Aluno Exemplo {s}", *linhas[s][1:]) for s in sobrenomes
    ]


@pytest.mark.parametrize("nome", CAMPOS)
def test_ca01_numero_de_consultas_nao_cresce_com_os_dados(servico, cenario, nome):
    def consultas():
        with CaptureQueriesContext(connection) as feitas:
            if nome == "quem_comeu":
                ler(nome, servico.quem_comeu(SEGUNDA, "almoco"))
            else:
                chamar(servico, nome)
        return len(feitas)

    antes = consultas()
    for n in range(10, 16):
        curso = Curso.objects.create(nome=f"Curso Exemplo {n}")
        turma = Turma.objects.create(curso=curso, nome="Turma Exemplo")
        refeitorio = Refeitorio.objects.create(nome=f"Refeitório Exemplo {n}")
        aluno = criar_aluno(n, f"Extra {n}", turma)
        criar_aluno(n + 50, f"Ausente {n}", turma)
        comer(aluno, SEGUNDA, f"12:{n}", refeitorio)
        dia = QUARTA + timedelta(days=n - 10)
        if dia not in (QUARTA, OUTRA_SEGUNDA):
            servir(dia, Item.objects.create(nome=f"Item Exemplo {n}", principal=True))
        comer(cenario.dantas, dia, "12:30", refeitorio)

    assert 0 < antes == consultas()


# CA-02


@pytest.mark.parametrize(
    "campos",
    [
        pytest.param({"vai_comer": False}, id="desfeito"),
        pytest.param({"tipo": "intencao"}, id="intencao"),
        pytest.param({"refeicao": "janta"}, id="outra-refeicao"),
        pytest.param({"modelo": RegistroIncerto}, id="sem-data-certa"),
    ],
)
def test_ca02_o_que_nao_e_refeicao_nao_entra_em_nenhuma_conta(servico, cenario, campos):
    antes = tudo(servico)

    # Num dia com refeição e num dia em que ninguém comeu.
    comer(cenario.dantas, SEGUNDA, "11:45", cenario.sede, **campos)
    comer(cenario.dantas, QUARTA, "11:45", cenario.sede, **campos)

    assert tudo(servico) == antes


# CA-03


def test_ca03_almoco_antigo_fica_na_turma_do_dia_e_o_aluno_ativo_na_atual(servico, base):
    mudou = criar_aluno(1, "Almeida", base.info_1)
    ficou = criar_aluno(2, "Barbosa", base.info_1)
    comer(mudou, SEGUNDA, "11:00", base.sede)
    comer(ficou, SEGUNDA, "11:01", base.sede)
    mudou.turma = base.agro_1
    mudou.save()
    comer(mudou, TERCA, "11:00", base.sede)

    assert chamar(servico, "por_turma") == [
        ("Agropecuária", "1º ano", 1, 1, 50),
        ("Informática", "1º ano", 2, 1, 100),
    ]
    assert chamar(servico, "por_curso") == [
        ("Agropecuária", 1, 33.333),
        ("Informática", 2, 66.667),
    ]
    # 2 almoços ÷ (1 ativo hoje × 2 dias), de 2 alunos.
    assert chamar(servico, "resumo", turma=base.info_1) == (2, 2, 1, 100, 1)
    cursos = [linha.curso for linha in servico.quem_comeu(SEGUNDA, "almoco")]
    assert cursos == ["Informática", "Informática"]


# CA-04


@pytest.mark.parametrize("nome", CAMPOS)
def test_ca04_periodo_sem_refeicao_nao_da_erro(servico, cenario, nome):
    if nome == "quem_comeu":
        assert servico.quem_comeu(QUARTA, "almoco") == []
        return

    esperado = (0, 0, None, None, None) if nome == "resumo" else []
    assert chamar(servico, nome, QUARTA, QUARTA) == esperado


def test_ca04_curso_sem_aluno_num_dia_com_refeicao_nao_divide_por_zero(servico, cenario):
    vazio = Curso.objects.create(nome="Curso Exemplo")

    assert chamar(servico, "resumo", curso=vazio) == (0, 5, 0, None, None)


# CA-05


def test_ca05_dia_e_horario_seguem_fortaleza(servico, base):
    aluno = criar_aluno(1, "Almeida", base.info_1)
    outro = criar_aluno(2, "Barbosa", base.info_1)
    comer(outro, SEGUNDA, "11:39:59.999999", base.sede)
    comer(aluno, SEGUNDA, "23:55", base.sede)  # em UTC, já é terça
    comer(aluno, TERCA, "00:05", base.sede)

    assert chamar(servico, "por_dia") == [(SEGUNDA, 2), (TERCA, 1)]
    assert chamar(servico, "por_horario", SEGUNDA, SEGUNDA) == [
        (time(11, 30), 1),
        (time(23, 50), 1),
    ]
    assert chamar(servico, "por_horario", TERCA, TERCA) == [(time(0, 0), 1)]
    horas = [linha.hora for linha in servico.quem_comeu(SEGUNDA, "almoco")]
    assert horas == [time(23, 55), time(11, 39, 59, 999999)]


# CA-06


@pytest.mark.parametrize(
    ("fim", "aceito"),
    [
        pytest.param(date(2025, 12, 31), False, id="fim-antes-do-inicio"),
        pytest.param(date(2027, 1, 2), False, id="367-dias"),
        pytest.param(date(2027, 1, 1), True, id="366-dias"),
        pytest.param(date(2026, 1, 1), True, id="um-dia"),
    ],
)
def test_ca06_periodo_invalido_e_recusado_com_mensagem(servico, fim, aceito):
    inicio = date(2026, 1, 1)
    if aceito:
        assert servico.Filtro(inicio, fim, "almoco").fim == fim
        return

    with pytest.raises(RegraDeCadastro) as recusa:
        servico.Filtro(inicio, fim, "almoco")
    assert str(recusa.value).strip()


# CA-07


def test_ca07_almocos_ficticios_so_para_ficticios_e_em_dias_sem_registro(monkeypatch):
    from cadastros.services import gerar_dados_ficticios

    # Segunda-feira, 10/8, em Fortaleza. Em UTC, já é terça.
    agora = datetime(2026, 8, 10, 22, 30, tzinfo=FORTALEZA).astimezone(UTC)
    monkeypatch.setattr("django.utils.timezone.now", lambda: agora)
    sede = Refeitorio.objects.create(nome="Sede")
    curso = Curso.objects.create(nome="Informática")
    turma = Turma.objects.create(curso=curso, nome="1º ano")
    aluno = criar_aluno(1, "Almeida", turma)
    # Vários, porque entre os fictícios há quem nunca almoce: um só poderia escapar por sorte.
    for numero in range(2, 22):
        criar_aluno(numero, "Barbosa", turma)
    dele = comer(aluno, TERCA, "11:30", sede)

    gerar_dados_ficticios()

    # O dia que já tinha registro fica como estava, e o aluno não ganha outro almoço.
    assert Registro.objects.filter(data=TERCA).get() == dele
    assert Registro.objects.filter(aluno=aluno).get() == dele

    criados = list(Registro.objects.exclude(pk=dele.pk).select_related("refeitorio"))
    assert {r.aluno_id[:4] for r in criados} == {"FICT"}
    assert {(r.refeicao, r.tipo) for r in criados} == {("almoco", "presenca")}
    assert {r.refeitorio.nome for r in criados} == {"Sede", "São Gonçalo"}

    # Seis semanas, de 29/6 a 7/8, de segunda a sexta: 30 dias úteis, menos o dia 4/8.
    segundas = [date(2026, 6, 29) + timedelta(weeks=n) for n in range(6)]
    uteis = {segunda + timedelta(days=n) for segunda in segundas for n in range(5)}
    assert {r.data for r in criados} == uteis - {TERCA}

    locais = [r.registrado_em.astimezone(FORTALEZA) for r in criados]
    assert [r.data for r in criados] == [local.date() for local in locais]
    assert all(time(11) <= local.time() <= time(13) for local in locais)

    # Rodar de novo não acrescenta nada.
    por_dia = Counter(Registro.objects.values_list("data", flat=True))
    gerar_dados_ficticios()
    assert Counter(Registro.objects.values_list("data", flat=True)) == por_dia
