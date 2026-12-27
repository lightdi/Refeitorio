"""Spec 010: regras de refeitórios, cursos e turmas. Todos os dados são fictícios.

O que é novo é importado dentro das funções para cada critério falhar por si.
"""

import re
import unicodedata

import pytest

from cadastros.models import Aluno, Curso, Refeitorio, Turma

pytestmark = pytest.mark.django_db

TIPOS = ["refeitorio", "curso", "turma"]
MODELOS = {"refeitorio": Refeitorio, "curso": Curso, "turma": Turma}


def salvar(tipo, objeto=None, **campos):
    from cadastros import services

    return getattr(services, f"salvar_{tipo}")(objeto, **campos)


def recusa(tipo, objeto=None, **campos):
    """Confere que a regra recusou e devolve a mensagem."""
    from cadastros.excecoes import RegraDeCadastro

    with pytest.raises(RegraDeCadastro) as erro:
        salvar(tipo, objeto, **campos)
    mensagem = str(erro.value)
    assert mensagem.strip()
    return mensagem


def campos_de(tipo, nome, curso=None):
    if tipo == "turma":
        curso = curso or Curso.objects.get_or_create(nome="Curso Exemplo")[0]
        return {"curso": curso, "nome": nome, "ordem": 1, "ativa": True}
    return {"nome": nome, "ativo": True}


def criar_alunos(turma, quantidade, ativo=True, prefixo="A"):
    Aluno.objects.bulk_create(
        Aluno(
            matricula=f"{prefixo}{turma.pk}-{n}",
            nome="Aluno Exemplo Almeida",
            turma=turma,
            ativo=ativo,
        )
        for n in range(quantidade)
    )


# Limpeza do nome


@pytest.mark.parametrize(
    ("texto", "limpo"),
    [
        ("  Informática   Integrado ", "Informática Integrado"),
        ("Informática", "Informática"),
        ("   ", ""),
        ("", ""),
    ],
)
def test_ca01_limpar_nome(texto, limpo):
    from cadastros.services import limpar_nome

    assert limpar_nome(texto) == limpo


def test_spec021_limpar_nome_junta_os_acentos_e_nao_troca_outros_simbolos():
    from cadastros.services import limpar_nome

    nome = unicodedata.normalize("NFC", "São Gonçalo, 1º ano ½")

    assert limpar_nome(unicodedata.normalize("NFD", nome)) == nome
    assert limpar_nome(nome) == nome


@pytest.mark.parametrize("tipo", TIPOS)
def test_ca01_nome_e_gravado_limpo_ao_criar(tipo):
    objeto = salvar(tipo, **campos_de(tipo, "  Informática   Integrado "))

    assert isinstance(objeto, MODELOS[tipo])
    assert MODELOS[tipo].objects.get(pk=objeto.pk).nome == "Informática Integrado"


@pytest.mark.parametrize("tipo", TIPOS)
def test_ca01_nome_e_gravado_limpo_ao_alterar(tipo):
    objeto = MODELOS[tipo].objects.create(**campos_de(tipo, "Exemplo Um"))

    salvo = salvar(tipo, objeto, **campos_de(tipo, "  Exemplo   Dois "))

    assert salvo.pk == objeto.pk
    assert MODELOS[tipo].objects.get().nome == "Exemplo Dois"


def test_contrato_salvar_turma_grava_todos_os_campos():
    curso = Curso.objects.create(nome="Curso Exemplo")

    turma = salvar("turma", curso=curso, nome="1º ano", ordem=7, ativa=False)

    lida = Turma.objects.get(pk=turma.pk)
    assert (lida.curso, lida.nome, lida.ordem, lida.ativa) == (curso, "1º ano", 7, False)


# Nome vazio, longo ou repetido


@pytest.mark.parametrize("nome", ["", "   "])
@pytest.mark.parametrize("tipo", TIPOS)
def test_contrato_nome_vazio_e_recusado(tipo, nome):
    recusa(tipo, **campos_de(tipo, nome))

    assert not MODELOS[tipo].objects.exists()


@pytest.mark.parametrize("tipo", TIPOS)
def test_contrato_nome_maior_que_o_campo_e_recusado(tipo):
    recusa(tipo, **campos_de(tipo, "x" * 101))

    assert not MODELOS[tipo].objects.exists()


