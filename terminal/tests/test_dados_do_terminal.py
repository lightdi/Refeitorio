"""Testes do spec 014: tabelas e dados fictícios do terminal.

`banco.preparar` e `ficticios` são importados dentro dos testes e das fixtures,
para cada critério falhar por si. Todos os alunos daqui são inventados.
"""

import json
import os
import re
import sqlite3
import subprocess
import sys
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

PASTA_TERMINAL = Path(__file__).resolve().parents[1]
PRAZO = 60  # segundos
FORTALEZA = ZoneInfo("America/Fortaleza")

COLUNAS = {
    "curso": {"id", "nome"},
    "turma": {"id", "curso_id", "nome", "ordem"},
    "aluno": {"matricula", "nome", "turma_id"},
    "cardapio": {"data", "refeicao", "foto", "itens"},
    "registro": {
        "id",
        "matricula",
        "turma_id",
        "data",
        "refeicao",
        "tipo",
        "vai_comer",
        "registrado_em",
        "enviado",
        # Spec 024.
        "boot_id",
        "segundos_ligado",
    },
}

# Os mesmos dados do spec 003, copiados de docs/tela-aluno/prototipo-fonte.html.
TURMAS = {
    "Informática": ["1º ano", "2º ano", "3º ano"],
    "Agropecuária": ["1º A", "1º B", "2º A", "2º B", "3º A", "3º B"],
    "Educação Física": [f"{n}º período" for n in range(1, 9)],
}
SOBRENOMES = """
    Almeida Barbosa Cavalcante Dantas Estrela Ferreira Gomes Henriques Lacerda
    Leite Lima Lopes Macedo Marques Medeiros Moreira Nascimento Nóbrega Oliveira
    Pereira Pinto Queiroga Ramalho Ribeiro Rocha Sales Santos Sarmento Silva
    Soares Sousa Teixeira Vieira Xavier Zacarias
""".split()
CARDAPIO = [  # de segunda a sexta
    ["Salada", "Batata doce", "Carne suína / Frango assado", "Feijão carioca",
     "Arroz refogado", "Suco"],
    ["Salada", "Carne moída", "Arroz", "Macarrão", "Feijão macaça", "Fruta"],
    ["Salada", "Batata doce", "Frango assado", "Arroz refogado", "Feijão carioca",
     "Suco"],
    ["Salada", "Bife acebolado", "Feijão carioca", "Arroz", "Macarrão",
     "Fruta / Suco"],
    ["Salada", "Frango cozido", "Feijão macaça", "Arroz", "Farofa", "Suco"],
]
TOTAIS = {"curso": 3, "turma": 17, "aluno": 595, "cardapio": 5}

QUARTA = date(2026, 12, 16)
SEMANA = [f"2026-12-{dia}" for dia in range(14, 19)]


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


def novo_registro(**campos):
    return {
        "id": str(uuid.uuid4()),
        "matricula": "FICT0101",
        "turma_id": 1,
        "data": "2026-12-16",
        "refeicao": "almoco",
        "tipo": "presenca",
        "vai_comer": 1,
        "registrado_em": "2026-12-16T11:42:07-03:00",
        "enviado": 0,
    } | campos


def ler_registros(caminho):
    campos = list(novo_registro())
    linhas = consultar(caminho, f"SELECT {', '.join(campos)} FROM registro")
    return [dict(zip(campos, linha)) for linha in linhas]


def criar_aluno(caminho, matricula="FICT0101"):
    inserir(caminho, "curso", id=1, nome="Curso Exemplo")
    inserir(caminho, "turma", id=1, curso_id=1, nome="Turma Exemplo", ordem=1)
    inserir(
        caminho, "aluno", matricula=matricula, nome="Aluno Exemplo Almeida", turma_id=1
    )


def totais(caminho):
    return {
        tabela: consultar(caminho, f"SELECT COUNT(*) FROM {tabela}")[0][0]
        for tabela in TOTAIS
    }


