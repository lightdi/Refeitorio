"""Data e hora ao ligar: ninguém registra antes de a data ser confirmada.

As funções da tela recebem o caminho do banco local. As que a rotina de sincronização
também usa recebem a conexão, porque a rotina nunca cria o banco.
"""

import fcntl
import json
import logging
import os
import re
import subprocess
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from itertools import takewhile
from pathlib import Path

from . import banco
from .excecoes import (
    AjusteFalhou,
    AparelhoNaoReconhecido,
    DataForaDosLimites,
    DataJaConfirmada,
    DataNaoConfirmada,
    DataNaoPodeSerConfirmada,
    ParadaPrecisaConfirmar,
    PedidoInvalido,
    VoltaPrecisaConfirmar,
)

# `services` importa este módulo: importar de lá criaria um ciclo.
FORTALEZA = banco.FUSO
ARQUIVO_BOOT_ID = "/proc/sys/kernel/random/boot_id"
DATA_FIXA = datetime(2026, 12, 1, tzinfo=FORTALEZA)
FOLGA = timedelta(days=120)
# Depois disso a data é recusada, mesmo com confirmação.
ANOS_PARADO = 5
FORMATO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")
# O script limita cada passo a 5 segundos, por isso termina antes.
ESPERA_DO_SCRIPT = 30

CHAVE_CONFIRMADO = "relogio_confirmado"  # o boot_id em que a data foi confirmada
CHAVE_SINCRONIZACAO = "ultima_sincronizacao"
# JSON: a data aceita na última volta e o que ela deixou de fora da mínima.
CHAVE_VOLTA = "relogio_volta"
COLUNAS_DO_REGISTRO = (
    "id, matricula, turma_id, data, refeicao, tipo, vai_comer, registrado_em, enviado, "
    "boot_id, segundos_ligado"
)
SEM_VOLTA = {"aceita": None, "registros": {}, "sincronizacao": None}
# Quanto a hora de um registro refeito pode voltar sem o servidor o ignorar.
VOLTA_EVITADA = timedelta(seconds=60)

log = logging.getLogger(__name__)


@contextmanager
def vez_de_mudar(caminho):
    """Uma mudança do relógio por vez: dois toques, ou uma pessoa e a rotina.

    A trava é na pasta do banco, porque a rotina é outro processo. No próprio banco ela
    atrapalharia as travas do SQLite. Some sozinha se o processo morrer. Nunca entre
    aqui com uma transação aberta: a espera pode ser a do script inteiro.
    """
    pasta = os.open(Path(caminho).absolute().parent, os.O_RDONLY)
    try:
        fcntl.flock(pasta, fcntl.LOCK_EX)
        yield
    finally:
        os.close(pasta)


def ler_boot_id():
    """O identificador desta ligada do aparelho, ou None se não der para ler."""
    try:
        with open(ARQUIVO_BOOT_ID, encoding="ascii") as arquivo:
            return arquivo.read().strip() or None
    except OSError:
        return None


