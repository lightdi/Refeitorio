"""Spec 021: cadastro de terminais e token. Todos os dados são fictícios.

`refeicoes.services` é importado dentro das funções para cada critério falhar por si.
O token só é gerado pela tela, como o superusuário faz.
"""

import hashlib
import html
import logging
import math
import random
import re
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone as fuso
from html.parser import HTMLParser

import pytest
from django.contrib.sessions.models import Session
from django.db import DatabaseError, connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from cadastros.excecoes import RegraDeCadastro
from cadastros.models import Refeitorio
from cadastros.tests.test_telas_cadastros import texto as texto_da_pagina
from contas.tests.test_cadastro_de_usuarios import (
    LeitorDaPagina,
    cliente_de,
    confere_ida_para,
    pessoa,
    senhas_rapidas,  # noqa: F401
)
from refeicoes.models import Registro, RegistroIncerto, Terminal
from test_modelos_refeicoes import campos_do_registro, criar_terminal, gravar

pytestmark = pytest.mark.django_db

ROTAS = [
    pytest.param("/terminais/", id="lista"),
    pytest.param("/terminais/novo/", id="novo"),
    pytest.param("/terminais/{id}/", id="editar"),
    pytest.param("/terminais/{id}/gerar-token/", id="gerar"),
    pytest.param("/terminais/{id}/revogar-token/", id="revogar"),
]
ROTAS_QUE_GRAVAM = ROTAS[1:]


@pytest.fixture
def cliente():
    """Cliente com a sessão do superusuário."""
    return cliente_de(pessoa("chefe.exemplo", is_superuser=True))


@pytest.fixture
def terminal():
    return criar_terminal()


def resumo(token):
    return hashlib.sha256(token.encode()).hexdigest()


def do_banco(terminal):
    return Terminal.objects.get(pk=terminal.pk)


def retrato():
    return list(Terminal.objects.order_by("pk").values())


def dados(nome="Terminal Exemplo", refeitorio=None, ativo=True):
    """Formulário como o navegador envia: caixa desmarcada não vai."""
    refeitorio = refeitorio or Refeitorio.objects.first()
    return {
        "nome": nome,
        "refeitorio": refeitorio.pk,
        **({"ativo": "on"} if ativo else {}),
    }


def dados_de(terminal, **trocas):
    campos = {
        "nome": terminal.nome,
        "refeitorio": terminal.refeitorio,
        "ativo": terminal.ativo,
    }
    return dados(**{**campos, **trocas})


def palavras(resposta):
    assert resposta.status_code == 200
    return LeitorDaPagina(resposta).palavras


def texto(resposta):
    """O que se lê na página, com os espaços normalizados."""
    return " ".join(texto_da_pagina(resposta).split())


def gerar(cliente, terminal):
    """Gera pela tela e acha na página, sem depender do HTML, a palavra que é o token."""
    resposta = cliente.post(f"/terminais/{terminal.pk}/gerar-token/")
    gravado = do_banco(terminal).resumo_do_token
    achados = [p for p in palavras(resposta) if resumo(p) == gravado]
    assert len(achados) == 1, "a página não mostra o token do resumo gravado"
    return achados[0], resposta


def revogar(cliente, terminal):
    resposta = cliente.post(f"/terminais/{terminal.pk}/revogar-token/")
    assert resposta.status_code in (200, 302)


def alterar(cliente, terminal, **trocas):
    resposta = cliente.post(
        f"/terminais/{terminal.pk}/", dados_de(do_banco(terminal), **trocas)
    )
    confere_ida_para(resposta, "/terminais/")


def terminal_do_token(token):
    from refeicoes.services import terminal_do_token

    return terminal_do_token(token)


@contextmanager
def falha_ao_gravar():
    """Recusa a gravação de terminal e devolve os resumos que seriam gravados."""
    resumos = set()

    def falhar(execute, sql, params, many, context):
        if sql.startswith("UPDATE") and Terminal._meta.db_table in sql:
            resumos.update(re.findall(r"\b[0-9a-f]{64}\b", str(params)))
            raise DatabaseError("falha fictícia")
        return execute(sql, params, many, context)

    with connection.execute_wrapper(falhar):
        yield resumos


def tokens_em(escrito, resumos):
    """Acha, sem conhecer o token, os pedaços do texto que dão um dos resumos."""
    pedacos = {
        pedaco
        for separadores in (r"[^\s'\"<>,;:()]+", r"[\w+/~-]+")
        for pedaco in re.findall(separadores, escrito)
    }
    return [pedaco for pedaco in pedacos if resumo(pedaco) in resumos]


