"""Spec 023: o pacote de dados que o terminal recebe. Todos os dados são fictícios.

As transações são de verdade: para ler tudo no mesmo instante, a montagem pode precisar
escolher o isolamento, e o PostgreSQL só deixa no começo da transação.
"""

import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from cadastros.models import Aluno, Curso, Refeitorio, Turma
from cardapios.models import Cardapio, Foto, Item, ItemDoCardapio
from refeicoes.models import Registro, Terminal
from test_receber_registros import (
    DIA,
    FORTALEZA,
    MATRICULA_DESCONHECIDA,
    MEIO_DIA,
    OUTRO_TOKEN,
    SINCRONIZAR,
    TOKEN,
    alunos_ficticios,
    chamar,
    conferir,
    do_json,
    registro,
    terminal_com_token,
)
from test_receber_simultaneo import grupos_de_volta  # noqa: F401 - vale para este arquivo

pytestmark = pytest.mark.django_db(transaction=True)

SERVIDOR = Path(__file__).resolve().parents[2]
UM_DIA = timedelta(days=1)
CAMPOS = {
    "cursos": {"id", "nome"},
    "turmas": {"id", "curso_id", "nome", "ordem"},
    "alunos": {"matricula", "nome", "turma_id"},
    "cardapios": {"data", "refeicao", "foto", "itens"},
}


# Apoio, usado também por test_pacote_simultaneo.py


def sincronizar(versao=None, *registros, token=TOKEN):
    corpo = json.dumps({"versao_dados": versao, "registros": registros})
    return chamar("post", SINCRONIZAR, token, corpo)


def receber(versao=None, **opcoes):
    """Sincroniza sem registros e devolve a versão e os dados, já conferidos no formato."""
    lido = do_json(sincronizar(versao, **opcoes))
    return conferir_formato(lido)


def conferir_formato(lido):
    versao, dados = lido["versao_dados"], lido["dados"]
    assert isinstance(versao, str) and versao, "faltou a versão dos dados"
    if dados is not None:
        assert set(dados) == set(CAMPOS)
        for parte, campos in CAMPOS.items():
            assert isinstance(dados[parte], list)
            assert all(set(linha) == campos for linha in dados[parte]), parte
    return versao, dados


def pacote(versao=None, **opcoes):
    """O mesmo, exigindo o pacote inteiro."""
    nova, dados = receber(versao, **opcoes)
    assert dados is not None, "faltou o pacote"
    return nova, dados


def sem_ordem(dados):
    """A ordem das listas não faz parte do contrato, só a dos itens do cardápio."""
    return {
        parte: sorted(linhas, key=lambda linha: json.dumps(linha, sort_keys=True))
        for parte, linhas in dados.items()
    }


def criar_foto(letra="a", **campos):
    resumo = hashlib.sha256(letra.encode()).hexdigest()
    return Foto.objects.create(
        **{"arquivo": f"{resumo}.jpg", "resumo": resumo, "descricao": "Prato exemplo", **campos}
    )


def criar_cardapio(data=DIA, itens=(), foto=None, refeicao="almoco"):
    cardapio = Cardapio.objects.create(data=data, refeicao=refeicao, foto=foto)
    por_itens(cardapio, *itens)
    return cardapio


def por_itens(cardapio, *itens):
    cardapio.itens.all().delete()
    ItemDoCardapio.objects.bulk_create(
        ItemDoCardapio(cardapio=cardapio, item=item, ordem=ordem)
        for ordem, item in enumerate(itens, start=1)
    )


def datas(dados):
    return sorted(cardapio["data"] for cardapio in dados["cardapios"])


@pytest.fixture(autouse=True)
def acertar_relogio(monkeypatch):
    """O relógio do servidor parado ao meio-dia de `DIA`. Com `None`, volta o de verdade."""
    de_verdade = timezone.now

    def acertar(quando):
        # Em UTC, como o Django devolve: quem usar o dia sem converter erra depois das 21h.
        em_utc = quando and quando.astimezone(UTC)
        monkeypatch.setattr(timezone, "now", (lambda: em_utc) if quando else de_verdade)

    acertar(MEIO_DIA)
    return acertar


@pytest.fixture(autouse=True)
def terminal():
    return terminal_com_token(TOKEN)


