"""Spec 013: prévia e gravação da importação, no serviço. Dados fictícios.

As funções novas são importadas dentro dos testes para cada critério falhar por si.
"""

import unicodedata
from itertools import product

import pytest
from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection
from django.test.utils import CaptureQueriesContext

from cadastros.excecoes import RegraDeCadastro
from cadastros.models import Aluno, Curso, Importacao, Turma
from cadastros.planilhas import LinhaAluno, PlanilhaInvalida, PlanilhaLida
from cadastros.services import alterar_aluno, incluir_aluno

pytestmark = pytest.mark.django_db

MODELO = "google_classroom"
CATEGORIAS = [
    "novos",
    "de_outra_turma",
    "reativados",
    "atualizados",
    "sem_mudanca",
    "inativados",
]


@pytest.fixture(autouse=True)
def erros_do_banco(db):
    """Todo teste confere, no fim, que o banco não recusou nenhum comando.

    O PostgreSQL registra os valores recusados no log dele, com nome e matrícula.
    """
    erros = []

    def anotar(execute, sql, params, many, context):
        try:
            return execute(sql, params, many, context)
        except DatabaseError as erro:
            erros.append(f"{type(erro).__name__} em {sql.split()[0]}")
            raise

    with connection.execute_wrapper(anotar):
        yield erros
    assert erros == []


@pytest.fixture
def curso():
    return Curso.objects.create(nome="Curso Exemplo")


@pytest.fixture
def turma(curso):
    return Turma.objects.create(curso=curso, nome="2º ano", ordem=2)


@pytest.fixture
def outra(curso):
    return Turma.objects.create(curso=curso, nome="3º ano", ordem=3)


@pytest.fixture
def usuario():
    return get_user_model().objects.create_user(username="pessoa.exemplo")


def planilha(*alunos, turma=None):
    """Recebe pares (matrícula, nome). A primeira linha de aluno é a 2, como no Excel."""
    linhas = [LinhaAluno(n, m, nome) for n, (m, nome) in enumerate(alunos, start=2)]
    return PlanilhaLida(linhas=linhas, turma=turma)


def pares(quantidade, inicio=1):
    return [(f"{n:04}", f"Aluno Exemplo {n}") for n in range(inicio, inicio + quantidade)]


def criar(turma, *alunos, ativo=True):
    for matricula, nome in alunos:
        Aluno.objects.create(matricula=matricula, nome=nome, turma=turma, ativo=ativo)


def previa_de(turma, lida):
    from cadastros.services import calcular_previa

    return calcular_previa(turma, lida)


def importar(turma, lida, usuario, assinatura=None, **opcoes):
    from cadastros.services import importar

    if assinatura is None:
        assinatura = previa_de(turma, lida).assinatura
    return importar(turma, lida, MODELO, usuario, assinatura, **opcoes)


def separados(previa):
    """As matrículas de cada categoria que não está vazia."""
    achados = {
        categoria: sorted(aluno.matricula for aluno in getattr(previa, categoria))
        for categoria in CATEGORIAS
    }
    return {categoria: lista for categoria, lista in achados.items() if lista}


def totais(**quantidades):
    return dict.fromkeys(CATEGORIAS, 0) | quantidades


def retrato():
    return list(Aluno.objects.order_by("pk").values())


def situacao(matricula):
    aluno = Aluno.objects.get(pk=matricula)
    return aluno.nome, aluno.turma, aluno.ativo


def confere_recusa(turma, lida, usuario, assinatura, erro=RegraDeCadastro, **opcoes):
    antes, importacoes = retrato(), Importacao.objects.count()
    with pytest.raises(erro) as captura:
        importar(turma, lida, usuario, assinatura, **opcoes)
    assert str(captura.value).strip()
    assert retrato() == antes
    assert Importacao.objects.count() == importacoes


# Gravação


