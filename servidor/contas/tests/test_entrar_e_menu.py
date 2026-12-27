"""Spec 008: entrar, sair, trocar a senha e menu. Todos os dados são fictícios.

`contas.menu` é importado dentro das funções para cada critério falhar por si.
"""

import dataclasses
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.contrib.auth import get_user, get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.core.exceptions import PermissionDenied
from django.core.handlers.exception import convert_exception_to_response
from django.test import Client
from pytest_django.asserts import assertContains, assertTemplateUsed

pytestmark = pytest.mark.django_db

LOGIN = "pessoa.exemplo"
SENHA = "provisoria-ficticia-1"
SENHA_NOVA = "outra-chave-ficticia-2"
MENSAGEM_DE_ERRO = "Usuário ou senha incorretos."
DOIS_PERFIS = ["Cardápio", "Alunos"]


def criar_usuario(*grupos, **campos):
    usuario = get_user_model().objects.create_user(
        username=LOGIN, password=SENHA, first_name="Pessoa Exemplo Dantas", **campos
    )
    usuario.groups.set([Group.objects.get(name=nome) for nome in grupos])
    return usuario


def entrar(cliente, usuario=LOGIN, senha=SENHA, endereco="/entrar/", **outros):
    return cliente.post(endereco, {"usuario": usuario, "senha": senha, **outros})


def trocar_senha(cliente, atual=SENHA, nova=SENHA_NOVA, nova2=None):
    return cliente.post(
        "/senha/",
        {
            "senha_atual": atual,
            "senha_nova": nova,
            "senha_nova2": nova if nova2 is None else nova2,
        },
    )


def esta_dentro(cliente):
    """Lê a sessão, sem depender de nenhuma página."""
    requisicao = type("Requisicao", (), {"session": cliente.session})()
    return get_user(requisicao).is_authenticated


def confere_ida_para(resposta, caminho):
    assert resposta.status_code == 302
    destino = urlsplit(resposta["Location"])
    assert (destino.scheme, destino.netloc) == ("", "")
    assert destino.path == caminho


@pytest.fixture
def logado(client):
    """Cria a pessoa e devolve o cliente já com a sessão dela."""

    def _logado(*grupos, **campos):
        client.force_login(criar_usuario(*grupos, **campos))
        return client

    return _logado


# Entrar


def test_ca01_tela_de_entrar_abre_sem_login(client):
    assert client.get("/entrar/").status_code == 200


def test_ca01_usuario_e_senha_certos_vao_para_o_painel(client):
    criar_usuario()

    resposta = entrar(client)

    confere_ida_para(resposta, "/")
    assert esta_dentro(client)


def entrar_com_next(cliente, destino, onde):
    if onde == "campo":
        return entrar(cliente, next=destino)
    return entrar(cliente, endereco=f"/entrar/?{urlencode({'next': destino})}")


@pytest.mark.parametrize("onde", ["campo", "parametro"])
def test_ca01_next_interno_e_respeitado(client, onde):
    criar_usuario()

    resposta = entrar_com_next(client, "/senha/?origem=exemplo", onde)

    assert resposta.status_code == 302
    assert resposta["Location"] == "/senha/?origem=exemplo"
    assert esta_dentro(client)


@pytest.mark.parametrize("onde", ["campo", "parametro"])
@pytest.mark.parametrize(
    "destino",
    [
        "https://exemplo.invalid/",
        "//exemplo.invalid",
        "///exemplo.invalid",
        "\\\\exemplo.invalid",
        "http://testserver.exemplo.invalid/",
        "javascript:alert(1)",
        "",
    ],
)
def test_ca01_next_de_outro_site_ou_vazio_vai_para_o_painel(client, destino, onde):
    criar_usuario()

    resposta = entrar_com_next(client, destino, onde)

    assert resposta.status_code == 302
    assert resposta["Location"] == "/"
    assert esta_dentro(client)


def test_contrato_quem_ja_entrou_e_abre_entrar_vai_para_o_painel(logado):
    confere_ida_para(logado().get("/entrar/"), "/")


