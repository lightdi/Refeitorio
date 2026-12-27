"""Conferência e redução das fotos. Não toca no banco nem no disco.

Como em `cadastros.planilhas`, o arquivo vem de fora e só é aberto num processo
separado e limitado, que é este mesmo módulo executado como programa. Ele não carrega o
Django: não importe nada do projeto aqui.
"""

import io
import json
import logging
import os
import signal
import subprocess
import sys
import traceback

TAMANHO_MAXIMO = 10 * 1024 * 1024
MAXIMO_DE_PIXELS = 40_000_000
MAXIMO_DO_LADO = 65_500  # o maior que a libjpeg grava
LARGURA_MAXIMA = 800
QUALIDADE = 85
FORMATOS = ["JPEG", "PNG", "WEBP"]  # o MPO de celular entra como JPEG

# Limites do processo que abre o arquivo. A memória é a que um WebP de 40 megapixels
# pede; JPEG e PNG usam bem menos.
MEMORIA_DO_LEITOR = 768 * 1024 * 1024
SEGUNDOS_DO_LEITOR = 15
RESPOSTA_MAXIMA = 10 * 1024 * 1024

ASSINATURA_JPEG = b"\xff\xd8\xff"

ARQUIVO_GRANDE = "O arquivo é grande demais. O limite é de 10 MB."
IMAGEM_GRANDE = "A imagem é grande demais. O limite é de 40 megapixels."
LADO_GRANDE = "A imagem é comprida demais. O limite é de 65.500 pixels em cada lado."
ARQUIVO_INVALIDO = "O arquivo não é uma foto JPEG, PNG ou WebP, ou está corrompido."
CONTEUDO_GRANDE = "A imagem é pesada demais para ser lida. Envie uma versão menor."
DEFEITO_NOSSO = "Não foi possível ler a foto por uma falha do sistema."

# As falhas que têm mensagem própria. Nas outras, vale ARQUIVO_INVALIDO.
MENSAGENS = {
    "pixels demais": IMAGEM_GRANDE,
    "lado grande demais": LADO_GRANDE,
    "tempo esgotado": CONTEUDO_GRANDE,
    "resposta grande demais": CONTEUDO_GRANDE,
    MemoryError.__name__: CONTEUDO_GRANDE,
    # O sistema matou a leitura, por falta de memória ou por tempo.
    f"processo encerrado pelo sinal {signal.SIGKILL:d}": CONTEUDO_GRANDE,
    f"processo encerrado pelo sinal {signal.SIGXCPU:d}": CONTEUDO_GRANDE,
}

logger = logging.getLogger(__name__)


class FotoInvalida(Exception):
    """A foto foi recusada. A mensagem é para mostrar na tela."""


def reduzir_foto(conteudo):
    """Devolve o JPEG pronto para guardar, ou levanta FotoInvalida."""
    if len(conteudo) > TAMANHO_MAXIMO:
        raise FotoInvalida(ARQUIVO_GRANDE)

    resposta = _executar_leitor(conteudo)
    if isinstance(resposta, bytes):
        return resposta
    if "defeito" in resposta:
        logger.error("Defeito no leitor de fotos: %s", resposta["defeito"])
        raise FotoInvalida(DEFEITO_NOSSO)
    falha = resposta["falha"]
    logger.warning("Foto recusada na leitura: %s", falha)
    raise FotoInvalida(MENSAGENS.get(falha, ARQUIVO_INVALIDO))


def _executar_leitor(conteudo):
    """Devolve o JPEG, em bytes, ou o motivo da recusa, num dicionário."""
    with (
        open(os.memfd_create("foto"), "w+b") as entrada,
        open(os.memfd_create("resposta"), "w+b") as saida,
    ):
        entrada.write(conteudo)
        entrada.seek(0)
        try:
            # Se o tempo acabar, `run` mata e recolhe o processo. O ambiente vai vazio
            # porque o nosso tem a chave secreta e a senha do banco.
            processo = subprocess.run(
                [sys.executable, "-I", __file__],
                stdin=entrada,
                stdout=saida,
                stderr=subprocess.DEVNULL,
                env={},
                cwd="/",
                timeout=SEGUNDOS_DO_LEITOR,
            )
        except subprocess.TimeoutExpired:
            return {"falha": "tempo esgotado"}
        if processo.returncode < 0:
            return {"falha": f"processo encerrado pelo sinal {-processo.returncode}"}
        if processo.returncode > 0:
            return {"defeito": f"processo terminou com o código {processo.returncode}"}

        saida.seek(0)
        resposta = saida.read(RESPOSTA_MAXIMA)
    return resposta if resposta.startswith(ASSINATURA_JPEG) else json.loads(resposta)


# Processo separado: só daqui para baixo se abre o arquivo


class _FalhaNaLeitura(Exception):
    """A foto foi recusada. Leva só o tipo da falha."""


def _principal():
    _limitar_processo()
    saida = sys.stdout.buffer
    # O que uma biblioteca escrever na tela não se mistura com a resposta.
    sys.stdout = sys.stderr
    saida.write(_montar_resposta(sys.stdin.buffer))
    saida.flush()


def _limitar_processo():
    import resource

    for recurso, limite in [
        (resource.RLIMIT_AS, MEMORIA_DO_LEITOR),
        (resource.RLIMIT_FSIZE, RESPOSTA_MAXIMA),
        # Se o processo principal morrer, ninguém mais mata este.
        (resource.RLIMIT_CPU, SEGUNDOS_DO_LEITOR + 1),
        (resource.RLIMIT_CORE, 0),
    ]:
        resource.setrlimit(recurso, (limite, limite))