def recusa(funcao, *args, **campos):
    """Confere que a regra recusou sem mudar nada e devolve a mensagem."""
    antes = retrato()
    with pytest.raises(RegraDeCadastro) as erro:
        funcao(*args, **campos)
    assert retrato() == antes
    mensagem = str(erro.value)
    assert mensagem.strip()
    return mensagem


def salvar_terminal(objeto=None, **campos):
    from refeicoes.services import salvar_terminal

    return salvar_terminal(objeto, **campos)


# CA-01: o token aparece uma vez


def test_ca01_terminal_novo_recebe_token_que_aparece_uma_vez_so(cliente):
    refeitorio = Refeitorio.objects.create(nome="Refeitório Exemplo")
    confere_ida_para(
        cliente.post("/terminais/novo/", dados("Fila Exemplo", refeitorio)),
        "/terminais/",
    )
    terminal = Terminal.objects.get(nome="Fila Exemplo")
    assert terminal.resumo_do_token == ""

    token, resposta = gerar(cliente, terminal)

    assert "no-store" in resposta["Cache-Control"]
    for endereco in (f"/terminais/{terminal.pk}/", "/terminais/", "/terminais/novo/", "/"):
        pagina = cliente.get(endereco)
        assert pagina.status_code == 200
        assert token not in pagina.content.decode()


def test_ca01_token_nao_fica_na_sessao_nem_em_cookie(cliente, terminal):
    token, resposta = gerar(cliente, terminal)

    assert Session.objects.exists()
    for sessao in Session.objects.all():
        assert token not in str(sessao.get_decoded())
    assert token not in str(resposta.cookies) + str(cliente.cookies)
    assert token not in str(resposta.headers)


def test_ca01_get_nao_gera_nem_revoga(cliente, terminal):
    token, _ = gerar(cliente, terminal)

    for acao in ("gerar-token", "revogar-token"):
        resposta = cliente.get(f"/terminais/{terminal.pk}/{acao}/")
        assert resposta.status_code == 405

    assert terminal_do_token(token) == terminal


def test_contrato_token_tem_256_bits_e_nunca_se_repete(cliente, terminal):
    outro = criar_terminal("Outro Terminal", terminal.refeitorio)
    tokens = [gerar(cliente, t)[0] for _ in range(20) for t in (terminal, outro)]

    assert len(set(tokens)) == len(tokens)
    # O limite do que cabe no token: tamanho vezes os bits de cada caractere usado.
    bits_por_caractere = math.log2(len(set("".join(tokens))))
    assert min(map(len, tokens)) * bits_por_caractere >= 256
    # Vai num cabeçalho HTTP.
    assert all(token.isascii() and token.isprintable() for token in tokens)


def test_contrato_token_nao_e_previsivel(cliente, terminal):
    estado = random.getstate()
    try:
        random.seed(21)
        primeiro, _ = gerar(cliente, terminal)
        random.seed(21)
        segundo, _ = gerar(cliente, terminal)
    finally:
        random.setstate(estado)

    assert primeiro != segundo


# CA-02: só o resumo no banco, nada no log


def test_ca02_token_nao_vai_ao_banco_nem_ao_log(cliente, terminal, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="django")

    with CaptureQueriesContext(connection) as consultas:
        token, _ = gerar(cliente, terminal)
        assert terminal_do_token(token) == terminal

    sql = "\n".join(consulta["sql"] for consulta in consultas)
    assert resumo(token) in sql, "o SQL não foi capturado"
    assert resumo(token) in caplog.text, "o log de SQL não foi capturado"
    assert token not in sql
    assert token not in caplog.text
    assert token not in "".join(capfd.readouterr())
    assert do_banco(terminal).resumo_do_token == resumo(token)
    assert token not in str(retrato())


def test_ca02_erro_ao_gravar_nao_mostra_o_token_na_pagina_nem_no_log(
    cliente, terminal, caplog
):
    antigo, _ = gerar(cliente, terminal)
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="django")
    cliente.raise_request_exception = False
    # O `atomic` desfaz só o envio que falhou, e o teste ainda consulta o banco.
    with transaction.atomic(), falha_ao_gravar() as resumos:
        resposta = cliente.post(f"/terminais/{terminal.pk}/gerar-token/")

    assert resposta.status_code == 500
    assert "falha fictícia" in caplog.text
    novos = resumos - {resumo(antigo)}
    assert novos
    escrito = resposta.content.decode() + caplog.text
    assert not tokens_em(escrito, novos)
    assert terminal_do_token(antigo) == terminal


