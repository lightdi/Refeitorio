"""Spec 029: envio, edição e entrega das fotos. Todos os dados são fictícios.

As imagens são geradas na hora e gravadas só na pasta temporária do teste. O CA-05
(contêiner recriado) é conferido à mão.
"""

import hashlib
import html
import io
import os
import re
import resource
import struct
import subprocess
import sys
import threading
import time
import zlib
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection, transaction
from django.test import Client
from django.utils.html import strip_tags
from PIL import Image, ImageCms, PngImagePlugin

from cardapios.models import Foto

pytestmark = pytest.mark.django_db

LISTA = "/cardapio/fotos/"
NOVA = "/cardapio/fotos/nova/"
ROTAS = [LISTA, NOVA, "/cardapio/fotos/{id}/"]
SERVIDOR = Path(__file__).resolve().parents[2]

MB = 1024 * 1024
LIMITE = 10 * MB
SEGUNDOS_DO_ENVIO = 20
CRESCIMENTO_MAXIMO = 100 * MB
# Teto de um processo à parte, como o da importação: 512 MB, com a folga da medição.
MEMORIA_DO_LEITOR = 600 * MB

VERMELHO, VERDE, AZUL, AMARELO = (220, 20, 20), (20, 200, 20), (20, 20, 220), (220, 220, 20)
BRANCO, PRETO = (255, 255, 255), (0, 0, 0)

ORIENTACAO, GPS = 0x0112, 0x8825
SEGREDO = b"LOCAL-FICTICIO"


@pytest.fixture(autouse=True)
def pasta(settings, tmp_path):
    """Numa pasta só dela, para se ver o que for gravado ao lado."""
    pasta = tmp_path / "raiz" / "fotos"
    pasta.mkdir(parents=True)
    settings.MEDIA_ROOT = pasta
    return pasta


def cliente(*grupos, superusuario=False, **opcoes):
    usuario = get_user_model().objects.create_user(
        username="pessoa.exemplo", is_superuser=superusuario
    )
    usuario.groups.set([Group.objects.get(name=nome) for nome in grupos])
    navegador = Client(**opcoes)
    navegador.force_login(usuario)
    return navegador


@pytest.fixture
def cardapio():
    return cliente("Cardápio")


# Imagens


def em_bytes(imagem, formato="PNG", **opcoes):
    saida = io.BytesIO()
    imagem.save(saida, formato, **opcoes)
    return saida.getvalue()


def lisa(cor=VERMELHO, tamanho=(60, 40), modo="RGB"):
    return Image.new(modo, tamanho, cor)


def quadrantes(largura, altura):
    """Vermelho e verde em cima, azul e amarelo embaixo."""
    imagem = Image.new("RGB", (largura, altura), VERMELHO)
    meio_x, meio_y = largura // 2, altura // 2
    imagem.paste(VERDE, (meio_x, 0, largura, meio_y))
    imagem.paste(AZUL, (0, meio_y, meio_x, altura))
    imagem.paste(AMARELO, (meio_x, meio_y, largura, altura))
    return imagem


# Como a câmera grava a imagem para que, com a orientação, ela apareça direita.
DEITAR = {
    1: None,
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_90,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_270,
}


def exif(orientacao=1):
    dados = Image.Exif()
    dados[ORIENTACAO] = orientacao
    dados[0x010F] = SEGREDO.decode()
    # Coordenadas inventadas.
    dados.get_ifd(GPS).update({1: "S", 2: (1.0, 2.0, 3.0), 3: "W", 4: (4.0, 5.0, 6.0)})
    return dados


def foto_da_camera(direita, orientacao, formato="JPEG", **opcoes):
    deitar = DEITAR[orientacao]
    gravada = direita if deitar is None else direita.transpose(deitar)
    if formato == "JPEG":
        opcoes = {"quality": 90, "comment": SEGREDO, **opcoes}
    return em_bytes(gravada, formato, exif=exif(orientacao), **opcoes)


def pedaco(tipo, dados=b""):
    conferencia = struct.pack(">I", zlib.crc32(tipo + dados))
    return struct.pack(">I", len(dados)) + tipo + dados + conferencia


