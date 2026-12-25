import hashlib
import logging
import os
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction

from cadastros.excecoes import RegraDeCadastro
from cadastros.services import gravar, limpar_nome, travar
from cardapios.imagens import FotoInvalida, reduzir_foto
from cardapios.models import Cardapio, Foto, Item, ItemDoCardapio

logger = logging.getLogger(__name__)


# Itens


@transaction.atomic
def salvar_item(objeto=None, *, nome, principal, ativo):
    item = travar(objeto) if objeto else Item()
    item.principal = principal
    item.ativo = ativo
    return gravar(item, _compor_acentos(nome), "Já existe um item com esse nome.")


def _compor_acentos(texto):
    """O Mac pode mandar o acento separado da letra, e "Pão" viraria outro item."""
    return unicodedata.normalize("NFC", texto)


# Fotos


def incluir_foto(*, descricao, conteudo):
    """Devolve a foto e se ela é nova. A mesma imagem aproveita a que existe."""
    descricao = _validar_descricao(descricao)
    jpeg = reduzir_foto(conteudo)
    resumo = hashlib.sha256(jpeg).hexdigest()
    nome = f"{resumo}.jpg"
    try:
        with transaction.atomic():
            foto, nova = Foto.objects.get_or_create(
                resumo=resumo, defaults={"arquivo": nome, "descricao": descricao}
            )
            if not foto.ativo:
                foto.ativo = True
                foto.save(update_fields=["ativo"])
            # Antes da confirmação no banco, para não haver registro sem arquivo. Também
            # na repetida, porque o arquivo dela pode ter sumido ou estragado.
            _gravar_arquivo(nome, jpeg)
    except OSError as erro:
        logger.exception("Falha ao gravar na pasta das fotos")
        raise FotoInvalida(
            "Não foi possível guardar a foto por uma falha do sistema."
        ) from erro
    return foto, nova


def alterar_foto(foto, *, descricao, ativo):
    foto.descricao = _validar_descricao(descricao)
    foto.ativo = ativo
    foto.save(update_fields=["descricao", "ativo"])
    return foto


def _validar_descricao(texto):
    descricao = limpar_nome(_compor_acentos(texto))
    if not descricao:
        raise RegraDeCadastro("Informe a descrição.")
    limite = Foto._meta.get_field("descricao").max_length
    if len(descricao) > limite:
        raise RegraDeCadastro(f"A descrição pode ter no máximo {limite} caracteres.")
    return descricao


def _gravar_arquivo(nome, conteudo):
    """Por inteiro ou nada: o nome definitivo só aparece com tudo já no disco."""
    pasta = Path(settings.MEDIA_ROOT)
    pasta.mkdir(parents=True, exist_ok=True)
    descritor, provisorio = tempfile.mkstemp(prefix=".provisorio-", dir=pasta)
    try:
        with open(descritor, "wb") as arquivo:
            arquivo.write(conteudo)
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(provisorio, pasta / nome)
    except BaseException:
        os.unlink(provisorio)
        raise
    # Sem isto, uma queda de energia poderia desfazer a troca de nome.
    descritor = os.open(pasta, os.O_RDONLY)
    try:
        os.fsync(descritor)
    finally:
        os.close(descritor)


# Cardápio


class CardapioMudou(RegraDeCadastro):
    """O que está gravado não é o que a pessoa viu ao abrir a tela."""

    def __init__(self):
        super().__init__(
            "O cardápio deste dia foi mudado por outra pessoa, ou em outra aba, depois que"
            " você abriu a tela. Nada foi gravado."
        )


@dataclass
class Copia:
    """O que aconteceu com cada dia da semana de origem, e o que ficou de fora."""

    copiados: list[date] = field(default_factory=list)
    preenchidos: list[date] = field(default_factory=list)
    sem_item: list[date] = field(default_factory=list)
    itens_inativos: set[str] = field(default_factory=set)
    fotos_inativas: set[str] = field(default_factory=set)


def dias_da_semana(dia):
    """De segunda a domingo. A última semana do calendário termina antes."""
    segunda = dia - timedelta(days=dia.weekday())
    restam = (date.max - segunda).days
    return [segunda + timedelta(days=n) for n in range(min(7, restam + 1))]


def versao_do_cardapio(cardapio):
    """Muda a cada gravação. Vazia se o dia não tem cardápio."""
    return cardapio.alterado_em.isoformat() if cardapio else ""


def cardapios_da_semana(dia, refeicao):
    """Só os que existem, em ordem de data, já com os itens e a foto."""
    # `prefetch` e não `select_related`, que não convive bem com a trava da cópia.
    return Cardapio.objects.filter(
        data__in=dias_da_semana(dia), refeicao=refeicao
    ).prefetch_related("foto", "itens__item")


