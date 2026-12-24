"""Spec 010: telas de refeitórios, cursos e turmas. Todos os dados são fictícios.

O menu é do spec 008 e não é testado aqui.
"""

import html
import re
import threading
import time
from urllib.parse import urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils.html import strip_tags

from cadastros.models import Aluno, Curso, Refeitorio, Turma

pytestmark = pytest.mark.django_db

TIPOS = ["refeitorio", "curso", "turma"]
MODELOS = {"refeitorio": Refeitorio, "curso": Curso, "turma": Turma}
PASTAS = {"refeitorio": "/refeitorios/", "curso": "/cursos/", "turma": "/turmas/"}
LISTAS = {"refeitorio": "/refeitorios/", "curso": "/cursos/", "turma": "/cursos/"}
ROTAS_CURSOS = ["/cursos/", "/cursos/novo/", "/cursos/{curso}/", "/turmas/nova/", "/turmas/{turma}/"]
ROTAS_REFEITORIOS = ["/refeitorios/", "/refeitorios/novo/", "/refeitorios/{refeitorio}/"]


def cliente(*grupos, superusuario=False):
    usuario = get_user_model().objects.create_user(
        username="pessoa.exemplo", password="senha-ficticia-1", is_superuser=superusuario
    )
    usuario.groups.set([Group.objects.get(name=nome) for nome in grupos])
    navegador = Client()
    navegador.force_login(usuario)
    return navegador


@pytest.fixture
def superusuario():
    return cliente(superusuario=True)


@pytest.fixture
def exemplos():
    curso = Curso.objects.create(nome="Curso Exemplo")
    return {
        "refeitorio": Refeitorio.objects.create(nome="Refeitório Exemplo"),
        "curso": curso,
        "turma": Turma.objects.create(curso=curso, nome="Turma Exemplo", ordem=1),
    }


def montar(rota, exemplos):
    return rota.format(**{tipo: objeto.pk for tipo, objeto in exemplos.items()})


def rota_novo(tipo):
    return PASTAS[tipo] + ("nova/" if tipo == "turma" else "novo/")


def formulario(tipo, nome, curso=None, ativo=True, ordem=1):
    dados = {"nome": nome}
    if tipo == "turma":
        curso = curso or Curso.objects.get_or_create(nome="Curso Exemplo")[0]
        dados |= {"curso": curso.pk, "ordem": ordem}
    if ativo:  # caixa desmarcada não é enviada
        dados["ativa" if tipo == "turma" else "ativo"] = "on"
    return dados


def conteudo(resposta):
    assert resposta.status_code == 200
    return html.unescape(resposta.content.decode())


def texto(resposta):
    assert resposta.status_code == 200
    pagina = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", resposta.content.decode())
    return html.unescape(strip_tags(pagina.replace("<", " <")))


def numeros(resposta):
    return re.findall(r"\d+", texto(resposta))


def retrato():
    return {
        tipo: list(modelo.objects.order_by("pk").values())
        for tipo, modelo in MODELOS.items()
    }


def confere_volta_a_lista(resposta, tipo):
    assert resposta.status_code == 302
    assert urlsplit(resposta["Location"]).path == LISTAS[tipo]


def criar_alunos(turma, quantidade, ativo=True):
    prefixo = "A" if ativo else "I"
    Aluno.objects.bulk_create(
        Aluno(
            matricula=f"{prefixo}{turma.pk}-{n}",
            nome="Aluno Exemplo Almeida",
            turma=turma,
            ativo=ativo,
        )
        for n in range(quantidade)
    )


# Acesso


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS_CURSOS + ROTAS_REFEITORIOS)
@pytest.mark.parametrize("grupos", [["Cardápio"], []], ids=["cardapio", "sem-perfil"])
def test_ca06_sem_o_perfil_recebe_403(exemplos, grupos, rota, metodo):
    antes = retrato()

    dados = {"nome": "Nome Novo", "curso": exemplos["curso"].pk, "ordem": 1}
    resposta = getattr(cliente(*grupos), metodo)(montar(rota, exemplos), dados)

    assert resposta.status_code == 403
    assert retrato() == antes


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS_REFEITORIOS)
def test_ca06_perfil_alunos_recebe_403_em_refeitorios(exemplos, rota, metodo):
    antes = retrato()

    resposta = getattr(cliente("Alunos"), metodo)(
        montar(rota, exemplos), {"nome": "Nome Novo", "ativo": "on"}
    )

    assert resposta.status_code == 403
    assert retrato() == antes


