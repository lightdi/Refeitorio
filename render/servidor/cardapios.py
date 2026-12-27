"""Cardápios fictícios do almoço, desta semana e da próxima. Roda a cada subida.

Só preenche dia vazio: o que alguém cadastrou ou mudou fica como está.
"""

from datetime import timedelta
from pathlib import Path

from cadastros.services import RegraDeCadastro
from cardapios.models import Cardapio, Item
from cardapios.services import dias_da_semana, incluir_foto, salvar_cardapio
from django.utils import timezone
from refeicoes.models import Refeicao

# Os mesmos do protótipo em docs/tela-aluno/. O principal do dia vem primeiro.
PRATOS = [
    ("segunda", ["Carne suína", "Salada", "Batata doce", "Feijão carioca", "Arroz refogado", "Suco"]),
    ("terca", ["Carne moída", "Salada", "Arroz", "Macarrão", "Feijão macaça", "Fruta"]),
    ("quarta", ["Frango assado", "Salada", "Batata doce", "Arroz refogado", "Feijão carioca", "Suco"]),
    ("quinta", ["Bife acebolado", "Salada", "Feijão carioca", "Arroz", "Macarrão", "Fruta"]),
    ("sexta", ["Frango cozido", "Salada", "Feijão macaça", "Arroz", "Farofa", "Suco"]),
]


def item(nome, principal):
    # O nome é único sem diferenciar maiúsculas de minúsculas.
    objeto, _ = Item.objects.get_or_create(
        nome__iexact=nome, defaults={"nome": nome, "principal": principal}
    )
    return objeto.pk


prontos = []
for dia, nomes in PRATOS:
    conteudo = Path(f"/render/pratos/{dia}.jpg").read_bytes()
    # Os arquivos somem quando o serviço dorme: incluir de novo os devolve ao disco.
    foto, _ = incluir_foto(descricao=nomes[0], conteudo=conteudo)
    prontos.append((foto.pk, [item(nome, n == 0) for n, nome in enumerate(nomes)]))

hoje = timezone.localdate()
criados = 0
for data in dias_da_semana(hoje) + dias_da_semana(hoje + timedelta(days=7)):
    if Cardapio.objects.filter(data=data, refeicao=Refeicao.ALMOCO).exists():
        continue
    # Sábado e domingo também, para dar para testar em qualquer dia.
    foto, itens = prontos[data.weekday() % len(prontos)]
    try:
        salvar_cardapio(data, Refeicao.ALMOCO, itens=itens, foto=foto, versao="")
        criados += 1
    except RegraDeCadastro as erro:  # Item que alguém deixou inativo.
        print(f"Cardápio fictício de {data:%d/%m} não criado: {erro}")
print(f"Cardápios fictícios criados: {criados}.")
