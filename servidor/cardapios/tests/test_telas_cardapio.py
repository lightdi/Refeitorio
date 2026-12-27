"""Spec 030: ver, montar, corrigir e excluir o cardápio. Todos os dados são fictícios.

O CA-07 (visual) é conferido à mão.
"""

from datetime import date, timedelta
from urllib.parse import urlsplit

import pytest
from apoio_cardapio import (
    COPIAR,
    DOMINGO,
    QUARTA,
    QUINTA,
    SABADO,
    SEGUNDA,
    SEMANA,
    SEXTA,
    TELA,
    TERCA,
    Pagina,
    abrir,
    aparecem_nesta_ordem,
    cliente,
    confere_volta,
    criar_cardapio,
    criar_foto,
    criar_item,
    criar_itens,
    editar,
    endereco,
    excluir,
    gravado,
    hoje_e_quarta,  # noqa: F401
    navegador,  # noqa: F401
    parametros,
    relogio,  # noqa: F401
    retrato,
    salvar,
)
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from cardapios.models import Cardapio, Foto, Item

pytestmark = pytest.mark.django_db

DIAS_UTEIS = [SEGUNDA, TERCA, QUARTA, QUINTA, SEXTA]
ENORME = "9" * 30


def confere_recusa(resposta, antes):
    """Fica na tela, com um aviso, e nada muda. Devolve a página."""
    pagina = Pagina(resposta)
    assert any(pagina.avisos)
    assert retrato() == antes
    return pagina


def confere_aviso_de_outra_pessoa(pagina):
    assert any("outra pessoa" in aviso.lower() for aviso in pagina.avisos)


# CA-05: permissão

ROTAS = [
    ("get", TELA),
    ("post", TELA),
    ("get", endereco(QUINTA)),
    ("post", endereco(QUINTA)),
    ("get", endereco(QUINTA) + "excluir/"),
    ("post", endereco(QUINTA) + "excluir/"),
    ("get", COPIAR),
    ("post", COPIAR),
]
DE_POST = [endereco(QUINTA), endereco(QUINTA) + "excluir/", COPIAR]


def dados_que_mudariam():
    """Servem às três rotas de POST. A versão é a certa."""
    criar_cardapio(QUINTA, "Arroz")
    chefia = cliente(superusuario=True, login="chefia")
    return {
        "itens": [criar_item("Suco").pk],
        "foto": "",
        "versao": editar(chefia, QUINTA).edicao(QUINTA).versao,
        "semana": str(QUINTA),
        "refeicao": "almoco",
    }


@pytest.mark.parametrize(("metodo", "rota"), ROTAS)
@pytest.mark.parametrize("grupos", [["Alunos"], []], ids=["alunos", "sem-perfil"])
def test_ca05_sem_o_perfil_cardapio_recebe_403(grupos, metodo, rota):
    dados = dados_que_mudariam()
    antes = retrato()

    resposta = getattr(cliente(*grupos), metodo)(rota, dados)

    assert resposta.status_code == 403
    assert retrato() == antes


@pytest.mark.parametrize(("metodo", "rota"), ROTAS)
def test_ca05_anonimo_vai_para_entrar(metodo, rota):
    dados = dados_que_mudariam()
    antes = retrato()

    resposta = getattr(Client(), metodo)(rota, dados)

    assert resposta.status_code == 302
    assert urlsplit(resposta["Location"]).path == "/entrar/"
    assert retrato() == antes


@pytest.mark.parametrize("rota", DE_POST)
@pytest.mark.parametrize(
    ("grupos", "superusuario"),
    [(["Cardápio"], False), (["Cardápio", "Alunos"], False), ([], True)],
    ids=["cardapio", "dois-perfis", "superusuario"],
)
def test_ca05_quem_pode_consegue(grupos, superusuario, rota):
    dados = dados_que_mudariam()
    antes = retrato()

    confere_volta(cliente(*grupos, superusuario=superusuario).post(rota, dados))

    assert retrato() != antes


@pytest.mark.parametrize("rota", DE_POST)
def test_contrato_sem_o_codigo_do_csrf_e_recusado(rota):
    dados = dados_que_mudariam()
    antes = retrato()

    resposta = cliente("Cardápio", enforce_csrf_checks=True).post(rota, dados)

    assert resposta.status_code == 403
    assert retrato() == antes


