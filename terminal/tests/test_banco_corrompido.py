"""Testes do spec 017: banco corrompido ao ligar.

`banco.abrir_ou_recuperar` é usado dentro de cada teste, para cada critério falhar
por si. O valor devolvido não está no contrato, então nenhum teste depende dele.
Todos os alunos daqui são inventados.
"""

import http.client
import json
import logging
import os
import re
import resource
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

PASTA_TERMINAL = Path(__file__).resolve().parents[1]
PRAZO = 20  # segundos
FORTALEZA = ZoneInfo("America/Fortaleza")
PAGINA = 4096  # tamanho padrão da página do SQLite
LIXO = b"isto nao e um banco SQLite. " * 500
ALUNOS = [(f"FICT9{n:03}", f"Aluno Exemplo Zacarias {n:03}") for n in range(400)]


# --- Apoio ---------------------------------------------------------------


def ligar(caminho):
    from refeitorio_terminal import banco

    banco.abrir_ou_recuperar(str(caminho))


def criar_banco(caminho):
    """Banco bom, com várias páginas de alunos e tudo já juntado do -wal."""
    from refeitorio_terminal import banco

    banco.preparar(str(caminho))
    with closing(banco.conectar(str(caminho))) as conexao, conexao:
        conexao.execute("INSERT INTO curso (id, nome) VALUES (1, 'Curso Exemplo')")
        conexao.execute(
            "INSERT INTO turma (id, curso_id, nome, ordem) "
            "VALUES (1, 1, 'Turma Exemplo', 1)"
        )
        conexao.executemany(
            "INSERT INTO aluno (matricula, nome, turma_id) VALUES (?, ?, 1)", ALUNOS
        )
    assert not auxiliar(caminho, "-wal").exists()


def registrar(conexao, matricula="FICT9001"):
    conexao.execute(
        "INSERT INTO registro (id, matricula, turma_id, data, refeicao, tipo, "
        "vai_comer, registrado_em) VALUES (?, ?, 1, '2026-12-16', 'almoco', "
        "'presenca', 1, '2026-12-16T11:42:07-03:00')",
        (f"registro-de-{matricula}", matricula),
    )
    conexao.commit()


def criar_banco_com_wal(caminho):
    """Banco como fica depois da queda de energia: o registro só está no -wal."""
    from refeitorio_terminal import banco

    origem = caminho.parent / "origem"
    origem.mkdir()
    ligado = origem / "ligado.sqlite3"
    criar_banco(ligado)
    with closing(banco.conectar(str(ligado))) as conexao:
        registrar(conexao)
        # Copia com a conexão aberta: fechar juntaria o -wal ao banco.
        for sufixo in ("", "-wal", "-shm"):
            shutil.copyfile(auxiliar(ligado, sufixo), auxiliar(caminho, sufixo))
    shutil.rmtree(origem)
    assert auxiliar(caminho, "-wal").stat().st_size > 0


def auxiliar(caminho, sufixo):
    return Path(f"{caminho}{sufixo}")


