"""Leitura da planilha de alunos. Não toca no banco.

O arquivo vem de fora e tem dados de menores: as mensagens de erro nunca citam o
conteúdo de uma célula, nem o cabeçalho encontrado.
"""

import io
import os
import unicodedata
import warnings
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass

import openpyxl
import xlrd

TAMANHO_MAXIMO = 2 * 1024 * 1024
MAXIMO_DE_ALUNOS = 1000
MAXIMO_DA_MATRICULA = 30

# Limites do que um .xlsx pequeno pode virar depois de aberto.
TAMANHO_MAXIMO_EXPANDIDO = 10 * 1024 * 1024
MAXIMO_DE_MARCAS_XML = 500_000  # cada uma vira um objeto na memória
ULTIMA_LINHA_DO_EXCEL = 1_048_576
MAXIMO_DE_COLUNAS = 256  # o mesmo que cabe num .xls

ASSINATURA_XLS = bytes.fromhex("d0cf11e0a1b11ae1")
ASSINATURA_XLSX = b"PK\x03\x04"

ARQUIVO_INVALIDO = (
    "O arquivo não é uma planilha do Excel (.xls ou .xlsx), está corrompido ou tem senha."
)
ARQUIVO_GRANDE = "O arquivo é grande demais. O limite é de 2 MB."
CONTEUDO_GRANDE = "O conteúdo da planilha é grande demais para ser lido."

# Os avisos do openpyxl citam valores de células e iriam para o log.
warnings.filterwarnings("ignore", module=r"openpyxl\.")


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

    linhas = _linhas_preenchidas(conteudo)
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


# Células: texto limpo, None se vazia ou NAO_E_TEXTO (número, data, erro de fórmula)

NAO_E_TEXTO = object()


def _celula(celulas, posicao):
    # As linhas podem vir mais curtas que o cabeçalho.
    return celulas[posicao] if posicao < len(celulas) else None


def _limpar(texto):
    return " ".join(texto.split()) or None


def _simplificar(texto):
    decomposto = unicodedata.normalize("NFD", texto)
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return "".join(sem_acento.casefold().split())


# Leitura dos dois formatos


def _linhas_preenchidas(conteudo):
    """Gera (número da linha no Excel, células), sem as linhas vazias."""
    if conteudo.startswith(ASSINATURA_XLS):
        linhas, converter = _abrir_xls(conteudo), _converter_xls
    elif conteudo.startswith(ASSINATURA_XLSX):
        linhas, converter = _abrir_xlsx(conteudo), _converter_xlsx
    else:
        raise PlanilhaInvalida([ARQUIVO_INVALIDO])

    vazia = None
    for numero, linha in enumerate(linhas, start=1):
        # Uma linha com número absurdo faria o openpyxl gerar vazias sem fim.
        if numero > ULTIMA_LINHA_DO_EXCEL:
            raise PlanilhaInvalida([ARQUIVO_INVALIDO])
        # O openpyxl repete o mesmo objeto nas linhas que faltam no arquivo, que
        # podem ser um milhão. Basta examinar uma.
        if linha is vazia:
            continue
        celulas = [converter(celula) for celula in linha]
        if any(celula is not None for celula in celulas):
            yield numero, celulas
        else:
            vazia = linha


@contextmanager
def _falha_vira_planilha_invalida():
    """Só para chamadas às bibliotecas, que falham de muitos jeitos com arquivo ruim.

    A causa é omitida porque pode citar o conteúdo de uma célula.
    """
    try:
        yield
    except PlanilhaInvalida:
        raise
    except Exception:
        raise PlanilhaInvalida([ARQUIVO_INVALIDO]) from None


def _abrir_xls(conteudo):
    with _falha_vira_planilha_invalida(), open(os.devnull, "w") as sem_log:
        # ragged_rows: sem ele, uma célula distante enche a memória de vazias.
        livro = xlrd.open_workbook(
            file_contents=conteudo, logfile=sem_log, on_demand=True, ragged_rows=True
        )
        aba = livro.sheet_by_index(0)
        for indice in range(aba.nrows):
            yield aba.row(indice)


def _converter_xls(celula):
    if celula.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
        return None
    if celula.ctype == xlrd.XL_CELL_TEXT:
        return _limpar(celula.value)
    return NAO_E_TEXTO


def _abrir_xlsx(conteudo):
    with _falha_vira_planilha_invalida():
        # data_only: o valor da fórmula, e não o texto dela.
        livro = openpyxl.load_workbook(
            _reempacotar(conteudo), read_only=True, data_only=True, keep_links=False
        )
        aba = livro.worksheets[0]
        # A dimensão declarada no arquivo pode ser falsa e esconder linhas.
        aba.reset_dimensions()
        yield from aba.iter_rows(max_col=MAXIMO_DE_COLUNAS)


def _converter_xlsx(celula):
    if celula.value is None:
        return None
    if celula.data_type == "s":
        return _limpar(celula.value)
    return NAO_E_TEXTO


def _reempacotar(conteudo):
    """Expande o .xlsx com limite e devolve uma cópia que o openpyxl pode abrir."""
    copia = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(conteudo)) as original,
        zipfile.ZipFile(copia, "w") as pacote,
    ):
        # As imagens não são usadas.
        partes = [p for p in original.infolist() if not p.filename.startswith("xl/media/")]
        if sum(parte.file_size for parte in partes) > TAMANHO_MAXIMO_EXPANDIDO:
            raise PlanilhaInvalida([CONTEUDO_GRANDE])
        marcas = 0
        for parte in partes:
            dados = _expandir(original, parte)
            marcas += dados.count(b"<")
            if marcas > MAXIMO_DE_MARCAS_XML:
                raise PlanilhaInvalida([CONTEUDO_GRANDE])
            # O Excel não usa DOCTYPE, que permite multiplicar texto por entidades.
            # Sem os zeros, a busca vale também para UTF-16.
            if b"<!DOCTYPE" in dados.replace(b"\0", b""):
                raise PlanilhaInvalida([ARQUIVO_INVALIDO])
            pacote.writestr(parte.filename, dados)
    copia.seek(0)
    return copia


def _expandir(original, parte):
    # Os outros métodos de compressão não deixam limitar cada leitura.
    if parte.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise PlanilhaInvalida([ARQUIVO_INVALIDO])
    # Em pedaços, a leitura para no tamanho declarado, mesmo que ele seja falso.
    with original.open(parte) as origem:
        return b"".join(iter(lambda: origem.read(64 * 1024), b""))
