"""Spec 020: fotos, itens e cardápios. Todos os dados são fictícios.

Os modelos são importados dentro das funções para cada critério falhar por si.
A gravação usa `bulk_create` e `update`, que não passam por `save` nem
`full_clean`: quem precisa recusar é o banco.
"""

from datetime import date, timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.utils import timezone

pytestmark = pytest.mark.django_db

DIA = date(2027, 2, 10)


def modelo_por_nome(nome):
    from cardapios import models

    return getattr(models, nome)


def gravar(nome_do_modelo, **campos):
    modelo = modelo_por_nome(nome_do_modelo)
    return modelo.objects.bulk_create([modelo(**campos)])[0]


def criar_item(nome="Feijão exemplo", principal=False):
    return gravar("Item", nome=nome, principal=principal)


def criar_foto(resumo="a1" * 32, **campos):
    return gravar(
        "Foto",
        **{
            "arquivo": f"{resumo}.jpg",
            "descricao": "Prato exemplo",
            "resumo": resumo,
            **campos,
        },
    )


def criar_cardapio(data=DIA, refeicao="almoco", **campos):
    return gravar("Cardapio", data=data, refeicao=refeicao, **campos)


# CA-02: refeição conferida no banco


@pytest.mark.parametrize("refeicao", ["lanche", "ALMOCO", "", None])
def test_ca02_cardapio_com_refeicao_fora_da_lista_e_recusado(refeicao):
    Cardapio = modelo_por_nome("Cardapio")

    with pytest.raises(IntegrityError), transaction.atomic():
        criar_cardapio(refeicao=refeicao)

    assert not Cardapio.objects.exists()


def test_ca02_mudar_cardapio_para_refeicao_fora_da_lista_e_recusado():
    Cardapio = modelo_por_nome("Cardapio")
    criar_cardapio()

    with pytest.raises(IntegrityError), transaction.atomic():
        Cardapio.objects.update(refeicao="ceia")


# CA-03: nome do item (o do terminal está em refeicoes)


@pytest.mark.parametrize("repetido", ["Feijão", "feijão", "FEIJÃO"])
def test_ca03_item_repetido_e_recusado_sem_diferenciar_maiusculas(repetido):
    Item = modelo_por_nome("Item")
    criar_item("Feijão")

    with pytest.raises(IntegrityError), transaction.atomic():
        criar_item(repetido, principal=True)

    assert Item.objects.get().nome == "Feijão"


def test_ca03_renomear_item_para_nome_existente_e_recusado():
    Item = modelo_por_nome("Item")
    criar_item("Arroz")
    outro = criar_item("Feijão")

    with pytest.raises(IntegrityError), transaction.atomic():
        Item.objects.filter(pk=outro.pk).update(nome="ARROZ")


# CA-04: um cardápio por data e refeição, com os itens em ordem


def test_ca04_cardapio_repetido_e_recusado():
    Cardapio = modelo_por_nome("Cardapio")
    primeiro = criar_cardapio()

    with pytest.raises(IntegrityError), transaction.atomic():
        criar_cardapio()

    assert Cardapio.objects.get().pk == primeiro.pk


def test_ca04_mesma_data_em_outra_refeicao_e_outro_dia_sao_aceitos():
    for refeicao in ("cafe", "almoco", "janta"):
        criar_cardapio(refeicao=refeicao)
    criar_cardapio(data=DIA + timedelta(days=1))

    assert modelo_por_nome("Cardapio").objects.count() == 4


def test_ca04_itens_voltam_na_ordem_gravada():
    ItemDoCardapio = modelo_por_nome("ItemDoCardapio")
    cardapio = criar_cardapio()
    outro = criar_cardapio(refeicao="janta")
    # Nem a ordem de criação nem a alfabética coincidem com a pedida.
    arroz, carne, suco = (criar_item(n) for n in ("Arroz", "Carne", "Suco"))
    for item, ordem in ((arroz, 2), (carne, 3), (suco, 1)):
        gravar("ItemDoCardapio", cardapio=cardapio, item=item, ordem=ordem)
    # O mesmo item cabe em outro cardápio, em outra posição.
    for item, ordem in ((suco, 2), (carne, 1)):
        gravar("ItemDoCardapio", cardapio=outro, item=item, ordem=ordem)

    def nomes(qual):
        linhas = ItemDoCardapio.objects.filter(cardapio=qual)
        return [linha.item.nome for linha in linhas]

    assert nomes(cardapio) == ["Suco", "Arroz", "Carne"]
    assert nomes(outro) == ["Carne", "Suco"]


# Contrato sem critério próprio


def test_contrato_foto_do_cardapio_e_opcional():
    Cardapio = modelo_por_nome("Cardapio")
    foto = criar_foto()
    criar_cardapio()
    criar_cardapio(refeicao="janta", foto=foto)

    assert Cardapio.objects.get(refeicao="almoco").foto is None
    lida = Cardapio.objects.get(refeicao="janta").foto
    assert lida == foto
    assert lida.descricao == "Prato exemplo"
    assert lida.arquivo.name == foto.arquivo.name


def test_contrato_cardapio_sem_data_e_recusado():
    modelo_por_nome("Cardapio")

    with pytest.raises(IntegrityError), transaction.atomic():
        criar_cardapio(data=None)