@pytest.mark.parametrize(
    ("campos", "usuario", "senha"),
    [
        pytest.param({}, "ninguem.exemplo", SENHA, id="inexistente"),
        pytest.param({"is_active": False}, LOGIN, SENHA, id="inativo"),
        pytest.param({}, LOGIN, "senha-errada-9", id="senha-errada"),
    ],
)
def test_ca02_recusa_com_a_mesma_mensagem_e_continua_de_fora(
    client, campos, usuario, senha
):
    criar_usuario(**campos)

    resposta = entrar(client, usuario, senha)

    assertContains(resposta, MENSAGEM_DE_ERRO, count=1)
    assert "inativ" not in resposta.content.decode().lower()
    assert not esta_dentro(client)


@pytest.mark.parametrize(
    ("usuario", "senha"), [("", ""), (LOGIN, ""), ("", SENHA)]
)
def test_ca02_campo_vazio_nao_entra(client, usuario, senha):
    criar_usuario()

    resposta = entrar(client, usuario, senha)

    assert resposta.status_code == 200
    assert not esta_dentro(client)


# Senha provisória


@pytest.mark.parametrize("metodo", ["get", "post"])
def test_ca03_senha_provisoria_leva_o_painel_para_a_troca(logado, metodo):
    cliente = logado(deve_trocar_senha=True)

    confere_ida_para(getattr(cliente, metodo)("/"), "/senha/")


def test_ca03_superusuario_com_senha_provisoria_tambem_troca(logado):
    cliente = logado(deve_trocar_senha=True, is_superuser=True)

    confere_ida_para(cliente.get("/"), "/senha/")


def test_ca03_abrir_entrar_com_senha_provisoria_termina_na_troca(logado):
    resposta = logado(deve_trocar_senha=True).get("/entrar/", follow=True)

    assert resposta.status_code == 200
    assert resposta.request["PATH_INFO"] == "/senha/"


def test_ca03_ao_entrar_com_senha_provisoria_termina_na_troca(client):
    criar_usuario(deve_trocar_senha=True)

    resposta = client.post(
        "/entrar/", {"usuario": LOGIN, "senha": SENHA}, follow=True
    )

    assert resposta.status_code == 200
    assert resposta.request["PATH_INFO"] == "/senha/"


def test_ca03_saude_continua_livre_com_senha_provisoria(logado):
    resposta = logado(deve_trocar_senha=True).get("/saude/")

    assert resposta.status_code == 200
    assert resposta.json() == {"situacao": "ok"}


def test_ca03_da_para_sair_com_senha_provisoria(logado):
    cliente = logado(deve_trocar_senha=True)

    confere_ida_para(cliente.post("/sair/"), "/entrar/")
    assert not esta_dentro(cliente)


def test_ca03_depois_de_trocar_a_sessao_continua_e_navega(logado):
    cliente = logado(deve_trocar_senha=True)

    confere_ida_para(trocar_senha(cliente), "/")

    usuario = get_user_model().objects.get()
    assert usuario.deve_trocar_senha is False
    assert usuario.check_password(SENHA_NOVA)
    assert esta_dentro(cliente)
    assert cliente.get("/").status_code == 200


def test_ca03_depois_de_trocar_so_a_senha_nova_entra(logado):
    trocar_senha(logado(deve_trocar_senha=True))

    antiga, nova = Client(), Client()
    assertContains(entrar(antiga), MENSAGEM_DE_ERRO)
    confere_ida_para(entrar(nova, senha=SENHA_NOVA), "/")
    assert not esta_dentro(antiga)


def test_contrato_quem_nao_tem_senha_provisoria_tambem_pode_trocar(logado):
    cliente = logado()

    assert cliente.get("/senha/").status_code == 200
    confere_ida_para(trocar_senha(cliente), "/")
    assert get_user_model().objects.get().check_password(SENHA_NOVA)
    assert esta_dentro(cliente)


def confere_troca_recusada(cliente, resposta):
    assert resposta.status_code == 200
    usuario = get_user_model().objects.get()
    assert usuario.check_password(SENHA)
    assert usuario.deve_trocar_senha is True
    confere_ida_para(cliente.get("/"), "/senha/")


def test_ca04_repetir_a_senha_provisoria_e_recusado(logado):
    cliente = logado(deve_trocar_senha=True)

    confere_troca_recusada(cliente, trocar_senha(cliente, nova=SENHA))