@pytest.mark.parametrize("quando", ["ao-gravar", "ao-montar-a-pagina"])
def test_ca02_pagina_de_erro_com_depurar_nao_mostra_o_token(
    cliente, terminal, settings, monkeypatch, quando
):
    """Com DEPURAR=1, o Django mostra as variáveis de cada função da pilha."""
    antigo, _ = gerar(cliente, terminal)
    settings.DEBUG = True
    cliente.raise_request_exception = False
    rota = f"/terminais/{terminal.pk}/gerar-token/"

    if quando == "ao-gravar":
        with transaction.atomic(), falha_ao_gravar() as resumos:
            resposta = cliente.post(rota)
    else:

        def falhar(usuario):
            raise RuntimeError("falha fictícia")

        monkeypatch.setattr("contas.menu.itens_do_menu", falhar)
        resposta = cliente.post(rota)
        resumos = {do_banco(terminal).resumo_do_token}

    assert resposta.status_code == 500
    pagina = html.unescape(resposta.content.decode())
    assert "falha fictícia" in pagina
    assert "Local vars" in pagina, "não é a página de erro com as variáveis"
    novos = resumos - {resumo(antigo)}
    assert novos
    assert not tokens_em(pagina, novos)


# CA-03: quando o token vale


def test_ca03_cada_token_leva_ao_seu_terminal(cliente, terminal):
    outro = criar_terminal("Outro Terminal", terminal.refeitorio)
    token, _ = gerar(cliente, terminal)
    token_do_outro, _ = gerar(cliente, outro)

    assert terminal_do_token(token) == terminal
    assert terminal_do_token(token_do_outro) == outro


def test_ca03_token_trocado_deixa_de_valer_na_hora(cliente, terminal):
    antigo, _ = gerar(cliente, terminal)
    novo, _ = gerar(cliente, terminal)

    assert terminal_do_token(antigo) is None
    assert terminal_do_token(novo) == terminal


def test_ca03_token_revogado_deixa_de_valer_sem_afetar_o_outro(cliente, terminal):
    outro = criar_terminal("Outro Terminal", terminal.refeitorio)
    token, _ = gerar(cliente, terminal)
    token_do_outro, _ = gerar(cliente, outro)

    revogar(cliente, terminal)

    assert terminal_do_token(token) is None
    assert do_banco(terminal).resumo_do_token == ""
    assert do_banco(terminal).ativo is True
    assert terminal_do_token(token_do_outro) == outro


def test_ca03_revogar_sem_token_nao_da_erro_e_da_para_gerar_depois(cliente, terminal):
    revogar(cliente, terminal)
    revogar(cliente, terminal)

    token, _ = gerar(cliente, terminal)

    assert terminal_do_token(token) == terminal


def test_ca03_token_de_terminal_inativo_nao_vale_e_volta_com_ele(cliente, terminal):
    token, _ = gerar(cliente, terminal)

    alterar(cliente, terminal, ativo=False)
    assert terminal_do_token(token) is None
    assert do_banco(terminal).resumo_do_token == resumo(token)

    alterar(cliente, terminal, ativo=True)
    assert terminal_do_token(token) == terminal


def test_ca03_inativo_nao_ganha_token_que_valha(cliente):
    inativo = criar_terminal(ativo=False)

    resposta = cliente.post(f"/terminais/{inativo.pk}/gerar-token/")

    assert resposta.status_code < 400
    if resposta.status_code == 200:
        assert not [p for p in palavras(resposta) if terminal_do_token(p)]
    assert do_banco(inativo).ativo is False


@pytest.mark.parametrize("anterior", ["", resumo("token-ficticio")], ids=["sem", "com"])
def test_contrato_inativo_nao_gera_token_e_a_tela_manda_ativar(cliente, anterior):
    from refeicoes.services import gerar_token

    inativo = criar_terminal(ativo=False, resumo_do_token=anterior)
    antes = retrato()

    mensagem = recusa(gerar_token, inativo)
    resposta = cliente.post(f"/terminais/{inativo.pk}/gerar-token/", follow=True)

    assert re.search(r"\bativ(e|ar)\b", mensagem.lower())
    assert mensagem in texto(resposta)
    assert retrato() == antes


@pytest.mark.parametrize("vazio", ["", " ", "\n", None], ids=repr)
def test_ca03_token_vazio_nao_acha_terminal_sem_token(terminal, vazio):
    criar_terminal("Outro Terminal", terminal.refeitorio, resumo_do_token=resumo(""))

    assert terminal_do_token(vazio) is None