def png_montado(largura, altura, linhas, *extras):
    """PNG de 1 bit, sem criar a imagem na memória. `linhas` pode ser menor que `altura`."""
    compressor = zlib.compressobj(9)
    linha = b"\0" * (1 + (largura + 7) // 8)
    dados = b"".join(compressor.compress(linha) for _ in range(linhas)) + compressor.flush()
    return (
        b"\x89PNG\r\n\x1a\n"
        + pedaco(b"IHDR", struct.pack(">IIBBBBB", largura, altura, 1, 0, 0, 0, 0))
        + b"".join(extras)
        + pedaco(b"IDAT", dados)
        + pedaco(b"IEND")
    )


def jpeg_que_diz_ser_enorme():
    conteudo = bytearray(em_bytes(lisa(), "JPEG"))
    inicio = conteudo.index(b"\xff\xc0")
    struct.pack_into(">HH", conteudo, inicio + 5, 65000, 65000)
    return bytes(conteudo)


def completar(conteudo, tamanho):
    """Depois do fim da imagem, os leitores ignoram o que vier."""
    return conteudo.ljust(tamanho, b"\0")


# Envio e conferência


def corpo(nome, conteudo, tipo="image/jpeg", descricao="Prato exemplo"):
    """Montado à mão: o cliente de teste do Django tiraria o caminho do nome."""
    limite = "limite-ficticio"
    cabecalho = (
        f'--{limite}\r\nContent-Disposition: form-data; name="descricao"\r\n\r\n'
        f'{descricao}\r\n--{limite}\r\nContent-Disposition: form-data; name="arquivo"; '
        f'filename="{nome}"\r\nContent-Type: {tipo}\r\n\r\n'
    )
    return {
        "data": cabecalho.encode() + conteudo + f"\r\n--{limite}--\r\n".encode(),
        "content_type": f"multipart/form-data; boundary={limite}",
    }


def enviar(navegador, conteudo, descricao="Prato exemplo", nome="foto.jpg", **opcoes):
    pedido = corpo(nome, conteudo, descricao=descricao, **opcoes)
    return navegador.post(NOVA, **pedido)


def arquivos(pasta):
    """Tudo o que há na raiz do teste, inclusive fora da pasta das fotos."""
    raiz = pasta.parent
    return sorted(str(a.relative_to(raiz)) for a in raiz.rglob("*") if not a.is_dir())


def pagina(resposta):
    assert resposta.status_code == 200
    return html.unescape(resposta.content.decode())


def erros(resposta):
    """Só as mensagens de recusa, sem a ajuda do campo, que também cita os limites."""
    achados = re.findall(
        r'(?s)<ul[^>]*class="[^"]*errorlist.*?</ul>|<div[^>]*class="[^"]*alert-danger.*?</div>',
        pagina(resposta),
    )
    return " ".join(strip_tags(achado) for achado in achados).strip()


def avisos(resposta):
    achados = re.findall(r'(?s)<div[^>]*class="alert .*?</div>', pagina(resposta))
    return " ".join(strip_tags(achado) for achado in achados).lower()


def confere_volta_a_lista(resposta):
    assert resposta.status_code == 302, erros(resposta)
    assert urlsplit(resposta["Location"]).path == LISTA


def confere_recusa(resposta, pasta):
    mensagem = erros(resposta)
    assert mensagem
    assert not Foto.objects.exists()
    assert arquivos(pasta) == []
    return mensagem


def gravada(pasta):
    """Confere a única foto que existe e devolve a imagem gravada."""
    foto = Foto.objects.get()
    assert arquivos(pasta) == [f"fotos/{foto.resumo}.jpg"]
    assert foto.arquivo.name == f"{foto.resumo}.jpg"
    conteudo = (pasta / foto.arquivo.name).read_bytes()
    assert hashlib.sha256(conteudo).hexdigest() == foto.resumo
    imagem = Image.open(io.BytesIO(conteudo))
    imagem.load()
    assert (imagem.format, imagem.mode) == ("JPEG", "RGB")
    return imagem


def enviar_e_abrir(navegador, pasta, conteudo, **opcoes):
    confere_volta_a_lista(enviar(navegador, conteudo, **opcoes))
    return gravada(pasta)


def parecida(cor, esperada, folga=12):
    return all(abs(a - b) <= folga for a, b in zip(cor, esperada, strict=True))


def confere_quadrantes(imagem):
    largura, altura = imagem.size
    for x, y, cor in [(1, 1, VERMELHO), (3, 1, VERDE), (1, 3, AZUL), (3, 3, AMARELO)]:
        achada = imagem.getpixel((largura * x // 4, altura * y // 4))
        assert parecida(achada, cor), (x, y, achada)


def confere_sem_metadados(pasta):
    """Só ficam os blocos que a imagem precisa. APP0 e APP14 dizem só como ler as cores."""
    conteudo = next(pasta.iterdir()).read_bytes()
    assert SEGREDO not in conteudo
    assert conteudo.endswith(b"\xff\xd9")
    posicao, extras = 2, set()
    while conteudo[posicao + 1] != 0xDA:
        marca, tamanho = struct.unpack_from(">xBH", conteudo, posicao)
        if marca == 0xFE or 0xE0 <= marca <= 0xEF:
            extras.add(marca)
        posicao += 2 + tamanho
    assert extras <= {0xE0, 0xEE}


# CA-01: reduzida, direita e sem metadados


def test_ca01_foto_de_4000_px_com_local_fica_com_800_direita_e_sem_metadados(cardapio, pasta):
    # Deitada no arquivo (4000 x 3000), em pé na tela.
    conteudo = foto_da_camera(quadrantes(3000, 4000), 6)
    assert Image.open(io.BytesIO(conteudo)).size == (4000, 3000)

    imagem = enviar_e_abrir(cardapio, pasta, conteudo)

    assert imagem.width == 800
    assert imagem.height in (1066, 1067)
    confere_quadrantes(imagem)
    confere_sem_metadados(pasta)


@pytest.mark.parametrize("orientacao", DEITAR)
def test_ca01_as_oito_orientacoes_ficam_direitas(cardapio, pasta, orientacao):
    conteudo = foto_da_camera(quadrantes(160, 96), orientacao)

    imagem = enviar_e_abrir(cardapio, pasta, conteudo)

    assert imagem.size == (160, 96)
    confere_quadrantes(imagem)
    confere_sem_metadados(pasta)


@pytest.mark.parametrize("formato", ["PNG", "WEBP"])
def test_ca01_png_e_webp_tambem_perdem_os_metadados(cardapio, pasta, formato):
    opcoes = {"icc_profile": SEGREDO}
    if formato == "PNG":
        opcoes["pnginfo"] = PngImagePlugin.PngInfo()
        opcoes["pnginfo"].add_text("Comment", SEGREDO.decode())
    else:
        opcoes |= {"xmp": SEGREDO, "quality": 95}
    conteudo = foto_da_camera(quadrantes(160, 96), 6, formato, **opcoes)

    imagem = enviar_e_abrir(cardapio, pasta, conteudo, nome="foto.bin")

    assert imagem.size == (160, 96)
    confere_quadrantes(imagem)
    confere_sem_metadados(pasta)


@pytest.mark.parametrize(
    ("enviado", "esperado"),
    [
        ((1600, 900), (800, 450)),
        ((801, 801), (800, 800)),
        ((800, 1200), (800, 1200)),
        ((799, 300), (799, 300)),
        ((1, 1), (1, 1)),
        ((4000, 1), (800, 1)),
    ],
    ids=str,
)
def test_ca01_so_reduz_a_largura_e_nunca_aumenta(cardapio, pasta, enviado, esperado):
    imagem = enviar_e_abrir(cardapio, pasta, em_bytes(lisa(tamanho=enviado)))

    assert imagem.size == esperado


# Formatos e cores


@pytest.mark.parametrize("formato", ["JPEG", "PNG", "WEBP"])
@pytest.mark.parametrize("nome", ["foto.jpg", "foto.txt", "foto"])
def test_contrato_vale_o_conteudo_e_nao_o_nome_nem_o_tipo(cardapio, pasta, formato, nome):
    conteudo = em_bytes(lisa(), formato)

    imagem = enviar_e_abrir(cardapio, pasta, conteudo, nome=nome, tipo="text/plain")

    assert parecida(imagem.getpixel((30, 20)), VERMELHO)


def test_contrato_jpeg_de_celular_com_segunda_imagem_e_aceito(cardapio, pasta):
    """Muitos celulares gravam um JPEG com outra imagem dentro, que o Pillow chama de MPO."""
    conteudo = em_bytes(
        lisa(VERMELHO), "MPO", save_all=True, append_images=[lisa(AZUL)]
    )
    assert Image.open(io.BytesIO(conteudo)).format == "MPO"

    imagem = enviar_e_abrir(cardapio, pasta, conteudo)

    assert parecida(imagem.getpixel((30, 20)), VERMELHO)
    confere_sem_metadados(pasta)


def test_contrato_jpeg_em_cmyk_vira_rgb_com_a_mesma_cor(cardapio, pasta):
    conteudo = em_bytes(lisa((0, 255, 255, 0), modo="CMYK"), "JPEG", quality=95)

    imagem = enviar_e_abrir(cardapio, pasta, conteudo)

    assert parecida(imagem.getpixel((30, 20)), (255, 0, 0), folga=20)


@pytest.mark.parametrize(("valor", "tom"), [(0, 0), (32768, 128), (65535, 255)])
def test_contrato_png_de_16_bits_mantem_o_tom(cardapio, pasta, valor, tom):
    conteudo = em_bytes(lisa(valor, modo="I;16"))
    assert conteudo[24] == 16  # bits por ponto, no cabeçalho do PNG

    imagem = enviar_e_abrir(cardapio, pasta, conteudo)

    assert parecida(imagem.getpixel((30, 20)), (tom, tom, tom))


def transparente(modo):
    """Metade esquerda transparente, com preto por baixo. Metade direita vermelha."""
    imagem = lisa((0, 0, 0, 0), modo="RGBA")
    imagem.paste((*VERMELHO, 255), (30, 0, 60, 40))
    if modo == "WEBP":
        return em_bytes(imagem, "WEBP", lossless=True, exact=True)
    if modo == "LA":
        return em_bytes(imagem.convert("LA"))
    if modo == "P":
        paleta = lisa(0, modo="P")
        paleta.putpalette([*PRETO, *VERMELHO])
        paleta.paste(1, (30, 0, 60, 40))
        return em_bytes(paleta, transparency=0)
    if modo == "RGB":
        return em_bytes(imagem.convert("RGB"), transparency=PRETO)
    return em_bytes(imagem)


@pytest.mark.parametrize("modo", ["RGBA", "LA", "P", "RGB", "WEBP"])
def test_contrato_transparencia_vira_fundo_branco(cardapio, pasta, modo):
    imagem = enviar_e_abrir(cardapio, pasta, transparente(modo))

    assert parecida(imagem.getpixel((8, 20)), BRANCO)
    assert not parecida(imagem.getpixel((52, 20)), BRANCO, folga=60)


def perfil_com_vermelho_e_verde_trocados():
    """O sRGB com as duas cores trocadas: o vermelho dele é o verde de verdade."""
    perfil = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    assert perfil.count(b"rXYZ") == perfil.count(b"gXYZ") == 1
    return perfil.replace(b"rXYZ", b"----").replace(b"gXYZ", b"rXYZ").replace(b"----", b"gXYZ")


@pytest.mark.parametrize(
    ("formato", "modo"),
    [("JPEG", "RGB"), ("PNG", "RGB"), ("PNG", "P"), ("PNG", "RGBA"), ("WEBP", "RGB"), ("WEBP", "RGBA")],
)
def test_contrato_cores_sao_convertidas_para_srgb_antes_de_tirar_o_perfil(
    cardapio, pasta, formato, modo
):
    imagem = lisa(VERMELHO)
    if modo == "RGBA":
        imagem.putalpha(255)
        imagem.paste((0, 0, 0, 0), (0, 0, 30, 40))
    # Paleta da própria imagem: a padrão trocaria o vermelho pelo tom mais próximo dela.
    imagem = imagem.quantize(4) if modo == "P" else imagem.convert(modo)
    opcoes = {"JPEG": {"quality": 95}, "PNG": {}, "WEBP": {"lossless": True}}[formato]
    conteudo = em_bytes(
        imagem, formato, icc_profile=perfil_com_vermelho_e_verde_trocados(), **opcoes
    )
    assert Image.open(io.BytesIO(conteudo)).info["icc_profile"]

    gravado = enviar_e_abrir(cardapio, pasta, conteudo)

    assert parecida(gravado.getpixel((52, 20)), (20, 220, 20))
    if modo == "RGBA":
        assert parecida(gravado.getpixel((8, 20)), BRANCO)
    confere_sem_metadados(pasta)


@pytest.mark.parametrize("formato", ["PNG", "WEBP"])
def test_contrato_de_imagem_animada_vale_o_primeiro_quadro(cardapio, pasta, formato):
    quadros = {"save_all": True, "append_images": [lisa(AZUL), lisa(VERDE)], "duration": 50}
    conteudo = em_bytes(lisa(VERMELHO), formato, **quadros)
    assert Image.open(io.BytesIO(conteudo)).n_frames == 3

    imagem = enviar_e_abrir(cardapio, pasta, conteudo)

    assert parecida(imagem.getpixel((30, 20)), VERMELHO)


# CA-02: arquivo recusado


def cortada(formato):
    """Ruído, para não caber num bloco só: falta mesmo parte da imagem."""
    conteudo = em_bytes(Image.effect_noise((200, 200), 80), formato)
    return conteudo[: len(conteudo) // 2]


NAO_SAO_FOTOS = {
    "texto": lambda: b"isto nao e uma imagem",
    "html": lambda: b"<!doctype html><script>alert(1)</script>",
    "svg": lambda: b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>',
    "gif": lambda: em_bytes(lisa(), "GIF"),
    "bmp": lambda: em_bytes(lisa(), "BMP"),
    "tiff": lambda: em_bytes(lisa(), "TIFF"),
    "so-a-assinatura-png": lambda: b"\x89PNG\r\n\x1a\n",
    "so-a-assinatura-jpeg": lambda: b"\xff\xd8\xff",
    "png-cortado": lambda: cortada("PNG"),
    "jpeg-cortado": lambda: cortada("JPEG"),
    "webp-cortado": lambda: cortada("WEBP"),
}


@pytest.mark.parametrize("caso", NAO_SAO_FOTOS)
def test_ca02_o_que_nao_e_foto_e_recusado_com_mensagem(cardapio, pasta, caso):
    resposta = enviar(cardapio, NAO_SAO_FOTOS[caso](), descricao="Descrição digitada")

    mensagem = confere_recusa(resposta, pasta)
    assert re.search(r"imagem|foto|jpeg", mensagem, re.IGNORECASE)
    assert "Descrição digitada" in pagina(resposta)


def test_ca02_sem_arquivo_ou_com_arquivo_vazio_e_recusado(cardapio, pasta):
    confere_recusa(cardapio.post(NOVA, {"descricao": "Prato exemplo"}), pasta)
    confere_recusa(enviar(cardapio, b""), pasta)


def test_ca02_arquivo_de_10_mb_e_aceito(cardapio, pasta):
    enviar_e_abrir(cardapio, pasta, completar(em_bytes(lisa(), "JPEG"), LIMITE))

    confere_sem_metadados(pasta)


def test_ca02_arquivo_com_mais_de_10_mb_e_recusado(cardapio, pasta):
    conteudo = completar(em_bytes(lisa(), "JPEG"), LIMITE + 1)

    mensagem = confere_recusa(enviar(cardapio, conteudo), pasta)

    assert re.search(r"10\s*MB", mensagem)


def test_ca02_imagem_de_40_megapixels_e_aceita(cardapio, pasta):
    imagem = enviar_e_abrir(cardapio, pasta, png_montado(8000, 5000, 5000))

    assert imagem.size == (800, 500)


@contextmanager
def gasto_limitado():
    """Mede o pico de memória deste processo e o dos que ele abrir, e o tempo."""

    def memoria(campo):
        situacao = Path("/proc/self/status").read_text()
        return int(re.search(rf"{campo}:\s+(\d+)", situacao).group(1)) * 1024

    Path("/proc/self/clear_refs").write_text("5")  # o pico volta ao uso atual
    antes, inicio = memoria("VmRSS"), time.monotonic()
    yield
    assert time.monotonic() - inicio < SEGUNDOS_DO_ENVIO
    assert memoria("VmHWM") - antes < CRESCIMENTO_MAXIMO
    filhos = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024
    assert filhos < MEMORIA_DO_LEITOR


PIXELS_DEMAIS = {
    "um-a-mais": lambda: png_montado(8001, 5000, 5000),
    "bomba-png": lambda: png_montado(30_000, 30_000, 30_000),
    "png-que-diz-ser-enorme": lambda: png_montado(2**31 - 1, 2**31 - 1, 0),
    "jpeg-que-diz-ser-enorme": jpeg_que_diz_ser_enorme,
}


@pytest.mark.parametrize("caso", PIXELS_DEMAIS)
def test_ca02_pixels_demais_e_recusado_sem_gastar_memoria(cardapio, pasta, caso):
    conteudo = PIXELS_DEMAIS[caso]()
    assert len(conteudo) < LIMITE

    with gasto_limitado():
        resposta = enviar(cardapio, conteudo)

    assert re.search(r"40\s*mega", confere_recusa(resposta, pasta), re.IGNORECASE)


ESTRANHAS = {
    # Texto comprimido de 50 MB dentro de um PNG pequeno.
    "texto-que-incha": lambda: png_montado(
        8, 8, 8, pedaco(b"zTXt", b"Comment\0\0" + zlib.compress(b"\0" * 50 * MB))
    ),
    # Dentro dos 40 megapixels, mas o JPEG só vai até 65.535 de altura.
    "alta-demais-para-jpeg": lambda: png_montado(600, 66_000, 66_000),
}


@pytest.mark.parametrize("caso", ESTRANHAS)
def test_ca02_imagem_estranha_nao_da_erro_500_nem_gasta_memoria(cardapio, pasta, caso):
    """O spec não diz se aceita. Se aceitar, grava direito; se recusar, avisa."""
    conteudo = ESTRANHAS[caso]()

    with gasto_limitado():
        resposta = enviar(cardapio, conteudo)

    if Foto.objects.exists():
        confere_volta_a_lista(resposta)
        gravada(pasta)
    else:
        confere_recusa(resposta, pasta)


@pytest.mark.parametrize("sinal", ["KILL", "XCPU"], ids=["memoria", "tempo"])
def test_ca02_leitura_morta_pelo_sistema_diz_que_a_foto_e_pesada_demais(
    cardapio, pasta, monkeypatch, tmp_path, sinal
):
    """No lugar do Python que lê a foto, um programa que morre pelo mesmo sinal."""
    leitor = tmp_path / "leitor-que-morre"
    leitor.write_text(f"#!/bin/sh\nulimit -c 0\nkill -{sinal} $$\n")
    leitor.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(leitor))

    mensagem = confere_recusa(enviar(cardapio, em_bytes(lisa())), pasta).lower()

    assert "pesada demais" in mensagem
    assert "corrompid" not in mensagem


@pytest.mark.parametrize(
    "descricao", ["", "   ", "x" * 201, "Prato\0"], ids=["vazia", "espacos", "longa", "nulo"]
)
def test_contrato_descricao_invalida_nao_grava_nada(cardapio, pasta, descricao):
    confere_recusa(enviar(cardapio, em_bytes(lisa()), descricao=descricao), pasta)


def test_contrato_descricao_e_gravada_limpa(cardapio, pasta):
    enviar_e_abrir(cardapio, pasta, em_bytes(lisa()), descricao="  Carne   moída ")

    foto = Foto.objects.get()
    assert (foto.descricao, foto.ativo) == ("Carne moída", True)


@pytest.mark.parametrize(
    "nome",
    [
        "../../fora.jpg",
        "/tmp/fora-ficticio.jpg",
        "..\\..\\fora.jpg",
        "%2e%2e%2ffora.jpg",
        "fora.php",
        "x" * 240 + ".jpg",
    ],
    ids=["pontos", "absoluto", "barra-invertida", "codificado", "php", "longo"],
)
def test_ca02_nome_do_arquivo_enviado_nao_e_usado(cardapio, pasta, nome):
    enviar_e_abrir(cardapio, pasta, em_bytes(lisa()), nome=nome)


# Mesma imagem de novo


def test_contrato_mesma_imagem_aproveita_a_existente_e_avisa(cardapio, pasta):
    conteudo = foto_da_camera(quadrantes(160, 96), 1)
    enviar_e_abrir(cardapio, pasta, conteudo, descricao="Primeira descrição")
    cardapio.get(LISTA)  # consome o aviso do primeiro envio
    antes = Foto.objects.values().get()

    resposta = enviar(cardapio, conteudo, descricao="Outra descrição", nome="outra.png")

    confere_volta_a_lista(resposta)
    assert re.search(r"\bjá\b", avisos(cardapio.get(LISTA)))
    assert Foto.objects.values().get() == antes
    gravada(pasta)


def test_contrato_mesma_imagem_sem_os_metadados_tambem_e_a_mesma(cardapio, pasta):
    direita = quadrantes(160, 96)
    enviar_e_abrir(cardapio, pasta, foto_da_camera(direita, 1))
    antes = Foto.objects.values().get()

    enviar_e_abrir(cardapio, pasta, em_bytes(direita, "JPEG", quality=90))

    assert Foto.objects.values().get() == antes


def test_contrato_mesma_imagem_reativa_a_inativa_sem_mudar_a_descricao(cardapio, pasta):
    conteudo = em_bytes(lisa())
    enviar_e_abrir(cardapio, pasta, conteudo, descricao="Primeira descrição")
    antes = Foto.objects.values().get()
    Foto.objects.update(ativo=False)
    cardapio.get(LISTA)

    enviar_e_abrir(cardapio, pasta, conteudo, descricao="Outra descrição")

    assert re.search(r"\bjá\b", avisos(cardapio.get(LISTA)))
    assert Foto.objects.values().get() == {**antes, "ativo": True}


@pytest.mark.parametrize("ativo", [True, False], ids=["ativa", "inativa"])
def test_contrato_foto_repetida_com_o_arquivo_perdido_e_gravada_de_novo(
    cardapio, pasta, ativo
):
    conteudo = em_bytes(lisa())
    enviar_e_abrir(cardapio, pasta, conteudo, descricao="Primeira descrição")
    antes = Foto.objects.values().get()
    Foto.objects.update(ativo=ativo)
    (pasta / antes["arquivo"]).unlink()

    enviar_e_abrir(cardapio, pasta, conteudo, descricao="Outra descrição")

    assert Foto.objects.values().get() == antes


def test_contrato_imagens_diferentes_sao_fotos_diferentes(cardapio, pasta):
    for cor in (VERMELHO, AZUL):
        confere_volta_a_lista(enviar(cardapio, em_bytes(lisa(cor))))

    resumos = Foto.objects.values_list("resumo", flat=True)
    assert arquivos(pasta) == sorted(f"fotos/{resumo}.jpg" for resumo in resumos)
    assert len(resumos) == 2


@pytest.mark.django_db(transaction=True)
def test_contrato_mesma_imagem_ao_mesmo_tempo_vira_uma_foto(pasta):
    """O outro grava primeiro, mas só confirma quando o POST já está esperando por ele."""
    navegador = cliente(superusuario=True)
    conteudo = em_bytes(lisa())
    enviar_e_abrir(navegador, pasta, conteudo)
    campos = Foto.objects.values("arquivo", "resumo").get()
    Foto.objects.all().delete()  # o arquivo fica: é o que o outro acabou de gravar
    navegador.get(LISTA)
    resultado = {}

    def reenviar():
        try:
            resultado["resposta"] = enviar(navegador, conteudo, descricao="Do segundo")
        except Exception as erro:  # noqa: BLE001 - o teste mostra o erro abaixo
            resultado["erro"] = erro
        finally:
            connection.close()

    envio = threading.Thread(target=reenviar, daemon=True)
    with transaction.atomic(), connection.cursor() as cursor:
        Foto.objects.create(descricao="Do primeiro", **campos)
        envio.start()
        limite = time.monotonic() + SEGUNDOS_DO_ENVIO
        esperando = False
        while envio.is_alive() and not esperando and time.monotonic() < limite:
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted"
                " AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
            )
            esperando = cursor.fetchone()[0]
            time.sleep(0.02)
    envio.join(timeout=SEGUNDOS_DO_ENVIO)

    assert not envio.is_alive()
    assert "erro" not in resultado, repr(resultado.get("erro"))
    confere_volta_a_lista(resultado["resposta"])
    assert re.search(r"\bjá\b", avisos(navegador.get(LISTA)))
    assert Foto.objects.get().descricao == "Do primeiro"
    gravada(pasta)


# Falha ao gravar

disco_cheio = {"pasta": None, "atingido": False}


def _encher_o_disco(evento, argumentos):
    """Ao abrir um arquivo da pasta para escrita, passa a caber só um pedaço dele."""
    if disco_cheio["pasta"] is None or evento != "open":
        return
    caminho, _, opcoes = argumentos
    if not isinstance(caminho, str | bytes | os.PathLike):
        return
    if opcoes & (os.O_WRONLY | os.O_RDWR) and os.fsdecode(caminho).startswith(
        disco_cheio["pasta"]
    ):
        disco_cheio["atingido"] = True
        maximo = resource.getrlimit(resource.RLIMIT_FSIZE)[1]
        resource.setrlimit(resource.RLIMIT_FSIZE, (100, maximo))


@pytest.fixture(scope="module")
def vigia_do_disco():
    # Não dá para remover um vigia: desligado, ele não faz nada.
    sys.addaudithook(_encher_o_disco)


def test_contrato_disco_cheio_nao_deixa_registro_nem_arquivo_pela_metade(
    vigia_do_disco, pasta
):
    navegador = cliente("Cardápio", raise_request_exception=False)
    conteudo = em_bytes(quadrantes(160, 96))
    normal = resource.getrlimit(resource.RLIMIT_FSIZE)
    disco_cheio.update(pasta=str(pasta), atingido=False)
    try:
        resposta = enviar(navegador, conteudo)
    finally:
        disco_cheio["pasta"] = None
        resource.setrlimit(resource.RLIMIT_FSIZE, normal)

    assert disco_cheio["atingido"], "nada foi gravado na pasta das fotos"
    assert resposta.status_code != 302
    assert not Foto.objects.exists()
    assert arquivos(pasta) == []

    enviar_e_abrir(navegador, pasta, conteudo)


def test_contrato_pasta_indisponivel_nao_deixa_registro(settings, pasta):
    navegador = cliente("Cardápio", raise_request_exception=False)
    assert navegador.get(NOVA).status_code == 200
    ocupada = pasta / "ocupada"
    ocupada.write_bytes(b"")
    settings.MEDIA_ROOT = ocupada

    resposta = enviar(navegador, em_bytes(lisa()))

    assert resposta.status_code != 302
    assert not Foto.objects.exists()


@pytest.mark.parametrize("sobra", ["inteira", "pela-metade"])
def test_contrato_arquivo_que_sobrou_sem_registro_e_aproveitado_ou_trocado(
    cardapio, pasta, sobra
):
    """Como depois de uma queda entre gravar o arquivo e confirmar no banco."""
    conteudo = em_bytes(quadrantes(160, 96))
    enviar_e_abrir(cardapio, pasta, conteudo)
    arquivo = pasta / Foto.objects.get().arquivo.name
    Foto.objects.all().delete()
    if sobra == "pela-metade":
        arquivo.write_bytes(arquivo.read_bytes()[:300])

    enviar_e_abrir(cardapio, pasta, conteudo)


# Lista e edição


@pytest.fixture
def foto(pasta):
    """Gravada direto, para os testes de edição e entrega não dependerem do envio."""
    conteudo = em_bytes(lisa(), "JPEG")
    resumo = hashlib.sha256(conteudo).hexdigest()
    (pasta / f"{resumo}.jpg").write_bytes(conteudo)
    return Foto.objects.create(
        arquivo=f"{resumo}.jpg", descricao="Prato exemplo", resumo=resumo
    )


def do_arquivo(foto):
    return f"/cardapio/fotos/arquivo/{foto.resumo}.jpg"


def test_contrato_lista_mostra_as_fotos_e_leva_a_enviar_e_editar(cardapio, foto):
    conteudo = pagina(cardapio.get(LISTA))

    assert "Prato exemplo" in conteudo
    assert {NOVA, f"{LISTA}{foto.pk}/"} <= set(re.findall(r'href="([^"]*)"', conteudo))
    assert do_arquivo(foto) in re.findall(r'<img[^>]*\ssrc="([^"]*)"', conteudo)


def test_contrato_lista_vazia_abre(cardapio):
    assert cardapio.get(LISTA).status_code == 200


def test_contrato_editar_muda_descricao_e_situacao_e_mantem_o_arquivo(cardapio, foto, pasta):
    endereco = f"{LISTA}{foto.pk}/"
    antes = Foto.objects.values().get()
    marcas = strip_tags(pagina(cardapio.get(LISTA))).lower().count("inativ")
    assert "Prato exemplo" in pagina(cardapio.get(endereco))

    # O arquivo a mais é ignorado: a imagem de uma foto não muda.
    resposta = cardapio.post(
        endereco,
        {"descricao": " Outro   prato ", "arquivo": io.BytesIO(em_bytes(lisa(AZUL)))},
    )

    confere_volta_a_lista(resposta)
    assert Foto.objects.values().get() == {
        **antes,
        "descricao": "Outro prato",
        "ativo": False,
    }
    gravada(pasta)
    lista = strip_tags(pagina(cardapio.get(LISTA)))
    assert "Outro prato" in lista
    assert lista.lower().count("inativ") > marcas

    confere_volta_a_lista(cardapio.post(endereco, {"descricao": "Outro prato", "ativo": "on"}))
    assert Foto.objects.get().ativo is True


@pytest.mark.parametrize("descricao", ["", "   ", "x" * 201], ids=["vazia", "espacos", "longa"])
def test_contrato_editar_com_descricao_invalida_e_recusado(cardapio, foto, descricao):
    antes = Foto.objects.values().get()

    resposta = cardapio.post(f"{LISTA}{foto.pk}/", {"descricao": descricao, "ativo": "on"})

    assert erros(resposta)
    assert Foto.objects.values().get() == antes


def test_contrato_foto_inexistente_da_404(cardapio, foto):
    # Sem a rota, o 404 passaria à toa.
    assert cardapio.get(f"{LISTA}{foto.pk}/").status_code == 200

    outra = f"{LISTA}{foto.pk + 999}/"
    assert cardapio.get(outra).status_code == 404
    assert cardapio.post(outra, {"descricao": "Prato"}).status_code == 404


# CA-04: permissão


def pedir(navegador, metodo, rota, foto):
    if metodo == "get":
        return navegador.get(rota.format(id=foto.pk))
    envio = corpo("foto.png", em_bytes(lisa(AZUL)), descricao="Descrição nova")
    return navegador.post(rota.format(id=foto.pk), **envio)


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS)
@pytest.mark.parametrize("grupos", [["Alunos"], []], ids=["alunos", "sem-perfil"])
def test_ca04_sem_o_perfil_cardapio_recebe_403(foto, pasta, grupos, rota, metodo):
    antes = Foto.objects.values().get()

    resposta = pedir(cliente(*grupos), metodo, rota, foto)

    assert resposta.status_code == 403
    assert Foto.objects.values().get() == antes
    assert len(arquivos(pasta)) == 1


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS)
def test_ca04_anonimo_vai_para_entrar(foto, pasta, rota, metodo):
    antes = Foto.objects.values().get()

    resposta = pedir(Client(), metodo, rota, foto)

    assert resposta.status_code == 302
    assert urlsplit(resposta["Location"]).path == "/entrar/"
    assert Foto.objects.values().get() == antes
    assert len(arquivos(pasta)) == 1