@pytest.mark.parametrize(
    "campos",
    [
        pytest.param({"atual": "senha-errada-9"}, id="atual-errada"),
        pytest.param({"atual": ""}, id="atual-vazia"),
        pytest.param({"nova": ""}, id="nova-vazia"),
        pytest.param({"nova2": "diferente-ficticia-3"}, id="repeticao-diferente"),
        pytest.param({"nova2": ""}, id="repeticao-vazia"),
        pytest.param({"nova": "xq7-kz"}, id="curta"),
        pytest.param({"nova": "8273645190"}, id="so-numeros"),
        pytest.param({"nova": "password123"}, id="comum"),
        pytest.param({"nova": "pessoa.exemplo1"}, id="parecida-com-o-usuario"),
    ],
)
def test_contrato_troca_invalida_e_recusada(logado, campos):
    cliente = logado(deve_trocar_senha=True)

    confere_troca_recusada(cliente, trocar_senha(cliente, **campos))


@pytest.mark.parametrize("metodo", ["get", "post"])
def test_contrato_anonimo_nao_abre_a_troca_de_senha(client, metodo):
    resposta = getattr(client, metodo)("/senha/")

    confere_ida_para(resposta, "/entrar/")
    assert parse_qs(urlsplit(resposta["Location"]).query) == {"next": ["/senha/"]}


# Sair


def test_ca05_get_em_sair_responde_405_e_nao_sai(logado):
    cliente = logado()

    assert cliente.get("/sair/").status_code == 405
    assert esta_dentro(cliente)


def test_ca05_post_em_sair_encerra_a_sessao(logado):
    cliente = logado()

    confere_ida_para(cliente.post("/sair/"), "/entrar/")
    assert not esta_dentro(cliente)
    confere_ida_para(cliente.get("/"), "/entrar/")


# CSRF


def test_contrato_entrar_exige_csrf():
    criar_usuario()
    cliente = Client(enforce_csrf_checks=True)

    assert cliente.get("/entrar/").status_code == 200
    assert entrar(cliente).status_code == 403
    assert not esta_dentro(cliente)

    codigo = cliente.cookies["csrftoken"].value
    confere_ida_para(entrar(cliente, csrfmiddlewaretoken=codigo), "/")
    assert esta_dentro(cliente)


def test_contrato_sair_exige_csrf():
    cliente = Client(enforce_csrf_checks=True)
    cliente.force_login(criar_usuario())

    assert cliente.get("/").status_code == 200
    assert cliente.post("/sair/").status_code == 403
    assert esta_dentro(cliente)

    codigo = cliente.cookies["csrftoken"].value
    resposta = cliente.post("/sair/", {"csrfmiddlewaretoken": codigo})
    confere_ida_para(resposta, "/entrar/")
    assert not esta_dentro(cliente)


# Menu


class LeitorDoMenu(HTMLParser):
    """Guarda (nome, url) de cada link dentro de <nav aria-label="Menu">."""

    def __init__(self):
        super().__init__()
        self.menus = 0
        self.links = []
        self._no_menu = False
        self._link = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "nav" and attrs.get("aria-label") == "Menu":
            self.menus += 1
            self._no_menu = True
        elif tag == "a" and self._no_menu:
            self._link = [attrs.get("href"), ""]

    def handle_data(self, data):
        if self._link:
            self._link[1] += data

    def handle_endtag(self, tag):
        if tag == "a" and self._link:
            self.links.append((" ".join(self._link[1].split()), self._link[0]))
            self._link = None
        elif tag == "nav":
            self._no_menu = False


def menu_da_pagina(resposta):
    assert resposta.status_code == 200
    leitor = LeitorDoMenu()
    leitor.feed(resposta.content.decode())
    assert leitor.menus == 1
    return leitor.links


def novo_item(modelo, **campos):
    """O contrato não diz se o item é dicionário, dataclass ou namedtuple."""
    if isinstance(modelo, dict):
        return {**modelo, **campos}
    if dataclasses.is_dataclass(modelo):
        return dataclasses.replace(modelo, **campos)
    return modelo._replace(**campos)


def nomes_e_urls(itens):
    return [
        (i["nome"], i["url"]) if isinstance(i, dict) else (i.nome, i.url)
        for i in itens
    ]