def estragar_paginas(caminho):
    """Troca o terço do meio por lixo e mantém o começo, que tem as tabelas."""
    conteudo = bytearray(caminho.read_bytes())
    paginas = len(conteudo) // PAGINA
    assert paginas >= 12
    for pagina in range(paginas // 3, 2 * paginas // 3):
        conteudo[pagina * PAGINA : (pagina + 1) * PAGINA] = b"\xa5" * PAGINA
    caminho.write_bytes(conteudo)


def cortar_no_meio(caminho):
    conteudo = caminho.read_bytes()
    caminho.write_bytes(conteudo[: len(conteudo) // 2 + 100])


def estragar_contagem_de_paginas_livres(caminho):
    """O quick_check conta este erro como resultado, sem lançar exceção."""
    conteudo = bytearray(caminho.read_bytes())
    conteudo[36:40] = (7).to_bytes(4, "big")
    caminho.write_bytes(conteudo)
    with closing(sqlite3.connect(caminho)) as conexao:
        assert conexao.execute("PRAGMA quick_check").fetchone()[0] != "ok"


def estragar_texto_do_esquema(caminho):
    """O SQLite cita o texto na mensagem de erro, que deixa de ser UTF-8."""
    conteudo = bytearray(caminho.read_bytes())
    inicio = conteudo.index(b"CREATE TABLE registro") + 6
    conteudo[inicio : inicio + 20] = b"\xa5" * 20
    caminho.write_bytes(conteudo)


def trocar_formato_do_esquema(formato):
    """O byte 47 é o formato do esquema, e o SQLite só conhece de 1 a 4."""

    def estragar(caminho):
        conteudo = bytearray(caminho.read_bytes())
        conteudo[47] = formato
        caminho.write_bytes(conteudo)

    return estragar


def inteiro_do_sqlite(numero):
    """Inteiro de tamanho variável do formato: 7 bits por byte."""
    partes = [numero & 0x7F]
    while numero := numero >> 7:
        partes.insert(0, numero & 0x7F | 0x80)
    return bytes(partes)


def declarar_texto_grande_demais(caminho):
    """A linha da tabela aluno, no esquema, passa a dizer que o SQL tem 1,5 GB.

    O limite do SQLite é 1 GB: ele responde "string or blob too big" (código 18).
    """
    conteudo = bytearray(caminho.read_bytes())
    # Antes do texto há 10 bytes: tamanho da linha (2), rowid (1), tamanho do
    # cabeçalho (1) e os tipos das cinco colunas (6).
    inicio = conteudo.index(b"tablealunoaluno") - 10
    texto = 1_500_000_000
    tipos = b"\x17\x17\x17\x01" + inteiro_do_sqlite(texto * 2 + 13)
    cabecalho = bytes([len(tipos) + 1]) + tipos
    # As outras colunas somam 16 bytes. Se a conta não fechar, o SQLite já
    # responde que o banco está corrompido, e o caso testado seria outro.
    linha = (
        inteiro_do_sqlite(len(cabecalho) + 16 + texto) + b"\x05" + cabecalho
    )
    conteudo[inicio : inicio + len(linha)] = linha
    caminho.write_bytes(conteudo)


def consultar(caminho, sql):
    from refeitorio_terminal import banco

    with closing(banco.conectar(str(caminho))) as conexao:
        return [tuple(linha) for linha in conexao.execute(sql)]


def alunos(caminho):
    return consultar(caminho, "SELECT matricula, nome FROM aluno ORDER BY matricula")


def registrados(caminho):
    return [linha[0] for linha in consultar(caminho, "SELECT matricula FROM registro")]


def conferir_banco_novo(caminho):
    """Inteiro, com as tabelas, sem nada do antigo e aceitando registro."""
    from refeitorio_terminal import banco

    assert alunos(caminho) == []
    assert registrados(caminho) == []
    assert consultar(caminho, "PRAGMA quick_check") == [("ok",)]
    with closing(banco.conectar(str(caminho))) as conexao:
        registrar(conexao, "FICT9002")
    assert registrados(caminho) == ["FICT9002"]


def arquivos_corrompidos(caminho):
    """Tudo o que foi guardado, inclusive os auxiliares."""
    return sorted(
        arquivo
        for arquivo in caminho.parent.iterdir()
        if arquivo.name.startswith(f"{caminho.name}.corrompido-")
    )


def bancos_guardados(caminho):
    return [
        arquivo
        for arquivo in arquivos_corrompidos(caminho)
        if not arquivo.name.endswith(("-wal", "-shm"))
    ]


def unico_guardado(caminho):
    guardados = bancos_guardados(caminho)
    assert len(guardados) == 1
    return guardados[0]


def erros(caplog):
    return [r for r in caplog.records if r.levelno >= logging.ERROR]


# --- CA-01: banco bom ----------------------------------------------------


def test_ca01_banco_bom_continua_o_mesmo_com_os_dados(tmp_path, caplog):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco(caminho)

    ligar(caminho)
    ligar(caminho)

    assert alunos(caminho) == ALUNOS
    assert arquivos_corrompidos(caminho) == []
    assert erros(caplog) == []


def test_ca01_banco_bom_e_antigo_ganha_as_tabelas_que_faltam(tmp_path):
    # Continua valendo o que `preparar` já fazia.
    caminho = tmp_path / "terminal.sqlite3"
    with closing(sqlite3.connect(caminho)) as conexao, conexao:
        conexao.execute(
            "CREATE TABLE configuracao (chave TEXT NOT NULL PRIMARY KEY, valor TEXT)"
        )
        conexao.execute("INSERT INTO configuracao VALUES ('ultimo_curso', 'Exemplo')")

    ligar(caminho)

    assert consultar(caminho, "SELECT * FROM configuracao") == [
        ("ultimo_curso", "Exemplo")
    ]
    assert registrados(caminho) == []
    assert arquivos_corrompidos(caminho) == []


def test_ca01_sem_arquivo_e_sem_pasta_cria_um_banco_novo(tmp_path, caplog):
    caminho = tmp_path / "pasta que falta" / "terminal.sqlite3"

    ligar(caminho)

    conferir_banco_novo(caminho)
    assert arquivos_corrompidos(caminho) == []
    assert erros(caplog) == []


def test_ca01_arquivo_de_0_byte_conta_como_banco_novo(tmp_path, caplog):
    caminho = tmp_path / "terminal.sqlite3"
    caminho.touch()

    ligar(caminho)

    conferir_banco_novo(caminho)
    assert arquivos_corrompidos(caminho) == []
    assert erros(caplog) == []


# --- CA-02: arquivo que não é banco --------------------------------------


@pytest.mark.parametrize("nome", ["terminal.sqlite3", "refeitório 100%25 #1?a=b.db"])
def test_ca02_arquivo_que_nao_e_banco_e_guardado_igual(tmp_path, nome):
    caminho = tmp_path / nome
    caminho.write_bytes(LIXO)

    ligar(caminho)

    assert unico_guardado(caminho).read_bytes() == LIXO
    conferir_banco_novo(caminho)


def test_ca02_nome_guardado_tem_data_e_hora_de_fortaleza(tmp_path):
    caminho = tmp_path / "terminal.sqlite3"
    caminho.write_bytes(LIXO)

    antes = datetime.now(FORTALEZA).strftime("%Y%m%d-%H%M%S")
    ligar(caminho)
    depois = datetime.now(FORTALEZA).strftime("%Y%m%d-%H%M%S")

    nome = unico_guardado(caminho).name
    partes = re.fullmatch(r"terminal\.sqlite3\.corrompido-(\d{8}-\d{6})", nome)
    assert partes, nome
    assert antes <= partes[1] <= depois


def test_ca02_caminho_sem_pasta_guarda_na_pasta_atual(tmp_path, monkeypatch):
    # É o caso do valor padrão de TERMINAL_BANCO.
    monkeypatch.chdir(tmp_path)
    (tmp_path / "terminal.sqlite3").write_bytes(LIXO)

    ligar("terminal.sqlite3")

    assert unico_guardado(tmp_path / "terminal.sqlite3").read_bytes() == LIXO


def test_ca02_ligar_de_novo_depois_de_recuperar_nao_guarda_nem_apaga_nada(tmp_path):
    caminho = tmp_path / "terminal.sqlite3"
    caminho.write_bytes(LIXO)
    ligar(caminho)
    conferir_banco_novo(caminho)

    ligar(caminho)

    assert registrados(caminho) == ["FICT9002"]
    assert unico_guardado(caminho).read_bytes() == LIXO


def test_ca02_criar_app_recupera_responde_na_saude_e_registra(tmp_path):
    from refeitorio_terminal import criar_app

    caminho = tmp_path / "terminal.sqlite3"
    caminho.write_bytes(LIXO)

    app = criar_app({"TERMINAL_BANCO": str(caminho)})

    resposta = app.test_client().get("/saude/")
    assert resposta.status_code == 200
    assert resposta.get_json() == {"situacao": "ok"}
    conferir_banco_novo(caminho)
    assert unico_guardado(caminho).read_bytes() == LIXO


# --- CA-03: páginas estragadas -------------------------------------------


@pytest.mark.parametrize(
    "estragar",
    [estragar_paginas, cortar_no_meio, estragar_contagem_de_paginas_livres],
)
def test_ca03_banco_estragado_e_guardado_igual_e_nasce_um_novo(tmp_path, estragar):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco(caminho)
    estragar(caminho)
    estragado = caminho.read_bytes()

    ligar(caminho)

    assert unico_guardado(caminho).read_bytes() == estragado
    conferir_banco_novo(caminho)


def test_ca03_auxiliares_sao_guardados_com_o_banco(tmp_path):
    # Fechar uma conexão comum junta o -wal ao banco estragado e o apaga:
    # o registro que só estava ali se perderia.
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco_com_wal(caminho)
    estragar_paginas(caminho)
    estragado = caminho.read_bytes()
    wal = auxiliar(caminho, "-wal").read_bytes()

    ligar(caminho)

    guardado = unico_guardado(caminho)
    assert guardado.read_bytes() == estragado
    assert auxiliar(guardado, "-wal").read_bytes() == wal
    # O conteúdo do -shm muda só de alguém ler o banco.
    assert auxiliar(guardado, "-shm").is_file()
    conferir_banco_novo(caminho)


def test_ca03_duas_corrupcoes_seguidas_guardam_os_dois_arquivos(tmp_path):
    caminho = tmp_path / "terminal.sqlite3"
    caminho.write_bytes(LIXO)
    ligar(caminho)
    segundo = LIXO + b"segunda vez"
    caminho.write_bytes(segundo)

    ligar(caminho)

    guardados = [arquivo.read_bytes() for arquivo in bancos_guardados(caminho)]
    assert sorted(guardados) == sorted([LIXO, segundo])
    conferir_banco_novo(caminho)


@pytest.mark.parametrize("sufixo", ["", "-wal"])
def test_ca03_nome_que_ja_existe_ganha_numero_e_nao_e_sobrescrito(tmp_path, sufixo):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco_com_wal(caminho)
    estragar_paginas(caminho)
    estragado = caminho.read_bytes()
    wal = auxiliar(caminho, "-wal").read_bytes()
    # Ocupa o nome de cada segundo do próximo minuto.
    agora = datetime.now(FORTALEZA)
    ocupados = [
        tmp_path
        / f"{caminho.name}.corrompido-{agora + timedelta(seconds=n):%Y%m%d-%H%M%S}{sufixo}"
        for n in range(60)
    ]
    for ocupado in ocupados:
        ocupado.write_bytes(b"guardado antes")

    ligar(caminho)

    assert all(ocupado.read_bytes() == b"guardado antes" for ocupado in ocupados)
    novos = [a for a in bancos_guardados(caminho) if a not in ocupados]
    assert len(novos) == 1
    assert re.fullmatch(
        r"terminal\.sqlite3\.corrompido-\d{8}-\d{6}\D*\d+", novos[0].name
    )
    assert novos[0].read_bytes() == estragado
    assert auxiliar(novos[0], "-wal").read_bytes() == wal


@pytest.mark.parametrize("falha", [1, 2, 3])
def test_ca03_renomeacao_que_falha_no_meio_deixa_o_banco_no_lugar(
    tmp_path, monkeypatch, falha
):
    # São três arquivos. Se o banco saísse antes dos auxiliares, a próxima ligada
    # criaria um novo ao lado do -wal antigo.
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco_com_wal(caminho)
    estragar_paginas(caminho)
    estragado = caminho.read_bytes()
    wal = auxiliar(caminho, "-wal").read_bytes()
    chamadas = []

    def falhar_na_vez(original):
        def renomear(*argumentos, **opcoes):
            chamadas.append(argumentos)
            if len(chamadas) == falha:
                raise OSError(5, "Input/output error")
            return original(*argumentos, **opcoes)

        return renomear

    with monkeypatch.context() as troca:
        for funcao in ("rename", "replace"):
            troca.setattr(os, funcao, falhar_na_vez(getattr(os, funcao)))
        with pytest.raises(OSError):
            ligar(caminho)

    assert caminho.is_file()
    assert caminho.read_bytes() == estragado
    assert bancos_guardados(caminho) == []

    # Na próxima ligada a corrupção é vista de novo e nada se perdeu.
    ligar(caminho)
    assert unico_guardado(caminho).read_bytes() == estragado
    assert wal in [a.read_bytes() for a in arquivos_corrompidos(caminho)]
    conferir_banco_novo(caminho)


# --- CA-04: não é corrupção ----------------------------------------------

SEGURA_O_BANCO = """
import sqlite3, sys, time

caminho, aviso = sys.argv[1:]
conexao = sqlite3.connect(caminho)
conexao.execute("PRAGMA locking_mode = EXCLUSIVE")
conexao.execute("INSERT INTO configuracao VALUES ('em_uso', 'sim')")
conexao.commit()
open(aviso, "w").close()
time.sleep(120)  # segue com o banco preso até ser morto
"""


@pytest.fixture
def abrir_processo(tmp_path):
    """Abre subprocessos do Python e encerra, no fim, só os que abriu."""
    abertos = []

    def abrir(*argumentos, **ambiente):
        saida = tmp_path / f"saida-{len(abertos)}.log"
        with saida.open("w") as arquivo:
            processo = subprocess.Popen(
                [sys.executable, *argumentos],
                cwd=PASTA_TERMINAL,
                env={**os.environ, **ambiente},
                stdin=subprocess.DEVNULL,
                stdout=arquivo,
                stderr=subprocess.STDOUT,
            )
        abertos.append(processo)
        return processo, saida

    yield abrir

    for processo in abertos:
        processo.kill()
        processo.wait(timeout=PRAZO)


def esperar(condicao, processo, saida):
    limite = time.monotonic() + PRAZO
    while not condicao():
        if processo.poll() is not None or time.monotonic() > limite:
            pytest.fail(f"O processo não ficou pronto:\n{saida.read_text()}")
        time.sleep(0.05)


def test_ca04_banco_em_uso_por_outro_processo_nao_e_renomeado(
    tmp_path, abrir_processo
):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco(caminho)
    aviso = tmp_path / "preso"
    processo, saida = abrir_processo("-c", SEGURA_O_BANCO, str(caminho), str(aviso))
    esperar(aviso.exists, processo, saida)
    antes = caminho.read_bytes()
    wal = auxiliar(caminho, "-wal").read_bytes()

    with pytest.raises(sqlite3.OperationalError):
        ligar(caminho)

    assert arquivos_corrompidos(caminho) == []
    assert caminho.read_bytes() == antes
    assert auxiliar(caminho, "-wal").read_bytes() == wal

    # Solto o banco, a nova tentativa do serviço funciona, com tudo no lugar.
    processo.kill()
    processo.wait(timeout=PRAZO)
    ligar(caminho)
    assert alunos(caminho) == ALUNOS
    assert consultar(caminho, "SELECT * FROM configuracao") == [("em_uso", "sim")]


def test_ca04_pasta_inacessivel_mostra_o_erro_e_nao_muda_nada(tmp_path):
    # Um arquivo no lugar da pasta bloqueia até o root, ao contrário do chmod.
    pasta = tmp_path / "pasta"
    pasta.write_bytes(b"sou um arquivo")

    with pytest.raises((OSError, sqlite3.OperationalError)):
        ligar(pasta / "terminal.sqlite3")

    assert pasta.read_bytes() == b"sou um arquivo"
    assert list(tmp_path.iterdir()) == [pasta]


def test_ca04_banco_que_nao_abre_nao_e_renomeado(tmp_path):
    # Uma pasta no lugar do banco dá o mesmo erro da falta de permissão:
    # SQLITE_CANTOPEN.
    caminho = tmp_path / "terminal.sqlite3"
    caminho.mkdir()

    with pytest.raises((OSError, sqlite3.OperationalError)):
        ligar(caminho)

    assert caminho.is_dir()
    assert arquivos_corrompidos(caminho) == []


def test_ca04_corrompido_em_pasta_sem_permissao_mostra_o_erro_e_fica_igual(
    tmp_path, monkeypatch
):
    caminho = tmp_path / "terminal.sqlite3"
    caminho.write_bytes(LIXO)

    def negar(*_argumentos, **_opcoes):
        raise PermissionError(13, "Permission denied")

    # O root ignora o chmod, então a recusa do sistema é simulada.
    for funcao in ("rename", "replace", "link"):
        monkeypatch.setattr(os, funcao, negar)

    with pytest.raises(PermissionError):
        ligar(caminho)

    assert caminho.read_bytes() == LIXO
    assert arquivos_corrompidos(caminho) == []


def test_ca04_disco_sem_espaco_nao_renomeia_o_banco(tmp_path):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco(caminho)
    antes = caminho.read_bytes()

    # Com o limite em zero, o sistema recusa qualquer escrita em arquivo,
    # como no disco cheio.
    limite, maximo = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, maximo))
    try:
        with pytest.raises((OSError, sqlite3.OperationalError)):
            ligar(caminho)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (limite, maximo))

    assert arquivos_corrompidos(caminho) == []
    assert caminho.read_bytes() == antes
    ligar(caminho)
    assert alunos(caminho) == ALUNOS