@pytest.fixture
def base():
    """Um pouco de tudo, com o que não pode sair marcado como "fora"."""
    curso = Curso.objects.create(nome="Curso Exemplo")
    outro_curso = Curso.objects.create(nome="Curso Sem Turma")
    curso_fora = Curso.objects.create(nome="Curso Inativo", ativo=False)
    turma = Turma.objects.create(curso=curso, nome="1º ano", ordem=5)
    outra_turma = Turma.objects.create(curso=curso, nome="2º ano", ordem=-1)
    turma_fora = Turma.objects.create(curso=curso, nome="Turma Inativa", ativa=False)
    turma_do_curso_fora = Turma.objects.create(curso=curso_fora, nome="Turma Ativa")

    def aluno(matricula, nome, turma, ativo=True):
        return Aluno.objects.create(matricula=matricula, nome=nome, turma=turma, ativo=ativo)

    arroz, feijao, sopa = (
        Item.objects.create(nome=nome) for nome in ("Arroz", "Feijão", "Sopa")
    )
    foto = criar_foto()
    return SimpleNamespace(
        curso=curso,
        outro_curso=outro_curso,
        curso_fora=curso_fora,
        turma=turma,
        outra_turma=outra_turma,
        turma_fora=turma_fora,
        turma_do_curso_fora=turma_do_curso_fora,
        aluno=aluno("00123", "Aluno Exemplo Almeida", turma),
        bia=aluno("B-7", "Aluna Exemplo Barros", turma),
        inativo=aluno("00900", "Aluno Fora Inativo", turma, ativo=False),
        da_turma_fora=aluno("00901", "Aluno Fora Turma", turma_fora),
        do_curso_fora=aluno("00902", "Aluno Fora Curso", turma_do_curso_fora),
        arroz=arroz,
        feijao=feijao,
        sopa=sopa,
        foto=foto,
        outra_foto=criar_foto("b"),
        # Nem em ordem alfabética nem na de cadastro.
        hoje=criar_cardapio(DIA, [feijao, arroz], foto),
        amanha=criar_cardapio(DIA + UM_DIA),
        cardapio_fora=criar_cardapio(DIA + 15 * UM_DIA, [sopa]),
    )


def um(objeto, **campos):
    """Altera sem passar pelo `save`, para mudar só o que está escrito."""
    assert type(objeto).objects.filter(pk=objeto.pk).update(**campos) == 1


# Conteúdo do pacote


def test_contrato_ca02_ca03_o_pacote_inteiro_so_com_o_ativo_e_os_campos_listados(base):
    _, dados = pacote()

    assert sem_ordem(dados) == sem_ordem(
        {
            "cursos": [
                {"id": base.curso.pk, "nome": "Curso Exemplo"},
                {"id": base.outro_curso.pk, "nome": "Curso Sem Turma"},
            ],
            "turmas": [
                {
                    "id": base.turma.pk, "curso_id": base.curso.pk,
                    "nome": "1º ano", "ordem": 5,
                },
                {
                    "id": base.outra_turma.pk, "curso_id": base.curso.pk,
                    "nome": "2º ano", "ordem": -1,
                },
            ],
            "alunos": [
                {
                    "matricula": "00123", "nome": "Aluno Exemplo Almeida",
                    "turma_id": base.turma.pk,
                },
                {
                    "matricula": "B-7", "nome": "Aluna Exemplo Barros",
                    "turma_id": base.turma.pk,
                },
            ],
            "cardapios": [
                {
                    "data": "2026-03-10", "refeicao": "almoco",
                    "foto": f"{base.foto.resumo}.jpg", "itens": ["Feijão", "Arroz"],
                },
                {"data": "2026-03-11", "refeicao": "almoco", "foto": None, "itens": []},
            ],
        }
    )


def test_ca01_banco_vazio_da_listas_vazias_e_uma_versao():
    versao, dados = pacote()

    assert dados == {"cursos": [], "turmas": [], "alunos": [], "cardapios": []}
    assert receber(versao) == (versao, None)


def test_contrato_item_e_foto_inativos_em_uso_vao_junto(base):
    _, antes = pacote()
    um(base.feijao, ativo=False)
    um(base.foto, ativo=False)

    _, dados = pacote()

    assert sem_ordem(dados) == sem_ordem(antes)
    assert {"Feijão", "Arroz"} == {i for c in dados["cardapios"] for i in c["itens"]}


