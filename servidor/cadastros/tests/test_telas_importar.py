"""Spec 013: telas da importação. Todos os dados são fictícios.

As planilhas são geradas em memória, na hora.
"""

import html
import io
import json
import os
import re
import sys
import time
import tracemalloc
from contextlib import contextmanager
from datetime import timedelta
from urllib.parse import urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.core.files.uploadedfile import TemporaryUploadedFile
from django.core.signals import request_started
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import resolve
from django.utils import timezone
from django.utils.html import strip_tags

from cadastros import forms, planilhas, services, views
from cadastros.models import Aluno, Curso, Importacao, Turma

from .test_importar import erros_do_banco  # noqa: F401 - vale para todos daqui
from .test_planilhas import CABECALHO, gerar_xls, gerar_xlsx

pytestmark = pytest.mark.django_db

IMPORTAR = "/alunos/importar/"
PREVIA = "/alunos/importar/previa/"
MODELO = "google_classroom"
DOMINIO = "exemplo.invalid"

DANTAS = ("002599990123", "Aluna Exemplo Dantas")
LIMA = ("002599990456", "Aluno Exemplo Lima")
AUSENTE = ("002599990789", "Aluno Exemplo Ausente")


def criar_usuario(nome, *grupos, **campos):
    usuario = get_user_model().objects.create_user(
        username=nome, password="senha-ficticia-1", **campos
    )
    usuario.groups.set([Group.objects.get(name=grupo) for grupo in grupos])
    return usuario


def cliente(*grupos, nome="pessoa.exemplo", superusuario=False, **opcoes):
    navegador = Client(**opcoes)
    navegador.force_login(criar_usuario(nome, *grupos, is_superuser=superusuario))
    return navegador


@pytest.fixture
def navegador():
    return cliente("Alunos")


@pytest.fixture
def turma():
    curso = Curso.objects.create(nome="Curso Exemplo")
    return Turma.objects.create(curso=curso, nome="Turma Exemplo")


@pytest.fixture
def outra():
    curso = Curso.objects.create(nome="Outro Curso")
    return Turma.objects.create(curso=curso, nome="Turma Vizinha")


def criar(turma, *alunos, ativo=True):
    for matricula, nome in alunos:
        Aluno.objects.create(matricula=matricula, nome=nome, turma=turma, ativo=ativo)


def varios(quantidade):
    return [(f"{n:06}", f"Aluno Exemplo Número {n}") for n in range(1, quantidade + 1)]


def arquivo(alunos, gerar=gerar_xls):
    """A planilha do modelo, com um e-mail por aluno."""
    linhas = [
        [str(n), matricula, nome, f"ficticio{n}@{DOMINIO}"]
        for n, (matricula, nome) in enumerate(alunos, start=1)
    ]
    return gerar([CABECALHO, *linhas])


def dados_do_envio(turma, conteudo, **outros):
    envio = io.BytesIO(conteudo)
    envio.name = "turma.xls"
    dados = {"modelo": MODELO, "curso": turma.curso_id, "turma": turma.pk}
    return {**dados, "planilha": envio, **outros}


def enviar(navegador, turma, alunos, gerar=gerar_xls):
    """Envia uma planilha boa e confere que leva à prévia."""
    resposta = navegador.post(IMPORTAR, dados_do_envio(turma, arquivo(alunos, gerar)))
    confere_ida(resposta, PREVIA)


def confere_ida(resposta, destino):
    assert resposta.status_code == 302
    assert urlsplit(resposta["Location"]).path == destino


def abrir_previa(navegador):
    resposta = navegador.get(PREVIA)
    assert resposta.status_code == 200
    return resposta


def campo(resposta, nome):
    """A marca <input> com esse nome, ou None."""
    marcas = re.findall(r"<input\b[^>]*>", resposta.content.decode())
    return next((marca for marca in marcas if f'name="{nome}"' in marca), None)