@pytest.mark.parametrize(
    "mudar",
    [
        pytest.param(str.swapcase, id="outra-caixa"),
        pytest.param(lambda t: f" {t}", id="espaco-antes"),
        pytest.param(lambda t: f"{t} ", id="espaco-depois"),
        pytest.param(lambda t: f"{t}\n", id="quebra-de-linha"),
        pytest.param(lambda t: t[:-1], id="cortado"),
        pytest.param(lambda t: f"{t}\x00", id="nulo-no-fim"),
        pytest.param(resumo, id="o-proprio-resumo"),
    ],
)
def test_ca03_so_o_token_exato_vale(cliente, terminal, mudar):
    token, _ = gerar(cliente, terminal)
    assert terminal_do_token(token) == terminal

    assert terminal_do_token(mudar(token)) is None


@pytest.mark.parametrize(
    "estranho",
    ["x" * 1_000_000, "\x00", "ção-ﬀ-İ", "\udce9", "' OR 1=1 --", "%", "\U0001f600"],
    ids=lambda t: ascii(t[:12]),
)
def test_ca03_token_estranho_nao_da_erro(cliente, terminal, estranho):
    gerar(cliente, terminal)

    assert terminal_do_token(estranho) is None


# CA-04: só o superusuário


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS)
@pytest.mark.parametrize(
    "grupos",
    [["Cardápio"], ["Alunos"], ["Cardápio", "Alunos"], []],
    ids=lambda g: "+".join(g) or "sem-perfil",
)
def test_ca04_quem_nao_e_superusuario_recebe_403(terminal, grupos, rota, metodo):
    Terminal.objects.update(resumo_do_token=resumo("token-ficticio"))
    antes = retrato()
    navegador = cliente_de(pessoa("pessoa.exemplo", *grupos))

    resposta = getattr(navegador, metodo)(
        rota.format(id=terminal.pk), dados("Nome Trocado")
    )

    assert resposta.status_code == 403
    assert retrato() == antes


@pytest.mark.parametrize("rota", ROTAS)
def test_ca04_anonimo_vai_para_entrar_sem_mudar_nada(terminal, rota):
    Terminal.objects.update(resumo_do_token=resumo("token-ficticio"))
    antes = retrato()

    resposta = Client().post(rota.format(id=terminal.pk), dados("Nome Trocado"))

    confere_ida_para(resposta, "/entrar/")
    assert retrato() == antes


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS)
def test_ca04_superusuario_com_senha_provisoria_vai_trocar_a_senha(
    cliente, terminal, rota, metodo
):
    # O desvio vem antes da rota: sem conferir que ela existe, passaria à toa.
    assert cliente.get("/terminais/").status_code == 200
    antes = retrato()
    provisorio = cliente_de(
        pessoa("provisorio.exemplo", is_superuser=True, deve_trocar_senha=True)
    )

    resposta = getattr(provisorio, metodo)(
        rota.format(id=terminal.pk), dados("Nome Trocado")
    )

    confere_ida_para(resposta, "/senha/")
    assert retrato() == antes


@pytest.mark.parametrize("rota", ROTAS_QUE_GRAVAM)
def test_ca04_envio_sem_csrf_e_recusado(cliente, terminal, rota):
    Terminal.objects.update(resumo_do_token=resumo("token-ficticio"))
    antes = retrato()
    cliente.handler.enforce_csrf_checks = True

    resposta = cliente.post(rota.format(id=terminal.pk), dados("Nome Trocado"))

    assert resposta.status_code == 403
    assert retrato() == antes


def test_ca04_csrf_da_tela_do_terminal_serve_para_gerar(cliente, terminal):
    cliente.handler.enforce_csrf_checks = True
    pagina = cliente.get(f"/terminais/{terminal.pk}/")
    assert f"/terminais/{terminal.pk}/gerar-token/" in pagina.content.decode()
    csrf = LeitorDaPagina(pagina).campos["csrfmiddlewaretoken"].pop()

    resposta = cliente.post(
        f"/terminais/{terminal.pk}/gerar-token/", {"csrfmiddlewaretoken": csrf}
    )

    assert resposta.status_code == 200
    assert do_banco(terminal).resumo_do_token


@pytest.mark.parametrize(
    ("grupos", "campos", "aparece"),
    [
        pytest.param(["Cardápio", "Alunos"], {}, False, id="dois-perfis"),
        pytest.param([], {"is_superuser": True}, True, id="superusuario"),
    ],
)
def test_ca04_terminais_no_menu_so_para_o_superusuario(grupos, campos, aparece):
    from contas import menu

    assert "/terminais/" in {item.url for item in menu.MENU}
    navegador = cliente_de(pessoa("pessoa.exemplo", *grupos, **campos))

    links = LeitorDaPagina(navegador.get("/")).links

    assert ("/terminais/" in links) is aparece


