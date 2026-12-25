"""Spec 020: terminais, registros e registros incertos. Todos os dados são fictícios.

Os modelos são importados dentro das funções para cada critério falhar por si.
A gravação usa `bulk_create` e `update`, que não passam por `save` nem
`full_clean`: quem precisa recusar é o banco.
"""

import uuid
from datetime import date, datetime, timedelta, timezone as fuso

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from cadastros.models import Aluno, Curso, Refeitorio, Turma

pytestmark = pytest.mark.django_db

DIA = date(2027, 2, 10)
FORTALEZA = fuso(timedelta(hours=-3))
REGISTRADO_EM = datetime(2027, 2, 10, 11, 42, 7, tzinfo=FORTALEZA)
RECEBIDO_EM = datetime(2027, 2, 10, 11, 45, 0, tzinfo=FORTALEZA)

OS_DOIS = pytest.mark.parametrize("nome_do_modelo", ["Registro", "RegistroIncerto"])


def modelo_por_nome(nome):
    from refeicoes import models

    return getattr(models, nome)


def criar_turma(nome="1º ano"):
    curso, _ = Curso.objects.get_or_create(nome="Curso Exemplo")
    return Turma.objects.create(curso=curso, nome=nome)


def criar_aluno(turma=None, matricula="00123", nome="Aluno Exemplo Almeida"):
    return Aluno.objects.create(
        matricula=matricula, nome=nome, turma=turma or criar_turma()
    )


def criar_refeitorio(nome="Refeitório Exemplo"):
    return Refeitorio.objects.create(nome=nome)


def gravar(modelo, **campos):
    return modelo.objects.bulk_create([modelo(**campos)])[0]


def criar_terminal(nome="Terminal Exemplo", refeitorio=None, **campos):
    return gravar(
        modelo_por_nome("Terminal"),
        nome=nome,
        refeitorio=refeitorio or criar_refeitorio(),
        **campos,
    )


def campos_do_registro(**trocas):
    """Campos válidos. Só cria aluno e terminal se não vierem em `trocas`."""
    aluno = trocas["aluno"] if "aluno" in trocas else criar_aluno()
    terminal = trocas["terminal"] if "terminal" in trocas else criar_terminal()
    return {
        "id": uuid.uuid4(),
        "aluno": aluno,
        "turma": aluno.turma,
        "refeitorio": terminal.refeitorio,
        "terminal": terminal,
        "data": DIA,
        "refeicao": "almoco",
        "tipo": "presenca",
        "vai_comer": True,
        "registrado_em": REGISTRADO_EM,
        "recebido_em": RECEBIDO_EM,
        **trocas,
    }


# CA-01: um registro por aluno, data, refeição e tipo


@pytest.mark.parametrize(
    "diferenca",
    [
        pytest.param({}, id="tudo-igual"),
        pytest.param({"vai_comer": False}, id="desfeito"),
        pytest.param(
            {"registrado_em": REGISTRADO_EM + timedelta(minutes=5)}, id="outra-hora"
        ),
    ],
)
def test_ca01_registro_repetido_e_recusado(diferenca):
    Registro = modelo_por_nome("Registro")
    campos = campos_do_registro()
    primeiro = gravar(Registro, **campos)

    with pytest.raises(IntegrityError), transaction.atomic():
        gravar(Registro, **{**campos, "id": uuid.uuid4(), **diferenca})

    assert Registro.objects.get().pk == primeiro.pk


def test_ca01_repetido_e_recusado_mesmo_em_outro_terminal_e_outra_turma():
    Registro = modelo_por_nome("Registro")
    campos = campos_do_registro()
    gravar(Registro, **campos)
    outro = criar_terminal("Terminal Dois", criar_refeitorio("Refeitório Dois"))
    mudancas = {
        "id": uuid.uuid4(),
        "terminal": outro,
        "refeitorio": outro.refeitorio,
        "turma": criar_turma("2º ano"),
    }

    with pytest.raises(IntegrityError), transaction.atomic():
        gravar(Registro, **{**campos, **mudancas})

    assert Registro.objects.count() == 1


@pytest.mark.parametrize(
    "diferenca",
    [
        pytest.param({"data": DIA + timedelta(days=1)}, id="data"),
        pytest.param({"refeicao": "janta"}, id="refeicao"),
        pytest.param({"tipo": "intencao"}, id="tipo"),
    ],
)
def test_ca01_registro_que_difere_em_um_campo_da_chave_e_aceito(diferenca):
    Registro = modelo_por_nome("Registro")
    campos = campos_do_registro()
    gravar(Registro, **campos)
    gravar(Registro, **{**campos, "id": uuid.uuid4(), **diferenca})

    assert Registro.objects.count() == 2