def valor_do_campo(resposta, nome):
    return html.unescape(re.search(r'value="([^"]*)"', campo(resposta, nome)).group(1))


def confirmacao(resposta, **outros):
    """O que o botão de confirmar da página envia."""
    assinatura = valor_do_campo(resposta, "assinatura")
    return {"acao": "confirmar", "assinatura": assinatura, **outros}


def texto(resposta):
    assert resposta.status_code == 200
    pagina = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", resposta.content.decode())
    return " ".join(html.unescape(strip_tags(pagina.replace("<", " <"))).split())


def retrato():
    return list(Aluno.objects.order_by("pk").values()), Importacao.objects.count()


def na_sessao():
    """Tudo o que está guardado em todas as sessões, no banco."""
    return json.dumps(
        [sessao.get_decoded() for sessao in Session.objects.all()], ensure_ascii=False
    )


def confere_sessao_limpa(*alunos):
    guardado = na_sessao()
    for matricula, nome in alunos or [DANTAS, LIMA]:
        assert matricula not in guardado
        assert nome not in guardado


def confere_envio_recusado(resposta):
    """Continua na escolha, e nada fica guardado."""
    assert resposta.status_code == 200
    confere_sessao_limpa()
    assert retrato() == ([], 0)


# Acesso


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", [IMPORTAR, PREVIA])
@pytest.mark.parametrize("grupos", [["Cardápio"], []], ids=["cardapio", "sem-perfil"])
def test_ca11_sem_o_perfil_recebe_403(turma, grupos, rota, metodo):
    # Sem isto passaria antes da hora: `/alunos/<matricula>/` também responde 403.
    assert resolve(rota).url_name != "aluno"
    dados = None
    if metodo == "post":
        dados = dados_do_envio(turma, arquivo([DANTAS]), acao="confirmar", assinatura="x")

    resposta = getattr(cliente(*grupos), metodo)(rota, dados)

    assert resposta.status_code == 403
    confere_sessao_limpa()
    assert retrato() == ([], 0)


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", [IMPORTAR, PREVIA])
def test_ca11_anonimo_vai_para_entrar(rota, metodo):
    assert resolve(rota).url_name != "aluno"

    confere_ida(getattr(Client(), metodo)(rota), "/entrar/")


@pytest.mark.parametrize(
    ("grupos", "superusuario"), [(["Alunos"], False), ([], True)], ids=["alunos", "super"]
)
def test_ca11_perfil_alunos_e_superusuario_importam(turma, grupos, superusuario):
    navegador = cliente(*grupos, superusuario=superusuario)
    assert navegador.get(IMPORTAR).status_code == 200
    enviar(navegador, turma, [DANTAS])
    navegador.post(PREVIA, confirmacao(abrir_previa(navegador)))

    assert Importacao.objects.count() == 1


def test_contrato_a_lista_de_alunos_leva_a_importacao(navegador):
    assert f'href="{IMPORTAR}"' in navegador.get("/alunos/").content.decode()


# Escolha e envio


def test_contrato_a_tela_orienta_a_virada_do_ano(navegador):
    assert "do último ano para o primeiro" in texto(navegador.get(IMPORTAR)).lower()


def test_contrato_a_escolha_oferece_os_modelos_e_so_turmas_ativas(navegador, turma, outra):
    Turma.objects.filter(pk=outra.pk).update(ativa=False)

    resposta = navegador.get(IMPORTAR)
    assert resposta.status_code == 200
    pagina = resposta.content.decode()

    def opcoes(nome):
        seletor = re.search(rf'(?s)<select\b[^>]*name="{nome}".*?</select>', pagina).group()
        return set(re.findall(r'<option\b[^>]*value="([^"]+)"', seletor))

    assert opcoes("modelo") == set(planilhas.MODELOS)
    assert opcoes("turma") == {str(turma.pk)}
    assert str(turma.curso_id) in opcoes("curso")


