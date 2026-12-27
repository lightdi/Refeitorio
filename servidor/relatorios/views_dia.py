"""Quem almoçou no dia, na tela e no Excel. As duas leem os mesmos filtros."""

import logging
from datetime import timedelta

from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from cadastros.excecoes import RegraDeCadastro
from cadastros.models import Refeitorio, Turma
from contas.perfis import ALUNOS, exige_perfil
from refeicoes.models import Refeicao
from relatorios import planilha, planilha_dia, services
from relatorios.forms import escolhido, ler_data, ler_refeicao, recusar_repetidos

logger = logging.getLogger(__name__)


@never_cache
@exige_perfil(ALUNOS)
@require_GET
def quem_almocou(request):
    hoje = timezone.localdate()
    refeitorios = list(Refeitorio.objects.all())
    turmas = list(
        Turma.objects.select_related("curso").order_by("curso__nome", "ordem", "nome")
    )
    contexto = {
        "hoje": hoje,
        "refeicoes": Refeicao.choices,
        "refeitorios": refeitorios,
        "turmas": turmas,
    }
    try:
        filtros = _ler_filtros(request.GET, hoje, refeitorios, turmas)
    except RegraDeCadastro as erro:
        contexto["erro"] = str(erro)
        # O formulário mostra o que foi pedido, para a pessoa corrigir.
        contexto["escolha"] = request.GET
    else:
        dia = filtros["data"]
        contexto |= {
            "dia": dia,
            "refeicao": Refeicao(filtros["refeicao"]).label,
            # Os ids como texto, como chegam na URL.
            "escolha": {
                "dia": dia.isoformat(),
                "refeicao": filtros["refeicao"],
                "refeitorio": str(getattr(filtros["refeitorio"], "pk", "")),
                "turma": str(getattr(filtros["turma"], "pk", "")),
            },
            "anterior": _vizinho(dia, -1),
            "seguinte": _vizinho(dia, 1) if dia < hoje else None,
            "alunos": services.quem_comeu(**filtros),
        }
    return render(request, "relatorios/dia.html", contexto)


@never_cache
@exige_perfil(ALUNOS)
@require_GET
def quem_almocou_excel(request):
    try:
        filtros = _ler_filtros(
            request.GET,
            timezone.localdate(),
            Refeitorio.objects.all(),
            Turma.objects.all(),
        )
    except RegraDeCadastro:
        # A tela explica. Exportar sem o filtro traria mais alunos do que o pedido.
        return redirect(f"{reverse('quem_almocou')}?{request.GET.urlencode()}")
    alunos = services.quem_comeu(**filtros)
    dia = filtros["data"].isoformat()
    resposta = HttpResponse(
        planilha_dia.gerar(alunos),
        content_type=planilha.TIPO,
        headers={
            "Content-Disposition": (
                f'attachment; filename="quem-comeu-{dia}-{filtros["refeicao"]}.xlsx"'
            )
        },
    )
    # `%r` para uma quebra de linha no login não forjar outra linha do log.
    logger.info(
        "Exportação de quem comeu por %r: dia %s, %d linhas",
        request.user.get_username(),
        dia,
        len(alunos),
    )
    return resposta


def _ler_filtros(parametros, hoje, refeitorios, turmas):
    """Os argumentos de `quem_comeu`. Filtro vazio é o mesmo que ausente."""
    recusar_repetidos(parametros)
    texto = parametros.get("dia", "")
    dia = ler_data(texto, "O dia informado não é uma data válida.") if texto else hoje
    if dia > hoje:
        raise RegraDeCadastro("Esse dia ainda não chegou. Escolha hoje ou antes.")
    refeicao = ler_refeicao(parametros)
    return {
        "data": dia,
        "refeicao": refeicao,
        "refeitorio": escolhido(
            refeitorios, parametros.get("refeitorio"), "Esse refeitório não existe."
        ),
        "turma": escolhido(turmas, parametros.get("turma"), "Essa turma não existe."),
    }


def _vizinho(dia, passo):
    """O primeiro e o último dia do calendário não têm vizinho."""
    try:
        return (dia + timedelta(days=passo)).isoformat()
    except OverflowError:
        return None
