"""Spec 011: telas de alunos e o item no menu. Todos os dados são fictícios."""

import html
import re
from urllib.parse import quote, urljoin, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils.html import strip_tags

from cadastros.models import Aluno, Curso, Turma

pytestmark = pytest.mark.django_db

ROTAS = ["/alunos/", "/alunos/novo/", "/alunos/0012/"]
NUMERO_ENORME = "9" * 30


def cliente(*grupos, superusuario=False):
    usuario = get_user_model().objects.create_user(
        username="pessoa.exemplo", password="senha-ficticia-1", is_superuser=superusuario
    )
    usuario.groups.set([Group.objects.get(name=nome) for nome in grupos])
    navegador = Client()
    navegador.force_login(usuario)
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
    return Turma.objects.create(curso=curso, nome="Outra Turma")


@pytest.fixture
def aluno(turma):
    return criar(turma, "0012", "Aluno Exemplo Almeida")


def criar(turma, matricula, nome, ativo=True):
    return Aluno.objects.create(matricula=matricula, nome=nome, turma=turma, ativo=ativo)


def retrato():
    return list(Aluno.objects.order_by("pk").values())


def conteudo(resposta):
    assert resposta.status_code == 200
    return html.unescape(resposta.content.decode())


def texto(resposta):
    """Só o que se lê na página, sem o que está em atributos."""
    assert resposta.status_code == 200
    pagina = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", resposta.content.decode())
    return " ".join(html.unescape(strip_tags(pagina.replace("<", " <"))).split())


def nomes(resposta, padrao=r"Alun[oa] Exemplo \w+"):
    return re.findall(padrao, texto(resposta))


def enderecos(resposta):
    assert resposta.status_code == 200
    return [
        html.unescape(endereco)
        for endereco in re.findall(r'href="([^"]*)"', resposta.content.decode())
    ]


def opcoes_de_turma(resposta):
    """Os valores do campo de turma e os que vêm marcados."""
    campo = re.search(r'(?s)<select\b[^>]*name="turma".*?</select>', conteudo(resposta))
    marcas = re.findall(r"<option\b[^>]*>", campo.group())
    valores = {re.search(r'value="([^"]*)"', marca).group(1) for marca in marcas}
    marcados = {
        re.search(r'value="([^"]*)"', marca).group(1)
        for marca in marcas
        if re.search(r"\sselected\b", marca)
    }
    return valores, marcados


def confere_volta_a_lista(resposta):
    assert resposta.status_code == 302
    assert urlsplit(resposta["Location"]).path == "/alunos/"


# Acesso


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS)
@pytest.mark.parametrize("grupos", [["Cardápio"], []], ids=["cardapio", "sem-perfil"])
def test_ca07_sem_o_perfil_recebe_403(aluno, grupos, rota, metodo):
    antes = retrato()

    dados = {"matricula": "0099", "nome": "Nome Novo", "turma": aluno.turma_id}
    resposta = getattr(cliente(*grupos), metodo)(rota, dados)

    assert resposta.status_code == 403
    assert retrato() == antes


@pytest.mark.parametrize("metodo", ["get", "post"])
@pytest.mark.parametrize("rota", ROTAS)
def test_ca07_anonimo_vai_para_entrar(aluno, rota, metodo):
    antes = retrato()

    resposta = getattr(Client(), metodo)(rota)

    assert resposta.status_code == 302
    assert urlsplit(resposta["Location"]).path == "/entrar/"
    assert retrato() == antes


@pytest.mark.parametrize("rota", ROTAS)
@pytest.mark.parametrize(
    ("grupos", "superusuario"), [(["Alunos"], False), ([], True)], ids=["alunos", "super"]
)
def test_ca07_perfil_alunos_e_superusuario_abrem(aluno, grupos, superusuario, rota):
    assert cliente(*grupos, superusuario=superusuario).get(rota).status_code == 200


# Filtros


def test_ca01_filtro_por_turma_mostra_so_os_dela_por_nome(navegador, turma, outra):
    vizinha = Turma.objects.create(curso=turma.curso, nome="Turma Vizinha")
    criar(turma, "1", "Aluno Exemplo Dantas")
    criar(turma, "2", "Aluno Exemplo Almeida")
    criar(turma, "3", "Aluna Exemplo Barbosa")
    criar(vizinha, "4", "Aluno Exemplo Gomes")
    criar(outra, "5", "Aluno Exemplo Lima")

    # Por nome: "Aluna" vem antes de "Aluno".
    assert nomes(navegador.get("/alunos/", {"turma": turma.pk})) == [
        "Aluna Exemplo Barbosa",
        "Aluno Exemplo Almeida",
        "Aluno Exemplo Dantas",
    ]