# CA-05: trocar o refeitório


def test_ca05_trocar_o_refeitorio_nao_muda_os_registros_antigos(cliente, terminal):
    antigo = terminal.refeitorio
    novo = Refeitorio.objects.create(nome="Refeitório Novo")
    campos = campos_do_registro(terminal=terminal)
    for modelo in (Registro, RegistroIncerto):
        gravar(modelo, **campos)
    antes = [list(m.objects.values()) for m in (Registro, RegistroIncerto)]
    token, _ = gerar(cliente, terminal)

    alterar(cliente, terminal, refeitorio=novo)

    assert [list(m.objects.values()) for m in (Registro, RegistroIncerto)] == antes
    assert Registro.objects.get().refeitorio == antigo
    achado = terminal_do_token(token)
    assert (achado, achado.refeitorio) == (terminal, novo)


# Lista


def lista_com(cliente, **campos):
    criar_terminal(**campos)
    return texto(cliente.get("/terminais/"))


def test_contrato_lista_mostra_os_dados_no_fuso_de_fortaleza(cliente):
    pagina = lista_com(
        cliente,
        nome="Fila Exemplo",
        refeitorio=Refeitorio.objects.create(nome="Refeitório Distante"),
        ultima_sincronizacao=datetime(2026, 12, 19, 2, 41, tzinfo=fuso.utc),
        recusados=739,
    )

    for esperado in ("Fila Exemplo", "Refeitório Distante", "18/12/2026", "23:41", "739"):
        assert esperado in pagina


def test_contrato_lista_leva_a_incluir_e_editar(cliente, terminal):
    links = LeitorDaPagina(cliente.get("/terminais/")).links

    assert {"/terminais/novo/", f"/terminais/{terminal.pk}/"} <= links


def test_contrato_lista_vazia_abre(cliente):
    assert cliente.get("/terminais/").status_code == 200


def test_contrato_inativo_continua_na_lista_marcado(cliente, terminal):
    antes = texto(cliente.get("/terminais/")).lower().count("inativ")

    alterar(cliente, terminal, ativo=False)

    pagina = texto(cliente.get("/terminais/"))
    assert terminal.nome in pagina
    assert pagina.lower().count("inativ") > antes


COM_TOKEN = resumo("token-ficticio")
UM_DIA = timedelta(hours=24)
MINUTO = timedelta(minutes=1)


@pytest.mark.parametrize(
    ("campos", "ha", "aparece"),
    [
        pytest.param({}, UM_DIA + MINUTO, True, id="mais-de-24h"),
        pytest.param({}, None, True, id="nunca-sincronizou"),
        pytest.param({}, UM_DIA - MINUTO, False, id="menos-de-24h"),
        pytest.param({"ativo": False}, UM_DIA + MINUTO, False, id="inativo"),
        pytest.param({"ativo": False}, None, False, id="inativo-nunca"),
        pytest.param({"resumo_do_token": ""}, None, False, id="sem-token-nunca"),
        pytest.param({"resumo_do_token": ""}, UM_DIA * 9, False, id="token-revogado"),
    ],
)
def test_contrato_sem_contato(cliente, campos, ha, aparece):
    pagina = lista_com(
        cliente,
        **{"resumo_do_token": COM_TOKEN, **campos},
        ultima_sincronizacao=ha and timezone.now() - ha,
    )

    assert "Terminal Exemplo" in pagina
    assert ("sem contato" in pagina.lower()) is aparece


def test_contrato_sem_contato_so_no_terminal_atrasado(cliente, terminal):
    for nome, ha in (("Terminal Atrasado", UM_DIA * 2), ("Terminal em Dia", MINUTO)):
        criar_terminal(
            nome,
            terminal.refeitorio,
            resumo_do_token=resumo(nome),
            ultima_sincronizacao=timezone.now() - ha,
        )

    pagina = texto(cliente.get("/terminais/"))

    assert pagina.lower().count("sem contato") == 1


def test_contrato_lista_nao_faz_uma_consulta_por_terminal(cliente, terminal):
    def consultas():
        with CaptureQueriesContext(connection) as capturadas:
            assert cliente.get("/terminais/").status_code == 200
        return len(capturadas)

    consultas()  # aquece o que o Django guarda em memória
    antes = consultas()
    for n in range(4):
        criar_terminal(f"Terminal {n}", Refeitorio.objects.create(nome=f"Refeitório {n}"))

    assert consultas() == antes


