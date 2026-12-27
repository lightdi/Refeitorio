"""Arquivos Excel dos relatórios. Nada fica no servidor: o openpyxl apaga o temporário."""

from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font

TIPO = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def gerar(abas):
    """`abas`: (título, colunas, linhas, formato das datas). Coluna: (título, largura).

    O formato das datas é opcional.
    """
    livro = Workbook()
    livro.remove(livro.active)
    for titulo, colunas, linhas, *formato in abas:
        aba = livro.create_sheet(titulo)
        aba.freeze_panes = "A2"
        _escrever(aba, 1, [nome for nome, _ in colunas])
        for celula, (_, largura) in zip(aba[1], colunas):
            celula.font = Font(bold=True)
            aba.column_dimensions[celula.column_letter].width = largura
        for numero, valores in enumerate(linhas, start=2):
            _escrever(aba, numero, valores, *formato)
    saida = BytesIO()
    livro.save(saida)
    return saida.getvalue()


def _escrever(aba, linha, valores, formato_da_data="dd/mm/yyyy"):
    """Texto é sempre texto; número e data continuam número e data."""
    for coluna, valor in enumerate(valores, start=1):
        # O Excel não tem datas antes de 1900.
        if isinstance(valor, date) and valor.year < 1900:
            valor = valor.isoformat()
        if isinstance(valor, str):
            # O XML não aceita caracteres de controle.
            celula = aba.cell(linha, coluna, ILLEGAL_CHARACTERS_RE.sub("", valor))
            # Depois do valor: senão o que começa com `=` vira fórmula.
            celula.data_type = "s"
        else:
            celula = aba.cell(linha, coluna, valor)
            if isinstance(valor, date):
                celula.number_format = formato_da_data
