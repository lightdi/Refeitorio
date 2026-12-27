"""Testes dos specs 027 (versão dos dados e fotos do cardápio) e 033 (relógio na tela).

O que a tela faz com `X-Dados` é JavaScript, que o projeto não testa com o pytest: aqui
fica só o lado do Flask. Os alunos são inventados, e as fotos, geradas na hora.
"""

import hashlib
import http.client
import json
import re
from contextlib import closing
from datetime import date, datetime, timedelta, timezone

import pytest

from test_base_do_terminal import (
    abrir_processo,  # noqa: F401 (fixture)
    aceita_conexao,
    apagar_banco,
    esperar,
    porta_livre,
)
from test_data_ao_ligar import sudo  # noqa: F401 (proteção automática do spec 018)
from test_registro_do_aluno import (
    ALMEIDA,
    HOJE,
    MEIO_DIA,
    caminho,  # noqa: F401 (fixture)
    consultar,
    executar,
    inserir,
    ler_json,
    listar,
    relogio,  # noqa: F401 (fixture)
    vazio,  # noqa: F401 (fixture)
)

VERSAO = "a1" * 32
OUTRA_VERSAO = "b2" * 32
NOME_DA_FOTO = re.compile(r"[0-9a-f]{64}\.jpg")
DIA = 24 * 60 * 60
QUARTA = date(2026, 12, 16)


# --- Apoio ---------------------------------------------------------------


def criar_foto(marca=b"prato"):
    """Começa e termina como um JPEG; a rota não olha o conteúdo."""
    return b"\xff\xd8\xff\xe0" + marca + b"\xff\xd9"


def nome_da_foto(conteudo):
    return f"{hashlib.sha256(conteudo).hexdigest()}.jpg"


def guardar_foto(pasta, conteudo, nome=None):
    pasta.mkdir(exist_ok=True)
    nome = nome or nome_da_foto(conteudo)
    (pasta / nome).write_bytes(conteudo)
    return nome


def guardar_versao(caminho, versao):
    executar(
        caminho,
        "INSERT INTO configuracao (chave, valor) VALUES ('versao_dados', ?) "
        "ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
        (versao,),
    )


def sincronizar_dados(caminho, versao, alunos):
    """Troca os dados como a rotina do spec 025."""
    from refeitorio_terminal import banco, pacote

    dados = {
        "cursos": [{"id": 1, "nome": "Curso Exemplo"}],
        "turmas": [{"id": 1, "curso_id": 1, "nome": "1º ano", "ordem": 1}],
        "alunos": [
            {"matricula": matricula, "nome": nome, "turma_id": 1}
            for matricula, nome in alunos
        ],
        "cardapios": [],
    }
    pacote.conferir(dados)
    with closing(banco.conectar(str(caminho))) as conexao, conexao:
        pacote.trocar(conexao, dados, versao)


def conferir_tela(resposta):
    """A tela do aluno inteira, com o dia e sem guardar no navegador."""
    assert resposta.status_code == 200
    assert resposta.mimetype == "text/html"
    assert resposta.headers["X-Hoje"] == HOJE
    assert resposta.headers["Cache-Control"] == "no-store"


def ler_versao(resposta):
    conferir_tela(resposta)
    assert "X-Dados" in resposta.headers, "a tela não diz a versão dos dados"
    return resposta.headers["X-Dados"]


def conferir_404(resposta):
    """Sem cache longo: a foto que falta hoje pode chegar no próximo ciclo."""
    assert resposta.status_code == 404
    assert not resposta.cache_control.max_age
    assert not resposta.cache_control.immutable


@pytest.fixture
def fotos(tmp_path):
    """A pasta das fotos, que ainda não existe."""
    return tmp_path / "fotos"


@pytest.fixture
def ligar(relogio, fotos):  # noqa: F811
    def ligar(caminho, pasta=fotos):
        from refeitorio_terminal import criar_app

        app = criar_app({"TERMINAL_BANCO": str(caminho), "TERMINAL_FOTOS": str(pasta)})
        return app.test_client()

    return ligar