@pytest.fixture
def menu_ficticio(monkeypatch):
    from contas import menu
    from contas.perfis import ALUNOS, CARDAPIO

    perfis = {
        "Livre": None,
        "Pratos": (CARDAPIO,),
        "Turmas": (ALUNOS,),
        "Totais": (CARDAPIO, ALUNOS),
        "Pessoas": (),
    }
    itens = [
        novo_item(menu.MENU[0], nome=nome, url=f"/{nome.lower()}/", perfis=quem)
        for nome, quem in perfis.items()
    ]
    monkeypatch.setattr(menu, "MENU", itens)


PERFIS_E_ITENS = [
    pytest.param([], {}, ["Livre"], id="sem-perfil"),
    pytest.param(["Cardápio"], {}, ["Livre", "Pratos", "Totais"], id="cardapio"),
    pytest.param(["Alunos"], {}, ["Livre", "Turmas", "Totais"], id="alunos"),
    pytest.param(
        DOIS_PERFIS, {}, ["Livre", "Pratos", "Turmas", "Totais"], id="dois-perfis"
    ),
    pytest.param(
        [],
        {"is_superuser": True},
        ["Livre", "Pratos", "Turmas", "Totais", "Pessoas"],
        id="superusuario",
    ),
]


@pytest.mark.parametrize(("grupos", "campos", "esperados"), PERFIS_E_ITENS)
def test_ca06_itens_do_menu_de_cada_perfil(menu_ficticio, grupos, campos, esperados):
    from contas.menu import itens_do_menu

    itens = itens_do_menu(criar_usuario(*grupos, **campos))

    assert nomes_e_urls(itens) == [(nome, f"/{nome.lower()}/") for nome in esperados]


@pytest.mark.parametrize(("grupos", "campos", "esperados"), PERFIS_E_ITENS)
def test_ca06_pagina_mostra_so_os_itens_permitidos(
    menu_ficticio, logado, grupos, campos, esperados
):
    links = menu_da_pagina(logado(*grupos, **campos).get("/"))

    assert links == [(nome, f"/{nome.lower()}/") for nome in esperados]


def test_ca06_anonimo_nao_tem_item_no_menu(menu_ficticio):
    from contas.menu import itens_do_menu

    assert list(itens_do_menu(AnonymousUser())) == []


@pytest.mark.parametrize(
    ("grupos", "campos"),
    [
        pytest.param([], {}, id="sem-perfil"),
        pytest.param(["Cardápio"], {}, id="cardapio"),
        pytest.param(["Alunos"], {}, id="alunos"),
        pytest.param([], {"is_superuser": True}, id="superusuario"),
    ],
)
def test_ca06_painel_aparece_no_menu_de_todos(logado, grupos, campos):
    # Sem igualdade: os próximos specs acrescentam itens.
    assert ("Painel", "/") in menu_da_pagina(logado(*grupos, **campos).get("/"))


def test_ca06_neste_spec_quem_nao_tem_perfil_ve_so_o_painel(logado):
    assert menu_da_pagina(logado().get("/")) == [("Painel", "/")]


# Painel


def test_ca07_anonimo_no_painel_vai_para_entrar(client):
    confere_ida_para(client.get("/"), "/entrar/")


def test_ca07_quem_e_desativado_com_a_sessao_aberta_vai_para_entrar(logado):
    cliente = logado()
    assert cliente.get("/").status_code == 200

    get_user_model().objects.update(is_active=False)

    confere_ida_para(cliente.get("/"), "/entrar/")


@pytest.mark.parametrize(
    "grupos", [["Cardápio"], ["Alunos"], DOIS_PERFIS], ids="+".join
)
def test_contrato_painel_mostra_o_nome_e_os_perfis(logado, grupos):
    resposta = logado(*grupos).get("/")

    for texto in ("Pessoa Exemplo Dantas", *grupos):
        assertContains(resposta, texto)


# Páginas de erro


def test_contrato_pagina_404_e_a_do_sistema(client):
    resposta = client.get("/pagina-que-nao-existe/")

    assert resposta.status_code == 404
    assertTemplateUsed(resposta, "404.html")
    assert "Not Found" not in resposta.content.decode()


def test_contrato_pagina_403_e_a_do_sistema(rf):
    def view(request):
        raise PermissionDenied

    requisicao = rf.get("/pagina-exemplo/")
    requisicao.user = criar_usuario()

    resposta = convert_exception_to_response(view)(requisicao)

    assert resposta.status_code == 403
    texto = resposta.content.decode()
    assert "Forbidden" not in texto
    assert "<html" in texto.lower()
