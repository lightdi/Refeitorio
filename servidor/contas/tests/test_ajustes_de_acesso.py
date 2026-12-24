"""Spec 019: ajustes de acesso. Todos os dados são fictícios."""

import pytest
from django.contrib.auth.hashers import MD5PasswordHasher
from django.test import Client
from pytest_django.asserts import assertContains

from contas.tests.test_cadastro_de_usuarios import (  # noqa: F401
    SENHA,
    chefe,
    cliente,
    cliente_de,
    confere_ida_para,
    dados,
    do_banco,
    mensagem_da_regra,
    pessoa,
    senhas_rapidas,
)
from contas.tests.test_entrar_e_menu import MENSAGEM_DE_ERRO, esta_dentro

pytestmark = pytest.mark.django_db

LOGIN = "Pessoa.Exemplo"


def entrar(login, senha=SENHA):
    """Entra por um navegador novo e devolve o cliente e a resposta."""
    navegador = Client()
    resposta = navegador.post("/entrar/", {"usuario": login, "senha": senha})
    return navegador, resposta


def confere_que_entrou(login, senha=SENHA):
    navegador, resposta = entrar(login, senha)
    confere_ida_para(resposta, "/")
    assert navegador.get("/").status_code == 200
    return navegador


def confere_recusa(login, senha=SENHA):
    navegador, resposta = entrar(login, senha)
    assertContains(resposta, MENSAGEM_DE_ERRO, count=1)
    assert not esta_dentro(navegador)


@pytest.fixture(params=["servico", "tela"])
def mudar_situacao(request, cliente, chefe):  # noqa: F811
    """Inativa ou reativa por cada caminho que existe; quem altera é o chefe."""

    def pelo_servico(usuario, ativo):
        from contas.services import alterar_usuario

        alterar_usuario(
            usuario,
            autor=chefe,
            nome=usuario.first_name,
            perfis=["Alunos"],
            superusuario=False,
            ativo=ativo,
        )

    def pela_tela(usuario, ativo):
        resposta = cliente.post(
            f"/usuarios/{usuario.pk}/", dados(perfis=["Alunos"], ativo=ativo)
        )
        confere_ida_para(resposta, "/usuarios/")

    mudar = {"servico": pelo_servico, "tela": pela_tela}[request.param]

    def _mudar(usuario, ativo):
        mudar(usuario, ativo)
        assert do_banco(usuario).is_active is ativo

    return _mudar


# CA-01: a sessão antiga não volta


@pytest.mark.parametrize(
    "visita", [False, True], ids=["sem-visita", "visita-enquanto-inativa"]
)
def test_ca01_sessoes_antigas_nao_voltam_com_a_reativacao(mudar_situacao, visita):
    usuario = pessoa(LOGIN, "Alunos")
    sessoes = [cliente_de(usuario), cliente_de(usuario)]
    assert [s.get("/").status_code for s in sessoes] == [200, 200]

    mudar_situacao(usuario, False)
    if visita:
        confere_ida_para(sessoes[0].get("/"), "/entrar/")
    mudar_situacao(usuario, True)

    for sessao in sessoes:
        confere_ida_para(sessao.get("/"), "/entrar/")


def test_ca01_cada_inativacao_encerra_as_sessoes_abertas_desde_a_anterior(
    mudar_situacao,
):
    usuario = pessoa(LOGIN, "Alunos")
    sessoes = []

    for _ in range(3):
        sessoes.append(confere_que_entrou(LOGIN))
        mudar_situacao(usuario, False)
        mudar_situacao(usuario, True)

        for sessao in sessoes:
            confere_ida_para(sessao.get("/"), "/entrar/")


def test_contrato_alterar_sem_inativar_mantem_a_sessao(mudar_situacao):
    usuario = pessoa(LOGIN, "Alunos")
    sessao = cliente_de(usuario)

    mudar_situacao(usuario, True)

    assert sessao.get("/").status_code == 200


def test_contrato_inativacao_recusada_mantem_a_sessao(cliente, chefe):  # noqa: F811
    from contas.services import alterar_usuario

    mensagem_da_regra(
        alterar_usuario,
        chefe,
        autor=pessoa("autor.exemplo", "Alunos"),
        nome=chefe.first_name,
        perfis=["Alunos"],
        superusuario=True,
        ativo=False,
    )

    assert cliente.get("/usuarios/").status_code == 200


def test_contrato_inativar_e_reativar_nao_muda_a_data_de_cadastro(mudar_situacao):
    usuario = pessoa(LOGIN, "Alunos")
    cadastro = do_banco(usuario).date_joined

    mudar_situacao(usuario, False)
    assert do_banco(usuario).date_joined == cadastro
    mudar_situacao(usuario, True)
    assert do_banco(usuario).date_joined == cadastro


# CA-02: a senha continua a mesma


def test_ca02_reativada_entra_com_a_mesma_senha_sem_reabrir_a_sessao_antiga(
    mudar_situacao,
):
    usuario = pessoa(LOGIN, "Alunos")
    antiga = cliente_de(usuario)

    mudar_situacao(usuario, False)
    confere_recusa(LOGIN)
    mudar_situacao(usuario, True)

    nova = confere_que_entrou(LOGIN)
    confere_ida_para(antiga.get("/"), "/entrar/")
    assert nova.get("/").status_code == 200