def test_ca01_filtro_por_curso_junta_as_turmas_dele(navegador, turma, outra):
    vizinha = Turma.objects.create(curso=turma.curso, nome="Turma Vizinha")
    criar(turma, "1", "Aluno Exemplo Dantas")
    criar(vizinha, "2", "Aluno Exemplo Almeida")
    criar(outra, "3", "Aluno Exemplo Lima")

    assert nomes(navegador.get("/alunos/", {"curso": turma.curso_id})) == [
        "Aluno Exemplo Almeida",
        "Aluno Exemplo Dantas",
    ]


def test_contrato_turma_de_outro_curso_e_ignorada(navegador, turma, outra):
    criar(turma, "1", "Aluno Exemplo Dantas")
    criar(outra, "2", "Aluno Exemplo Lima")

    filtro = {"curso": turma.curso_id, "turma": outra.pk}
    assert nomes(navegador.get("/alunos/", filtro)) == ["Aluno Exemplo Dantas"]


@pytest.mark.parametrize(
    ("filtro", "esperados"),
    [
        ({}, ["Aluno Exemplo Almeida"]),
        ({"situacao": "ativos"}, ["Aluno Exemplo Almeida"]),
        ({"situacao": "inativos"}, ["Aluno Exemplo Barbosa"]),
        ({"situacao": "todos"}, ["Aluno Exemplo Almeida", "Aluno Exemplo Barbosa"]),
        ({"situacao": "qualquer"}, ["Aluno Exemplo Almeida"]),
        ({"situacao": ""}, ["Aluno Exemplo Almeida"]),
    ],
    ids=["padrao", "ativos", "inativos", "todos", "invalida", "vazia"],
)
def test_contrato_filtro_por_situacao(navegador, aluno, filtro, esperados):
    criar(aluno.turma, "0013", "Aluno Exemplo Barbosa", ativo=False)

    assert nomes(navegador.get("/alunos/", filtro)) == esperados


@pytest.mark.parametrize("valor", ["", "abc", "-1", "1.5", "\x00", NUMERO_ENORME])
@pytest.mark.parametrize("filtro", ["curso", "turma", "pagina"])
def test_contrato_filtro_invalido_e_ignorado(navegador, aluno, filtro, valor):
    resposta = navegador.get("/alunos/", {filtro: valor})

    assert nomes(resposta) == ["Aluno Exemplo Almeida"]


@pytest.mark.parametrize("filtro", ["curso", "turma", "pagina"])
def test_contrato_filtro_inexistente_nao_da_erro_500(navegador, aluno, filtro):
    assert navegador.get("/alunos/", {filtro: "999999"}).status_code == 200


# Busca


@pytest.mark.parametrize(
    "busca", ["nobrega", "NOBREGA", "Nóbrega", "NÓBREGA", "exemplo nob", "2510", "00251099"]
)
def test_ca02_busca_por_nome_sem_acento_ou_parte_da_matricula(navegador, turma, busca):
    criar(turma, "00251099", "Aluna Exemplo Nóbrega")
    criar(turma, "777", "Aluno Exemplo Almeida")

    assert nomes(navegador.get("/alunos/", {"busca": busca})) == ["Aluna Exemplo Nóbrega"]


def test_ca02_busca_com_acento_acha_nome_sem_acento(navegador, turma):
    criar(turma, "1", "Aluno Exemplo Jose")
    criar(turma, "2", "Aluno Exemplo José")
    criar(turma, "3", "Aluno Exemplo Conceição")

    assert set(nomes(navegador.get("/alunos/", {"busca": "josé"}))) == {
        "Aluno Exemplo Jose",
        "Aluno Exemplo José",
    }
    assert nomes(navegador.get("/alunos/", {"busca": "conceicao"})) == [
        "Aluno Exemplo Conceição"
    ]


