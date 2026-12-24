"""Leitura da planilha de alunos. Não toca no banco.

O arquivo vem de fora e tem dados de menores: as mensagens de erro nunca citam o
conteúdo de uma célula, nem o cabeçalho encontrado.

As bibliotecas do Excel gastam memória e tempo sem fim com um arquivo montado para
isso. Por isso só abrem o arquivo num processo separado e limitado, que é este mesmo
módulo executado como programa. Ele não carrega o Django: não importe nada do projeto
aqui.
"""

import io
import json
import logging
import os
import subprocess
import sys
import traceback
import unicodedata
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import islice

TAMANHO_MAXIMO = 2 * 1024 * 1024
MAXIMO_DE_ALUNOS = 1000
MAXIMO_DA_MATRICULA = 30

# Limites do processo que abre o arquivo.
MEMORIA_DO_LEITOR = 512 * 1024 * 1024
SEGUNDOS_DO_LEITOR = 10
RESPOSTA_MAXIMA = 5 * 1024 * 1024

TAMANHO_MAXIMO_EXPANDIDO = 10 * 1024 * 1024
MAXIMO_DE_COLUNAS = 256  # no .xlsx, o mesmo que cabe num .xls

ASSINATURA_XLS = bytes.fromhex("d0cf11e0a1b11ae1")
ASSINATURA_XLSX = b"PK\x03\x04"

ARQUIVO_INVALIDO = (
    "O arquivo não é uma planilha do Excel (.xls ou .xlsx), está corrompido ou tem senha."
)
ARQUIVO_GRANDE = "O arquivo é grande demais. O limite é de 2 MB."
CONTEUDO_GRANDE = "O conteúdo da planilha é grande demais para ser lido."
DEFEITO_NOSSO = "Não foi possível ler a planilha por uma falha do sistema."

# Tipos de falha que o leitor não recebe de uma biblioteca.
CONTEUDO_DEMAIS = "conteúdo grande demais"
TEMPO_ESGOTADO = "tempo esgotado"

logger = logging.getLogger(__name__)


class PlanilhaInvalida(Exception):
    """A planilha foi recusada. `erros` traz as mensagens para a tela."""

    def __init__(self, erros):
        super().__init__(" ".join(erros))
        self.erros = erros


@dataclass(frozen=True)
class ModeloPlanilha:
    """Os cabeçalhos a procurar. Não importam acento, maiúsculas nem espaços."""

    nome: str
    coluna_matricula: str
    coluna_nome: str


MODELOS = {
    "google_classroom": ModeloPlanilha(
        nome="Relatório de e-mails (Google Classroom)",
        coluna_matricula="Matricula",
        coluna_nome="Nome",
    ),
}


@dataclass(frozen=True)
class LinhaAluno:
    linha: int
    matricula: str
    nome: str


@dataclass(frozen=True)
class PlanilhaLida:
    linhas: list[LinhaAluno]
    turma: str | None = None


def ler_planilha(arquivo, modelo):
    """Lê a primeira aba e devolve só matrícula e nome, ou levanta PlanilhaInvalida."""
    if modelo not in MODELOS:
        raise ValueError("Modelo de planilha desconhecido.")
    modelo = MODELOS[modelo]

    conteudo = arquivo.read(TAMANHO_MAXIMO + 1)
    if len(conteudo) > TAMANHO_MAXIMO:
        raise PlanilhaInvalida([ARQUIVO_GRANDE])

    if not conteudo.startswith((ASSINATURA_XLS, ASSINATURA_XLSX)):
        raise PlanilhaInvalida([ARQUIVO_INVALIDO])

    linhas = iter(_ler_em_outro_processo(conteudo))
    numero, cabecalho = next(linhas, (1, []))
    if numero != 1:
        cabecalho = []
    posicoes = _achar_colunas(cabecalho, [modelo.coluna_matricula, modelo.coluna_nome])
    return PlanilhaLida(linhas=_ler_alunos(linhas, *posicoes))


# Regras da planilha


def _achar_colunas(cabecalho, colunas):
    encontrados = [_simplificar(c) if isinstance(c, str) else None for c in cabecalho]
    posicoes, erros = [], []
    for coluna in colunas:
        procurado = _simplificar(coluna)
        quantidade = encontrados.count(procurado)
        if quantidade == 1:
            posicoes.append(encontrados.index(procurado))
        elif quantidade == 0:
            erros.append(f'Falta a coluna "{coluna}" na linha 1.')
        else:
            erros.append(f'A coluna "{coluna}" aparece mais de uma vez na linha 1.')
    if erros:
        raise PlanilhaInvalida(erros)
    return posicoes