@pytest.mark.parametrize("gerar", [gerar_xls, gerar_xlsx], ids=["xls", "xlsx"])
def test_ca01_do_envio_a_confirmacao(navegador, turma, gerar):
    enviar(navegador, turma, [DANTAS, LIMA], gerar)

    pagina = abrir_previa(navegador)
    for matricula, nome in (DANTAS, LIMA):
        assert matricula in texto(pagina)
        assert nome in texto(pagina)
    confere_ida(navegador.post(PREVIA, confirmacao(pagina)), "/alunos/")

    gravados = Aluno.objects.filter(turma=turma, ativo=True).order_by("pk")
    assert list(gravados.values_list("pk", "nome")) == [DANTAS, LIMA]
    importacao = Importacao.objects.get()
    assert (importacao.turma, importacao.modelo) == (turma, MODELO)
    assert importacao.usuario.username == "pessoa.exemplo"
    assert importacao.totais["novos"] == 2


def test_ca03_a_previa_mostra_quem_muda_e_de_onde_vem(navegador, turma, outra):
    criar(outra, ("000002", "Aluno Exemplo Movido"))
    criar(turma, ("000003", "Aluno Exemplo Reativado"), ativo=False)
    criar(turma, ("000004", "Nome Antigo"), AUSENTE)
    enviar(
        navegador,
        turma,
        [
            ("000001", "Aluno Exemplo Novato"),
            ("000002", "Aluno Exemplo Movido"),
            ("000003", "Aluno Exemplo Reativado"),
            ("000004", "Aluno Exemplo Corrigido"),
        ],
    )

    pagina = texto(abrir_previa(navegador))

    for nome in ("Novato", "Movido", "Reativado", "Corrigido", "Ausente"):
        assert f"Aluno Exemplo {nome}" in pagina
    assert "Turma Vizinha" in pagina


def test_contrato_o_nome_da_planilha_nao_vira_html(navegador, turma):
    enviar(navegador, turma, [("000001", "Aluna <b>Exemplo</b>")])

    assert "<b>Exemplo</b>" not in abrir_previa(navegador).content.decode()


@pytest.mark.parametrize("valor", ["", "abc", "999999", "9" * 30, "\x00"])
@pytest.mark.parametrize("nome", ["turma", "modelo"])
def test_contrato_turma_ou_modelo_inexistente_e_recusado(navegador, turma, nome, valor):
    dados = dados_do_envio(turma, arquivo([DANTAS])) | {nome: valor}

    confere_envio_recusado(navegador.post(IMPORTAR, dados))


def test_contrato_turma_inativa_nao_pode_ser_escolhida(navegador, turma):
    Turma.objects.filter(pk=turma.pk).update(ativa=False)

    resposta = navegador.post(IMPORTAR, dados_do_envio(turma, arquivo([DANTAS])))

    confere_envio_recusado(resposta)


def test_contrato_turma_de_outro_curso_e_recusada(navegador, turma, outra):
    dados = dados_do_envio(turma, arquivo([DANTAS]), curso=outra.curso_id)

    confere_envio_recusado(navegador.post(IMPORTAR, dados))


def test_contrato_sem_arquivo_e_recusado(navegador, turma):
    dados = dados_do_envio(turma, b"")
    confere_envio_recusado(navegador.post(IMPORTAR, dados))
    del dados["planilha"]
    confere_envio_recusado(navegador.post(IMPORTAR, dados))


def test_contrato_arquivo_que_nao_e_excel_mostra_o_motivo(navegador, turma):
    resposta = navegador.post(IMPORTAR, dados_do_envio(turma, b"isto nao e planilha"))

    confere_envio_recusado(resposta)
    assert planilhas.ARQUIVO_INVALIDO in texto(resposta)