@pytest.mark.parametrize("tipo", TIPOS)
def test_contrato_o_tamanho_do_nome_vale_depois_da_limpeza(tipo):
    salvar(tipo, **campos_de(tipo, "  " + "x" * 100 + "  "))

    assert MODELOS[tipo].objects.get().nome == "x" * 100


@pytest.mark.parametrize("ativo", [True, False], ids=["ativo", "inativo"])
@pytest.mark.parametrize("repetido", ["informática ", "INFORMÁTICA", " Informática"])
@pytest.mark.parametrize("tipo", TIPOS)
def test_ca02_nome_repetido_e_recusado(tipo, repetido, ativo):
    campos = campos_de(tipo, "Informática")
    campos["ativa" if tipo == "turma" else "ativo"] = ativo
    MODELOS[tipo].objects.create(**campos)

    mensagem = recusa(tipo, **campos_de(tipo, repetido))

    assert "já existe" in mensagem.lower()
    assert MODELOS[tipo].objects.get().nome == "Informática"


@pytest.mark.parametrize("formas", [("NFC", "NFD"), ("NFD", "NFC")], ids="-".join)
@pytest.mark.parametrize("nome", ["Informática", "INFORMÁTICA"])
@pytest.mark.parametrize("tipo", TIPOS)
def test_spec021_acento_escrito_de_outro_jeito_e_o_mesmo_nome(tipo, nome, formas):
    gravado = unicodedata.normalize(formas[0], "Informática")
    salvar(tipo, **campos_de(tipo, gravado))

    mensagem = recusa(tipo, **campos_de(tipo, unicodedata.normalize(formas[1], nome)))

    assert "já existe" in mensagem.lower()
    assert MODELOS[tipo].objects.count() == 1


@pytest.mark.parametrize("tipo", TIPOS)
def test_spec021_o_tamanho_do_nome_vale_com_os_acentos_juntos(tipo):
    salvar(tipo, **campos_de(tipo, unicodedata.normalize("NFD", "á" * 100)))

    assert len(MODELOS[tipo].objects.get().nome) == 100


@pytest.mark.parametrize("tipo", TIPOS)
def test_ca02_renomear_para_nome_de_outro_e_recusado(tipo):
    MODELOS[tipo].objects.create(**campos_de(tipo, "Exemplo Um"))
    outro = MODELOS[tipo].objects.create(**campos_de(tipo, "Exemplo Dois"))

    mensagem = recusa(tipo, outro, **campos_de(tipo, "exemplo  um"))

    assert "já existe" in mensagem.lower()
    assert MODELOS[tipo].objects.get(pk=outro.pk).nome == "Exemplo Dois"


@pytest.mark.parametrize("nome", ["Informática", "INFORMÁTICA"])
@pytest.mark.parametrize("tipo", TIPOS)
def test_ca02_renomear_para_o_proprio_nome_e_aceito(tipo, nome):
    objeto = MODELOS[tipo].objects.create(**campos_de(tipo, "Informática"))

    salvar(tipo, objeto, **campos_de(tipo, nome))

    assert MODELOS[tipo].objects.get().nome == nome


def test_ca03_mesma_turma_em_outro_curso_e_aceita():
    um = Curso.objects.create(nome="Curso Um")
    dois = Curso.objects.create(nome="Curso Dois")

    salvar("turma", **campos_de("turma", "1º ano", um))
    salvar("turma", **campos_de("turma", "1º ano", dois))

    assert set(Turma.objects.values_list("curso", "nome")) == {
        (um.pk, "1º ano"),
        (dois.pk, "1º ano"),
    }


# Inativar


def test_ca04_turma_com_aluno_ativo_nao_e_inativada():
    turma = Turma.objects.create(**campos_de("turma", "Turma Exemplo"))
    outra = Turma.objects.create(**campos_de("turma", "Outra Turma"))
    criar_alunos(turma, 3)
    criar_alunos(turma, 2, ativo=False, prefixo="I")
    criar_alunos(outra, 4)

    campos = {**campos_de("turma", "Nome Novo"), "ativa": False}
    mensagem = recusa("turma", turma, **campos)

    assert re.findall(r"\d+", mensagem) == ["3"]
    lida = Turma.objects.get(pk=turma.pk)
    assert lida.ativa is True
    assert lida.nome == "Turma Exemplo"


