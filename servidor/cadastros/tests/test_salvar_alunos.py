"""Spec 011: regras para incluir e alterar aluno. Todos os dados são fictícios.

O que é novo é importado dentro das funções para cada critério falhar por si.
"""

import pytest
from django.db import IntegrityError, transaction

from cadastros.models import Aluno, Curso, Turma

pytestmark = pytest.mark.django_db

INVISIVEIS = [
    pytest.param("\x00", id="nul"),
    pytest.param("\x07", id="controle"),
    pytest.param("\u200b", id="largura-zero"),
    pytest.param("\u202e", id="inverte-texto"),
]


def incluir(**campos):
    from cadastros.services import incluir_aluno

    return incluir_aluno(**campos)


def alterar(aluno, **campos):
    from cadastros.services import alterar_aluno

    atuais = {"nome": aluno.nome, "turma": aluno.turma, "ativo": aluno.ativo}
    return alterar_aluno(aluno, **{**atuais, **campos})


def confere_recusa(funcao, *args, **campos):
    """A regra recusa, explica e não grava nada."""
    from cadastros.excecoes import RegraDeCadastro

    antes = retrato()
    with pytest.raises(RegraDeCadastro) as erro:
        funcao(*args, **campos)
    assert str(erro.value).strip()
    assert retrato() == antes


def retrato():
    return list(Aluno.objects.order_by("pk").values())


@pytest.fixture
def curso():
    return Curso.objects.create(nome="Curso Exemplo")


@pytest.fixture
def turma(curso):
    return Turma.objects.create(curso=curso, nome="Turma Exemplo")


@pytest.fixture
def outra(curso):
    return Turma.objects.create(curso=curso, nome="Outra Turma")


@pytest.fixture
def turma_inativa(curso):
    return Turma.objects.create(curso=curso, nome="Turma Encerrada", ativa=False)


def criar(turma, matricula="0012", nome="Aluno Exemplo Almeida", ativo=True):
    return Aluno.objects.create(matricula=matricula, nome=nome, turma=turma, ativo=ativo)


# Incluir


def test_ca03_incluir_grava_ativo_com_nome_limpo_e_zeros(turma):
    aluno = incluir(matricula="000123", nome="  Aluna   Exemplo Dantas ", turma=turma)

    assert isinstance(aluno, Aluno)
    assert aluno.pk == "000123"
    assert retrato() == [
        {
            "matricula": "000123",
            "nome": "Aluna Exemplo Dantas",
            "turma_id": turma.pk,
            "ativo": True,
        }
    ]


@pytest.mark.parametrize(
    ("digitada", "gravada"),
    [
        ("  0012 ", "0012"),
        ("00aBc9", "00aBc9"),
        ("9" * 30, "9" * 30),
        (" " + "9" * 30 + " ", "9" * 30),
    ],
    ids=["pontas", "caixa", "30", "30-com-pontas"],
)
def test_ca03_matricula_aceita(turma, digitada, gravada):
    incluir(matricula=digitada, nome="Aluno Exemplo Almeida", turma=turma)

    assert Aluno.objects.get().matricula == gravada


@pytest.mark.parametrize(
    "matricula",
    ["", "   ", "12 34", "12\t34", "12-34", "12/34", "12_34", "12ç4", "É123", "１２３", "12²", "9" * 31]
    # Sem número, poderia se confundir com um endereço.
    + ["novo", "importar", "ABC"],
)
def test_ca06_matricula_invalida_e_recusada(turma, matricula):
    confere_recusa(incluir, matricula=matricula, nome="Aluno Exemplo Almeida", turma=turma)


@pytest.mark.parametrize("invisivel", INVISIVEIS)
@pytest.mark.parametrize("posicao", ["meio", "fim"])
def test_ca06_matricula_com_caractere_invisivel_e_recusada(turma, invisivel, posicao):
    matricula = f"12{invisivel}34" if posicao == "meio" else f"1234{invisivel}"

    confere_recusa(incluir, matricula=matricula, nome="Aluno Exemplo Almeida", turma=turma)


@pytest.mark.parametrize("ativo", [True, False], ids=["ativo", "inativo"])
@pytest.mark.parametrize("digitada", ["00ab", " 00ab ", "00AB", "00Ab"])
def test_ca04_matricula_repetida_e_recusada(turma, outra, ativo, digitada):
    criar(turma, matricula="00ab", ativo=ativo)

    confere_recusa(incluir, matricula=digitada, nome="Aluna Exemplo Dantas", turma=outra)


