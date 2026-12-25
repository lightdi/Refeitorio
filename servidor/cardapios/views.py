from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_POST

from cadastros.excecoes import RegraDeCadastro
from cadastros.views import ArquivoSoEmMemoria
from cardapios import services
from cardapios.forms import FotoForm, FotoNovaForm, ItemForm
from cardapios.imagens import TAMANHO_MAXIMO, FotoInvalida
from cardapios.models import Foto, Item
from contas.perfis import CARDAPIO, exige_perfil
from refeicoes.models import Refeicao

NOMES_DOS_DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]

# Cardápio da semana


@exige_perfil(CARDAPIO)
def cardapio(request):
    """Parâmetro inválido é ignorado: vale a semana atual, o almoço e nenhum dia aberto."""
    semana = _data(request.GET.get("semana", "")) or timezone.localdate()
    refeicao = request.GET.get("refeicao")
    if refeicao not in Refeicao.values:
        refeicao = Refeicao.ALMOCO.value
    return _tela_da_semana(request, semana, refeicao, _data(request.GET.get("dia", "")))


@exige_perfil(CARDAPIO)
@require_POST
def salvar_cardapio(request, data, refeicao):
    foto = request.POST.get("foto")
    digitado = {
        "itens": [_numero(texto) for texto in request.POST.getlist("itens") if texto],
        "foto": _numero(foto) if foto else None,
        "versao": request.POST.get("versao", ""),
    }
    recusa = {}
    try:
        services.salvar_cardapio(data, refeicao, **digitado)
    except services.CardapioMudou as erro:
        # Sem a versão, o formulário recebe a atual: a pessoa vai ver o que mudou.
        del digitado["versao"]
        recusa = {"recusa": str(erro), "conflito": True}
    except RegraDeCadastro as erro:
        recusa = {"recusa": str(erro)}
    if recusa:
        return _tela_da_semana(request, data, refeicao, data, digitado, **recusa)
    messages.success(request, f"Cardápio de {_por_extenso(data)} salvo.")
    return redirect(_endereco(data, refeicao))


@exige_perfil(CARDAPIO)
@require_POST
def excluir_cardapio(request, data, refeicao):
    try:
        excluiu = services.excluir_cardapio(
            data, refeicao, versao=request.POST.get("versao", "")
        )
    except services.CardapioMudou as erro:
        messages.error(request, f"{erro} Confira o cardápio atual antes de excluir.")
        return redirect(_endereco(data, refeicao, dia=data))
    if excluiu:
        messages.success(request, f"Cardápio de {_por_extenso(data)} excluído.")
    else:
        messages.warning(request, f"O dia {data:%d/%m} já estava sem cardápio.")
    return redirect(_endereco(data, refeicao))


@exige_perfil(CARDAPIO)
@require_POST
def copiar_semana(request):
    semana = _data(request.POST.get("semana", ""))
    refeicao = request.POST.get("refeicao")
    if semana is None or refeicao not in Refeicao.values:
        messages.error(request, "Nada foi copiado: a semana ou a refeição não é válida.")
        return redirect("cardapio")
    try:
        copia = services.copiar_semana(semana, refeicao)
    except RegraDeCadastro as erro:
        messages.error(request, str(erro))
        return redirect(_endereco(semana, refeicao))
    if not (copia.copiados or copia.preenchidos or copia.sem_item):
        messages.warning(request, "Nada foi copiado: esta semana não tem cardápio.")
        return redirect(_endereco(semana, refeicao))

    quantos = len(copia.copiados)
    if quantos:
        dias = "1 dia copiado" if quantos == 1 else f"{quantos} dias copiados"
        messages.success(request, f"{dias} para esta semana.")
    for inicio, nomes in [
        ("Nada mudou nos dias que já tinham cardápio", _nomes_dos_dias(copia.preenchidos)),
        ("Não copiados, por não terem item ativo", _nomes_dos_dias(copia.sem_item)),
        ("Itens inativos que ficaram de fora", sorted(copia.itens_inativos)),
        ("Fotos inativas que ficaram de fora", sorted(copia.fotos_inativas)),
    ]:
        if nomes:
            messages.warning(request, f"{inicio}: {', '.join(nomes)}.")
    return redirect(_endereco(semana + timedelta(days=7), refeicao))


