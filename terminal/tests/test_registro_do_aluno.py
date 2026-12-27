"""Testes do spec 015: registrar e desfazer.

`services`, `excecoes` e as rotas são buscados dentro dos testes e das fixtures,
para cada critério falhar por si. Todos os alunos daqui são inventados.
"""

import http.client
import importlib
import json
import signal
import sqlite3
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from threading import Barrier
from zoneinfo import ZoneInfo

import pytest

from test_base_do_terminal import (
    PRAZO,
    abrir_processo,  # noqa: F401 (fixture)
    aceita_conexao,
    apagar_banco,
    esperar,
    porta_livre,
)

FORTALEZA = ZoneInfo("America/Fortaleza")
MEIO_DIA = datetime(2026, 12, 16, 12, 0, 0, tzinfo=FORTALEZA)
HOJE = "2026-12-16"
# 23h30 do dia 16 em Fortaleza.
NOITE_EM_UTC = datetime(2026, 12, 17, 2, 30, 0, tzinfo=timezone.utc)

ALMEIDA, BARBOSA, CAVALCANTE = "FICT0101", "FICT0102", "FICT0103"
DA_OUTRA_TURMA = "FICT0201"
ID_ENORME = 10**30  # não cabe num inteiro do SQLite


# --- Apoio ---------------------------------------------------------------


def consultar(caminho, sql, valores=()):
    from refeitorio_terminal import banco

    with closing(banco.conectar(str(caminho))) as conexao:
        return [tuple(linha) for linha in conexao.execute(sql, valores)]


def executar(caminho, sql, valores=()):
    from refeitorio_terminal import banco

    with closing(banco.conectar(str(caminho))) as conexao, conexao:
        conexao.execute(sql, valores)


def inserir(caminho, tabela, **campos):
    marcas = ", ".join("?" for _ in campos)
    executar(
        caminho,
        f"INSERT INTO {tabela} ({', '.join(campos)}) VALUES ({marcas})",
        tuple(campos.values()),
    )


CAMPOS_REGISTRO = (
    "id", "matricula", "turma_id", "data", "refeicao", "tipo", "vai_comer",
    "registrado_em", "enviado",
)


def ler_registros(caminho):
    linhas = consultar(
        caminho,
        f"SELECT {', '.join(CAMPOS_REGISTRO)} FROM registro ORDER BY data, matricula",
    )
    return [dict(zip(CAMPOS_REGISTRO, linha)) for linha in linhas]


def ler_um_registro(caminho):
    registros = ler_registros(caminho)
    assert len(registros) == 1
    return registros[0]


def conferir_instante(texto, esperado):
    gravado = datetime.fromisoformat(texto)
    assert gravado.utcoffset() is not None, f"{texto!r} está sem fuso"
    assert gravado == esperado


def criar_alunos(caminho, turma_id, nomes):
    """Cria um aluno por nome, com matrícula na ordem inversa da lista."""
    for numero, nome in enumerate(reversed(nomes), start=1):
        inserir(
            caminho, "aluno", matricula=f"FICT9{numero:03}", nome=nome,
            turma_id=turma_id,
        )


def conferir_erro(resposta, situacao):
    """O corpo distingue o erro da regra do 404 de uma rota que não existe."""
    assert resposta.status_code == situacao, resposta.get_data(as_text=True)
    corpo = resposta.get_json()
    assert isinstance(corpo, dict), "o erro não veio em JSON"
    assert set(corpo) == {"erro"}
    assert isinstance(corpo["erro"], str) and corpo["erro"].strip()


def ler_json(resposta):
    assert resposta.status_code == 200, resposta.get_data(as_text=True)
    return json.loads(resposta.data)


def postar(cliente, matricula, vai_comer=True):
    return cliente.post(
        "/api/registros", json={"matricula": matricula, "vai_comer": vai_comer}
    )


def listar(cliente, turma_id=1):
    return ler_json(cliente.get(f"/api/turmas/{turma_id}/alunos"))


def situacoes(cliente, turma_id=1):
    return [(a["matricula"], a["registrado"]) for a in listar(cliente, turma_id)]


@pytest.fixture
def vazio(tmp_path):
    """Banco preparado e com a data confirmada (spec 018), sem nenhum dado."""
    from refeitorio_terminal import banco, relogio

    caminho = tmp_path / "terminal.sqlite3"
    banco.preparar(str(caminho))
    # Com o boot_id de verdade: vale também para o processo real do CA-04.
    relogio.confirmar(str(caminho), MEIO_DIA)
    return caminho


