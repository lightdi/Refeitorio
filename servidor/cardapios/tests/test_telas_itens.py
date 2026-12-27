"""Spec 029: telas dos itens do cardápio. Todos os dados são fictícios."""

import html
import re
import threading
import time
import unicodedata
from urllib.parse import urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection, transaction
from django.test import Client
from django.utils.html import strip_tags

from cardapios.models import Item

pytestmark = pytest.mark.django_db

LISTA = "/cardapio/itens/"
NOVO = "/cardapio/itens/novo/"
ROTAS = [LISTA, NOVO, "/cardapio/itens/{id}/"]


def cliente(*grupos, superusuario=False, **opcoes):
    usuario = get_user_model().objects.create_user(
        username="pessoa.exemplo", is_superuser=superusuario
    )
    usuario.groups.set([Group.objects.get(name=nome) for nome in grupos])
    navegador = Client(**opcoes)
    navegador.force_login(usuario)
    return navegador


@pytest.fixture
def cardapio():
    return cliente("Cardápio")


def formulario(nome, principal=False, ativo=True):
    # Caixa desmarcada não é enviada.
    dados = {"nome": nome}
    if principal:
        dados["principal"] = "on"
    if ativo:
        dados["ativo"] = "on"
    return dados


def endereco(item):
    return f"{LISTA}{item.pk}/"


def conteudo(resposta):
    assert resposta.status_code == 200
    return html.unescape(resposta.content.decode())


def texto(resposta):
    return html.unescape(strip_tags(conteudo(resposta).replace("<", " <")))


def confere_volta_a_lista(resposta):
    assert resposta.status_code == 302
    assert urlsplit(resposta["Location"]).path == LISTA


def retrato():
    return list(Item.objects.order_by("pk").values())


# CA-04: permissão


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS)
@pytest.mark.parametrize("grupos", [["Alunos"], []], ids=["alunos", "sem-perfil"])
def test_ca04_sem_o_perfil_cardapio_recebe_403(grupos, rota, metodo):
    item = Item.objects.create(nome="Feijão exemplo")
    antes = retrato()

    resposta = getattr(cliente(*grupos), metodo)(
        rota.format(id=item.pk), formulario("Nome novo")
    )

    assert resposta.status_code == 403
    assert retrato() == antes


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS)
def test_ca04_anonimo_vai_para_entrar(rota, metodo):
    item = Item.objects.create(nome="Feijão exemplo")
    antes = retrato()

    resposta = getattr(Client(), metodo)(
        rota.format(id=item.pk), formulario("Nome novo")
    )

    assert resposta.status_code == 302
    assert urlsplit(resposta["Location"]).path == "/entrar/"
    assert retrato() == antes


@pytest.mark.parametrize("rota", ROTAS)
def test_ca04_superusuario_abre_os_itens(rota):
    item = Item.objects.create(nome="Feijão exemplo")

    resposta = cliente(superusuario=True).get(rota.format(id=item.pk))

    assert resposta.status_code == 200


@pytest.mark.parametrize("rota", [NOVO, "/cardapio/itens/{id}/"])
def test_contrato_item_sem_o_codigo_do_csrf_e_recusado(rota):
    item = Item.objects.create(nome="Feijão exemplo")
    antes = retrato()
    navegador = cliente("Cardápio", enforce_csrf_checks=True)

    resposta = navegador.post(rota.format(id=item.pk), formulario("Nome novo"))

    assert resposta.status_code == 403
    assert retrato() == antes


# Incluir, editar e inativar


@pytest.mark.parametrize("principal", [True, False])
def test_contrato_incluir_grava_o_nome_limpo_e_volta_a_lista(cardapio, principal):
    resposta = cardapio.post(NOVO, formulario("  Carne   moída ", principal=principal))

    confere_volta_a_lista(resposta)
    item = Item.objects.get()
    assert (item.nome, item.principal, item.ativo) == ("Carne moída", principal, True)


def test_contrato_editar_altera_o_mesmo_item(cardapio):
    item = Item.objects.create(nome="Feijão exemplo")
    assert "Feijão exemplo" in conteudo(cardapio.get(endereco(item)))

    resposta = cardapio.post(endereco(item), formulario("Frango assado", principal=True))

    confere_volta_a_lista(resposta)
    assert retrato() == [
        {"id": item.pk, "nome": "Frango assado", "principal": True, "ativo": True}
    ]


def test_contrato_inativo_nao_e_apagado_e_pode_voltar(cardapio):
    item = Item.objects.create(nome="Feijão exemplo")
    marcas = texto(cardapio.get(LISTA)).lower().count("inativ")

    confere_volta_a_lista(
        cardapio.post(endereco(item), formulario("Feijão exemplo", ativo=False))
    )

    assert Item.objects.get(pk=item.pk).ativo is False
    pagina = texto(cardapio.get(LISTA))
    assert "Feijão exemplo" in pagina
    assert pagina.lower().count("inativ") > marcas

    confere_volta_a_lista(cardapio.post(endereco(item), formulario("Feijão exemplo")))
    assert Item.objects.get(pk=item.pk).ativo is True


@pytest.mark.parametrize(
    "nome", ["", "   ", "x" * 101, "Arroz\0"], ids=["vazio", "espacos", "longo", "nulo"]
)
def test_contrato_nome_invalido_e_recusado_na_tela(cardapio, nome):
    item = Item.objects.create(nome="Feijão exemplo")
    antes = retrato()

    for rota in (NOVO, endereco(item)):
        assert cardapio.post(rota, formulario(nome)).status_code == 200

    assert retrato() == antes