def test_ca01_mesma_refeicao_de_outro_aluno_e_aceita():
    Registro = modelo_por_nome("Registro")
    campos = campos_do_registro()
    gravar(Registro, **campos)
    outra = criar_aluno(campos["turma"], "00124", "Aluna Exemplo Barros")
    gravar(Registro, **{**campos, "id": uuid.uuid4(), "aluno": outra})

    assert Registro.objects.count() == 2


# CA-02: listas conferidas no banco


@OS_DOIS
@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("refeicao", "lanche"),
        ("refeicao", "ALMOCO"),
        ("refeicao", ""),
        ("tipo", "falta"),
        ("tipo", "Presenca"),
        ("tipo", ""),
    ],
)
def test_ca02_valor_fora_da_lista_e_recusado(nome_do_modelo, campo, valor):
    modelo = modelo_por_nome(nome_do_modelo)
    campos = campos_do_registro(**{campo: valor})

    with pytest.raises(IntegrityError), transaction.atomic():
        gravar(modelo, **campos)

    assert not modelo.objects.exists()


@OS_DOIS
@pytest.mark.parametrize(("campo", "valor"), [("refeicao", "ceia"), ("tipo", "nada")])
def test_ca02_mudar_para_valor_fora_da_lista_e_recusado(nome_do_modelo, campo, valor):
    modelo = modelo_por_nome(nome_do_modelo)
    gravar(modelo, **campos_do_registro())

    with pytest.raises(IntegrityError), transaction.atomic():
        modelo.objects.update(**{campo: valor})


@OS_DOIS
@pytest.mark.parametrize("refeicao", ["cafe", "almoco", "janta"])
@pytest.mark.parametrize("tipo", ["presenca", "intencao"])
def test_ca02_valores_da_lista_sao_aceitos(nome_do_modelo, refeicao, tipo):
    modelo = modelo_por_nome(nome_do_modelo)
    gravar(modelo, **campos_do_registro(refeicao=refeicao, tipo=tipo))

    lido = modelo.objects.get()
    assert (lido.refeicao, lido.tipo) == (refeicao, tipo)


def test_ca02_resultado_fora_da_lista_e_recusado():
    RegistroIncerto = modelo_por_nome("RegistroIncerto")
    gravar(RegistroIncerto, **campos_do_registro())

    with pytest.raises(IntegrityError), transaction.atomic():
        RegistroIncerto.objects.update(
            resultado="talvez",
            resolvido_em=timezone.now(),
            resolvido_por=get_user_model().objects.create_user("pessoa.exemplo"),
        )


@pytest.mark.parametrize("resultado", ["aceito", "repetido", "descartado"])
def test_ca02_resultados_da_lista_sao_aceitos(resultado):
    RegistroIncerto = modelo_por_nome("RegistroIncerto")
    usuario = get_user_model().objects.create_user("pessoa.exemplo")
    gravar(RegistroIncerto, **campos_do_registro())

    agora = timezone.now()
    RegistroIncerto.objects.update(
        resultado=resultado, resolvido_em=agora, resolvido_por=usuario
    )

    lido = RegistroIncerto.objects.get()
    assert lido.resultado == resultado
    assert lido.resolvido_em == agora
    assert timezone.is_aware(lido.resolvido_em)
    assert lido.resolvido_por == usuario


# CA-03: nome do terminal (o do item está em cardapios)


@pytest.mark.parametrize(
    "repetido", ["Terminal São José", "terminal são josé", "TERMINAL SÃO JOSÉ"]
)
def test_ca03_terminal_repetido_e_recusado_sem_diferenciar_maiusculas(repetido):
    Terminal = modelo_por_nome("Terminal")
    criar_terminal("Terminal São José")
    outro = criar_refeitorio("Refeitório Dois")

    with pytest.raises(IntegrityError), transaction.atomic():
        criar_terminal(repetido, outro)

    assert Terminal.objects.get().nome == "Terminal São José"


def test_ca03_renomear_terminal_para_nome_existente_e_recusado():
    Terminal = modelo_por_nome("Terminal")
    refeitorio = criar_refeitorio()
    criar_terminal("Terminal Um", refeitorio)
    outro = criar_terminal("Terminal Dois", refeitorio)

    with pytest.raises(IntegrityError), transaction.atomic():
        Terminal.objects.filter(pk=outro.pk).update(nome="TERMINAL UM")


# CA-05: quem tem registro não é apagado