@pytest.mark.parametrize(
    ("codigo", "mensagem"),
    [
        (sqlite3.SQLITE_BUSY, "database is locked"),
        (sqlite3.SQLITE_FULL, "database or disk is full"),
        (sqlite3.SQLITE_PERM, "access permission denied"),
        (sqlite3.SQLITE_READONLY, "attempt to write a readonly database"),
        (sqlite3.SQLITE_CANTOPEN, "unable to open database file"),
        (sqlite3.SQLITE_IOERR, "disk I/O error"),
        (sqlite3.SQLITE_IOERR_READ, "disk I/O error"),
        # Mesmo código do formato não suportado, mas não está na lista fechada.
        (sqlite3.SQLITE_ERROR, "SQL logic error"),
    ],
)
def test_ca04_erro_fora_da_lista_na_conferencia_sobe_sem_renomear(
    tmp_path, monkeypatch, codigo, mensagem
):
    # Simulado na borda do sqlite3: disco com defeito não se provoca num teste.
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco(caminho)
    antes = caminho.read_bytes()
    erro = sqlite3.OperationalError(mensagem)
    erro.sqlite_errorcode = codigo

    class CursorComErro(sqlite3.Cursor):
        def execute(self, sql, *argumentos):
            if "quick_check" in sql:
                raise erro
            return super().execute(sql, *argumentos)

    class ConexaoComErro(sqlite3.Connection):
        def cursor(self, fabrica=CursorComErro):
            return super().cursor(fabrica)

        def execute(self, sql, *argumentos):
            return self.cursor().execute(sql, *argumentos)

    conectar = sqlite3.connect

    def conectar_com_erro(*argumentos, **opcoes):
        return conectar(*argumentos, **{**opcoes, "factory": ConexaoComErro})

    with monkeypatch.context() as troca:
        troca.setattr(sqlite3, "connect", conectar_com_erro)
        with pytest.raises(sqlite3.OperationalError) as subiu:
            ligar(caminho)

    assert subiu.value is erro
    assert arquivos_corrompidos(caminho) == []
    assert caminho.read_bytes() == antes
    ligar(caminho)
    assert alunos(caminho) == ALUNOS