@pytest.mark.parametrize("inativos", [0, 2])
def test_ca04_turma_sem_aluno_ativo_e_inativada(inativos):
    turma = Turma.objects.create(**campos_de("turma", "Turma Exemplo"))
    criar_alunos(turma, inativos, ativo=False)

    salvar("turma", turma, **{**campos_de("turma", "Turma Exemplo"), "ativa": False})

    assert Turma.objects.get().ativa is False
    assert Aluno.objects.count() == inativos


def test_ca04_turma_com_aluno_ativo_pode_ser_renomeada():
    turma = Turma.objects.create(**campos_de("turma", "Turma Exemplo"))
    criar_alunos(turma, 1)

    salvar("turma", turma, **campos_de("turma", "Nome Novo"))

    assert Turma.objects.get().nome == "Nome Novo"


def test_ca05_curso_com_turma_ativa_nao_e_inativado():
    curso = Curso.objects.create(nome="Curso Exemplo")
    outro = Curso.objects.create(nome="Outro Curso")
    for nome, ativa in [("Turma A", True), ("Turma B", True), ("Turma C", False)]:
        Turma.objects.create(curso=curso, nome=nome, ativa=ativa)
    Turma.objects.create(curso=outro, nome="Turma A")

    mensagem = recusa("curso", curso, nome="Nome Novo", ativo=False)

    assert re.findall(r"\d+", mensagem) == ["2"]
    lido = Curso.objects.get(pk=curso.pk)
    assert lido.ativo is True
    assert lido.nome == "Curso Exemplo"


@pytest.mark.parametrize("com_turma_inativa", [True, False])
def test_ca05_curso_sem_turma_ativa_e_inativado(com_turma_inativa):
    curso = Curso.objects.create(nome="Curso Exemplo")
    if com_turma_inativa:
        Turma.objects.create(curso=curso, nome="Turma A", ativa=False)

    salvar("curso", curso, nome="Curso Exemplo", ativo=False)

    assert Curso.objects.get().ativo is False


@pytest.mark.parametrize("tipo", ["refeitorio", "curso"])
def test_contrato_inativo_pode_ser_reativado(tipo):
    objeto = MODELOS[tipo].objects.create(nome="Exemplo", ativo=False)

    salvar(tipo, objeto, nome="Exemplo", ativo=True)

    assert MODELOS[tipo].objects.get().ativo is True


def test_contrato_refeitorio_pode_ser_inativado():
    objeto = Refeitorio.objects.create(nome="Exemplo")

    salvar("refeitorio", objeto, nome="Exemplo", ativo=False)

    assert Refeitorio.objects.get().ativo is False


# Curso da turma


def test_contrato_turma_nova_exige_curso_ativo():
    curso = Curso.objects.create(nome="Curso Exemplo", ativo=False)

    recusa("turma", **campos_de("turma", "Turma Exemplo", curso))

    assert not Turma.objects.exists()


@pytest.mark.parametrize("curso_ativo", [True, False])
def test_contrato_turma_reativada_exige_curso_ativo(curso_ativo):
    curso = Curso.objects.create(nome="Curso Exemplo", ativo=curso_ativo)
    turma = Turma.objects.create(curso=curso, nome="Turma Exemplo", ativa=False)
    campos = campos_de("turma", "Turma Exemplo", curso)

    if curso_ativo:
        salvar("turma", turma, **campos)
    else:
        recusa("turma", turma, **campos)

    assert Turma.objects.get().ativa is curso_ativo


def test_contrato_turma_inativa_de_curso_inativo_pode_ser_renomeada():
    curso = Curso.objects.create(nome="Curso Exemplo", ativo=False)
    turma = Turma.objects.create(curso=curso, nome="Turma Exemplo", ativa=False)

    salvar("turma", turma, curso=curso, nome="Nome Novo", ordem=1, ativa=False)

    assert Turma.objects.get().nome == "Nome Novo"


def test_contrato_turma_ativa_nao_vai_para_curso_inativo():
    origem = Curso.objects.create(nome="Curso Exemplo")
    destino = Curso.objects.create(nome="Curso Encerrado", ativo=False)
    turma = Turma.objects.create(curso=origem, nome="1º ano", ordem=1)

    recusa("turma", turma, curso=destino, nome="1º ano", ordem=1, ativa=True)

    turma.refresh_from_db()
    assert turma.curso == origem


def test_contrato_turma_inativa_pode_ser_criada_em_curso_inativo():
    curso = Curso.objects.create(nome="Curso Encerrado", ativo=False)

    turma = salvar("turma", curso=curso, nome="1º ano", ordem=1, ativa=False)

    assert Turma.objects.get() == turma
