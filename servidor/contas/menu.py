"""Menu da área administrativa. Cada tela nova acrescenta aqui o seu item."""

from typing import NamedTuple

from contas.perfis import ALUNOS, tem_perfil


class ItemDoMenu(NamedTuple):
    nome: str
    url: str
    # Basta ter um. Vazia: só o superusuário. None: qualquer pessoa logada.
    perfis: tuple[str, ...] | None


MENU = [
    ItemDoMenu("Painel", "/", None),
    ItemDoMenu("Cursos e turmas", "/cursos/", (ALUNOS,)),
    ItemDoMenu("Refeitórios", "/refeitorios/", ()),
    ItemDoMenu("Usuários", "/usuarios/", ()),
]


def itens_do_menu(usuario):
    """Só esconde o que a pessoa não pode abrir; quem protege a view é `exige_perfil`."""
    if not usuario.is_active:  # Vale também para o anônimo.
        return []
    return [
        item
        for item in MENU
        if item.perfis is None or tem_perfil(usuario, *item.perfis)
    ]


def _nome_do_perfil(usuario):
    if usuario.is_superuser:
        return "Superusuário"
    return ", ".join(usuario.groups.order_by("name").values_list("name", flat=True))


def _url_aberta(itens, caminho):
    """`/alunos/importar/` destaca `/alunos/`. O painel só se destaca nele mesmo."""
    urls = [
        item.url
        for item in itens
        if caminho == item.url or (item.url != "/" and caminho.startswith(item.url))
    ]
    return max(urls, key=len, default=None)


def contexto(request):
    """Processador de contexto: o que `base.html` precisa em toda página."""
    itens = itens_do_menu(request.user)
    return {
        "itens_do_menu": itens,
        "url_aberta_no_menu": _url_aberta(itens, request.path),
        "nome_do_perfil": _nome_do_perfil(request.user),
    }