@pytest.fixture
def caminho(vazio):
    """Um curso com duas turmas: três alunos na primeira e um na segunda."""
    inserir(vazio, "curso", id=1, nome="Curso Exemplo")
    inserir(vazio, "turma", id=1, curso_id=1, nome="1º ano", ordem=1)
    inserir(vazio, "turma", id=2, curso_id=1, nome="2º ano", ordem=2)
    for matricula, nome, turma_id in (
        (CAVALCANTE, "Aluno Exemplo Cavalcante", 1),
        (ALMEIDA, "Aluno Exemplo Almeida", 1),
        (BARBOSA, "Aluna Exemplo Barbosa", 1),
        (DA_OUTRA_TURMA, "Aluno Exemplo Dantas", 2),
    ):
        inserir(vazio, "aluno", matricula=matricula, nome=nome, turma_id=turma_id)
    # Em ordem alfabética, "Aluna" vem antes de "Aluno": Barbosa é a primeira.
    return vazio


@pytest.fixture
def relogio(monkeypatch):
    """Troca o relógio das rotas; o teste muda a hora em `relogio["agora"]`."""
    # O pacote tem um atributo `rotas`, que é o blueprint: aqui é o módulo.
    modulo = importlib.import_module("refeitorio_terminal.rotas")
    hora = {"agora": MEIO_DIA}
    # raising=False: sem a função, cada teste falha pela rota que falta.
    monkeypatch.setattr(modulo, "agora", lambda: hora["agora"], raising=False)
    return hora


@pytest.fixture
def ligar(relogio):
    """Cria o app sobre um banco, como o terminal faz ao iniciar."""

    def ligar(caminho):
        from refeitorio_terminal import criar_app

        return criar_app({"TERMINAL_BANCO": str(caminho)})

    return ligar


@pytest.fixture
def cliente(ligar, caminho):
    return ligar(caminho).test_client()


@pytest.fixture
def services(caminho):
    from refeitorio_terminal import services

    return services


# --- CA-01: registrar ----------------------------------------------------


def test_ca01_registrar_grava_todos_os_campos(caminho, cliente):
    resposta = postar(cliente, ALMEIDA)

    assert ler_json(resposta) == {"matricula": ALMEIDA, "registrado": True}
    registro = ler_um_registro(caminho)
    uuid.UUID(registro["id"])
    conferir_instante(registro["registrado_em"], MEIO_DIA)
    assert {
        campo: registro[campo]
        for campo in CAMPOS_REGISTRO
        if campo not in ("id", "registrado_em")
    } == {
        "matricula": ALMEIDA,
        "turma_id": 1,
        "data": HOJE,
        "refeicao": "almoco",
        "tipo": "presenca",
        "vai_comer": 1,
        "enviado": 0,
    }


def test_ca01_quem_registrou_vai_para_o_fim_da_lista(cliente):
    assert situacoes(cliente) == [
        (BARBOSA, False), (ALMEIDA, False), (CAVALCANTE, False)
    ]

    assert postar(cliente, BARBOSA).status_code == 200

    assert situacoes(cliente) == [
        (ALMEIDA, False), (CAVALCANTE, False), (BARBOSA, True)
    ]


def test_ca01_registrados_ficam_em_ordem_alfabetica_e_nao_de_chegada(cliente):
    for matricula in (CAVALCANTE, ALMEIDA, BARBOSA):
        assert postar(cliente, matricula).status_code == 200

    assert situacoes(cliente) == [
        (BARBOSA, True), (ALMEIDA, True), (CAVALCANTE, True)
    ]


def test_ca01_registrar_pela_funcao_grava_a_turma_do_aluno(caminho, services):
    services.registrar(str(caminho), DA_OUTRA_TURMA, lambda: MEIO_DIA)

    registro = ler_um_registro(caminho)
    assert (registro["matricula"], registro["turma_id"]) == (DA_OUTRA_TURMA, 2)
    assert (registro["data"], registro["vai_comer"]) == (HOJE, 1)


def test_contrato_registrar_de_novo_atualiza_o_mesmo_registro(
    caminho, cliente, relogio
):
    assert postar(cliente, ALMEIDA).status_code == 200
    primeiro = ler_um_registro(caminho)
    relogio["agora"] = depois = MEIO_DIA + timedelta(minutes=5)

    resposta = postar(cliente, ALMEIDA)

    assert ler_json(resposta) == {"matricula": ALMEIDA, "registrado": True}
    registro = ler_um_registro(caminho)
    conferir_instante(registro["registrado_em"], depois)
    assert registro | {"registrado_em": primeiro["registrado_em"]} == primeiro


