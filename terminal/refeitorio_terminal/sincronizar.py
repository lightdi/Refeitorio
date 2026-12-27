"""Rotina que envia os almoços e recebe os dados do servidor, em segundo plano.

É um processo à parte do Flask: `python -m refeitorio_terminal.sincronizar`. O banco
nunca fica aberto durante a rede, para o aluno não esperar.
"""

import hashlib
import json
import logging
import os
import socket
import sqlite3
import sys
import time
import traceback
from contextlib import closing, contextmanager, suppress
from datetime import datetime, timedelta
from itertools import islice
from pathlib import Path

from . import correcao, fotos, ler_ambiente, pacote, relogio
from .banco import FUSO
from .excecoes import AjusteFalhou
from .rede import ConfiguracaoInvalida, Falha, Servidor
from .relogio import CHAVE_SINCRONIZACAO, DATA_FIXA
from .services import CHAVE_TENTATIVA

# Em segundos.
PRAZO_DA_REDE = 10
PRAZO_DO_CICLO = 60  # sem contar as fotos
INTERVALO = 300
INTERVALO_SEM_DATA = 5  # até a data ser confirmada nesta ligada
ESPERA_DO_REGISTRO = 10
REPETIR_NO_LOG = 300  # a mesma falha, enquanto a data não é confirmada

ROTA = "/api/v1/sincronizar"
ROTA_DA_HORA = "/api/v1/hora"
TAMANHO_DO_LOTE = 500
DIAS_GUARDADOS = 30
ULTIMO_ANO = 2100
TABELAS = {
    "configuracao", "curso", "turma", "aluno", "cardapio", "registro", "registro_incerto",
}

# Só da rotina, por isso não está em `banco.ESTRUTURA`.
TABELA_RECUSA = """CREATE TABLE IF NOT EXISTS recusa (
    id TEXT NOT NULL PRIMARY KEY,
    registrado_em TEXT NOT NULL,
    recusado_em TEXT NOT NULL
)"""
# `enviado = 0` precisa estar escrito, por causa do índice parcial.
PENDENTES = " UNION ALL ".join(
    "SELECT id, matricula, turma_id, data, refeicao, tipo, vai_comer, registrado_em, "
    f"{incerta} AS data_incerta FROM {tabela} WHERE enviado = 0"
    for tabela, incerta in (("registro", 0), ("registro_incerto", 1))
)
# O recusado só volta se mudou ou em outro dia, mesmo que o dia da recusa seja futuro.
A_ENVIAR = f"""SELECT * FROM ({PENDENTES}) AS pendente WHERE NOT EXISTS (
        SELECT 1 FROM recusa WHERE recusa.id = pendente.id
        AND recusa.registrado_em = pendente.registrado_em
        AND substr(recusa.recusado_em, 1, 10) = ?
    ) ORDER BY julianday(registrado_em), id"""

log = logging.getLogger(__name__)


# --- Um ciclo ------------------------------------------------------------


def sincronizar(configuracao, mesmo_sem_pendentes=True):
    """Faz um ciclo. Devolve se o servidor respondeu e tudo foi gravado."""
    deu_certo = False
    preparado = None  # o resultado só é anotado num banco que passou por `_preparar`
    try:
        servidor = _ler_servidor(configuracao)
        caminho = configuracao["TERMINAL_BANCO"]
        _preparar(caminho)
        preparado = caminho
        ligou_em = _descobrir_quando_ligou(servidor)
        _acertar_relogio(caminho, ligou_em, configuracao["TERMINAL_AJUSTAR_RELOGIO"])
        # Aqui também corrige o que foi registrado durante o ajuste.
        lote, versao = _ler_lote(caminho, set(), ligou_em)
        if lote or mesmo_sem_pendentes:
            _trocar_com_o_servidor(servidor, caminho, ligou_em, lote, versao)
            nomes = _ler_nomes_das_fotos(caminho)
            pasta = configuracao["TERMINAL_FOTOS"]
            fotos.atualizar(servidor, nomes, pasta, PRAZO_DA_REDE)
        deu_certo = True
    except Falha as erro:
        log.warning("Não sincronizou: %s.", erro)
    except sqlite3.Error as erro:
        log.warning("Não sincronizou: banco local com erro (%s).", _nome_do_erro(erro))
    except Exception as erro:
        # Sem a mensagem, que pode citar um aluno. O próximo ciclo tenta de novo.
        onde = "".join(traceback.format_tb(erro.__traceback__))
        log.error("Não sincronizou: %s em\n%s", type(erro).__name__, onde)
    if preparado is not None:
        _anotar_tentativa(preparado, deu_certo)
    return deu_certo


