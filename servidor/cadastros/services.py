from django.db import transaction

from cadastros.models import Aluno, Curso, Refeitorio, Turma

# Dados fictícios: cursos, turmas e sobrenomes do protótipo em docs/tela-aluno/.
REFEITORIOS_FICTICIOS = ["Sede", "São Gonçalo"]
TURMAS_FICTICIAS = {
    "Informática": ["1º ano", "2º ano", "3º ano"],
    "Agropecuária": ["1º A", "1º B", "2º A", "2º B", "3º A", "3º B"],
    "Educação Física": [f"{numero}º período" for numero in range(1, 9)],
}
# Um aluno por sobrenome em cada turma: 35.
SOBRENOMES_FICTICIOS = """
    Almeida Barbosa Cavalcante Dantas Estrela Ferreira Gomes Henriques Lacerda
    Leite Lima Lopes Macedo Marques Medeiros Moreira Nascimento Nóbrega Oliveira
    Pereira Pinto Queiroga Ramalho Ribeiro Rocha Sales Santos Sarmento Silva
    Soares Sousa Teixeira Vieira Xavier Zacarias
""".split()


@transaction.atomic
def gerar_dados_ficticios():
    """Cria só o que falta: não altera nenhum cadastro que já exista."""
    for nome in REFEITORIOS_FICTICIOS:
        _obter_ou_criar(Refeitorio, nome)

    turmas = []
    for nome_curso, nomes_turmas in TURMAS_FICTICIAS.items():
        curso = _obter_ou_criar(Curso, nome_curso)
        for ordem, nome_turma in enumerate(nomes_turmas, start=1):
            turmas.append(_obter_ou_criar(Turma, nome_turma, {"ordem": ordem}, curso=curso))

    Aluno.objects.bulk_create(
        [
            aluno
            for numero_turma, turma in enumerate(turmas, start=1)
            for aluno in _alunos_ficticios(numero_turma, turma)
        ],
        ignore_conflicts=True,
    )

    return {
        "refeitorios": Refeitorio.objects.count(),
        "cursos": Curso.objects.count(),
        "turmas": Turma.objects.count(),
        "alunos": Aluno.objects.count(),
    }


def _obter_ou_criar(modelo, nome, outros_campos=None, **filtro):
    # O nome é único sem diferenciar maiúsculas de minúsculas.
    objeto, _ = modelo.objects.get_or_create(
        nome__iexact=nome, defaults={"nome": nome, **(outros_campos or {})}, **filtro
    )
    return objeto


def _alunos_ficticios(numero_turma, turma):
    """A matrícula depende só da posição, para ser a mesma em toda execução."""
    for numero, sobrenome in enumerate(SOBRENOMES_FICTICIOS, start=1):
        tratamento = "Aluno" if numero % 2 else "Aluna"
        yield Aluno(
            matricula=f"FICT{numero_turma:02}{numero:02}",
            nome=f"{tratamento} Exemplo {sobrenome}",
            turma=turma,
        )