def _ler_alunos(linhas, posicao_matricula, posicao_nome):
    alunos, erros = [], []
    linha_da_matricula = {}
    for quantidade, (numero, celulas) in enumerate(linhas, start=1):
        if quantidade > MAXIMO_DE_ALUNOS:
            raise PlanilhaInvalida(["A planilha tem mais de 1.000 linhas de alunos."])

        matricula = _celula(celulas, posicao_matricula)
        nome = _celula(celulas, posicao_nome)
        problemas = [_problema_da_matricula(matricula), _problema_do_nome(nome)]
        if problemas[0] is None:
            primeira = linha_da_matricula.setdefault(matricula, numero)
            if primeira != numero:
                problemas[0] = f"matrícula repetida, já está na linha {primeira}"

        problemas = [problema for problema in problemas if problema]
        erros += [f"Linha {numero}: {problema}." for problema in problemas]
        if not problemas:
            alunos.append(LinhaAluno(numero, matricula, nome))

    if erros:
        raise PlanilhaInvalida(erros)
    if not alunos:
        raise PlanilhaInvalida(["A planilha não tem nenhum aluno."])
    return alunos


def _problema_da_matricula(matricula):
    if matricula is None:
        return "matrícula vazia"
    if matricula is NAO_E_TEXTO:
        return "matrícula em célula que não é de texto, pode ter perdido zeros"
    if not matricula.isprintable():
        return "matrícula com caractere invisível"
    if " " in matricula:
        return "matrícula com espaço no meio"
    if len(matricula) > MAXIMO_DA_MATRICULA:
        return f"matrícula com mais de {MAXIMO_DA_MATRICULA} caracteres"
    return None


def _problema_do_nome(nome):
    if nome is None:
        return "nome vazio"
    if nome is NAO_E_TEXTO:
        return "nome em célula que não é de texto"
    if not nome.isprintable():
        return "nome com caractere invisível"
    return None


# Células: texto limpo, None se vazia ou NAO_E_TEXTO (número, data, erro de fórmula).
# O valor passa por JSON entre os dois processos.

NAO_E_TEXTO = False


def _celula(celulas, posicao):
    # As linhas podem vir mais curtas que o cabeçalho.
    return celulas[posicao] if posicao < len(celulas) else None


def _limpar(texto):
    return " ".join(texto.split()) or None


def _simplificar(texto):
    decomposto = unicodedata.normalize("NFD", texto)
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return "".join(sem_acento.casefold().split())


# Processo principal: pede a leitura e confere a resposta


def _ler_em_outro_processo(conteudo):
    """Devolve as linhas preenchidas: [número da linha no Excel, células]."""
    resposta = _executar_leitor(conteudo)
    if "linhas" in resposta:
        return resposta["linhas"]
    if "defeito" in resposta:
        logger.error("Defeito no leitor de planilhas: %s", resposta["defeito"])
        raise PlanilhaInvalida([DEFEITO_NOSSO])

    falha = resposta["falha"]
    logger.warning("Planilha recusada na leitura: %s", falha)
    if falha in (CONTEUDO_DEMAIS, TEMPO_ESGOTADO, MemoryError.__name__):
        raise PlanilhaInvalida([CONTEUDO_GRANDE])
    raise PlanilhaInvalida([ARQUIVO_INVALIDO])


def _executar_leitor(conteudo):
    # Arquivos só em memória: nada do aluno vai para o disco.
    with (
        open(os.memfd_create("planilha"), "w+b") as entrada,
        open(os.memfd_create("resposta"), "w+b") as saida,
    ):
        entrada.write(conteudo)
        entrada.seek(0)
        try:
            # Se o tempo acabar, `run` mata e recolhe o processo. O ambiente vai vazio
            # porque o nosso tem a chave secreta e a senha do banco.
            processo = subprocess.run(
                [sys.executable, "-I", __file__],
                stdin=entrada,
                stdout=saida,
                stderr=subprocess.DEVNULL,
                env={},
                cwd="/",
                timeout=SEGUNDOS_DO_LEITOR,
            )
        except subprocess.TimeoutExpired:
            return {"falha": TEMPO_ESGOTADO}
        if processo.returncode < 0:
            return {"falha": f"processo encerrado pelo sinal {-processo.returncode}"}
        if processo.returncode > 0:
            return {"defeito": f"processo terminou com o código {processo.returncode}"}

        saida.seek(0)
        resposta = saida.read(RESPOSTA_MAXIMA + 1)
    if len(resposta) > RESPOSTA_MAXIMA:
        return {"falha": CONTEUDO_DEMAIS}
    return json.loads(resposta)


# Processo separado: só daqui para baixo se abre o arquivo


class _FalhaNaLeitura(Exception):
    """O arquivo não pôde ser lido. Leva só o tipo da falha, sem conteúdo."""


@contextmanager
def _falha_da_biblioteca():
    """Só para chamadas às bibliotecas, que falham de muitos jeitos com arquivo ruim.

    Erro fora daqui é defeito nosso, e vai para o log como tal.
    """
    try:
        yield
    except Exception as erro:
        raise _FalhaNaLeitura(type(erro).__name__) from None


