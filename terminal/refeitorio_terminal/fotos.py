"""As fotos dos cardápios, guardadas numa pasta do aparelho."""

import hashlib
import logging
import os
import re
from pathlib import Path

from .rede import Falha

ROTA = "/api/v1/fotos/"
# Nada além disto vira pedido, arquivo ou exclusão.
NOME = re.compile(r"[0-9a-fA-F]{64}\.jpg")
PARCIAL = ".parcial"

log = logging.getLogger(__name__)


def atualizar(servidor, nomes, pasta, prazo):
    """Apaga as sem uso e baixa as que faltam. Uma falha não impede as outras."""
    pasta = Path(pasta)
    em_uso = {nome for nome in nomes if NOME.fullmatch(nome)}
    try:
        pasta.mkdir(parents=True, exist_ok=True)
        guardadas = _apagar_sem_uso(pasta, em_uso)
    except OSError as erro:
        log.warning("A pasta das fotos não pôde ser usada: %s.", erro.strerror)
        return
    for nome in sorted(em_uso - guardadas):
        try:
            _gravar(pasta / nome, servidor.baixar(ROTA + nome, prazo))
        except Falha as erro:
            log.warning("Foto não baixada, fica para o próximo ciclo: %s.", erro)
        except OSError as erro:
            log.warning("Foto não gravada: %s.", erro.strerror)


def _apagar_sem_uso(pasta, em_uso):
    """Só mexe nos arquivos da rotina. Devolve as fotos que ficaram."""
    guardadas = set()
    for arquivo in list(pasta.iterdir()):
        nome = arquivo.name
        if not NOME.fullmatch(nome.removesuffix(PARCIAL)) or not arquivo.is_file():
            continue
        if nome in em_uso:
            guardadas.add(nome)
        else:
            arquivo.unlink()
    return guardadas


def _gravar(destino, conteudo):
    """O nome certo só aparece com a foto inteira no disco."""
    # O nome é o resumo do conteúdo: pega o que chegou trocado ou cortado.
    if hashlib.sha256(conteudo).hexdigest() != destino.stem.lower():
        raise Falha("o conteúdo não é o da foto pedida")
    parcial = destino.with_name(destino.name + PARCIAL)
    try:
        with open(parcial, "wb") as arquivo:
            arquivo.write(conteudo)
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(parcial, destino)
    except OSError:
        parcial.unlink(missing_ok=True)
        raise