def retrato(caminho):
    """Todas as linhas das tabelas do spec, sem depender da ordem física."""
    return {
        tabela: sorted(consultar(caminho, f"SELECT * FROM {tabela}"), key=repr)
        for tabela in COLUNAS
    }


def alunos_esperados():
    turmas = [(curso, turma) for curso, nomes in TURMAS.items() for turma in nomes]
    return {
        (
            f"FICT{t:02}{n:02}",
            f"{'Aluno' if n % 2 else 'Aluna'} Exemplo {sobrenome}",
            curso,
            turma,
        )
        for t, (curso, turma) in enumerate(turmas, start=1)
        for n, sobrenome in enumerate(SOBRENOMES, start=1)
    }


def conferir_itens(gravado, esperados):
    """Confere itens e ordem sem impor o formato, que o spec não define."""
    try:
        gravado = json.dumps(json.loads(gravado), ensure_ascii=False)
    except ValueError:
        pass
    resto, inicio = "", 0
    for item in esperados:
        posicao = gravado.find(item, inicio)
        assert posicao >= 0, f"falta {item!r}, ou está fora de ordem, em {gravado!r}"
        resto += gravado[inicio:posicao]
        inicio = posicao + len(item)
    resto += gravado[inicio:]
    assert not any(letra.isalnum() for letra in resto), f"sobra texto em {gravado!r}"


@pytest.fixture
def caminho(tmp_path):
    """Banco preparado e vazio."""
    from refeitorio_terminal import banco

    caminho = tmp_path / "terminal.sqlite3"
    banco.preparar(str(caminho))
    return caminho


@pytest.fixture
def gerar(tmp_path):
    from refeitorio_terminal import ficticios

    # Spec 027: as fotos vão para a pasta recebida.
    fotos = str(tmp_path / "fotos")
    return lambda caminho, hoje=QUARTA: ficticios.gerar(str(caminho), hoje, fotos)