@pytest.mark.parametrize("campo", ["cardapio", "item", "ordem"])
def test_contrato_item_do_cardapio_incompleto_e_recusado(campo):
    campos = {"cardapio": criar_cardapio(), "item": criar_item(), "ordem": 1}

    with pytest.raises(IntegrityError), transaction.atomic():
        gravar("ItemDoCardapio", **{**campos, campo: None})


def test_contrato_cardapio_aceita_mais_de_um_item_principal():
    ItemDoCardapio = modelo_por_nome("ItemDoCardapio")
    cardapio = criar_cardapio()
    for ordem, nome in enumerate(("Carne exemplo", "Frango exemplo"), start=1):
        item = criar_item(nome, principal=True)
        gravar("ItemDoCardapio", cardapio=cardapio, item=item, ordem=ordem)

    principais = ItemDoCardapio.objects.filter(cardapio=cardapio, item__principal=True)
    assert principais.count() == 2


@pytest.mark.parametrize("nome_do_modelo", ["Item", "Foto"])
def test_contrato_item_e_foto_nascem_ativos_e_podem_ser_inativados(nome_do_modelo):
    modelo = modelo_por_nome(nome_do_modelo)
    {"Item": criar_item, "Foto": criar_foto}[nome_do_modelo]()
    assert modelo.objects.get().ativo is True

    modelo.objects.update(ativo=False)
    assert modelo.objects.get().ativo is False


def test_contrato_resumo_da_foto_repetido_e_recusado():
    Foto = modelo_por_nome("Foto")
    criar_foto("a1" * 32)
    criar_foto("b2" * 32)

    with pytest.raises(IntegrityError), transaction.atomic():
        criar_foto("a1" * 32, arquivo="outro.jpg", descricao="Outro prato")

    assert Foto.objects.count() == 2


def test_contrato_foto_sem_resumo_e_recusada():
    modelo_por_nome("Foto")

    with pytest.raises(IntegrityError), transaction.atomic():
        criar_foto(resumo=None)


def test_contrato_alterado_em_muda_a_cada_gravacao():
    Cardapio = modelo_por_nome("Cardapio")
    antes = timezone.now()
    cardapio = Cardapio.objects.create(data=DIA, refeicao="almoco")
    horas = [Cardapio.objects.get().alterado_em]
    for _ in range(2):
        cardapio.save()
        horas.append(Cardapio.objects.get().alterado_em)

    assert all(timezone.is_aware(hora) for hora in horas)
    assert antes <= horas[0] < horas[1] < horas[2] <= timezone.now()


@pytest.mark.parametrize("repetido", ["item", "ordem"])
def test_contrato_item_ou_ordem_repetidos_no_mesmo_cardapio_sao_recusados(repetido):
    ItemDoCardapio = modelo_por_nome("ItemDoCardapio")
    cardapio = criar_cardapio()
    primeiro = {"item": criar_item("Arroz"), "ordem": 1}
    segundo = {"item": criar_item("Suco"), "ordem": 2, repetido: primeiro[repetido]}
    gravar("ItemDoCardapio", cardapio=cardapio, **primeiro)

    with pytest.raises(IntegrityError), transaction.atomic():
        gravar("ItemDoCardapio", cardapio=cardapio, **segundo)
        # Vale também se o banco só conferir no fim da transação.
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    assert ItemDoCardapio.objects.count() == 1


def test_contrato_mesmo_item_e_ordem_em_cardapios_diferentes_sao_aceitos():
    ItemDoCardapio = modelo_por_nome("ItemDoCardapio")
    item = criar_item()
    for refeicao in ("almoco", "janta"):
        cardapio = criar_cardapio(refeicao=refeicao)
        gravar("ItemDoCardapio", cardapio=cardapio, item=item, ordem=1)

    assert ItemDoCardapio.objects.filter(item=item, ordem=1).count() == 2


def test_contrato_apagar_cardapio_leva_so_a_lista_dele():
    item, foto = criar_item(), criar_foto()
    almoco = criar_cardapio(foto=foto)
    janta = criar_cardapio(refeicao="janta", foto=foto)
    for cardapio in (almoco, janta):
        gravar("ItemDoCardapio", cardapio=cardapio, item=item, ordem=1)

    almoco.delete()

    assert modelo_por_nome("Cardapio").objects.get() == janta
    assert modelo_por_nome("ItemDoCardapio").objects.get().cardapio == janta
    assert modelo_por_nome("Item").objects.get() == item
    assert modelo_por_nome("Foto").objects.get() == foto


@pytest.mark.parametrize("alvo", ["item", "foto"])
@pytest.mark.parametrize("por_consulta", [False, True], ids=["objeto", "consulta"])
def test_contrato_apagar_item_ou_foto_em_uso_e_recusado(alvo, por_consulta):
    em_uso = {"item": criar_item(), "foto": criar_foto()}
    cardapio = criar_cardapio(foto=em_uso["foto"])
    gravar("ItemDoCardapio", cardapio=cardapio, item=em_uso["item"], ordem=1)
    objeto = em_uso[alvo]
    consulta = type(objeto).objects.filter(pk=objeto.pk)

    with pytest.raises(ProtectedError):
        (consulta if por_consulta else objeto).delete()

    assert consulta.exists()
    assert modelo_por_nome("Cardapio").objects.get().foto == em_uso["foto"]
    assert modelo_por_nome("ItemDoCardapio").objects.count() == 1
