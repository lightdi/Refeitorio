"""Menu da área administrativa. Cada tela nova acrescenta aqui o seu item."""

from collections.abc import Callable
from typing import NamedTuple

from contas.perfis import ALUNOS, CARDAPIO, tem_perfil
from refeicoes.sem_data import ha_pendencia


class ItemDoMenu(NamedTuple):
    nome: str
    url: str
    # Basta ter um. Vazia: só o superusuário. None: qualquer pessoa logada.
    perfis: tuple[str, ...] | None
    # Outros endereços da mesma tela, que também destacam o item.
    outras_urls: tuple[str, ...] = ()
    # Se houver, o item só aparece quando ela responde sim. Só roda para quem tem o perfil.
    aparece_se: Callable[[], bool] | None = None


MENU = [
    ItemDoMenu("Painel", "/", None),
    ItemDoMenu("Cardápio", "/cardapio/", (CARDAPIO,)),
    ItemDoMenu("Alunos", "/alunos/", (ALUNOS,)),
    ItemDoMenu("Cursos e turmas", "/cursos/", (ALUNOS,), ("/turmas/",)),
    ItemDoMenu("Relatórios", "/relatorios/", (CARDAPIO, ALUNOS)),
    ItemDoMenu("Quem almoçou", "/almocos/", (ALUNOS,)),
    ItemDoMenu(
        "Almoços sem data", "/almocos-sem-data/", (ALUNOS,), aparece_se=ha_pendencia
    ),
    ItemDoMenu("Refeitórios", "/refeitorios/", ()),
    ItemDoMenu("Usuários", "/usuarios/", ()),
    ItemDoMenu("Terminais", "/terminais/", ()),
]


def itens_do_menu(usuario):
    """Só esconde o que a pessoa não pode abrir; quem protege a view é `exige_perfil`."""
    if not usuario.is_active:  # Vale também para o anônimo.
        return []
    return [
        item
        for item in MENU
        if (item.perfis is None or tem_perfil(usuario, *item.perfis))
        and (item.aparece_se is None or item.aparece_se())
    ]


def _nome_do_perfil(usuario):
    if usuario.is_superuser:
        return "Superusuário"
    return ", ".join(usuario.groups.order_by("name").values_list("name", flat=True))


def _url_aberta(itens, caminho):
    """`/alunos/importar/` destaca `/alunos/`. O painel só se destaca nele mesmo."""
    achadas = [
        (len(url), item.url)
        for item in itens
        for url in (item.url, *item.outras_urls)
        if caminho == url or (url != "/" and caminho.startswith(url))
    ]
    return max(achadas)[1] if achadas else None


def contexto(request):
    """Processador de contexto: o que `base.html` precisa em toda página."""
    itens = itens_do_menu(request.user)
    return {
        "itens_do_menu": itens,
        "url_aberta_no_menu": _url_aberta(itens, request.path),
        "nome_do_perfil": _nome_do_perfil(request.user),
    }
