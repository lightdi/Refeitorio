"""Data e hora ao ligar: ninguém registra antes de a data ser confirmada.

Toda função recebe primeiro o caminho do banco local.
"""

import json
import logging
import re
import subprocess
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from itertools import takewhile
from threading import Lock

from . import banco
from .excecoes import (
    AjusteFalhou,
    AparelhoNaoReconhecido,
    DataForaDosLimites,
    DataJaConfirmada,
    DataNaoConfirmada,
    DataNaoPodeSerConfirmada,
    PedidoInvalido,
    VoltaPrecisaConfirmar,
)
from .services import FORTALEZA

ARQUIVO_BOOT_ID = "/proc/sys/kernel/random/boot_id"
DATA_FIXA = datetime(2026, 12, 1, tzinfo=FORTALEZA)
FOLGA = timedelta(days=120)
ANOS_SEM_HISTORICO = 5
FORMATO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")
# O script limita cada passo a 5 segundos, por isso termina antes.
ESPERA_DO_SCRIPT = 30

CHAVE_CONFIRMADO = "relogio_confirmado"  # o boot_id em que a data foi confirmada
CHAVE_SINCRONIZACAO = "ultima_sincronizacao"
# JSON: a data aceita na última volta e o que ela deixou de fora da mínima.
CHAVE_VOLTA = "relogio_volta"
SEM_VOLTA = {"aceita": None, "registros": {}, "sincronizacao": None}

log = logging.getLogger(__name__)

# Um pedido por vez: dois toques não podem ajustar o relógio duas vezes.
_mudando = Lock()


def ler_boot_id():
    """O identificador desta ligada do aparelho, ou None se não der para ler."""
    try:
        with open(ARQUIVO_BOOT_ID, encoding="ascii") as arquivo:
            return arquivo.read().strip() or None
    except OSError:
        return None


def esta_confirmado(caminho):
    with _transacao(caminho, "BEGIN") as conexao:
        return _confirmado_em(conexao, ler_boot_id())


def exigir_confirmado(caminho):
    if not esta_confirmado(caminho):
        raise DataNaoConfirmada


def situacao(caminho, agora):
    """O corpo de `GET /api/relogio`, com as datas na hora de Fortaleza."""
    with _transacao(caminho, "BEGIN") as conexao:
        confirmado = _confirmado_em(conexao, ler_boot_id())
        minima, maxima = _calcular_limites(conexao)
    return {
        "agora": _escrever(agora),
        "confirmado": confirmado,
        "pode_confirmar": minima <= agora <= maxima,
        "minima": _escrever(minima),
        "maxima": _escrever(maxima),
    }


def confirmar(caminho, agora):
    with _mudando, _transacao(caminho, "BEGIN IMMEDIATE") as conexao:
        boot_id = _exigir_pendente(conexao)
        minima, maxima = _calcular_limites(conexao)
        if not minima <= agora <= maxima:
            raise DataNaoPodeSerConfirmada
        _guardar(conexao, CHAVE_CONFIRMADO, boot_id)


def ajustar(caminho, nova, agora, comando, confirmar_volta=False):
    """Muda o relógio do aparelho e, se der certo, já deixa a data confirmada."""
    instante = _ler_nova(nova)
    with _mudando:
        volta = None
        with _transacao(caminho, "BEGIN") as conexao:
            boot_id = _exigir_pendente(conexao)
            minima, maxima = _calcular_limites(conexao)
            if not DATA_FIXA <= instante <= maxima:
                raise DataForaDosLimites(DATA_FIXA, maxima)
            if instante < minima:
                if not confirmar_volta:
                    raise VoltaPrecisaConfirmar(_escrever(minima))
                volta = _montar_volta(conexao, instante)
        # Fora da transação: o script pode demorar.
        _chamar_script(comando, nova)
        log.warning("Relógio ajustado de %s para %s.", _escrever(agora), nova)
        with _transacao(caminho, "BEGIN IMMEDIATE") as conexao:
            if volta:
                _guardar(conexao, CHAVE_VOLTA, json.dumps(volta))
            _guardar(conexao, CHAVE_CONFIRMADO, boot_id)


def _ler_nova(nova):
    # O strptime sozinho aceita número sem zero à esquerda.
    if not FORMATO.fullmatch(nova):
        raise PedidoInvalido
    try:
        return datetime.strptime(nova, "%Y-%m-%dT%H:%M").replace(tzinfo=FORTALEZA)
    except ValueError:  # data que não existe
        raise PedidoInvalido from None