def test_contrato_nome_de_100_letras_e_aceito(cardapio):
    confere_volta_a_lista(cardapio.post(NOVO, formulario("x" * 100)))

    assert Item.objects.get().nome == "x" * 100


def test_contrato_item_inexistente_da_404(cardapio):
    item = Item.objects.create(nome="Feijão exemplo")
    # Sem a rota, o 404 passaria à toa.
    assert cardapio.get(endereco(item)).status_code == 200

    outro = f"{LISTA}{item.pk + 999}/"
    assert cardapio.get(outro).status_code == 404
    assert cardapio.post(outro, formulario("Nome novo")).status_code == 404


def test_contrato_lista_leva_a_incluir_e_editar(cardapio):
    assert cardapio.get(LISTA).status_code == 200  # vazia
    item = Item.objects.create(nome="<b>Feijão</b>")

    resposta = cardapio.get(LISTA)

    links = set(re.findall(r'href="([^"]*)"', conteudo(resposta)))
    assert {NOVO, endereco(item)} <= links
    assert b"<b>Feij" not in resposta.content


# CA-03: item repetido


@pytest.mark.parametrize("ativo", [True, False], ids=["ativo", "inativo"])
@pytest.mark.parametrize("digitado", ["FEIJÃO CARIOCA", "feijão  carioca ", "Feijão carioca"])
def test_ca03_item_repetido_em_outra_caixa_e_recusado(cardapio, digitado, ativo):
    Item.objects.create(nome="Feijão carioca", ativo=ativo)
    outro = Item.objects.create(nome="Arroz")
    antes = retrato()

    for rota in (NOVO, endereco(outro)):
        pagina = conteudo(cardapio.post(rota, formulario(digitado)))
        assert "já existe" in pagina.lower()

    assert retrato() == antes


def test_ca03_item_pode_mudar_a_caixa_do_proprio_nome(cardapio):
    item = Item.objects.create(nome="feijão carioca")

    confere_volta_a_lista(cardapio.post(endereco(item), formulario("Feijão Carioca")))

    assert Item.objects.get().nome == "Feijão Carioca"


@pytest.mark.parametrize("digitado", ["Pão francês", "PÃO FRANCÊS"])
def test_ca03_item_com_o_acento_separado_da_letra_e_o_mesmo(cardapio, digitado):
    Item.objects.create(nome=unicodedata.normalize("NFC", "Pão francês"))
    outro = Item.objects.create(nome="Arroz")
    antes = retrato()
    separado = unicodedata.normalize("NFD", digitado)
    assert separado != digitado

    for rota in (NOVO, endereco(outro)):
        pagina = conteudo(cardapio.post(rota, formulario(separado)))
        assert "já existe" in pagina.lower()

    assert retrato() == antes


def test_ca03_acento_separado_e_gravado_junto_ao_incluir_e_ao_editar(cardapio):
    junto = unicodedata.normalize("NFC", "Pão francês")
    separado = unicodedata.normalize("NFD", junto)

    confere_volta_a_lista(cardapio.post(NOVO, formulario(separado)))
    item = Item.objects.get()
    assert item.nome == junto
    confere_volta_a_lista(cardapio.post(endereco(item), formulario(separado)))
    assert Item.objects.get().nome == junto

    # Na outra ordem: o primeiro veio separado, e o segundo, junto.
    assert "já existe" in conteudo(cardapio.post(NOVO, formulario(junto))).lower()


@pytest.mark.django_db(transaction=True)
def test_ca03_mesmo_item_ao_mesmo_tempo_da_mensagem():
    """O outro grava primeiro, mas só confirma quando o POST já está esperando por ele."""
    navegador = cliente(superusuario=True)
    assert navegador.get(NOVO).status_code == 200
    resultado = {}

    def enviar():
        try:
            resultado["resposta"] = navegador.post(NOVO, formulario("ITEM DISPUTADO"))
        except Exception as erro:  # noqa: BLE001 - o teste mostra o erro abaixo
            resultado["erro"] = erro
        finally:
            connection.close()

    envio = threading.Thread(target=enviar, daemon=True)
    with transaction.atomic(), connection.cursor() as cursor:
        Item.objects.create(nome="Item disputado")
        envio.start()
        limite = time.monotonic() + 10
        esperando = False
        while envio.is_alive() and not esperando and time.monotonic() < limite:
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted"
                " AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
            )
            esperando = cursor.fetchone()[0]
            time.sleep(0.02)
    envio.join(timeout=10)

    assert not envio.is_alive()
    assert "erro" not in resultado, repr(resultado.get("erro"))
    assert "já existe" in conteudo(resultado["resposta"]).lower()
    assert [item["nome"] for item in retrato()] == ["Item disputado"]


# Como se chega às telas


@pytest.mark.parametrize(
    ("grupos", "superusuario", "aparece"),
    [(["Cardápio"], False, True), ([], True, True), (["Alunos"], False, False), ([], False, False)],
    ids=["cardapio", "superusuario", "alunos", "sem-perfil"],
)
def test_ca04_itens_e_fotos_na_tela_do_cardapio_so_para_quem_pode(
    grupos, superusuario, aparece
):
    """O spec 030 tirou os dois do menu: quem leva a eles é a tela do cardápio."""
    navegador = cliente(*grupos, superusuario=superusuario)

    do_painel = set(re.findall(r'href="([^"]*)"', conteudo(navegador.get("/"))))
    tela = navegador.get("/cardapio/")

    assert ("/cardapio/" in do_painel) is aparece
    assert not {LISTA, "/cardapio/fotos/"} & do_painel
    if aparece:
        links = set(re.findall(r'href="([^"]*)"', conteudo(tela)))
        assert {LISTA, "/cardapio/fotos/"} <= links
    else:
        assert tela.status_code == 403
