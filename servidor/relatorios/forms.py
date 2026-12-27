"""Leitura dos filtros que chegam no endereço. Recusa com `RegraDeCadastro`."""

import re
from datetime import date

from cadastros.excecoes import RegraDeCadastro
from refeicoes.models import Refeicao
from relatorios import services

DIAS_SEM_FILTRO = 30
AGRUPAMENTOS = ("dia", "semana", "mes")


def recusar_repetidos(parametros):
    # Repetido, valeria só o último, e um último vazio traria mais do que o pedido.
    if any(len(parametros.getlist(nome)) > 1 for nome in parametros):
        raise RegraDeCadastro("Um filtro veio repetido no endereço. Escolha de novo.")


def ler_data(texto, mensagem):
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", texto):
            raise ValueError
        return date.fromisoformat(texto)
    except ValueError:
        raise RegraDeCadastro(mensagem) from None


def ler_refeicao(parametros):
    refeicao = parametros.get("refeicao") or Refeicao.ALMOCO.value
    if refeicao not in Refeicao.values:
        raise RegraDeCadastro("Refeição desconhecida.")
    return refeicao


def escolhido(opcoes, pedido, mensagem):
    """A opção com o id pedido. Filtro vazio é o mesmo que ausente."""
    if not pedido:
        return None
    for opcao in opcoes:
        if str(opcao.pk) == pedido:
            return opcao
    raise RegraDeCadastro(mensagem)


def ler_filtros_do_relatorio(parametros, hoje, refeitorios, cursos, turmas):
    """O `Filtro` das contas e o agrupamento do primeiro gráfico."""
    recusar_repetidos(parametros)
    fim = parametros.get("fim")
    fim = ler_data(fim, "A data final não é uma data válida.") if fim else hoje
    inicio = parametros.get("inicio")
    if inicio:
        inicio = ler_data(inicio, "A data inicial não é uma data válida.")
    else:
        # Pelo número do dia: perto do ano 1, a subtração estouraria.
        inicio = date.fromordinal(max(fim.toordinal() - DIAS_SEM_FILTRO + 1, 1))
    agrupar = parametros.get("agrupar") or AGRUPAMENTOS[0]
    if agrupar not in AGRUPAMENTOS:
        raise RegraDeCadastro("Agrupamento desconhecido.")
    curso = escolhido(cursos, parametros.get("curso"), "Esse curso não existe.")
    turma = escolhido(turmas, parametros.get("turma"), "Essa turma não existe.")
    if curso and turma and turma.curso_id != curso.pk:
        raise RegraDeCadastro("Essa turma não é desse curso.")
    filtro = services.Filtro(
        inicio,
        fim,
        ler_refeicao(parametros),
        escolhido(
            refeitorios, parametros.get("refeitorio"), "Esse refeitório não existe."
        ),
        curso,
        turma,
    )
    return filtro, agrupar