@pytest.mark.parametrize("rota", ROTAS_CURSOS)
def test_ca06_perfil_alunos_abre_cursos_e_turmas(exemplos, rota):
    assert cliente("Alunos").get(montar(rota, exemplos)).status_code == 200


@pytest.mark.parametrize("tipo", ["curso", "turma"])
def test_ca06_perfil_alunos_grava_cursos_e_turmas(tipo):
    resposta = cliente("Alunos").post(rota_novo(tipo), formulario(tipo, "Nome Novo"))

    confere_volta_a_lista(resposta, tipo)
    assert MODELOS[tipo].objects.filter(nome="Nome Novo").exists()


@pytest.mark.parametrize("rota", ROTAS_CURSOS + ROTAS_REFEITORIOS)
def test_ca06_superusuario_abre_tudo(superusuario, exemplos, rota):
    assert superusuario.get(montar(rota, exemplos)).status_code == 200


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS_CURSOS + ROTAS_REFEITORIOS)
def test_ca06_anonimo_vai_para_entrar(exemplos, rota, metodo):
    antes = retrato()

    resposta = getattr(Client(), metodo)(montar(rota, exemplos))

    assert resposta.status_code == 302
    assert urlsplit(resposta["Location"]).path == "/entrar/"
    assert retrato() == antes


# Incluir e editar


@pytest.mark.parametrize("tipo", TIPOS)
def test_ca01_incluir_grava_o_nome_limpo_e_volta_a_lista(superusuario, tipo):
    resposta = superusuario.post(
        rota_novo(tipo), formulario(tipo, "  Informática   Integrado ")
    )

    confere_volta_a_lista(resposta, tipo)
    assert MODELOS[tipo].objects.filter(nome="Informática Integrado").count() == 1


@pytest.mark.parametrize("tipo", TIPOS)
def test_contrato_editar_altera_o_mesmo_objeto(superusuario, exemplos, tipo):
    objeto = exemplos[tipo]
    endereco = f"{PASTAS[tipo]}{objeto.pk}/"
    assert objeto.nome in conteudo(superusuario.get(endereco))

    resposta = superusuario.post(endereco, formulario(tipo, "Nome Novo"))

    confere_volta_a_lista(resposta, tipo)
    lido = MODELOS[tipo].objects.get()
    assert (lido.pk, lido.nome) == (objeto.pk, "Nome Novo")


@pytest.mark.parametrize("tipo", TIPOS)
def test_contrato_id_inexistente_da_404(superusuario, exemplos, tipo):
    existente = exemplos[tipo].pk
    # Sem a rota, o 404 passaria à toa.
    assert superusuario.get(f"{PASTAS[tipo]}{existente}/").status_code == 200

    endereco = f"{PASTAS[tipo]}{existente + 999}/"
    assert superusuario.get(endereco).status_code == 404
    assert superusuario.post(endereco, formulario(tipo, "Nome Novo")).status_code == 404


@pytest.mark.parametrize("nome", ["", "   ", "x" * 101], ids=["vazio", "espacos", "longo"])
@pytest.mark.parametrize("tipo", TIPOS)
def test_contrato_nome_vazio_ou_longo_e_recusado_na_tela(superusuario, exemplos, tipo, nome):
    antes = retrato()

    for endereco in (rota_novo(tipo), f"{PASTAS[tipo]}{exemplos[tipo].pk}/"):
        resposta = superusuario.post(endereco, formulario(tipo, nome))
        assert resposta.status_code == 200

    assert retrato() == antes


@pytest.mark.parametrize("tipo", TIPOS)
def test_ca02_nome_repetido_mostra_que_ja_existe(superusuario, exemplos, tipo):
    antes = retrato()
    digitado = exemplos[tipo].nome.upper()

    pagina = conteudo(superusuario.post(rota_novo(tipo), formulario(tipo, digitado + " ")))

    assert "já existe" in pagina.lower()
    assert digitado in pagina
    assert retrato() == antes


