"""Relatórios na tela e no Excel. As contas são de `services.py`; aqui só se apresenta."""

import logging
from calendar import monthrange
from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from itertools import groupby

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from cadastros.excecoes import RegraDeCadastro
from cadastros.models import Curso, Refeitorio, Turma
from contas.perfis import ALUNOS, CARDAPIO, exige_perfil, tem_perfil
from refeicoes.models import Refeicao
from relatorios import planilha, services
from relatorios.forms import ler_filtros_do_relatorio

logger = logging.getLogger(__name__)

DIAS_DA_SEMANA = (
    "Segunda",
    "Terça",
    "Quarta",
    "Quinta",
    "Sexta",
    "Sábado",
    "Domingo",
)
# Período que começa antes disto: os alunos ativos de hoje já não servem para a adesão.
MESES_DE_ADESAO_CONFIAVEL = 6
# A conta, o título e a coluna de cada agrupamento.
POR_DATA = {
    "dia": (services.por_dia_com_zeros, "Refeições por dia", "Dia"),
    "semana": (services.por_semana, "Refeições por semana", "Semana"),
    "mes": (services.por_mes, "Refeições por mês", "Mês"),
}


@never_cache
@exige_perfil(CARDAPIO, ALUNOS)
@require_GET
def relatorios(request):
    hoje = timezone.localdate()
    opcoes = _opcoes()
    contexto = {"refeicoes": Refeicao.choices, **opcoes}
    try:
        filtro, agrupar = ler_filtros_do_relatorio(request.GET, hoje, **opcoes)
    except RegraDeCadastro as erro:
        contexto["erro"] = str(erro)
        # O formulário mostra o que foi pedido, para a pessoa corrigir.
        contexto["escolha"] = request.GET
        return render(request, "relatorios/relatorios.html", contexto)
    resumo = services.resumo(filtro)
    contexto |= {
        "filtro": filtro,
        "refeicao": Refeicao(filtro.refeicao).label,
        # Os ids como texto, como chegam na URL.
        "escolha": {
            "inicio": filtro.inicio.isoformat(),
            "fim": filtro.fim.isoformat(),
            "refeicao": filtro.refeicao,
            "refeitorio": str(getattr(filtro.refeitorio, "pk", "")),
            "curso": str(getattr(filtro.curso, "pk", "")),
            "turma": str(getattr(filtro.turma, "pk", "")),
            "agrupar": agrupar,
        },
        "resumo": {
            "refeicoes": _numero(resumo.refeicoes),
            "dias": _numero(resumo.dias),
            "media_por_dia": _media(resumo.media_por_dia),
            "adesao": _porcento(resumo.adesao),
            "media_por_aluno": _numero(resumo.media_por_aluno, casas=1),
        },
        "um_dia_so": resumo.dias == 1,
        "sem_refeicao": not resumo.refeicoes,
        "adesao_antiga": filtro.inicio < _meses_antes(hoje, MESES_DE_ADESAO_CONFIAVEL),
        "contas": _contas_da_tela(filtro, agrupar, resumo),
    }
    if _ve_alunos(request.user):
        contexto["alunos"] = services.quase_nunca(filtro)
        # "Quase nunca" conta os dias do campus, mesmo com filtro de refeitório.
        dias = resumo.dias
        if filtro.refeitorio:
            dias = services.resumo(replace(filtro, refeitorio=None)).dias
        contexto |= {
            "dias_no_campus": dias,
            "limite": settings.RELATORIO_LIMITE_QUASE_NUNCA,
        }
    return render(request, "relatorios/relatorios.html", contexto)


@never_cache
@exige_perfil(CARDAPIO, ALUNOS)
@require_GET
def relatorios_excel(request):
    try:
        filtro, _ = ler_filtros_do_relatorio(
            request.GET, timezone.localdate(), **_opcoes()
        )
    except RegraDeCadastro:
        # A tela explica. Exportar sem o filtro traria mais do que o pedido.
        return redirect(f"{reverse('relatorios')}?{request.GET.urlencode()}")
    abas = _abas(filtro)
    alunos = None
    if _ve_alunos(request.user):
        alunos = services.quase_nunca(filtro)
        abas.append(_aba_dos_alunos(alunos))
    inicio, fim = filtro.inicio.isoformat(), filtro.fim.isoformat()
    resposta = HttpResponse(
        planilha.gerar(abas),
        content_type=planilha.TIPO,
        headers={
            "Content-Disposition": (
                f'attachment; filename="relatorios-{inicio}-a-{fim}.xlsx"'
            )
        },
    )
    if alunos is not None:
        # `%r` para uma quebra de linha no login não forjar outra linha do log.
        logger.info(
            "Exportação dos relatórios com alunos por %r: de %s a %s, %d alunos",
            request.user.get_username(),
            inicio,
            fim,
            len(alunos),
        )
    return resposta


def _opcoes():
    return {
        "refeitorios": list(Refeitorio.objects.all()),
        "cursos": list(Curso.objects.all()),
        "turmas": list(
            Turma.objects.select_related("curso").order_by(
                "curso__nome", "ordem", "nome"
            )
        ),
    }