@pytest.fixture
def cliente(ligar, caminho):  # noqa: F811
    return ligar(caminho)


@pytest.fixture
def boa(fotos, cliente):
    """Uma foto que a rota serve: sem ela, todo 404 passaria só por faltar a rota."""
    nome = guardar_foto(fotos, criar_foto())
    resposta = cliente.get(f"/fotos/{nome}")
    assert resposta.status_code == 200, "GET /fotos/<nome> não serve a foto guardada"
    return nome


# --- CA-01: a versão dos dados -------------------------------------------


@pytest.mark.parametrize("metodo", ["get", "head"])
def test_ca01_x_dados_e_a_versao_guardada(caminho, cliente, metodo):  # noqa: F811
    guardar_versao(caminho, VERSAO)

    assert ler_versao(getattr(cliente, metodo)("/")) == VERSAO


@pytest.mark.parametrize("metodo", ["get", "head"])
def test_ca01_x_dados_vem_vazio_antes_da_primeira_sincronizacao(cliente, metodo):
    assert ler_versao(getattr(cliente, metodo)("/")) == ""


def test_ca01_x_dados_vem_vazio_sem_nenhum_aluno(ligar, vazio):  # noqa: F811
    assert ler_versao(ligar(vazio).get("/")) == ""


def test_ca01_aluno_sincronizado_muda_a_versao_sem_religar(caminho, cliente):  # noqa: F811
    antes = ler_versao(cliente.head("/"))
    alunos = [(ALMEIDA, "Aluno Exemplo Almeida")]

    sincronizar_dados(caminho, VERSAO, alunos)
    assert antes != ler_versao(cliente.head("/")) == VERSAO

    sincronizar_dados(caminho, OUTRA_VERSAO, [*alunos, ("FICT0199", "Aluno Exemplo Zacarias")])
    assert ler_versao(cliente.head("/")) == OUTRA_VERSAO
    assert [aluno["matricula"] for aluno in listar(cliente)] == [ALMEIDA, "FICT0199"]


def test_ca01_a_versao_nao_muda_sozinha_nem_com_um_registro(caminho, cliente):  # noqa: F811
    guardar_versao(caminho, VERSAO)
    assert ler_versao(cliente.head("/")) == VERSAO

    corpo = {"matricula": ALMEIDA, "vai_comer": True}
    assert cliente.post("/api/registros", json=corpo).status_code == 200

    assert ler_versao(cliente.head("/")) == VERSAO


def estragar(caminho):
    apagar_banco(caminho)
    caminho.write_bytes(b"isto nao e um banco" * 500)


def tirar_a_tabela(caminho):
    executar(caminho, "DROP TABLE configuracao")


def trocar_por_pasta(caminho):
    apagar_banco(caminho)
    caminho.mkdir()


def perder_a_pasta(caminho):
    """Um arquivo no lugar da pasta: aqui a falha é OSError, e não do SQLite."""
    caminho.parent.rename(caminho.parent.with_name("sumiu"))
    caminho.parent.write_bytes(b"")


@pytest.mark.parametrize("metodo", ["get", "head"])
@pytest.mark.parametrize(
    "falhar", [estragar, tirar_a_tabela, trocar_por_pasta, perder_a_pasta]
)
def test_contrato_banco_falhando_nao_derruba_a_tela(
    tmp_path, ligar, caminho, falhar, metodo  # noqa: F811
):
    pasta = tmp_path / "banco"
    pasta.mkdir()
    movido = pasta / caminho.name
    guardar_versao(caminho, VERSAO)
    consultar(caminho, "PRAGMA wal_checkpoint(TRUNCATE)")
    caminho.rename(movido)
    cliente = ligar(movido)
    assert ler_versao(cliente.get("/")) == VERSAO

    falhar(movido)
    resposta = getattr(cliente, metodo)("/")

    conferir_tela(resposta)
    # Vazio diria "nunca sincronizou", e a versão antiga, "nada mudou".
    assert "X-Dados" not in resposta.headers


