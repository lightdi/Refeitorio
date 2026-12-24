"""Spec 007: perfis, permissão das views e senha provisória. Dados fictícios.

O que é novo é importado dentro das funções para cada critério falhar por si.
"""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.core.handlers.exception import convert_exception_to_response
from django.http import HttpResponse

pytestmark = pytest.mark.django_db

GRUPOS = ["Cardápio", "Alunos"]


def criar_usuario(*grupos, **campos):
    usuario = get_user_model().objects.create_user(
        username="pessoa.exemplo", password="senha-ficticia-1", **campos
    )
    # get, e não get_or_create: os grupos têm de vir da migração.
    usuario.groups.set([Group.objects.get(name=nome) for nome in grupos])
    return get_user_model().objects.get(pk=usuario.pk)


def perfil_do_grupo(grupo):
    from contas import perfis

    return {"Cardápio": perfis.CARDAPIO, "Alunos": perfis.ALUNOS}[grupo]


@pytest.fixture
def chamar(rf):
    """Chama uma view protegida. Devolve a resposta e se a view chegou a rodar."""

    def _chamar(usuario, *perfis, metodo="get"):
        from contas.perfis import exige_perfil

        execucoes = []

        @exige_perfil(*perfis)
        def view(request, numero):
            execucoes.append(numero)
            return HttpResponse("conteudo protegido")

        requisicao = getattr(rf, metodo)("/pagina-exemplo/")
        requisicao.user = usuario
        # Como no Django de verdade: PermissionDenied vira resposta 403.
        resposta = convert_exception_to_response(lambda r: view(r, numero=7))(
            requisicao
        )
        return resposta, execucoes == [7]

    return _chamar


def confere_redirecionamento_para_entrar(resposta):
    assert resposta.status_code == 302
    destino = urlsplit(resposta["Location"])
    assert destino.path == "/entrar/"
    assert parse_qs(destino.query) == {"next": ["/pagina-exemplo/"]}


# Grupos


@pytest.mark.parametrize("grupo", GRUPOS)
def test_ca01_grupo_existe_uma_vez_no_banco_migrado(grupo):
    assert Group.objects.filter(name=grupo).count() == 1


# Senha provisória


def test_ca02_usuario_novo_nao_deve_trocar_a_senha():
    assert criar_usuario().deve_trocar_senha is False


def test_ca02_marca_de_trocar_a_senha_e_gravada():
    usuario = criar_usuario(deve_trocar_senha=True)

    assert usuario.deve_trocar_senha is True


# tem_perfil


@pytest.mark.parametrize("grupo", GRUPOS)
def test_ca03_usuario_com_os_dois_grupos_tem_cada_perfil(grupo):
    from contas.perfis import tem_perfil

    assert tem_perfil(criar_usuario(*GRUPOS), perfil_do_grupo(grupo)) is True


@pytest.mark.parametrize(("grupo", "outro"), [GRUPOS, GRUPOS[::-1]])
def test_ca03_usuario_com_um_grupo_tem_so_o_perfil_dele(grupo, outro):
    from contas.perfis import tem_perfil

    usuario = criar_usuario(grupo)

    assert tem_perfil(usuario, perfil_do_grupo(grupo)) is True
    assert tem_perfil(usuario, perfil_do_grupo(outro)) is False


@pytest.mark.parametrize("grupo", GRUPOS)
@pytest.mark.parametrize(
    ("campos", "esperado"),
    [
        pytest.param({}, False, id="sem-grupo"),
        pytest.param({"is_superuser": True}, True, id="superusuario"),
        pytest.param(
            {"is_superuser": True, "is_active": False},
            False,
            id="superusuario-inativo",
        ),
    ],
)
def test_ca04_perfil_de_quem_nao_tem_grupo(grupo, campos, esperado):
    from contas.perfis import tem_perfil

    assert tem_perfil(criar_usuario(**campos), perfil_do_grupo(grupo)) is esperado


@pytest.mark.parametrize("grupo", GRUPOS)
def test_ca04_usuario_inativo_nao_tem_perfil_mesmo_com_o_grupo(grupo):
    from contas.perfis import tem_perfil

    usuario = criar_usuario(*GRUPOS, is_active=False)

    assert tem_perfil(usuario, perfil_do_grupo(grupo)) is False


# exige_perfil(ALUNOS)


@pytest.mark.parametrize("metodo", ["get", "post"])
def test_ca05_anonimo_vai_para_entrar(chamar, metodo):
    resposta, rodou = chamar(
        AnonymousUser(), perfil_do_grupo("Alunos"), metodo=metodo
    )

    confere_redirecionamento_para_entrar(resposta)
    assert not rodou


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("grupos", [["Cardápio"], []], ids=["cardapio", "sem-perfil"])
def test_ca05_quem_nao_tem_o_perfil_recebe_403(chamar, grupos, metodo):
    resposta, rodou = chamar(
        criar_usuario(*grupos), perfil_do_grupo("Alunos"), metodo=metodo
    )

    assert resposta.status_code == 403
    assert not rodou


@pytest.mark.parametrize(
    ("grupos", "campos"),
    [
        pytest.param(["Alunos"], {}, id="alunos"),
        pytest.param(GRUPOS, {}, id="dois-perfis"),
        pytest.param([], {"is_superuser": True}, id="superusuario"),
    ],
)
def test_ca05_perfil_alunos_e_superusuario_entram(chamar, grupos, campos):
    resposta, rodou = chamar(
        criar_usuario(*grupos, **campos), perfil_do_grupo("Alunos")
    )

    assert resposta.status_code == 200
    assert resposta.content == b"conteudo protegido"
    assert rodou


@pytest.mark.parametrize("superusuario", [True, False])
def test_ca05_usuario_inativo_nao_entra(chamar, superusuario):
    usuario = criar_usuario("Alunos", is_active=False, is_superuser=superusuario)

    resposta, rodou = chamar(usuario, perfil_do_grupo("Alunos"))

    # O spec não diz se é 403 ou redirecionamento, só que ele nunca passa.
    assert resposta.status_code in (302, 403)
    assert not rodou


# exige_perfil()


def test_ca06_sem_argumentos_superusuario_entra(chamar):
    resposta, rodou = chamar(criar_usuario(is_superuser=True))

    assert resposta.status_code == 200
    assert rodou


@pytest.mark.parametrize(
    "grupos", [[], ["Cardápio"], ["Alunos"], GRUPOS], ids=lambda g: "+".join(g) or "sem"
)
def test_ca06_sem_argumentos_os_outros_recebem_403(chamar, grupos):
    resposta, rodou = chamar(criar_usuario(*grupos))

    assert resposta.status_code == 403
    assert not rodou


def test_ca06_sem_argumentos_anonimo_vai_para_entrar(chamar):
    resposta, rodou = chamar(AnonymousUser())

    confere_redirecionamento_para_entrar(resposta)
    assert not rodou


# Mais de um perfil: basta ter um


@pytest.mark.parametrize("grupo", GRUPOS)
def test_contrato_com_varios_perfis_basta_ter_um(chamar, grupo):
    from contas.perfis import ALUNOS, CARDAPIO, tem_perfil

    usuario = criar_usuario(grupo)
    resposta, rodou = chamar(usuario, CARDAPIO, ALUNOS)

    assert tem_perfil(usuario, CARDAPIO, ALUNOS) is True
    assert resposta.status_code == 200
    assert rodou