def _anotar_tentativa(caminho, deu_certo):
    """Para a tela. Só grava quando muda, para não gastar o cartão do aparelho."""
    valor = "ok" if deu_certo else "falhou"
    # É só um aviso: sem conseguir gravar, o ciclo vale do mesmo jeito.
    with suppress(Exception):
        with _abrir(caminho) as conexao:
            anterior = conexao.execute(
                "SELECT valor FROM configuracao WHERE chave = ?", (CHAVE_TENTATIVA,)
            ).fetchone()
            if anterior == (valor,):
                return
            # Não se escreve num banco corrompido, que pode ter registro não enviado.
            if conexao.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                return
        with _gravar(caminho) as conexao:
            _definir(conexao, CHAVE_TENTATIVA, valor)


def _ler_servidor(configuracao):
    return Servidor(configuracao["TERMINAL_SERVIDOR_URL"], configuracao["TERMINAL_TOKEN"])


def _descobrir_quando_ligou(servidor):
    """A hora certa em que o aparelho ligou, que não depende do relógio."""
    pediu = relogio.ler_tempo_ligado()
    conteudo = servidor.baixar(ROTA_DA_HORA, PRAZO_DA_REDE)
    recebeu = relogio.ler_tempo_ligado()
    if recebeu - pediu > PRAZO_DA_REDE:
        raise Falha("a hora do servidor demorou demais para chegar")
    try:
        instante = _ler_hora(json.loads(conteudo)["agora"])
    except (ValueError, RecursionError, TypeError, KeyError):
        instante = None
    if instante is None:
        raise Falha("a hora do servidor não veio ou não pode estar certa")
    # Não se sabe em que ponto do pedido ela foi lida: o meio é o menor erro.
    return instante - timedelta(seconds=(pediu + recebeu) / 2)


def _hora_certa(ligou_em):
    return ligou_em + timedelta(seconds=relogio.ler_tempo_ligado())


def _corrigir(conexao, ligou_em):
    correcao.corrigir(conexao, relogio.ler_boot_id(), ligou_em, _hora_certa(ligou_em))


def _acertar_relogio(caminho, ligou_em, comando):
    """Ajusta o relógio, se preciso, e confirma a data. Sem isso, o envio segue igual."""
    # Antes do ajuste: se a energia cair no meio, a próxima ligada não corrige mais.
    with _gravar(caminho) as conexao:
        _corrigir(conexao, ligou_em)
    with relogio.vez_de_mudar(caminho):
        antes, certa = datetime.now(FUSO), _hora_certa(ligou_em)
        if abs(antes - certa) > correcao.FOLGA:
            # Somar meio minuto e cortar dá o minuto mais próximo.
            nova = f"{certa + timedelta(seconds=30):%Y-%m-%dT%H:%M}"
            try:
                relogio.chamar_script(comando, nova)
            except AjusteFalhou:
                return  # já está no log, e o próximo ciclo tenta de novo
            log.warning("Relógio ajustado de %s para %s.", antes.isoformat(), nova)
        with _gravar(caminho) as conexao:
            relogio.confirmar_pelo_servidor(conexao, _hora_certa(ligou_em))