def test_contrato_a_versao_volta_quando_o_banco_volta(caminho, cliente):  # noqa: F811
    guardar_versao(caminho, VERSAO)
    assert ler_versao(cliente.head("/")) == VERSAO
    executar(caminho, "ALTER TABLE configuracao RENAME TO guardada")
    conferir_tela(cliente.head("/"))

    executar(caminho, "ALTER TABLE guardada RENAME TO configuracao")

    assert ler_versao(cliente.head("/")) == VERSAO


def test_contrato_a_politica_de_conteudo_da_tela_continua(cliente):
    resposta = cliente.get("/")

    politica = {
        nome: valores
        for nome, *valores in map(
            str.split, resposta.headers["Content-Security-Policy"].split(";")
        )
    }
    proprio, nada = ["'self'"], ["'none'"]
    assert politica == {
        "default-src": nada, "script-src": proprio, "style-src": proprio,
        "img-src": proprio, "font-src": proprio, "connect-src": proprio,
        "base-uri": nada, "form-action": nada, "frame-ancestors": nada,
    }


# --- Spec 033: relógio e última atualização ------------------------------


def guardar_sincronizacao(caminho, valor):
    from refeitorio_terminal.relogio import CHAVE_SINCRONIZACAO

    executar(
        caminho,
        "INSERT INTO configuracao (chave, valor) VALUES (?, ?) "
        "ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
        (CHAVE_SINCRONIZACAO, valor),
    )


def ler_hora_da_tela(resposta, cabecalho):
    conferir_tela(resposta)
    assert cabecalho in resposta.headers, f"a tela não manda {cabecalho}"
    instante = datetime.fromisoformat(resposta.headers[cabecalho])
    assert instante.utcoffset() == timedelta(hours=-3), "não está no fuso de Fortaleza"
    return instante


@pytest.mark.parametrize("metodo", ["get", "head"])
def test_033_ca01_a_tela_traz_a_hora_e_a_ultima_sincronizacao(
    caminho, cliente, metodo  # noqa: F811
):
    # Gravada em outro fuso: a tela tem de converter.
    sincronizada = (MEIO_DIA - timedelta(minutes=7)).astimezone(timezone.utc)
    guardar_sincronizacao(caminho, sincronizada.isoformat())

    resposta = getattr(cliente, metodo)("/")

    assert ler_hora_da_tela(resposta, "X-Agora") == MEIO_DIA
    assert ler_hora_da_tela(resposta, "X-Atualizado-Em") == sincronizada


@pytest.mark.parametrize(
    "valor",
    [None, "", "ontem", "2026-13-45T99:99:00-03:00", "0001-01-01T00:00:00+14:00"],
    ids=["nunca", "vazio", "texto", "data-que-nao-existe", "fora-do-calendario"],
)
def test_033_ca02_sem_hora_valida_vem_vazio_e_a_tela_abre(
    caminho, cliente, valor  # noqa: F811
):
    if valor is not None:
        guardar_sincronizacao(caminho, valor)

    resposta = cliente.get("/")

    conferir_tela(resposta)
    assert resposta.headers.get("X-Atualizado-Em") == ""


def test_033_ca03_sincronizacao_sem_novidade_so_muda_a_hora(caminho, cliente):  # noqa: F811
    guardar_versao(caminho, VERSAO)
    primeira, segunda = MEIO_DIA - timedelta(minutes=10), MEIO_DIA - timedelta(minutes=5)

    for instante in (primeira, segunda):
        guardar_sincronizacao(caminho, instante.isoformat())
        resposta = cliente.head("/")
        assert ler_hora_da_tela(resposta, "X-Atualizado-Em") == instante
        assert ler_versao(resposta) == VERSAO


# --- Fotos ---------------------------------------------------------------