@pytest.mark.parametrize(
    "outro", [{"refeicao": "janta"}, {"tipo": "intencao"}], ids=["janta", "intencao"]
)
def test_contrato_so_a_presenca_no_almoco_conta_como_registrado(
    caminho, cliente, outro
):
    registro = {
        "id": str(uuid.uuid4()), "matricula": ALMEIDA, "turma_id": 1, "data": HOJE,
        "refeicao": "almoco", "tipo": "presenca", "vai_comer": 1,
        "registrado_em": MEIO_DIA.isoformat(), "enviado": 1,
    } | outro
    inserir(caminho, "registro", **registro)

    assert (ALMEIDA, False) in situacoes(cliente)
    conferir_erro(postar(cliente, ALMEIDA, False), 409)
    assert ler_registros(caminho) == [registro]


# --- CA-02: desfazer -----------------------------------------------------


def test_ca02_desfazer_volta_a_pendente_no_mesmo_registro(caminho, cliente, relogio):
    assert postar(cliente, BARBOSA).status_code == 200
    primeiro = ler_um_registro(caminho)
    relogio["agora"] = depois = MEIO_DIA + timedelta(minutes=1)

    resposta = postar(cliente, BARBOSA, False)

    assert ler_json(resposta) == {"matricula": BARBOSA, "registrado": False}
    registro = ler_um_registro(caminho)
    assert (registro["id"], registro["vai_comer"]) == (primeiro["id"], 0)
    conferir_instante(registro["registrado_em"], depois)
    assert situacoes(cliente) == [
        (BARBOSA, False), (ALMEIDA, False), (CAVALCANTE, False)
    ]


def test_ca02_registrar_depois_de_desfazer_usa_o_mesmo_registro(caminho, services):
    services.registrar(str(caminho), ALMEIDA, lambda: MEIO_DIA)
    primeiro = ler_um_registro(caminho)
    services.desfazer(
        str(caminho), ALMEIDA, lambda: MEIO_DIA + timedelta(minutes=1)
    )
    depois = MEIO_DIA + timedelta(minutes=2)

    services.registrar(str(caminho), ALMEIDA, lambda: depois)

    registro = ler_um_registro(caminho)
    assert (registro["id"], registro["vai_comer"]) == (primeiro["id"], 1)
    conferir_instante(registro["registrado_em"], depois)


def test_ca02_desfazer_nao_mexe_no_registro_do_colega(caminho, cliente):
    assert postar(cliente, ALMEIDA).status_code == 200
    assert postar(cliente, BARBOSA).status_code == 200

    assert postar(cliente, ALMEIDA, False).status_code == 200

    assert situacoes(cliente) == [
        (ALMEIDA, False), (CAVALCANTE, False), (BARBOSA, True)
    ]


def test_contrato_desfazer_sem_ter_registrado_responde_409(caminho, cliente):
    conferir_erro(postar(cliente, ALMEIDA, False), 409)

    assert ler_registros(caminho) == []


# --- CA-03: enviado ------------------------------------------------------


@pytest.mark.parametrize("vai_comer", [False, True], ids=["desfazer", "registrar"])
def test_ca03_mudar_um_registro_enviado_marca_para_enviar(caminho, cliente, vai_comer):
    assert postar(cliente, ALMEIDA).status_code == 200
    executar(caminho, "UPDATE registro SET enviado = 1")

    assert postar(cliente, ALMEIDA, vai_comer).status_code == 200

    registro = ler_um_registro(caminho)
    assert (registro["vai_comer"], registro["enviado"]) == (int(vai_comer), 0)


def test_ca03_mudar_um_registro_mantem_enviado_o_do_colega(caminho, cliente):
    assert postar(cliente, ALMEIDA).status_code == 200
    assert postar(cliente, BARBOSA).status_code == 200
    executar(caminho, "UPDATE registro SET enviado = 1")

    assert postar(cliente, ALMEIDA, False).status_code == 200

    assert [(r["matricula"], r["enviado"]) for r in ler_registros(caminho)] == [
        (ALMEIDA, 0), (BARBOSA, 1)
    ]


# --- CA-04: morte à força ------------------------------------------------


def postar_por_http(porta, corpo):
    # http.client não usa o proxy do ambiente.
    with closing(
        http.client.HTTPConnection("127.0.0.1", porta, timeout=PRAZO)
    ) as conexao:
        conexao.request(
            "POST", "/api/registros", json.dumps(corpo),
            {"Content-Type": "application/json"},
        )
        resposta = conexao.getresponse()
        return resposta.status, resposta.read()


