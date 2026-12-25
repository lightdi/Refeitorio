"""Spec 030: "Copiar esta semana". Todos os dados são fictícios."""

import re
from datetime import date, timedelta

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
    TERCA,
    Pagina,
    abrir,
    confere_volta,
    copiar,
    criar_cardapio,
    criar_foto,
    criar_item,
    gravado,
    hoje_e_quarta,  # noqa: F401
    navegador,  # noqa: F401
    relogio,  # noqa: F401
    retrato,
)

from cardapios.models import Cardapio

pytestmark = pytest.mark.django_db

NOMES = {
    SEGUNDA: "segunda",
    TERCA: "terça",
    QUARTA: "quarta",
    QUINTA: "quinta",
    SEXTA: "sexta",
    SABADO: "sábado",
    DOMINGO: "domingo",
}
DIAS_UTEIS = list(NOMES)[:5]


def montar_semana(dias=DIAS_UTEIS, **opcoes):
    for dia in dias:
        criar_cardapio(dia, f"Suco de {dia}", "Arroz", **opcoes)


def avisos_da_copia(navegador, resposta):
    return Pagina(navegador.get(confere_volta(resposta))).avisos


def dias_ditos_preenchidos(avisos):
    """Os dias, pelo nome ou pela data, na frase que diz que já estavam preenchidos."""
    frases = [f for aviso in avisos for f in re.split(r"[.!;]", aviso.lower())]
    frase = " ".join(f for f in frases if re.search(r"\bjá\b", f))
    return {
        dia for dia, nome in NOMES.items() if nome in frase or f"{dia + SEMANA:%d/%m}" in frase
    }


def test_ca02_a_quarta_preenchida_nao_muda_e_os_outros_sao_copiados(navegador):
    foto = criar_foto("Prato")
    montar_semana(foto=foto)
    criar_cardapio(QUARTA + SEMANA, "Sopa")
    antes = {linha[0]: linha for linha in retrato()}

    avisos = avisos_da_copia(navegador, copiar(navegador, SEGUNDA))

    depois = {linha[0]: linha for linha in retrato()}
    assert {dia: depois[dia] for dia in antes} == antes
    for dia in (SEGUNDA, TERCA, QUINTA, SEXTA):
        assert gravado(dia + SEMANA) == ([f"Suco de {dia}", "Arroz"], "Prato")
    assert Cardapio.objects.count() == 10
    assert dias_ditos_preenchidos(avisos) == {QUARTA}


@pytest.mark.parametrize("dia", [SEGUNDA, QUARTA, DOMINGO], ids=str)
def test_ca02_semana_seguinte_vazia_recebe_tudo(navegador, dia):
    """Qualquer dia da semana serve."""
    montar_semana()
    antes = retrato()

    avisos = avisos_da_copia(navegador, copiar(navegador, dia))

    assert retrato()[:5] == antes
    for util in DIAS_UTEIS:
        assert gravado(util + SEMANA) == ([f"Suco de {util}", "Arroz"], None)
    assert Cardapio.objects.count() == 10
    assert any(avisos)
    assert dias_ditos_preenchidos(avisos) == set()


def test_ca02_semana_seguinte_cheia_nao_muda(navegador):
    montar_semana()
    montar_semana([dia + SEMANA for dia in DIAS_UTEIS])
    antes = retrato()

    avisos = avisos_da_copia(navegador, copiar(navegador, SEGUNDA))

    assert retrato() == antes
    assert dias_ditos_preenchidos(avisos) == set(DIAS_UTEIS)


def test_ca02_copiar_duas_vezes_nao_muda_nada_na_segunda(navegador):
    montar_semana()
    confere_volta(copiar(navegador, SEGUNDA))
    antes = retrato()

    confere_volta(copiar(navegador, SEGUNDA))

    assert retrato() == antes


def test_ca02_so_os_dias_com_cardapio_sao_copiados(navegador):
    montar_semana([TERCA, SABADO])

    confere_volta(copiar(navegador, SEGUNDA))

    dias = list(Cardapio.objects.values_list("data", flat=True))
    assert dias == [TERCA, SABADO, TERCA + SEMANA, SABADO + SEMANA]


def test_ca02_sabado_e_domingo_com_cardapio_sao_copiados(navegador):
    montar_semana(NOMES)
    criar_cardapio(DOMINGO + SEMANA, "Sopa")

    avisos = avisos_da_copia(navegador, copiar(navegador, SEGUNDA))

    assert gravado(SABADO + SEMANA) == ([f"Suco de {SABADO}", "Arroz"], None)
    assert gravado(DOMINGO + SEMANA) == (["Sopa"], None)
    assert dias_ditos_preenchidos(avisos) == {DOMINGO}


def test_ca02_copia_na_virada_do_ano(navegador):
    primeiro = date(2026, 12, 28)
    semana = [primeiro + timedelta(days=n) for n in range(5)]
    montar_semana(semana)

    confere_volta(copiar(navegador, date(2027, 1, 1)))

    for dia in semana:
        assert gravado(dia + SEMANA) == ([f"Suco de {dia}", "Arroz"], None)
    assert Cardapio.objects.latest("data").data == date(2027, 1, 8)
    assert Cardapio.objects.count() == 10