@pytest.mark.parametrize("rota", ROTAS)
def test_ca04_superusuario_abre_as_fotos(foto, rota):
    assert pedir(cliente(superusuario=True), "get", rota, foto).status_code == 200


@pytest.mark.parametrize("rota", ROTAS[1:])
def test_contrato_foto_sem_o_codigo_do_csrf_e_recusada(foto, pasta, rota):
    antes = Foto.objects.values().get()
    navegador = cliente("Cardápio", enforce_csrf_checks=True)

    resposta = pedir(navegador, "post", rota, foto)

    assert resposta.status_code == 403
    assert Foto.objects.values().get() == antes
    assert len(arquivos(pasta)) == 1


def test_contrato_a_propria_tela_envia_com_o_codigo_do_csrf(pasta):
    navegador = cliente("Cardápio", enforce_csrf_checks=True)
    formulario = re.search(
        r'(?s)<form[^>]*multipart/form-data.*?</form>', pagina(navegador.get(NOVA))
    ).group()
    codigo = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', formulario).group(1)

    resposta = navegador.post(
        NOVA,
        {
            "csrfmiddlewaretoken": codigo,
            "descricao": "Prato exemplo",
            "arquivo": io.BytesIO(em_bytes(lisa())),
        },
    )

    confere_volta_a_lista(resposta)
    gravada(pasta)


