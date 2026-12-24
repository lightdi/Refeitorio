from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Count, Prefetch, Q
from psycopg.errors import DeadlockDetected, UniqueViolation

from cadastros.excecoes import RegraDeCadastro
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


def limpar_nome(texto):
    """Tira os espaços das pontas e junta os repetidos no meio."""
    return " ".join(texto.split())


def cursos_com_turmas():
    """Cada curso traz `turmas`, na ordem definida. `alunos_ativos` vem nos dois."""
    turmas = Turma.objects.annotate(
        alunos_ativos=Count("aluno", filter=Q(aluno__ativo=True))
    ).order_by("ordem", "nome")
    return (
        Curso.objects.annotate(
            alunos_ativos=Count("turma__aluno", filter=Q(turma__aluno__ativo=True))
        )
        .order_by("nome")
        .prefetch_related(Prefetch("turma_set", queryset=turmas, to_attr="turmas"))
    )


# Os três `salvar_` leem o objeto de novo, com a linha travada, e gravam essa cópia:
# numa recusa, o objeto de quem chamou fica como estava.


@transaction.atomic
def salvar_refeitorio(objeto=None, *, nome, ativo):
    refeitorio = _travar(objeto) if objeto else Refeitorio()
    refeitorio.ativo = ativo
    return _gravar(refeitorio, nome, "Já existe um refeitório com esse nome.")


@transaction.atomic
def salvar_curso(objeto=None, *, nome, ativo):
    curso = _travar(objeto) if objeto else Curso()
    if objeto and curso.ativo and not ativo:
        # `salvar_turma` trava o curso: nenhuma turma fica ativa depois da contagem.
        restam = curso.turma_set.filter(ativa=True).count()
        if restam:
            turmas = "1 turma ativa" if restam == 1 else f"{restam} turmas ativas"
            raise RegraDeCadastro(
                f"O curso ainda tem {turmas} e não pode ser inativado."
            )
    curso.ativo = ativo
    return _gravar(curso, nome, "Já existe um curso com esse nome.")


@transaction.atomic
def salvar_turma(objeto=None, *, curso, nome, ordem, ativa):
    # Sempre o curso antes da turma, para dois salvamentos não se travarem.
    curso = _travar(curso)
    turma = _travar(objeto) if objeto else Turma()
    if ativa and not curso.ativo:
        raise RegraDeCadastro(
            "O curso está inativo. Reative o curso ou deixe a turma inativa."
        )
    if objeto and turma.ativa and not ativa:
        restam = turma.aluno_set.filter(ativo=True).count()
        if restam:
            alunos = "1 aluno ativo" if restam == 1 else f"{restam} alunos ativos"
            raise RegraDeCadastro(
                f"A turma ainda tem {alunos} e não pode ser inativada."
            )
    turma.curso = curso
    turma.ordem = ordem
    turma.ativa = ativa
    return _gravar(turma, nome, "Já existe uma turma com esse nome neste curso.")


def _travar(objeto):
    # `no_key`: a chave estrangeira de outra gravação só é conferida no commit dela, e
    # a trava comum a faria esperar por esta, que pode estar esperando por ela.
    return type(objeto).objects.select_for_update(no_key=True).get(pk=objeto.pk)


def _gravar(objeto, nome, mensagem_repetido):
    objeto.nome = limpar_nome(nome)
    if not objeto.nome:
        raise RegraDeCadastro("Informe o nome.")
    limite = objeto._meta.get_field("nome").max_length
    if len(objeto.nome) > limite:
        raise RegraDeCadastro(f"O nome pode ter no máximo {limite} caracteres.")
    try:
        with transaction.atomic():
            objeto.save()
    except (IntegrityError, OperationalError) as erro:
        # Quem decide é o banco: consultar antes não pega dois salvamentos ao mesmo tempo.
        # O impasse acontece quando duas pessoas trocam nomes entre si.
        if isinstance(erro.__cause__, (UniqueViolation, DeadlockDetected)):
            raise RegraDeCadastro(mensagem_repetido) from erro
        raise
    return objeto