@pytest.mark.parametrize("pedidos", [[True], [True, False]], ids=["registrar", "desfazer"])
def test_ca04_registro_confirmado_sobrevive_ao_sigkill(
    caminho, abrir_processo, pedidos  # noqa: F811
):
    porta = porta_livre()
    processo, saida = abrir_processo(
        "-m", "refeitorio_terminal",
        TERMINAL_BANCO=str(caminho), TERMINAL_PORTA=str(porta),
    )
    esperar(
        lambda: aceita_conexao("127.0.0.1", porta), processo, saida, "aceitar conexão"
    )

    respostas = [
        postar_por_http(porta, {"matricula": ALMEIDA, "vai_comer": vai_comer})
        for vai_comer in pedidos
    ]
    processo.send_signal(signal.SIGKILL)

    assert processo.wait(timeout=PRAZO) == -signal.SIGKILL
    assert [situacao for situacao, _ in respostas] == [200] * len(pedidos)
    registro = ler_um_registro(caminho)
    assert (registro["matricula"], registro["vai_comer"]) == (ALMEIDA, int(pedidos[-1]))


# --- CA-05: falha ao gravar ----------------------------------------------


def fazer_gravacao_falhar(caminho):
    """Com FAIL, a linha já mudada só some se a transação for desfeita."""
    for operacao in ("INSERT", "UPDATE"):
        executar(
            caminho,
            f"CREATE TRIGGER falha_{operacao} AFTER {operacao} ON registro "
            "BEGIN SELECT RAISE(FAIL, 'falha simulada'); END",
        )


def consertar_gravacao(caminho):
    for operacao in ("INSERT", "UPDATE"):
        executar(caminho, f"DROP TRIGGER falha_{operacao}")


def test_ca05_falha_ao_registrar_responde_503_e_nao_grava(caminho, cliente):
    fazer_gravacao_falhar(caminho)

    conferir_erro(postar(cliente, ALMEIDA), 503)

    assert ler_registros(caminho) == []
    assert (ALMEIDA, False) in situacoes(cliente)
    consertar_gravacao(caminho)
    assert postar(cliente, ALMEIDA).status_code == 200


def test_ca05_falha_ao_desfazer_responde_503_e_mantem_o_registro(caminho, cliente):
    assert postar(cliente, ALMEIDA).status_code == 200
    executar(caminho, "UPDATE registro SET enviado = 1")
    antes = ler_registros(caminho)
    fazer_gravacao_falhar(caminho)

    conferir_erro(postar(cliente, ALMEIDA, False), 503)

    assert ler_registros(caminho) == antes
    assert (ALMEIDA, True) in situacoes(cliente)


def test_ca05_banco_travado_por_outra_conexao_responde_503(caminho, cliente):
    with closing(sqlite3.connect(caminho, isolation_level=None)) as outra:
        outra.execute("BEGIN IMMEDIATE")
        resposta = postar(cliente, ALMEIDA)
        outra.execute("ROLLBACK")

    conferir_erro(resposta, 503)
    assert ler_registros(caminho) == []
    assert postar(cliente, ALMEIDA).status_code == 200


def test_ca05_banco_inacessivel_responde_503_nas_rotas_que_gravam(caminho, cliente):
    # Um diretório no lugar do arquivo bloqueia até o root, ao contrário do chmod.
    apagar_banco(caminho)
    caminho.mkdir()

    conferir_erro(postar(cliente, ALMEIDA), 503)
    conferir_erro(cliente.put("/api/escolha", json={"turma_id": 1}), 503)


# --- CA-06: data de Fortaleza --------------------------------------------


@pytest.mark.parametrize(
    "agora",
    [NOITE_EM_UTC, NOITE_EM_UTC.astimezone(FORTALEZA)],
    ids=["hora_em_utc", "hora_em_fortaleza"],
)
def test_ca06_23h30_grava_a_data_de_fortaleza(caminho, services, agora):
    services.registrar(str(caminho), ALMEIDA, lambda: agora)

    registro = ler_um_registro(caminho)
    assert registro["data"] == HOJE
    conferir_instante(registro["registrado_em"], agora)


def test_ca06_lista_desfazer_e_cardapio_usam_a_data_de_fortaleza(
    caminho, services, cliente, relogio
):
    inserir(
        caminho, "cardapio", data=HOJE, refeicao="almoco", foto=None,
        itens='["Arroz"]',
    )
    relogio["agora"] = NOITE_EM_UTC
    services.registrar(str(caminho), ALMEIDA, lambda: MEIO_DIA)

    assert (ALMEIDA, True) in situacoes(cliente)
    assert ler_json(cliente.get("/api/cardapio"))["itens"] == ["Arroz"]
    assert postar(cliente, ALMEIDA, False).status_code == 200
    assert ler_um_registro(caminho)["vai_comer"] == 0


