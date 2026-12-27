"""Quem almoçou no dia, na tela e no Excel. As duas leem os mesmos filtros."""

import logging
import re
from datetime import date, timedelta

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
from relatorios import planilha_dia, services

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
        content_type=planilha_dia.TIPO,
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
    # Repetido, valeria só o último, e um último vazio traria mais alunos do que o pedido.
    if any(len(parametros.getlist(nome)) > 1 for nome in parametros):
        raise RegraDeCadastro("Um filtro veio repetido no endereço. Escolha de novo.")
    texto = parametros.get("dia", "")
    dia = hoje
    if texto:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", texto):
                raise ValueError
            dia = date.fromisoformat(texto)
        except ValueError:
            raise RegraDeCadastro("O dia informado não é uma data válida.") from None
    if dia > hoje:
        raise RegraDeCadastro("Esse dia ainda não chegou. Escolha hoje ou antes.")
    refeicao = parametros.get("refeicao") or Refeicao.ALMOCO.value
    if refeicao not in Refeicao.values:
        raise RegraDeCadastro("Refeição desconhecida.")
    return {
        "data": dia,
        "refeicao": refeicao,
        "refeitorio": _escolhido(
            refeitorios, parametros.get("refeitorio"), "Esse refeitório não existe."
        ),
        "turma": _escolhido(turmas, parametros.get("turma"), "Essa turma não existe."),
    }


def _escolhido(opcoes, pedido, mensagem):
    if not pedido:
        return None
    for opcao in opcoes:
        if str(opcao.pk) == pedido:
            return opcao
    raise RegraDeCadastro(mensagem)


def _vizinho(dia, passo):
    """O primeiro e o último dia do calendário não têm vizinho."""
    try:
        return (dia + timedelta(days=passo)).isoformat()
    except OverflowError:
        return None