def ler_tempo_ligado():
    """Segundos desde que o aparelho ligou. Não muda quando o relógio é ajustado."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def esta_confirmado(caminho):
    with _transacao(caminho, "BEGIN") as conexao:
        return confirmado_em(conexao, ler_boot_id())


def exigir_confirmado(caminho):
    if not esta_confirmado(caminho):
        raise DataNaoConfirmada


def situacao(caminho, agora):
    """O corpo de `GET /api/relogio`, com as datas na hora de Fortaleza."""
    with _transacao(caminho, "BEGIN") as conexao:
        confirmado = confirmado_em(conexao, ler_boot_id())
        minima, maxima, limite = _calcular_limites(conexao)
    return {
        "agora": _escrever(agora),
        "confirmado": confirmado,
        "pode_confirmar": minima <= agora <= limite,
        "minima": _escrever(minima),
        "maxima": _escrever(maxima),
    }


def confirmar(caminho, agora, confirmar_parada=False):
    with vez_de_mudar(caminho), _transacao(caminho, "BEGIN IMMEDIATE") as conexao:
        boot_id = _exigir_pendente(conexao)
        minima, maxima, limite = _calcular_limites(conexao)
        if not minima <= agora <= limite:
            raise DataNaoPodeSerConfirmada
        if agora > maxima and not confirmar_parada:
            raise ParadaPrecisaConfirmar(_escrever(minima))
        _guardar(conexao, CHAVE_CONFIRMADO, boot_id)


def ajustar(
    caminho, nova, agora, comando, confirmar_volta=False, confirmar_parada=False
):
    """Muda o relógio do aparelho e, se der certo, já deixa a data confirmada."""
    instante = _ler_nova(nova)
    with vez_de_mudar(caminho):
        with _transacao(caminho, "BEGIN") as conexao:
            boot_id = _exigir_pendente(conexao)
            minima, maxima, limite = _calcular_limites(conexao)
            if not DATA_FIXA <= instante <= limite:
                raise DataForaDosLimites(DATA_FIXA, limite)
            volta = instante < minima
            if volta and not confirmar_volta:
                raise VoltaPrecisaConfirmar(_escrever(minima))
            if instante > maxima and not confirmar_parada:
                raise ParadaPrecisaConfirmar(_escrever(minima))
        # Fora da transação: o script pode demorar.
        chamar_script(comando, nova)
        log.warning("Relógio ajustado de %s para %s.", _escrever(agora), nova)
        with _transacao(caminho, "BEGIN IMMEDIATE") as conexao:
            if volta:
                # Só agora: um registro pode ter sido enviado durante o script.
                _separar_incertos(conexao, instante)
                _guardar(conexao, CHAVE_VOLTA, json.dumps(_montar_volta(conexao, instante)))
            _guardar(conexao, CHAVE_CONFIRMADO, boot_id)


def confirmar_pelo_servidor(conexao, certa):
    """A hora do servidor vale sem segunda confirmação e fora dos limites.

    O que ficou à frente dela sai da mínima, como numa volta.
    """
    if _calcular_limites(conexao)[0] > certa:
        _guardar(conexao, CHAVE_VOLTA, json.dumps(_montar_volta(conexao, certa)))
    boot_id = ler_boot_id()
    if boot_id and not confirmado_em(conexao, boot_id):
        _guardar(conexao, CHAVE_CONFIRMADO, boot_id)


def nao_voltar(nova, anterior):
    """A hora de um registro refeito, nunca igual ou pouco antes da que ele tinha.

    O ajuste arredonda para o minuto, e o servidor só aceita mudança com hora maior.
    """
    if anterior and timedelta(0) <= anterior - nova <= VOLTA_EVITADA:
        return anterior + timedelta(milliseconds=1)
    return nova


def _ler_nova(nova):
    # O strptime sozinho aceita número sem zero à esquerda.
    if not FORMATO.fullmatch(nova):
        raise PedidoInvalido
    try:
        return datetime.strptime(nova, "%Y-%m-%dT%H:%M").replace(tzinfo=FORTALEZA)
    except ValueError:  # data que não existe
        raise PedidoInvalido from None


def chamar_script(comando, nova):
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


def confirmado_em(conexao, boot_id):
    return boot_id is not None and _ler_valor(conexao, CHAVE_CONFIRMADO) == boot_id


def _exigir_pendente(conexao):
    """Devolve o boot_id, se a data ainda puder ser confirmada nesta ligada."""
    boot_id = ler_boot_id()
    if boot_id is None:
        raise AparelhoNaoReconhecido
    if confirmado_em(conexao, boot_id):
        raise DataJaConfirmada
    return boot_id


def _calcular_limites(conexao):
    """Mínima, máxima e o limite aceito com confirmação depois de uma parada longa.

    A mínima ignora o que a última volta deixou de fora; as outras contam tudo.
    """
    volta = _ler_volta(conexao)
    historico = []
    contam = [DATA_FIXA]
    if volta["aceita"]:
        contam.append(ler_instante(volta["aceita"]))
    texto = _ler_valor(conexao, CHAVE_SINCRONIZACAO)
    instante = ler_instante(texto)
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
    for _, _, instante in _ler_registros(conexao, "registro_incerto"):
        historico.append(instante)
        break
    ultimo_uso = max([DATA_FIXA, *historico])
    limite = _somar_anos(ultimo_uso, ANOS_PARADO)
    # Sem histórico não há parada: vale tudo, até o limite.
    maxima = ultimo_uso + FOLGA if historico else limite
    return max(contam), maxima, limite


def _somar_anos(instante, anos):
    try:
        return instante.replace(year=instante.year + anos)
    except ValueError:  # 29 de fevereiro
        return instante.replace(year=instante.year + anos, day=28)


def _separar_incertos(conexao, aceita):
    """Tira do registro os não enviados que ficaram à frente da data aceita."""
    separar(conexao, [lido[0] for lido in _ler_posteriores(conexao, aceita)])


def separar(conexao, ids):
    """Passa para `registro_incerto` os que ainda não foram enviados."""
    ids = [(id_registro,) for id_registro in ids]
    conexao.executemany(
        f"INSERT INTO registro_incerto ({COLUNAS_DO_REGISTRO}) "
        f"SELECT {COLUNAS_DO_REGISTRO} FROM registro WHERE id = ? AND enviado = 0",
        ids,
    )
    conexao.executemany("DELETE FROM registro WHERE id = ? AND enviado = 0", ids)


def _montar_volta(conexao, aceita):
    """Os enviados depois da data aceita, até os que já estavam de fora.

    Os outros já foram para `registro_incerto`. Guarda também o instante: registro
    refeito depois volta a contar.
    """
    return {
        "aceita": _escrever(aceita),
        "registros": {
            id_registro: texto
            for id_registro, texto, _ in _ler_posteriores(conexao, aceita)
        },
        "sincronizacao": _ler_valor(conexao, CHAVE_SINCRONIZACAO),
    }


def _ler_volta(conexao):
    try:
        volta = json.loads(_ler_valor(conexao, CHAVE_VOLTA))
        if (
            ler_instante(volta["aceita"])
            and isinstance(volta["registros"], dict)
            and "sincronizacao" in volta
        ):
            return volta
    except (TypeError, ValueError, KeyError):
        pass
    return SEM_VOLTA


def _ler_posteriores(conexao, aceita):
    return takewhile(lambda lido: lido[2] > aceita, _ler_registros(conexao))


def _ler_registros(conexao, tabela="registro"):
    """(id, registrado_em, instante) do mais recente ao mais antigo."""
    # julianday compara instantes, mesmo que os fusos dos textos sejam diferentes.
    linhas = conexao.execute(
        f"SELECT id, registrado_em FROM {tabela} ORDER BY julianday(registrado_em) DESC"
    )
    for id_registro, texto in linhas:
        instante = ler_instante(texto)
        if instante:
            yield id_registro, texto, instante


def ler_instante(texto):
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
