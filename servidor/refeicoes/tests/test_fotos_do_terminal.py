"""Spec 023: entrega das fotos ao terminal. Todos os dados são fictícios.

As imagens são geradas na hora e gravadas só na pasta temporária do teste.
"""

import hashlib
import io

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from PIL import Image

from cardapios.models import Cardapio, Foto
from cardapios.services import incluir_foto
from refeicoes.models import Terminal
from test_receber_registros import DIA, TOKEN, chamar, do_json, terminal_com_token

pytestmark = pytest.mark.django_db

FOTOS = "/api/v1/fotos/"


@pytest.fixture(autouse=True)
def pasta(settings, tmp_path):
    pasta = tmp_path / "raiz" / "fotos"
    pasta.mkdir(parents=True)
    settings.MEDIA_ROOT = pasta
    return pasta


@pytest.fixture(autouse=True)
def terminal():
    return terminal_com_token(TOKEN)


@pytest.fixture
def foto(pasta):
    saida = io.BytesIO()
    Image.new("RGB", (1000, 500), (220, 20, 20)).save(saida, "PNG")
    foto, _ = incluir_foto(descricao="Prato exemplo", conteudo=saida.getvalue())
    return foto


def nome_da(foto):
    return f"{foto.resumo}.jpg"


def baixar(nome, **opcoes):
    return chamar("get", FOTOS + nome, **opcoes)


def imagem(resposta):
    assert resposta.status_code == 200, resposta.status_code
    assert resposta["Content-Type"] == "image/jpeg"
    return resposta.getvalue()


def test_contrato_entrega_a_foto_reduzida_com_o_nome_do_conteudo(foto, pasta):
    resposta = baixar(nome_da(foto))

    conteudo = imagem(resposta)
    assert conteudo == (pasta / nome_da(foto)).read_bytes()
    assert hashlib.sha256(conteudo).hexdigest() == foto.resumo
    assert Image.open(io.BytesIO(conteudo)).size == (800, 400)
    assert resposta["X-Content-Type-Options"] == "nosniff"
    assert not resposta.cookies


def test_contrato_foto_inativa_em_uso_e_entregue(foto, pasta):
    Cardapio.objects.create(data=DIA, refeicao="almoco", foto=foto)
    Foto.objects.update(ativo=False)

    assert imagem(baixar(nome_da(foto))) == (pasta / nome_da(foto)).read_bytes()


# CA-04


RUINS = {
    "vazio": "",
    "nao-existe": f"{'a' * 64}.jpg",
    "sem-extensao": "RESUMO",
    "outra-extensao": "RESUMO.png",
    "maiusculas": "MAIUSCULO.jpg",
    "barra-no-fim": "RESUMO.jpg/",
    "quebra-de-linha": "RESUMO.jpg%0A",
    "caractere-nulo": "RESUMO.jpg%00",
    "arquivo-sem-cadastro": "alheio.jpg",
    "provisorio": ".provisorio-abc",
    "acima": "../segredo.jpg",
    "acima-codificado": "%2e%2e%2fsegredo.jpg",
    "acima-codificado-duas-vezes": "%252e%252e%252fsegredo.jpg",
    "acima-com-barra-invertida": "..%5Csegredo.jpg",
    "vai-e-volta": "../fotos/RESUMO.jpg",
    "subpasta": "x/../RESUMO.jpg",
    "absoluto": "PASTA/RESUMO.jpg",
    "absoluto-codificado": "%2Fetc%2Fpasswd",
}


@pytest.mark.parametrize("ruim", RUINS.values(), ids=RUINS)
def test_ca04_foto_que_nao_existe_ou_nome_com_caminho_da_404(foto, pasta, ruim):
    for outro in (pasta.parent / "segredo.jpg", pasta / "alheio.jpg", pasta / ".provisorio-abc"):
        outro.write_bytes(b"nao pode sair")
    imagem(baixar(nome_da(foto)))  # a rota existe, e a boa sai
    nome = (
        ruim.replace("MAIUSCULO", foto.resumo.upper())
        .replace("RESUMO", foto.resumo)
        .replace("PASTA", str(pasta))
    )

    do_json(baixar(nome), 404)


@pytest.mark.parametrize("sumiu", ["arquivo", "pasta"])
def test_ca04_foto_cujo_arquivo_sumiu_da_404(foto, pasta, sumiu):
    imagem(baixar(nome_da(foto)))
    (pasta / nome_da(foto)).unlink()
    if sumiu == "pasta":
        pasta.rmdir()

    do_json(baixar(nome_da(foto)), 404)


@pytest.mark.parametrize("token", [None, "", "token-ficticio-errado"])
@pytest.mark.parametrize("existe", [True, False], ids=["existe", "nao-existe"])
def test_ca04_sem_token_valido_da_401(foto, token, existe):
    nome = nome_da(foto) if existe else f"{'a' * 64}.jpg"

    do_json(baixar(nome, token=token), 401)


@pytest.mark.parametrize("mudanca", [{"ativo": False}, {"resumo_do_token": ""}])
def test_ca04_token_que_deixou_de_valer_da_401(foto, mudanca):
    imagem(baixar(nome_da(foto)))
    Terminal.objects.update(**mudanca)

    do_json(baixar(nome_da(foto)), 401)


def test_ca04_sessao_do_superusuario_nao_substitui_o_token(foto):
    navegador = Client()
    navegador.force_login(
        get_user_model().objects.create_user(username="pessoa.exemplo", is_superuser=True)
    )

    do_json(baixar(nome_da(foto), token=None, navegador=navegador), 401)


def test_ca04_token_no_endereco_nao_vale(foto):
    do_json(baixar(f"{nome_da(foto)}?token={TOKEN}", token=None), 401)


def test_contrato_so_aceita_get(foto):
    do_json(chamar("post", FOTOS + nome_da(foto)), 405)