# CA-03: login sem diferenciar maiúsculas


@pytest.mark.parametrize(
    ("gravado", "digitado"),
    [
        (LOGIN, "pessoa.exemplo"),
        (LOGIN, "PESSOA.EXEMPLO"),
        ("pessoa.exemplo", LOGIN),
        ("Érica.Conceição", "érica.conceição"),
        ("érica.conceição", "ÉRICA.CONCEIÇÃO"),
    ],
)
def test_ca03_login_em_outra_caixa_entra_e_senha_em_outra_caixa_nao(gravado, digitado):
    usuario = pessoa(gravado, "Alunos")

    confere_recusa(digitado, SENHA.upper())
    navegador = confere_que_entrou(digitado)

    assert navegador.session["_auth_user_id"] == str(usuario.pk)
    assert do_banco(usuario).username == gravado


def test_ca03_login_com_a_caixa_gravada_continua_entrando():
    pessoa(LOGIN, "Alunos")

    confere_que_entrou(LOGIN)
    confere_recusa(LOGIN, SENHA.upper())


@pytest.mark.parametrize("digitado", ["pessoa_exemplo", "pessoa%", "%", "pessoa"])
def test_ca03_login_parecido_nao_entra(digitado):
    pessoa(LOGIN, "Alunos")

    confere_recusa(digitado)


@pytest.mark.parametrize("digitado", [LOGIN, "pessoa.exemplo"])
def test_contrato_inativo_com_a_senha_certa_recebe_a_mesma_mensagem(digitado):
    pessoa(LOGIN, "Alunos", is_active=False)

    confere_recusa(digitado)


@pytest.mark.parametrize(
    "digitado",
    [
        "  pessoa.exemplo  ",
        "\tPessoa.Exemplo\n",
        "   ",
        "STRASSE.exemplo",
        "straße.exemplo",
        "İpek.exemplo",
        "ıpek.exemplo",
        "ΣΑΣ.exemplo",
        "ﬀ.exemplo",
        "İ" * 150,
        "x" * 5000,
        "pessoa\x00exemplo",
    ],
    ids=lambda texto: ascii(texto[:20]),
)
def test_contrato_login_incomum_nao_da_erro_no_servidor(digitado):
    for login in (LOGIN, "Straße.Exemplo", "İpek.Exemplo", "σας.exemplo"):
        pessoa(login, "Alunos")

    _, resposta = entrar(digitado)

    assert resposta.status_code in (200, 302)


def test_contrato_logins_que_so_diferem_na_caixa_entram_so_com_a_caixa_exata():
    """O serviço recusa o par, mas ele pode surgir fora da tela."""
    senhas = {LOGIN: "chave-ficticia-a", "pessoa.exemplo": "chave-ficticia-b"}
    donos = {}
    for login, senha in senhas.items():
        usuario = pessoa(login, "Alunos")
        usuario.set_password(senha)
        usuario.save()
        donos[login] = str(usuario.pk)

    # Antes de qualquer entrada: cada uma grava `last_login` e muda a ordem do par.
    for senha in senhas.values():
        confere_recusa("PESSOA.EXEMPLO", senha)
    for login, senha in senhas.items():
        navegador = confere_que_entrou(login, senha)
        assert navegador.session["_auth_user_id"] == donos[login]
    confere_recusa(LOGIN, senhas["pessoa.exemplo"])
    confere_recusa("pessoa.exemplo", senhas[LOGIN])


# Tempo parecido: o mesmo número de cálculos de senha, sem medir relógio


class HasherContado(MD5PasswordHasher):
    calculos = 0

    def encode(self, password, salt):
        HasherContado.calculos += 1
        return super().encode(password, salt)


def test_contrato_recusas_fazem_o_mesmo_calculo_de_senha(settings):
    settings.PASSWORD_HASHERS = [f"{__name__}.HasherContado"]
    pessoa(LOGIN, "Alunos")
    pessoa("Inativa.Exemplo", "Alunos", is_active=False)

    calculos = {}
    for caso, login, senha in (
        ("senha errada", LOGIN, "senha-errada-9"),
        ("senha errada, outra caixa", "pessoa.exemplo", "senha-errada-9"),
        ("inexistente", "ninguem.exemplo", SENHA),
        ("inexistente, outra caixa", "NINGUEM.Exemplo", SENHA),
        ("inativa", "Inativa.Exemplo", SENHA),
        ("inativa, outra caixa", "inativa.exemplo", SENHA),
    ):
        antes = HasherContado.calculos
        confere_recusa(login, senha)
        calculos[caso] = HasherContado.calculos - antes

    assert calculos["senha errada"] >= 1
    assert len(set(calculos.values())) == 1, calculos


# CA-04: as outras sessões continuam


def test_ca04_inativar_uma_pessoa_mantem_as_sessoes_das_outras(
    mudar_situacao, cliente  # noqa: F811
):
    usuario = pessoa(LOGIN, "Alunos")
    sessao = cliente_de(usuario)
    outra = cliente_de(pessoa("outra.exemplo", "Alunos"))
    assert outra.get("/").status_code == 200

    mudar_situacao(usuario, False)

    confere_ida_para(sessao.get("/"), "/entrar/")
    assert outra.get("/").status_code == 200
    assert cliente.get("/usuarios/").status_code == 200