def test_ca01_turma_vazia_todos_ficam_ativos_e_ha_uma_importacao(turma, usuario):
    lida = planilha(("0001", "Aluna Exemplo Dantas"), ("ab02", "Aluno Exemplo Lima"))

    importacao = importar(turma, lida, usuario)

    assert situacao("0001") == ("Aluna Exemplo Dantas", turma, True)
    assert situacao("ab02") == ("Aluno Exemplo Lima", turma, True)
    assert Aluno.objects.count() == 2
    gravada = Importacao.objects.get()
    assert importacao == gravada
    assert (gravada.turma, gravada.modelo, gravada.usuario) == (turma, MODELO, usuario)
    assert gravada.totais == totais(novos=2)


def test_ca02_a_mesma_planilha_de_novo_nao_muda_nenhum_aluno(turma, outra, usuario):
    criar(outra, ("0003", "Aluno Exemplo Gomes"))
    criar(turma, ("0004", "Nome Antigo"))
    lida = planilha(*pares(4))
    importar(turma, lida, usuario)
    antes = retrato()

    previa = previa_de(turma, lida)
    assert separados(previa) == {"sem_mudanca": ["0001", "0002", "0003", "0004"]}
    segunda = importar(turma, lida, usuario)

    assert retrato() == antes
    assert Importacao.objects.count() == 2
    assert segunda.totais == totais(sem_mudanca=4)


@pytest.fixture
def cenario(turma, outra):
    """Um aluno de cada categoria. Devolve a planilha."""
    criar(outra, ("0002", "Aluno Exemplo Dois"))
    criar(turma, ("0003", "Aluno Exemplo Três"), ativo=False)
    criar(turma, ("0004", "Nome Antigo"), ("0005", "Aluno Exemplo Cinco"))
    # Mais dois que ficam, para o inativado não passar de 30%.
    criar(turma, ("0006", "Aluno Exemplo Seis"), *pares(2, inicio=7))
    return planilha(
        ("0001", "Aluno Exemplo Um"),
        ("0002", "Aluno Exemplo Dois"),
        ("0003", "Aluno Exemplo Três"),
        ("0004", "Aluno Exemplo Quatro"),
        ("0005", "Aluno Exemplo Cinco"),
        *pares(2, inicio=7),
    )


def test_ca03_a_previa_separa_e_a_gravacao_reflete_cada_um(turma, usuario, cenario):
    previa = previa_de(turma, cenario)

    assert separados(previa) == {
        "novos": ["0001"],
        "de_outra_turma": ["0002"],
        "reativados": ["0003"],
        "atualizados": ["0004"],
        "sem_mudanca": ["0005", "0007", "0008"],
        "inativados": ["0006"],
    }
    assert previa.alerta_inativos is False
    assert [aluno.nome for aluno in previa.novos] == ["Aluno Exemplo Um"]
    assert [aluno.nome for aluno in previa.inativados] == ["Aluno Exemplo Seis"]

    importacao = importar(turma, cenario, usuario, previa.assinatura)

    assert situacao("0001") == ("Aluno Exemplo Um", turma, True)
    assert situacao("0002") == ("Aluno Exemplo Dois", turma, True)
    assert situacao("0003") == ("Aluno Exemplo Três", turma, True)
    assert situacao("0004") == ("Aluno Exemplo Quatro", turma, True)
    assert situacao("0005") == ("Aluno Exemplo Cinco", turma, True)
    assert situacao("0006") == ("Aluno Exemplo Seis", turma, False)
    assert importacao.totais == totais(
        novos=1,
        de_outra_turma=1,
        reativados=1,
        atualizados=1,
        sem_mudanca=3,
        inativados=1,
    )


@pytest.mark.parametrize(
    ("na_mesma_turma", "ativo", "categoria"),
    [
        (False, True, "de_outra_turma"),
        (False, False, "de_outra_turma"),
        (True, False, "reativados"),
        (True, True, "atualizados"),
    ],
)
def test_ca03_quem_cabe_em_varias_categorias_fica_na_primeira(
    turma, outra, usuario, na_mesma_turma, ativo, categoria
):
    criar(turma if na_mesma_turma else outra, ("0001", "Nome Antigo"), ativo=ativo)
    lida = planilha(("0001", "Aluna Exemplo Dantas"))

    assert separados(previa_de(turma, lida)) == {categoria: ["0001"]}
    importar(turma, lida, usuario)

    assert situacao("0001") == ("Aluna Exemplo Dantas", turma, True)


