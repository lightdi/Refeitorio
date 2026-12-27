"""Contas dos relatórios. As regras estão em "Relatórios", em docs/regras-e-dados.md.

Cada função faz um número fixo de consultas.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, Q
from django.db.models.functions import (
    ExtractHour,
    ExtractIsoWeekDay,
    ExtractMinute,
    Floor,
    TruncMonth,
    TruncWeek,
)
from django.utils import timezone

from cadastros.excecoes import RegraDeCadastro
from cadastros.models import Aluno, Curso, Refeitorio, Turma
from cardapios.models import Cardapio, ItemDoCardapio
from refeicoes.models import Refeicao, Registro, Terminal, Tipo

MAXIMO_DE_DIAS = 366
DIAS_NO_PAINEL = 14
# Só para o painel. A lista de terminais usa um prazo maior para "Sem contato".
PRAZO_DO_PAINEL = timedelta(minutes=15)
FORTALEZA = ZoneInfo("America/Fortaleza")


@dataclass(frozen=True)
class Filtro:
    """Período com as datas inclusivas, refeição e, se quiser, lugar e alunos."""

    inicio: date
    fim: date
    refeicao: str
    refeitorio: Refeitorio | None = None
    curso: Curso | None = None
    turma: Turma | None = None

    def __post_init__(self):
        if self.fim < self.inicio:
            raise RegraDeCadastro("A data final vem antes da data inicial.")
        if (self.fim - self.inicio).days + 1 > MAXIMO_DE_DIAS:
            raise RegraDeCadastro(f"O período passa de {MAXIMO_DE_DIAS} dias.")


@dataclass(frozen=True)
class Resumo:
    refeicoes: int
    dias: int
    media_por_dia: float | None
    adesao: float | None
    media_por_aluno: float | None


@dataclass(frozen=True)
class TotalNoPeriodo:
    inicio: date
    total: int


@dataclass(frozen=True)
class MediaDoDiaDaSemana:
    dia: int
    media: float


@dataclass(frozen=True)
class TotalDoRefeitorio:
    refeitorio: str
    total: int
    participacao: float
    cursos: list[str]


@dataclass(frozen=True)
class TotalDoCurso:
    curso: str
    total: int
    participacao: float


@dataclass(frozen=True)
class AdesaoDaTurma:
    curso: str
    turma: str
    refeicoes: int
    ativos: int
    adesao: float | None


@dataclass(frozen=True)
class MediaDoItem:
    item: str
    media: float
    dias: int


@dataclass(frozen=True)
class MediaDoHorario:
    inicio: time
    media: float


@dataclass(frozen=True)
class AlunoQueQuaseNunca:
    matricula: str
    nome: str
    curso: str
    turma: str
    refeicoes: int
    percentual: float


@dataclass(frozen=True)
class AlunoQueComeu:
    matricula: str
    nome: str
    curso: str
    turma: str
    refeitorio: str
    hora: time


@dataclass(frozen=True)
class TerminalNoPainel:
    nome: str
    # "conectado", "desconectado" ou "nunca".
    situacao: str
    ultima: datetime | None
    ultima_foi_hoje: bool


@dataclass(frozen=True)
class PainelDoDia:
    hoje: date
    almocaram: int
    ativos: int
    porcentagem: int
    sem_registro: int
    terminais: list[TerminalNoPainel]
    conectados: int
    dias: list[TotalNoPeriodo]
    proxima_segunda: date
    dias_sem_cardapio: list[date]
    semana_toda_sem_cardapio: bool


def painel_do_dia():
    """O almoço de hoje, os terminais e o que falta no cardápio."""
    agora = timezone.now()
    hoje = timezone.localdate(agora)
    ativos = Aluno.objects.filter(ativo=True).count()
    almocaram = (
        _refeicoes(Refeicao.ALMOCO).filter(data=hoje, aluno__ativo=True).count()
    )
    terminais = _terminais_no_painel(agora, hoje)
    proxima_segunda = hoje + timedelta(days=7 - hoje.weekday())
    dias_uteis = [proxima_segunda + timedelta(days=n) for n in range(5)]
    com_cardapio = set(
        Cardapio.objects.filter(
            data__in=dias_uteis, refeicao=Refeicao.ALMOCO
        ).values_list("data", flat=True)
    )
    sem_cardapio = [dia for dia in dias_uteis if dia not in com_cardapio]
    return PainelDoDia(
        hoje=hoje,
        almocaram=almocaram,
        ativos=ativos,
        # Sem casas decimais, com a metade para cima.
        porcentagem=(200 * almocaram + ativos) // (2 * ativos) if ativos else 0,
        sem_registro=ativos - almocaram,
        terminais=terminais,
        conectados=sum(t.situacao == "conectado" for t in terminais),
        dias=_ultimos_dias(hoje),
        proxima_segunda=proxima_segunda,
        dias_sem_cardapio=sem_cardapio,
        semana_toda_sem_cardapio=len(sem_cardapio) == len(dias_uteis),
    )


def resumo(filtro):
    totais = _filtradas(filtro).aggregate(
        refeicoes=Count("pk"), alunos=Count("aluno", distinct=True)
    )
    refeicoes, alunos = totais["refeicoes"], totais["alunos"]
    dias = _contar_dias(filtro)
    adesao = None
    if dias and not filtro.refeitorio:
        ativos = _alunos_ativos(filtro).count()
        if ativos:
            adesao = 100 * refeicoes / (ativos * dias)
    return Resumo(
        refeicoes=refeicoes,
        dias=dias,
        media_por_dia=refeicoes / dias if dias else None,
        adesao=adesao,
        media_por_aluno=refeicoes / alunos if alunos else None,
    )


def por_dia(filtro):
    return _totais_por(filtro, "data")


def por_dia_com_zeros(filtro):
    """Todo dia do período. Sábado e domingo só entram se houve refeição."""
    totais = {linha.inicio: linha.total for linha in por_dia(filtro)}
    dias = (
        filtro.inicio + timedelta(days=n)
        for n in range((filtro.fim - filtro.inicio).days + 1)
    )
    return [
        TotalNoPeriodo(dia, totais.get(dia, 0))
        for dia in dias
        if dia.weekday() < 5 or dia in totais
    ]


def por_semana(filtro):
    return _totais_por(filtro, TruncWeek("data"))


def por_mes(filtro):
    return _totais_por(filtro, TruncMonth("data"))


def por_dia_da_semana(filtro):
    # Os dias são os do lugar; curso e turma só escolhem as refeições.
    linhas = (
        _no_lugar(filtro)
        .values(dia=ExtractIsoWeekDay("data"))
        .annotate(
            dias=Count("data", distinct=True),
            total=Count("pk", filter=_dos_alunos(filtro)),
        )
        .order_by("dia")
    )
    return [
        MediaDoDiaDaSemana(linha["dia"] - 1, linha["total"] / linha["dias"])
        for linha in linhas
        if linha["total"]
    ]


def por_refeitorio(filtro):
    linhas = list(
        _filtradas(filtro)
        .values("refeitorio__nome", "turma__curso__nome")
        .annotate(total=Count("pk"))
        .order_by("refeitorio__nome", "turma__curso__nome")
    )
    geral = sum(linha["total"] for linha in linhas)
    refeitorios = {}
    for linha in linhas:
        refeitorios.setdefault(linha["refeitorio__nome"], []).append(linha)
    resultado = []
    for nome, cursos in refeitorios.items():
        total = sum(linha["total"] for linha in cursos)
        resultado.append(
            TotalDoRefeitorio(
                nome,
                total,
                100 * total / geral,
                [linha["turma__curso__nome"] for linha in cursos],
            )
        )
    return resultado


def por_curso(filtro):
    linhas = list(
        _filtradas(filtro)
        .values("turma__curso__nome")
        .annotate(total=Count("pk"))
        .order_by("turma__curso__nome")
    )
    geral = sum(linha["total"] for linha in linhas)
    return [
        TotalDoCurso(
            linha["turma__curso__nome"], linha["total"], 100 * linha["total"] / geral
        )
        for linha in linhas
    ]


def por_turma(filtro):
    dias = _contar_dias(filtro)
    if not dias:
        return []
    refeicoes = dict(
        _filtradas(filtro)
        .values("turma")
        .annotate(total=Count("pk"))
        .values_list("turma", "total")
        .order_by()
    )
    turmas = (
        Turma.objects.select_related("curso")
        .annotate(ativos=Count("aluno", filter=Q(aluno__ativo=True)))
        .filter(ativos__gt=0)
        .order_by("curso__nome", "ordem", "nome")
    )
    if filtro.curso:
        turmas = turmas.filter(curso=filtro.curso)
    if filtro.turma:
        turmas = turmas.filter(pk=filtro.turma.pk)
    resultado = []
    for turma in turmas:
        total = refeicoes.get(turma.pk, 0)
        adesao = None if filtro.refeitorio else 100 * total / (turma.ativos * dias)
        resultado.append(
            AdesaoDaTurma(turma.curso.nome, turma.nome, total, turma.ativos, adesao)
        )
    return resultado


def por_item_principal(filtro):
    # Todo dia com refeição no lugar, mesmo sem nenhuma do curso ou da turma.
    totais = dict(
        _no_lugar(filtro)
        .values("data")
        .annotate(total=Count("pk", filter=_dos_alunos(filtro)))
        .values_list("data", "total")
        .order_by()
    )
    servidos = (
        ItemDoCardapio.objects.filter(
            item__principal=True,
            cardapio__refeicao=filtro.refeicao,
            cardapio__data__range=(filtro.inicio, filtro.fim),
        )
        .order_by("item__nome", "item")
        .values_list("item", "item__nome", "cardapio__data")
    )
    itens = {}
    for item, nome, dia in servidos:
        if dia in totais:
            itens.setdefault((item, nome), []).append(totais[dia])
    return [
        MediaDoItem(nome, sum(valores) / len(valores), len(valores))
        for (_, nome), valores in itens.items()
    ]


def por_horario(filtro):
    linhas = (
        _filtradas(filtro)
        .values(
            hora=ExtractHour("registrado_em", tzinfo=FORTALEZA),
            faixa=Floor(ExtractMinute("registrado_em", tzinfo=FORTALEZA) / 10),
        )
        .annotate(total=Count("pk"))
        .order_by("hora", "faixa")
    )
    dias = _contar_dias(filtro)
    return [
        MediaDoHorario(
            time(int(linha["hora"]), int(linha["faixa"]) * 10), linha["total"] / dias
        )
        for linha in linhas
    ]


def quase_nunca(filtro):
    # Olha o aluno, não o lugar: o refeitório e a turma do dia não contam.
    do_periodo = _do_periodo(filtro)
    dias = do_periodo.aggregate(dias=Count("data", distinct=True))["dias"]
    if not dias:
        return []
    # O menor número de refeições que já não é "quase nunca", sem erro de arredondamento.
    minimo = -(-settings.RELATORIO_LIMITE_QUASE_NUNCA * dias // 100)
    alunos = (
        _alunos_ativos(filtro)
        .annotate(
            refeicoes=Count("registro", filter=Q(registro__in=do_periodo)),
        )
        .filter(refeicoes__lt=minimo)
        .select_related("turma__curso")
        .order_by("nome", "matricula")
    )
    return [
        AlunoQueQuaseNunca(
            aluno.matricula,
            aluno.nome,
            aluno.turma.curso.nome,
            aluno.turma.nome,
            aluno.refeicoes,
            100 * aluno.refeicoes / dias,
        )
        for aluno in alunos
    ]


def quem_comeu(data, refeicao, refeitorio=None, turma=None):
    registros = (
        _refeicoes(refeicao)
        .filter(data=data)
        .select_related("aluno", "turma__curso", "refeitorio")
        .order_by("aluno__nome", "aluno")
    )
    if refeitorio:
        registros = registros.filter(refeitorio=refeitorio)
    if turma:
        registros = registros.filter(turma=turma)
    return [
        AlunoQueComeu(
            registro.aluno.matricula,
            registro.aluno.nome,
            registro.turma.curso.nome,
            registro.turma.nome,
            registro.refeitorio.nome,
            timezone.localtime(registro.registrado_em, FORTALEZA).time(),
        )
        for registro in registros
    ]


def _terminais_no_painel(agora, hoje):
    resultado = []
    for terminal in Terminal.objects.filter(ativo=True):
        ultima = terminal.ultima_sincronizacao
        if ultima is None:
            situacao = "nunca"
        elif agora - ultima > PRAZO_DO_PAINEL:
            situacao = "desconectado"
        else:
            situacao = "conectado"
        foi_hoje = ultima is not None and timezone.localdate(ultima) == hoje
        resultado.append(TerminalNoPainel(terminal.nome, situacao, ultima, foi_hoje))
    return resultado


def _ultimos_dias(hoje):
    """Os dias corridos até hoje."""
    inicio = hoje - timedelta(days=DIAS_NO_PAINEL - 1)
    return por_dia_com_zeros(Filtro(inicio, hoje, Refeicao.ALMOCO))


def _refeicoes(refeicao):
    """O que conta como refeição. Os sem data certa ficam em outra tabela."""
    return Registro.objects.filter(
        refeicao=refeicao, tipo=Tipo.PRESENCA, vai_comer=True
    )


def _do_periodo(filtro):
    return _refeicoes(filtro.refeicao).filter(data__range=(filtro.inicio, filtro.fim))


def _no_lugar(filtro):
    """As que definem os dias com refeição."""
    registros = _do_periodo(filtro)
    if filtro.refeitorio:
        registros = registros.filter(refeitorio=filtro.refeitorio)
    return registros


def _dos_alunos(filtro):
    """Curso e turma do dia do registro."""
    condicao = Q()
    if filtro.curso:
        condicao &= Q(turma__curso=filtro.curso)
    if filtro.turma:
        condicao &= Q(turma=filtro.turma)
    return condicao


def _filtradas(filtro):
    return _no_lugar(filtro).filter(_dos_alunos(filtro))


def _alunos_ativos(filtro):
    """Curso e turma de hoje."""
    return Aluno.objects.filter(_dos_alunos(filtro), ativo=True)


def _contar_dias(filtro):
    return _no_lugar(filtro).aggregate(dias=Count("data", distinct=True))["dias"]


def _totais_por(filtro, inicio):
    linhas = (
        _filtradas(filtro)
        .values_list(inicio)
        .annotate(total=Count("pk"))
        .order_by(inicio)
    )
    return [TotalNoPeriodo(dia, total) for dia, total in linhas]