# --- CA-05: registro no -wal ---------------------------------------------


def test_ca05_registro_que_so_esta_no_wal_continua_la(tmp_path):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco_com_wal(caminho)

    ligar(caminho)

    assert registrados(caminho) == ["FICT9001"]
    assert alunos(caminho) == ALUNOS
    assert arquivos_corrompidos(caminho) == []


def test_ca05_registro_do_wal_continua_la_sem_o_shm(tmp_path):
    # O -shm é só um índice: o SQLite o refaz a partir do -wal.
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco_com_wal(caminho)
    auxiliar(caminho, "-shm").unlink()

    ligar(caminho)

    assert registrados(caminho) == ["FICT9001"]
    assert arquivos_corrompidos(caminho) == []


@pytest.mark.parametrize("inicio_bom", [0, 60], ids=["inteiro", "so_o_conteudo"])
def test_ca05_wal_estragado_sozinho_nao_perde_o_banco_bom(tmp_path, inicio_bom):
    from refeitorio_terminal import banco

    caminho = tmp_path / "terminal.sqlite3"
    criar_banco_com_wal(caminho)
    wal = auxiliar(caminho, "-wal")
    conteudo = wal.read_bytes()
    wal.write_bytes(
        conteudo[:inicio_bom] + b"\xa5" * (len(conteudo) - inicio_bom)
    )

    ligar(caminho)

    assert alunos(caminho) == ALUNOS
    assert bancos_guardados(caminho) == []
    with closing(banco.conectar(str(caminho))) as conexao:
        registrar(conexao, "FICT9003")
    assert registrados(caminho) == ["FICT9003"]