@pytest.mark.parametrize(
    ("alunos", "linhas"),
    [
        ([DANTAS, LIMA, DANTAS, (None, "Aluno Exemplo Gomes")], [4, 5]),
        ([DANTAS, LIMA, ("Zoraide", "Aluno Exemplo Gomes")], [4]),
        ([DANTAS, ("2025/01", LIMA[1]), ("2025é", "Aluno Exemplo Gomes")], [3, 4]),
        ([("ab12", DANTAS[1]), ("AB12", LIMA[1])], [3]),
    ],
    ids=["repetida-e-vazia", "so-letras", "simbolo-e-acento", "repetida-na-caixa"],
)
def test_contrato_arquivo_invalido_mostra_os_erros_por_linha(
    navegador, turma, alunos, linhas
):
    resposta = navegador.post(IMPORTAR, dados_do_envio(turma, arquivo(alunos)))

    confere_envio_recusado(resposta)
    pagina = texto(resposta)
    assert [int(n) for n in re.findall(r"Linha (\d+):", pagina)] == linhas
    assert "Aluno Exemplo" not in pagina
    assert "Zoraide" not in pagina


def test_ca10_turma_do_modelo_diferente_da_escolhida(navegador, turma, monkeypatch):
    """Nenhum modelo traz a turma ainda. Por isso o leitor é trocado aqui."""

    def ler(arquivo, modelo):
        linhas = [planilhas.LinhaAluno(2, *DANTAS)]
        return planilhas.PlanilhaLida(linhas=linhas, turma="Turma Errada")

    for modulo in (planilhas, services, forms, views):
        monkeypatch.setattr(modulo, "ler_planilha", ler, raising=False)

    resposta = navegador.post(IMPORTAR, dados_do_envio(turma, arquivo([DANTAS])))

    confere_envio_recusado(resposta)
    assert "Turma Errada" in texto(resposta)


# Confirmação


def test_ca05_o_alerta_pede_a_segunda_confirmacao(navegador, turma):
    criar(turma, *varios(10))
    enviar(navegador, turma, varios(6))
    pagina = abrir_previa(navegador)
    assert campo(pagina, "confirmou_inativos")
    antes = retrato()

    recusa = navegador.post(PREVIA, confirmacao(pagina), follow=True)

    assert recusa.status_code == 200
    assert retrato() == antes
    # A prévia continua lá, com a caixa para marcar.
    assert campo(recusa, "confirmou_inativos")
    dados = confirmacao(recusa, confirmou_inativos="on")
    confere_ida(navegador.post(PREVIA, dados), "/alunos/")
    assert Aluno.objects.filter(turma=turma, ativo=True).count() == 6
    assert Importacao.objects.get().totais["inativados"] == 4


def test_ca05_sem_alerta_nao_ha_segunda_confirmacao(navegador, turma):
    criar(turma, *varios(10))
    enviar(navegador, turma, varios(7))
    pagina = abrir_previa(navegador)

    assert campo(pagina, "confirmou_inativos") is None
    confere_ida(navegador.post(PREVIA, confirmacao(pagina)), "/alunos/")
    assert Aluno.objects.filter(turma=turma, ativo=True).count() == 7


def test_ca07_banco_mudou_mostra_a_previa_nova(navegador, turma):
    enviar(navegador, turma, [DANTAS, LIMA])
    dados = confirmacao(abrir_previa(navegador))
    criar(turma, AUSENTE)
    antes = retrato()

    nova = navegador.post(PREVIA, dados, follow=True)

    assert nova.status_code == 200
    assert retrato() == antes
    assert AUSENTE[1] in texto(nova)
    dados = confirmacao(nova, confirmou_inativos="on")
    confere_ida(navegador.post(PREVIA, dados), "/alunos/")
    assert Aluno.objects.get(pk=AUSENTE[0]).ativo is False