@pytest.mark.parametrize("ordem", ["abc", "99999999999999999999"])
def test_contrato_ordem_invalida_e_recusada_sem_erro_500(superusuario, exemplos, ordem):
    antes = retrato()

    pagina = conteudo(
        superusuario.post(
            "/turmas/nova/", formulario("turma", "Turma Digitada", ordem=ordem)
        )
    )

    assert "Turma Digitada" in pagina
    assert retrato() == antes


@pytest.mark.parametrize("curso", ["", "abc", "999999"])
def test_contrato_turma_sem_curso_valido_nao_e_gravada(superusuario, exemplos, curso):
    assert superusuario.get("/turmas/nova/").status_code == 200
    antes = retrato()

    dados = {**formulario("turma", "Turma Digitada"), "curso": curso}
    resposta = superusuario.post("/turmas/nova/", dados)

    assert resposta.status_code in (200, 404)
    assert retrato() == antes


def test_contrato_turma_nova_em_curso_inativo_e_recusada_na_tela(superusuario):
    curso = Curso.objects.create(nome="Curso Exemplo", ativo=False)

    pagina = conteudo(
        superusuario.post("/turmas/nova/", formulario("turma", "Turma Digitada", curso))
    )

    assert "Turma Digitada" in pagina
    assert not Turma.objects.exists()


def test_contrato_turma_nova_ja_vem_com_o_curso_do_endereco(superusuario):
    Curso.objects.create(nome="Curso Um")
    curso = Curso.objects.create(nome="Curso Dois")

    pagina = conteudo(superusuario.get("/turmas/nova/", {"curso": curso.pk}))

    marcadas = [
        marca
        for marca in re.findall(r"<option\b[^>]*>", pagina)
        if re.search(r"\sselected\b", marca)
    ]
    fixos = [
        marca for marca in re.findall(r"<input\b[^>]*>", pagina) if 'name="curso"' in marca
    ]
    assert any(f'value="{curso.pk}"' in marca for marca in marcadas + fixos)


@pytest.mark.parametrize("curso", ["abc", "999999", ""])
def test_contrato_curso_errado_no_endereco_nao_da_erro_500(superusuario, curso):
    assert superusuario.get("/turmas/nova/").status_code == 200

    resposta = superusuario.get("/turmas/nova/", {"curso": curso})

    assert resposta.status_code in (200, 404)


# Inativar


def confere_recusa_ao_inativar(navegador, tipo, objeto):
    from cadastros import services
    from cadastros.excecoes import RegraDeCadastro

    campos = {"curso": objeto.curso, "ordem": 1, "ativa": False} if tipo == "turma" else {"ativo": False}
    with pytest.raises(RegraDeCadastro) as erro:
        getattr(services, f"salvar_{tipo}")(objeto, nome="Nome Digitado", **campos)
    antes = retrato()

    pagina = conteudo(
        navegador.post(
            f"{PASTAS[tipo]}{objeto.pk}/", formulario(tipo, "Nome Digitado", ativo=False)
        )
    )

    assert str(erro.value) in pagina
    assert "Nome Digitado" in pagina
    assert retrato() == antes


def test_ca04_tela_mostra_por_que_a_turma_nao_foi_inativada(superusuario, exemplos):
    criar_alunos(exemplos["turma"], 3)

    confere_recusa_ao_inativar(superusuario, "turma", exemplos["turma"])


def test_ca05_tela_mostra_por_que_o_curso_nao_foi_inativado(superusuario, exemplos):
    confere_recusa_ao_inativar(superusuario, "curso", exemplos["curso"])


@pytest.mark.parametrize("tipo", TIPOS)
def test_ca04_ca05_inativo_continua_na_lista_marcado(superusuario, exemplos, tipo):
    if tipo == "curso":
        Turma.objects.update(ativa=False)
    objeto = exemplos[tipo]
    marcas_antes = texto(superusuario.get(LISTAS[tipo])).lower().count("inativ")

    resposta = superusuario.post(
        f"{PASTAS[tipo]}{objeto.pk}/", formulario(tipo, objeto.nome, ativo=False)
    )

    confere_volta_a_lista(resposta, tipo)
    pagina = texto(superusuario.get(LISTAS[tipo]))
    assert objeto.nome in pagina
    assert pagina.lower().count("inativ") > marcas_antes


# Listas