def test_contrato_registro_recusado_nao_impede_o_pacote(base):
    bom, ruim = registro(base.aluno), registro(base.bia, matricula="99999")

    lido = conferir(
        sincronizar(None, bom, ruim),
        aceitos=[bom],
        recusados={ruim["id"]: MATRICULA_DESCONHECIDA},
    )

    _, dados = conferir_formato(lido)
    assert {a["matricula"] for a in dados["alunos"]} == {"00123", "B-7"}


def test_ca02_aluno_que_volta_a_ficar_ativo_volta_ao_pacote(base):
    versao, _ = pacote()
    um(base.curso_fora, ativo=True)
    um(base.inativo, ativo=True)
    um(base.turma_fora, ativa=True)

    _, dados = pacote(versao)

    assert {a["matricula"] for a in dados["alunos"]} == {
        "00123", "B-7", "00900", "00901", "00902"
    }


# CA-01: a versão


def test_ca01_com_a_versao_atual_os_dados_vem_nulos_e_depois_de_mudar_vem_tudo(base):
    versao, antes = pacote()
    for _ in range(2):
        assert receber(versao) == (versao, None)
    um(base.aluno, nome="Aluno Exemplo Araújo")

    nova, depois = pacote(versao)

    assert nova != versao
    [mudado] = [a for a in antes["alunos"] if a["matricula"] == "00123"]
    mudado["nome"] = "Aluno Exemplo Araújo"
    assert sem_ordem(depois) == sem_ordem(antes)
    assert receber(nova) == (nova, None)


MUDAM = {
    "nome-do-aluno": lambda b: um(b.aluno, nome="Aluno Exemplo Araújo"),
    "acento-do-aluno": lambda b: um(b.aluno, nome="Aluno Exêmplo Almeida"),
    "turma-do-aluno": lambda b: um(b.aluno, turma=b.outra_turma),
    "aluno-inativado": lambda b: um(b.aluno, ativo=False),
    "aluno-reativado": lambda b: um(b.inativo, ativo=True),
    "nome-do-curso": lambda b: um(b.curso, nome="Curso Mudado"),
    "curso-sem-turma-inativado": lambda b: um(b.outro_curso, ativo=False),
    "nome-da-turma": lambda b: um(b.turma, nome="3º ano"),
    "ordem-da-turma": lambda b: um(b.turma, ordem=6),
    "curso-da-turma": lambda b: um(b.turma, curso=b.outro_curso),
    "turma-sem-aluno-inativada": lambda b: um(b.outra_turma, ativa=False),
    "nome-do-item": lambda b: um(b.arroz, nome="Arroz integral"),
    "item-a-mais": lambda b: por_itens(b.hoje, b.feijao, b.arroz, b.sopa),
    "item-a-menos": lambda b: por_itens(b.hoje, b.feijao),
    "ordem-dos-itens": lambda b: por_itens(b.hoje, b.arroz, b.feijao),
    "foto-trocada": lambda b: um(b.hoje, foto=b.outra_foto),
    "foto-tirada": lambda b: um(b.hoje, foto=None),
    "dia-do-cardapio": lambda b: um(b.amanha, data=DIA + 2 * UM_DIA),
    "refeicao-do-cardapio": lambda b: um(b.amanha, refeicao="janta"),
    "cardapio-novo": lambda b: criar_cardapio(DIA + 3 * UM_DIA),
    "cardapio-apagado": lambda b: b.amanha.delete(),
}


@pytest.mark.parametrize("mudar", MUDAM.values(), ids=MUDAM)
def test_ca01_muda_a_versao_quando_muda_algo_do_pacote(base, mudar):
    versao, antes = pacote()
    mudar(base)

    nova, depois = pacote(versao)

    assert nova != versao
    assert sem_ordem(depois) != sem_ordem(antes)
    assert receber(nova) == (nova, None)


def tudo_fora(b):
    """Muda de uma vez tudo o que não sai no pacote."""
    um(b.inativo, nome="Outro Nome Fora", turma=b.outra_turma)
    um(b.da_turma_fora, nome="Outro Nome Fora")
    um(b.do_curso_fora, nome="Outro Nome Fora")
    um(b.turma_fora, nome="Outra Turma Inativa", ordem=9)
    um(b.turma_do_curso_fora, nome="Outra Turma Ativa")
    um(b.curso_fora, nome="Outro Curso Inativo")