def test_ca03_inativo_da_turma_fora_da_planilha_nao_conta(turma, usuario):
    criar(turma, ("0009", "Aluno Exemplo Nove"), ativo=False)
    lida = planilha(("0001", "Aluna Exemplo Dantas"))

    assert separados(previa_de(turma, lida)) == {"novos": ["0001"]}
    importar(turma, lida, usuario)

    assert situacao("0009") == ("Aluno Exemplo Nove", turma, False)


def test_ca04_quem_nao_veio_fica_inativo_e_so_nesta_turma(turma, outra, usuario):
    criar(turma, *pares(5))
    criar(outra, ("0050", "Aluno Exemplo Cinquenta"))

    importar(turma, planilha(*pares(4)), usuario)

    assert situacao("0005") == ("Aluno Exemplo 5", turma, False)
    assert situacao("0050") == ("Aluno Exemplo Cinquenta", outra, True)
    assert Aluno.objects.filter(turma=turma, ativo=True).count() == 4


@pytest.mark.parametrize(
    ("ativos", "faltam", "alerta"),
    [(10, 3, False), (10, 4, True), (20, 6, False), (20, 7, True), (3, 1, True), (1, 1, True)],
)
def test_ca05_alerta_so_acima_de_30_por_cento(turma, outra, ativos, faltam, alerta):
    criar(turma, *pares(ativos))
    # Nada disto entra na conta: inativos da turma, novos e quem vem de outra.
    criar(turma, *pares(5, inicio=100), ativo=False)
    criar(outra, *pares(5, inicio=200))
    vieram = pares(ativos)[faltam:] + pares(5, inicio=200) + pares(5, inicio=300)

    previa = previa_de(turma, planilha(*vieram))

    assert len(previa.inativados) == faltam
    assert previa.alerta_inativos is alerta


def test_ca05_turma_vazia_nao_alerta(turma):
    assert previa_de(turma, planilha(*pares(2))).alerta_inativos is False


def test_ca05_com_alerta_so_grava_com_a_segunda_confirmacao(turma, usuario):
    criar(turma, *pares(10))
    lida = planilha(*pares(6))
    assinatura = previa_de(turma, lida).assinatura

    confere_recusa(turma, lida, usuario, assinatura)
    confere_recusa(turma, lida, usuario, assinatura, confirmou_inativos=False)

    importacao = importar(turma, lida, usuario, assinatura, confirmou_inativos=True)
    assert importacao.totais == totais(sem_mudanca=6, inativados=4)
    assert Aluno.objects.filter(turma=turma, ativo=True).count() == 6
    assert Aluno.objects.count() == 10


def test_ca05_sem_alerta_nao_pede_a_segunda_confirmacao(turma, usuario):
    criar(turma, *pares(10))

    importacao = importar(turma, planilha(*pares(7)), usuario)

    assert importacao.totais == totais(sem_mudanca=7, inativados=3)


@pytest.mark.parametrize(
    ("tabela", "quando"),
    [
        ("cadastros_aluno", "NEW.matricula = '0001'"),
        ("cadastros_aluno", "NEW.matricula = '0002'"),
        ("cadastros_aluno", "NEW.matricula = '0006'"),
        ("cadastros_importacao", "TRUE"),
    ],
    ids=["no-novo", "no-movido", "no-inativado", "no-historico"],
)
def test_ca06_erro_no_meio_da_gravacao_nao_muda_nada(
    turma, usuario, cenario, tabela, quando, erros_do_banco
):
    """O erro vem do banco, para valer em qualquer ordem de gravação."""
    assinatura = previa_de(turma, cenario).assinatura
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(
            "CREATE FUNCTION falhar() RETURNS trigger LANGUAGE plpgsql AS"
            " $$ BEGIN RAISE EXCEPTION 'falha de teste'; END $$"
        )
        cursor.execute(
            f"CREATE TRIGGER falhar BEFORE INSERT OR UPDATE ON {tabela}"
            f" FOR EACH ROW WHEN ({quando}) EXECUTE FUNCTION falhar()"
        )

    confere_recusa(turma, cenario, usuario, assinatura, erro=DatabaseError)

    assert len(erros_do_banco) == 1
    erros_do_banco.clear()