@pytest.mark.parametrize("simbolo", ["%", "_", "\\"])
def test_ca02_simbolos_da_busca_sao_texto_comum(navegador, turma, simbolo):
    criar(turma, "1", "Aluno Exemplo Almeida")
    criar(turma, "2", f"Aluno Exemplo Bar{simbolo}bosa")

    pagina = texto(navegador.get("/alunos/", {"busca": f"r{simbolo}b"}))
    assert f"Aluno Exemplo Bar{simbolo}bosa" in pagina
    assert "Almeida" not in pagina

    assert "Almeida" not in texto(navegador.get("/alunos/", {"busca": simbolo}))


@pytest.mark.parametrize("busca", ["zzz", "\x00", "'", "x" * 1000])
def test_ca02_busca_sem_resultado_ou_estranha_abre(navegador, aluno, busca):
    assert navegador.get("/alunos/", {"busca": busca}).status_code == 200


def test_ca02_busca_respeita_os_outros_filtros(navegador, turma, outra):
    criar(turma, "1", "Aluna Exemplo Nóbrega")
    criar(turma, "2", "Aluno Exemplo Nóbrega", ativo=False)
    criar(outra, "3", "Aluno Exemplo Nobregao")

    filtro = {"busca": "nobrega", "turma": turma.pk}
    assert nomes(navegador.get("/alunos/", filtro)) == ["Aluna Exemplo Nóbrega"]


# Lista


def test_contrato_lista_vazia_abre(navegador):
    assert navegador.get("/alunos/").status_code == 200


def test_contrato_50_por_pagina(navegador, turma):
    # Nomes iguais, gravados fora de ordem: o desempate é pela matrícula, para ninguém
    # sumir nem aparecer nas duas páginas.
    Aluno.objects.bulk_create(
        Aluno(matricula=f"M{n * 7 % 60:03}X", nome="Aluno Exemplo Almeida", turma=turma)
        for n in range(60)
    )

    primeira, segunda = (
        re.findall(r"M\d{3}X", texto(navegador.get("/alunos/", {"pagina": n})))
        for n in (1, 2)
    )

    assert (len(primeira), len(segunda)) == (50, 10)
    assert primeira + segunda == [f"M{n:03}X" for n in range(60)]


def test_contrato_exatamente_50_nao_tem_pagina_2(navegador, turma):
    Aluno.objects.bulk_create(
        Aluno(matricula=f"M{n:03}X", nome="Aluno Exemplo Almeida", turma=turma)
        for n in range(50)
    )

    resposta = navegador.get("/alunos/")

    assert len(re.findall(r"M\d{3}X", texto(resposta))) == 50
    assert not [endereco for endereco in enderecos(resposta) if "pagina=2" in endereco]


def test_contrato_a_paginacao_mantem_os_filtros(navegador, turma, outra):
    vizinha = Turma.objects.create(curso=turma.curso, nome="Turma Vizinha")
    # O "&" na busca só chega à página 2 se o endereço for codificado.
    for n in range(60):
        criar(turma, f"T{n}", f"Exemplo N&M {n:02}", ativo=n % 2 == 0)
    for n in range(60):
        criar(turma, f"B{n}", f"Exemplo Outro {n:02}")
        criar(vizinha, f"V{n}", f"Exemplo N&M V{n:02}")
        criar(outra, f"O{n}", f"Exemplo N&M O{n:02}")
    # O número separa os alunos das opções de curso, como "Outro Curso".
    padrao = r"Exemplo (?:N&M|Outro) [VO]?\d+"

    for filtro, prefixos in [
        ({"turma": turma.pk, "situacao": "todos", "busca": "n&m"}, "T"),
        ({"curso": turma.curso_id, "situacao": "todos", "busca": "n&m"}, "TV"),
    ]:
        esperados = {
            a.nome
            for a in Aluno.objects.all()
            if a.pk[0] in prefixos
        }
        primeira = navegador.get("/alunos/", filtro)
        proximas = [e for e in enderecos(primeira) if re.search(r"[?&]pagina=2(?!\d)", e)]
        assert proximas
        segunda = navegador.get(urljoin("/alunos/", proximas[0]))

        vistos = nomes(primeira, padrao), nomes(segunda, padrao)
        assert [len(lista) for lista in vistos] == [50, min(50, len(esperados) - 50)]
        assert not set(vistos[0]) & set(vistos[1])
        assert {*vistos[0], *vistos[1]} <= esperados