def test_ca07_turmas_aparecem_pela_ordem_e_depois_pelo_nome(superusuario):
    curso = Curso.objects.create(nome="Curso Exemplo")
    for nome, ordem in [("Turma Azul", 3), ("Turma Verde", 1), ("Turma Preta", 2), ("Turma Branca", 2)]:
        Turma.objects.create(curso=curso, nome=nome, ordem=ordem)

    pagina = texto(superusuario.get("/cursos/"))

    nomes = re.findall(r"Turma (?:Azul|Verde|Preta|Branca)", pagina)
    assert nomes == ["Turma Verde", "Turma Branca", "Turma Preta", "Turma Azul"]


def test_contrato_listas_levam_a_incluir_e_editar(superusuario, exemplos):
    for lista, tipos in {"/cursos/": ["curso", "turma"], "/refeitorios/": ["refeitorio"]}.items():
        enderecos = {
            urlsplit(endereco).path
            for endereco in re.findall(r'href="([^"]*)"', conteudo(superusuario.get(lista)))
        }
        for tipo in tipos:
            assert rota_novo(tipo) in enderecos
            assert f"{PASTAS[tipo]}{exemplos[tipo].pk}/" in enderecos


def test_contrato_contagem_so_considera_alunos_ativos(superusuario, exemplos):
    criar_alunos(exemplos["turma"], 37)
    criar_alunos(exemplos["turma"], 4, ativo=False)

    encontrados = numeros(superusuario.get("/cursos/"))

    assert "37" in encontrados
    assert "41" not in encontrados


def test_contrato_contagem_com_varias_turmas_no_curso(superusuario, exemplos):
    outra = Turma.objects.create(curso=exemplos["curso"], nome="Outra Turma", ordem=2)
    criar_alunos(exemplos["turma"], 37)
    criar_alunos(outra, 23)

    encontrados = numeros(superusuario.get("/cursos/"))

    # O spec não diz se a quantidade é por turma ou, como na imagem 6, por curso.
    assert {"37", "23"} <= set(encontrados) or "60" in encontrados


def test_contrato_lista_vazia_abre(superusuario):
    assert superusuario.get("/cursos/").status_code == 200
    assert superusuario.get("/refeitorios/").status_code == 200


def test_contrato_cursos_nao_faz_uma_consulta_por_curso_ou_turma(superusuario, exemplos):
    criar_alunos(exemplos["turma"], 1)

    def consultas():
        with CaptureQueriesContext(connection) as capturadas:
            assert superusuario.get("/cursos/").status_code == 200
        return len(capturadas)

    consultas()  # aquece o que o Django guarda em memória
    antes = consultas()
    for curso in (exemplos["curso"], Curso.objects.create(nome="Outro Curso")):
        for n in range(4):
            criar_alunos(Turma.objects.create(curso=curso, nome=f"Turma {n}"), 1)

    assert consultas() == antes


# Dois salvamentos ao mesmo tempo


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("tipo", TIPOS)
def test_ca02_mesmo_nome_ao_mesmo_tempo_nao_da_erro_500(superusuario, tipo):
    """O outro grava primeiro, mas só confirma quando o POST já está esperando por ele."""
    dados = formulario(tipo, "Nome Disputado")
    assert superusuario.get(rota_novo(tipo)).status_code == 200
    resultado = {}

    def enviar():
        try:
            resultado["resposta"] = superusuario.post(rota_novo(tipo), dados)
        except Exception as erro:  # noqa: BLE001 - o teste mostra o erro abaixo
            resultado["erro"] = erro
        finally:
            connection.close()

    envio = threading.Thread(target=enviar, daemon=True)
    with transaction.atomic(), connection.cursor() as cursor:
        campos = {"curso": Curso.objects.get()} if tipo == "turma" else {}
        MODELOS[tipo].objects.create(nome="Nome Disputado", **campos)
        envio.start()
        limite = time.monotonic() + 10
        esperando = False
        while envio.is_alive() and not esperando and time.monotonic() < limite:
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted"
                " AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
            )
            esperando = cursor.fetchone()[0]
            time.sleep(0.02)
    envio.join(timeout=10)

    assert not envio.is_alive()
    assert "erro" not in resultado, repr(resultado.get("erro"))
    assert "já existe" in conteudo(resultado["resposta"]).lower()
    assert MODELOS[tipo].objects.filter(nome="Nome Disputado").count() == 1