NAO_MUDAM = {
    "cadastro-inativo": tudo_fora,
    "ultima-sincronizacao": lambda b: Terminal.objects.update(
        ultima_sincronizacao=MEIO_DIA - UM_DIA, recusados=7
    ),
    "terminal-e-refeitorio": lambda b: (
        Terminal.objects.update(nome="Outro Nome"),
        Refeitorio.objects.update(nome="Outro Refeitório"),
    ),
    "cardapio-fora-da-janela": lambda b: (
        um(b.cardapio_fora, foto=b.outra_foto),
        por_itens(b.cardapio_fora, b.arroz),
        criar_cardapio(DIA - UM_DIA, [b.sopa]),
    ),
    "item-sem-uso": lambda b: um(b.sopa, nome="Sopa de legumes"),
    "item-principal-ou-inativo": lambda b: um(b.arroz, principal=True, ativo=False),
    "descricao-da-foto": lambda b: um(b.foto, descricao="Outra descrição", ativo=False),
    # `alterado_em` muda.
    "cardapio-salvo-sem-mudanca": lambda b: b.hoje.save(),
    "mesmos-itens-gravados-de-novo": lambda b: por_itens(b.hoje, b.feijao, b.arroz),
}


@pytest.mark.parametrize("mudar", NAO_MUDAM.values(), ids=NAO_MUDAM)
def test_ca01_nao_muda_a_versao_com_o_que_nao_esta_no_pacote(base, mudar, acertar_relogio):
    versao, _ = pacote()
    acertar_relogio(MEIO_DIA + timedelta(minutes=5))
    mudar(base)

    assert receber(versao) == (versao, None)


def test_ca01_conteudo_que_volta_ao_que_era_tem_a_mesma_versao(base):
    versao, _ = pacote()
    um(base.turma, ordem=6)
    outra, _ = pacote(versao)
    um(base.turma, ordem=5)

    assert outra != versao
    assert receber(versao) == (versao, None)


def test_ca01_a_versao_e_a_mesma_para_os_dois_terminais(base):
    terminal_com_token(OUTRO_TOKEN, "Outro Terminal")
    versao, _ = pacote()

    assert receber(versao, token=OUTRO_TOKEN) == (versao, None)


ERRADAS = {
    "nula": "null",
    "vazia": '""',
    "desconhecida": f'"{"a" * 64}"',
    "nao-ascii": '"versão"',
    "caractere-nulo": '"\\u0000"',
    "unicode-pela-metade": '"\\ud800"',
    "numero": "123",
    "numero-enorme": "1e400",
    "verdadeiro": "true",
    "falso": "false",
    "lista-com-a-certa": '["CERTA"]',
    "objeto-com-a-certa": '{"versao": "CERTA"}',
    "certa-com-espaco": '" CERTA"',
}


@pytest.mark.parametrize("enviada", ERRADAS.values(), ids=ERRADAS)
def test_ca01_versao_nula_desconhecida_ou_de_tipo_errado_recebe_tudo(base, enviada):
    versao, dados = pacote()
    corpo = '{"versao_dados": %s, "registros": []}' % enviada.replace("CERTA", versao)

    lido = conferir_formato(do_json(chamar("post", SINCRONIZAR, corpo=corpo.encode())))

    assert lido == (versao, dados)


def test_ca01_sem_o_campo_da_versao_recebe_tudo(base):
    versao, dados = pacote()

    lido = do_json(chamar("post", SINCRONIZAR, corpo=b'{"registros": []}'))

    assert conferir_formato(lido) == (versao, dados)


def test_ca01_lotes_seguidos_so_o_primeiro_traz_os_dados(base):
    alunos = alunos_ficticios(base.turma, 60)
    versao, vieram = None, []
    for inicio in range(0, 60, 20):
        lote = [registro(aluno) for aluno in alunos[inicio : inicio + 20]]
        lido = conferir(sincronizar(versao, *lote), aceitos=lote)
        versao, dados = conferir_formato(lido)
        vieram.append(dados is not None)

    assert vieram == [True, False, False]
    assert Registro.objects.count() == 60


# CA-01: a mesma versão em qualquer processo e em qualquer ordem


