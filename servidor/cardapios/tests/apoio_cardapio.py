"""Apoio aos testes do spec 030: relógio, dados fictícios e leitura das páginas."""

import hashlib
import re
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client
from django.utils import timezone

from cardapios.models import Cardapio, Foto, Item, ItemDoCardapio

TELA = "/cardapio/"
COPIAR = "/cardapio/copiar/"
FORTALEZA = ZoneInfo("America/Fortaleza")

# A semana da imagem de referência. "Hoje" é a quarta.
SEGUNDA, TERCA, QUARTA, QUINTA, SEXTA, SABADO, DOMINGO = (
    date(2026, 12, 14) + timedelta(days=n) for n in range(7)
)
SEMANA = timedelta(days=7)


@pytest.fixture
def relogio(monkeypatch):
    """Acerta a hora do sistema, que continua andando a partir dela."""
    de_verdade = timezone.now

    def acertar(*partes):
        atraso = datetime(*partes, tzinfo=FORTALEZA) - de_verdade()
        monkeypatch.setattr(timezone, "now", lambda: de_verdade() + atraso)

    return acertar


@pytest.fixture(autouse=True)
def hoje_e_quarta(relogio, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    relogio(2026, 12, 16, 10, 0)


def cliente(*grupos, superusuario=False, login="pessoa.exemplo", **opcoes):
    usuario = get_user_model().objects.create_user(
        username=login, is_superuser=superusuario
    )
    usuario.groups.set([Group.objects.get(name=nome) for nome in grupos])
    navegador = Client(**opcoes)
    navegador.force_login(usuario)
    return navegador


@pytest.fixture
def navegador():
    return cliente("Cardápio")


# Dados


def criar_item(nome, ativo=True):
    return Item.objects.get_or_create(nome=nome, defaults={"ativo": ativo})[0]


def criar_itens(*nomes):
    return [criar_item(nome) for nome in nomes]


def criar_foto(descricao, ativo=True):
    resumo = hashlib.sha256(descricao.encode()).hexdigest()
    return Foto.objects.create(
        arquivo=f"{resumo}.jpg", descricao=descricao, resumo=resumo, ativo=ativo
    )


def criar_cardapio(data, *itens, refeicao="almoco", foto=None):
    """`itens` são nomes ou itens já criados."""
    cardapio = Cardapio.objects.create(data=data, refeicao=refeicao, foto=foto)
    for ordem, item in enumerate(itens, start=1):
        if isinstance(item, str):
            item = criar_item(item)
        ItemDoCardapio.objects.create(cardapio=cardapio, item=item, ordem=ordem)
    return cardapio


def gravado(data, refeicao="almoco"):
    """Os nomes em ordem e a descrição da foto. None se o dia não tem cardápio."""
    cardapio = Cardapio.objects.filter(data=data, refeicao=refeicao).first()
    if cardapio is None:
        return None
    nomes = cardapio.itens.order_by("ordem").values_list("item__nome", flat=True)
    return list(nomes), cardapio.foto and cardapio.foto.descricao


def retrato():
    """Tudo o que está nos cardápios, com a hora da última mudança."""
    return [
        (c.data, c.refeicao, c.foto_id, c.alterado_em)
        + tuple(c.itens.order_by("ordem").values_list("ordem", "item_id"))
        for c in Cardapio.objects.order_by("data", "refeicao")
    ]


# Página

SEM_FIM = {"area", "br", "col", "hr", "img", "input", "link", "meta", "source", "wbr"}


class Elemento:
    def __init__(self, tag, atributos=(), pai=None):
        self.tag, self.atributos, self.pai = tag, dict(atributos), pai
        self.partes = []

    def __getitem__(self, nome):
        return self.atributos.get(nome) or ""

    def __contains__(self, nome):
        return nome in self.atributos

    def todos(self):
        """Ele e os de dentro, na ordem da página. Molde de JavaScript não conta."""
        yield self
        for parte in self.partes:
            if isinstance(parte, Elemento) and parte.tag != "template":
                yield from parte.todos()

    def acima(self):
        elemento = self.pai
        while elemento:
            yield elemento
            elemento = elemento.pai

    @property
    def texto(self):
        pedacos = (
            parte.texto if isinstance(parte, Elemento) else parte
            for parte in self.partes
            if not (
                isinstance(parte, Elemento)
                and parte.tag in ("script", "style", "template")
            )
        )
        return " ".join(" ".join(pedacos).split())

    @property
    def links(self):
        return [e["href"] for e in self.todos() if e.tag == "a" and "href" in e]


class Pagina(HTMLParser):
    def __init__(self, resposta):
        super().__init__()
        assert resposta.status_code == 200, f"respondeu {resposta.status_code}"
        self.raiz = self.atual = Elemento("raiz")
        self.feed(resposta.content.decode())

    def handle_starttag(self, tag, attrs):
        novo = Elemento(tag, attrs, self.atual)
        self.atual.partes.append(novo)
        if tag not in SEM_FIM:
            self.atual = novo

    def handle_startendtag(self, tag, attrs):
        self.atual.partes.append(Elemento(tag, attrs, self.atual))

    def handle_endtag(self, tag):
        elemento = self.atual
        while elemento and elemento.tag != tag:
            elemento = elemento.pai
        if elemento:
            self.atual = elemento.pai

    def handle_data(self, data):
        self.atual.partes.append(data)

    @property
    def texto(self):
        return self.raiz.texto

    @property
    def links(self):
        return self.raiz.links

    @property
    def menu(self):
        """Nome e endereço de cada item do menu."""
        (menu,) = [e for e in self.raiz.todos() if e.tag == "nav" and e["class"] == "menu"]
        return {e.texto: e["href"] for e in menu.todos() if e.tag == "a"}

    @property
    def avisos(self):
        return [e.texto for e in self.raiz.todos() if "alert" in e["class"].split()]

    @property
    def dias(self):
        """O quadro de cada dia, que tem `id="dia-AAAA-MM-DD"`."""
        return {
            date.fromisoformat(e["id"].removeprefix("dia-")): e
            for e in self.raiz.todos()
            if e["id"].startswith("dia-")
        }

    def formulario(self, rota):
        """O que o formulário enviaria. None se ele não está na página."""
        achados = [
            e
            for e in self.raiz.todos()
            if e.tag == "form"
            and re.fullmatch(rota, urlsplit(e["action"]).path)
            and e["method"].lower() == "post"
        ]
        assert len(achados) <= 1
        return Formulario(self.raiz, achados[0]) if achados else None

    def edicao(self, data=None, refeicao="almoco"):
        return self.formulario(endereco(data, refeicao) if data else SALVAR)


SALVAR = r"/cardapio/\d+-\d+-\d+/[a-z]+/"


class Formulario:
    def __init__(self, raiz, elemento):
        self.elemento = elemento
        self.campos = {}
        for e in raiz.todos():
            if e.tag not in ("input", "select", "textarea") or "disabled" in e:
                continue
            dono = e["form"] == elemento["id"] if "form" in e else elemento in e.acima()
            if not dono or not e["name"]:
                continue
            if e["type"] in ("radio", "checkbox") and "checked" not in e:
                continue
            valores = [e["value"]]
            if e.tag == "select":
                opcoes = [o for o in e.todos() if o.tag == "option"]
                marcadas = [o for o in opcoes if "selected" in o]
                valores = [o["value"] for o in marcadas or opcoes[:1]]
            self.campos.setdefault(e["name"], []).extend(valores)

    @property
    def itens(self):
        return [int(valor) for valor in self.campos.get("itens", []) if valor]

    @property
    def foto(self):
        valores = [valor for valor in self.campos.get("foto", []) if valor]
        assert len(valores) <= 1
        return int(valores[0]) if valores else None

    @property
    def versao(self):
        (versao,) = self.campos["versao"]
        return versao


def abrir(navegador, **parametros):
    return Pagina(navegador.get(TELA, parametros))


def editar(navegador, data, refeicao="almoco"):
    """A página com a edição do dia aberta."""
    return abrir(navegador, semana=str(data), refeicao=refeicao, dia=str(data))


def endereco(data, refeicao="almoco"):
    return f"{TELA}{data}/{refeicao}/"


def salvar(navegador, data, itens, foto=None, versao=None, refeicao="almoco"):
    """Sem `versao`, usa a da tela. `itens` são objetos ou o texto a enviar."""
    if versao is None:
        versao = editar(navegador, data, refeicao).edicao(data, refeicao).versao
    return navegador.post(
        endereco(data, refeicao),
        {
            "itens": [getattr(item, "pk", item) for item in itens],
            "foto": getattr(foto, "pk", foto) or "",
            "versao": versao,
        },
    )


def excluir(navegador, data, versao=None, refeicao="almoco"):
    if versao is None:
        versao = editar(navegador, data, refeicao).edicao(data, refeicao).versao
    return navegador.post(f"{endereco(data, refeicao)}excluir/", {"versao": versao})


def copiar(navegador, semana, refeicao="almoco"):
    return navegador.post(COPIAR, {"semana": str(semana), "refeicao": refeicao})


def confere_volta(resposta):
    """Deu certo: volta para a semana. Devolve o endereço."""
    assert resposta.status_code == 302, f"respondeu {resposta.status_code}"
    destino = resposta["Location"]
    assert urlsplit(destino).path == TELA
    return destino


def parametros(link):
    return {nome: valores[0] for nome, valores in parse_qs(urlsplit(link).query).items()}


def aparecem_nesta_ordem(texto, *nomes):
    lugares = [texto.find(nome) for nome in nomes]
    return -1 not in lugares and lugares == sorted(lugares)