@pytest.mark.parametrize("metodo", ["get", "head"])
def test_contrato_foto_guardada_vem_inteira_com_nosniff_e_cache_longo(
    fotos, cliente, metodo
):
    conteudo = criar_foto()
    nome = guardar_foto(fotos, conteudo)

    resposta = getattr(cliente, metodo)(f"/fotos/{nome}")

    assert resposta.status_code == 200
    assert resposta.data == (conteudo if metodo == "get" else b"")
    assert resposta.mimetype == "image/jpeg"
    assert resposta.headers["X-Content-Type-Options"] == "nosniff"
    assert (resposta.cache_control.max_age or 0) >= 30 * DIA
    assert not resposta.cache_control.no_cache
    assert not resposta.cache_control.no_store


def test_contrato_nome_com_hexadecimal_maiusculo_vale_como_no_025(fotos, cliente):
    conteudo = criar_foto()
    nome = nome_da_foto(conteudo).removesuffix(".jpg").upper() + ".jpg"
    guardar_foto(fotos, conteudo, nome)

    resposta = cliente.get(f"/fotos/{nome}")

    assert resposta.status_code == 200
    assert resposta.data == conteudo


def test_contrato_pasta_relativa_e_a_mesma_da_rotina(
    tmp_path, monkeypatch, ligar, caminho  # noqa: F811
):
    """O padrão é `fotos`, que a rotina do 025 abre a partir da pasta atual."""
    monkeypatch.chdir(tmp_path)
    nome = guardar_foto(tmp_path / "fotos", criar_foto())

    assert ligar(caminho, "fotos").get(f"/fotos/{nome}").status_code == 200


def test_contrato_a_pasta_das_fotos_pode_ser_um_link(tmp_path, ligar, caminho):  # noqa: F811
    nome = guardar_foto(tmp_path / "cartao", criar_foto())
    (tmp_path / "atalho").symlink_to(tmp_path / "cartao")

    assert ligar(caminho, tmp_path / "atalho").get(f"/fotos/{nome}").status_code == 200


HEXA = "c" * 64
CAMINHOS = {
    "sobe": f"../{HEXA}.jpg",
    "sobe-codificado": f"%2e%2e%2f{HEXA}.jpg",
    "sobe-codificado-duas-vezes": f"%252e%252e%252f{HEXA}.jpg",
    "contrabarra": f"..%5c{HEXA}.jpg",
    "dentro-de-pasta": f"pasta/{HEXA}.jpg",
    "dentro-de-pasta-codificado": f"pasta%2f{HEXA}.jpg",
    "pasta-e-volta": f"pasta/../../{HEXA}.jpg",
    "ponto": f"./{HEXA}.jpg",
    "banco": "../terminal.sqlite3",
    "banco-codificado": "..%2fterminal.sqlite3",
    "vazio": "",
    "ponto-ponto": "..",
}


@pytest.mark.parametrize("nome", CAMINHOS.values(), ids=CAMINHOS)
def test_ca04_nome_com_caminho_da_404(tmp_path, fotos, cliente, boa, nome):
    # Há foto com nome certo nos lugares aonde o caminho leva.
    guardar_foto(tmp_path, criar_foto(b"fora"), f"{HEXA}.jpg")
    guardar_foto(fotos / "pasta", criar_foto(b"pasta"), f"{HEXA}.jpg")

    conferir_404(cliente.get(f"/fotos/{nome}"))


def test_ca04_caminho_absoluto_da_404(tmp_path, cliente, boa):
    guardar_foto(tmp_path, criar_foto(b"fora"), f"{HEXA}.jpg")
    absoluto = f"{tmp_path}/{HEXA}.jpg"

    for nome in (absoluto, absoluto.replace("/", "%2f")):
        conferir_404(cliente.get(f"/fotos/{nome}"))


# Todos existem na pasta: só o formato os recusa.
FORA_DO_FORMATO = {
    "parcial": f"{HEXA}.jpg.parcial",
    "extensao-maiuscula": f"{HEXA}.JPG",
    "outra-extensao": f"{HEXA}.png",
    "sem-extensao": HEXA,
    "curto": f"{HEXA[1:]}.jpg",
    "comprido": f"{HEXA}c.jpg",
    "nao-hexadecimal": f"{'g' * 64}.jpg",
    "algarismo-de-outra-escrita": f"{'٣' * 64}.jpg",
    "quebra-de-linha": f"{HEXA}.jpg\n",
    "espaco": f" {HEXA}.jpg",
    "oculto": ".env",
    "nome-antigo": "quarta.jpg",
}