# --- Escrita interrompida no -journal --------------------------------------


def criar_banco_com_journal(caminho):
    """Banco como fica se a energia cai no meio de uma escrita sem WAL."""
    origem = caminho.parent / "origem"
    origem.mkdir()
    ligado = origem / "ligado.sqlite3"
    criar_banco(ligado)
    with closing(sqlite3.connect(ligado)) as conexao:
        assert conexao.execute("PRAGMA journal_mode = DELETE").fetchone() == (
            "delete",
        )
        # Com o cache mínimo, as páginas vão para o banco antes do commit.
        conexao.execute("PRAGMA cache_size = 1")
        conexao.execute("UPDATE aluno SET nome = 'Escrita Interrompida'")
        for sufixo in ("", "-journal"):
            shutil.copyfile(auxiliar(ligado, sufixo), auxiliar(caminho, sufixo))
        conexao.rollback()
    shutil.rmtree(origem)
    assert b"Escrita Interrompida" in caminho.read_bytes()
    assert auxiliar(caminho, "-journal").stat().st_size > 0


def test_ca01_escrita_interrompida_no_journal_e_desfeita(tmp_path, caplog):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco_com_journal(caminho)

    ligar(caminho)

    assert alunos(caminho) == ALUNOS
    assert not auxiliar(caminho, "-journal").exists()
    assert arquivos_corrompidos(caminho) == []
    assert erros(caplog) == []