def _ve_alunos(usuario):
    """Nome e matrícula só para este perfil. Sem ele, a conta nem é feita."""
    return tem_perfil(usuario, ALUNOS)


def _meses_antes(dia, meses):
    ano, mes = divmod(dia.year * 12 + dia.month - 1 - meses, 12)
    return date(ano, mes + 1, min(dia.day, monthrange(ano, mes + 1)[1]))


# Tela


def _numero(valor, casas=0):
    """Com ponto no milhar e a metade para cima, como no painel."""
    if valor is None:
        return "–"
    arredondado = Decimal(str(valor)).quantize(Decimal(1).scaleb(-casas), ROUND_HALF_UP)
    return f"{arredondado:,}".translate(str.maketrans(",.", ".,"))


def _media(valor):
    """No máximo uma casa."""
    return _numero(valor, casas=1).removesuffix(",0")


def _porcento(valor):
    return "–" if valor is None else f"{_numero(valor)}%"


def _linha(chave, rotulo, valor, texto_no_grafico, **campos):
    return {
        "chave": chave,
        "rotulo": rotulo,
        "valor": valor,
        "texto": texto_no_grafico,
        "campos": campos,
    }


def _conta(nome, titulo, colunas, linhas, nota="", **grafico):
    """Uma tabela e o gráfico dela, com as linhas na mesma ordem."""
    return {
        "nome": nome,
        "titulo": titulo,
        "colunas": colunas,
        "linhas": linhas,
        "nota": nota,
        "id_dos_dados": f"dados-{nome}",
        "grafico": {
            "titulo": titulo,
            "rotulos": [linha["rotulo"] for linha in linhas],
            "valores": [linha["valor"] for linha in linhas],
            "textos": [linha["texto"] for linha in linhas],
            **grafico,
        },
    }


def _conta_por_data(filtro, agrupar, resumo):
    calcular, titulo, coluna = POR_DATA[agrupar]
    # Sem refeição, os dias zerados não dizem nada.
    totais = calcular(filtro) if resumo.refeicoes else []
    formato = "%m/%Y" if agrupar == "mes" else "%d/%m"
    linhas = []
    for total in totais:
        rotulo = f"{total.inicio:{formato}}"
        if agrupar == "dia":
            rotulo = [DIAS_DA_SEMANA[total.inicio.weekday()][:3], rotulo]
        texto = _numero(total.total)
        linhas.append(
            _linha(
                total.inicio.isoformat(), rotulo, total.total, texto, total=texto
            )
        )
    # Com muitas barras, o eixo mostra só estas marcas: no gráfico por dia, a semana.
    if agrupar == "dia":
        marcas = []
        for _, semana in groupby(totais, lambda t: t.inicio.isocalendar()[:2]):
            primeiro, *resto = [t.inicio for t in semana]
            ate = f" a {resto[-1]:%d/%m}" if resto else ""
            marcas += [f"{primeiro:%d/%m}{ate}", *[""] * len(resto)]
    else:
        marcas = [linha["rotulo"] for linha in linhas]
    nota = "A semana aparece pela data da segunda-feira." if agrupar == "semana" else ""
    return _conta(
        f"por_{agrupar}",
        titulo,
        [coluna, "Refeições"],
        linhas,
        nota,
        marcas=marcas,
    )