# Assinatura


def mudar_aluno(matricula, **campos):
    assert Aluno.objects.filter(pk=matricula).update(**campos) == 1


def inativar_outro(turma):
    """Os mesmos totais, com outra pessoa inativada."""
    mudar_aluno("0006", ativo=False)
    criar(turma, ("0099", "Aluno Exemplo Extra"))


def mudar_a_origem(turma):
    """A prévia mostra de onde o aluno vem."""
    mudar_aluno("0002", turma=Turma.objects.create(curso=turma.curso, nome="4º ano"))


@pytest.mark.parametrize(
    "mudar",
    [
        lambda turma, outra: criar(turma, ("0001", "Aluno Exemplo Um")),
        lambda turma, outra: criar(outra, ("0001", "Aluno Exemplo Um")),
        lambda turma, outra: criar(turma, ("0099", "Aluno Exemplo Extra")),
        lambda turma, outra: mudar_aluno("0005", nome="Outro Nome"),
        lambda turma, outra: mudar_aluno("0005", ativo=False),
        lambda turma, outra: mudar_aluno("0005", turma=outra),
        lambda turma, outra: mudar_aluno("0002", turma=turma),
        lambda turma, outra: mudar_aluno("0006", ativo=False),
        lambda turma, outra: inativar_outro(turma),
        lambda turma, outra: mudar_a_origem(turma),
    ],
    ids=[
        "novo-ja-incluido",
        "novo-incluido-em-outra",
        "mais-um-na-turma",
        "nome-corrigido",
        "inativado",
        "mudou-de-turma",
        "ja-chegou-a-turma",
        "inativado-antes",
        "mesmos-totais",
        "outra-origem",
    ],
)
def test_ca07_banco_mudou_desde_a_previa_nada_e_gravado(
    turma, outra, usuario, cenario, mudar
):
    antiga = previa_de(turma, cenario).assinatura

    mudar(turma, outra)

    nova = previa_de(turma, cenario).assinatura
    assert nova != antiga
    confere_recusa(turma, cenario, usuario, antiga, confirmou_inativos=True)
    importar(turma, cenario, usuario, nova, confirmou_inativos=True)


@pytest.mark.parametrize("ativo", [True, False], ids=["inativado", "reativado"])
def test_ca13_situacao_em_outra_turma_mudou_desde_a_previa(turma, outra, usuario, ativo):
    aluno = ("0001", "Aluna Exemplo Dantas")
    criar(outra, aluno, ativo=ativo)
    lida = planilha(aluno)
    antiga = previa_de(turma, lida).assinatura

    alterar_aluno(Aluno.objects.get(), nome=aluno[1], turma=outra, ativo=not ativo)

    confere_recusa(turma, lida, usuario, antiga)
    importar(turma, lida, usuario)
    assert situacao("0001") == ("Aluna Exemplo Dantas", turma, True)


def test_ca13_a_previa_diz_quem_vem_de_outra_turma_e_estava_inativo(turma, outra):
    criar(outra, ("0001", "Aluno Exemplo 1"))
    criar(outra, ("0002", "Aluno Exemplo 2"), ativo=False)

    previa = previa_de(turma, planilha(*pares(2)))

    assert separados(previa) == {"de_outra_turma": ["0001", "0002"]}
    estavam = {aluno.matricula: aluno.estava_inativo for aluno in previa.de_outra_turma}
    assert estavam == {"0001": False, "0002": True}