def _montar_resposta(arquivo):
    try:
        resposta = _gerar_jpeg(arquivo)
        if len(resposta) <= RESPOSTA_MAXIMA:
            return resposta
        erro = {"falha": "resposta grande demais"}
    except _FalhaNaLeitura as falha:
        erro = {"falha": str(falha)}
    except MemoryError:
        erro = {"falha": MemoryError.__name__}
    except Exception as defeito:
        local = traceback.extract_tb(defeito.__traceback__)[-1]
        nome = os.path.basename(local.filename)
        erro = {"defeito": f"{type(defeito).__name__} em {nome}:{local.lineno}"}
    return json.dumps(erro).encode()


def _gerar_jpeg(arquivo):
    imagem, tamanho, giro = _abrir(arquivo)
    # Reduz antes do resto, que assim gasta pouca memória.
    imagem = _preparar_para_reduzir(imagem)
    if imagem.size != tamanho:
        from PIL import Image

        imagem = imagem.resize(tamanho, Image.Resampling.LANCZOS)
    if giro is not None:
        imagem = imagem.transpose(giro)
    imagem = _sem_transparencia_em_srgb(imagem)

    # O Pillow copiaria daqui o comentário do arquivo original.
    imagem.info = {}
    saida = io.BytesIO()
    imagem.save(saida, "JPEG", quality=QUALIDADE)
    return saida.getvalue()


def _abrir(arquivo):
    """Devolve a imagem lida, o tamanho a que reduzir e o giro que a deixa direita."""
    from PIL import Image

    # Os limites daqui são conferidos abaixo, só com o cabeçalho lido.
    Image.MAX_IMAGE_PIXELS = None
    try:
        imagem = Image.open(arquivo, formats=FORMATOS)
        largura, altura = imagem.size
        if largura * altura > MAXIMO_DE_PIXELS:
            raise _FalhaNaLeitura("pixels demais")
        if max(largura, altura) > MAXIMO_DO_LADO:
            raise _FalhaNaLeitura("lado grande demais")

        orientacao = _orientacao(imagem)
        largura_final = altura if orientacao >= 5 else largura
        escala = min(1, LARGURA_MAXIMA / largura_final)
        tamanho = tuple(max(1, round(lado * escala)) for lado in (largura, altura))
        # O JPEG já pode sair menor da leitura. O dobro mantém a nitidez da redução.
        imagem.draft(None, tuple(2 * lado for lado in tamanho))
        imagem.load()
    except (_FalhaNaLeitura, MemoryError):
        raise
    except Exception as erro:
        # As bibliotecas falham de muitos jeitos com arquivo ruim.
        raise _FalhaNaLeitura(type(erro).__name__) from None

    giros = {
        2: Image.Transpose.FLIP_LEFT_RIGHT,
        3: Image.Transpose.ROTATE_180,
        4: Image.Transpose.FLIP_TOP_BOTTOM,
        5: Image.Transpose.TRANSPOSE,
        6: Image.Transpose.ROTATE_270,
        7: Image.Transpose.TRANSVERSE,
        8: Image.Transpose.ROTATE_90,
    }
    return imagem, tamanho, giros.get(orientacao)


def _orientacao(imagem):
    """De 1 a 8, como a câmera anotou. Anotação estragada não impede de usar a foto."""
    # No PNG, a anotação pode vir depois da imagem. Lida aqui, a falha dela é da foto.
    if imagem.format == "PNG":
        imagem.load()
    try:
        orientacao = imagem.getexif().get(0x0112)
    except MemoryError:
        raise
    except Exception:
        return 1
    return orientacao if orientacao in range(1, 9) else 1


def _preparar_para_reduzir(imagem):
    """Paleta e preto e branco não se reduzem direito: viram cor ou cinza."""
    if imagem.mode in ("RGBA", "LA", "CMYK"):
        return imagem
    if imagem.mode.startswith("I"):  # PNG cinza de 16 bits
        # `convert` sozinho cortaria os tons em 255, em vez de trazê-los para 8 bits.
        return imagem.point(lambda tom: tom / 256).convert("L")
    cinza = imagem.mode in ("1", "L")
    if imagem.has_transparency_data:
        return imagem.convert("LA" if cinza else "RGBA")
    return imagem.convert("L" if cinza else "RGB")


def _sem_transparencia_em_srgb(imagem):
    from PIL import Image

    if imagem.mode not in ("RGBA", "LA"):
        return _em_srgb(imagem)
    opacidade = imagem.getchannel("A")
    cores = _em_srgb(imagem.convert(imagem.mode.removesuffix("A")))
    fundo = Image.new("RGB", imagem.size, "white")
    fundo.paste(cores, mask=opacidade)
    return fundo


def _em_srgb(imagem):
    """Sem isso, a foto de celular com mais cores ficaria desbotada ao perder o perfil."""
    from PIL import ImageCms

    perfil = imagem.info.get("icc_profile")
    if perfil:
        try:
            return ImageCms.profileToProfile(
                imagem,
                ImageCms.ImageCmsProfile(io.BytesIO(perfil)),
                ImageCms.createProfile("sRGB"),
                outputMode="RGB",
            )
        except (ImageCms.PyCMSError, OSError, TypeError, ValueError):
            pass  # Perfil estragado ou de outro tipo de imagem: vale a cor como está.
    return imagem.convert("RGB")


if __name__ == "__main__":
    _principal()