@pytest.mark.parametrize("rota", DE_POST)
def test_contrato_o_formulario_da_pagina_e_aceito_com_o_csrf_ligado(rota):
    criar_cardapio(QUINTA, "Arroz")
    antes = retrato()
    pessoa = cliente("Cardápio", enforce_csrf_checks=True)

    formulario = editar(pessoa, QUINTA).formulario(rota)
    confere_volta(pessoa.post(rota, formulario.campos))

    assert retrato() != antes


@pytest.mark.parametrize("rota", DE_POST)
def test_contrato_get_em_rota_de_post_da_405(navegador, rota):
    dados = dados_que_mudariam()
    antes = retrato()

    assert navegador.get(rota, dados).status_code == 405
    assert retrato() == antes


# Menu


@pytest.mark.parametrize(
    ("grupos", "superusuario", "aparece"),
    [(["Cardápio"], False, True), ([], True, True), (["Alunos"], False, False)],
    ids=["cardapio", "superusuario", "alunos"],
)
def test_contrato_menu_tem_so_o_cardapio(grupos, superusuario, aparece):
    menu = Pagina(cliente(*grupos, superusuario=superusuario).get("/")).menu

    do_cardapio = {n: url for n, url in menu.items() if url.startswith(TELA)}
    assert do_cardapio == ({"Cardápio": TELA} if aparece else {})


def test_contrato_a_tela_leva_aos_itens_e_as_fotos(navegador):
    assert {"/cardapio/itens/", "/cardapio/fotos/"} <= set(abrir(navegador).links)


# A semana


def test_contrato_abre_na_semana_atual_no_almoco(navegador):
    criar_cardapio(SEGUNDA, "Arroz do almoço")
    criar_cardapio(SEGUNDA, "Pão do café", refeicao="cafe")
    criar_cardapio(SEGUNDA + SEMANA, "Sopa seguinte")
    criar_cardapio(SEGUNDA - SEMANA, "Sopa anterior")

    pagina = abrir(navegador)

    assert list(pagina.dias) == DIAS_UTEIS
    assert "Arroz do almoço" in pagina.dias[SEGUNDA].texto
    for outro in ("Pão do café", "Sopa seguinte", "Sopa anterior"):
        assert outro not in pagina.texto
    assert pagina.edicao() is None


@pytest.mark.parametrize("dia", [SEGUNDA, QUARTA, SEXTA, SABADO, DOMINGO], ids=str)
@pytest.mark.parametrize("refeicao", ["cafe", "almoco", "janta"])
def test_contrato_qualquer_dia_da_semana_serve(navegador, dia, refeicao):
    for nome in ("cafe", "almoco", "janta"):
        criar_cardapio(TERCA + SEMANA, f"Prato de {nome}", refeicao=nome)

    pagina = abrir(navegador, semana=str(dia + SEMANA), refeicao=refeicao)

    assert list(pagina.dias) == [d + SEMANA for d in DIAS_UTEIS]
    assert pagina.dias[TERCA + SEMANA].texto.count("Prato de") == 1
    assert f"Prato de {refeicao}" in pagina.dias[TERCA + SEMANA].texto


@pytest.mark.parametrize(
    "semana",
    ["", "abc", "2026-02-30", "2026-13-01", "16/12/2026", "0000-01-01", "10000-01-01",
     "2026-12-16\0", "2026-12-16T10:00", ENORME],
)
def test_contrato_semana_invalida_cai_na_atual(navegador, semana):
    assert list(abrir(navegador, semana=semana).dias) == DIAS_UTEIS


@pytest.mark.parametrize("refeicao", ["", "ceia", "ALMOCO", "almoco\0", "x" * 500])
def test_contrato_refeicao_invalida_cai_no_almoco(navegador, refeicao):
    criar_cardapio(TERCA + SEMANA, "Arroz do almoço")

    pagina = abrir(navegador, semana=str(TERCA + SEMANA), refeicao=refeicao)

    assert "Arroz do almoço" in pagina.dias[TERCA + SEMANA].texto


@pytest.mark.parametrize(
    "dia", ["0001-01-01", "0001-01-07", "0001-01-08", "9999-12-24", "9999-12-31"]
)
def test_contrato_semana_no_limite_do_calendario_nao_da_erro(navegador, dia):
    assert navegador.get(TELA, {"semana": dia}).status_code == 200
    assert navegador.get(TELA, {"semana": dia, "dia": dia}).status_code == 200


