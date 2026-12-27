import hashlib
import json
import random
import unicodedata
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta

from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Count, Prefetch, Q, Value
from django.db.models.functions import Lower
from django.utils import timezone
from psycopg.errors import DeadlockDetected, UniqueViolation

from cadastros.excecoes import RegraDeCadastro
from cadastros.models import Aluno, Curso, Importacao, Refeitorio, Turma
from cadastros.planilhas import MAXIMO_DA_MATRICULA, PlanilhaInvalida
from refeicoes.models import Refeicao, Registro, Terminal, Tipo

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
DIAS_DE_ALMOCOS_FICTICIOS = 30
# Parte dos dias em que cada aluno almoça. Alguns quase nunca, para o relatório deles.
FREQUENCIAS_FICTICIAS = [0.0, 0.1, 0.4, 0.5, 0.6, 0.7, 0.8]


@transaction.atomic
def gerar_dados_ficticios():
    """Cria só o que falta: não altera nenhum cadastro que já exista."""
    refeitorios = [_obter_ou_criar(Refeitorio, nome) for nome in REFEITORIOS_FICTICIOS]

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
    _criar_almocos_ficticios(refeitorios)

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


def _criar_almocos_ficticios(refeitorios):
    """Almoços dos últimos dias úteis, só nos dias que não têm registro nenhum."""
    dias = []
    dia = timezone.localdate()
    while len(dias) < DIAS_DE_ALMOCOS_FICTICIOS:
        dia -= timedelta(days=1)
        if dia.weekday() < 5:
            dias.append(dia)
    ocupados = set(
        Registro.objects.filter(data__in=dias).values_list("data", flat=True).distinct()
    )
    livres = [dia for dia in reversed(dias) if dia not in ocupados]
    if not livres:
        return

    # Sem token e inativos: só existem para os registros terem de onde vir.
    terminais = [
        _obter_ou_criar(
            Terminal,
            f"Terminal fictício {refeitorio.nome}",
            {"refeitorio": refeitorio, "ativo": False},
        )
        for refeitorio in refeitorios
    ]
    alunos = list(
        Aluno.objects.filter(matricula__startswith="FICT", ativo=True)
        .order_by("matricula")
        .values_list("matricula", "turma")
    )
    registros = []
    for dia in livres:
        sorteio = random.Random(dia.toordinal())
        for posicao, (matricula, turma) in enumerate(alunos):
            frequencia = FREQUENCIAS_FICTICIAS[posicao % len(FREQUENCIAS_FICTICIAS)]
            if sorteio.random() >= frequencia:
                continue
            # Cada turma come sempre no mesmo refeitório.
            terminal = terminais[turma % len(terminais)]
            hora = timezone.make_aware(datetime.combine(dia, time(11))) + timedelta(
                seconds=sorteio.randrange(2 * 60 * 60)
            )
            registros.append(
                Registro(
                    id=uuid.uuid4(),
                    aluno_id=matricula,
                    turma_id=turma,
                    refeitorio_id=terminal.refeitorio_id,
                    terminal=terminal,
                    data=dia,
                    refeicao=Refeicao.ALMOCO,
                    tipo=Tipo.PRESENCA,
                    vai_comer=True,
                    registrado_em=hora,
                )
            )
    Registro.objects.bulk_create(registros, batch_size=1000)


def limpar_nome(texto):
    """Tira os espaços das pontas, junta os repetidos no meio e cada acento à sua letra."""
    # NFC, e não NFKC, que trocaria "1º" por "1o".
    return " ".join(unicodedata.normalize("NFC", texto).split())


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
    refeitorio = travar(objeto) if objeto else Refeitorio()
    refeitorio.ativo = ativo
    return gravar(refeitorio, nome, "Já existe um refeitório com esse nome.")


@transaction.atomic
def salvar_curso(objeto=None, *, nome, ativo):
    curso = travar(objeto) if objeto else Curso()
    if objeto and curso.ativo and not ativo:
        # `salvar_turma` trava o curso: nenhuma turma fica ativa depois da contagem.
        restam = curso.turma_set.filter(ativa=True).count()
        if restam:
            turmas = "1 turma ativa" if restam == 1 else f"{restam} turmas ativas"
            raise RegraDeCadastro(
                f"O curso ainda tem {turmas} e não pode ser inativado."
            )
    curso.ativo = ativo
    return gravar(curso, nome, "Já existe um curso com esse nome.")


