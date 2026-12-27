"""O pacote de dados do terminal: turmas, alunos ativos e cardápios dos próximos dias."""

import hashlib
import json
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import Prefetch
from django.utils import timezone

from cadastros.models import Aluno, Curso, Turma
from cardapios.models import Cardapio, ItemDoCardapio

DIAS_A_FRENTE = timedelta(days=14)


def dados_para_o_terminal(versao_enviada):
    """Devolve a versão atual e os dados, que são None se o terminal já os tem."""
    dados = _montar()
    # Chaves e listas em ordem fixa: a versão é a mesma em qualquer processo.
    versao = hashlib.sha256(json.dumps(dados, sort_keys=True).encode()).hexdigest()
    return versao, None if versao == versao_enviada else dados


def _montar():
    """Lê tudo como estava num único instante, mesmo que o cadastro mude no meio.

    `durable` porque o PostgreSQL só aceita escolher o isolamento no começo da transação:
    não pode ser chamada de dentro de outra.
    """
    hoje = timezone.localdate()
    with transaction.atomic(durable=True):
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        return {
            "cursos": list(
                Curso.objects.filter(ativo=True).order_by("pk").values("id", "nome")
            ),
            "turmas": list(
                Turma.objects.filter(ativa=True, curso__ativo=True)
                .order_by("pk")
                .values("id", "curso_id", "nome", "ordem")
            ),
            "alunos": list(
                Aluno.objects.filter(ativo=True, turma__ativa=True, turma__curso__ativo=True)
                .order_by("pk")
                .values("matricula", "nome", "turma_id")
            ),
            "cardapios": _cardapios(hoje, hoje + DIAS_A_FRENTE),
        }


def _cardapios(inicio, fim):
    """Com o item e a foto inativos: o cardápio já montado continua valendo."""
    itens = ItemDoCardapio.objects.select_related("item").order_by("ordem")
    cardapios = (
        Cardapio.objects.filter(data__range=(inicio, fim))
        .select_related("foto")
        .prefetch_related(Prefetch("itens", itens))
        .order_by("data", "refeicao")
    )
    return [
        {
            "data": cardapio.data.isoformat(),
            "refeicao": cardapio.refeicao,
            "foto": f"{cardapio.foto.resumo}.jpg" if cardapio.foto else None,
            "itens": [do_cardapio.item.nome for do_cardapio in cardapio.itens.all()],
        }
        for cardapio in cardapios
    ]