@pytest.mark.parametrize(
    ("quando", "segunda"),
    [
        ((2026, 12, 20, 22, 0), SEGUNDA),
        ((2026, 12, 20, 23, 59), SEGUNDA),
        ((2026, 12, 21, 0, 1), SEGUNDA + SEMANA),
    ],
    ids=["domingo-22h", "domingo-23h59", "segunda-0h01"],
)
def test_contrato_a_semana_atual_e_a_de_fortaleza(relogio, quando, segunda):  # noqa: F811
    """Às 22h de domingo em Fortaleza já é segunda em UTC."""
    relogio(*quando)

    assert next(iter(abrir(cliente("Cardápio")).dias)) == segunda


def test_contrato_sabado_e_domingo_so_aparecem_com_cardapio(navegador):
    criar_cardapio(SABADO, "Arroz")
    criar_cardapio(DOMINGO, "Suco", refeicao="janta")

    assert list(abrir(navegador).dias) == [*DIAS_UTEIS, SABADO]
    assert DOMINGO in abrir(navegador, refeicao="janta").dias
    assert list(abrir(navegador, refeicao="cafe").dias) == DIAS_UTEIS


def test_contrato_um_botao_leva_ao_sabado_e_ao_domingo(navegador):
    """Direto, ou por uma página que mostra os dois."""
    links = [x for x in abrir(navegador).links if x.startswith((TELA + "?", "?"))]
    assert links
    for link in list(links):
        seguinte = link if link.startswith("/") else TELA + link
        links += Pagina(navegador.get(seguinte)).links

    edicoes = {parametros(link).get("dia") for link in links}

    assert {str(SABADO), str(DOMINGO)} <= edicoes


@pytest.mark.parametrize("dia", [SABADO, DOMINGO], ids=str)
def test_contrato_fim_de_semana_pode_ser_montado_e_excluido(navegador, dia):
    destino = confere_volta(salvar(navegador, dia, criar_itens("Arroz")))
    assert "Arroz" in Pagina(navegador.get(destino)).dias[dia].texto

    confere_volta(excluir(navegador, dia))
    assert list(abrir(navegador).dias) == DIAS_UTEIS