@transaction.atomic
def salvar_turma(objeto=None, *, curso, nome, ordem, ativa):
    # Sempre o curso antes da turma, para dois salvamentos não se travarem.
    curso = travar(curso)
    turma = travar(objeto) if objeto else Turma()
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
    return gravar(turma, nome, "Já existe uma turma com esse nome neste curso.")


def travar(objeto):
    # `no_key`: a chave estrangeira de outra gravação só é conferida no commit dela, e
    # a trava comum a faria esperar por esta, que pode estar esperando por ela.
    return type(objeto).objects.select_for_update(no_key=True).get(pk=objeto.pk)


def _validar_nome(modelo, texto):
    nome = limpar_nome(texto)
    if not nome:
        raise RegraDeCadastro("Informe o nome.")
    limite = modelo._meta.get_field("nome").max_length
    if len(nome) > limite:
        raise RegraDeCadastro(f"O nome pode ter no máximo {limite} caracteres.")
    return nome


def gravar(objeto, nome, mensagem_repetido):
    objeto.nome = _validar_nome(type(objeto), nome)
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


# Alunos


class MatriculaRepetida(RegraDeCadastro):
    """Traz o `aluno` que já tem a matrícula, para a tela levar a ele."""

    def __init__(self, aluno):
        super().__init__(f"Já existe um aluno com a matrícula {aluno.matricula}.")
        self.aluno = aluno


def buscar_alunos(*, curso=None, turma=None, situacao="ativos", busca=""):
    """Por nome e, nos iguais, por matrícula. Com `busca`, devolve uma lista."""
    alunos = Aluno.objects.select_related("turma__curso").order_by("nome", "matricula")
    if turma:
        alunos = alunos.filter(turma=turma)
    elif curso:
        alunos = alunos.filter(turma__curso=curso)
    if situacao != "todos":
        alunos = alunos.filter(ativo=situacao != "inativos")

    procurado = _simplificar(busca)
    if not procurado:
        return alunos
    # Em Python, porque o PostgreSQL só ignora acentos com uma extensão. São centenas.
    return [
        aluno
        for aluno in alunos
        if procurado in _simplificar(aluno.nome)
        or procurado in _simplificar(aluno.matricula)
    ]


def _simplificar(texto):
    """Sem acento e sem diferença de maiúsculas. Mantém um espaço entre as palavras."""
    decomposto = unicodedata.normalize("NFD", limpar_nome(texto))
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


def validar_matricula(texto):
    """Devolve a matrícula nova limpa, com a caixa mantida, ou levanta RegraDeCadastro."""
    matricula = texto.strip()
    if not matricula:
        raise RegraDeCadastro("Informe a matrícula.")
    if not matricula.isprintable():
        raise RegraDeCadastro("A matrícula tem um caractere invisível.")
    if not (matricula.isascii() and matricula.isalnum()):
        raise RegraDeCadastro(
            "A matrícula só pode ter letras sem acento e números, sem espaço no meio."
        )
    if len(matricula) > MAXIMO_DA_MATRICULA:
        raise RegraDeCadastro(
            f"A matrícula pode ter no máximo {MAXIMO_DA_MATRICULA} caracteres."
        )
    # Só com letras, poderia ser igual a um endereço, como `/alunos/novo/`.
    if matricula.isalpha():
        raise RegraDeCadastro("A matrícula precisa ter ao menos um número.")
    return matricula


def validar_nome_de_aluno(texto):
    """Devolve o nome limpo ou levanta RegraDeCadastro."""
    nome = _validar_nome(Aluno, texto)
    if not nome.isprintable():
        raise RegraDeCadastro("O nome tem um caractere invisível.")
    return nome


# Nos dois a seguir, a turma fica travada até o fim: `salvar_turma` não a inativa no
# mesmo instante. Sempre a turma antes do aluno, para dois salvamentos não se travarem.


@transaction.atomic
def incluir_aluno(*, matricula, nome, turma):
    aluno = Aluno(matricula=validar_matricula(matricula), nome=validar_nome_de_aluno(nome))
    aluno.turma = travar(turma)
    _exigir_turma_ativa(aluno.turma)
    try:
        with transaction.atomic():
            # Sem `force_insert`, o Django alteraria o aluno que já existe.
            aluno.save(force_insert=True)
    except IntegrityError as erro:
        # Quem decide é o banco, como em `gravar`.
        if isinstance(erro.__cause__, UniqueViolation):
            # A mesma regra da restrição: `iexact` usa maiúsculas e pode não achar.
            existente = Aluno.objects.alias(minuscula=Lower("matricula")).get(
                minuscula=Lower(Value(aluno.matricula))
            )
            raise MatriculaRepetida(existente) from erro
        raise
    return aluno