@pytest.mark.parametrize(
    "filtro",
    [{}, {"situacao": "inativos"}, {"situacao": "todos"}, {"busca": "zzz"}, {"turma": True}, {"curso": True}],
    ids=["sem-filtro", "inativos", "todos", "busca", "turma", "curso"],
)
def test_contrato_totais_sao_os_gerais_mesmo_com_filtro(navegador, outra, filtro):
    curso = Curso.objects.create(nome="Curso Exemplo")
    turmas = [
        Turma.objects.create(curso=curso, nome=f"Turma {letra}") for letra in "ABCDEFGHIJKL"
    ]
    encerrada = Turma.objects.create(curso=curso, nome="Encerrada", ativa=False)
    Aluno.objects.bulk_create(
        Aluno(
            matricula=f"M{n:03}X",
            nome="Aluno Exemplo Almeida",
            turma=turmas[n % 12] if n < 63 else encerrada,
            ativo=n < 63,
        )
        for n in range(67)
    )
    if "turma" in filtro:
        filtro = {"turma": turmas[0].pk}
    if "curso" in filtro:
        filtro = {"curso": outra.curso_id}

    encontrados = set(re.findall(r"\b\d+\b", texto(navegador.get("/alunos/", filtro))))

    # 12 turmas com aluno e 1 ativa sem aluno (`outra`); a encerrada não conta.
    assert {"63", "13"} <= encontrados
    assert not {"12", "14"} & encontrados
    if not filtro:
        assert "67" not in encontrados


def test_contrato_lista_nao_faz_uma_consulta_por_aluno(navegador, turma):
    criar(turma, "0", "Aluno Exemplo Almeida")

    def consultas():
        with CaptureQueriesContext(connection) as capturadas:
            assert navegador.get("/alunos/").status_code == 200
        return len(capturadas)

    consultas()  # aquece o que o Django guarda em memória
    antes = consultas()
    for n in range(1, 9):
        curso = Curso.objects.create(nome=f"Curso {n}")
        nova = Turma.objects.create(curso=curso, nome="Turma Exemplo")
        for vez in range(3):
            criar(nova, f"{n}{vez}", "Aluno Exemplo Barbosa")

    assert consultas() == antes


def test_contrato_lista_leva_a_incluir_e_editar(navegador, aluno):
    caminhos = {urlsplit(endereco).path for endereco in enderecos(navegador.get("/alunos/"))}

    assert {"/alunos/novo/", "/alunos/0012/"} <= caminhos


def test_contrato_nome_e_escapado_no_html(navegador, turma):
    criar(turma, "0012", "Aluno <script>alert(1)</script>")
    repetida = {"matricula": "0012", "nome": "<script>alert(1)</script>", "turma": turma.pk}

    for resposta in (
        navegador.get("/alunos/"),
        navegador.get("/alunos/0012/"),
        navegador.post("/alunos/novo/", repetida),
        navegador.get("/alunos/", {"busca": "<script>alert(1)</script>"}),
    ):
        assert resposta.status_code == 200
        pagina = resposta.content.decode()
        assert "<script>alert(1)" not in pagina
        assert "&lt;script&gt;alert(1)" in pagina


# Incluir


def test_ca03_incluir_pela_tela(navegador, turma):
    assert 'name="ativo"' not in conteudo(navegador.get("/alunos/novo/"))

    resposta = navegador.post(
        "/alunos/novo/",
        {"matricula": " 000123 ", "nome": "  Aluna   Exemplo Dantas ", "turma": turma.pk},
    )

    confere_volta_a_lista(resposta)
    assert retrato() == [
        {
            "matricula": "000123",
            "nome": "Aluna Exemplo Dantas",
            "turma_id": turma.pk,
            "ativo": True,
        }
    ]


@pytest.mark.parametrize("ativo", [True, False], ids=["ativo", "inativo"])
@pytest.mark.parametrize("digitada", ["00ab", "00AB"])
def test_ca04_matricula_repetida_leva_ao_aluno_existente(navegador, turma, ativo, digitada):
    criar(turma, "00ab", "Aluno Exemplo Almeida", ativo=ativo)
    antes = retrato()

    resposta = navegador.post(
        "/alunos/novo/",
        {"matricula": digitada, "nome": "Aluna Exemplo Dantas", "turma": turma.pk},
    )

    assert "/alunos/00ab/" in enderecos(resposta)
    assert "Aluna Exemplo Dantas" in conteudo(resposta)
    assert retrato() == antes


