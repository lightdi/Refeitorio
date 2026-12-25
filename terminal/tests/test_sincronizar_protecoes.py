"""Testes do spec 025: proteções que só aparecem quando algo dá errado.

Vieram da revisão: cada regra daqui estava certa no código, mas podia ser retirada
sem nenhum teste acusar. Os testes olham o banco, a pasta, o log e o que chega ao
servidor falso, e não a estrutura da rotina.
"""

import os
import signal
import socket
import sqlite3
import threading
import time
from datetime import timedelta

import pytest

from apoio_sincronizar import (  # noqa: F401 (as fixtures são usadas pelo nome)
    ALMEIDA,
    DADO_PESSOAL,
    TOKEN,
    agora,
    avisos,
    caminho,
    cardapio,
    ciclo,
    configuracao,
    criar_servidor,
    dias_atras,
    enviar,
    fotos,
    guardados,
    iniciar_ciclo,
    ler_configuracao,
    ler_dados,
    pacote,
    pendentes,
    prazos,
    rede,
    registro_do_log,
    semear,
    servidor,
    sudo,
)
from test_base_do_terminal import PRAZO, abrir_processo  # noqa: F401 (fixture)
from test_data_ao_ligar import DATA_FIXA
from test_registro_do_aluno import consultar, executar

DUAS_TABELAS = pytest.mark.parametrize("tabela", ["registro", "registro_incerto"])
FOTO_A, FOTO_B = b"foto inventada A" * 200_000, b"foto inventada B" * 900


def com_fotos(*nomes):
    return pacote(cardapios=[cardapio(dia, nome) for dia, nome in enumerate(nomes)])


def listar(pasta):
    return set(os.listdir(pasta)) if pasta.exists() else set()


# --- Limpeza dos 30 dias -------------------------------------------------


@DUAS_TABELAS
def test_limpeza_com_o_servidor_adiantado_nao_apaga_antes_da_hora(
    caminho, servidor, ciclo, tabela
):
    ids = semear(caminho, tabela=tabela, inicio=dias_atras(10), enviado=1)
    servidor.agora = agora() + timedelta(days=60)

    assert ciclo() is True

    assert guardados(caminho, tabela) == set(ids)


@DUAS_TABELAS
def test_limpeza_com_o_aparelho_adiantado_nao_apaga_antes_da_hora(
    caminho, servidor, ciclo, tabela
):
    # O relógio da máquina é o "adiantado": o servidor está logo depois da data fixa.
    servidor.agora = DATA_FIXA + timedelta(days=1)
    enviado_em = servidor.agora - timedelta(days=28)
    assert agora() - enviado_em > timedelta(days=32), "a máquina está com a data errada"
    ids = semear(caminho, tabela=tabela, inicio=enviado_em, enviado=1)

    assert ciclo() is True

    assert guardados(caminho, tabela) == set(ids)


@DUAS_TABELAS
def test_limpeza_apaga_o_enviado_antigo_das_duas_tabelas(caminho, ciclo, tabela):
    semear(caminho, tabela=tabela, inicio=dias_atras(32), enviado=1)
    recente = semear(caminho, tabela=tabela, inicio=dias_atras(28), enviado=1)

    assert ciclo() is True

    assert guardados(caminho, tabela) == set(recente)


# --- Resposta que se contradiz -------------------------------------------


@DUAS_TABELAS
def test_id_aceito_e_recusado_ao_mesmo_tempo_continua_pendente(
    caminho, servidor, ciclo, tabela
):
    # Antigo: marcado como enviado, a limpeza o apagaria no mesmo ciclo.
    duvidoso, aceito = semear(caminho, 2, tabela, inicio=dias_atras(40), passo=86400)

    def contradizer(servidor, pedido, corpo):
        resposta = servidor.processar(corpo)
        resposta["recusados"] = [{"id": duvidoso, "motivo": "valor inválido"}]
        assert duvidoso in resposta["aceitos"]
        enviar(pedido, 200, resposta)

    servidor.falhas = [contradizer]

    ciclo()

    assert pendentes(caminho, tabela) == {duvidoso}
    assert consultar(caminho, "SELECT id FROM recusa") == [(duvidoso,)]

    # Em outro dia, ele vai de novo.
    executar(caminho, "UPDATE recusa SET recusado_em = ?", (dias_atras(2).isoformat(),))
    assert ciclo() is True
    assert duvidoso in [registro["id"] for registro in servidor.lotes[-1]]
    assert not pendentes(caminho, tabela)