def test_ca04_disco_sem_espaco_ao_desfazer_o_journal_nao_renomeia(tmp_path):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco_com_journal(caminho)
    antes = caminho.read_bytes()
    journal = auxiliar(caminho, "-journal").read_bytes()

    limite, maximo = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, maximo))
    try:
        with pytest.raises((OSError, sqlite3.OperationalError)):
            ligar(caminho)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (limite, maximo))

    assert arquivos_corrompidos(caminho) == []
    assert caminho.read_bytes() == antes
    assert auxiliar(caminho, "-journal").read_bytes() == journal
    ligar(caminho)
    assert alunos(caminho) == ALUNOS


# --- CA-06: esquema estragado --------------------------------------------


@pytest.mark.parametrize(
    "estragar",
    [
        pytest.param(estragar_texto_do_esquema, id="texto_que_nao_e_utf8"),
        pytest.param(trocar_formato_do_esquema(5), id="formato_5"),
        pytest.param(trocar_formato_do_esquema(127), id="formato_127"),
        pytest.param(trocar_formato_do_esquema(255), id="formato_255"),
        pytest.param(declarar_texto_grande_demais, id="texto_grande_demais"),
    ],
)
def test_ca06_esquema_estragado_e_guardado_igual_e_a_segunda_ligada_funciona(
    tmp_path, estragar
):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco(caminho)
    estragar(caminho)
    estragado = caminho.read_bytes()

    ligar(caminho)

    assert unico_guardado(caminho).read_bytes() == estragado
    conferir_banco_novo(caminho)

    ligar(caminho)

    assert registrados(caminho) == ["FICT9002"]
    assert unico_guardado(caminho).read_bytes() == estragado