@transaction.atomic
def salvar_cardapio(data, refeicao, *, itens, foto, versao):
    """`itens` são os números dos itens, na ordem. `foto` é o número dela ou None."""
    cardapio = _travar_na_versao(data, refeicao, versao)
    itens = _validar_itens(itens, cardapio)
    foto = _validar_foto(foto, cardapio)
    if cardapio:
        cardapio.foto = foto
        cardapio.save()
        cardapio.itens.all().delete()
    else:
        cardapio, novo = Cardapio.objects.get_or_create(
            data=data, refeicao=refeicao, defaults={"foto": foto}
        )
        if not novo:  # Outra pessoa criou neste instante.
            raise CardapioMudou
    _gravar_itens(cardapio, itens)
    return cardapio


@transaction.atomic
def excluir_cardapio(data, refeicao, *, versao):
    """Devolve False se o dia já estava sem cardápio."""
    try:
        cardapio = _travar_na_versao(data, refeicao, versao)
    except CardapioMudou:
        if Cardapio.objects.filter(data=data, refeicao=refeicao).exists():
            raise
        return False
    if cardapio is None:
        return False
    cardapio.delete()
    return True


def _travar_na_versao(data, refeicao, versao):
    cardapio = (
        Cardapio.objects.select_for_update().filter(data=data, refeicao=refeicao).first()
    )
    if versao != versao_do_cardapio(cardapio):
        raise CardapioMudou
    return cardapio


def _validar_itens(numeros, cardapio):
    if not numeros:
        raise RegraDeCadastro("Escolha ao menos um item.")
    encontrados = Item.objects.in_bulk(numeros)
    if not all(numero in encontrados for numero in numeros):
        raise RegraDeCadastro(
            "Um dos itens não existe e saiu da lista. Confira e salve de novo."
        )
    if len(encontrados) != len(numeros):
        raise RegraDeCadastro("Há item repetido. Deixe cada item uma vez só.")
    # O inativo só continua no cardápio que já o tem.
    mantidos = set(cardapio.itens.values_list("item_id", flat=True)) if cardapio else set()
    itens = [encontrados[numero] for numero in numeros]
    inativos = [i.nome for i in itens if not i.ativo and i.pk not in mantidos]
    if inativos:
        raise RegraDeCadastro(
            f"Item inativo não entra no cardápio. Tire da lista: {', '.join(inativos)}."
        )
    return itens


def _validar_foto(numero, cardapio):
    if numero is None:
        return None
    foto = Foto.objects.filter(pk=numero).first()
    if foto is None:
        raise RegraDeCadastro("A foto escolhida não existe. Escolha outra.")
    if not foto.ativo and not (cardapio and cardapio.foto_id == foto.pk):
        raise RegraDeCadastro("A foto escolhida está inativa. Escolha outra.")
    return foto


def _gravar_itens(cardapio, itens):
    ItemDoCardapio.objects.bulk_create(
        ItemDoCardapio(cardapio=cardapio, item=item, ordem=ordem)
        for ordem, item in enumerate(itens, start=1)
    )


@transaction.atomic
def copiar_semana(dia, refeicao):
    """Copia para a semana seguinte, só nos dias vazios. Devolve uma Copia."""
    if dias_da_semana(dia)[0] > date.max - timedelta(days=7):
        raise RegraDeCadastro("Não há semana seguinte para receber a cópia.")
    # Com a trava, a foto e os itens lidos são da mesma gravação. Sempre em ordem de data,
    # para duas cópias não se travarem.
    origem = list(cardapios_da_semana(dia, refeicao).select_for_update())
    destinos = [cardapio.data + timedelta(days=7) for cardapio in origem]
    ocupados = set(
        Cardapio.objects.filter(data__in=destinos, refeicao=refeicao).values_list(
            "data", flat=True
        )
    )

    copia = Copia()
    for cardapio, destino in zip(origem, destinos, strict=True):
        if destino in ocupados:
            copia.preenchidos.append(destino)
            continue
        itens = [linha.item for linha in cardapio.itens.all()]
        ativos = [item for item in itens if item.ativo]
        foto = cardapio.foto
        if ativos:
            novo, criado = Cardapio.objects.get_or_create(
                data=destino,
                refeicao=refeicao,
                defaults={"foto": foto if foto and foto.ativo else None},
            )
            if not criado:  # Outra pessoa criou neste instante.
                copia.preenchidos.append(destino)
                continue
            _gravar_itens(novo, ativos)
            copia.copiados.append(destino)
        else:
            copia.sem_item.append(destino)
        copia.itens_inativos.update(item.nome for item in itens if not item.ativo)
        if foto and not foto.ativo:
            copia.fotos_inativas.add(foto.descricao)
    return copia