# Entrega da imagem


@pytest.mark.parametrize("grupos", [["Cardápio"], ["Alunos"], []], ids=["cardapio", "alunos", "sem-perfil"])
@pytest.mark.parametrize("ativo", [True, False], ids=["ativa", "inativa"])
def test_contrato_imagem_aparece_para_qualquer_pessoa_logada(foto, pasta, grupos, ativo):
    Foto.objects.update(ativo=ativo)

    resposta = cliente(*grupos).get(do_arquivo(foto))

    assert resposta.status_code == 200
    assert resposta["Content-Type"] == "image/jpeg"
    assert resposta["X-Content-Type-Options"] == "nosniff"
    assert resposta.getvalue() == (pasta / foto.arquivo.name).read_bytes()


def test_contrato_imagem_nao_aparece_para_anonimo(foto):
    for endereco in (do_arquivo(foto), f"/cardapio/fotos/arquivo/{'0' * 64}.jpg"):
        resposta = Client().get(endereco)
        assert resposta.status_code == 302
        assert urlsplit(resposta["Location"]).path == "/entrar/"


@pytest.mark.parametrize(
    "nome",
    [
        "../segredo",
        "..%2Fsegredo",
        "%2e%2e%2fsegredo",
        "..%5Csegredo",
        "..%2F..%2F..%2Fetc%2Fpasswd%00",
        "segredo",
        "0" * 64,
        "0" * 63,
        "z" * 64,
    ],
)
def test_contrato_resumo_que_nao_e_de_foto_da_404(cardapio, foto, pasta, nome):
    for lugar in (pasta, pasta.parent):
        (lugar / "segredo.jpg").write_bytes(SEGREDO)
    # Sem a rota, o 404 passaria à toa.
    assert cardapio.get(do_arquivo(foto)).status_code == 200

    assert cardapio.get(f"/cardapio/fotos/arquivo/{nome}.jpg").status_code == 404


def test_contrato_foto_com_o_arquivo_perdido_da_404(cardapio, foto, pasta):
    assert cardapio.get(do_arquivo(foto)).status_code == 200
    (pasta / foto.arquivo.name).unlink()

    assert cardapio.get(do_arquivo(foto)).status_code == 404
    assert cardapio.get(LISTA).status_code == 200


# Configuração


def test_contrato_pasta_das_fotos_vem_do_ambiente(tmp_path):
    processo = subprocess.run(
        [
            sys.executable,
            "-c",
            "from django.conf import settings; print(settings.MEDIA_ROOT)",
        ],
        cwd=SERVIDOR,
        env={
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "config.settings",
            "CHAVE_SECRETA": "chave-ficticia-de-teste",
            "PASTA_FOTOS": str(tmp_path),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert processo.returncode == 0, processo.stderr
    assert processo.stdout.strip() == str(tmp_path)