def _principal():
    _limitar_processo()
    saida = sys.stdout.buffer
    # O que uma biblioteca escrever na tela não se mistura com a resposta.
    sys.stdout = sys.stderr
    saida.write(_montar_resposta(sys.stdin.buffer.read()))
    saida.flush()


def _limitar_processo():
    import resource

    for recurso, limite in [
        (resource.RLIMIT_AS, MEMORIA_DO_LEITOR),
        (resource.RLIMIT_FSIZE, RESPOSTA_MAXIMA),
        # Se o processo principal morrer, ninguém mais mata este. Um segundo a mais
        # para o tempo esgotado aparecer no log com o nome certo.
        (resource.RLIMIT_CPU, SEGUNDOS_DO_LEITOR + 1),
        # Sem despejo de memória no disco, que teria dados de alunos.
        (resource.RLIMIT_CORE, 0),
    ]:
        resource.setrlimit(recurso, (limite, limite))


def _montar_resposta(conteudo):
    try:
        # O cabeçalho, os alunos e mais uma, para o limite de linhas ser percebido.
        linhas = list(islice(_linhas_preenchidas(conteudo), MAXIMO_DE_ALUNOS + 2))
        resposta = json.dumps({"linhas": linhas}).encode()
        if len(resposta) <= RESPOSTA_MAXIMA:
            return resposta
        erro = {"falha": CONTEUDO_DEMAIS}
    except _FalhaNaLeitura as falha:
        erro = {"falha": str(falha)}
    except MemoryError:
        erro = {"falha": MemoryError.__name__}
    except Exception as defeito:
        # Sem a mensagem, que pode citar uma célula.
        local = traceback.extract_tb(defeito.__traceback__)[-1]
        arquivo = os.path.basename(local.filename)
        erro = {"defeito": f"{type(defeito).__name__} em {arquivo}:{local.lineno}"}
    return json.dumps(erro).encode()


def _linhas_preenchidas(conteudo):
    if conteudo.startswith(ASSINATURA_XLS):
        linhas = _linhas_xls(conteudo)
    else:
        linhas = _linhas_xlsx(conteudo)
    for numero, celulas in enumerate(linhas, start=1):
        # `count` porque as linhas vazias podem ser um milhão.
        if celulas.count(None) < len(celulas):
            yield numero, celulas


def _linhas_xls(conteudo):
    import xlrd

    def converter(celula):
        if celula.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
            return None
        if celula.ctype == xlrd.XL_CELL_TEXT:
            return _limpar(celula.value)
        return NAO_E_TEXTO

    with _falha_da_biblioteca():
        # ragged_rows: sem ele, uma célula distante enche a memória de vazias.
        livro = xlrd.open_workbook(
            file_contents=conteudo, logfile=sys.stderr, on_demand=True, ragged_rows=True
        )
        aba = livro.sheet_by_index(0)
    for indice in range(aba.nrows):
        yield [converter(celula) for celula in aba.row(indice)]


def _linhas_xlsx(conteudo):
    import openpyxl

    def converter(celula):
        if celula.value is None:
            return None
        if celula.data_type == "s":
            return _limpar(celula.value)
        return NAO_E_TEXTO

    _conferir_pacote(conteudo)
    with _falha_da_biblioteca():
        # data_only: o valor da fórmula, e não o texto dela.
        livro = openpyxl.load_workbook(
            io.BytesIO(conteudo), read_only=True, data_only=True, keep_links=False
        )
        aba = livro.worksheets[0]
        # A dimensão declarada no arquivo pode ser falsa e esconder linhas.
        aba.reset_dimensions()
        linhas = aba.iter_rows(max_col=MAXIMO_DE_COLUNAS)

    anterior, celulas = None, []
    while True:
        with _falha_da_biblioteca():
            linha = next(linhas, None)
        if linha is None:
            return
        # O openpyxl repete o mesmo objeto nas linhas que faltam no arquivo, que
        # podem ser um milhão. Basta converter uma.
        if linha is not anterior:
            anterior, celulas = linha, [converter(celula) for celula in linha]
        yield celulas


def _conferir_pacote(conteudo):
    """Recusa o .xlsx que se expande demais, no zip ou por entidades do XML."""
    with _falha_da_biblioteca():
        pacote = zipfile.ZipFile(io.BytesIO(conteudo))
    # As imagens não são lidas, e um SVG pode ter DOCTYPE.
    partes = [p for p in pacote.infolist() if not p.filename.startswith("xl/media/")]
    if sum(parte.file_size for parte in partes) > TAMANHO_MAXIMO_EXPANDIDO:
        raise _FalhaNaLeitura(CONTEUDO_DEMAIS)
    for parte in partes:
        with _falha_da_biblioteca():
            dados = pacote.read(parte)
        # O Excel não usa DOCTYPE. Sem os zeros, a busca vale também para UTF-16.
        if b"<!DOCTYPE" in dados.replace(b"\0", b""):
            raise _FalhaNaLeitura("DOCTYPE no XML")


if __name__ == "__main__":
    _principal()