@pytest.fixture
def rodar_comando(tmp_path):
    """Roda o comando numa pasta vazia, onde um banco fora do lugar apareceria."""
    pasta = tmp_path / "pasta-do-comando"
    pasta.mkdir()

    def rodar(caminho):
        resultado = subprocess.run(
            [sys.executable, "-m", "refeitorio_terminal.ficticios"],
            cwd=pasta,
            env={
                **os.environ,
                "PYTHONPATH": str(PASTA_TERMINAL),
                "TERMINAL_BANCO": str(caminho),
                "TERMINAL_FOTOS": str(tmp_path / "fotos"),
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=PRAZO,
        )
        # Módulo ausente também sai com erro: sem isto, a recusa passaria à toa.
        assert "No module named" not in resultado.stderr, resultado.stderr
        assert list(pasta.iterdir()) == [], "o comando ignorou o ambiente"
        return resultado

    return rodar


# --- CA-01: preparar -----------------------------------------------------


def test_ca01_banco_do_spec_005_ganha_as_tabelas_e_mantem_o_valor(tmp_path):
    from refeitorio_terminal import banco

    caminho = tmp_path / "antigo.sqlite3"
    with closing(sqlite3.connect(caminho)) as conexao, conexao:
        # Como o spec 005 criava a tabela.
        conexao.execute(
            "CREATE TABLE configuracao (chave TEXT NOT NULL PRIMARY KEY, valor TEXT)"
        )
        conexao.execute("INSERT INTO configuracao VALUES ('prova', 'Valor Exemplo')")

    banco.preparar(str(caminho))

    colunas = {
        tabela: {
            nome
            for (nome,) in consultar(
                caminho, "SELECT name FROM pragma_table_info(?)", (tabela,)
            )
        }
        for tabela in COLUNAS
    }
    assert colunas == COLUNAS
    assert consultar(caminho, "SELECT chave, valor FROM configuracao") == [
        ("prova", "Valor Exemplo")
    ]


def test_ca01_preparar_de_novo_mantem_os_dados_das_tabelas_novas(caminho):
    from refeitorio_terminal import banco

    criar_aluno(caminho)
    inserir(
        caminho, "cardapio", data="2026-12-16", refeicao="almoco", foto=None,
        itens='["Arroz"]',
    )
    inserir(caminho, "registro", **novo_registro())
    antes = retrato(caminho)

    banco.preparar(str(caminho))

    assert retrato(caminho) == antes
    assert all(len(linhas) == 1 for linhas in antes.values())


@pytest.mark.parametrize("matricula", ["000000000123", "202510008001"])
def test_contrato_matricula_e_texto_e_mantem_zeros_a_esquerda(caminho, matricula):
    criar_aluno(caminho, matricula)
    inserir(caminho, "registro", **novo_registro(matricula=matricula))

    for tabela in ("aluno", "registro"):
        assert consultar(
            caminho, f"SELECT matricula, typeof(matricula) FROM {tabela}"
        ) == [(matricula, "text")]


def test_contrato_um_cardapio_por_data_e_refeicao(caminho):
    cardapio = {
        "data": "2026-12-16", "refeicao": "almoco", "foto": None, "itens": '["Arroz"]'
    }
    inserir(caminho, "cardapio", **cardapio)

    with pytest.raises(sqlite3.IntegrityError):
        inserir(caminho, "cardapio", **cardapio)

    inserir(caminho, "cardapio", **cardapio | {"refeicao": "janta"})
    inserir(caminho, "cardapio", **cardapio | {"data": "2026-12-17"})
    assert totais(caminho)["cardapio"] == 3


# --- CA-02: registro único -----------------------------------------------


def test_ca02_recusa_outro_registro_do_mesmo_aluno_data_refeicao_e_tipo(caminho):
    primeiro = novo_registro()
    inserir(caminho, "registro", **primeiro)

    with pytest.raises(sqlite3.IntegrityError):
        # Turma, resposta e hora diferentes não fazem dele outro registro.
        inserir(
            caminho,
            "registro",
            **novo_registro(
                turma_id=2, vai_comer=0, registrado_em="2026-12-16T12:00:00-03:00"
            ),
        )

    assert ler_registros(caminho) == [primeiro]


@pytest.mark.parametrize(
    "diferente",
    [
        {"matricula": "FICT0102"},
        {"data": "2026-12-17"},
        {"refeicao": "janta"},
        {"tipo": "intencao"},
    ],
    ids=lambda campos: next(iter(campos)),
)
def test_ca02_aceita_registro_que_difere_em_um_dos_quatro_campos(caminho, diferente):
    inserir(caminho, "registro", **novo_registro())

    inserir(caminho, "registro", **novo_registro(**diferente))

    assert len(ler_registros(caminho)) == 2


def test_contrato_id_do_registro_nao_se_repete(caminho):
    primeiro = novo_registro()
    inserir(caminho, "registro", **primeiro)

    with pytest.raises(sqlite3.IntegrityError):
        inserir(
            caminho, "registro", **novo_registro(id=primeiro["id"], data="2026-12-17")
        )

    assert ler_registros(caminho) == [primeiro]


# --- CA-03: registro sem chave estrangeira -------------------------------


def test_ca03_registro_continua_inteiro_sem_o_aluno_e_a_turma(caminho):
    criar_aluno(caminho)
    registro = novo_registro()
    inserir(caminho, "registro", **registro)

    executar(caminho, "DELETE FROM aluno")
    executar(caminho, "DELETE FROM turma")

    assert (totais(caminho)["aluno"], totais(caminho)["turma"]) == (0, 0)
    assert ler_registros(caminho) == [registro]


# --- CA-04: gerar --------------------------------------------------------


def test_ca04_gerar_enche_o_banco_vazio(caminho, gerar):
    gerar(caminho)

    assert totais(caminho) == TOTAIS
    assert ler_registros(caminho) == []


def test_ca04_turmas_de_cada_curso_na_ordem_do_prototipo(caminho, gerar):
    gerar(caminho)

    turmas = {}
    for curso, turma in consultar(
        caminho,
        "SELECT curso.nome, turma.nome FROM turma "
        "JOIN curso ON curso.id = turma.curso_id ORDER BY curso.nome, turma.ordem",
    ):
        turmas.setdefault(curso, []).append(turma)
    assert turmas == TURMAS


def test_ca04_alunos_sao_os_mesmos_do_spec_003(caminho, gerar):
    gerar(caminho)

    alunos = consultar(
        caminho,
        "SELECT aluno.matricula, aluno.nome, curso.nome, turma.nome FROM aluno "
        "JOIN turma ON turma.id = aluno.turma_id "
        "JOIN curso ON curso.id = turma.curso_id",
    )
    assert len(alunos) == 595
    assert set(alunos) == alunos_esperados()


def test_ca04_cardapio_do_almoco_como_no_prototipo(caminho, gerar):
    gerar(caminho)

    linhas = consultar(
        caminho, "SELECT data, refeicao, itens FROM cardapio ORDER BY data"
    )
    assert [linha[:2] for linha in linhas] == [(dia, "almoco") for dia in SEMANA]
    for (_, _, itens), esperados in zip(linhas, CARDAPIO):
        conferir_itens(itens, esperados)


@pytest.mark.parametrize(
    ("hoje", "segunda"),
    [
        (date(2026, 12, 14), date(2026, 12, 14)),
        (date(2026, 12, 18), date(2026, 12, 14)),
        (date(2026, 12, 19), date(2026, 12, 14)),
        (date(2026, 12, 20), date(2026, 12, 14)),
        (date(2026, 12, 21), date(2026, 12, 21)),
        (date(2027, 1, 2), date(2026, 12, 28)),
    ],
    ids=["segunda", "sexta", "sabado", "domingo", "outra_segunda", "virada_do_ano"],
)
def test_ca04_cardapio_e_da_semana_que_contem_hoje(caminho, gerar, hoje, segunda):
    gerar(caminho, hoje)

    datas = consultar(caminho, "SELECT data FROM cardapio ORDER BY data")
    assert datas == [
        ((segunda + timedelta(days=n)).isoformat(),) for n in range(5)
    ]


def test_ca04_comando_enche_o_banco_do_ambiente(caminho, rodar_comando):
    antes = datetime.now(FORTALEZA).date()
    resultado = rodar_comando(caminho)
    depois = datetime.now(FORTALEZA).date()

    assert resultado.returncode == 0, resultado.stderr
    assert totais(caminho) == TOTAIS
    primeira = consultar(caminho, "SELECT MIN(data) FROM cardapio")[0][0]
    # Duas datas só se o teste atravessar a meia-noite.
    assert primeira in {
        (dia - timedelta(days=dia.weekday())).isoformat() for dia in (antes, depois)
    }


# --- CA-05: gerar de novo ------------------------------------------------


def test_ca05_gerar_de_novo_nao_duplica_e_mantem_o_registro(caminho, gerar):
    gerar(caminho)
    ((turma_id,),) = consultar(
        caminho, "SELECT turma_id FROM aluno WHERE matricula = 'FICT0101'"
    )
    registro = novo_registro(turma_id=turma_id)
    inserir(caminho, "registro", **registro)
    antes = retrato(caminho)

    gerar(caminho)

    assert totais(caminho) == TOTAIS
    assert ler_registros(caminho) == [registro]
    # Inclui os ids: o registro guarda turma_id e não pode apontar para outra turma.
    assert retrato(caminho) == antes


def test_ca05_gerar_em_outra_semana_traz_o_cardapio_dela(caminho, gerar):
    gerar(caminho)
    inserir(caminho, "registro", **novo_registro())

    gerar(caminho, QUARTA + timedelta(days=7))

    datas = {data for (data,) in consultar(caminho, "SELECT data FROM cardapio")}
    assert {f"2026-12-{dia}" for dia in range(21, 26)} <= datas
    assert totais(caminho) | {"cardapio": 5} == TOTAIS
    assert len(ler_registros(caminho)) == 1


def test_ca05_comando_de_novo_nao_duplica_e_mantem_o_registro(caminho, rodar_comando):
    assert rodar_comando(caminho).returncode == 0
    registro = novo_registro()
    inserir(caminho, "registro", **registro)

    resultado = rodar_comando(caminho)

    assert resultado.returncode == 0, resultado.stderr
    assert totais(caminho) | {"cardapio": 5} == TOTAIS
    assert ler_registros(caminho) == [registro]


# --- CA-06: aluno sem FICT -----------------------------------------------


def test_ca06_aluno_sem_fict_faz_gerar_falhar_sem_mudar_nada(caminho, gerar):
    criar_aluno(caminho, "000000000123")
    inserir(caminho, "registro", **novo_registro(matricula="000000000123"))
    antes = retrato(caminho)

    with pytest.raises(Exception):  # o spec não diz qual exceção
        gerar(caminho)

    assert retrato(caminho) == antes


def test_ca06_um_aluno_sem_fict_entre_os_ficticios_basta_para_recusar(caminho, gerar):
    gerar(caminho)
    ((turma_id,),) = consultar(
        caminho, "SELECT turma_id FROM aluno WHERE matricula = 'FICT0101'"
    )
    inserir(
        caminho, "aluno", matricula="000000000123", nome="Aluna Exemplo Barbosa",
        turma_id=turma_id,
    )
    antes = retrato(caminho)

    with pytest.raises(Exception):  # o spec não diz qual exceção
        # Outra semana: se gravasse algo, o cardápio mudaria.
        gerar(caminho, QUARTA + timedelta(days=7))

    assert retrato(caminho) == antes


def test_ca06_comando_sai_com_erro_sem_mudar_nada(caminho, rodar_comando):
    criar_aluno(caminho, "000000000123")
    antes = retrato(caminho)

    resultado = rodar_comando(caminho)

    assert resultado.returncode != 0
    assert retrato(caminho) == antes


def test_contrato_gerar_funciona_sem_banco_preparado(tmp_path):
    from refeitorio_terminal import ficticios

    caminho = tmp_path / "novo.sqlite3"

    ficticios.gerar(caminho, date(2026, 3, 4), tmp_path / "fotos")

    with closing(sqlite3.connect(caminho)) as conexao:
        assert conexao.execute("SELECT count(*) FROM aluno").fetchone() == (595,)


def test_contrato_itens_em_json_e_foto_no_formato_do_025(tmp_path):
    from refeitorio_terminal import ficticios

    caminho = tmp_path / "novo.sqlite3"

    ficticios.gerar(caminho, date(2026, 3, 4), tmp_path / "fotos")

    with closing(sqlite3.connect(caminho)) as conexao:
        linhas = conexao.execute(
            "SELECT itens, foto FROM cardapio ORDER BY data"
        ).fetchall()
    assert all(
        isinstance(item, str) for itens, _ in linhas for item in json.loads(itens)
    )
    # Spec 027: as fotos passam pela mesma rota das que vêm do servidor.
    assert len(linhas) == 5
    assert all(re.fullmatch(r"[0-9a-f]{64}\.jpg", foto) for _, foto in linhas)


def test_contrato_gerar_de_novo_mantem_o_id_das_turmas(tmp_path):
    from refeitorio_terminal import ficticios

    caminho = tmp_path / "novo.sqlite3"

    def turmas():
        with closing(sqlite3.connect(caminho)) as conexao:
            return conexao.execute(
                "SELECT id, curso_id, nome FROM turma ORDER BY id"
            ).fetchall()

    ficticios.gerar(caminho, date(2026, 3, 4), tmp_path / "fotos")
    antes = turmas()
    ficticios.gerar(caminho, date(2026, 3, 11), tmp_path / "fotos")

    assert turmas() == antes