def _contas_da_tela(filtro, agrupar, resumo):
    def deitada(nome, titulo, colunas, linhas, nota="", **grafico):
        return _conta(nome, titulo, colunas, linhas, nota, deitado=True, **grafico)

    def com_participacao(total):
        return f"{_numero(total.total)} ({_porcento(total.participacao)})"

    refeitorios = services.por_refeitorio(filtro)
    contas = {
        "data": _conta_por_data(filtro, agrupar, resumo),
        "refeitorio": deitada(
            "por_refeitorio",
            "Refeições por refeitório",
            ["Refeitório", "Refeições", "Participação", "Cursos"],
            [
                _linha(
                    r.refeitorio,
                    r.refeitorio,
                    r.total,
                    com_participacao(r),
                    total=_numero(r.total),
                    participacao=_porcento(r.participacao),
                    cursos=", ".join(r.cursos),
                )
                for r in refeitorios
            ],
            "Total no período e participação.",
            em_colunas=2,
        ),
        "curso": deitada(
            "por_curso",
            "Refeições por curso",
            ["Curso", "Refeições", "Participação"],
            [
                _linha(
                    c.curso,
                    c.curso,
                    c.total,
                    com_participacao(c),
                    total=_numero(c.total),
                    participacao=_porcento(c.participacao),
                )
                for c in sorted(services.por_curso(filtro), key=lambda c: -c.total)
            ],
            "Total no período e participação.",
        ),
        "dia_da_semana": deitada(
            "por_dia_da_semana",
            "Média por dia da semana",
            ["Dia da semana", "Média"],
            [
                _linha(
                    d.dia,
                    DIAS_DA_SEMANA[d.dia],
                    d.media,
                    _media(d.media),
                    media=_media(d.media),
                )
                for d in services.por_dia_da_semana(filtro)
            ],
            "Refeições por dia, em média.",
        ),
        "item": deitada(
            "por_item_principal",
            "Cardápio e adesão",
            ["Item", "Média", "Dias"],
            [
                _linha(
                    i.item,
                    f"{i.item} ({i.dias} dia{'s' if i.dias > 1 else ''})",
                    i.media,
                    _media(i.media),
                    media=_media(i.media),
                    dias=_numero(i.dias),
                )
                for i in sorted(
                    services.por_item_principal(filtro), key=lambda i: -i.media
                )
            ],
            "Média de refeições nos dias de cada prato. Com poucos dias, é só um "
            "indício: o dia da semana também pesa.",
        ),
        "horario": deitada(
            "por_horario",
            "Horário de pico",
            ["Horário", "Média"],
            [
                _linha(
                    f"{h.inicio:%H:%M}",
                    f"{h.inicio:%H:%M}",
                    h.media,
                    _media(h.media),
                    media=_media(h.media),
                )
                for h in services.por_horario(filtro)
            ],
            "Registros a cada 10 minutos, em média por dia.",
        ),
    }
    if not filtro.refeitorio:
        turmas = sorted(services.por_turma(filtro), key=lambda t: -t.adesao)
        contas["turma"] = deitada(
            "por_turma",
            "Adesão por turma",
            ["Turma", "Adesão", "Refeições", "Alunos ativos"],
            [
                _linha(
                    f"{t.curso}, {t.turma}",
                    f"{t.curso}, {t.turma}",
                    t.adesao,
                    _porcento(t.adesao),
                    adesao=_porcento(t.adesao),
                    refeicoes=_numero(t.refeicoes),
                    ativos=_numero(t.ativos),
                )
                for t in turmas
            ],
            "De cada 100 refeições possíveis, quantas aconteceram.",
            em_colunas=2,
        )
    return contas


# Excel


def _abas(filtro):
    """Todas as contas sem dado de aluno, com os números sem arredondar."""
    resumo = services.resumo(filtro)
    abas = [
        (
            "Resumo",
            [
                ("Refeições", 14),
                ("Dias com refeição", 20),
                ("Média por dia", 16),
                ("Adesão (%)", 14),
                ("Média por aluno", 18),
            ],
            [
                [
                    resumo.refeicoes,
                    resumo.dias,
                    resumo.media_por_dia,
                    resumo.adesao,
                    resumo.media_por_aluno,
                ]
            ],
        )
    ]
    for calcular, coluna, formato in (
        (services.por_dia_com_zeros, "Dia", "dd/mm/yyyy"),
        (services.por_semana, "Semana", "dd/mm/yyyy"),
        (services.por_mes, "Mês", "mm/yyyy"),
    ):
        abas.append(
            (
                f"Por {coluna.lower()}",
                [(coluna, 14), ("Refeições", 14)],
                [[t.inicio, t.total] for t in calcular(filtro)],
                formato,
            )
        )
    abas += [
        (
            "Por dia da semana",
            [("Dia da semana", 18), ("Média", 12)],
            [
                [DIAS_DA_SEMANA[d.dia], d.media]
                for d in services.por_dia_da_semana(filtro)
            ],
        ),
        (
            "Por refeitório",
            [
                ("Refeitório", 24),
                ("Refeições", 14),
                ("Participação (%)", 18),
                ("Cursos", 60),
            ],
            [
                [r.refeitorio, r.total, r.participacao, ", ".join(r.cursos)]
                for r in services.por_refeitorio(filtro)
            ],
        ),
        (
            "Por curso",
            [("Curso", 30), ("Refeições", 14), ("Participação (%)", 18)],
            [
                [c.curso, c.total, c.participacao]
                for c in services.por_curso(filtro)
            ],
        ),
    ]
    if not filtro.refeitorio:
        abas.append(
            (
                "Adesão por turma",
                [
                    ("Curso", 30),
                    ("Turma", 14),
                    ("Refeições", 14),
                    ("Alunos ativos", 16),
                    ("Adesão (%)", 14),
                ],
                [
                    [t.curso, t.turma, t.refeicoes, t.ativos, t.adesao]
                    for t in services.por_turma(filtro)
                ],
            )
        )
    abas += [
        (
            "Cardápio e adesão",
            [("Item", 30), ("Média", 12), ("Dias", 8)],
            [
                [i.item, i.media, i.dias]
                for i in services.por_item_principal(filtro)
            ],
        ),
        (
            "Horário de pico",
            [("Horário", 10), ("Média", 12)],
            [[f"{h.inicio:%H:%M}", h.media] for h in services.por_horario(filtro)],
        ),
    ]
    return abas


def _aba_dos_alunos(alunos):
    return (
        "Quase nunca almoçam",
        [
            ("Matrícula", 18),
            ("Nome", 40),
            ("Curso", 30),
            ("Turma", 14),
            ("Refeições", 12),
            ("Percentual (%)", 16),
        ],
        [
            [a.matricula, a.nome, a.curso, a.turma, a.refeicoes, a.percentual]
            for a in alunos
        ],
    )