# Incluir e editar


def test_contrato_incluir_grava_o_nome_limpo_e_volta_a_lista(cliente):
    refeitorio = Refeitorio.objects.create(nome="Refeitório Exemplo")
    assert cliente.get("/terminais/novo/").status_code == 200

    resposta = cliente.post("/terminais/novo/", dados("  Fila   Exemplo ", refeitorio))

    confere_ida_para(resposta, "/terminais/")
    lido = Terminal.objects.get()
    assert (lido.nome, lido.refeitorio, lido.ativo) == ("Fila Exemplo", refeitorio, True)


def test_contrato_editar_vem_preenchido_e_so_muda_o_que_e_do_formulario(cliente):
    terminal = criar_terminal(
        resumo_do_token=COM_TOKEN, ultima_sincronizacao=timezone.now(), recusados=3
    )
    campos = LeitorDaPagina(cliente.get(f"/terminais/{terminal.pk}/")).campos
    assert campos["nome"] == {"Terminal Exemplo"}
    assert campos["refeitorio"] == {str(terminal.refeitorio_id)}
    assert campos["ativo"]
    [antes] = retrato()

    resposta = cliente.post(
        f"/terminais/{terminal.pk}/",
        {
            **dados_de(terminal, nome="Nome Novo"),
            "resumo_do_token": resumo("token-invasor"),
            "ultima_sincronizacao": "",
            "recusados": "0",
        },
    )

    confere_ida_para(resposta, "/terminais/")
    assert retrato() == [{**antes, "nome": "Nome Novo"}]


def test_contrato_mudar_so_a_caixa_do_proprio_nome_e_aceito(cliente, terminal):
    alterar(cliente, terminal, nome="TERMINAL EXEMPLO")

    assert do_banco(terminal).nome == "TERMINAL EXEMPLO"


@pytest.mark.parametrize("acao", ["incluir", "editar"])
@pytest.mark.parametrize(
    "digitado", ["Fila Área", "FILA ÁREA", "fila área", "  fila   ÁREA "]
)
def test_contrato_nome_repetido_mostra_que_ja_existe(cliente, terminal, digitado, acao):
    criar_terminal("Fila Área", terminal.refeitorio, ativo=False)
    antes = retrato()
    rota = "/terminais/novo/" if acao == "incluir" else f"/terminais/{terminal.pk}/"

    resposta = cliente.post(rota, dados(digitado))

    assert "já existe" in texto(resposta).lower()
    assert LeitorDaPagina(resposta).campos["nome"] == {digitado}
    assert retrato() == antes


@pytest.mark.parametrize(
    "trocas",
    [
        pytest.param({"nome": ""}, id="nome-vazio"),
        pytest.param({"nome": "   "}, id="nome-so-espacos"),
        pytest.param({"nome": "x" * 101}, id="nome-longo"),
        pytest.param({"nome": "Fila\x00Exemplo"}, id="nome-com-nulo"),
        pytest.param({"refeitorio": ""}, id="refeitorio-vazio"),
        pytest.param({"refeitorio": "abc"}, id="refeitorio-texto"),
        pytest.param({"refeitorio": "999999"}, id="refeitorio-inexistente"),
    ],
)
def test_contrato_dado_invalido_e_recusado_na_tela(cliente, terminal, trocas):
    antes = retrato()

    for rota in ("/terminais/novo/", f"/terminais/{terminal.pk}/"):
        resposta = cliente.post(rota, {**dados("Nome Digitado"), **trocas})
        assert resposta.status_code == 200

    assert retrato() == antes


def test_contrato_id_inexistente_da_404(cliente, terminal):
    # Sem a rota, o 404 passaria à toa.
    assert cliente.get(f"/terminais/{terminal.pk}/").status_code == 200

    for pk in (terminal.pk + 999, 10**30):
        assert cliente.get(f"/terminais/{pk}/").status_code == 404
        for fim in ("", "gerar-token/", "revogar-token/"):
            resposta = cliente.post(f"/terminais/{pk}/{fim}", dados("Nome Novo"))
            assert resposta.status_code == 404


# Refeitório inativo


@pytest.fixture
def encerrado():
    return Refeitorio.objects.create(nome="Refeitório Encerrado", ativo=False)


