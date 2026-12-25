import hashlib
import logging
import os
import tempfile
import unicodedata
from pathlib import Path

from django.conf import settings
from django.db import transaction

from cadastros.excecoes import RegraDeCadastro
from cadastros.services import _gravar, _travar, limpar_nome
from cardapios.imagens import FotoInvalida, reduzir_foto
from cardapios.models import Foto, Item

logger = logging.getLogger(__name__)


# Itens


@transaction.atomic
def salvar_item(objeto=None, *, nome, principal, ativo):
    item = _travar(objeto) if objeto else Item()
    item.principal = principal
    item.ativo = ativo
    return _gravar(item, _compor_acentos(nome), "Já existe um item com esse nome.")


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