@pytest.mark.parametrize("digitada", ["K1", "k1"])
def test_ca04_repetida_por_caractere_parecido_leva_ao_existente(navegador, turma, digitada):
    from cadastros.excecoes import RegraDeCadastro
    from cadastros.services import incluir_aluno

    # O sinal de Kelvin parece um K e, para a restrição do banco, minúsculo é "k".
    parecida = "\u212a1"
    criar(turma, parecida, "Aluno Exemplo Almeida")
    dados = {"matricula": digitada, "nome": "Aluna Exemplo Dantas"}

    with pytest.raises(RegraDeCadastro):
        incluir_aluno(**dados, turma=turma)
    resposta = navegador.post("/alunos/novo/", {**dados, "turma": turma.pk})

    assert f"/alunos/{quote(parecida)}/" in enderecos(resposta)
    assert Aluno.objects.get().pk == parecida


@pytest.mark.parametrize("matricula", ["", "   ", "12 34", "12-34", "12\x0034", "12\u200b34", "9" * 31, "novo"])
def test_ca06_matricula_invalida_volta_ao_formulario(navegador, turma, matricula):
    resposta = navegador.post(
        "/alunos/novo/",
        {"matricula": matricula, "nome": "Aluna Exemplo Dantas", "turma": turma.pk},
    )

    assert "Aluna Exemplo Dantas" in conteudo(resposta)
    assert not Aluno.objects.exists()


@pytest.mark.parametrize("nome", ["", "   ", "Aluno\x00", "Aluno\u200b", "x" * 201])
def test_contrato_nome_invalido_volta_ao_formulario(navegador, aluno, nome):
    antes = retrato()
    dados = {"nome": nome, "turma": aluno.turma_id, "ativo": "on"}

    assert navegador.post("/alunos/0012/", dados).status_code == 200
    dados["matricula"] = "0099"
    assert navegador.post("/alunos/novo/", dados).status_code == 200

    assert retrato() == antes


def test_contrato_so_turma_ativa_pode_ser_escolhida(navegador, aluno):
    inativa = Turma.objects.create(curso=aluno.turma.curso, nome="Encerrada", ativa=False)
    antes = retrato()

    for endereco in ("/alunos/novo/", "/alunos/0012/"):
        valores, _ = opcoes_de_turma(navegador.get(endereco))
        assert str(aluno.turma_id) in valores
        assert str(inativa.pk) not in valores
        for errada in (inativa.pk, "", "abc", "999999", NUMERO_ENORME):
            dados = {"nome": "Nome Digitado", "turma": errada, "ativo": "on"}
            if endereco == "/alunos/novo/":
                dados["matricula"] = "0099"
            assert "Nome Digitado" in conteudo(navegador.post(endereco, dados))

    assert retrato() == antes


# Editar


def test_ca05_trocar_turma_e_nome_pela_tela(navegador, aluno, outra):
    pagina = navegador.get("/alunos/0012/")
    assert "Aluno Exemplo Almeida" in conteudo(pagina)
    assert opcoes_de_turma(pagina)[1] == {str(aluno.turma_id)}

    resposta = navegador.post(
        "/alunos/0012/",
        # A matrícula não muda, mesmo que alguém a envie.
        {"matricula": "9999", "nome": "Aluno Exemplo Barbosa", "turma": outra.pk, "ativo": "on"},
    )

    confere_volta_a_lista(resposta)
    assert retrato() == [
        {
            "matricula": "0012",
            "nome": "Aluno Exemplo Barbosa",
            "turma_id": outra.pk,
            "ativo": True,
        }
    ]


def test_ca05_inativar_pela_tela_nao_apaga(navegador, aluno):
    # Caixa desmarcada não é enviada.
    resposta = navegador.post("/alunos/0012/", {"nome": aluno.nome, "turma": aluno.turma_id})

    confere_volta_a_lista(resposta)
    assert Aluno.objects.get().ativo is False
    assert nomes(navegador.get("/alunos/")) == []
    assert nomes(navegador.get("/alunos/", {"situacao": "inativos"})) == [aluno.nome]