@pytest.mark.parametrize("ativo", [True, False], ids=["inativado", "reativado"])
def test_ca13_a_tela_avisa_quem_volta_a_ficar_ativo(navegador, turma, outra, ativo):
    aviso = "volta a ficar ativo"
    criar(outra, DANTAS, ativo=ativo)
    enviar(navegador, turma, [DANTAS])
    pagina = abrir_previa(navegador)
    assert "Turma Vizinha" in texto(pagina)
    assert (aviso in texto(pagina).lower()) is not ativo

    # Outra pessoa muda a situação antes da confirmação.
    services.alterar_aluno(Aluno.objects.get(), nome=DANTAS[1], turma=outra, ativo=not ativo)
    antes = retrato()
    nova = navegador.post(PREVIA, confirmacao(pagina), follow=True)

    assert retrato() == antes
    assert DANTAS[1] in texto(nova)
    assert (aviso in texto(nova).lower()) is ativo


def test_contrato_turma_inativada_depois_da_previa_nao_da_erro_500(navegador, turma):
    enviar(navegador, turma, [DANTAS])
    dados = confirmacao(abrir_previa(navegador))
    Turma.objects.filter(pk=turma.pk).update(ativa=False)

    assert navegador.post(PREVIA, dados, follow=True).status_code == 200
    assert navegador.get(PREVIA, follow=True).status_code == 200
    assert retrato() == ([], 0)


def test_ca08_so_a_previa_nao_muda_os_alunos(navegador, turma):
    criar(turma, AUSENTE)
    antes = retrato()

    enviar(navegador, turma, [DANTAS, LIMA])
    abrir_previa(navegador)
    abrir_previa(navegador)

    assert retrato() == antes


@pytest.mark.parametrize(
    "mudar",
    [{"assinatura": "adulterada"}, {"assinatura": ""}, {"assinatura": "é"}, {"acao": "x"}],
    ids=["adulterada", "vazia", "com-acento", "acao-desconhecida"],
)
def test_contrato_confirmacao_adulterada_nao_grava(navegador, turma, mudar):
    enviar(navegador, turma, [DANTAS])
    dados = confirmacao(abrir_previa(navegador)) | mudar

    assert navegador.post(PREVIA, dados, follow=True).status_code == 200
    assert retrato() == ([], 0)


def test_contrato_confirmacao_sem_nenhum_campo_nao_grava(navegador, turma):
    enviar(navegador, turma, [DANTAS])

    assert navegador.post(PREVIA, follow=True).status_code == 200
    assert retrato() == ([], 0)


# Sessão


def test_contrato_a_sessao_guarda_so_matricula_e_nome(navegador, turma):
    enviar(navegador, turma, [DANTAS, LIMA])

    guardado = na_sessao()
    for valor in (*DANTAS, *LIMA):
        assert valor in guardado
    assert DOMINIO not in guardado
    # Nem no navegador da pessoa.
    cookies = navegador.cookies.output()
    assert "Exemplo" not in cookies
    assert DANTAS[0] not in cookies


@pytest.mark.parametrize("acao", ["confirmar", "cancelar"])
def test_ca09_confirmar_ou_cancelar_limpa_a_sessao(navegador, turma, acao):
    enviar(navegador, turma, [DANTAS, LIMA])
    assert DANTAS[1] in na_sessao()
    dados = confirmacao(abrir_previa(navegador), acao=acao)

    confere_ida(navegador.post(PREVIA, dados), "/alunos/")

    confere_sessao_limpa()
    assert Importacao.objects.count() == (acao == "confirmar")
    assert Aluno.objects.count() == (2 if acao == "confirmar" else 0)
    # A prévia não abre mais, e repetir o envio não grava de novo.
    confere_ida(navegador.get(PREVIA), IMPORTAR)
    confere_ida(navegador.post(PREVIA, dados), IMPORTAR)
    assert Importacao.objects.count() == (acao == "confirmar")


def test_contrato_cancelar_nao_precisa_da_assinatura(navegador, turma):
    enviar(navegador, turma, [DANTAS])

    confere_ida(navegador.post(PREVIA, {"acao": "cancelar"}), "/alunos/")

    confere_sessao_limpa()


