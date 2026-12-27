"""Spec 012, CA-11: planilha montada para gastar memória ou tempo. Dados fictícios.

Cada ataque roda num processo filho, com limite de memória e de tempo. Assim, se a
leitura não se proteger, o teste falha sem derrubar a máquina.
"""

import io
import json
import logging
import os
import signal
import struct
import subprocess
import sys
import traceback
import zipfile
from pathlib import Path

import pytest
from xlwt.CompoundDoc import XlsDoc

from .test_planilhas import (
    ESPERADO,
    conferir_mensagens,
    gerar_xls,
    gerar_xlsx,
    linhas_do_modelo,
)

SERVIDOR = Path(__file__).resolve().parents[2]
MB = 1024 * 1024

SEGUNDOS_DA_LEITURA = 20
CRESCIMENTO_MAXIMO = 100 * MB
# O contrato dá 512 MB ao processo da leitura. A folga é da medição.
MEMORIA_DO_LEITOR = 600 * MB

# Proteção da máquina: folgada para quem cumpre o contrato.
MEMORIA_DO_TESTE = 2048 * MB
SEGUNDOS_DO_TESTE = 35

SEGREDO = "zoraide"
NOME_SECRETO = "Zoraide Exemplo"


# Geração dos ataques


def xls_com_textos_sem_fim(tamanho):
    """A tabela diz ter 2 bilhões de textos, e um deles aponta de volta para si."""
    texto = "A" * tamanho
    conteudo = bytearray(
        gerar_xls([["Matricula", "Nome"], ["000001", NOME_SECRETO], ["000002", texto]])
    )
    # Antes do texto vêm o comprimento (2 bytes) e as opções (1 byte).
    inicio = conteudo.index(texto.encode())
    struct.pack_into("<H", conteudo, inicio - 3, len(texto) - 4)
    # Traz um bloco extra, cujo tamanho fica negativo e faz a leitura voltar.
    conteudo[inicio - 1] |= 4
    struct.pack_into("<i", conteudo, inicio, -(7 + len(texto) - 4))
    # Os 6 textos da planilha: total e quantidade de diferentes.
    contagem = conteudo.index(struct.pack("<ii", 6, 6))
    struct.pack_into("<i", conteudo, contagem + 4, 0x7FFFFFFF)
    return bytes(conteudo)


def registro(tipo, dados=b""):
    return struct.pack("<HH", tipo, len(dados)) + dados


def xls_com_nomes_que_dobram():
    """Cada nome definido é o anterior juntado com ele mesmo: 255 x 2^39 letras."""

    def inicio_de_parte(tipo):
        return registro(0x809, struct.pack("<HHHHII", 0x600, tipo, 0xDBB, 0x7CC, 0, 6))

    def nome(numero, formula):
        rotulo = b"n%03d" % numero
        campos = (0, 0, len(rotulo), len(formula), 0, 0, 0, 0, 0, 0)
        cabecalho = struct.pack("<HBBHHHBBBB", *campos)
        return registro(0x18, cabecalho + b"\0" + rotulo + formula)

    def referencia(numero):
        # Os nomes são contados a partir de 1.
        return b"\x23" + struct.pack("<HH", numero, 0)

    nomes = nome(0, b"\x17\xff\x00" + b"A" * 255)
    for numero in range(1, 40):
        nomes += nome(numero, referencia(numero) * 2 + b"\x08")

    def globais(posicao_da_aba):
        aba = struct.pack("<IBBBB", posicao_da_aba, 0, 0, 1, 0) + b"a"
        codificacao = registro(0x42, struct.pack("<H", 1200))
        return inicio_de_parte(5) + codificacao + registro(0x85, aba) + nomes + registro(10)

    fluxo = globais(len(globais(0))) + inicio_de_parte(0x10)
    for i, linha in enumerate([["Matricula", "Nome"], ["000001", NOME_SECRETO]]):
        for j, valor in enumerate(linha):
            celula = struct.pack("<HHHHB", i, j, 0, len(valor), 0) + valor.encode()
            fluxo += registro(0x204, celula)
    fluxo += registro(10)

    saida = io.BytesIO()
    XlsDoc().save(saida, fluxo.ljust(5000, b"\0"))
    return saida.getvalue()