@pytest.mark.parametrize("nome", FORA_DO_FORMATO.values(), ids=FORA_DO_FORMATO)
def test_contrato_nome_fora_do_formato_da_404(fotos, cliente, boa, nome):
    guardar_foto(fotos, criar_foto(b"outra"), nome)

    conferir_404(cliente.get("/fotos/" + nome.replace("\n", "%0a").replace(" ", "%20")))


def test_contrato_byte_nulo_no_nome_da_404(cliente, boa):
    conferir_404(cliente.get(f"/fotos/{boa}%00"))
    conferir_404(cliente.get(f"/fotos/{boa}%00.jpg"))


def test_contrato_foto_que_falta_da_404_e_aparece_quando_chega(fotos, cliente, boa):
    conteudo = criar_foto(b"atrasada")
    nome = nome_da_foto(conteudo)
    conferir_404(cliente.get(f"/fotos/{nome}"))

    guardar_foto(fotos, conteudo)

    assert cliente.get(f"/fotos/{nome}").data == conteudo


def test_contrato_sem_a_pasta_das_fotos_da_404(fotos, cliente, boa):
    fotos.rename(fotos.with_name("sumiu"))

    conferir_404(cliente.get(f"/fotos/{boa}"))


def test_contrato_link_para_fora_da_pasta_da_404(tmp_path, fotos, cliente, boa):
    fora = tmp_path / "segredo.txt"
    fora.write_text("conteudo de fora")
    (fotos / f"{HEXA}.jpg").symlink_to(fora)

    resposta = cliente.get(f"/fotos/{HEXA}.jpg")

    conferir_404(resposta)
    assert b"conteudo de fora" not in resposta.data


@pytest.mark.parametrize("destino", ["pasta", "link-quebrado"])
def test_contrato_o_que_nao_e_arquivo_da_404(tmp_path, fotos, cliente, boa, destino):
    if destino == "pasta":
        (fotos / f"{HEXA}.jpg").mkdir()
    else:
        (fotos / f"{HEXA}.jpg").symlink_to(tmp_path / "nao-existe")

    conferir_404(cliente.get(f"/fotos/{HEXA}.jpg"))


def test_contrato_a_foto_nao_depende_do_banco(caminho, cliente, boa):  # noqa: F811
    estragar(caminho)

    assert cliente.get(f"/fotos/{boa}").status_code == 200


def test_ca05_cardapio_diz_so_o_nome_da_foto_mesmo_que_ela_falte(
    fotos, caminho, cliente  # noqa: F811
):
    nome = nome_da_foto(criar_foto())
    inserir(
        caminho, "cardapio", data=HOJE, refeicao="almoco", foto=nome,
        itens=json.dumps(["Arroz", "Feijão"], ensure_ascii=False),
    )
    esperado = {"itens": ["Arroz", "Feijão"], "foto": nome}
    assert ler_json(cliente.get("/api/cardapio")) == esperado

    guardar_foto(fotos, criar_foto())

    assert ler_json(cliente.get("/api/cardapio")) == esperado
    assert cliente.get(f"/fotos/{esperado['foto']}").data == criar_foto()


# --- Fotos fictícias do desenvolvimento ----------------------------------


@pytest.fixture
def gerar(tmp_path, fotos, monkeypatch):
    """Numa pasta vazia: o padrão `fotos` apareceria nela, e não no projeto."""
    from refeitorio_terminal import ficticios

    pasta = tmp_path / "pasta-atual"
    pasta.mkdir()
    monkeypatch.chdir(pasta)
    monkeypatch.delenv("TERMINAL_FOTOS", raising=False)
    yield lambda caminho, hoje=QUARTA: ficticios.gerar(str(caminho), hoje, str(fotos))
    assert list(pasta.iterdir()) == [], "gerar não usou a pasta recebida"


