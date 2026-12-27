"""O Excel de quem comeu no dia. Nasce e morre em memória, sem passar pelo disco."""

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.drawing.spreadsheet_drawing import SpreadsheetDrawing
from openpyxl.styles import Font
from openpyxl.worksheet._writer import WorksheetWriter
from openpyxl.writer.excel import ExcelWriter

TIPO = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Título e largura de cada coluna.
COLUNAS = (
    ("Nome", 40),
    ("Matrícula", 18),
    ("Curso", 30),
    ("Turma", 14),
    ("Refeitório", 18),
    ("Hora", 8),
)


class _EscritorEmMemoria(ExcelWriter):
    """O do openpyxl monta cada aba num arquivo temporário; este, num `BytesIO`."""

    def write_worksheet(self, ws):
        ws._drawing = SpreadsheetDrawing()
        escritor = WorksheetWriter(ws, out=BytesIO())
        escritor.write()
        ws._rels = escritor._rels
        self._archive.writestr(ws.path[1:], escritor.out.getvalue())
        self.manifest.append(ws)


def gerar(alunos):
    livro = Workbook()
    aba = livro.active
    aba.title = "Quem comeu"
    aba.freeze_panes = "A2"
    _escrever(aba, 1, [titulo for titulo, _ in COLUNAS])
    for celula, (_, largura) in zip(aba[1], COLUNAS):
        celula.font = Font(bold=True)
        aba.column_dimensions[celula.column_letter].width = largura
    for linha, aluno in enumerate(alunos, start=2):
        _escrever(
            aba,
            linha,
            [
                aluno.nome,
                aluno.matricula,
                aluno.curso,
                aluno.turma,
                aluno.refeitorio,
                f"{aluno.hora:%H:%M}",
            ],
        )
    saida = BytesIO()
    _EscritorEmMemoria(livro, ZipFile(saida, "w", ZIP_DEFLATED)).save()
    return saida.getvalue()


def _escrever(aba, linha, valores):
    for coluna, valor in enumerate(valores, start=1):
        # O XML não aceita caracteres de controle.
        celula = aba.cell(linha, coluna, ILLEGAL_CHARACTERS_RE.sub("", valor))
        # Depois do valor: senão o que começa com `=` vira fórmula.
        celula.data_type = "s"