@pytest.mark.parametrize("versao", [None, ""], ids=["nula", "vazia"])
def test_pacote_sem_versao_e_descartado(caminho, servidor, ciclo, avisos, versao):
    semear(caminho)
    antes = ler_dados(caminho)
    servidor.falhas = [
        lambda servidor, pedido, corpo: enviar(
            pedido, 200,
            servidor.processar(corpo) | {"versao_dados": versao, "dados": pacote()},
        )
    ]

    ciclo()

    assert ler_dados(caminho) == antes
    assert avisos().strip()
    servidor.publicar(pacote())
    assert ciclo() is True
    assert ler_configuracao(caminho, "versao_dados") == servidor.versao


# --- Abertura do banco ---------------------------------------------------


def test_toda_gravacao_espera_o_disco(caminho, servidor, ciclo, monkeypatch):
    # O padrão do SQLite muda com a distribuição: aqui toda conexão nasce em NORMAL,
    # e a rotina precisa pedir FULL (2) por conta própria antes de gravar.
    abrir = sqlite3.connect
    vistos = []

    class Espiao(sqlite3.Connection):
        def _anotar(self, sql):
            if sql.split()[0].upper() in ("INSERT", "UPDATE", "DELETE", "CREATE"):
                vistos.append(super().execute("PRAGMA synchronous").fetchone()[0])

        def execute(self, sql, *valores):
            self._anotar(sql)
            return super().execute(sql, *valores)

        def executemany(self, sql, valores):
            self._anotar(sql)
            return super().executemany(sql, valores)

    def abrir_em_normal(*argumentos, **opcoes):
        conexao = abrir(*argumentos, **opcoes | {"factory": Espiao})
        conexao.execute("PRAGMA synchronous = NORMAL")
        return conexao

    semear(caminho)
    servidor.publicar(pacote())
    monkeypatch.setattr(sqlite3, "connect", abrir_em_normal)

    assert ciclo() is True

    assert vistos, "nenhuma gravação passou pelo espião"
    assert min(vistos) >= 2


@pytest.mark.parametrize("momento", ["ao-comecar", "depois-da-rede"])
def test_banco_que_some_bem_na_hora_de_abrir_nao_e_recriado(
    caminho, servidor, ciclo, monkeypatch, momento
):
    # O Flask pode renomear o arquivo entre a conferência e a abertura.
    ids = semear(caminho)
    guardado = f"{caminho}.guardado"
    abrir = sqlite3.connect

    def renomear_e_abrir(*argumentos, **opcoes):
        if caminho.exists() and (momento == "ao-comecar" or servidor.lotes):
            for sufixo in ("-wal", "-shm", ""):
                if os.path.exists(f"{caminho}{sufixo}"):
                    os.rename(f"{caminho}{sufixo}", f"{guardado}{sufixo}")
        return abrir(*argumentos, **opcoes)

    with monkeypatch.context() as troca:
        troca.setattr(sqlite3, "connect", renomear_e_abrir)
        assert ciclo() is False

    assert os.path.exists(guardado), "a troca não aconteceu"
    assert not caminho.exists()
    assert pendentes(guardado) == set(ids)


# --- Fotos ---------------------------------------------------------------


def test_foto_com_o_conteudo_de_outra_nao_e_guardada(fotos, servidor, ciclo, avisos):
    a, b = servidor.publicar_foto(FOTO_A), servidor.publicar_foto(FOTO_B)
    servidor.publicar(com_fotos(a, b))
    # Resposta perfeita, só que de outra imagem.
    servidor.falhas_das_fotos = [
        lambda servidor, pedido, nome: enviar(pedido, 200, b"outra imagem inventada")
    ]

    ciclo()

    (trocada,) = {a, b} - listar(fotos)
    assert avisos().strip()
    assert ciclo() is True
    assert listar(fotos) == {a, b}
    assert (fotos / trocada).read_bytes() == servidor.fotos[trocada]


@pytest.fixture
def morrer_gravando(abrir_processo, configuracao, servidor):  # noqa: F811
    """Roda a rotina até o sistema a matar no meio da gravação da foto grande."""
    programa = """
import resource, signal
# Ao passar de 1 MB num arquivo, o sistema mata o processo, como na queda de energia.
signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
resource.setrlimit(resource.RLIMIT_FSIZE, (2**20, 2**20))
from refeitorio_terminal import sincronizar
sincronizar.principal()
"""

    def morrer():
        processo, registro = abrir_processo("-c", programa, **configuracao)
        assert processo.wait(timeout=PRAZO) == -signal.SIGXFSZ, registro.read_text()
        assert servidor.fotos_pedidas, "morreu antes de baixar a foto"

    return morrer