def test_contrato_nome_de_inativo_em_turma_inativa_pela_tela(navegador, turma):
    criar(turma, "0012", "Aluno Exemplo Almeida", ativo=False)
    Turma.objects.update(ativa=False)
    encerrada = Turma.objects.create(curso=turma.curso, nome="Encerrada", ativa=False)
    valores, marcados = opcoes_de_turma(navegador.get("/alunos/0012/"))
    assert marcados == {str(turma.pk)}
    assert str(encerrada.pk) not in valores
    dados = {"nome": "Aluno Exemplo Barbosa", "turma": turma.pk}

    reativar = navegador.post("/alunos/0012/", {**dados, "ativo": "on"})
    assert reativar.status_code == 200
    assert Aluno.objects.get().nome == "Aluno Exemplo Almeida"

    confere_volta_a_lista(navegador.post("/alunos/0012/", dados))
    lido = Aluno.objects.get()
    assert (lido.nome, lido.turma, lido.ativo) == ("Aluno Exemplo Barbosa", turma, False)


@pytest.mark.parametrize("matricula", ["2025/01", "A-1", "ação", "50%", "a?b#c", "a b", "%41"])
def test_contrato_endereco_aceita_matricula_ja_existente(navegador, turma, matricula):
    criar(turma, matricula, "Aluno Exemplo Almeida")
    # O caminho sai da própria lista: ela precisa codificar a matrícula.
    links = [
        endereco
        for endereco in enderecos(navegador.get("/alunos/"))
        if endereco.startswith("/alunos/") and endereco not in ("/alunos/", "/alunos/novo/")
        and "?" not in endereco
    ]

    abertos = {link for link in links if "Aluno Exemplo Almeida" in conteudo(navegador.get(link))}

    assert len(abertos) == 1
    resposta = navegador.post(
        abertos.pop(), {"nome": "Aluno Exemplo Barbosa", "turma": turma.pk, "ativo": "on"}
    )
    confere_volta_a_lista(resposta)
    lido = Aluno.objects.get()
    assert (lido.pk, lido.nome) == (matricula, "Aluno Exemplo Barbosa")


@pytest.mark.parametrize("matricula", ["12", "00121", "9" * 40, "\x00", "ação"])
def test_contrato_matricula_inexistente_da_404(navegador, aluno, matricula):
    # Sem a rota, o 404 passaria à toa.
    assert navegador.get("/alunos/0012/").status_code == 200
    endereco = f"/alunos/{quote(matricula, safe='')}/"

    assert navegador.get(endereco).status_code == 404
    dados = {"nome": "Nome Novo", "turma": aluno.turma_id, "ativo": "on"}
    assert navegador.post(endereco, dados).status_code == 404
    assert Aluno.objects.get().nome == "Aluno Exemplo Almeida"


# Menu


def itens_do_menu(resposta):
    """Pares (nome, destacado)."""
    menu = re.search(r'(?s)<nav\b[^>]*aria-label="Menu".*?</nav>', conteudo(resposta)).group()
    return {
        " ".join(nome.split()): (
            re.search(r'href="([^"]*)"', atributos).group(1),
            'aria-current="page"' in atributos,
        )
        for atributos, nome in re.findall(r"(?s)<a\b([^>]*)>(.*?)</a>", menu)
    }


@pytest.mark.parametrize(
    ("grupos", "superusuario", "aparece"),
    [(["Alunos"], False, True), ([], True, True), (["Cardápio"], False, False)],
    ids=["alunos", "super", "cardapio"],
)
def test_contrato_menu_mostra_alunos_para_quem_pode(grupos, superusuario, aparece):
    from contas import menu

    # Sem o item no menu, o caso do Cardápio passaria à toa.
    assert ("Alunos", "/alunos/") in {(item.nome, item.url) for item in menu.MENU}

    itens = itens_do_menu(cliente(*grupos, superusuario=superusuario).get("/"))

    assert ("Alunos" in itens) is aparece


@pytest.mark.parametrize(
    ("rota", "destacado"),
    [
        ("/alunos/", "Alunos"),
        ("/alunos/novo/", "Alunos"),
        ("/alunos/0012/", "Alunos"),
        ("/cursos/", "Cursos e turmas"),
        ("/turmas/nova/", "Cursos e turmas"),
        ("/turmas/{turma}/", "Cursos e turmas"),
    ],
)
def test_contrato_menu_destaca_a_tela_aberta(navegador, aluno, rota, destacado):
    itens = itens_do_menu(navegador.get(rota.format(turma=aluno.turma_id)))

    assert [nome for nome, (_, marcado) in itens.items() if marcado] == [destacado]