@transaction.atomic
def alterar_aluno(aluno, *, nome, turma, ativo):
    nome = validar_nome_de_aluno(nome)
    turma = travar(turma)
    aluno = travar(aluno)
    # O inativo pode continuar na turma inativa em que já está, mas não ir para outra.
    if ativo or turma.pk != aluno.turma_id:
        _exigir_turma_ativa(turma)
    aluno.nome = nome
    aluno.turma = turma
    aluno.ativo = ativo
    aluno.save()
    return aluno


def _exigir_turma_ativa(turma):
    if not turma.ativa:
        raise RegraDeCadastro("A turma está inativa. Escolha uma turma ativa.")


# Importação

MAXIMO_DE_INATIVADOS = 30  # por cento dos ativos da turma, sem pedir confirmação

CATEGORIAS = (
    "novos",
    "de_outra_turma",
    "reativados",
    "atualizados",
    "sem_mudanca",
    "inativados",
)


@dataclass(frozen=True)
class AlunoDaPrevia:
    """`matricula` é a gravada, se já houver. Os `_anterior`, só quando mudam."""

    matricula: str
    nome: str
    nome_anterior: str = ""
    turma_anterior: str = ""
    estava_inativo: bool = False


@dataclass(frozen=True)
class Previa:
    novos: list[AlunoDaPrevia]
    de_outra_turma: list[AlunoDaPrevia]
    reativados: list[AlunoDaPrevia]
    atualizados: list[AlunoDaPrevia]
    sem_mudanca: list[AlunoDaPrevia]
    inativados: list[AlunoDaPrevia]
    alerta_inativos: bool
    assinatura: str


def nome_com_curso(turma):
    return f"{turma.curso.nome}, {turma.nome}"


def calcular_previa(turma, planilha):
    """Diz o que a importação mudaria, sem gravar nada."""
    return _comparar(turma, _conferir_planilha(turma, planilha))


@transaction.atomic
def importar(turma, planilha, modelo, usuario, assinatura, confirmou_inativos=False):
    """Grava só o que a pessoa viu na prévia da `assinatura`. Devolve a Importacao."""
    # A turma antes dos alunos, como em `alterar_aluno`.
    turma = travar(turma)
    nomes = _conferir_planilha(turma, planilha)
    _travar_alunos(turma, nomes)
    # Só agora: enquanto esperava as travas, outra gravação pode ter mudado os alunos.
    previa = _comparar(turma, nomes)
    if previa.assinatura != assinatura:
        raise RegraDeCadastro(
            "O cadastro mudou depois da prévia e nada foi gravado."
            " Confira a prévia atual antes de confirmar."
        )
    if previa.alerta_inativos and not confirmou_inativos:
        raise RegraDeCadastro(
            "Nada foi gravado. Marque a caixa para confirmar os alunos que ficarão inativos."
        )

    _incluir_novos(turma, previa.novos)
    Aluno.objects.bulk_update(
        [
            Aluno(matricula=aluno.matricula, nome=aluno.nome, turma=turma, ativo=True)
            for aluno in previa.de_outra_turma + previa.reativados + previa.atualizados
        ],
        ["nome", "turma", "ativo"],
    )
    Aluno.objects.filter(pk__in=[aluno.matricula for aluno in previa.inativados]).update(
        ativo=False
    )
    return Importacao.objects.create(
        turma=turma,
        modelo=modelo,
        usuario=usuario,
        totais={categoria: len(getattr(previa, categoria)) for categoria in CATEGORIAS},
    )