def test_ca13_cada_mudanca_de_nome_turma_ou_situacao_aparece_na_previa(turma, outra):
    """O mesmo aluno em cada situação de partida: são oito mudanças diferentes.

    Duas assinaturas iguais seriam uma mudança que a prévia não mostra.
    """
    criar(turma, ("0001", "Aluno Exemplo 1"))
    assinaturas = {}
    for partida in product([turma, outra], [True, False], ["Aluno Exemplo 1", "Nome Antigo"]):
        mudar_aluno("0001", **dict(zip(("turma", "ativo", "nome"), partida, strict=True)))
        assinatura = previa_de(turma, planilha(*pares(1))).assinatura
        assinaturas.setdefault(assinatura, []).append((partida[0].nome, *partida[1:]))

    assert [iguais for iguais in assinaturas.values() if len(iguais) > 1] == []


def test_ca07_mudanca_que_nao_afeta_a_previa_nao_atrapalha(turma, outra, usuario, cenario):
    antiga = previa_de(turma, cenario).assinatura

    criar(outra, ("0099", "Aluno Exemplo Extra"))

    assert previa_de(turma, cenario).assinatura == antiga
    importar(turma, cenario, usuario, antiga)


def test_ca07_a_assinatura_usada_nao_serve_de_novo(turma, usuario, cenario):
    assinatura = previa_de(turma, cenario).assinatura
    importar(turma, cenario, usuario, assinatura)

    confere_recusa(turma, cenario, usuario, assinatura)


@pytest.mark.parametrize(
    "adulterar",
    [
        lambda certa: "",
        lambda certa: certa + "0",
        lambda certa: certa[:-1],
        lambda certa: certa[::-1],
        lambda certa: "assinatura inválida",
    ],
    ids=["vazia", "a-mais", "a-menos", "invertida", "com-acento"],
)
def test_contrato_assinatura_adulterada_e_recusada(turma, usuario, adulterar):
    lida = planilha(*pares(2))
    certa = previa_de(turma, lida).assinatura
    assert isinstance(certa, str)

    confere_recusa(turma, lida, usuario, adulterar(certa))


def test_contrato_assinatura_de_outra_turma_e_recusada(turma, outra, usuario):
    # As duas estão vazias: só a turma diferencia as prévias.
    lida = planilha(*pares(2))

    confere_recusa(turma, lida, usuario, previa_de(outra, lida).assinatura)


@pytest.mark.parametrize(
    "diferente",
    [
        [("0001", "Aluno Exemplo 1"), ("0003", "Aluno Exemplo 2")],
        [("0001", "Aluno Exemplo 1"), ("0002", "Outro Nome")],
    ],
    ids=["matricula", "nome"],
)
def test_contrato_assinatura_de_outra_planilha_e_recusada(turma, usuario, diferente):
    assinatura = previa_de(turma, planilha(*diferente)).assinatura

    confere_recusa(turma, planilha(*pares(2)), usuario, assinatura)


def test_ca08_a_previa_nao_grava_nada(turma, cenario):
    antes = retrato()

    with CaptureQueriesContext(connection) as consultas:
        previa_de(turma, cenario)

    assert retrato() == antes
    assert not Importacao.objects.exists()
    comandos = {consulta["sql"].split()[0].upper() for consulta in consultas}
    assert not comandos & {"INSERT", "UPDATE", "DELETE"}


# Recusas


def test_ca10_turma_da_planilha_diferente_da_escolhida(turma, usuario):
    certa = planilha(*pares(2), turma="2º ano")
    errada = planilha(*pares(2), turma="3º ano")

    with pytest.raises(PlanilhaInvalida) as captura:
        previa_de(turma, errada)
    assert captura.value.erros

    # Mesmo com a assinatura certa, a gravação confere de novo.
    assinatura = previa_de(turma, certa).assinatura
    confere_recusa(turma, errada, usuario, assinatura, erro=PlanilhaInvalida)