def ler_pasta(pasta):
    return {arquivo.name: arquivo.read_bytes() for arquivo in pasta.iterdir()}


def ler_fotos_do_cardapio(caminho):
    linhas = consultar(caminho, "SELECT foto FROM cardapio ORDER BY data")
    return [foto for (foto,) in linhas]


def test_contrato_fotos_ficticias_passam_pela_mesma_rota(vazio, gerar, ligar, fotos):  # noqa: F811
    gerar(vazio)

    nomes = ler_fotos_do_cardapio(vazio)
    guardadas = ler_pasta(fotos)
    assert len(set(nomes)) == 5
    assert set(guardadas) == set(nomes)
    cliente = ligar(vazio)
    for nome, conteudo in guardadas.items():
        assert NOME_DA_FOTO.fullmatch(nome)
        assert nome == nome_da_foto(conteudo)
        assert conteudo.startswith(b"\xff\xd8\xff"), "não é um JPEG"
        assert cliente.get(f"/fotos/{nome}").data == conteudo
    # MEIO_DIA é a quarta-feira da semana gerada.
    assert MEIO_DIA.date() == QUARTA
    assert ler_json(cliente.get("/api/cardapio"))["foto"] == nomes[2]


def test_contrato_gerar_de_novo_repoe_a_foto_que_falta(vazio, gerar, fotos):  # noqa: F811
    gerar(vazio)
    antes = ler_pasta(fotos)
    (fotos / min(antes)).unlink()

    gerar(vazio)

    assert ler_pasta(fotos) == antes


def test_contrato_com_aluno_real_gerar_nao_grava_foto(vazio, gerar, fotos):  # noqa: F811
    from refeitorio_terminal import ficticios

    inserir(vazio, "curso", id=1, nome="Curso Exemplo")
    inserir(vazio, "turma", id=1, curso_id=1, nome="1º ano", ordem=1)
    inserir(
        vazio, "aluno", matricula="000000000123", nome="Aluno Exemplo Almeida",
        turma_id=1,
    )

    with pytest.raises(ficticios.BancoComAlunoReal):
        gerar(vazio)

    assert not fotos.exists() or ler_pasta(fotos) == {}


# --- No processo de verdade ----------------------------------------------


def test_contrato_no_waitress_a_tela_e_as_fotos_respondem_igual(
    abrir_processo, caminho, fotos, tmp_path  # noqa: F811
):
    nome = guardar_foto(fotos, criar_foto())
    guardar_foto(tmp_path, criar_foto(b"fora"), f"{HEXA}.jpg")
    porta = porta_livre()
    processo, saida = abrir_processo(
        "-m", "refeitorio_terminal", TERMINAL_BANCO=str(caminho),
        TERMINAL_PORTA=str(porta), TERMINAL_FOTOS=str(fotos),
        TERMINAL_AJUSTAR_RELOGIO="/bin/true",
    )
    esperar(lambda: aceita_conexao("127.0.0.1", porta), processo, saida, "responder")

    def pedir(metodo, endereco):
        # http.client manda o caminho como está, sem resolver o `..`.
        with closing(http.client.HTTPConnection("127.0.0.1", porta, timeout=10)) as conexao:
            conexao.request(metodo, endereco)
            resposta = conexao.getresponse()
            return resposta.status, resposta.headers, resposta.read()

    situacao, cabecalhos, _ = pedir("HEAD", "/")
    assert (situacao, cabecalhos["X-Dados"]) == (200, "")
    assert datetime.fromisoformat(cabecalhos["X-Hoje"])
    guardar_versao(caminho, VERSAO)
    assert pedir("HEAD", "/")[1]["X-Dados"] == VERSAO

    situacao, _, conteudo = pedir("GET", f"/fotos/{nome}")
    assert (situacao, conteudo) == (200, criar_foto())
    for sobe in (f"../{HEXA}.jpg", f"%2e%2e/{HEXA}.jpg", f"..%2f{HEXA}.jpg"):
        assert pedir("GET", f"/fotos/{sobe}")[0] == 404