def test_contrato_links_mudam_de_semana_e_de_refeicao_sem_perder_a_outra(navegador):
    links = abrir(navegador, semana=str(QUARTA + SEMANA), refeicao="janta").links
    destinos = set()
    for link in links:
        valores = parametros(link)
        if "semana" in valores and "dia" not in valores:
            dia = date.fromisoformat(valores["semana"])
            destinos.add(((dia - SEGUNDA) // SEMANA, valores.get("refeicao")))

    assert {(0, "janta"), (2, "janta"), (1, "cafe"), (1, "almoco")} <= destinos


def test_contrato_cada_dia_leva_a_sua_edicao(navegador):
    criar_cardapio(TERCA, "Arroz")

    for dia, quadro in abrir(navegador, refeicao="cafe").dias.items():
        assert {"semana", "refeicao", "dia"} <= set(parametros(quadro.links[0]))
        assert parametros(quadro.links[0])["dia"] == str(dia)
        assert parametros(quadro.links[0])["refeicao"] == "cafe"


def test_contrato_numero_de_consultas_da_semana_e_fixo(navegador):
    def consultas(**outros):
        with CaptureQueriesContext(connection) as captura:
            abrir(navegador, semana=str(QUARTA), **outros)
        return len(captura)

    criar_cardapio(SEGUNDA, "Item 0", foto=criar_foto("Foto 0"))
    consultas()
    antes = consultas(), consultas(dia=str(SEGUNDA))

    for n in range(1, 7):
        criar_cardapio(
            SEGUNDA + timedelta(days=n),
            *[f"Item {n} {letra}" for letra in "abcde"],
            foto=criar_foto(f"Foto {n}"),
        )
    for n in range(5):
        Cardapio.objects.get(data=SEGUNDA).itens.create(
            item=criar_item(f"Outro {n}"), ordem=n + 2
        )

    assert (consultas(), consultas(dia=str(SEGUNDA))) == antes


# CA-01: montar um dia


@pytest.mark.parametrize("refeicao", ["cafe", "almoco", "janta"])
def test_ca01_itens_e_foto_aparecem_na_ordem_escolhida(navegador, refeicao):
    arroz, bife, suco = criar_itens("Arroz", "Bife", "Suco")
    foto = criar_foto("Bife acebolado")

    resposta = salvar(navegador, QUINTA, [suco, arroz, bife], foto, refeicao=refeicao)

    pagina = Pagina(navegador.get(confere_volta(resposta)))
    quadro = pagina.dias[QUINTA]
    assert aparecem_nesta_ordem(quadro.texto, "Suco", "Arroz", "Bife")
    imagens = [e["src"] for e in quadro.todos() if e.tag == "img"]
    assert f"/cardapio/fotos/arquivo/{foto.resumo}.jpg" in imagens
    assert gravado(QUINTA, refeicao) == (["Suco", "Arroz", "Bife"], "Bife acebolado")
    assert Cardapio.objects.count() == 1


def test_ca01_depois_de_salvar_volta_a_mesma_semana_e_refeicao(navegador):
    dia = QUINTA + 3 * SEMANA

    destino = confere_volta(
        salvar(navegador, dia, criar_itens("Arroz"), refeicao="janta")
    )

    assert "Arroz" in Pagina(navegador.get(destino)).dias[dia].texto


def test_ca01_foto_e_opcional_e_pode_ser_tirada(navegador):
    (arroz,) = criar_itens("Arroz")
    confere_volta(salvar(navegador, QUINTA, [arroz]))
    assert gravado(QUINTA) == (["Arroz"], None)

    confere_volta(salvar(navegador, QUINTA, [arroz], criar_foto("Prato")))
    assert gravado(QUINTA) == (["Arroz"], "Prato")

    confere_volta(salvar(navegador, QUINTA, [arroz]))
    assert gravado(QUINTA) == (["Arroz"], None)


@pytest.mark.parametrize(
    "ordem",
    [["B", "A", "C"], ["C", "B", "A"], ["B", "C", "A"], ["C"], ["D", "A"],
     ["D", "C", "B", "A"], ["A", "D", "B", "C"], ["A", "B", "C"]],
    ids="".join,
)
def test_ca01_mudar_a_ordem_incluir_e_tirar(navegador, ordem):
    """A unicidade da ordem é conferida a cada linha gravada."""
    criar_cardapio(QUINTA, "Prato A", "Prato B", "Prato C")
    nomes = [f"Prato {letra}" for letra in ordem]

    confere_volta(salvar(navegador, QUINTA, criar_itens(*nomes)))

    assert gravado(QUINTA) == (nomes, None)
    assert editar(navegador, QUINTA).edicao(QUINTA).itens == [
        item.pk for item in criar_itens(*nomes)
    ]


@pytest.mark.parametrize("nomes", [[], ["Suco", "Bife"]], ids=["vazio", "existente"])
def test_ca01_da_para_incluir_um_item_sem_javascript(navegador, nomes):
    """O navegador envia os campos da página, com o item marcado no seletor."""
    if nomes:
        criar_cardapio(QUINTA, *nomes)
    (arroz,) = criar_itens("Arroz")
    formulario = editar(navegador, QUINTA).edicao(QUINTA)
    (seletor,) = [
        e
        for e in formulario.elemento.todos()
        if e.tag == "select"
        and str(arroz.pk) in [o["value"] for o in e.todos() if o.tag == "option"]
    ]
    dados = dict(formulario.campos)
    if seletor["name"]:
        # Ele é o último dos `itens` e vinha sem nada escolhido.
        *outros, vazio = dados[seletor["name"]]
        assert vazio == ""
        dados[seletor["name"]] = [*outros, str(arroz.pk)]

    confere_volta(navegador.post(endereco(QUINTA), dados))

    assert gravado(QUINTA) == ([*nomes, "Arroz"], None)


def test_ca01_a_edicao_abre_com_o_que_esta_gravado(navegador):
    foto = criar_foto("Bife acebolado")
    criar_foto("Outra foto")
    criar_item("Farofa")
    cardapio = criar_cardapio(QUINTA, "Suco", "Arroz", foto=foto)
    criar_cardapio(QUINTA, "Pão", refeicao="cafe")

    pagina = editar(navegador, QUINTA)

    edicao = pagina.edicao(QUINTA)
    assert edicao.itens == list(cardapio.itens.values_list("item_id", flat=True))
    assert edicao.foto == foto.pk
    assert edicao.versao
    # O que pode ser escolhido.
    assert "Farofa" in pagina.texto
    assert "Outra foto" in pagina.texto


def test_ca01_a_edicao_de_um_dia_vazio_abre_vazia(navegador):
    criar_item("Arroz")
    criar_foto("Prato")

    edicao = editar(navegador, QUINTA).edicao(QUINTA)

    assert (edicao.itens, edicao.foto, edicao.versao) == ([], None, "")


@pytest.mark.parametrize("dia", ["", "abc", "2026-02-30", "2026-12-17\0", ENORME])
def test_contrato_dia_invalido_nao_abre_a_edicao(navegador, dia):
    pagina = abrir(navegador, semana=str(QUARTA), dia=dia)

    assert list(pagina.dias) == DIAS_UTEIS
    assert pagina.edicao() is None


@pytest.mark.parametrize(
    "dia", [QUARTA + SEMANA, SABADO + SEMANA, DOMINGO - SEMANA], ids=str
)
def test_contrato_dia_de_outra_semana_e_ignorado(navegador, dia):
    criar_cardapio(dia, "Sopa")

    pagina = abrir(navegador, semana=str(QUARTA), dia=str(dia))

    assert list(pagina.dias) == DIAS_UTEIS
    assert pagina.edicao() is None
    assert "Sopa" not in pagina.dias[QUARTA].texto


# Recusas


@pytest.mark.parametrize("com_cardapio", [True, False], ids=["existente", "novo"])
@pytest.mark.parametrize("itens", [[], [""]], ids=["sem-campo", "campo-vazio"])
def test_contrato_sem_nenhum_item_e_recusado(navegador, com_cardapio, itens):
    if com_cardapio:
        criar_cardapio(QUINTA, "Arroz")
    foto = criar_foto("Prato")
    antes = retrato()

    pagina = confere_recusa(salvar(navegador, QUINTA, itens, foto), antes)

    edicao = pagina.edicao(QUINTA)
    assert (edicao.itens, edicao.foto) == ([], foto.pk)


@pytest.mark.parametrize("com_cardapio", [True, False], ids=["existente", "novo"])
@pytest.mark.parametrize(
    "ruim", ["repetido", "inativo", "0", "-1", "999999", "abc", "1.5", "1\0", ENORME]
)
def test_contrato_item_que_nao_serve_e_recusado(navegador, com_cardapio, ruim):
    if com_cardapio:
        criar_cardapio(QUINTA, "Feijão")
    suco, arroz = criar_itens("Suco", "Arroz")
    foto = criar_foto("Prato")
    if ruim == "repetido":
        ruim = suco
    elif ruim == "inativo":
        ruim = criar_item("Buchada", ativo=False)
    antes = retrato()

    pagina = confere_recusa(salvar(navegador, QUINTA, [suco, arroz, ruim], foto), antes)

    # O que foi digitado continua, na mesma ordem.
    edicao = pagina.edicao(QUINTA)
    assert edicao.itens[:2] == [suco.pk, arroz.pk]
    assert edicao.foto == foto.pk


@pytest.mark.parametrize("com_cardapio", [True, False], ids=["existente", "novo"])
@pytest.mark.parametrize("ruim", ["inativa", "0", "-1", "999999", "abc", "1\0", ENORME])
def test_contrato_foto_que_nao_serve_e_recusada(navegador, com_cardapio, ruim):
    if com_cardapio:
        criar_cardapio(QUINTA, "Feijão")
    suco, arroz = criar_itens("Suco", "Arroz")
    if ruim == "inativa":
        ruim = criar_foto("Prato antigo", ativo=False)
    antes = retrato()

    pagina = confere_recusa(salvar(navegador, QUINTA, [suco, arroz], ruim), antes)

    assert pagina.edicao(QUINTA).itens == [suco.pk, arroz.pk]


@pytest.mark.parametrize("acao", ["", "excluir/"])
@pytest.mark.parametrize(
    "caminho",
    ["2026-12-17/ceia", "2026-12-17/ALMOCO", "2026-02-30/almoco", "2026-13-01/almoco",
     "0000-01-01/almoco", "10000-01-01/almoco", "abc/almoco"],
)
def test_contrato_endereco_invalido_da_404_e_nao_grava(navegador, caminho, acao):
    dados = dados_que_mudariam()
    antes = retrato()
    # Sem a rota, o 404 passaria à toa.
    assert navegador.get(endereco(QUINTA) + acao).status_code == 405

    assert navegador.post(f"{TELA}{caminho}/{acao}", dados).status_code == 404
    assert retrato() == antes


@pytest.mark.parametrize("dia", ["0001-01-01", "9999-12-31"])
def test_contrato_salvar_no_limite_do_calendario_nao_da_erro(navegador, dia):
    (arroz,) = criar_itens("Arroz")
    assert editar(navegador, QUINTA).edicao(QUINTA)

    dados = {"itens": [arroz.pk], "foto": "", "versao": ""}
    resposta = navegador.post(endereco(dia), dados, follow=True)

    assert resposta.status_code in (200, 404)


# CA-03: inativos


def test_ca03_cardapio_antigo_continua_mostrando_os_inativos(navegador):
    foto = criar_foto("Prato antigo", ativo=False)
    buchada = criar_item("Buchada", ativo=False)
    criar_cardapio(SEGUNDA, "Arroz", buchada, foto=foto)

    pagina = editar(navegador, SEGUNDA)

    quadro = pagina.dias[SEGUNDA]
    assert aparecem_nesta_ordem(quadro.texto, "Arroz", "Buchada")
    assert any(foto.resumo in e["src"] for e in quadro.todos() if e.tag == "img")
    edicao = pagina.edicao(SEGUNDA)
    assert buchada.pk in edicao.itens
    assert edicao.foto == foto.pk


def test_ca03_inativos_podem_ser_salvos_de_novo_no_mesmo_cardapio(navegador):
    foto = criar_foto("Prato antigo", ativo=False)
    buchada = criar_item("Buchada", ativo=False)
    arroz, suco = criar_itens("Arroz", "Suco")
    criar_cardapio(QUINTA, arroz, buchada, foto=foto)

    confere_volta(salvar(navegador, QUINTA, [buchada, suco, arroz], foto))

    assert gravado(QUINTA) == (["Buchada", "Suco", "Arroz"], "Prato antigo")


@pytest.mark.parametrize("qual", ["item", "foto"])
def test_ca03_inativo_tirado_do_cardapio_nao_volta(navegador, qual):
    foto = criar_foto("Prato antigo", ativo=False)
    buchada = criar_item("Buchada", ativo=False)
    (arroz,) = criar_itens("Arroz")
    criar_cardapio(QUINTA, arroz, buchada, foto=foto)
    confere_volta(salvar(navegador, QUINTA, [arroz]))
    antes = retrato()

    if qual == "item":
        resposta = salvar(navegador, QUINTA, [arroz, buchada])
    else:
        resposta = salvar(navegador, QUINTA, [arroz], foto)

    confere_recusa(resposta, antes)


@pytest.mark.parametrize(
    ("dia", "refeicao"), [(SEXTA, "almoco"), (QUINTA, "janta")], ids=["dia", "refeicao"]
)
def test_ca03_inativo_de_um_cardapio_nao_entra_em_outro(navegador, dia, refeicao):
    foto = criar_foto("Prato antigo", ativo=False)
    buchada = criar_item("Buchada", ativo=False)
    (arroz,) = criar_itens("Arroz")
    criar_cardapio(QUINTA, arroz, buchada, foto=foto)
    antes = retrato()

    confere_recusa(salvar(navegador, dia, [arroz, buchada], refeicao=refeicao), antes)
    confere_recusa(salvar(navegador, dia, [arroz], foto, refeicao=refeicao), antes)


def test_ca03_inativos_nao_sao_oferecidos_para_escolha(navegador):
    criar_foto("Prato antigo", ativo=False)
    criar_item("Buchada", ativo=False)

    pagina = editar(navegador, QUINTA)

    assert pagina.edicao(QUINTA)
    assert b"Buchada" not in navegador.get(
        TELA, {"semana": str(QUINTA), "dia": str(QUINTA)}
    ).content
    assert "Prato antigo" not in pagina.texto


# CA-04: duas pessoas no mesmo dia


@pytest.mark.parametrize("com_cardapio", [True, False], ids=["existente", "novo"])
def test_ca04_a_segunda_pessoa_e_avisada_e_nao_apaga_a_mudanca(navegador, com_cardapio):
    if com_cardapio:
        criar_cardapio(QUINTA, "Feijão")
    outra = cliente("Cardápio", login="outra.pessoa")
    bife, suco, sopa = criar_itens("Bife", "Suco", "Sopa")
    foto = criar_foto("Prato")
    versao = editar(navegador, QUINTA).edicao(QUINTA).versao
    confere_volta(salvar(outra, QUINTA, [bife]))
    antes = retrato()

    pagina = confere_recusa(
        salvar(navegador, QUINTA, [suco, sopa], foto, versao=versao), antes
    )

    confere_aviso_de_outra_pessoa(pagina)
    assert "Bife" in pagina.dias[QUINTA].texto
    edicao = pagina.edicao(QUINTA)
    assert (edicao.itens, edicao.foto) == ([suco.pk, sopa.pk], foto.pk)


def test_ca04_depois_do_aviso_a_pessoa_pode_salvar_o_seu(navegador):
    """Já viu o que estava gravado: enviar de novo é uma escolha dela."""
    criar_cardapio(QUINTA, "Feijão")
    bife, suco = criar_itens("Bife", "Suco")
    versao = editar(navegador, QUINTA).edicao(QUINTA).versao
    confere_volta(salvar(navegador, QUINTA, [bife]))
    recusa = Pagina(salvar(navegador, QUINTA, [suco], versao=versao)).edicao(QUINTA)

    confere_volta(salvar(navegador, QUINTA, [suco], versao=recusa.versao))

    assert gravado(QUINTA) == (["Suco"], None)


def test_ca04_outra_recusa_nao_esconde_a_mudanca_da_primeira(navegador):
    """O erro nos itens não pode trocar a versão velha pela nova sem avisar."""
    criar_cardapio(QUINTA, "Feijão")
    bife, suco = criar_itens("Bife", "Suco")
    versao = editar(navegador, QUINTA).edicao(QUINTA).versao
    confere_volta(salvar(navegador, QUINTA, [bife]))
    antes = retrato()

    pagina = confere_recusa(salvar(navegador, QUINTA, [], versao=versao), antes)

    if not any("outra pessoa" in aviso.lower() for aviso in pagina.avisos):
        nova = pagina.edicao(QUINTA).versao
        pagina = confere_recusa(salvar(navegador, QUINTA, [suco], versao=nova), antes)
        confere_aviso_de_outra_pessoa(pagina)


@pytest.mark.parametrize(
    "versao", ["", "abc", "2026-12-16", "1\0", ENORME, "2026-12-16T10:00:00", None]
)
def test_ca04_versao_ausente_ou_invalida_nao_salva_nem_exclui(navegador, versao):
    criar_cardapio(QUINTA, "Feijão")
    (suco,) = criar_itens("Suco")
    assert editar(navegador, QUINTA).edicao(QUINTA).versao
    antes = retrato()
    dados = {"itens": [suco.pk], "foto": ""}
    if versao is not None:
        dados["versao"] = versao

    pagina = confere_recusa(navegador.post(endereco(QUINTA), dados), antes)
    assert pagina.edicao(QUINTA).itens == [suco.pk]

    resposta = navegador.post(endereco(QUINTA) + "excluir/", dados, follow=True)
    confere_recusa(resposta, antes)


def test_ca04_dia_excluido_enquanto_isso_nao_volta_sem_aviso(navegador):
    criar_cardapio(QUINTA, "Feijão")
    (suco,) = criar_itens("Suco")
    versao = editar(navegador, QUINTA).edicao(QUINTA).versao
    confere_volta(excluir(navegador, QUINTA))

    pagina = confere_recusa(salvar(navegador, QUINTA, [suco], versao=versao), [])

    confere_aviso_de_outra_pessoa(pagina)
    assert "Feijão" not in pagina.dias[QUINTA].texto
    assert pagina.edicao(QUINTA).itens == [suco.pk]


def test_ca04_dia_excluido_e_montado_de_novo_tem_outra_versao(navegador):
    criar_cardapio(QUINTA, "Feijão")
    (suco,) = criar_itens("Suco")
    versao = editar(navegador, QUINTA).edicao(QUINTA).versao
    confere_volta(excluir(navegador, QUINTA))
    confere_volta(salvar(navegador, QUINTA, criar_itens("Bife")))
    antes = retrato()

    confere_recusa(salvar(navegador, QUINTA, [suco], versao=versao), antes)


@pytest.mark.parametrize("mudanca", ["ordem", "foto"])
def test_ca04_mudar_so_a_ordem_ou_a_foto_tambem_conta(navegador, mudanca):
    criar_cardapio(QUINTA, "Arroz", "Bife")
    arroz, bife = criar_itens("Arroz", "Bife")
    versao = editar(navegador, QUINTA).edicao(QUINTA).versao
    if mudanca == "ordem":
        confere_volta(salvar(navegador, QUINTA, [bife, arroz]))
    else:
        confere_volta(salvar(navegador, QUINTA, [arroz, bife], criar_foto("Prato")))
    antes = retrato()

    confere_recusa(salvar(navegador, QUINTA, [arroz], versao=versao), antes)


def test_ca04_mudar_outra_refeicao_ou_outro_dia_nao_atrapalha(navegador):
    criar_cardapio(QUINTA, "Arroz")
    (suco,) = criar_itens("Suco")
    versao = editar(navegador, QUINTA).edicao(QUINTA).versao
    confere_volta(salvar(navegador, QUINTA, [suco], refeicao="janta"))
    confere_volta(salvar(navegador, SEXTA, [suco]))

    confere_volta(salvar(navegador, QUINTA, [suco], versao=versao))

    assert gravado(QUINTA) == (["Suco"], None)


# Dia passado


def avisa_dia_passado(navegador, dia):
    pagina = editar(navegador, dia)
    assert pagina.edicao(dia)
    avisos = " ".join(pagina.avisos).lower()
    return "passou" in avisos or "passado" in avisos


def test_contrato_dia_passado_pode_ser_corrigido_com_aviso(navegador):
    criar_cardapio(TERCA, "Arroz")
    assert avisa_dia_passado(navegador, TERCA)

    confere_volta(salvar(navegador, TERCA, criar_itens("Suco")))
    assert gravado(TERCA) == (["Suco"], None)

    confere_volta(excluir(navegador, TERCA))
    assert gravado(TERCA) is None


def test_contrato_hoje_e_dia_futuro_nao_tem_aviso(navegador):
    assert not avisa_dia_passado(navegador, QUARTA)
    assert not avisa_dia_passado(navegador, QUINTA)


def test_contrato_as_22h_o_dia_ainda_nao_passou(relogio):  # noqa: F811
    relogio(2026, 12, 20, 22, 0)
    pessoa = cliente("Cardápio")

    assert not avisa_dia_passado(pessoa, DOMINGO)
    assert avisa_dia_passado(pessoa, SABADO)


# CA-06: excluir


def test_ca06_excluido_some_da_semana_e_itens_e_foto_ficam(navegador):
    foto = criar_foto("Prato")
    criar_cardapio(QUINTA, "Feijão", "Arroz", foto=foto)
    criar_cardapio(QUINTA, "Feijão", refeicao="janta", foto=foto)
    criar_cardapio(SEXTA, "Arroz")

    destino = confere_volta(excluir(navegador, QUINTA))

    quadro = Pagina(navegador.get(destino)).dias[QUINTA]
    assert "Feijão" not in quadro.texto
    assert gravado(QUINTA) is None
    assert gravado(QUINTA, "janta") == (["Feijão"], "Prato")
    assert gravado(SEXTA) == (["Arroz"], None)
    assert set(Item.objects.values_list("nome", "ativo")) == {
        ("Feijão", True),
        ("Arroz", True),
    }
    assert Foto.objects.get().ativo


def test_ca06_a_tela_pede_confirmacao_para_excluir(navegador):
    """Como no token do terminal: o botão só aparece ao abrir um `<details>`."""
    criar_cardapio(QUINTA, "Feijão")
    rota = endereco(QUINTA) + "excluir/"

    pagina = editar(navegador, QUINTA)
    exclusao = pagina.formulario(rota)

    assert exclusao.versao == pagina.edicao(QUINTA).versao
    fechados = [
        e for e in exclusao.elemento.acima() if e.tag == "details" and "open" not in e
    ]
    assert fechados
    assert editar(navegador, SEXTA).formulario(endereco(SEXTA) + "excluir/") is None


def test_ca06_excluir_o_que_outra_pessoa_mudou_e_recusado(navegador):
    criar_cardapio(QUINTA, "Feijão")
    versao = editar(navegador, QUINTA).edicao(QUINTA).versao
    confere_volta(salvar(navegador, QUINTA, criar_itens("Bife")))
    antes = retrato()

    rota = endereco(QUINTA) + "excluir/"
    resposta = navegador.post(rota, {"versao": versao}, follow=True)

    pagina = confere_recusa(resposta, antes)
    confere_aviso_de_outra_pessoa(pagina)


def test_ca06_excluir_duas_vezes_nao_da_erro(navegador):
    criar_cardapio(QUINTA, "Feijão")
    criar_cardapio(SEXTA, "Arroz")
    versao = editar(navegador, QUINTA).edicao(QUINTA).versao
    confere_volta(excluir(navegador, QUINTA, versao=versao))
    antes = retrato()

    for repetida in (versao, ""):
        rota = endereco(QUINTA) + "excluir/"
        resposta = navegador.post(rota, {"versao": repetida}, follow=True)
        assert resposta.status_code == 200
        assert retrato() == antes


# Nomes com HTML


def test_contrato_nomes_com_html_sao_escapados(navegador):
    item = criar_item("</script><b>Feijão</b>")
    foto = criar_foto("</script><i>Prato</i>")
    criar_cardapio(QUINTA, item, foto=foto)

    endereco_da_edicao = {"semana": str(QUINTA), "dia": str(QUINTA)}
    aberta = navegador.get(TELA, endereco_da_edicao)
    recusada = salvar(navegador, QUINTA, [item, item], foto)

    for resposta in (aberta, recusada):
        assert "<b>Feijão</b>" in Pagina(resposta).dias[QUINTA].texto
        assert b"<b>Feij" not in resposta.content
        assert b"<i>Prato" not in resposta.content
