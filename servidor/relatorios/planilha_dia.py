"""O Excel de quem comeu no dia."""

from relatorios import planilha

# Título e largura de cada coluna.
COLUNAS = (
    ("Nome", 40),
    ("Matrícula", 18),
    ("Curso", 30),
    ("Turma", 14),
    ("Refeitório", 18),
    ("Hora", 8),
)


def gerar(alunos):
    linhas = [
        [
            aluno.nome,
            aluno.matricula,
            aluno.curso,
            aluno.turma,
            aluno.refeitorio,
            f"{aluno.hora:%H:%M}",
        ]
        for aluno in alunos
    ]
    return planilha.gerar([("Quem comeu", COLUNAS, linhas)])