@pytest.mark.parametrize("refeicao", ["cafe", "almoco", "janta"])
def test_ca02_so_a_refeicao_aberta_e_copiada(navegador, refeicao):
    for nome in ("cafe", "almoco", "janta"):
        criar_cardapio(TERCA, f"Prato de {nome}", refeicao=nome)
        # As outras refeições preenchidas não impedem a cópia desta.
        if nome != refeicao:
            criar_cardapio(TERCA + SEMANA, "Sopa", refeicao=nome)

    confere_volta(copiar(navegador, TERCA, refeicao))

    for nome in ("cafe", "almoco", "janta"):
        esperado = f"Prato de {nome}" if nome == refeicao else "Sopa"
        assert gravado(TERCA + SEMANA, nome) == ([esperado], None)


def test_ca02_semana_sem_cardapio_nao_copia_nada(navegador):
    criar_cardapio(TERCA + SEMANA, "Sopa")
    antes = retrato()

    confere_volta(copiar(navegador, SEGUNDA))

    assert retrato() == antes


def test_ca02_a_tela_envia_a_semana_e_a_refeicao_abertas(navegador):
    montar_semana([TERCA + SEMANA], refeicao="janta")

    copia = abrir(
        navegador, semana=str(QUARTA + SEMANA), refeicao="janta"
    ).formulario(COPIAR)
    confere_volta(navegador.post(COPIAR, copia.campos))

    assert gravado(TERCA + 2 * SEMANA, "janta")


@pytest.mark.parametrize("dia", [SEGUNDA, DOMINGO], ids=str)
def test_ca02_depois_de_copiar_mostra_a_semana_seguinte(navegador, dia):
    montar_semana(refeicao="janta")

    destino = confere_volta(copiar(navegador, dia, "janta"))

    dias = Pagina(navegador.get(destino)).dias
    assert list(dias) == [util + SEMANA for util in DIAS_UTEIS]
    for util in DIAS_UTEIS:
        assert f"Suco de {util}" in dias[util + SEMANA].texto


# Inativos


def test_contrato_item_inativo_fica_de_fora_e_e_dito(navegador):
    buchada = criar_item("Buchada", ativo=False)
    criar_cardapio(TERCA, "Suco", buchada, "Arroz")
    antes = retrato()

    avisos = avisos_da_copia(navegador, copiar(navegador, SEGUNDA))

    assert gravado(TERCA + SEMANA) == (["Suco", "Arroz"], None)
    assert retrato()[:1] == antes
    assert "Buchada" in " ".join(avisos)
    assert "Suco" not in " ".join(avisos)


def test_contrato_foto_inativa_fica_de_fora_e_e_dita(navegador):
    criar_cardapio(TERCA, "Suco", foto=criar_foto("Prato antigo", ativo=False))
    criar_cardapio(QUARTA, "Suco", foto=criar_foto("Prato novo"))
    antes = retrato()

    avisos = avisos_da_copia(navegador, copiar(navegador, SEGUNDA))

    assert gravado(TERCA + SEMANA) == (["Suco"], None)
    assert gravado(QUARTA + SEMANA) == (["Suco"], "Prato novo")
    assert retrato()[:2] == antes
    assert "Prato antigo" in " ".join(avisos)
    assert "Prato novo" not in " ".join(avisos)


def test_contrato_dia_que_ficaria_sem_item_e_pulado(navegador):
    foto = criar_foto("Prato novo")
    criar_cardapio(TERCA, criar_item("Buchada", ativo=False), foto=foto)
    criar_cardapio(QUARTA, "Suco")

    avisos = avisos_da_copia(navegador, copiar(navegador, SEGUNDA))

    assert gravado(TERCA + SEMANA) is None
    assert gravado(QUARTA + SEMANA) == (["Suco"], None)
    assert "Buchada" in " ".join(avisos)


def test_contrato_nome_com_html_no_aviso_da_copia_e_escapado(navegador):
    foto = criar_foto("<i>Prato</i>", ativo=False)
    criar_cardapio(TERCA, "Suco", criar_item("<b>Buchada</b>", ativo=False), foto=foto)

    resposta = navegador.get(confere_volta(copiar(navegador, SEGUNDA)))

    avisos = " ".join(Pagina(resposta).avisos)
    assert "<b>Buchada</b>" in avisos
    assert "<i>Prato</i>" in avisos
    assert b"<b>Buchada" not in resposta.content
    assert b"<i>Prato" not in resposta.content


# Pedidos inválidos


@pytest.mark.parametrize(
    "mudar",
    [
        {"semana": "abc"},
        {"semana": "2026-02-30"},
        {"semana": ""},
        {"semana": None},
        {"semana": "2026-12-14\0"},
        {"refeicao": "ceia"},
        {"refeicao": ""},
        {"refeicao": None},
        {"refeicao": "almoco\0"},
    ],
    ids=repr,
)
def test_contrato_pedido_invalido_nao_copia(navegador, mudar):
    """Cair na semana atual ou no almoço, aqui, copiaria o que ninguém pediu."""
    montar_semana()
    assert abrir(navegador).formulario(COPIAR)
    antes = retrato()
    dados = {"semana": str(SEGUNDA), "refeicao": "almoco"} | mudar
    dados = {nome: valor for nome, valor in dados.items() if valor is not None}

    resposta = navegador.post(COPIAR, dados)

    assert resposta.status_code < 500
    assert retrato() == antes


@pytest.mark.parametrize("dia", ["9999-12-27", "9999-12-31"])
def test_contrato_ultima_semana_do_calendario_nao_da_erro(navegador, dia):
    criar_cardapio(date(9999, 12, 27), "Suco")
    assert abrir(navegador).formulario(COPIAR)
    antes = retrato()

    assert copiar(navegador, dia).status_code < 500
    assert retrato() == antes