def _chamar_script(comando, nova):
    partes = comando.split() if isinstance(comando, str) else list(comando)
    try:
        # A saída de erro segue para o log do serviço.
        processo = subprocess.Popen(
            [*partes, nova], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL
        )
        codigo = processo.wait(timeout=ESPERA_DO_SCRIPT)
    except subprocess.TimeoutExpired:
        # Não é encerrado: roda como root e precisa religar a hora automática.
        log.error("O ajuste do relógio não terminou em %s s.", ESPERA_DO_SCRIPT)
        raise AjusteFalhou from None
    except OSError as erro:
        log.error("O ajuste do relógio não pôde ser chamado: %s", erro)
        raise AjusteFalhou from None
    if codigo != 0:
        log.error("O ajuste do relógio falhou com o código %s.", codigo)
        raise AjusteFalhou


def _confirmado_em(conexao, boot_id):
    return boot_id is not None and _ler_valor(conexao, CHAVE_CONFIRMADO) == boot_id


def _exigir_pendente(conexao):
    """Devolve o boot_id, se a data ainda puder ser confirmada nesta ligada."""
    boot_id = ler_boot_id()
    if boot_id is None:
        raise AparelhoNaoReconhecido
    if _confirmado_em(conexao, boot_id):
        raise DataJaConfirmada
    return boot_id


def _calcular_limites(conexao):
    """A mínima ignora o que a última volta deixou de fora; a máxima conta tudo."""
    volta = _ler_volta(conexao)
    historico = []
    contam = [DATA_FIXA]
    if volta["aceita"]:
        contam.append(_ler_instante(volta["aceita"]))
    texto = _ler_valor(conexao, CHAVE_SINCRONIZACAO)
    instante = _ler_instante(texto)
    if instante:
        historico.append(instante)
        if texto != volta["sincronizacao"]:
            contam.append(instante)
    for id_registro, texto, instante in _ler_registros(conexao):
        historico.append(instante)
        if volta["registros"].get(id_registro) != texto:
            # Do mais recente para trás: os outros não mudam nada.
            contam.append(instante)
            break
    if historico:
        maxima = max(DATA_FIXA, *historico) + FOLGA
    else:
        maxima = DATA_FIXA.replace(year=DATA_FIXA.year + ANOS_SEM_HISTORICO)
    return max(contam), maxima


def _montar_volta(conexao, aceita):
    """Tudo o que existe depois da data aceita, até o que já estava de fora.

    Guarda também o instante: registro refeito depois volta a contar.
    """
    posteriores = takewhile(lambda lido: lido[2] > aceita, _ler_registros(conexao))
    return {
        "aceita": _escrever(aceita),
        "registros": {id_registro: texto for id_registro, texto, _ in posteriores},
        "sincronizacao": _ler_valor(conexao, CHAVE_SINCRONIZACAO),
    }


def _ler_volta(conexao):
    try:
        volta = json.loads(_ler_valor(conexao, CHAVE_VOLTA))
        if (
            _ler_instante(volta["aceita"])
            and isinstance(volta["registros"], dict)
            and "sincronizacao" in volta
        ):
            return volta
    except (TypeError, ValueError, KeyError):
        pass
    return SEM_VOLTA


def _ler_registros(conexao):
    """(id, registrado_em, instante) do mais recente ao mais antigo."""
    # julianday compara instantes, mesmo que os fusos dos textos sejam diferentes.
    linhas = conexao.execute(
        "SELECT id, registrado_em FROM registro ORDER BY julianday(registrado_em) DESC"
    )
    for id_registro, texto in linhas:
        instante = _ler_instante(texto)
        if instante:
            yield id_registro, texto, instante


def _ler_instante(texto):
    """None se o texto não for uma data com fuso."""
    try:
        instante = datetime.fromisoformat(texto)
        return instante.astimezone(FORTALEZA) if instante.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def _escrever(instante):
    return instante.astimezone(FORTALEZA).isoformat()


def _ler_valor(conexao, chave):
    linha = conexao.execute(
        "SELECT valor FROM configuracao WHERE chave = ?", (chave,)
    ).fetchone()
    return linha[0] if linha else None


def _guardar(conexao, chave, valor):
    conexao.execute(
        "INSERT INTO configuracao (chave, valor) VALUES (?, ?) "
        "ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
        (chave, valor),
    )


@contextmanager
def _transacao(caminho, inicio):
    """Confirma ao sair do bloco; com qualquer erro, desfaz tudo."""
    with closing(banco.conectar(caminho)) as conexao, conexao:
        conexao.execute(inicio)
        yield conexao