def xls_com_setores_em_ciclo():
    """O setor 0 do fluxo pequeno aponta para o 1, que aponta para o 0."""

    def entrada(nome, tipo, setor, tamanho, filho=-1):
        rotulo = nome.encode("utf-16le")
        campos = struct.pack("<HBBiii", len(rotulo) + 2, tipo, 1, -1, -1, filho)
        final = struct.pack("<iii", setor, tamanho, 0)
        return rotulo.ljust(64, b"\0") + campos + b"\0" * 36 + final

    cabecalho = bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 16
    cabecalho += struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 10
    cabecalho += struct.pack("<8i", 1, 1, 0, 4096, 2, 1, -2, 0)
    cabecalho += struct.pack("<109i", 0, *[-1] * 108)
    setores = struct.pack("<128i", -3, -2, -2, -2, *[-1] * 124)
    diretorio = entrada("Root Entry", 5, 3, 512, filho=1)
    diretorio += entrada("Workbook", 2, 0, 100) + entrada("", 0, 0, 0) * 2
    setores_pequenos = struct.pack("<128i", 1, 0, *[-1] * 126)
    conteudo = NOME_SECRETO.encode().ljust(512, b"\0")
    return cabecalho + setores + diretorio + setores_pequenos + conteudo


def trocar_na_aba(conteudo, antigo, novo):
    """Devolve o .xlsx com um trecho do XML da primeira aba trocado."""
    saida = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(conteudo)) as original,
        zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as copia,
    ):
        for nome in original.namelist():
            dados = original.read(nome)
            if nome == "xl/worksheets/sheet1.xml":
                assert antigo in dados
                dados = dados.replace(antigo, novo)
            copia.writestr(nome, dados)
    return saida.getvalue()


def xlsx_com_linhas_vazias():
    vazias = b"".join(b'<row r="%d"/>' % n for n in range(3, 480_000))
    return trocar_na_aba(
        gerar_xlsx([["Matricula", "Nome"], ["000001", NOME_SECRETO]]),
        b"</sheetData>",
        vazias + b"</sheetData>",
    )


# Execução no processo filho

# Lê o arquivo do ataque, depois uma planilha boa de cada formato, e grava o que viu.
# VmHWM é o pico de memória só deste processo.
FILHO = """
import json, logging, resource, sys, time
pasta, limite = sys.argv[1], int(sys.argv[2])
FOLGA = 512 * 1024 * 1024
resource.setrlimit(resource.RLIMIT_AS, (limite, limite + FOLGA))
import django
django.setup()
from cadastros.planilhas import PlanilhaInvalida, ler_planilha

registros = []
class Guardar(logging.Handler):
    def emit(self, registro):
        registros.append(self.format(registro))
logging.getLogger().addHandler(Guardar())
logging.getLogger().setLevel(logging.DEBUG)

def pico():
    with open("/proc/self/status") as situacao:
        return next(int(l.split()[1]) * 1024 for l in situacao if l.startswith("VmHWM"))

def ler(nome):
    with open(f"{pasta}/{nome}", "rb") as arquivo:
        try:
            planilha = ler_planilha(arquivo, "google_classroom")
        except PlanilhaInvalida as erro:
            return {"erros": erro.erros}
        except BaseException as erro:
            return {"outro_erro": type(erro).__name__}
    return {"linhas": [[a.linha, a.matricula, a.nome] for a in planilha.linhas]}

antes, inicio = pico(), time.monotonic()
visto = {"ataque": ler("ataque")}
visto["segundos"] = time.monotonic() - inicio
# Se o ataque encheu este processo, sobra memória para contar o que houve.
resource.setrlimit(resource.RLIMIT_AS, (limite + FOLGA, limite + FOLGA))
visto["crescimento"] = pico() - antes
visto["leitor"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024
visto["log"] = list(registros)
visto["boas"] = [ler("boa.xls"), ler("boa.xlsx")]
with open(f"{pasta}/visto.json", "w") as saida:
    json.dump(visto, saida)
"""