@pytest.fixture
def adiantar(monkeypatch):
    """Adianta o relógio do Python, sem esperar de verdade."""
    agora, segundos = timezone.now, time.time
    atraso = timedelta()

    def _adiantar(**quanto):
        nonlocal atraso
        atraso += timedelta(**quanto)

    monkeypatch.setattr(timezone, "now", lambda: agora() + atraso)
    monkeypatch.setattr(time, "time", lambda: segundos() + atraso.total_seconds())
    return _adiantar


def test_ca09_antes_de_30_minutos_ainda_confirma(navegador, turma, adiantar):
    enviar(navegador, turma, [DANTAS])
    adiantar(minutes=29)

    dados = confirmacao(abrir_previa(navegador))
    confere_ida(navegador.post(PREVIA, dados), "/alunos/")

    assert Aluno.objects.count() == 1


@pytest.mark.parametrize("pedido", ["ver", "confirmar", "escolher"])
def test_ca09_depois_de_30_minutos_a_sessao_nao_tem_mais_nomes(
    navegador, turma, adiantar, pedido
):
    enviar(navegador, turma, [DANTAS, LIMA])
    dados = confirmacao(abrir_previa(navegador))
    adiantar(minutes=30, seconds=1)

    if pedido == "escolher":
        assert navegador.get(IMPORTAR).status_code == 200
    elif pedido == "ver":
        confere_ida(navegador.get(PREVIA), IMPORTAR)
    else:
        confere_ida(navegador.post(PREVIA, dados), IMPORTAR)

    confere_sessao_limpa()
    assert retrato() == ([], 0)


def test_ca09_ver_a_previa_ou_ser_recusado_nao_renova_o_prazo(navegador, turma, adiantar):
    enviar(navegador, turma, [DANTAS, LIMA])
    adiantar(minutes=20)
    dados = confirmacao(abrir_previa(navegador), assinatura="adulterada")
    assert navegador.post(PREVIA, dados, follow=True).status_code == 200
    adiantar(minutes=11)

    confere_ida(navegador.get(PREVIA), IMPORTAR)

    confere_sessao_limpa()


@pytest.mark.parametrize("metodo", ["get", "post"])
def test_contrato_previa_sem_envio_leva_a_escolha(navegador, metodo):
    dados = {"acao": "confirmar", "assinatura": "x"} if metodo == "post" else None

    confere_ida(getattr(navegador, metodo)(PREVIA, dados), IMPORTAR)


def test_contrato_previa_nova_substitui_a_antiga(navegador, turma, outra):
    enviar(navegador, turma, [DANTAS])
    antiga = confirmacao(abrir_previa(navegador))
    enviar(navegador, outra, [LIMA])

    confere_sessao_limpa(DANTAS)
    # A outra aba ainda mostra a antiga.
    recusa = navegador.post(PREVIA, antiga, follow=True)

    assert retrato() == ([], 0)
    assert LIMA[1] in texto(recusa)
    assert DANTAS[1] not in texto(recusa)
    navegador.post(PREVIA, confirmacao(recusa))
    assert list(Aluno.objects.values_list("pk", "turma")) == [(LIMA[0], outra.pk)]


def test_contrato_a_previa_de_uma_pessoa_nao_serve_para_outra(navegador, turma, outra):
    enviar(navegador, turma, [DANTAS])
    alheia = confirmacao(abrir_previa(navegador))
    vizinho = cliente("Alunos", nome="outra.pessoa")

    confere_ida(vizinho.get(PREVIA), IMPORTAR)
    confere_ida(vizinho.post(PREVIA, alheia), IMPORTAR)
    enviar(vizinho, outra, [LIMA])
    pagina = vizinho.post(PREVIA, alheia, follow=True)

    assert DANTAS[1] not in texto(pagina)
    assert retrato() == ([], 0)