def _trocar_com_o_servidor(servidor, caminho, ligou_em, lote, versao):
    """Repete os lotes até acabar. Sem nada a enviar, ainda pergunta pelos dados."""
    fim = time.monotonic() + PRAZO_DO_CICLO
    # Cada registro vai uma vez por ciclo, mesmo que mude ou fique sem resposta.
    tentados = set()
    while True:
        resta = fim - time.monotonic()
        if resta <= 0:
            raise Falha("o ciclo passou do prazo, e o resto vai no próximo")
        corpo = {"versao_dados": versao, "registros": lote}
        resposta = servidor.enviar_json(ROTA, corpo, min(PRAZO_DA_REDE, resta))
        instante = _conferir_resposta(resposta)
        _gravar_resultado(caminho, lote, resposta, instante)
        _receber_pacote(caminho, resposta)
        tentados.update(registro["id"] for registro in lote)
        lote, versao = _ler_lote(caminho, tentados, ligou_em)
        if not lote:
            return


def _ler_lote(caminho, tentados, ligou_em):
    """Os mais antigos ainda não tentados, no formato da API, e a versão dos dados.

    Corrige na mesma transação: nada registrado antes dela sai com a hora errada.
    """
    hoje = datetime.now(FUSO).date().isoformat()
    with _gravar(caminho) as conexao:
        _corrigir(conexao, ligou_em)
        conexao.row_factory = sqlite3.Row
        linhas = (
            dict(linha)
            for linha in conexao.execute(A_ENVIAR, (hoje,))
            if linha["id"] not in tentados
        )
        lote = list(islice(linhas, TAMANHO_DO_LOTE))
        versao = conexao.execute(
            "SELECT valor FROM configuracao WHERE chave = ?", (pacote.CHAVE_VERSAO,)
        ).fetchone()
    for registro in lote:
        registro["vai_comer"] = bool(registro["vai_comer"])
        registro["data_incerta"] = bool(registro["data_incerta"])
    return lote, versao["valor"] if versao else None


def _conferir_resposta(resposta):
    """Devolve a hora do servidor. Fora do contrato, nada da resposta vale."""
    try:
        versao = resposta["versao_dados"]
        certa = (
            isinstance(resposta["aceitos"], list)
            and all(isinstance(aceito, str) for aceito in resposta["aceitos"])
            and isinstance(resposta["recusados"], list)
            and all(isinstance(recusado["id"], str) for recusado in resposta["recusados"])
            and (versao is None or pacote.eh_texto(versao))
            and "dados" in resposta
        )
        instante = _ler_hora(resposta["agora"])
    except (TypeError, KeyError):
        certa = False
    if not certa:
        raise Falha("a resposta do servidor não segue o contrato")
    if instante is None:
        raise Falha("a hora do servidor não pode estar certa")
    return instante


def _ler_hora(texto):
    """None se não for uma hora com fuso, entre a data fixa e 2100."""
    try:
        instante = datetime.fromisoformat(texto)
        if instante.tzinfo is None:
            return None
        instante = instante.astimezone(FUSO)
    except (TypeError, ValueError, OverflowError):
        return None
    return instante if DATA_FIXA <= instante and instante.year <= ULTIMO_ANO else None