def test_foto_gravada_pela_metade_nunca_aparece_com_o_nome_certo(
    fotos, servidor, ciclo, morrer_gravando
):
    nome = servidor.publicar_foto(FOTO_A)
    servidor.publicar(com_fotos(nome))

    morrer_gravando()

    assert nome not in listar(fotos)
    assert ciclo() is True
    assert (fotos / nome).read_bytes() == FOTO_A
    assert listar(fotos) == {nome}


def test_resto_de_gravacao_interrompida_e_apagado(
    fotos, servidor, ciclo, morrer_gravando
):
    servidor.publicar(com_fotos(servidor.publicar_foto(FOTO_A)))
    morrer_gravando()
    # A foto saiu do cardápio: ninguém mais vai gravar por cima do resto.
    b = servidor.publicar_foto(FOTO_B)
    servidor.publicar(com_fotos(b))

    assert ciclo() is True

    assert listar(fotos) == {b}


# --- Rede ----------------------------------------------------------------


def test_nada_e_enviado_depois_de_a_rotina_desistir(
    caminho, servidor, ciclo, prazos, monkeypatch
):
    prazos(PRAZO_DA_REDE=0.2, PRAZO_DO_CICLO=0.2)
    ids = semear(caminho)
    procurar = socket.getaddrinfo
    terminou = threading.Event()

    def procurar_devagar(*argumentos, **opcoes):
        time.sleep(0.8)
        try:
            return procurar(*argumentos, **opcoes)
        finally:
            terminou.set()

    with monkeypatch.context() as troca:
        troca.setattr(socket, "getaddrinfo", procurar_devagar)
        assert ciclo() is False
        assert not terminou.is_set(), "a rotina esperou a procura do nome"
        assert terminou.wait(5)
        time.sleep(0.4)  # tempo de sobra para um envio atrasado chegar

    assert servidor.pedidos == []
    assert pendentes(caminho) == set(ids)


COMECOS = {
    "no-cabecalho": b"HTTP/1.1 200 OK\r\nX-Demora: ",
    # HTTP/1.1, como o Caddy: a conexão serviria para outros pedidos.
    "no-corpo": b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n{",
    # O Python esquece o soquete ao ler este cabeçalho, mas continua lendo o corpo.
    "fecha": (
        b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 100000\r\n\r\n{"
    ),
}


@pytest.mark.parametrize("comeco", COMECOS.values(), ids=COMECOS)
def test_a_conexao_presa_e_solta_quando_a_rotina_desiste(
    servidor, ciclo, prazos, comeco
):
    prazos(PRAZO_DA_REDE=0.4, PRAZO_DO_CICLO=0.4)
    soltou = threading.Event()

    def gotejar(servidor, pedido, corpo):
        # Um byte de cada vez: o prazo de cada leitura nunca vence sozinho.
        pedido.wfile.write(comeco)
        try:
            while not servidor.soltar.wait(0.02):
                pedido.wfile.write(b" ")
        except OSError:
            soltou.set()

    servidor.falhas = [gotejar]

    assert ciclo() is False

    assert soltou.wait(3), "a conexão continuou aberta, lendo para sempre"


@pytest.mark.parametrize(
    "linha",
    [f"{ALMEIDA} Aluno Exemplo Almeida", f"HTTP/{ALMEIDA} 200 OK"],
    ids=["sem-protocolo", "protocolo-estranho"],
)
def test_resposta_quebrada_nao_aparece_no_log(
    caminho, servidor, ciclo, avisos, caplog, linha
):
    ids = semear(caminho)
    servidor.falhas = [
        lambda servidor, pedido, corpo: pedido.wfile.write(f"{linha}\r\n\r\n".encode())
    ]

    assert ciclo() is False

    assert avisos().strip()
    assert not DADO_PESSOAL.search(caplog.text)
    assert pendentes(caminho) == set(ids)


def test_token_que_nao_cabe_no_cabecalho_nao_aparece_no_log(
    caminho, servidor, ciclo, avisos, caplog
):
    # Colado com uma quebra de linha: o erro do Python cita o cabeçalho inteiro.
    ids = semear(caminho)

    assert ciclo(TERMINAL_TOKEN=f"{TOKEN}\nresto") is False

    assert servidor.pedidos == []
    assert avisos().strip()
    assert TOKEN not in caplog.text
    assert pendentes(caminho) == set(ids)