def test_contrato_relogio_das_rotas_tem_fuso_e_a_hora_atual():
    agora = importlib.import_module("refeitorio_terminal.rotas").agora

    antes = datetime.now(timezone.utc)
    lido = agora()
    depois = datetime.now(timezone.utc)

    assert lido.utcoffset() is not None
    # Um segundo de folga, para quem descarta os microssegundos.
    assert antes - timedelta(seconds=1) <= lido <= depois


# --- CA-07: registro de ontem --------------------------------------------


def test_ca07_registro_de_ontem_nao_vale_hoje(caminho, cliente, relogio):
    relogio["agora"] = MEIO_DIA - timedelta(days=1)
    assert postar(cliente, ALMEIDA).status_code == 200
    de_ontem = ler_um_registro(caminho)
    relogio["agora"] = MEIO_DIA

    assert (ALMEIDA, False) in situacoes(cliente)
    conferir_erro(postar(cliente, ALMEIDA, False), 409)
    assert ler_registros(caminho) == [de_ontem]

    assert postar(cliente, ALMEIDA).status_code == 200
    registros = ler_registros(caminho)
    assert registros[0] == de_ontem
    assert [r["data"] for r in registros] == ["2026-12-15", HOJE]
    assert registros[1]["id"] != de_ontem["id"]


# --- CA-08: ordem do português -------------------------------------------

ORDENS = {
    "acento": ["Ana Exemplo", "Ângela Exemplo", "Bruno Exemplo", "Célia Exemplo",
               "Davi Exemplo", "Édson Exemplo", "Fábio Exemplo", "Ícaro Exemplo",
               "Joana Exemplo", "Olga Exemplo", "Óscar Exemplo", "Úrsula Exemplo",
               "Zélia Exemplo"],
    # O acento só desempata: quem decide é o resto do nome.
    "acento_no_meio": ["José Exemplo Almeida", "Jose Exemplo Barbosa",
                       "José Exemplo Cavalcante", "Jose Exemplo Dantas"],
    "cedilha": ["Exemplo Franca Almeida", "Exemplo França Barbosa",
                "Exemplo Franca Cavalcante", "Exemplo Franco Almeida"],
    "maiusculas": ["ALBERTO EXEMPLO", "ana exemplo", "Beatriz Exemplo",
                   "CARLOS EXEMPLO", "daniel exemplo", "ÉRICA EXEMPLO",
                   "érico exemplo", "Fabiana Exemplo"],
    "compostos": ["Ana Exemplo", "Ana Zélia Exemplo", "Anabela Exemplo",
                  "Maria Exemplo da Silva", "Maria Exemplo Damasceno",
                  "Maria Exemplo de Sousa", "Mariana Exemplo"],
}


@pytest.mark.parametrize("nomes", ORDENS.values(), ids=ORDENS)
def test_ca08_pendentes_e_registrados_na_ordem_do_portugues(caminho, cliente, nomes):
    inserir(caminho, "turma", id=3, curso_id=1, nome="3º ano", ordem=3)
    criar_alunos(caminho, 3, nomes)

    pendentes = listar(cliente, 3)
    for aluno in pendentes:
        assert postar(cliente, aluno["matricula"]).status_code == 200
    registrados = listar(cliente, 3)

    assert [aluno["nome"] for aluno in pendentes] == nomes
    assert [aluno["nome"] for aluno in registrados] == nomes
    assert all(aluno["registrado"] is True for aluno in registrados)


def test_ca08_acento_gravado_como_caractere_separado_nao_muda_a_ordem(
    caminho, cliente
):
    nomes = ["Ana Exemplo", "Ângela Exemplo", "Bruno Exemplo"]
    inserir(caminho, "turma", id=3, curso_id=1, nome="3º ano", ordem=3)
    criar_alunos(caminho, 3, [unicodedata.normalize("NFD", nome) for nome in nomes])

    lidos = [aluno["nome"] for aluno in listar(cliente, 3)]

    assert [unicodedata.normalize("NFC", nome) for nome in lidos] == nomes


# --- CA-09: última escolha -----------------------------------------------


def escolher(cliente, turma_id):
    resposta = cliente.put("/api/escolha", json={"turma_id": turma_id})
    # A decisão registrada no spec não fixa o corpo da resposta do PUT.
    assert resposta.status_code in (200, 204), resposta.get_data(as_text=True)


def primeira_turma(cliente):
    return ler_json(cliente.get("/api/turmas"))[0]["turmas"][0]["id"]