def apagar_por_sql(objeto):
    """Pula o Django. A chave estrangeira só é conferida no fim da transação."""
    citar = connection.ops.quote_name
    tabela, coluna = objeto._meta.db_table, objeto._meta.pk.column
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            f"DELETE FROM {citar(tabela)} WHERE {citar(coluna)} = %s", [objeto.pk]
        )
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def isolar_o_registro(registro):
    """Deixa só o registro ligado à turma e ao refeitório.

    Sem isso, o aluno da turma e o terminal do refeitório já impediriam apagar.
    """
    Aluno.objects.update(turma=criar_turma("2º ano"))
    modelo_por_nome("Terminal").objects.update(
        refeitorio=criar_refeitorio("Refeitório Dois")
    )
    return type(registro).objects.get(pk=registro.pk)


@OS_DOIS
@pytest.mark.parametrize("alvo", ["turma", "refeitorio", "terminal"])
@pytest.mark.parametrize("por_consulta", [False, True], ids=["objeto", "consulta"])
def test_ca05_apagar_quem_tem_registro_e_recusado(nome_do_modelo, alvo, por_consulta):
    modelo = modelo_por_nome(nome_do_modelo)
    registro = isolar_o_registro(gravar(modelo, **campos_do_registro()))
    objeto = getattr(registro, alvo)
    consulta = type(objeto).objects.filter(pk=objeto.pk)

    with pytest.raises(ProtectedError):
        (consulta if por_consulta else objeto).delete()

    assert consulta.exists()
    assert modelo.objects.filter(pk=registro.pk).exists()


@OS_DOIS
@pytest.mark.parametrize("por_consulta", [False, True], ids=["objeto", "consulta"])
def test_ca05_apagar_aluno_com_registro_e_recusado(nome_do_modelo, por_consulta):
    from cadastros.excecoes import ExclusaoProibida

    modelo = modelo_por_nome(nome_do_modelo)
    aluno = gravar(modelo, **campos_do_registro()).aluno
    consulta = Aluno.objects.filter(pk=aluno.pk)

    with pytest.raises((ExclusaoProibida, ProtectedError)):
        (consulta if por_consulta else aluno).delete()

    assert consulta.exists()
    assert modelo.objects.count() == 1


@OS_DOIS
@pytest.mark.parametrize("alvo", ["aluno", "turma", "refeitorio", "terminal"])
def test_ca05_o_banco_tambem_recusa_apagar(nome_do_modelo, alvo):
    modelo = modelo_por_nome(nome_do_modelo)
    registro = isolar_o_registro(gravar(modelo, **campos_do_registro()))

    with pytest.raises(IntegrityError):
        apagar_por_sql(getattr(registro, alvo))

    assert modelo.objects.count() == 1


@pytest.mark.parametrize("por_consulta", [False, True], ids=["objeto", "consulta"])
def test_contrato_apagar_refeitorio_com_terminal_e_recusado(por_consulta):
    refeitorio = criar_terminal().refeitorio
    consulta = Refeitorio.objects.filter(pk=refeitorio.pk)

    with pytest.raises(ProtectedError):
        (consulta if por_consulta else refeitorio).delete()

    assert consulta.exists()
    assert modelo_por_nome("Terminal").objects.count() == 1


@pytest.mark.parametrize("por_consulta", [False, True], ids=["objeto", "consulta"])
def test_contrato_apagar_usuario_que_resolveu_um_incerto_e_recusado(por_consulta):
    RegistroIncerto = modelo_por_nome("RegistroIncerto")
    usuario = get_user_model().objects.create_user("pessoa.exemplo")
    gravar(RegistroIncerto, **campos_do_registro())
    RegistroIncerto.objects.update(
        resultado="descartado", resolvido_em=timezone.now(), resolvido_por=usuario
    )
    consulta = get_user_model().objects.filter(pk=usuario.pk)

    with pytest.raises(ProtectedError):
        (consulta if por_consulta else usuario).delete()

    assert consulta.exists()
    assert RegistroIncerto.objects.get().resolvido_por == usuario


# Contrato sem critério próprio


@OS_DOIS
def test_contrato_id_vem_de_fora_e_volta_como_uuid(nome_do_modelo):
    modelo = modelo_por_nome(nome_do_modelo)
    de_fora = "3f2b8c1e-5a47-4d0b-9c36-7e1f20a4b5d6"
    gravar(modelo, **campos_do_registro(id=de_fora))

    assert modelo.objects.get().pk == uuid.UUID(de_fora)


@OS_DOIS
def test_contrato_id_repetido_e_recusado(nome_do_modelo):
    modelo = modelo_por_nome(nome_do_modelo)
    campos = campos_do_registro()
    gravar(modelo, **campos)

    with pytest.raises(IntegrityError), transaction.atomic():
        gravar(modelo, **{**campos, "data": DIA + timedelta(days=1)})

    assert modelo.objects.get().data == DIA