@pytest.mark.parametrize("acao", ["incluir", "trocar"])
def test_contrato_refeitorio_inativo_e_recusado(cliente, terminal, encerrado, acao):
    objeto = terminal if acao == "trocar" else None
    rota = f"/terminais/{terminal.pk}/" if objeto else "/terminais/novo/"

    recusa(salvar_terminal, objeto, nome="Nome Novo", refeitorio=encerrado, ativo=True)
    antes = retrato()
    resposta = cliente.post(rota, dados("Nome Novo", encerrado))

    assert resposta.status_code == 200
    assert LeitorDaPagina(resposta).campos["nome"] == {"Nome Novo"}
    assert retrato() == antes


@pytest.mark.parametrize("acao", ["incluir", "trocar"])
def test_contrato_servico_confere_o_refeitorio_no_banco(terminal, acao):
    """Quem chama leu o refeitório ativo, e ele foi inativado depois."""
    lido = Refeitorio.objects.create(nome="Refeitório Novo")
    Refeitorio.objects.filter(pk=lido.pk).update(ativo=False)
    objeto = terminal if acao == "trocar" else None

    recusa(salvar_terminal, objeto, nome="Nome Novo", refeitorio=lido, ativo=True)


def test_contrato_refeitorio_atual_e_o_do_banco_e_nao_o_que_foi_lido(encerrado):
    """Outra pessoa já tirou o terminal do refeitório inativo: ele não volta."""
    lido = criar_terminal(refeitorio=encerrado)
    novo = Refeitorio.objects.create(nome="Refeitório Novo")
    Terminal.objects.filter(pk=lido.pk).update(refeitorio=novo)

    recusa(salvar_terminal, lido, nome="Nome Novo", refeitorio=encerrado, ativo=True)


@pytest.mark.parametrize("caminho", ["servico", "tela"])
def test_contrato_refeitorio_atual_inativo_e_mantido_na_edicao(
    cliente, encerrado, caminho
):
    terminal = criar_terminal(refeitorio=encerrado)
    pagina = LeitorDaPagina(cliente.get(f"/terminais/{terminal.pk}/"))
    assert pagina.campos["refeitorio"] == {str(encerrado.pk)}

    if caminho == "servico":
        salvar_terminal(terminal, nome="Nome Novo", refeitorio=encerrado, ativo=True)
    else:
        alterar(cliente, terminal, nome="Nome Novo")

    lido = do_banco(terminal)
    assert (lido.nome, lido.refeitorio) == ("Nome Novo", encerrado)


# Nome com acento escrito de dois jeitos


@pytest.mark.parametrize("formas", [("NFC", "NFD"), ("NFD", "NFC")], ids="-".join)
@pytest.mark.parametrize("nome", ["Fila Área", "FILA ÁREA"])
def test_contrato_acento_escrito_de_outro_jeito_e_o_mesmo_nome(
    cliente, terminal, formas, nome
):
    gravado, digitado = (
        unicodedata.normalize(forma, texto_do_nome)
        for forma, texto_do_nome in zip(formas, ("Fila Área", nome))
    )
    campos = {"refeitorio": terminal.refeitorio, "ativo": True}
    salvar_terminal(nome=gravado, **campos)

    assert "já existe" in recusa(salvar_terminal, nome=digitado, **campos).lower()
    antes = retrato()
    resposta = cliente.post("/terminais/novo/", dados(digitado))
    assert "já existe" in texto(resposta).lower()
    assert retrato() == antes


# Confirmação, sem JavaScript


