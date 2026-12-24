"""Spec 009: cadastro de usuários. Todos os dados são fictícios.

`contas.services` e `contas.excecoes` são importados dentro das funções para cada
critério falhar por si. A disputa entre superusuários está em `test_disputa.py`.
"""

import logging
import random
from html.parser import HTMLParser
from urllib.parse import urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils.html import escape
from pytest_django.asserts import assertContains, assertNotContains

pytestmark = pytest.mark.django_db

SENHA = "chave-ficticia-antiga-1"
DOIS_PERFIS = ["Cardápio", "Alunos"]
NOVA = {"nome": "Pessoa Exemplo Dantas", "login": "pessoa.exemplo"}


@pytest.fixture(autouse=True)
def senhas_rapidas(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def pessoa(login, *grupos, nome="Pessoa Exemplo Dantas", **campos):
    usuario = get_user_model().objects.create_user(
        username=login, password=SENHA, first_name=nome, **campos
    )
    usuario.groups.set([Group.objects.get(name=grupo) for grupo in grupos])
    return usuario


def do_banco(usuario):
    return get_user_model().objects.get(pk=usuario.pk)


def perfis_de(usuario):
    return set(usuario.groups.values_list("name", flat=True))


def retrato(usuario):
    """O que uma alteração recusada não pode mudar."""
    lido = do_banco(usuario)
    return {
        "nome": lido.first_name,
        "login": lido.username,
        "perfis": perfis_de(lido),
        "superusuario": lido.is_superuser,
        "ativo": lido.is_active,
        "senha": lido.password,
        "deve_trocar": lido.deve_trocar_senha,
    }


def cliente_de(usuario):
    cliente = Client()
    cliente.force_login(usuario)
    return cliente


@pytest.fixture
def chefe():
    return pessoa("chefe.exemplo", nome="Chefe Exemplo Lima", is_superuser=True)


@pytest.fixture
def cliente(chefe):
    """Cliente com a sessão do superusuário."""
    return cliente_de(chefe)


def dados(nome="Pessoa Exemplo Dantas", perfis=(), **marcados):
    """Formulário como o navegador envia: caixa desmarcada não vai."""
    return {
        "nome": nome,
        "perfis": list(perfis),
        **{campo: "on" for campo, valor in marcados.items() if valor},
    }


def confere_ida_para(resposta, caminho):
    assert resposta.status_code == 302
    assert urlsplit(resposta["Location"]).path == caminho


class LeitorDaPagina(HTMLParser):
    """Guarda as palavras visíveis, os links e o que está preenchido em cada campo."""

    def __init__(self, resposta):
        super().__init__()
        self.palavras = set()
        self.links = set()
        self.campos = {}
        self._select = None
        self.feed(resposta.content.decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.links.add(attrs.get("href"))
        elif tag == "select":
            self._select = attrs.get("name")
        elif tag == "option" and "selected" in attrs:
            self._guarda(self._select, attrs.get("value"))
        elif tag == "input":
            self.palavras.add(attrs.get("value") or "")
            marcavel = attrs.get("type") in ("checkbox", "radio")
            if not marcavel or "checked" in attrs:
                self._guarda(attrs.get("name"), attrs.get("value") or "")

    def handle_data(self, data):
        self.palavras.update(data.split())

    def _guarda(self, nome, valor):
        self.campos.setdefault(nome, set()).add(valor)


def senha_na_pagina(resposta, usuario):
    """Acha na página, sem depender do HTML, a palavra que é a senha da pessoa."""
    assert resposta.status_code == 200
    usuario = do_banco(usuario)
    achadas = [
        palavra
        for palavra in LeitorDaPagina(resposta).palavras
        if len(palavra) >= 10 and usuario.check_password(palavra)
    ]
    assert len(achadas) == 1, "a página não mostra a senha provisória"
    return achadas[0]


def criar_pela_tela(cliente, **campos):
    resposta = cliente.post("/usuarios/novo/", {**NOVA, **campos})
    assert resposta.status_code == 200
    usuario = get_user_model().objects.get(username=NOVA["login"])
    return usuario, senha_na_pagina(resposta, usuario), resposta


def redefinir_pela_tela(cliente, usuario):
    resposta = cliente.post(f"/usuarios/{usuario.pk}/senha/")
    return senha_na_pagina(resposta, usuario), resposta


def mensagem_da_regra(funcao, *args, **kwargs):
    """Confere que o serviço recusa e devolve a mensagem que vai para a tela."""
    from contas.excecoes import RegraDeUsuario

    with pytest.raises(RegraDeUsuario) as erro:
        funcao(*args, **kwargs)
    mensagem = str(erro.value)
    assert mensagem.strip()
    return mensagem


# CA-01: criar


def test_ca01_tela_de_criar_abre(cliente):
    assert cliente.get("/usuarios/novo/").status_code == 200


def test_ca01_pessoa_criada_com_dois_perfis_entra_e_e_levada_a_trocar_a_senha(cliente):
    usuario, senha, _ = criar_pela_tela(cliente, perfis=DOIS_PERFIS)

    assert usuario.first_name == NOVA["nome"]
    assert perfis_de(usuario) == set(DOIS_PERFIS)
    assert (usuario.is_superuser, usuario.is_active) == (False, True)
    assert usuario.deve_trocar_senha is True

    resposta = Client().post(
        "/entrar/", {"usuario": NOVA["login"], "senha": senha}, follow=True
    )
    assert resposta.status_code == 200
    assert resposta.request["PATH_INFO"] == "/senha/"


@pytest.mark.parametrize("perfis", [["Cardápio"], ["Alunos"]], ids="+".join)
def test_ca01_da_para_criar_com_um_perfil_so(cliente, perfis):
    usuario, _, _ = criar_pela_tela(cliente, perfis=perfis)

    assert perfis_de(usuario) == set(perfis)


def test_ca01_da_para_criar_superusuario_sem_perfil(cliente):
    usuario, _, _ = criar_pela_tela(cliente, superusuario="on")

    assert usuario.is_superuser is True
    assert perfis_de(usuario) == set()


def test_ca01_servico_devolve_o_usuario_e_a_senha():
    from contas.services import criar_usuario

    usuario, senha = criar_usuario(**NOVA, perfis=DOIS_PERFIS)

    lido = do_banco(usuario)
    assert (lido.first_name, lido.username) == (NOVA["nome"], NOVA["login"])
    assert perfis_de(lido) == set(DOIS_PERFIS)
    assert lido.is_superuser is False
    assert lido.deve_trocar_senha is True
    assert lido.check_password(senha)


# Senha provisória


def test_contrato_senha_provisoria_e_longa_diferente_e_sem_caracter_que_confunde():
    from contas.services import criar_usuario, redefinir_senha

    usuario, primeira = criar_usuario(**NOVA, perfis=["Alunos"])
    senhas = [primeira] + [redefinir_senha(usuario) for _ in range(60)]

    assert len(set(senhas)) == len(senhas)
    assert min(map(len, senhas)) >= 10
    assert not set("0O1lI") & set("".join(senhas))


def test_contrato_senha_provisoria_nao_e_previsivel():
    from contas.services import redefinir_senha

    usuario = pessoa("pessoa.exemplo", "Alunos")
    estado = random.getstate()
    try:
        random.seed(9)
        primeira = redefinir_senha(usuario)
        random.seed(9)
        segunda = redefinir_senha(usuario)
    finally:
        random.setstate(estado)

    assert primeira != segunda


@pytest.mark.parametrize("acao", ["criar", "redefinir"])
def test_contrato_senha_provisoria_aparece_uma_vez_so(
    cliente, caplog, capfd, acao
):
    caplog.set_level(logging.DEBUG)
    if acao == "criar":
        usuario, senha, resposta = criar_pela_tela(cliente, perfis=["Alunos"])
    else:
        usuario = pessoa("pessoa.exemplo", "Alunos")
        senha, resposta = redefinir_pela_tela(cliente, usuario)

    assert "no-store" in resposta["Cache-Control"]
    assert Session.objects.exists()
    for sessao in Session.objects.all():
        assert senha not in str(sessao.get_decoded())
    for endereco in ("/usuarios/", f"/usuarios/{usuario.pk}/", "/usuarios/novo/", "/"):
        assertNotContains(cliente.get(endereco), senha)
    assert senha not in caplog.text
    assert senha not in "".join(capfd.readouterr())


# CA-02: login repetido


@pytest.mark.parametrize("ativo", [True, False], ids=["ativo", "inativo"])
@pytest.mark.parametrize("login", ["pessoa.exemplo", "PESSOA.Exemplo"])
def test_ca02_login_repetido_e_recusado(cliente, login, ativo):
    from contas.services import criar_usuario

    pessoa("pessoa.exemplo", "Alunos", is_active=ativo)
    total = get_user_model().objects.count()
    nova = {"nome": "Outra Pessoa Exemplo", "login": login, "perfis": ["Alunos"]}

    mensagem = mensagem_da_regra(criar_usuario, **nova)
    resposta = cliente.post("/usuarios/novo/", nova)

    assertContains(resposta, escape(mensagem))
    assert get_user_model().objects.count() == total


def test_ca02_recusa_mantem_o_que_foi_digitado(cliente):
    pessoa("pessoa.exemplo", "Alunos")

    resposta = cliente.post(
        "/usuarios/novo/",
        {
            "nome": "Outra Pessoa Exemplo",
            "login": "PESSOA.EXEMPLO",
            "perfis": ["Alunos"],
            "superusuario": "on",
        },
    )

    assert resposta.status_code == 200
    campos = LeitorDaPagina(resposta).campos
    assert campos["nome"] == {"Outra Pessoa Exemplo"}
    assert campos["login"] == {"PESSOA.EXEMPLO"}
    assert campos["perfis"] == {"Alunos"}
    assert campos.get("superusuario")


@pytest.mark.parametrize(
    "campos",
    [
        pytest.param({"login": ""}, id="login-vazio"),
        pytest.param({"login": "x" * 151}, id="login-longo-demais"),
        pytest.param({"nome": "x" * 151}, id="nome-longo-demais"),
        pytest.param({"perfis": ["Perfil Inexistente"]}, id="perfil-inexistente"),
    ],
)
def test_contrato_dado_invalido_nao_cria(cliente, campos):
    resposta = cliente.post(
        "/usuarios/novo/", {**NOVA, "perfis": ["Alunos"], **campos}
    )

    assert resposta.status_code == 200
    assert get_user_model().objects.count() == 1


# CA-03: ao menos um perfil


def test_ca03_criar_sem_perfil_e_sem_ser_superusuario_e_recusado(cliente):
    from contas.services import criar_usuario

    mensagem = mensagem_da_regra(criar_usuario, **NOVA, perfis=[])
    resposta = cliente.post("/usuarios/novo/", NOVA)

    assertContains(resposta, escape(mensagem))
    assert get_user_model().objects.count() == 1


def test_ca03_editar_tirando_todos_os_perfis_e_recusado(cliente, chefe):
    from contas.services import alterar_usuario

    usuario = pessoa("pessoa.exemplo", *DOIS_PERFIS)
    antes = retrato(usuario)

    mensagem = mensagem_da_regra(
        alterar_usuario,
        do_banco(usuario),
        autor=chefe,
        nome="Nome Trocado Exemplo",
        perfis=[],
        superusuario=False,
        ativo=True,
    )
    resposta = cliente.post(
        f"/usuarios/{usuario.pk}/", dados("Nome Trocado Exemplo", ativo=True)
    )

    assertContains(resposta, escape(mensagem))
    assert LeitorDaPagina(resposta).campos["nome"] == {"Nome Trocado Exemplo"}
    assert retrato(usuario) == antes


# CA-04: sempre sobra um superusuário, e ninguém tira o próprio acesso

# Com perfil marcado, para a recusa não vir da regra do CA-03.
TIRAR_O_ACESSO = [
    pytest.param({"superusuario": True, "ativo": False}, id="inativar"),
    pytest.param({"superusuario": False, "ativo": True}, id="rebaixar"),
]


@pytest.mark.parametrize("mudanca", TIRAR_O_ACESSO)
def test_ca04_ultimo_superusuario_ativo_e_mantido(chefe, mudanca):
    from contas.services import alterar_usuario

    # O inativo não conta.
    pessoa("antigo.exemplo", is_superuser=True, is_active=False)
    autor = pessoa("autor.exemplo", "Alunos")
    antes = retrato(chefe)

    mensagem_da_regra(
        alterar_usuario,
        do_banco(chefe),
        autor=autor,
        nome="Nome Trocado Exemplo",
        perfis=["Alunos"],
        **mudanca,
    )

    assert retrato(chefe) == antes


@pytest.mark.parametrize("mudanca", TIRAR_O_ACESSO)
def test_ca04_ninguem_inativa_nem_rebaixa_a_si_mesmo(cliente, chefe, mudanca):
    from contas.services import alterar_usuario

    pessoa("outro.exemplo", is_superuser=True)
    antes = retrato(chefe)

    mensagem = mensagem_da_regra(
        alterar_usuario,
        do_banco(chefe),
        autor=chefe,
        nome="Nome Trocado Exemplo",
        perfis=["Alunos"],
        **mudanca,
    )
    resposta = cliente.post(
        f"/usuarios/{chefe.pk}/", dados("Nome Trocado Exemplo", ["Alunos"], **mudanca)
    )

    assertContains(resposta, escape(mensagem))
    campos = LeitorDaPagina(resposta).campos
    assert campos["nome"] == {"Nome Trocado Exemplo"}
    assert campos["perfis"] == {"Alunos"}
    for campo, marcado in mudanca.items():
        assert bool(campos.get(campo)) is marcado
    assert retrato(chefe) == antes
    assert cliente.get("/usuarios/").status_code == 200


@pytest.mark.parametrize("mudanca", TIRAR_O_ACESSO)
def test_ca04_outro_superusuario_pode_perder_o_acesso(cliente, mudanca):
    outro = pessoa("outro.exemplo", is_superuser=True)

    resposta = cliente.post(
        f"/usuarios/{outro.pk}/", dados(perfis=["Alunos"], **mudanca)
    )

    confere_ida_para(resposta, "/usuarios/")
    lido = do_banco(outro)
    assert lido.is_superuser is mudanca["superusuario"]
    assert lido.is_active is mudanca["ativo"]


def test_ca04_superusuario_pode_mudar_o_proprio_nome(cliente, chefe):
    resposta = cliente.post(
        f"/usuarios/{chefe.pk}/",
        dados("Chefe Exemplo Rocha", superusuario=True, ativo=True),
    )

    confere_ida_para(resposta, "/usuarios/")
    assert do_banco(chefe).first_name == "Chefe Exemplo Rocha"


# CA-05: inativar


def test_ca05_inativado_com_sessao_aberta_vai_para_entrar(cliente):
    usuario = pessoa("pessoa.exemplo", "Alunos")
    sessao = cliente_de(usuario)
    assert sessao.get("/").status_code == 200

    resposta = cliente.post(f"/usuarios/{usuario.pk}/", dados(perfis=["Alunos"]))

    confere_ida_para(resposta, "/usuarios/")
    confere_ida_para(sessao.get("/"), "/entrar/")
    lido = do_banco(usuario)
    assert lido.is_active is False
    assert perfis_de(lido) == {"Alunos"}


def test_contrato_inativo_continua_na_lista_e_pode_ser_reativado(cliente):
    usuario = pessoa("pessoa.exemplo", "Alunos", is_active=False)

    assertContains(cliente.get("/usuarios/"), "pessoa.exemplo")
    resposta = cliente.post(
        f"/usuarios/{usuario.pk}/", dados(perfis=["Alunos"], ativo=True)
    )

    confere_ida_para(resposta, "/usuarios/")
    assert do_banco(usuario).is_active is True


# CA-06: redefinir a senha


def test_ca06_senha_antiga_deixa_de_valer_e_a_troca_e_exigida(cliente):
    usuario = pessoa("pessoa.exemplo", "Alunos")

    senha, _ = redefinir_pela_tela(cliente, usuario)

    lido = do_banco(usuario)
    assert not lido.check_password(SENHA)
    assert lido.deve_trocar_senha is True
    antiga = Client().post("/entrar/", {"usuario": "pessoa.exemplo", "senha": SENHA})
    assertContains(antiga, "Usuário ou senha incorretos.")
    nova = Client().post(
        "/entrar/", {"usuario": "pessoa.exemplo", "senha": senha}, follow=True
    )
    assert nova.request["PATH_INFO"] == "/senha/"


def test_ca06_servico_devolve_a_senha_nova():
    from contas.services import redefinir_senha

    usuario = pessoa("pessoa.exemplo", "Alunos")

    senha = redefinir_senha(usuario)

    lido = do_banco(usuario)
    assert lido.check_password(senha)
    assert lido.deve_trocar_senha is True


def test_ca06_redefinir_encerra_so_as_sessoes_da_pessoa(cliente):
    usuario = pessoa("pessoa.exemplo", "Alunos")
    sessoes = [cliente_de(usuario), cliente_de(usuario)]
    assert [s.get("/").status_code for s in sessoes] == [200, 200]

    redefinir_pela_tela(cliente, usuario)

    for sessao in sessoes:
        confere_ida_para(sessao.get("/"), "/entrar/")
    assert cliente.get("/usuarios/").status_code == 200


def test_ca06_redefinir_a_propria_senha_e_recusado(cliente, chefe):
    antes = retrato(chefe)

    resposta = cliente.post(f"/usuarios/{chefe.pk}/senha/")

    assert resposta.status_code == 200
    assert retrato(chefe) == antes
    assert cliente.get("/usuarios/").status_code == 200


def test_ca06_redefinir_a_senha_de_inativo_e_recusado(cliente):
    from contas.services import redefinir_senha

    usuario = pessoa("pessoa.exemplo", "Alunos", is_active=False)
    antes = retrato(usuario)

    mensagem = mensagem_da_regra(redefinir_senha, do_banco(usuario))
    resposta = cliente.post(f"/usuarios/{usuario.pk}/senha/")

    assertContains(resposta, escape(mensagem))
    assert retrato(usuario) == antes


def test_contrato_get_na_redefinicao_responde_405_e_nao_muda_a_senha(cliente):
    usuario = pessoa("pessoa.exemplo", "Alunos")

    assert cliente.get(f"/usuarios/{usuario.pk}/senha/").status_code == 405
    assert do_banco(usuario).check_password(SENHA)


# CA-07: só o superusuário

ROTAS = [
    pytest.param("/usuarios/", id="lista"),
    pytest.param("/usuarios/novo/", id="novo"),
    pytest.param("/usuarios/{id}/", id="editar"),
    pytest.param("/usuarios/{id}/senha/", id="senha"),
]
# Serve para criar e para editar, se a permissão falhar.
ENVIO = {
    "nome": "Nome Trocado Exemplo",
    "login": "invasor.exemplo",
    "perfis": DOIS_PERFIS,
    "superusuario": "on",
    "ativo": "on",
}


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS)
@pytest.mark.parametrize(
    "grupos",
    [["Cardápio"], ["Alunos"], DOIS_PERFIS, []],
    ids=lambda g: "+".join(g) or "sem-perfil",
)
def test_ca07_quem_nao_e_superusuario_recebe_403(grupos, rota, metodo):
    alvo = pessoa("alvo.exemplo", "Alunos")
    antes = retrato(alvo)
    cliente = cliente_de(pessoa("pessoa.exemplo", *grupos))

    resposta = getattr(cliente, metodo)(rota.format(id=alvo.pk), ENVIO)

    assert resposta.status_code == 403
    assert retrato(alvo) == antes
    assert get_user_model().objects.count() == 2


@pytest.mark.parametrize("rota", ROTAS)
def test_ca07_anonimo_vai_para_entrar_sem_mudar_nada(client, rota):
    alvo = pessoa("alvo.exemplo", "Alunos")
    antes = retrato(alvo)

    resposta = client.post(rota.format(id=alvo.pk), ENVIO)

    confere_ida_para(resposta, "/entrar/")
    assert retrato(alvo) == antes
    assert get_user_model().objects.count() == 1


@pytest.mark.parametrize(
    ("grupos", "campos", "aparece"),
    [
        pytest.param(DOIS_PERFIS, {}, False, id="dois-perfis"),
        pytest.param([], {"is_superuser": True}, True, id="superusuario"),
    ],
)
def test_ca07_usuarios_no_menu_so_para_o_superusuario(grupos, campos, aparece):
    from contas.menu import itens_do_menu

    usuario = pessoa("pessoa.exemplo", *grupos, **campos)

    itens = [(item.nome, item.url) for item in itens_do_menu(usuario)]
    assert (("Usuários", "/usuarios/") in itens) is aparece
    links = LeitorDaPagina(cliente_de(usuario).get("/")).links
    assert ("/usuarios/" in links) is aparece


# Lista e edição


def test_contrato_lista_mostra_as_pessoas_e_leva_a_edicao(cliente):
    usuario = pessoa("pessoa.exemplo", "Alunos")

    resposta = cliente.get("/usuarios/")

    assertContains(resposta, "Pessoa Exemplo Dantas")
    assertContains(resposta, "pessoa.exemplo")
    links = LeitorDaPagina(resposta).links
    assert {f"/usuarios/{usuario.pk}/", "/usuarios/novo/"} <= links


def test_contrato_lista_nao_faz_uma_consulta_por_usuario(cliente):
    def consultas():
        with CaptureQueriesContext(connection) as feitas:
            assert cliente.get("/usuarios/").status_code == 200
        return len(feitas)

    pessoa("pessoa.exemplo", *DOIS_PERFIS)
    consultas()
    com_poucos = consultas()
    for numero in range(8):
        pessoa(f"pessoa.exemplo{numero}", *DOIS_PERFIS)

    assert consultas() == com_poucos


def test_contrato_edicao_abre_com_os_dados_atuais(cliente):
    usuario = pessoa("pessoa.exemplo", "Cardápio")

    resposta = cliente.get(f"/usuarios/{usuario.pk}/")

    assert resposta.status_code == 200
    campos = LeitorDaPagina(resposta).campos
    assert campos["nome"] == {"Pessoa Exemplo Dantas"}
    assert campos["perfis"] == {"Cardápio"}
    assert campos.get("ativo")
    assert not campos.get("superusuario")


def test_contrato_editar_muda_nome_e_perfis_e_ignora_o_login(cliente):
    usuario = pessoa("pessoa.exemplo", "Cardápio")
    antes = retrato(usuario)
    sessao = cliente_de(usuario)

    resposta = cliente.post(
        f"/usuarios/{usuario.pk}/",
        {**dados("Pessoa Exemplo Rocha", ["Alunos"], ativo=True), "login": "outro.login"},
    )

    confere_ida_para(resposta, "/usuarios/")
    esperado = {**antes, "nome": "Pessoa Exemplo Rocha", "perfis": {"Alunos"}}
    assert retrato(usuario) == esperado
    assert sessao.get("/").status_code == 200


def test_contrato_troca_de_perfil_vale_na_proxima_pagina(cliente):
    usuario = pessoa("pessoa.exemplo", "Cardápio")
    sessao = cliente_de(usuario)
    assertContains(sessao.get("/"), "Perfil: Cardápio")
    assert sessao.get("/usuarios/").status_code == 403

    cliente.post(f"/usuarios/{usuario.pk}/", dados(perfis=["Alunos"], ativo=True))
    assertContains(sessao.get("/"), "Perfil: Alunos")

    cliente.post(f"/usuarios/{usuario.pk}/", dados(superusuario=True, ativo=True))
    assert sessao.get("/usuarios/").status_code == 200

    cliente.post(f"/usuarios/{usuario.pk}/", dados(perfis=["Alunos"], ativo=True))
    assert sessao.get("/usuarios/").status_code == 403


@pytest.mark.parametrize(
    ("metodo", "rota"),
    [
        ("get", "/usuarios/{id}/"),
        ("post", "/usuarios/{id}/"),
        ("post", "/usuarios/{id}/senha/"),
    ],
)
def test_contrato_id_inexistente_responde_404(cliente, chefe, metodo, rota):
    # Sem isto, o teste passaria só por a rota ainda não existir.
    assert cliente.get(f"/usuarios/{chefe.pk}/").status_code == 200

    resposta = getattr(cliente, metodo)(
        rota.format(id=chefe.pk + 1000), dados(perfis=["Alunos"], ativo=True)
    )

    assert resposta.status_code == 404


# Nome obrigatório


@pytest.mark.parametrize("nome", ["", "   "])
def test_contrato_nome_vazio_nao_cria_nem_altera(cliente, nome):
    usuario = pessoa("pessoa.exemplo", *DOIS_PERFIS)
    antes = retrato(usuario)

    criar = cliente.post("/usuarios/novo/", NOVA | dados(nome, DOIS_PERFIS))
    editar = cliente.post(
        f"/usuarios/{usuario.pk}/", dados(nome, DOIS_PERFIS, ativo=True)
    )

    assert (criar.status_code, editar.status_code) == (200, 200)
    assert get_user_model().objects.count() == 2
    assert retrato(usuario) == antes
