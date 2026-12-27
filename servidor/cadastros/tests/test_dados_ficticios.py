"""Spec 003: dados fictícios do servidor.

O serviço é importado dentro da fixture para cada critério falhar por si.
"""

import pytest
from django.core.management import CommandError, call_command, get_commands

from cadastros.models import Aluno, Curso, Refeitorio, Turma

pytestmark = pytest.mark.django_db

COMANDO = "gerar_dados_ficticios"
TOTAIS = {"refeitorios": 2, "cursos": 3, "turmas": 17, "alunos": 595}

# Constante TURMAS de docs/tela-aluno/prototipo-fonte.html.
TURMAS = {
    "Informática": ["1º ano", "2º ano", "3º ano"],
    "Agropecuária": ["1º A", "1º B", "2º A", "2º B", "3º A", "3º B"],
    "Educação Física": [f"{n}º período" for n in range(1, 9)],
}


@pytest.fixture
def depurar(settings):
    # O pytest-django desliga o DEBUG.
    settings.DEBUG = True


@pytest.fixture
def gerar(depurar):
    from cadastros.services import gerar_dados_ficticios

    return gerar_dados_ficticios


@pytest.fixture
def rodar_comando():
    # Comando inexistente também dá CommandError: sem isto, o CA-04 passaria à toa.
    assert COMANDO in get_commands(), f"o comando {COMANDO} não existe"
    return lambda: call_command(COMANDO)


def totais_no_banco():
    return {
        "refeitorios": Refeitorio.objects.count(),
        "cursos": Curso.objects.count(),
        "turmas": Turma.objects.count(),
        "alunos": Aluno.objects.count(),
    }


def retrato_do_banco():
    return {
        modelo.__name__: list(modelo.objects.order_by("pk").values())
        for modelo in (Refeitorio, Curso, Turma, Aluno)
    }


def criar_aluno_nao_ficticio(curso="Curso Exemplo", turma="Turma Exemplo", **campos):
    """Não fictício para o sistema (sem FICT), mas inventado como todo dado de teste."""
    turma = Turma.objects.create(curso=Curso.objects.create(nome=curso), nome=turma)
    dados = {"matricula": "000000000123", "nome": "Aluno Exemplo Almeida"} | campos
    return Aluno.objects.create(turma=turma, **dados)


# Totais e conteúdo


def test_ca01_comando_enche_o_banco_vazio(depurar, rodar_comando):
    rodar_comando()

    assert totais_no_banco() == TOTAIS


def test_ca01_servico_enche_o_banco_e_devolve_os_totais(gerar):
    assert gerar() == TOTAIS
    assert totais_no_banco() == TOTAIS


def test_ca01_refeitorios_sede_e_sao_goncalo(gerar):
    gerar()

    nomes = set(Refeitorio.objects.values_list("nome", flat=True))
    assert nomes == {"Sede", "São Gonçalo"}


def test_ca01_cursos_e_turmas_como_no_prototipo(gerar):
    gerar()

    criadas = {
        curso.nome: [turma.nome for turma in Turma.objects.filter(curso=curso)]
        for curso in Curso.objects.all()
    }
    assert criadas == TURMAS


def test_ca01_cada_turma_tem_35_alunos(gerar):
    gerar()

    por_turma = [Aluno.objects.filter(turma=turma).count() for turma in Turma.objects.all()]
    assert por_turma == [35] * 17


def test_contrato_totais_contam_o_que_ja_existia(gerar):
    criar_aluno_nao_ficticio()
    Refeitorio.objects.create(nome="Refeitório Exemplo")

    assert gerar() == {"refeitorios": 3, "cursos": 4, "turmas": 18, "alunos": 596}


# Repetição


def test_ca02_rodar_o_comando_de_novo_nao_muda_nada(depurar, rodar_comando):
    rodar_comando()
    antes = retrato_do_banco()

    rodar_comando()

    assert totais_no_banco() == TOTAIS
    assert retrato_do_banco() == antes


def test_ca02_servico_devolve_os_mesmos_totais_na_segunda_vez(gerar):
    gerar()
    antes = retrato_do_banco()

    assert gerar() == TOTAIS
    assert retrato_do_banco() == antes


def test_ca02_cadastros_que_ja_existiam_nao_se_repetem(gerar):
    sede = Refeitorio.objects.create(nome="Sede")
    curso = Curso.objects.create(nome="Informática")
    turma = Turma.objects.create(curso=curso, nome="1º ano")

    assert gerar() == TOTAIS
    assert Refeitorio.objects.get(nome="Sede").pk == sede.pk
    assert Turma.objects.get(curso=curso, nome="1º ano").pk == turma.pk


# Nomes e matrículas


def test_ca03_todo_aluno_e_reconhecivel_como_ficticio(gerar):
    gerar()

    alunos = list(Aluno.objects.values_list("matricula", "nome"))
    assert len(alunos) == 595
    assert [m for m, _ in alunos if not m.startswith("FICT")] == []
    assert [nome for _, nome in alunos if "Exemplo" not in nome] == []


def test_ca03_nome_segue_o_padrao_do_contrato(gerar):
    gerar()

    assert Aluno.objects.count() == 595
    fora_do_padrao = Aluno.objects.exclude(nome__regex=r"^Alun[oa] Exemplo \S")
    assert list(fora_do_padrao.values_list("nome", flat=True)) == []


# DEPURAR desligado


def test_ca04_sem_depurar_o_comando_falha_e_o_banco_continua_vazio(
    settings, rodar_comando
):
    settings.DEBUG = False

    with pytest.raises(CommandError):
        rodar_comando()

    assert set(totais_no_banco().values()) == {0}


def test_ca04_sem_depurar_o_que_ja_existia_nao_muda(settings, rodar_comando):
    settings.DEBUG = False
    criar_aluno_nao_ficticio()
    antes = retrato_do_banco()

    with pytest.raises(CommandError):
        rodar_comando()

    assert retrato_do_banco() == antes


# Aluno que não é fictício


@pytest.mark.parametrize("ativo", [True, False])
@pytest.mark.parametrize(
    ("curso", "turma"),
    [("Curso Exemplo", "Turma Exemplo"), ("Informática", "1º ano")],
    ids=["turma_propria", "turma_do_prototipo"],
)
def test_ca05_aluno_nao_ficticio_nao_e_alterado(gerar, curso, turma, ativo):
    aluno = criar_aluno_nao_ficticio(curso, turma, ativo=ativo)
    antes = Aluno.objects.filter(pk=aluno.pk).values().get()

    gerar()

    assert Aluno.objects.filter(pk__startswith="FICT").exists()
    assert Aluno.objects.filter(pk=aluno.pk).values().get() == antes