def _tela_da_semana(request, semana, refeicao, dia=None, digitado=None, **recusa):
    dias = services.dias_da_semana(semana)
    if dia not in dias:
        dia = None
    cardapios = {c.data: c for c in services.cardapios_da_semana(semana, refeicao)}
    quadros = [
        {
            "data": data,
            "nome": nome,
            "cardapio": cardapios.get(data),
            "aberto": data == dia,
            "url": _endereco(semana, refeicao, dia=data) + "#edicao",
        }
        for data, nome in zip(dias, NOMES_DOS_DIAS, strict=False)
    ]
    visiveis = [
        q for q in quadros if q["data"].weekday() < 5 or q["cardapio"] or q["aberto"]
    ]
    segunda = dias[0]
    contexto = {
        "segunda": segunda,
        "ultimo_dia": visiveis[-1]["data"],
        "refeicao": Refeicao(refeicao),
        "refeicoes": [(r, _endereco(semana, r.value)) for r in Refeicao],
        "quadros": visiveis,
        "escondidos": [q for q in quadros if q not in visiveis],
        "url_da_semana": _endereco(semana, refeicao),
    }
    # Nas pontas do calendário falta uma das duas.
    if segunda > date.min:
        contexto["url_anterior"] = _endereco(segunda - timedelta(days=7), refeicao)
    if segunda <= date.max - timedelta(days=7):
        contexto["url_seguinte"] = _endereco(segunda + timedelta(days=7), refeicao)
    if dia:
        contexto["edicao"] = {
            "data": dia,
            "nome": NOMES_DOS_DIAS[dia.weekday()].lower(),
            "passou": dia < timezone.localdate(),
            **_edicao(cardapios.get(dia), digitado),
            **recusa,
        }
    return render(request, "cardapios/semana.html", contexto)


def _edicao(gravado, digitado):
    """O que vai no formulário: o que está gravado, trocado pelo que foi digitado."""
    valores = {
        "itens": [linha.item_id for linha in gravado.itens.all()] if gravado else [],
        "foto": gravado.foto_id if gravado else None,
        "versao": services.versao_do_cardapio(gravado),
        **(digitado or {}),
    }
    # Os inativos só aparecem se já estiverem escolhidos.
    itens = Item.objects.filter(Q(ativo=True) | Q(pk__in=valores["itens"])).order_by("nome")
    por_numero = {item.pk: item for item in itens}
    fotos = Foto.objects.filter(Q(ativo=True) | Q(pk=valores["foto"])).order_by(
        "descricao", "pk"
    )
    return {
        "gravado": gravado,
        "versao": valores["versao"],
        "itens": [por_numero[n] for n in valores["itens"] if n in por_numero],
        "itens_ativos": [item for item in itens if item.ativo],
        "foto": next((foto for foto in fotos if foto.pk == valores["foto"]), None),
        "fotos": fotos,
    }


def _data(texto):
    """Só no formato AAAA-MM-DD. None se não for uma data."""
    try:
        data = date.fromisoformat(texto)
    except ValueError:
        return None
    return data if str(data) == texto else None


def _numero(texto):
    """Zero, que nunca é de ninguém, se não for um número que caiba no banco."""
    valido = texto.isascii() and texto.isdecimal() and len(texto) <= 18
    return int(texto) if valido else 0


def _endereco(semana, refeicao, **outros):
    parametros = {"semana": semana, "refeicao": refeicao, **outros}
    return f"{reverse('cardapio')}?{urlencode(parametros)}"


def _por_extenso(data):
    return f"{NOMES_DOS_DIAS[data.weekday()].lower()}, {data:%d/%m},"


def _nomes_dos_dias(datas):
    return [NOMES_DOS_DIAS[data.weekday()].lower() for data in datas]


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