def test_ca09_escolha_volta_depois_de_reiniciar(caminho, cliente, ligar):
    escolher(cliente, 1)
    escolher(cliente, 2)

    religado = ligar(caminho).test_client()

    assert ler_json(religado.get("/api/escolha")) == {"turma_id": 2}


def test_ca09_turma_que_nao_existe_mais_da_a_primeira(caminho, cliente, ligar):
    inserir(caminho, "turma", id=3, curso_id=1, nome="3º ano", ordem=0)
    escolher(cliente, 2)
    executar(caminho, "DELETE FROM aluno WHERE turma_id = 2")
    executar(caminho, "DELETE FROM turma WHERE id = 2")

    religado = ligar(caminho).test_client()

    assert primeira_turma(religado) == 3  # pela ordem, não pelo id
    assert ler_json(religado.get("/api/escolha")) == {"turma_id": 3}


def test_ca09_sem_escolha_guardada_da_a_primeira(cliente):
    assert ler_json(cliente.get("/api/escolha")) == {"turma_id": primeira_turma(cliente)}


def test_ca09_sem_nenhuma_turma_a_escolha_e_nula(vazio, ligar):
    cliente = ligar(vazio).test_client()

    assert ler_json(cliente.get("/api/escolha")) == {"turma_id": None}


@pytest.mark.parametrize("turma_id", [999, ID_ENORME], ids=["desconhecida", "enorme"])
def test_ca09_escolher_turma_desconhecida_da_404_e_mantem_a_anterior(
    cliente, turma_id
):
    escolher(cliente, 2)

    conferir_erro(cliente.put("/api/escolha", json={"turma_id": turma_id}), 404)

    assert ler_json(cliente.get("/api/escolha")) == {"turma_id": 2}


# --- CA-10: fila de 35 ---------------------------------------------------


def test_ca10_35_alunos_em_sequencia_ficam_gravados_uma_vez_cada(caminho, cliente):
    inserir(caminho, "turma", id=3, curso_id=1, nome="3º ano", ordem=3)
    criar_alunos(caminho, 3, [f"Aluno Exemplo {numero:02}" for numero in range(35)])
    fila = [aluno["matricula"] for aluno in listar(cliente, 3)]
    assert len(fila) == 35

    respostas = [postar(cliente, matricula).status_code for matricula in fila]

    assert respostas == [200] * 35
    registros = ler_registros(caminho)
    assert [r["matricula"] for r in registros] == sorted(fila)
    assert len({r["id"] for r in registros}) == 35
    assert all((r["vai_comer"], r["turma_id"]) == (1, 3) for r in registros)


def test_ca10_dois_pedidos_iguais_ao_mesmo_tempo_deixam_um_registro(caminho, ligar):
    app = ligar(caminho)
    inserir(caminho, "turma", id=3, curso_id=1, nome="3º ano", ordem=3)
    criar_alunos(caminho, 3, [f"Aluno Exemplo {numero:02}" for numero in range(20)])
    matriculas = [f"FICT9{numero:03}" for numero in range(1, 21)]
    largada = Barrier(2, timeout=PRAZO)

    def pedir(matricula):
        largada.wait()
        return postar(app.test_client(), matricula).status_code

    # Vinte rodadas, para a corrida ter chance de aparecer.
    with ThreadPoolExecutor(max_workers=2) as executor:
        for matricula in matriculas:
            pedidos = [executor.submit(pedir, matricula) for _ in range(2)]
            assert [pedido.result() for pedido in pedidos] == [200, 200]

    assert [r["matricula"] for r in ler_registros(caminho)] == matriculas


# --- Contrato: turmas e alunos -------------------------------------------


def test_contrato_turmas_do_curso_na_ordem_do_cadastro(vazio, ligar):
    inserir(vazio, "curso", id=7, nome="Curso Exemplo")
    for id_turma, nome, ordem in ((1, "3º ano", 3), (2, "1º ano", 1), (3, "2º ano", 2)):
        inserir(vazio, "turma", id=id_turma, curso_id=7, nome=nome, ordem=ordem)

    resposta = ligar(vazio).test_client().get("/api/turmas")

    assert ler_json(resposta) == [
        {
            "id": 7,
            "nome": "Curso Exemplo",
            "turmas": [
                {"id": 2, "nome": "1º ano"},
                {"id": 3, "nome": "2º ano"},
                {"id": 1, "nome": "3º ano"},
            ],
        }
    ]


def test_contrato_cada_curso_traz_so_as_suas_turmas(caminho, cliente):
    inserir(caminho, "curso", id=2, nome="Outro Curso Exemplo")
    inserir(caminho, "turma", id=3, curso_id=2, nome="1º ano", ordem=1)

    cursos = ler_json(cliente.get("/api/turmas"))

    assert {c["id"]: [t["id"] for t in c["turmas"]] for c in cursos} == {
        1: [1, 2], 2: [3]
    }