def test_ca10_turma_da_planilha_igual_a_escolhida_e_aceita(turma, usuario):
    importar(turma, planilha(*pares(2), turma="2º ano"), usuario)

    assert Aluno.objects.filter(turma=turma, ativo=True).count() == 2


def test_contrato_turma_inativa_e_recusada(turma, usuario):
    lida = planilha(*pares(2))
    assinatura = previa_de(turma, lida).assinatura
    Turma.objects.filter(pk=turma.pk).update(ativa=False)

    # `turma` ainda diz que está ativa: quem vale é o banco.
    confere_recusa(turma, lida, usuario, assinatura)


@pytest.mark.parametrize(
    ("ruim", "linha"),
    [
        ([("Zoraide", "Aluna Exemplo Dantas")], 4),
        ([("2025/01", "Aluna Exemplo Dantas")], 4),
        ([("2025-01", "Aluna Exemplo Dantas")], 4),
        ([("2025é", "Aluna Exemplo Dantas")], 4),
        ([("２０２５", "Aluna Exemplo Dantas")], 4),
        ([("ab12", "Aluna Exemplo Dantas"), ("AB12", "Zoraide Exemplo")], 5),
        ([("0012", "Zoraide " + "x" * 200)], 4),
    ],
    ids=[
        "so-letras",
        "barra",
        "traco",
        "acento",
        "numero-fora-do-ascii",
        "repetida-na-caixa",
        "nome-longo",
    ],
)
def test_contrato_linha_invalida_recusa_tudo_e_diz_a_linha(turma, usuario, ruim, linha):
    boas = pares(2)
    assinatura = previa_de(turma, planilha(*boas)).assinatura
    lida = planilha(*boas, *ruim)

    with pytest.raises(PlanilhaInvalida) as captura:
        previa_de(turma, lida)

    [mensagem] = captura.value.erros
    assert mensagem.startswith(f"Linha {linha}: ")
    # A matrícula só com letras pode ser um nome na coluna errada.
    assert "zoraide" not in mensagem.lower()
    confere_recusa(turma, lida, usuario, assinatura, erro=PlanilhaInvalida)


def test_contrato_todas_as_linhas_invalidas_aparecem_de_uma_vez(turma):
    lida = planilha(
        ("abc", "Aluno Exemplo Um"),
        ("0001", "Aluno Exemplo Dois"),
        ("2025.1", "Aluno Exemplo Três"),
    )

    with pytest.raises(PlanilhaInvalida) as captura:
        previa_de(turma, lida)

    assert [erro.split(":")[0] for erro in captura.value.erros] == ["Linha 2", "Linha 4"]


@pytest.mark.parametrize("gravada", ["ab12", "AB12", "aB12"])
@pytest.mark.parametrize("caso", ["igual", "nome", "inativo", "outra-turma"])
def test_contrato_matricula_que_so_muda_a_caixa_e_o_mesmo_aluno(
    turma, outra, usuario, gravada, caso
):
    criar(
        outra if caso == "outra-turma" else turma,
        (gravada, "Nome Antigo" if caso == "nome" else "Aluna Exemplo Dantas"),
        ativo=caso != "inativo",
    )
    lida = planilha(("Ab12", "Aluna Exemplo Dantas"))

    previa = previa_de(turma, lida)

    categoria = {
        "igual": "sem_mudanca",
        "nome": "atualizados",
        "inativo": "reativados",
        "outra-turma": "de_outra_turma",
    }[caso]
    assert list(separados(previa)) == [categoria]
    importar(turma, lida, usuario, previa.assinatura)
    assert Aluno.objects.count() == 1
    assert situacao(gravada) == ("Aluna Exemplo Dantas", turma, True)


def test_contrato_totais_so_tem_numeros(turma, usuario, cenario):
    importar(turma, cenario, usuario)

    gravados = Importacao.objects.get().totais
    assert set(gravados) == set(CATEGORIAS)
    assert {type(valor) for valor in gravados.values()} == {int}