def test_contrato_outra_pessoa_no_mesmo_navegador_nao_ve_a_previa(navegador, turma):
    enviar(navegador, turma, [DANTAS])
    navegador.post("/sair/")
    navegador.force_login(criar_usuario("outra.pessoa", "Alunos"))

    confere_ida(navegador.get(PREVIA), IMPORTAR)
    confere_sessao_limpa()


# Arquivo e log


class Vigia:
    """Anota os arquivos que o Python abre para gravar, mesmo os apagados em seguida."""

    def __init__(self):
        self.gravados = None
        self.instalado = False

    def __call__(self, evento, argumentos):
        if self.gravados is None or evento != "open":
            return
        caminho, _, opcoes = argumentos
        # Um número é um arquivo já aberto, como os que ficam só em memória.
        if isinstance(caminho, int) or not isinstance(opcoes, int):
            return
        if opcoes & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            caminho = os.fsdecode(caminho)
            if caminho != os.devnull and "__pycache__" not in caminho:
                self.gravados.append(caminho)

    @contextmanager
    def olhar(self):
        if not self.instalado:
            sys.addaudithook(self)  # Não dá para tirar: fica parado fora daqui.
            self.instalado = True
        self.gravados = gravados = []
        try:
            yield gravados
        finally:
            self.gravados = None


vigia = Vigia()


def test_o_vigia_deste_arquivo_percebe_o_temporario_do_django():
    with vigia.olhar() as gravados:
        TemporaryUploadedFile("turma.xls", "application/octet-stream", 0, None).close()

    assert gravados


@pytest.fixture
def rigoroso():
    """Confere o CSRF, como o servidor de verdade.

    Sem isto o teste esconderia um erro: o CSRF lê o formulário antes da view, e aí
    já não dá para trocar onde o Django guarda o arquivo enviado.
    """
    return cliente("Alunos", enforce_csrf_checks=True)


def com_token(resposta, dados):
    token = valor_do_campo(resposta, "csrfmiddlewaretoken")
    return {**dados, "csrfmiddlewaretoken": token}


def escolha(navegador):
    resposta = navegador.get(IMPORTAR)
    assert resposta.status_code == 200
    return resposta


def test_contrato_nenhum_arquivo_vai_para_o_disco(rigoroso, turma):
    dados = com_token(escolha(rigoroso), dados_do_envio(turma, arquivo([DANTAS])))

    with vigia.olhar() as gravados:
        confere_ida(rigoroso.post(IMPORTAR, dados), PREVIA)
        previa = abrir_previa(rigoroso)
        dados = com_token(previa, confirmacao(previa))
        confere_ida(rigoroso.post(PREVIA, dados), "/alunos/")

    assert gravados == []
    assert Aluno.objects.count() == 1


@pytest.mark.parametrize("megas", [2.2, 3, 6])
def test_contrato_arquivo_grande_e_recusado_sem_ir_para_o_disco(rigoroso, turma, megas):
    # Acima de 2,5 MB, o Django gravaria um arquivo temporário.
    conteudo = arquivo([DANTAS]).ljust(int(megas * 1024 * 1024), b"\0")
    dados = com_token(escolha(rigoroso), dados_do_envio(turma, conteudo))

    with vigia.olhar() as gravados:
        resposta = rigoroso.post(IMPORTAR, dados)

    assert gravados == []
    confere_envio_recusado(resposta)
    assert planilhas.ARQUIVO_GRANDE in texto(resposta)


@pytest.mark.parametrize("campo_do_outro", ["planilha", "outro"])
def test_contrato_mais_de_um_arquivo_e_recusado_com_mensagem(
    navegador, turma, campo_do_outro
):
    dados = dados_do_envio(turma, arquivo([DANTAS]))
    segundo = dados_do_envio(turma, arquivo([LIMA]))["planilha"]
    if campo_do_outro == "planilha":
        dados["planilha"] = [dados["planilha"], segundo]
    else:
        dados[campo_do_outro] = segundo

    resposta = navegador.post(IMPORTAR, dados)

    confere_envio_recusado(resposta)
    # O que a tela diz a mais do que antes do envio é a mensagem.
    assert texto(resposta) != texto(escolha(navegador))


