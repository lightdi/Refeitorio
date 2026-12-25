from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt, csrf_protect

from cadastros.excecoes import RegraDeCadastro
from cadastros.views import ArquivoSoEmMemoria
from cardapios import services
from cardapios.forms import FotoForm, FotoNovaForm, ItemForm
from cardapios.imagens import TAMANHO_MAXIMO, FotoInvalida
from cardapios.models import Foto, Item
from contas.perfis import CARDAPIO, exige_perfil

# Itens


@exige_perfil(CARDAPIO)
def itens(request):
    return render(request, "cardapios/itens.html", {"itens": Item.objects.order_by("nome")})


@exige_perfil(CARDAPIO)
def item(request, pk=None):
    """Sem `pk`, a tela é de inclusão."""
    objeto = None if pk is None else get_object_or_404(Item, pk=pk)
    inicial = objeto and {
        "nome": objeto.nome,
        "principal": objeto.principal,
        "ativo": objeto.ativo,
    }
    form = ItemForm(request.POST if request.method == "POST" else None, initial=inicial)
    if form.is_valid():
        try:
            services.salvar_item(objeto, **form.cleaned_data)
        except RegraDeCadastro as erro:
            form.add_error("nome", str(erro))
        else:
            messages.success(request, "Item salvo.")
            return redirect("itens")
    titulo = "Editar item" if objeto else "Novo item"
    return render(
        request, "formulario.html", {"form": form, "titulo": titulo, "lista": "itens"}
    )


# Fotos


@exige_perfil(CARDAPIO)
def fotos(request):
    return render(
        request, "cardapios/fotos.html", {"fotos": Foto.objects.order_by("descricao", "pk")}
    )


class FotoSoEmMemoria(ArquivoSoEmMemoria):
    """O mesmo da importação, com o limite das fotos."""

    def receive_data_chunk(self, raw_data, start):
        self.conteudo.write(raw_data[: TAMANHO_MAXIMO + 1 - self.conteudo.tell()])


# A conferência do CSRF fica em `_foto_nova`, pelo motivo explicado na importação.
@csrf_exempt
@exige_perfil(CARDAPIO)
def foto_nova(request):
    request.upload_handlers = [FotoSoEmMemoria(request)]
    return _foto_nova(request)


@csrf_protect
def _foto_nova(request):
    enviado = request.method == "POST"
    form = FotoNovaForm(*([request.POST, request.FILES] if enviado else []))
    # Só vale depois de ler `request.POST`, aqui em cima.
    if request.upload_handlers[0].mais_de_um:
        form.add_error("arquivo", "Envie um arquivo só.")
    elif form.is_valid():
        try:
            _, nova = services.incluir_foto(
                descricao=form.cleaned_data["descricao"],
                conteudo=form.cleaned_data["arquivo"].read(),
            )
        except RegraDeCadastro as erro:
            form.add_error("descricao", str(erro))
        except FotoInvalida as erro:
            form.add_error("arquivo", str(erro))
        else:
            if nova:
                messages.success(request, "Foto salva.")
            else:
                messages.warning(
                    request,
                    "Esta foto já estava cadastrada e foi aproveitada, com a descrição"
                    " que já tinha.",
                )
            return redirect("fotos")
    return render(request, "cardapios/foto.html", {"form": form, "titulo": "Nova foto"})


@exige_perfil(CARDAPIO)
def foto(request, pk):
    objeto = get_object_or_404(Foto, pk=pk)
    form = FotoForm(
        request.POST if request.method == "POST" else None,
        initial={"descricao": objeto.descricao, "ativo": objeto.ativo},
    )
    if form.is_valid():
        try:
            services.alterar_foto(objeto, **form.cleaned_data)
        except RegraDeCadastro as erro:
            form.add_error("descricao", str(erro))
        else:
            messages.success(request, "Foto salva.")
            return redirect("fotos")
    return render(
        request,
        "cardapios/foto.html",
        {"form": form, "titulo": "Editar foto", "foto": objeto},
    )


@login_required
def arquivo_da_foto(request, resumo):
    return entregar_foto(resumo)


def entregar_foto(resumo):
    """Também a inativa, que continua nos cardápios antigos. A API dos terminais a usa."""
    objeto = get_object_or_404(Foto, resumo=resumo)
    try:
        arquivo = open(Path(settings.MEDIA_ROOT) / objeto.arquivo.name, "rb")
    except FileNotFoundError as erro:
        raise Http404 from erro
    return FileResponse(arquivo, content_type="image/jpeg")