def test_contrato_sem_turmas_a_lista_vem_vazia(vazio, ligar):
    assert ler_json(ligar(vazio).test_client().get("/api/turmas")) == []


def test_contrato_aluno_traz_matricula_final_nome_e_registrado(caminho, cliente):
    inserir(caminho, "turma", id=3, curso_id=1, nome="3º ano", ordem=3)
    inserir(
        caminho, "aluno", matricula="000000000123", nome="Aluna Exemplo Estrela",
        turma_id=3,
    )

    assert listar(cliente, 3) == [
        {
            "matricula": "000000000123",
            "final": "0123",
            "nome": "Aluna Exemplo Estrela",
            "registrado": False,
        }
    ]


def test_contrato_turma_sem_aluno_da_lista_vazia(caminho, cliente):
    inserir(caminho, "turma", id=3, curso_id=1, nome="3º ano", ordem=3)

    assert listar(cliente, 3) == []


@pytest.mark.parametrize("turma_id", [999, ID_ENORME], ids=["desconhecida", "enorme"])
def test_contrato_alunos_de_turma_desconhecida_da_404(cliente, turma_id):
    conferir_erro(cliente.get(f"/api/turmas/{turma_id}/alunos"), 404)


# --- Contrato: cardápio --------------------------------------------------


@pytest.mark.parametrize("foto", ["quarta.jpg", None], ids=["com_foto", "sem_foto"])
def test_contrato_cardapio_do_almoco_de_hoje(caminho, cliente, foto):
    itens = ["Salada", "Feijão macaça", "Arroz"]
    for data, refeicao, foto_do_dia, itens_do_dia in (
        (HOJE, "almoco", foto, itens),
        (HOJE, "janta", "janta.jpg", ["Sopa"]),
        ("2026-12-17", "almoco", "quinta.jpg", ["Macarrão"]),
    ):
        inserir(
            caminho, "cardapio", data=data, refeicao=refeicao, foto=foto_do_dia,
            itens=json.dumps(itens_do_dia),
        )

    assert ler_json(cliente.get("/api/cardapio")) == {"itens": itens, "foto": foto}


def test_contrato_sem_almoco_hoje_o_cardapio_e_nulo(caminho, cliente, services):
    for data, refeicao in ((HOJE, "janta"), ("2026-12-15", "almoco")):
        inserir(
            caminho, "cardapio", data=data, refeicao=refeicao, foto=None,
            itens='["Arroz"]',
        )

    assert services.cardapio_do_dia(str(caminho), MEIO_DIA) is None
    assert ler_json(cliente.get("/api/cardapio")) is None
    # O registro continua funcionando sem cardápio.
    assert postar(cliente, ALMEIDA).status_code == 200


# --- Contrato: erros -----------------------------------------------------


@pytest.mark.parametrize("vai_comer", [True, False], ids=["registrar", "desfazer"])
def test_contrato_matricula_desconhecida_da_404(caminho, cliente, vai_comer):
    conferir_erro(postar(cliente, "FICT9999", vai_comer), 404)

    assert ler_registros(caminho) == []


@pytest.mark.parametrize(
    "chamar",
    [
        lambda s, c: s.registrar(c, "FICT9999", lambda: MEIO_DIA),
        lambda s, c: s.desfazer(c, "FICT9999", lambda: MEIO_DIA),
        lambda s, c: s.desfazer(c, ALMEIDA, lambda: MEIO_DIA),
        lambda s, c: s.listar_alunos(c, 999, MEIO_DIA),
        lambda s, c: s.guardar_escolha(c, 999),
    ],
    ids=["registrar_desconhecida", "desfazer_desconhecida", "desfazer_sem_registro",
         "listar_turma_desconhecida", "escolher_turma_desconhecida"],
)
def test_contrato_erro_de_regra_usa_excecao_do_pacote(caminho, services, chamar):
    # O contrato fixa o módulo das exceções, não os nomes.
    with pytest.raises(Exception) as erro:
        chamar(services, str(caminho))

    assert erro.type.__module__ == "refeitorio_terminal.excecoes"
    assert ler_registros(caminho) == []