# --- Log -----------------------------------------------------------------


def test_log_ca02_ca03_erro_com_o_nome_guardado_e_sem_dado_de_aluno(tmp_path, caplog):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco_com_wal(caminho)
    estragar_paginas(caminho)
    caplog.set_level(logging.DEBUG)

    ligar(caminho)

    guardado = unico_guardado(caminho).name
    assert any(guardado in registro.getMessage() for registro in erros(caplog))
    # caplog.text inclui o rastro da exceção, se houver.
    for dado in ("FICT9", "Aluno Exemplo", "Zacarias", "Turma Exemplo"):
        assert dado not in caplog.text


def test_log_ca03_processo_de_verdade_recupera_responde_e_avisa(
    tmp_path, abrir_processo
):
    caminho = tmp_path / "terminal.sqlite3"
    criar_banco(caminho)
    estragar_paginas(caminho)
    estragado = caminho.read_bytes()
    with socket.socket() as soquete:
        soquete.bind(("127.0.0.1", 0))
        porta = soquete.getsockname()[1]

    processo, saida = abrir_processo(
        "-m",
        "refeitorio_terminal",
        TERMINAL_BANCO=str(caminho),
        TERMINAL_PORTA=str(porta),
    )

    def no_ar():
        with socket.socket() as soquete:
            soquete.settimeout(1)
            return soquete.connect_ex(("127.0.0.1", porta)) == 0

    esperar(no_ar, processo, saida)
    # http.client não usa o proxy do ambiente.
    with closing(
        http.client.HTTPConnection("127.0.0.1", porta, timeout=PRAZO)
    ) as conexao:
        conexao.request("GET", "/saude/")
        resposta = conexao.getresponse()
        corpo = json.loads(resposta.read())

    assert (resposta.status, corpo) == (200, {"situacao": "ok"})
    guardado = unico_guardado(caminho)
    assert guardado.read_bytes() == estragado
    conferir_banco_novo(caminho)
    texto = saida.read_text()
    assert guardado.name in texto
    assert "FICT9" not in texto
    assert "Aluno Exemplo" not in texto