@pytest.mark.parametrize("campo_do_outro", ["planilha", "outro"])
def test_contrato_so_o_primeiro_arquivo_ocupa_memoria(navegador, turma, campo_do_outro):
    mega = 1024 * 1024
    conteudo = arquivo([DANTAS]).ljust(2 * mega, b"\0")
    arquivos = [dados_do_envio(turma, conteudo)["planilha"] for _ in range(10)]
    dados = dados_do_envio(turma, conteudo)
    if campo_do_outro == "planilha":
        dados["planilha"] = arquivos
    else:
        dados |= {f"outro{n}": extra for n, extra in enumerate(arquivos)}
    inicio = []

    def pedido_chegou(**_):
        # O corpo que o teste montou já está na memória e não conta.
        tracemalloc.reset_peak()
        inicio.append(tracemalloc.get_traced_memory()[0])

    request_started.connect(pedido_chegou)
    tracemalloc.start()
    try:
        navegador.post(IMPORTAR, dados)
        pico = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
        request_started.disconnect(pedido_chegou)

    # Um arquivo de 2 MB, com folga. Os dez passariam de 20 MB.
    assert (pico - inicio[0]) / mega < 8


def test_contrato_envio_e_confirmacao_exigem_o_token_do_formulario(rigoroso, turma):
    dados = dados_do_envio(turma, arquivo([DANTAS]))
    token = com_token(escolha(rigoroso), {})
    assert rigoroso.post(IMPORTAR, dados).status_code == 403
    confere_sessao_limpa()

    dados = dados_do_envio(turma, arquivo([DANTAS]), **token)
    confere_ida(rigoroso.post(IMPORTAR, dados), PREVIA)
    dados = confirmacao(abrir_previa(rigoroso))
    assert rigoroso.post(PREVIA, dados).status_code == 403
    assert retrato() == ([], 0)


def test_contrato_nada_de_nome_ou_matricula_no_log(navegador, turma, caplog):
    caplog.set_level(0)
    criar(turma, AUSENTE)

    # Recusados: linha repetida, só letras e arquivo cortado.
    cortado = arquivo([DANTAS, LIMA])[:1500]
    for conteudo in (arquivo([DANTAS, DANTAS]), arquivo([("Zoraide", LIMA[1])]), cortado):
        resposta = navegador.post(IMPORTAR, dados_do_envio(turma, conteudo))
        assert resposta.status_code == 200
    # Cancelado, recusado na confirmação e confirmado.
    enviar(navegador, turma, [DANTAS])
    navegador.post(PREVIA, {"acao": "cancelar"})
    enviar(navegador, turma, [DANTAS, LIMA])
    navegador.post(PREVIA, {"acao": "confirmar", "assinatura": "x"})
    dados = confirmacao(abrir_previa(navegador), confirmou_inativos="on")
    navegador.post(PREVIA, dados)
    assert Importacao.objects.count() == 1

    registrado = caplog.text + "".join(str(vars(registro)) for registro in caplog.records)
    for valor in (*DANTAS, *LIMA, *AUSENTE, "Aluno Exemplo", "Zoraide", DOMINIO):
        assert valor not in registrado


# Consultas


def test_contrato_a_pagina_da_previa_nao_consulta_um_aluno_de_cada_vez(
    navegador, turma, outra
):
    def consultas_com(alunos):
        enviar(navegador, turma, alunos)
        with CaptureQueriesContext(connection) as consultas:
            abrir_previa(navegador)
        return len(consultas)

    # De outra turma: é o caso em que a página mostra a turma e o curso de cada um.
    criar(outra, *varios(40))

    assert consultas_com(varios(40)) <= consultas_com(varios(2)) + 1