def atacar(pasta, conteudo):
    (pasta / "ataque").write_bytes(conteudo)
    (pasta / "boa.xls").write_bytes(gerar_xls(linhas_do_modelo()))
    (pasta / "boa.xlsx").write_bytes(gerar_xlsx(linhas_do_modelo()))
    with (pasta / "saida.txt").open("wb") as saida:
        filho = subprocess.Popen(
            [sys.executable, "-c", FILHO, str(pasta), str(MEMORIA_DO_TESTE)],
            cwd=SERVIDOR,
            env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings_teste"},
            stdin=subprocess.DEVNULL,
            stdout=saida,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            codigo = filho.wait(timeout=SEGUNDOS_DO_TESTE)
        except subprocess.TimeoutExpired:
            codigo = "tempo esgotado"
        finally:
            # O grupo todo, para não sobrar o processo da leitura.
            try:
                os.killpg(filho.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            filho.wait()
    texto = (pasta / "saida.txt").read_text(errors="replace")
    assert codigo == 0, f"o processo não sobreviveu ({codigo}): {texto[-1500:]}"
    return {**json.loads((pasta / "visto.json").read_text()), "saida": texto}


ATAQUES_XLS = {
    # Com texto longo, acaba a memória. Com o vazio, que quase não gasta, o tempo.
    "textos_sem_fim": lambda: xls_com_textos_sem_fim(4000),
    "textos_vazios_sem_fim": lambda: xls_com_textos_sem_fim(4),
    "nomes_que_dobram": xls_com_nomes_que_dobram,
    "setores_em_ciclo": xls_com_setores_em_ciclo,
}


@pytest.fixture(scope="module", params=ATAQUES_XLS)
def visto(request, tmp_path_factory):
    """O que aconteceu em cada ataque. Roda uma vez só por ataque."""
    conteudo = ATAQUES_XLS[request.param]()
    assert len(conteudo) < 100 * 1024, "o ataque deve ser um arquivo pequeno"
    return atacar(tmp_path_factory.mktemp(request.param), conteudo)


def test_ca11_ataque_e_recusado_a_tempo(visto):
    assert visto["ataque"].get("erros"), visto["ataque"]
    assert visto["segundos"] < SEGUNDOS_DA_LEITURA


def test_ca11_ataque_nao_faz_o_processo_principal_crescer(visto):
    assert visto["crescimento"] < CRESCIMENTO_MAXIMO


def test_ca11_processo_da_leitura_respeita_o_limite_de_memoria(visto):
    # Zero se o processo da leitura não for filho direto. Então vale só o teste acima.
    assert visto["leitor"] < MEMORIA_DO_LEITOR


def test_ca11_depois_do_ataque_uma_planilha_boa_ainda_e_lida(visto):
    esperado = {"linhas": [list(aluno) for aluno in ESPERADO]}
    assert visto["boas"] == [esperado, esperado]


def test_ca11_log_registra_a_falha_sem_conteudo_de_celula(visto):
    assert visto["log"], "a falha não foi para o log"
    # `saida` pega também o que o processo da leitura escrever direto na tela.
    tudo = "\n".join([*visto["log"], visto["saida"], *visto["ataque"].get("erros", [])])
    assert SEGREDO not in tudo.casefold()
    assert "A" * 20 not in tudo


def test_ca11_xlsx_com_linhas_vazias_demais_nao_prende_o_servidor(tmp_path):
    visto = atacar(tmp_path, xlsx_com_linhas_vazias())

    # Ler ou recusar, tanto faz: o contrato só limita o tempo e a memória.
    assert visto["ataque"].get("erros") or visto["ataque"] == {
        "linhas": [[2, "000001", NOME_SECRETO]]
    }
    assert visto["segundos"] < SEGUNDOS_DA_LEITURA
    assert visto["crescimento"] < CRESCIMENTO_MAXIMO
    assert SEGREDO not in "\n".join([*visto["log"], visto["saida"]]).casefold()


# O erro da biblioteca cita o valor da célula


def excecoes_ligadas(erro):
    """O erro e tudo o que se alcança dele por __cause__ e __context__."""
    pendentes, vistas = [erro], []
    while pendentes:
        atual = pendentes.pop()
        if atual is not None and atual not in vistas:
            vistas.append(atual)
            pendentes += [atual.__cause__, atual.__context__]
    return vistas


def test_ca11_valor_de_celula_numerica_invalida_nao_aparece_no_erro(caplog):
    from cadastros.planilhas import PlanilhaInvalida, ler_planilha

    conteudo = trocar_na_aba(
        gerar_xlsx([["Matricula", "Nome"], ["000001", 5]]),
        b"<v>5</v>",
        b"<v>zoraide@x</v>",
    )

    with caplog.at_level(logging.DEBUG), pytest.raises(PlanilhaInvalida) as captura:
        ler_planilha(io.BytesIO(conteudo), "google_classroom")

    conferir_mensagens(captura.value)
    for erro in excecoes_ligadas(captura.value):
        assert SEGREDO not in f"{erro} {erro!r} {vars(erro)}"
    assert SEGREDO not in "".join(traceback.format_exception(captura.value))
    assert SEGREDO not in caplog.text