def _gravar_resultado(caminho, lote, resposta, instante):
    """Só conta o que foi enviado e não mudou desde então."""
    agora = datetime.now(FUSO)
    ids_recusados = {recusado["id"] for recusado in resposta["recusados"]}
    ids_aceitos = set(resposta["aceitos"]) - ids_recusados
    aceitos = [registro for registro in lote if registro["id"] in ids_aceitos]
    recusados = [registro for registro in lote if registro["id"] in ids_recusados]
    # Pelo relógio mais atrasado: um deles adiantado não apaga nada antes da hora.
    antes_de = (min(agora, instante) - timedelta(days=DIAS_GUARDADOS)).date().isoformat()
    with _gravar(caminho) as conexao:
        for registro in aceitos:
            tabela = "registro_incerto" if registro["data_incerta"] else "registro"
            conexao.execute(
                f"UPDATE {tabela} SET enviado = 1 "
                "WHERE id = :id AND registrado_em = :registrado_em",
                registro,
            )
            conexao.execute("DELETE FROM recusa WHERE id = :id", registro)
        conexao.executemany(
            "INSERT OR REPLACE INTO recusa (id, registrado_em, recusado_em) "
            "VALUES (?, ?, ?)",
            [(r["id"], r["registrado_em"], agora.isoformat()) for r in recusados],
        )
        _definir(conexao, CHAVE_SINCRONIZACAO, instante.isoformat())
        for tabela in ("registro", "registro_incerto"):
            conexao.execute(
                f"DELETE FROM {tabela} WHERE enviado = 1 AND data < ?", (antes_de,)
            )
    if aceitos:
        log.info("Registros enviados: %s.", len(aceitos))
    for registro in recusados:
        log.warning("O servidor recusou o registro %s, que fica guardado.", registro["id"])


def _definir(conexao, chave, valor):
    conexao.execute(
        "INSERT INTO configuracao (chave, valor) VALUES (?, ?) "
        "ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
        (chave, valor),
    )


def _receber_pacote(caminho, resposta):
    dados, versao = resposta["dados"], resposta["versao_dados"]
    if dados is None:
        return
    try:
        if not versao:
            raise pacote.PacoteInvalido("veio sem a versão")
        # Fora da transação: quem registra não espera a conferência.
        pacote.conferir(dados)
        with _gravar(caminho) as conexao:
            pacote.trocar(conexao, dados, versao)
    except pacote.PacoteInvalido as erro:
        log.warning("Pacote de dados descartado, valem os antigos: %s.", erro)
    else:
        log.info("Dados novos recebidos: %s alunos.", len(dados["alunos"]))


def _ler_nomes_das_fotos(caminho):
    with _abrir(caminho) as conexao:
        return {nome for (nome,) in conexao.execute("SELECT foto FROM cardapio") if nome}


# --- Banco ---------------------------------------------------------------