# Virada do ano


@pytest.fixture
def virada(curso):
    """Para cada ano, a turma e a planilha do ano novo."""
    anos = {
        n: Turma.objects.create(curso=curso, nome=f"{n}º ano", ordem=n) for n in (1, 2, 3)
    }
    alunos = {n: pares(4, inicio=n * 100) for n in (0, 1, 2, 3)}
    for ano, turma in anos.items():
        criar(turma, *alunos[ano])
    # Quem estava no ano anterior passa. O 1º ano recebe só calouros.
    return {ano: (anos[ano], planilha(*alunos[ano - 1])) for ano in anos}


def confere_virada(virada):
    ativos = {
        ano: sorted(
            Aluno.objects.filter(turma=turma, ativo=True).values_list("pk", flat=True)
        )
        for ano, (turma, _) in virada.items()
    }
    assert ativos == {
        ano: [linha.matricula for linha in lida.linhas]
        for ano, (_, lida) in virada.items()
    }
    formados = Aluno.objects.filter(ativo=False)
    assert sorted(formados.values_list("pk", flat=True)) == ["0300", "0301", "0302", "0303"]


def test_contrato_virada_do_ultimo_ano_para_o_primeiro(virada, usuario):
    alertas, inativados = [], []
    for ano in (3, 2, 1):
        turma, lida = virada[ano]
        previa = previa_de(turma, lida)
        if previa.alerta_inativos:
            alertas.append(ano)
        inativados += [aluno.matricula for aluno in previa.inativados]
        importar(turma, lida, usuario, previa.assinatura, confirmou_inativos=ano == 3)
        # Em nenhum momento fica inativo quem só passou de ano.
        assert not Aluno.objects.filter(ativo=False, pk__lt="0300").exists()

    assert alertas == [3]
    assert sorted(inativados) == ["0300", "0301", "0302", "0303"]
    confere_virada(virada)


def test_contrato_virada_na_ordem_errada_alerta_e_se_corrige(virada, usuario):
    for ano in (1, 2, 3):
        turma, lida = virada[ano]
        previa = previa_de(turma, lida)
        assert previa.alerta_inativos is True
        importar(turma, lida, usuario, previa.assinatura, confirmou_inativos=True)

    confere_virada(virada)


# Consultas


def test_contrato_a_previa_nao_consulta_um_aluno_de_cada_vez(turma, outra):
    criar(turma, *pares(20))
    criar(turma, *pares(10, inicio=100), ativo=False)
    criar(outra, *pares(10, inicio=200))
    vieram = pares(10) + pares(10, inicio=100) + pares(10, inicio=200)
    lida = planilha(*vieram, *pares(10, inicio=300))
    assert len(lida.linhas) == 40

    with CaptureQueriesContext(connection) as consultas:
        previa = previa_de(turma, lida)
        # Se algo só for buscado ao ler, conta também.
        separados(previa)

    assert len(consultas) <= 5


# Spec 021: acento escrito de dois jeitos


@pytest.mark.parametrize("formas", [("NFC", "NFD"), ("NFD", "NFC")], ids="-".join)
def test_spec021_acento_escrito_de_outro_jeito_nao_e_mudanca(curso, usuario, formas):
    from cadastros.services import salvar_turma

    do_cadastro, da_planilha = (
        lambda texto, forma=forma: unicodedata.normalize(forma, texto) for forma in formas
    )
    turma = salvar_turma(
        curso=curso, nome=do_cadastro("Período Único"), ordem=1, ativa=True
    )
    incluir_aluno(matricula="0001", nome=do_cadastro("Aluna Exemplo Nóbrega"), turma=turma)
    antes = retrato()
    lida = planilha(
        ("0001", da_planilha("Aluna Exemplo Nóbrega")),
        turma=da_planilha("PERÍODO ÚNICO"),
    )

    assert separados(previa_de(turma, lida)) == {"sem_mudanca": ["0001"]}
    importar(turma, lida, usuario)

    assert retrato() == antes