@OS_DOIS
def test_contrato_campos_e_horas_com_fuso_voltam_do_banco(nome_do_modelo):
    modelo = modelo_por_nome(nome_do_modelo)
    campos = campos_do_registro(vai_comer=False)
    gravar(modelo, **campos)

    lido = modelo.objects.get()
    for nome in ("aluno", "turma", "refeitorio", "terminal", "data", "vai_comer"):
        assert getattr(lido, nome) == campos[nome], nome
    assert lido.registrado_em == REGISTRADO_EM
    assert timezone.is_aware(lido.registrado_em)
    assert timezone.is_aware(lido.recebido_em)


@OS_DOIS
@pytest.mark.parametrize(
    "campo",
    [
        "aluno",
        "turma",
        "refeitorio",
        "terminal",
        "data",
        "refeicao",
        "tipo",
        "vai_comer",
        "registrado_em",
    ],
)
def test_contrato_campo_obrigatorio_vazio_e_recusado(nome_do_modelo, campo):
    modelo = modelo_por_nome(nome_do_modelo)
    campos = {**campos_do_registro(), campo: None}

    with pytest.raises(IntegrityError), transaction.atomic():
        gravar(modelo, **campos)


@OS_DOIS
def test_contrato_turma_do_registro_nao_muda_com_a_do_aluno(nome_do_modelo):
    modelo = modelo_por_nome(nome_do_modelo)
    campos = campos_do_registro()
    gravar(modelo, **campos)

    aluno = campos["aluno"]
    aluno.turma = criar_turma("2º ano")
    aluno.save()

    lido = modelo.objects.get()
    assert lido.turma.nome == "1º ano"
    assert lido.aluno.turma.nome == "2º ano"


def test_contrato_incerto_pode_repetir_o_que_ja_ha_em_registro():
    Registro = modelo_por_nome("Registro")
    RegistroIncerto = modelo_por_nome("RegistroIncerto")
    campos = campos_do_registro()
    gravar(Registro, **campos)
    gravar(RegistroIncerto, **{**campos, "id": uuid.uuid4()})

    assert Registro.objects.count() == 1
    assert RegistroIncerto.objects.count() == 1


def test_contrato_incerto_nasce_sem_resolucao():
    RegistroIncerto = modelo_por_nome("RegistroIncerto")
    gravar(RegistroIncerto, **campos_do_registro())

    lido = RegistroIncerto.objects.get()
    assert lido.resolvido_em is None
    assert lido.resolvido_por is None
    assert not lido.resultado


@pytest.mark.parametrize(
    "preenchidos",
    [
        ("resolvido_em",),
        ("resolvido_por",),
        ("resultado",),
        ("resolvido_em", "resolvido_por"),
        ("resolvido_em", "resultado"),
        ("resolvido_por", "resultado"),
    ],
    ids="+".join,
)
def test_contrato_resolucao_pela_metade_e_recusada(preenchidos):
    RegistroIncerto = modelo_por_nome("RegistroIncerto")
    gravar(RegistroIncerto, **campos_do_registro())
    resolucao = {
        "resolvido_em": timezone.now(),
        "resolvido_por": get_user_model().objects.create_user("pessoa.exemplo"),
        "resultado": "aceito",
    }

    with pytest.raises(IntegrityError), transaction.atomic():
        RegistroIncerto.objects.update(
            **{campo: resolucao[campo] for campo in preenchidos}
        )


def test_contrato_terminal_valores_padrao():
    criar_terminal()

    lido = modelo_por_nome("Terminal").objects.get()
    assert lido.ativo is True
    assert not lido.resumo_do_token
    assert lido.ultima_sincronizacao is None
    assert lido.recusados == 0


def test_contrato_varios_terminais_podem_estar_sem_token():
    refeitorio = criar_refeitorio()
    criar_terminal("Terminal Um", refeitorio)
    criar_terminal("Terminal Dois", refeitorio)

    assert modelo_por_nome("Terminal").objects.count() == 2


def test_contrato_terminal_guarda_resumo_sincronizacao_e_recusados():
    resumo = "a1" * 32  # tamanho de um SHA-256 em hexadecimal
    criar_terminal(
        resumo_do_token=resumo, ultima_sincronizacao=RECEBIDO_EM, recusados=3
    )

    lido = modelo_por_nome("Terminal").objects.get()
    assert lido.resumo_do_token == resumo
    assert lido.ultima_sincronizacao == RECEBIDO_EM
    assert timezone.is_aware(lido.ultima_sincronizacao)
    assert lido.recusados == 3


def test_contrato_terminal_sem_refeitorio_e_recusado():
    Terminal = modelo_por_nome("Terminal")

    with pytest.raises(IntegrityError), transaction.atomic():
        gravar(Terminal, nome="Terminal Exemplo", refeitorio=None)