def _preparar(caminho):
    """Quem cria o banco é o Flask. Aqui só entra a tabela que é da rotina."""
    with _abrir(caminho) as conexao:
        tabelas = {
            nome
            for (nome,) in conexao.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if not TABELAS <= tabelas:
            raise Falha("o banco local ainda não tem as tabelas")
        if "recusa" not in tabelas:
            # Confere antes, porque não se escreve num banco corrompido.
            if conexao.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                raise Falha("o banco local está corrompido")
            conexao.execute(TABELA_RECUSA)


@contextmanager
def _abrir(caminho):
    """Uma conexão curta. Não cria o arquivo nem muda o modo do diário."""
    try:
        # Vazio, o Flask ainda o está criando, e até uma leitura o faria falhar.
        if os.stat(caminho).st_size == 0:
            raise Falha("o banco local ainda está vazio")
    except OSError:
        raise Falha("o banco local não foi encontrado") from None
    endereco = f"{Path(caminho).absolute().as_uri()}?mode=rw"
    with closing(sqlite3.connect(endereco, uri=True, isolation_level=None)) as conexao:
        conexao.execute("PRAGMA synchronous = FULL")
        conexao.execute("PRAGMA foreign_keys = ON")
        yield conexao


@contextmanager
def _gravar(caminho):
    """Confirma ao sair do bloco; com qualquer erro, desfaz tudo."""
    with _abrir(caminho) as conexao, conexao:
        conexao.execute("BEGIN IMMEDIATE")
        yield conexao


def _nome_do_erro(erro):
    # Sem a mensagem, que pode citar o conteúdo de um banco estragado.
    return getattr(erro, "sqlite_errorname", type(erro).__name__)


# --- A repetição dos ciclos ----------------------------------------------


class SemRepetir(logging.Filter):
    """Com `ligado`, a mesma falha só volta ao log depois de `REPETIR_NO_LOG`."""

    def __init__(self):
        super().__init__()
        self.ligado = False
        self._anotadas = {}  # mensagem: quando foi para o log

    def filter(self, registro):
        if not self.ligado or registro.levelno < logging.WARNING:
            return True
        agora = time.monotonic()
        self._anotadas = {
            mensagem: quando
            for mensagem, quando in self._anotadas.items()
            if agora - quando < REPETIR_NO_LOG
        }
        mensagem = registro.getMessage()
        if mensagem in self._anotadas:
            return False
        self._anotadas[mensagem] = agora
        return True


def principal():
    """Não trata o SIGTERM: sair na hora é seguro, como na queda de energia."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sem_repetir = SemRepetir()
    # Na saída, e não em `log`: vale também para o script do relógio, de `relogio.py`.
    for saida in logging.getLogger().handlers:
        saida.addFilter(sem_repetir)
    configuracao = ler_ambiente()
    caminho = configuracao["TERMINAL_BANCO"]
    try:
        _ler_servidor(configuracao)
    except ConfiguracaoInvalida as erro:
        log.warning("Sincronização desligada: %s.", erro)
        # Parada, e não encerrada: senão o systemd a abriria de novo sem parar.
        while True:
            time.sleep(INTERVALO)
    trava = _travar(caminho)
    if trava is None:
        log.error("Já há uma rotina de sincronização para este banco.")
        sys.exit(1)
    with trava:
        proximo_envio = time.monotonic()
        while True:
            # Antes do ciclo: o que for registrado durante ele conta como novo.
            conhecidos = _ler_pendentes(caminho)
            # Sem a data confirmada, os ciclos são muitos, e quase todos só pedem a hora.
            sem_repetir.ligado = not _data_confirmada(caminho)
            na_vez = time.monotonic() >= proximo_envio
            deu_certo = sincronizar(configuracao, mesmo_sem_pendentes=na_vez)
            if na_vez and deu_certo:
                proximo_envio = time.monotonic() + INTERVALO
            _esperar_a_vez(caminho, conhecidos, deu_certo)


def _travar(caminho):
    """None se outra rotina já cuida deste banco.

    É um nome na memória do sistema (o zero no começo diz isso), não um arquivo: some
    com o processo, mesmo que ele seja morto.
    """
    resumo = hashlib.sha256(os.path.realpath(caminho).encode()).hexdigest()
    trava = socket.socket(socket.AF_UNIX)
    try:
        trava.bind(f"\0refeitorio-sincronizar-{resumo}")
        return trava
    except OSError:
        trava.close()
        return None


def _esperar_a_vez(caminho, conhecidos, deu_certo):
    """Volta no próximo intervalo, ou logo depois de um registro novo."""
    if not _data_confirmada(caminho):
        time.sleep(INTERVALO_SEM_DATA)
        return
    fim = time.monotonic() + INTERVALO
    # Depois de uma falha, registro novo não antecipa nada.
    passo = ESPERA_DO_REGISTRO if deu_certo else INTERVALO
    while (resta := fim - time.monotonic()) > 0:
        time.sleep(min(passo, resta))
        if deu_certo and _ler_pendentes(caminho) - conhecidos:
            return


def _data_confirmada(caminho):
    try:
        with _abrir(caminho) as conexao:
            return relogio.confirmado_em(conexao, relogio.ler_boot_id())
    except Exception:
        return False  # o ciclo é que avisa


def _ler_pendentes(caminho):
    """O id e a hora de cada um: o registro que mudou conta como novo."""
    try:
        with _abrir(caminho) as conexao:
            return set(conexao.execute(f"SELECT id, registrado_em FROM ({PENDENTES})"))
    except Exception:
        return set()  # o ciclo é que avisa


if __name__ == "__main__":
    principal()