def test_ca04_o_banco_recusa_matricula_que_so_muda_a_caixa(turma, outra):
    criar(turma, matricula="ab1")

    with pytest.raises(IntegrityError), transaction.atomic():
        criar(outra, matricula="AB1")

    assert Aluno.objects.get().pk == "ab1"


def test_ca04_zeros_a_esquerda_diferenciam_a_matricula(turma):
    criar(turma, matricula="0012")

    incluir(matricula="12", nome="Aluna Exemplo Dantas", turma=turma)

    assert set(Aluno.objects.values_list("pk", flat=True)) == {"0012", "12"}


def test_contrato_incluir_em_turma_inativa_e_recusado(turma_inativa):
    confere_recusa(
        incluir, matricula="0012", nome="Aluno Exemplo Almeida", turma=turma_inativa
    )


# Nome, ao incluir e ao alterar


def confere_nome_recusado(turma, nome):
    confere_recusa(incluir, matricula="0099", nome=nome, turma=turma)
    confere_recusa(alterar, criar(turma), nome=nome)


@pytest.mark.parametrize("nome", ["", "   ", "x" * 201], ids=["vazio", "espacos", "longo"])
def test_contrato_nome_vazio_ou_longo_e_recusado(turma, nome):
    confere_nome_recusado(turma, nome)


@pytest.mark.parametrize("invisivel", INVISIVEIS)
def test_contrato_nome_com_caractere_invisivel_e_recusado(turma, invisivel):
    confere_nome_recusado(turma, f"Aluno{invisivel} Exemplo")


def test_contrato_o_tamanho_do_nome_vale_depois_da_limpeza(turma):
    incluir(matricula="0012", nome="  " + "x" * 200 + "  ", turma=turma)

    assert Aluno.objects.get().nome == "x" * 200


# Alterar


def test_ca05_trocar_a_turma_e_o_nome(turma, outra):
    aluno = criar(turma)

    devolvido = alterar(aluno, nome="  Aluno  Exemplo   Barbosa ", turma=outra)

    assert devolvido.pk == "0012"
    lido = Aluno.objects.get()
    assert (lido.pk, lido.nome, lido.turma, lido.ativo) == (
        "0012",
        "Aluno Exemplo Barbosa",
        outra,
        True,
    )


def test_ca05_inativar_nao_apaga_e_reativar_volta(turma):
    aluno = criar(turma)

    alterar(aluno, ativo=False)
    lido = Aluno.objects.get()
    assert (lido.pk, lido.turma, lido.ativo) == ("0012", turma, False)

    alterar(lido, ativo=True)
    assert Aluno.objects.get().ativo is True


def test_contrato_mover_ativo_para_turma_inativa_e_recusado(turma, turma_inativa):
    confere_recusa(alterar, criar(turma), turma=turma_inativa)


def test_contrato_reativar_em_turma_inativa_e_recusado(turma_inativa):
    confere_recusa(alterar, criar(turma_inativa, ativo=False), ativo=True)


@pytest.mark.parametrize("ativo", [True, False], ids=["ativo", "inativo"])
def test_contrato_inativo_nao_vai_para_outra_turma_inativa(turma, turma_inativa, ativo):
    aluno = criar(turma, ativo=ativo)

    confere_recusa(alterar, aluno, turma=turma_inativa, ativo=False)


def test_contrato_inativo_sai_de_uma_turma_inativa_so_para_ativa(curso, turma, turma_inativa):
    aluno = criar(turma_inativa, ativo=False)
    encerrada = Turma.objects.create(curso=curso, nome="Outra Encerrada", ativa=False)

    confere_recusa(alterar, aluno, turma=encerrada)
    alterar(aluno, turma=turma)

    lido = Aluno.objects.get()
    assert (lido.turma, lido.ativo) == (turma, False)


def test_contrato_reativar_mudando_para_turma_ativa_e_aceito(turma, turma_inativa):
    alterar(criar(turma_inativa, ativo=False), turma=turma, ativo=True)

    lido = Aluno.objects.get()
    assert (lido.turma, lido.ativo) == (turma, True)


def test_contrato_inativo_de_turma_inativa_pode_ter_o_nome_corrigido(turma_inativa):
    alterar(criar(turma_inativa, ativo=False), nome="Aluno Exemplo Barbosa")

    lido = Aluno.objects.get()
    assert (lido.nome, lido.turma, lido.ativo) == (
        "Aluno Exemplo Barbosa",
        turma_inativa,
        False,
    )