def inverter_no_disco(modelo):
    """Regrava as linhas ao contrário: sem ordem pedida, o banco as devolve assim."""
    tabela, chave = modelo._meta.db_table, modelo._meta.pk.column

    def no_disco():
        cursor.execute(f"SELECT {chave} FROM {tabela} ORDER BY ctid")
        return [linha[0] for linha in cursor.fetchall()]

    with connection.cursor() as cursor:
        antes = no_disco()
        for pk in reversed(antes):
            cursor.execute(f"UPDATE {tabela} SET {chave} = {chave} WHERE {chave} = %s", [pk])
        assert no_disco() == antes[::-1] != antes


def test_ca01_a_versao_nao_depende_da_ordem_das_linhas_no_banco(base):
    """Com nomes iguais, ordenar só pelo nome não basta."""
    for n in range(4):
        curso = Curso.objects.create(nome=f"Curso {n}")
        turma = Turma.objects.create(curso=curso, nome="Turma Igual", ordem=1)
        Aluno.objects.create(matricula=f"H{n}", nome="Aluno Exemplo Igual", turma=turma)
    criar_cardapio(DIA, [base.sopa, base.arroz], refeicao="janta")
    versao, _ = pacote()

    for modelo in (Curso, Turma, Aluno, Item, Foto, Cardapio, ItemDoCardapio):
        inverter_no_disco(modelo)

    assert receber(versao) == (versao, None)


def test_ca01_a_versao_nao_depende_da_ordem_das_refeicoes_no_banco():
    """Sem os índices, que já devolveriam as refeições em ordem e esconderiam a falta dela."""
    for dia in (DIA, DIA + UM_DIA):
        for refeicao in ("janta", "cafe", "almoco"):
            criar_cardapio(dia, refeicao=refeicao)
    indices = ("enable_indexscan", "enable_indexonlyscan", "enable_bitmapscan")
    with connection.cursor() as cursor:
        try:
            for indice in indices:
                cursor.execute(f"SET {indice} = off")
            versao, _ = pacote()
            inverter_no_disco(Cardapio)

            assert receber(versao) == (versao, None)
        finally:
            for indice in indices:
                cursor.execute(f"RESET {indice}")


OUTRO_PROCESSO = """
import json, sys
import django
django.setup()
from django.test import Client
resposta = Client().post(
    sys.argv[1],
    json.dumps({"versao_dados": None, "registros": []}),
    content_type="application/json",
    headers={"host": "localhost", "authorization": f"Bearer {sys.argv[2]}"},
)
print(json.dumps(resposta.json()))
"""