CORPOS_INVALIDOS = {
    "json_quebrado": '{"matricula": ',
    "vazio": "",
    "nulo": "null",
    "lista": "[]",
    "texto": '"FICT0101"',
    "sem_campos": "{}",
    "sem_matricula": '{"vai_comer": true}',
    "sem_vai_comer": '{"matricula": "FICT0101"}',
    "matricula_numero": '{"matricula": 101, "vai_comer": true}',
    "matricula_nula": '{"matricula": null, "vai_comer": true}',
    "matricula_lista": '{"matricula": ["FICT0101"], "vai_comer": true}',
    "vai_comer_texto": '{"matricula": "FICT0101", "vai_comer": "true"}',
    "vai_comer_um": '{"matricula": "FICT0101", "vai_comer": 1}',
    "vai_comer_zero": '{"matricula": "FICT0101", "vai_comer": 0}',
    "vai_comer_nulo": '{"matricula": "FICT0101", "vai_comer": null}',
}


@pytest.mark.parametrize("corpo", CORPOS_INVALIDOS.values(), ids=CORPOS_INVALIDOS)
def test_contrato_corpo_invalido_no_registro_da_400(caminho, cliente, corpo):
    conferir_erro(
        cliente.post("/api/registros", data=corpo, content_type="application/json"),
        400,
    )

    assert ler_registros(caminho) == []


ESCOLHAS_INVALIDAS = {
    "json_quebrado": '{"turma_id": ',
    "lista": "[]",
    "sem_turma": "{}",
    "nula": '{"turma_id": null}',
    "texto": '{"turma_id": "1"}',
    # Em Python, True == 1: sem conferir o tipo, escolheria a turma 1.
    "booleano": '{"turma_id": true}',
}


@pytest.mark.parametrize("corpo", ESCOLHAS_INVALIDAS.values(), ids=ESCOLHAS_INVALIDAS)
def test_contrato_corpo_invalido_na_escolha_da_400(cliente, corpo):
    escolher(cliente, 2)

    conferir_erro(
        cliente.put("/api/escolha", data=corpo, content_type="application/json"), 400
    )

    assert ler_json(cliente.get("/api/escolha")) == {"turma_id": 2}


@pytest.mark.parametrize(
    "tipo",
    ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data"],
)
def test_contrato_rotas_que_gravam_recusam_o_que_um_formulario_envia(
    caminho, cliente, tipo
):
    # São os tipos que outra página consegue enviar sem pedir permissão (CORS).
    conferir_erro(
        cliente.post(
            "/api/registros",
            data=json.dumps({"matricula": ALMEIDA, "vai_comer": True}),
            content_type=tipo,
        ),
        400,
    )
    escolher(cliente, 2)
    conferir_erro(
        cliente.put(
            "/api/escolha", data=json.dumps({"turma_id": 1}), content_type=tipo
        ),
        400,
    )

    assert ler_registros(caminho) == []
    assert ler_json(cliente.get("/api/escolha")) == {"turma_id": 2}


# --- Detalhes fechados pela sessão principal -----------------------------


def test_contrato_desfazer_de_novo_continua_pendente_no_mesmo_registro(
    caminho, cliente
):
    assert postar(cliente, ALMEIDA).status_code == 200
    assert postar(cliente, ALMEIDA, False).status_code == 200
    primeiro = ler_um_registro(caminho)

    resposta = postar(cliente, ALMEIDA, False)

    assert ler_json(resposta) == {"matricula": ALMEIDA, "registrado": False}
    # O relógio do teste está parado: a hora só avança 1 milésimo (spec 026).
    depois = datetime.fromisoformat(primeiro["registrado_em"]) + timedelta(milliseconds=1)
    registro = ler_um_registro(caminho)
    conferir_instante(registro["registrado_em"], depois)
    assert registro | {"registrado_em": None} == primeiro | {"registrado_em": None}


def test_contrato_cursos_por_id_e_turmas_por_ordem(vazio, ligar):
    inserir(vazio, "curso", id=2, nome="Curso A")
    inserir(vazio, "curso", id=1, nome="Curso B")
    inserir(vazio, "turma", id=1, curso_id=1, nome="1º ano", ordem=2)
    inserir(vazio, "turma", id=2, curso_id=1, nome="2º ano", ordem=1)
    inserir(vazio, "turma", id=3, curso_id=2, nome="1º ano", ordem=1)
    cliente = ligar(vazio).test_client()

    cursos = ler_json(cliente.get("/api/turmas"))

    assert [(c["id"], [t["id"] for t in c["turmas"]]) for c in cursos] == [
        (1, [2, 1]), (2, [3])
    ]
    assert ler_json(cliente.get("/api/escolha")) == {"turma_id": 2}


def test_contrato_guardar_a_escolha_devolve_a_turma(cliente):
    resposta = cliente.put("/api/escolha", json={"turma_id": 2})

    assert ler_json(resposta) == {"turma_id": 2}