class LeitorDosEnvios(HTMLParser):
    """Para cada formulário, o texto do `<details>` fechado em que está, ou None."""

    def __init__(self, resposta):
        super().__init__()
        assert resposta.status_code == 200
        self.scripts = 0
        self._aviso = None
        self._envios = []
        self.feed(resposta.content.decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "details":
            assert "open" not in attrs, "o aviso já vem aberto"
            self._aviso = []
        elif tag == "form":
            self._envios.append((attrs.get("action"), self._aviso))
        elif tag == "script":
            self.scripts += 1

    def handle_endtag(self, tag):
        if tag == "details":
            self._aviso = None

    def handle_data(self, data):
        if self._aviso is not None:
            self._aviso.append(data)

    def avisos(self, rota):
        return [
            aviso if aviso is None else " ".join(" ".join(aviso).split())
            for action, aviso in self._envios
            if action == rota
        ]


def avisos(cliente, terminal, acao):
    leitor = LeitorDosEnvios(cliente.get(f"/terminais/{terminal.pk}/"))
    assert leitor.scripts == 0
    return leitor.avisos(f"/terminais/{terminal.pk}/{acao}/")


@pytest.mark.parametrize("acao", ["gerar-token", "revogar-token"])
def test_contrato_com_token_a_acao_pede_confirmacao_com_o_nome(cliente, acao):
    terminal = criar_terminal("Fila Confirmada", resumo_do_token=resumo("token-ficticio"))

    [aviso] = avisos(cliente, terminal, acao)

    assert aviso is not None, "o primeiro clique já envia"
    assert "Fila Confirmada" in aviso
    assert "sem sincronizar" in aviso
    assert ".env" in aviso


def test_contrato_primeiro_token_nao_pede_confirmacao(cliente, terminal):
    assert avisos(cliente, terminal, "gerar-token") == [None]


# Dois envios ao mesmo tempo


def enviar_durante(cliente, rota, campos, mudar):
    """Faz o POST enquanto `mudar` já gravou, mas ainda não confirmou.

    A confirmação só vem quando o POST está parado numa trava desta conexão.
    """
    resultado = {}

    def enviar():
        try:
            resultado["resposta"] = cliente.post(rota, campos)
        except Exception as erro:  # noqa: BLE001 - conferido abaixo, fora da thread
            resultado["erro"] = erro
        finally:
            connection.close()

    envio = threading.Thread(target=enviar, daemon=True)
    esperando = False
    with transaction.atomic(), connection.cursor() as cursor:
        mudar()
        envio.start()
        limite = time.monotonic() + 10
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
    return resultado["resposta"]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("acao", ["incluir", "editar"])
def test_contrato_mesmo_nome_ao_mesmo_tempo_nao_da_erro_500(cliente, terminal, acao):
    rota = "/terminais/novo/" if acao == "incluir" else f"/terminais/{terminal.pk}/"
    assert cliente.get(rota).status_code == 200

    resposta = enviar_durante(
        cliente,
        rota,
        dados("NOME DISPUTADO"),
        lambda: criar_terminal("Nome Disputado", terminal.refeitorio),
    )

    assert "já existe" in texto(resposta).lower()
    assert Terminal.objects.filter(nome__iexact="Nome Disputado").count() == 1


@pytest.mark.django_db(transaction=True)
def test_ca03_editar_durante_a_revogacao_nao_traz_o_token_de_volta(cliente, terminal):
    token, _ = gerar(cliente, terminal)

    resposta = enviar_durante(
        cliente,
        f"/terminais/{terminal.pk}/",
        dados_de(terminal, nome="Nome Novo"),
        lambda: Terminal.objects.filter(pk=terminal.pk).update(resumo_do_token=""),
    )

    confere_ida_para(resposta, "/terminais/")
    assert do_banco(terminal).nome == "Nome Novo"
    assert terminal_do_token(token) is None


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("acao", ["incluir", "trocar"])
def test_contrato_refeitorio_inativado_durante_o_envio_e_recusado(
    cliente, terminal, acao
):
    """O formulário ainda o vê ativo; quem recusa é o serviço, ao gravar."""
    novo = Refeitorio.objects.create(nome="Refeitório Novo")
    rota = f"/terminais/{terminal.pk}/" if acao == "trocar" else "/terminais/novo/"
    antes = retrato()

    resposta = enviar_durante(
        cliente,
        rota,
        dados("Nome Novo", novo),
        lambda: Refeitorio.objects.filter(pk=novo.pk).update(ativo=False),
    )

    assert resposta.status_code == 200
    assert retrato() == antes
    objeto = terminal if acao == "trocar" else None
    mensagem = recusa(
        salvar_terminal, objeto, nome="Nome Novo", refeitorio=novo, ativo=True
    )
    assert mensagem in texto(resposta)


@pytest.mark.django_db(transaction=True)
def test_contrato_refeitorio_atual_inativado_durante_o_envio_e_mantido(
    cliente, terminal
):
    atual = terminal.refeitorio

    resposta = enviar_durante(
        cliente,
        f"/terminais/{terminal.pk}/",
        dados("Nome Novo", atual),
        lambda: Refeitorio.objects.filter(pk=atual.pk).update(ativo=False),
    )

    confere_ida_para(resposta, "/terminais/")
    assert (do_banco(terminal).nome, do_banco(terminal).refeitorio) == ("Nome Novo", atual)


@pytest.mark.django_db(transaction=True)
def test_contrato_terminal_inativado_durante_o_envio_nao_gera_token(cliente, terminal):
    resposta = enviar_durante(
        cliente,
        f"/terminais/{terminal.pk}/gerar-token/",
        {},
        lambda: Terminal.objects.filter(pk=terminal.pk).update(ativo=False),
    )

    assert resposta.status_code < 400
    assert do_banco(terminal).resumo_do_token == ""