def test_ca01_a_versao_e_a_mesma_em_outros_processos(base, acertar_relogio):
    """O servidor atende com vários processos, e cada um embaralha os textos de um jeito."""
    acertar_relogio(None)  # o outro processo usa o relógio de verdade
    # Longe das pontas da janela, para a meia-noite não atrapalhar.
    criar_cardapio(timezone.localdate() + 5 * UM_DIA, [base.sopa, base.arroz], base.foto)
    versao, dados = pacote()

    for semente in ("1", "2"):
        fim = subprocess.run(
            [sys.executable, "-c", OUTRO_PROCESSO, SINCRONIZAR, TOKEN],
            cwd=SERVIDOR,
            env={
                **os.environ,
                "DJANGO_SETTINGS_MODULE": "config.settings_teste",
                "BANCO_NOME": connection.settings_dict["NAME"],
                "PYTHONHASHSEED": semente,
            },
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert fim.returncode == 0, fim.stderr[-2000:]
        assert conferir_formato(json.loads(fim.stdout)) == (versao, dados)


# CA-03: a janela dos cardápios


def cardapios_em(*dias, **campos):
    for dia in dias:
        criar_cardapio(DIA + dia * UM_DIA, **campos)


def test_ca03_so_vem_de_hoje_ate_14_dias_a_frente():
    cardapios_em(-1, 0, 14, 15)

    _, dados = pacote()

    assert datas(dados) == ["2026-03-10", "2026-03-24"]


def test_ca03_vem_as_tres_refeicoes_do_dia(base):
    for refeicao in ("cafe", "janta"):
        criar_cardapio(DIA, [base.sopa], refeicao=refeicao)

    _, dados = pacote()

    assert {
        c["refeicao"]: c["itens"] for c in dados["cardapios"] if c["data"] == "2026-03-10"
    } == {"cafe": ["Sopa"], "almoco": ["Feijão", "Arroz"], "janta": ["Sopa"]}


@pytest.mark.parametrize(
    ("hora", "primeiro", "ultimo"),
    [
        (datetime(2026, 3, 10, 0, 0, tzinfo=FORTALEZA), "2026-03-10", "2026-03-24"),
        # Em UTC já é dia 11.
        (datetime(2026, 3, 10, 22, 0, tzinfo=FORTALEZA), "2026-03-10", "2026-03-24"),
        (datetime(2026, 3, 10, 23, 59, 59, tzinfo=FORTALEZA), "2026-03-10", "2026-03-24"),
        (datetime(2026, 3, 11, 0, 0, tzinfo=FORTALEZA), "2026-03-11", "2026-03-25"),
    ],
    ids=["0h", "22h", "23h59", "0h-do-dia-seguinte"],
)
def test_ca03_hoje_e_o_dia_em_fortaleza(acertar_relogio, hora, primeiro, ultimo):
    cardapios_em(*range(-1, 17))
    acertar_relogio(hora)

    _, dados = pacote()

    assert (datas(dados)[0], datas(dados)[-1], len(datas(dados))) == (primeiro, ultimo, 15)


def test_ca03_a_versao_muda_a_meia_noite_de_fortaleza_e_nao_as_21h(acertar_relogio):
    cardapios_em(0, 1)
    versao, _ = pacote()
    acertar_relogio(datetime(2026, 3, 10, 22, 0, tzinfo=FORTALEZA))
    assert receber(versao) == (versao, None)
    acertar_relogio(datetime(2026, 3, 11, 0, 0, tzinfo=FORTALEZA))

    nova, dados = pacote(versao)

    assert nova != versao
    assert datas(dados) == ["2026-03-11"]


def test_ca03_sem_mudar_o_conteudo_a_virada_do_dia_nao_muda_a_versao(acertar_relogio):
    cardapios_em(5)
    versao, _ = pacote()
    acertar_relogio(MEIO_DIA + UM_DIA)

    assert receber(versao) == (versao, None)


# CA-05: consultas e tamanho


def test_ca05_consultas_nao_crescem_com_os_alunos_nem_com_os_cardapios(base):
    def consultas(versao=None):
        with CaptureQueriesContext(connection) as capturadas:
            nova, dados = receber(versao)
        return len(capturadas), nova, dados

    consultas()  # aquece o que o Django guarda em memória
    poucas, versao, _ = consultas()
    poucas_sem_dados, _, _ = consultas(versao)

    turmas = Turma.objects.bulk_create(
        Turma(curso=base.curso, nome=f"Turma {n}", ordem=n) for n in range(20)
    )
    for n, turma in enumerate(turmas):
        alunos_ficticios(turma, 50, f"T{n:02}-")
    cardapios_em(*range(2, 15), itens=[base.arroz, base.feijao, base.sopa], foto=base.foto)

    muitas, versao, dados = consultas()
    muitas_sem_dados, _, nada = consultas(versao)

    assert (len(dados["alunos"]), len(dados["cardapios"]), nada) == (1002, 15, None)
    assert muitas <= poucas
    assert muitas_sem_dados <= poucas_sem_dados


def test_ca05_pacote_de_600_alunos_e_pequeno():
    """Cabe com folga no limite de 10 MB do terminal (025) e numa internet ruim."""
    curso = Curso.objects.create(nome="Técnico em Informática Exemplo")
    itens = Item.objects.bulk_create(Item(nome=f"Item de exemplo número {n}") for n in range(6))
    foto = criar_foto()
    for n in range(20):
        turma = Turma.objects.create(curso=curso, nome=f"{n}º ano", ordem=n)
        Aluno.objects.bulk_create(
            Aluno(
                matricula=f"2026{n:02}{m:03}",
                nome=f"Aluno Exemplo da Conceição Araújo Número {m}",
                turma=turma,
            )
            for m in range(30)
        )
    for refeicao in ("cafe", "almoco", "janta"):
        cardapios_em(*range(15), itens=itens, foto=foto, refeicao=refeicao)

    resposta = sincronizar()

    _, dados = conferir_formato(do_json(resposta))
    assert dados is not None
    assert (len(dados["alunos"]), len(dados["cardapios"])) == (600, 45)
    assert len(resposta.content) < 256 * 1024