def _conferir_planilha(turma, planilha):
    """Devolve {matrícula em minúsculas: (matrícula, nome)}, na ordem da planilha."""
    _exigir_turma_ativa(turma)
    if planilha.turma and _sem_caixa(planilha.turma) != _sem_caixa(turma.nome):
        raise PlanilhaInvalida(
            [
                f"Ela é da turma {planilha.turma}, mas você escolheu"
                f" {nome_com_curso(turma)}. Troque a turma ou envie outra planilha."
            ]
        )

    alunos, linha_da_matricula, erros = {}, {}, []
    for linha in planilha.linhas:
        problemas = []
        try:
            matricula = validar_matricula(linha.matricula)
        except RegraDeCadastro as erro:
            problemas.append(str(erro))
        else:
            # A matrícula válida é ASCII: `lower` dá o mesmo que o do banco.
            minuscula = matricula.lower()
            primeira = linha_da_matricula.setdefault(minuscula, linha.linha)
            if primeira != linha.linha:
                problemas.append(f"Matrícula repetida, já está na linha {primeira}.")
        try:
            nome = validar_nome_de_aluno(linha.nome)
        except RegraDeCadastro as erro:
            problemas.append(str(erro))

        erros += [f"Linha {linha.linha}: {p[0].lower()}{p[1:]}" for p in problemas]
        if not problemas:
            alunos[minuscula] = (matricula, nome)
    if erros:
        raise PlanilhaInvalida(erros)
    return alunos


def _sem_caixa(texto):
    return limpar_nome(texto).casefold()


def _envolvidos(turma, minusculas):
    """Quem está na planilha, de qualquer turma, e os ativos desta."""
    return Aluno.objects.annotate(minuscula=Lower("matricula")).filter(
        Q(minuscula__in=minusculas) | Q(turma=turma, ativo=True)
    )


def _travar_alunos(turma, minusculas):
    # Numa ordem só, para duas importações não se travarem. `list` executa a consulta.
    alunos = _envolvidos(turma, minusculas).order_by("minuscula")
    list(alunos.select_for_update(no_key=True).values_list("pk"))


def _comparar(turma, nomes):
    """Põe cada aluno na primeira categoria em que ele couber."""
    envolvidos = _envolvidos(turma, nomes).select_related("turma__curso")
    gravados = {
        aluno.minuscula: aluno for aluno in envolvidos.order_by("nome", "matricula")
    }

    listas = {categoria: [] for categoria in CATEGORIAS}
    for minuscula, (matricula, nome) in nomes.items():
        gravado = gravados.get(minuscula)
        if gravado is None:
            listas["novos"].append(AlunoDaPrevia(matricula, nome))
            continue
        mudou_de_turma = gravado.turma_id != turma.pk
        if mudou_de_turma:
            categoria = "de_outra_turma"
        elif not gravado.ativo:
            categoria = "reativados"
        elif gravado.nome != nome:
            categoria = "atualizados"
        else:
            categoria = "sem_mudanca"
        listas[categoria].append(
            AlunoDaPrevia(
                gravado.matricula,
                nome,
                nome_anterior=gravado.nome if gravado.nome != nome else "",
                turma_anterior=nome_com_curso(gravado.turma) if mudou_de_turma else "",
                estava_inativo=not gravado.ativo,
            )
        )
    listas["inativados"] = [
        AlunoDaPrevia(aluno.matricula, aluno.nome)
        for minuscula, aluno in gravados.items()
        if minuscula not in nomes
    ]

    ativos = sum(a.ativo and a.turma_id == turma.pk for a in gravados.values())
    return Previa(
        **listas,
        alerta_inativos=len(listas["inativados"]) * 100 > ativos * MAXIMO_DE_INATIVADOS,
        assinatura=_assinar(turma, listas),
    )


def _assinar(turma, listas):
    mostrado = {
        categoria: [asdict(aluno) for aluno in alunos]
        for categoria, alunos in listas.items()
    }
    conteudo = json.dumps([turma.pk, nome_com_curso(turma), mostrado])
    return hashlib.sha256(conteudo.encode()).hexdigest()


def _incluir_novos(turma, novos):
    """Em ordem, pelo mesmo motivo de `_travar_alunos`."""
    Aluno.objects.bulk_create(
        [
            Aluno(matricula=aluno.matricula, nome=aluno.nome, turma=turma)
            for aluno in sorted(novos, key=lambda aluno: aluno.matricula.lower())
        ],
        # Outra gravação pode incluir a mesma matrícula neste instante. Ignorar e contar
        # evita o erro do banco, que levaria a matrícula para o log do PostgreSQL.
        ignore_conflicts=True,
    )
    matriculas = [aluno.matricula for aluno in novos]
    if Aluno.objects.filter(pk__in=matriculas, turma=turma).count() != len(novos):
        raise RegraDeCadastro(
            "Outra pessoa incluiu um destes alunos agora e nada foi gravado."
            " Confira a prévia atual antes de confirmar."
        )
