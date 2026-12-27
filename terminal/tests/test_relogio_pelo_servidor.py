"""Testes do spec 026: relógio pelo servidor e correção dos registros.

`aparelho.verdade` é a hora certa, que o código não conhece: ele só vê o relógio errado,
o tempo ligado e a hora do servidor. O tempo só anda quando o teste manda.
As proteções dos specs 018 e 025 valem aqui: `sudo` e `timedatectl` são substitutos, e
nada sai de 127.0.0.1. Todos os alunos são inventados.
"""

import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from apoio_relogio import (  # noqa: F401 (as fixtures são usadas pelo nome)
    FOLGA,
    HORA,
    MINUTO,
    SEGUNDO,
    UM_DIA,
    VERDADE,
    Queda,
    ajustador,
    ajustes,
    aparelho,
    cliente,
    conferir_toque,
    conferir_tudo,
    configuracao,
    dia,
    ler_instante,
    servidor,
    turma,
    vigiar,
)
from apoio_sincronizar import (  # noqa: F401
    FORTALEZA,
    TOKEN,
    aguardar,
    avisos,
    caminho,
    ciclo,
    conferir_banco_livre,
    gravar_e_sumir,
    iniciar_ciclo,
    prazos,
    prender,
    rede,
    registro_do_log,
    responder,
    semear,
    sudo,
)
from test_data_ao_ligar import DATA_FIXA, conferir_situacao, escrever
from test_registro_do_aluno import (
    ALMEIDA,
    BARBOSA,
    CAVALCANTE,
    executar,
    inserir,
    ler_json,
    postar,
)
from test_sincronizar_envio import HORAS_ERRADAS

DOIS_DIAS = 2 * UM_DIA
ERROS = {
    "2-minutos-atras": -2 * MINUTO, "2-minutos-a-frente": 2 * MINUTO,
    "horas-atras": -9 * HORA, "horas-a-frente": 13 * HORA,
    "um-dia-atras": -UM_DIA, "um-dia-a-frente": UM_DIA,
    "80-dias-atras": -80 * UM_DIA, "80-dias-a-frente": 80 * UM_DIA,
    "3-anos-a-frente": 1100 * UM_DIA,
}
TODOS_OS_ERROS = pytest.mark.parametrize("erro", ERROS.values(), ids=ERROS)


def descrever(linha):
    return {nome: valor for nome, valor in linha.items() if nome != "enviado"}


def ids(linhas):
    return {linha["id"] for linha in linhas}


def conferir_relogio_certo(aparelho):  # noqa: F811
    assert abs(aparelho.erro) <= 30 * SEGUNDO


def almocar(aparelho, turma, passo=MINUTO):  # noqa: F811
    for matricula in turma:
        aparelho.tocar(matricula)
        aparelho.passar(passo)


# --- CA-01: ligar com internet -------------------------------------------


@TODOS_OS_ERROS
def test_ca01_ligar_com_internet_acerta_o_relogio_e_abre_sem_pergunta(
    aparelho, servidor, ajustador, ciclo, cliente, erro
):
    aparelho.erro = erro
    assert cliente.get("/").status_code == 302

    assert ciclo() is True

    assert ajustador.chamadas == [[escrever(aparelho.verdade)]]
    conferir_relogio_certo(aparelho)
    assert ler_json(cliente.get("/api/relogio"))["confirmado"] is True
    assert cliente.get("/").status_code == 200
    assert postar(cliente, ALMEIDA).status_code == 200


def test_ca01_relogio_ja_certo_so_confirma(aparelho, servidor, ajustador, ciclo, cliente):
    assert ciclo() is True

    assert ajustador.chamadas == []
    assert aparelho.confirmado
    assert cliente.get("/").status_code == 200


def test_ca01_como_liga_um_aparelho_sem_bateria(aparelho, servidor, ajustador, ciclo):
    aparelho.erro = datetime(1970, 1, 1, tzinfo=FORTALEZA) - aparelho.verdade

    assert ciclo() is True

    conferir_relogio_certo(aparelho)
    assert aparelho.confirmado


@pytest.mark.parametrize("segundos", [59, 60, 61])
@pytest.mark.parametrize("lado", [-1, 1], ids=["atrasado", "adiantado"])
def test_contrato_ate_60_segundos_nao_mexe_no_relogio_nem_nos_registros(
    aparelho, servidor, ajustador, ciclo, lado, segundos
):
    aparelho.erro = lado * segundos * SEGUNDO
    aparelho.tocar(ALMEIDA)
    mostrado = aparelho.relogio()

    assert ciclo() is True

    assert aparelho.confirmado
    (linha,) = aparelho.ler()
    if segundos <= 60:
        assert ajustador.chamadas == []
        assert ler_instante(linha["registrado_em"]) == mostrado
    else:
        assert len(ajustador.chamadas) == 1
        assert abs(ler_instante(linha["registrado_em"]) - aparelho.verdade) <= SEGUNDO
    conferir_tudo(aparelho, servidor)


@pytest.mark.parametrize(
    ("certa", "nova"),
    [
        (datetime(2027, 3, 10, 11, 5, 0), "2027-03-10T11:05"),
        (datetime(2027, 3, 10, 11, 5, 29), "2027-03-10T11:05"),
        (datetime(2027, 3, 10, 11, 5, 31), "2027-03-10T11:06"),
        (datetime(2027, 3, 10, 11, 59, 59), "2027-03-10T12:00"),
        (datetime(2027, 12, 31, 23, 59, 31), "2028-01-01T00:00"),
        (datetime(2028, 2, 28, 23, 59, 45), "2028-02-29T00:00"),
    ],
    ids=str,
)
def test_contrato_o_script_recebe_o_minuto_mais_proximo(
    aparelho, ajustador, ciclo, certa, nova
):
    aparelho.religar(HORA, certa.replace(tzinfo=FORTALEZA) - aparelho.verdade)

    assert ciclo() is True

    assert ajustador.chamadas == [[nova]]
    conferir_relogio_certo(aparelho)


def test_contrato_a_hora_do_servidor_em_outro_fuso_vale(aparelho, servidor, ajustador, ciclo):
    servidor.ler_hora = lambda: aparelho.verdade.astimezone(timezone.utc)
    aparelho.erro = UM_DIA

    assert ciclo() is True

    assert ajustador.chamadas == [[escrever(aparelho.verdade)]]


def test_contrato_uma_consulta_da_hora_antes_do_envio(aparelho, servidor, caminho, ciclo):
    semear(caminho, 1200)

    assert ciclo() is True

    rotas = [(pedido["metodo"], pedido["rota"]) for pedido in servidor.pedidos]
    assert rotas[0] == ("GET", "/api/v1/hora")
    assert rotas[1:] == [("POST", "/api/v1/sincronizar")] * 3
    assert servidor.pedidos[0]["autorizacao"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize("alem", [-90 * UM_DIA, 400 * UM_DIA], ids=["minima", "maxima"])
def test_contrato_vale_antes_da_minima_e_depois_da_maxima(
    aparelho, servidor, ajustador, ciclo, alem
):
    # Um enviado que ficou longe, para um lado ou para o outro.
    aparelho.guardar(BARBOSA, aparelho.verdade - alem, enviado=1)
    aparelho.erro = -alem

    assert ciclo() is True

    assert ajustador.chamadas == [[escrever(aparelho.verdade)]]
    assert aparelho.confirmado


@pytest.mark.parametrize("erro", [timedelta(0), 60 * UM_DIA], ids=["certo", "errado"])
def test_contrato_enviado_a_frente_fica_onde_esta_e_fora_da_minima(
    aparelho, ciclo, cliente, erro
):
    longe = aparelho.guardar(BARBOSA, aparelho.verdade + 60 * UM_DIA, enviado=1)
    aparelho.erro = erro
    assert ciclo() is True
    assert aparelho.ler() == [longe]
    assert aparelho.ler("registro_incerto") == []

    # Na próxima ligada, sem internet e com a data certa, "Está certo" aparece.
    aparelho.religar(depois_de=HORA)
    corpo = ler_json(cliente.get("/api/relogio"))

    assert (corpo["confirmado"], corpo["pode_confirmar"]) == (False, True)
    assert ler_instante(corpo["minima"]) <= aparelho.verdade


def test_contrato_sem_boot_id_nao_confirma_nem_perde(
    aparelho, servidor, ciclo, monkeypatch
):
    from refeitorio_terminal import relogio

    aparelho.erro = UM_DIA
    linha = aparelho.guardar(ALMEIDA, aparelho.verdade - HORA, boot_id=None)
    monkeypatch.setattr(relogio, "ler_boot_id", lambda: None)

    ciclo()

    assert not aparelho.confirmado
    assert ids(aparelho.ler()) == {linha["id"]}


# --- CA-02: data errada confirmada sem internet ---------------------------


@TODOS_OS_ERROS
def test_ca02_dez_almocos_com_a_data_errada_chegam_certos(
    aparelho, servidor, ciclo, turma, erro
):
    aparelho.erro = erro
    aparelho.confirmar()
    servidor.parar()
    almocar(aparelho, turma)
    assert ciclo() is False
    assert servidor.recebidos == []
    aparelho.passar(HORA)
    servidor.voltar()

    assert ciclo() is True

    conferir_tudo(aparelho, servidor)
    assert len(servidor.certos) == 10
    conferir_relogio_certo(aparelho)
    # A hora local também ficou certa, dentro do dia de verdade.
    assert {linha["data"] for linha in aparelho.ler()} == {dia(VERDADE)}


@TODOS_OS_ERROS
@pytest.mark.parametrize(
    "inicio",
    [datetime(2027, 3, 10, 23, 55), datetime(2027, 12, 31, 23, 55)],
    ids=["virada-do-dia", "virada-do-ano"],
)
def test_ca02_almocos_dos_dois_lados_da_meia_noite(
    aparelho, servidor, ciclo, turma, inicio, erro
):
    aparelho.religar(erro, inicio.replace(tzinfo=FORTALEZA) - aparelho.verdade)
    almocar(aparelho, turma)

    assert ciclo() is True

    conferir_tudo(aparelho, servidor)
    assert len({linha["data"] for linha in aparelho.ler()}) == 2


def test_ca02_depois_da_correcao_a_tela_mostra_quem_almocou_hoje(
    aparelho, ciclo, cliente
):
    aparelho.erro = UM_DIA
    aparelho.confirmar()
    aparelho.tocar(ALMEIDA)
    aparelho.passar(HORA)

    assert ciclo() is True

    alunos = ler_json(cliente.get("/api/turmas/1/alunos"))
    assert {a["matricula"]: a["registrado"] for a in alunos} == {
        ALMEIDA: True, BARBOSA: False,
    }


@pytest.mark.parametrize("erro", [-UM_DIA, UM_DIA], ids=["atrasado", "adiantado"])
def test_ca02_ligado_por_varios_dias_cada_almoco_volta_ao_seu_dia(
    aparelho, servidor, ciclo, erro
):
    # Cada data nova é a data antiga do vizinho: a troca não pode esbarrar nela.
    aparelho.erro = erro
    for _ in range(4):
        aparelho.tocar(ALMEIDA)
        aparelho.tocar(BARBOSA)
        aparelho.passar(UM_DIA)

    assert ciclo() is True

    conferir_tudo(aparelho, servidor)
    assert len(servidor.certos) == 8


def test_ca02_corrigir_de_novo_da_no_mesmo(aparelho, servidor, ciclo, turma):
    aparelho.erro = UM_DIA
    almocar(aparelho, turma)
    servidor.sempre = responder(500, {})
    assert ciclo() is False
    primeira = aparelho.ler()
    assert {linha["data"] for linha in primeira} == {dia(VERDADE)}

    for _ in range(3):
        aparelho.passar(10 * MINUTO)
        assert ciclo() is False

    def sem_ordem(linhas):
        return sorted(linhas, key=lambda linha: linha["id"])

    assert sem_ordem(aparelho.ler()) == sem_ordem(primeira)
    servidor.sempre = None
    assert ciclo() is True
    conferir_tudo(aparelho, servidor)


def test_ca02_a_data_ja_confirmada_errada_continua_confirmada(
    aparelho, servidor, ajustador, ciclo, cliente
):
    aparelho.erro = UM_DIA
    aparelho.confirmar()

    assert ciclo() is True

    assert len(ajustador.chamadas) == 1
    conferir_relogio_certo(aparelho)
    assert postar(cliente, ALMEIDA).status_code == 200


# --- CA-03: o sistema acerta o relógio sozinho ----------------------------


@TODOS_OS_ERROS
@pytest.mark.parametrize("quando", [0, 1, 5, 10], ids="depois-de-{}".format)
def test_ca03_o_sistema_acerta_o_relogio_no_meio(
    aparelho, servidor, ajustador, ciclo, turma, erro, quando
):
    aparelho.erro = erro
    for numero, matricula in enumerate(turma):
        if numero == quando:
            aparelho.erro = timedelta(0)
        aparelho.tocar(matricula)
        aparelho.passar(MINUTO)
    if quando == 10:
        aparelho.erro = timedelta(0)

    assert ciclo() is True

    assert ajustador.chamadas == []
    conferir_tudo(aparelho, servidor)
    assert len(servidor.certos) == 10


def test_ca03_o_relogio_muda_varias_vezes(aparelho, servidor, ciclo, turma):
    erros = [UM_DIA, -HORA, 40 * UM_DIA, timedelta(0), -3 * UM_DIA]
    for matricula, erro in zip(turma, erros * 2):
        aparelho.erro = erro
        aparelho.tocar(matricula)
        aparelho.passar(MINUTO)

    assert ciclo() is True

    conferir_tudo(aparelho, servidor)


@pytest.mark.parametrize("falhou", [False, True], ids=["script-certo", "script-falhou"])
def test_ca03_o_sistema_acerta_enquanto_o_script_roda(
    aparelho, servidor, ajustador, iniciar_ciclo, turma, tmp_path, falhou
):
    aparelho.erro = UM_DIA
    almocar(aparelho, turma)
    comecou, solto = prender_script(ajustador, tmp_path, "exit 1" if falhou else "exit 0")
    esperar_fim = iniciar_ciclo()
    aguardar(comecou.exists, "chamar o script")
    aparelho.erro = timedelta(0)
    solto.touch()
    esperar_fim()

    assert iniciar_ciclo()() is True

    conferir_tudo(aparelho, servidor)


# --- CA-04: o script falha ------------------------------------------------


def prender_script(ajustador, pasta, fim):  # noqa: F811
    """O script avisa que começou e só termina quando `solto` existir."""
    comecou, solto = pasta / "comecou", pasta / "solto"
    ajustador.responder(
        f"touch '{comecou}'\nwhile [ ! -e '{solto}' ]; do sleep 0.01; done\n{fim}"
    )
    return comecou, solto


@pytest.fixture(params=["codigo-1", "nao-existe", "demora"])
def script_ruim(request, ajustador, configuracao, tmp_path, monkeypatch):
    from refeitorio_terminal import relogio

    if request.param == "codigo-1":
        ajustador.responder("exit 1")
    elif request.param == "nao-existe":
        configuracao["TERMINAL_AJUSTAR_RELOGIO"] = str(tmp_path / "nao existe")
    else:
        monkeypatch.setattr(relogio, "ESPERA_DO_SCRIPT", 0.1)
        ajustador.responder("exec sleep 1")
    return request.param


@pytest.mark.parametrize("erro", [-UM_DIA, UM_DIA], ids=["atrasado", "adiantado"])
def test_ca04_com_o_script_falhando_os_registros_vao_com_a_hora_certa(
    aparelho, servidor, ciclo, turma, script_ruim, cliente, erro, avisos
):
    aparelho.erro = erro
    almocar(aparelho, turma)

    ciclo()

    conferir_tudo(aparelho, servidor)
    assert len(servidor.certos) == 10
    assert aparelho.erro == erro
    assert avisos().strip()
    # A data não foi confirmada, e a tela de ajuste continua.
    assert ler_json(cliente.get("/api/relogio"))["confirmado"] is False
    assert cliente.get("/").status_code == 302
    assert postar(cliente, ALMEIDA).status_code == 409


def test_ca04_a_pessoa_ainda_consegue_ajustar(
    aparelho, servidor, ajustador, ciclo, cliente
):
    aparelho.erro = -UM_DIA
    ajustador.responder("exit 1")
    ciclo()
    ajustador.responder(ajustador.acerta)

    resposta = cliente.post(
        "/api/relogio/ajustar",
        json={"nova": escrever(aparelho.verdade), "confirmar_volta": True},
    )

    assert ler_json(resposta)["confirmado"] is True
    conferir_relogio_certo(aparelho)
    assert postar(cliente, ALMEIDA).status_code == 200


def test_ca04_quem_ja_tinha_confirmado_segue_como_estava(
    aparelho, servidor, ajustador, ciclo, cliente
):
    aparelho.erro = UM_DIA
    aparelho.confirmar()
    ajustador.responder("exit 1")
    ciclo()

    assert ler_json(cliente.get("/api/relogio"))["confirmado"] is True
    assert cliente.get("/").status_code == 200
    aparelho.tocar(ALMEIDA)
    ciclo()
    conferir_tudo(aparelho, servidor)


def test_ca04_cada_ciclo_tenta_o_ajuste_de_novo(aparelho, servidor, ajustador, ciclo):
    aparelho.erro = UM_DIA
    ajustador.responder("exit 1")
    ciclo()
    ciclo()
    assert len(ajustador.chamadas) == 2
    assert not aparelho.confirmado

    ajustador.responder(ajustador.acerta)
    assert ciclo() is True

    assert len(ajustador.chamadas) == 3
    conferir_relogio_certo(aparelho)
    assert aparelho.confirmado


def test_ca04_registro_feito_durante_os_lotes_nao_vai_com_a_hora_errada(
    aparelho, servidor, ajustador, ciclo, turma
):
    aparelho.erro = UM_DIA
    aparelho.confirmar()
    ajustador.responder("exit 1")
    restam = list(turma)
    aparelho.tocar(restam.pop())
    # O servidor demora, e outro aluno registra enquanto isso.
    servidor.antes = lambda corpo: restam and aparelho.tocar(restam.pop())

    for _ in range(len(turma) + 1):
        ciclo()

    assert restam == []
    conferir_tudo(aparelho, servidor)


# --- Registros feitos durante o ciclo --------------------------------------


@pytest.mark.parametrize("fim", ["certo", "exit 1"], ids=["script-certo", "script-falhou"])
def test_contrato_registro_durante_o_script_sai_certo(
    aparelho, servidor, ajustador, iniciar_ciclo, tmp_path, caminho, fim
):
    aparelho.erro = UM_DIA
    aparelho.confirmar()
    aparelho.tocar(ALMEIDA)
    comecou, solto = prender_script(
        ajustador, tmp_path, ajustador.acerta if fim == "certo" else fim
    )
    esperar_fim = iniciar_ciclo()
    aguardar(comecou.exists, "chamar o script")

    conferir_banco_livre(caminho)
    aparelho.passar(20 * SEGUNDO)
    aparelho.tocar(BARBOSA)
    solto.touch()
    esperar_fim()

    iniciar_ciclo()()
    conferir_tudo(aparelho, servidor)
    assert len(servidor.certos) == 2


@pytest.mark.parametrize("fim", ["certo", "exit 1"], ids=["script-certo", "script-falhou"])
@pytest.mark.parametrize("vai_comer", [True, False], ids=["novos", "desfazendo"])
def test_contrato_registro_entre_dois_passos_quaisquer_do_ciclo_sai_certo(
    aparelho, servidor, ajustador, configuracao, vigiar, caminho, fim, vai_comer
):
    aparelho.erro = UM_DIA
    aparelho.confirmar()
    if fim != "certo":
        ajustador.responder(fim)
    matriculas = [f"FICT09{numero:02}" for numero in range(60)]
    for matricula in matriculas:
        inserir(caminho, "aluno", matricula=matricula, nome="Aluno Exemplo", turma_id=1)
    aparelho.tocar(ALMEIDA)
    na_vez = iter(matriculas)

    def tocar(sql):
        # Só onde o banco está livre: ao abrir e antes de travar.
        if sql is None or sql.startswith("BEGIN"):
            matricula = next(na_vez, None)
            if matricula:
                aparelho.passar(SEGUNDO)
                aparelho.tocar(matricula)
                if not vai_comer:
                    aparelho.tocar(matricula, False)

    vigiar(configuracao, tocar)
    assert len(aparelho.toques) > 4

    for _ in range(3):
        vigiar(configuracao, None)
    conferir_tudo(aparelho, servidor)


def test_contrato_a_correcao_ja_esta_no_banco_antes_do_ajuste(
    aparelho, servidor, ajustador, iniciar_ciclo, tmp_path, turma
):
    # Se a energia cair com o script no meio, o `boot_id` muda e ninguém mais corrige.
    aparelho.erro = UM_DIA
    almocar(aparelho, turma)
    comecou, solto = prender_script(ajustador, tmp_path, "exit 1")
    servidor.sempre = responder(500, {})
    esperar_fim = iniciar_ciclo()
    aguardar(comecou.exists, "chamar o script")

    assert {linha["data"] for linha in aparelho.ler()} == {dia(VERDADE)}

    solto.touch()
    esperar_fim()
    aparelho.religar(timedelta(0), 10 * MINUTO)
    servidor.sempre = None
    assert iniciar_ciclo()() is True
    conferir_tudo(aparelho, servidor)


@pytest.mark.parametrize("religa", [False, True], ids=["so-a-rotina", "o-aparelho"])
def test_contrato_energia_cortada_em_qualquer_ponto_nao_perde_nem_duplica(
    aparelho, servidor, ajustador, configuracao, vigiar, caminho, religa
):
    """Corta antes do 1º comando no banco, depois antes do 2º, e assim até o fim."""
    for corte in range(1, 400):
        aparelho.religar(UM_DIA, UM_DIA)
        aparelho.toques.clear()
        servidor.certos.clear()
        servidor.recebidos.clear()
        executar(caminho, "DELETE FROM registro")
        executar(caminho, "DELETE FROM registro_incerto")
        for matricula in (ALMEIDA, BARBOSA, CAVALCANTE):
            aparelho.tocar(matricula)
        aparelho.tocar(BARBOSA, False)
        contagem = 0

        def cortar(sql):
            nonlocal contagem
            contagem += 1
            if contagem == corte:
                raise Queda

        inteiro = vigiar(configuracao, cortar) is not None

        linhas = aparelho.ler() + aparelho.ler("registro_incerto")
        assert sorted(linha["matricula"] for linha in linhas) == sorted(
            [ALMEIDA, BARBOSA, CAVALCANTE]
        ), f"corte {corte}"
        # Uma transação só: ou todos estão corrigidos, ou nenhum.
        dias = {linha["data"] for linha in linhas}
        assert len(dias) == 1, f"corte {corte}"
        if religa and dias != {dia(aparelho.verdade)}:
            continue  # caiu antes da primeira correção: a ligada acabou sem ela
        if religa:
            aparelho.religar(timedelta(0), MINUTO)
        assert vigiar(configuracao, None) is True
        conferir_tudo(aparelho, servidor)
        if inteiro:
            break
    else:
        pytest.fail("o ciclo não terminou")
    assert corte > 5


# --- CA-05: registros de outra ligada --------------------------------------


@TODOS_OS_ERROS
def test_ca05_registro_de_outra_ligada_nao_muda_de_hora(
    aparelho, servidor, ciclo, erro
):
    linhas = [
        aparelho.guardar(ALMEIDA, aparelho.verdade - UM_DIA),
        aparelho.guardar(BARBOSA, aparelho.verdade - 5 * UM_DIA, vai_comer=0),
        # De antes do spec 024.
        aparelho.guardar(
            CAVALCANTE, aparelho.verdade - DOIS_DIAS, boot_id=None, segundos_ligado=None
        ),
    ]
    aparelho.erro = erro

    assert ciclo() is True

    assert list(map(descrever, aparelho.ler())) == list(map(descrever, linhas))
    enviados = {r["id"]: r["registrado_em"] for r in servidor.certos.values()}
    assert enviados == {linha["id"]: linha["registrado_em"] for linha in linhas}


@pytest.mark.parametrize("erro", [timedelta(0), UM_DIA, -UM_DIA], ids=str)
def test_ca05_de_outra_ligada_mais_de_5_minutos_a_frente_vai_para_o_incerto(
    aparelho, servidor, ciclo, erro
):
    limite = aparelho.verdade + 5 * MINUTO
    fica = aparelho.guardar(ALMEIDA, limite)
    vai = aparelho.guardar(BARBOSA, limite + SEGUNDO)
    enviado = aparelho.guardar(CAVALCANTE, limite + UM_DIA, enviado=1)
    aparelho.erro = erro

    assert ciclo() is True

    assert ids(aparelho.ler()) == {fica["id"], enviado["id"]}
    assert list(map(descrever, aparelho.ler("registro_incerto"))) == [descrever(vai)]
    assert ids(servidor.certos.values()) == {fica["id"]}
    assert set(servidor.incertos) == {vai["id"]}
    assert servidor.recusas == []


@pytest.mark.parametrize("frente", [-HORA, UM_DIA], ids=["atras", "a-frente"])
def test_ca05_sem_o_tempo_ligado_vale_como_de_outra_ligada(
    aparelho, servidor, ciclo, frente
):
    linha = aparelho.guardar(
        ALMEIDA, aparelho.verdade + frente, boot_id=aparelho.boot_id, segundos_ligado=None
    )
    aparelho.erro = HORA

    assert ciclo() is True

    tabela = "registro" if frente < timedelta(0) else "registro_incerto"
    assert list(map(descrever, aparelho.ler(tabela))) == [descrever(linha)]
    assert len(aparelho.ler() + aparelho.ler("registro_incerto")) == 1


def test_ca05_o_ja_enviado_desta_ligada_nao_muda(aparelho, servidor, ciclo):
    linha = aparelho.guardar(
        ALMEIDA, aparelho.verdade - HORA, aparelho.verdade, enviado=1
    )
    aparelho.erro = HORA

    assert ciclo() is True

    assert aparelho.ler() == [linha]
    assert servidor.recebidos == []


# --- Incertos -------------------------------------------------------------


def test_contrato_o_incerto_desta_ligada_volta_a_ser_certo(aparelho, servidor, ciclo):
    agora = aparelho.verdade
    aparelho.passar(HORA)
    desta = aparelho.guardar(ALMEIDA, agora + UM_DIA, agora, "registro_incerto")
    # A hora dele estava certa, e mesmo assim deixa de ser incerto.
    certo = aparelho.guardar(CAVALCANTE, agora, agora, "registro_incerto", vai_comer=0)
    de_outra = aparelho.guardar(BARBOSA, agora + UM_DIA, tabela="registro_incerto")

    assert ciclo() is True

    assert ids(aparelho.ler()) == {desta["id"], certo["id"]}
    assert {linha["data"] for linha in aparelho.ler()} == {dia(agora)}
    assert list(map(descrever, aparelho.ler("registro_incerto"))) == [descrever(de_outra)]
    assert set(servidor.incertos) == {de_outra["id"]}
    guardado = servidor.achar(ALMEIDA, agora)
    assert (guardado["id"], guardado["data_incerta"]) == (desta["id"], False)
    assert servidor.achar(CAVALCANTE, agora)["vai_comer"] is False


def test_contrato_volta_feita_por_uma_pessoa_e_depois_a_internet(
    aparelho, servidor, ciclo, cliente
):
    # Registrou um dia à frente; alguém volta a data e exagera; depois vem a internet.
    aparelho.erro = UM_DIA
    aparelho.tocar(ALMEIDA)
    aparelho.passar(HORA)
    resposta = cliente.post(
        "/api/relogio/ajustar",
        json={"nova": escrever(aparelho.verdade - 3 * HORA), "confirmar_volta": True},
    )
    assert resposta.status_code == 200
    assert len(aparelho.ler("registro_incerto")) == 1
    aparelho.tocar(BARBOSA)

    assert ciclo() is True

    assert aparelho.ler("registro_incerto") == []
    conferir_tudo(aparelho, servidor)


# --- Conflitos -------------------------------------------------------------


@pytest.mark.parametrize("vai_comer", [False, True], ids=["desfazer", "de-novo"])
def test_contrato_dois_dias_errados_que_viram_o_mesmo_vale_o_ultimo_toque(
    aparelho, servidor, ciclo, vai_comer
):
    aparelho.erro = 5 * UM_DIA
    aparelho.tocar(ALMEIDA)
    aparelho.passar(2 * MINUTO)
    aparelho.erro = -UM_DIA
    aparelho.tocar(ALMEIDA)
    aparelho.passar(2 * MINUTO)
    aparelho.tocar(ALMEIDA, vai_comer)
    aparelho.passar(HORA)

    assert ciclo() is True

    conferir_tudo(aparelho, servidor)
    assert len(aparelho.ler()) == 1
    assert aparelho.ler("registro_incerto") == []


@pytest.mark.parametrize("ordem", [1, -1], ids=["do-antigo", "do-novo"])
def test_contrato_conflito_entre_certo_e_incerto_desta_ligada(
    aparelho, servidor, ciclo, ordem
):
    antes = aparelho.verdade
    aparelho.passar(HORA)
    toques = [
        (antes, "registro_incerto", 1), (antes + 9 * MINUTO, "registro", 1),
        (antes + 20 * MINUTO, "registro_incerto", 0),
    ]
    for instante, tabela, vai_comer in toques[::ordem]:
        aparelho.guardar(
            ALMEIDA, instante + UM_DIA, instante, tabela, vai_comer=vai_comer
        )

    assert ciclo() is True

    (linha,) = aparelho.ler()
    assert aparelho.ler("registro_incerto") == []
    assert linha["vai_comer"] == 0
    assert abs(ler_instante(linha["registrado_em"]) - toques[-1][0]) <= FOLGA
    assert len(servidor.certos) == 1


@pytest.mark.parametrize("boot", ["outra-ligada", None], ids=["outra", "sem-boot"])
@pytest.mark.parametrize("depois", [False, True], ids=["enviado-antes", "enviado-depois"])
def test_contrato_conflito_com_um_ja_enviado_vale_o_mais_recente(
    aparelho, servidor, ciclo, depois, boot
):
    feito = aparelho.verdade
    aparelho.passar(HORA)
    outro = aparelho.guardar(
        ALMEIDA, feito + (30 if depois else -30) * MINUTO, enviado=1, boot_id=boot
    )
    desta = aparelho.guardar(ALMEIDA, feito + UM_DIA, feito, vai_comer=0)

    assert ciclo() is True

    (linha,) = aparelho.ler()
    assert linha["id"] == (outro if depois else desta)["id"]
    assert linha["enviado"] == 1
    assert aparelho.ler("registro_incerto") == []
    assert ids(servidor.recebidos) == (set() if depois else {desta["id"]})


@pytest.mark.parametrize("vai_comer", [0, 1], ids=["desfeito", "almoco"])
@pytest.mark.parametrize("erro", [-UM_DIA, UM_DIA], ids=["atrasado", "adiantado"])
@pytest.mark.parametrize(
    ("minutos", "destino"),
    [(-30, None), (30, "registro_incerto"), (62, "registro_incerto"), (90, "registro_incerto")],
    ids=["mais-antigo", "hora-maior", "ate-5-minutos-a-frente", "bem-a-frente"],
)
def test_contrato_conflito_com_pendente_de_outra_ligada_fica_o_desta(
    aparelho, servidor, ciclo, minutos, destino, erro, vai_comer
):
    feito = aparelho.verdade
    aparelho.passar(HORA)  # o servidor está 60 minutos depois do registro
    outro = aparelho.guardar(ALMEIDA, feito + minutos * MINUTO, vai_comer=vai_comer)
    desta = aparelho.guardar(ALMEIDA, feito + erro, feito)

    assert ciclo() is True

    (linha,) = aparelho.ler()
    assert linha["id"] == desta["id"]
    assert abs(ler_instante(linha["registrado_em"]) - feito) <= FOLGA
    incertos = aparelho.ler("registro_incerto")
    assert list(map(descrever, incertos)) == ([descrever(outro)] if destino else [])
    guardado = servidor.achar(ALMEIDA, feito)
    assert (guardado["id"], guardado["vai_comer"]) == (desta["id"], True)
    assert set(servidor.incertos) == ids(incertos)
    assert servidor.recusas == []


def test_contrato_um_dia_adiantado_em_duas_ligadas_nao_apaga_o_almoco_de_hoje(
    aparelho, servidor, ciclo
):
    # O de ontem ficou com a data de hoje, mais tarde que o de hoje.
    aparelho.religar(UM_DIA, 90 * MINUTO)
    aparelho.confirmar()
    aparelho.tocar(ALMEIDA)
    aparelho.religar(UM_DIA, 22 * HORA + 40 * MINUTO)
    aparelho.confirmar()
    aparelho.tocar(ALMEIDA)
    aparelho.passar(20 * MINUTO)

    assert ciclo() is True

    conferir_toque(servidor, aparelho.toques[-1])
    assert len(servidor.certos) == len(servidor.incertos) == 1


# --- `id` novo quando a linha veio de outra ligada ---------------------------


@pytest.mark.parametrize("vai_comer", [True, False], ids=["registrar", "desfazer"])
@pytest.mark.parametrize(
    "origem",
    [{}, {"boot_id": None, "segundos_ligado": None}, {"enviado": 1}],
    ids=["outra-ligada", "antes-do-024", "enviado"],
)
def test_contrato_linha_de_outra_ligada_ganha_id_novo(aparelho, origem, vai_comer):
    antigo = aparelho.guardar(ALMEIDA, aparelho.verdade - HORA, **origem)

    aparelho.tocar(ALMEIDA, vai_comer)

    (linha,) = aparelho.ler()
    assert linha["id"] != antigo["id"]
    assert (linha["vai_comer"], linha["enviado"]) == (int(vai_comer), 0)
    assert linha["boot_id"] == aparelho.boot_id
    # Daí em diante, na mesma ligada, o `id` não muda mais.
    aparelho.tocar(ALMEIDA, not vai_comer)
    assert ids(aparelho.ler()) == {linha["id"]}


def test_contrato_o_almoco_de_hoje_por_cima_do_de_ontem_ja_enviado_chega(
    aparelho, servidor, ciclo
):
    aparelho.tocar(ALMEIDA)
    assert ciclo() is True
    ontem = aparelho.toques[-1]
    # Sem bateria, religa hoje mostrando ontem, e o aluno aparece como registrado.
    aparelho.religar(-UM_DIA + HORA, UM_DIA)
    aparelho.confirmar()
    aparelho.tocar(ALMEIDA, False)
    aparelho.passar(MINUTO)
    aparelho.tocar(ALMEIDA)
    aparelho.passar(MINUTO)

    assert ciclo() is True

    conferir_toque(servidor, ontem)
    conferir_toque(servidor, aparelho.toques[-1])
    assert servidor.recusas == []


def test_contrato_perda_aceita_ontem_nao_enviado_da_lugar_ao_de_hoje(
    aparelho, servidor, ciclo
):
    aparelho.tocar(ALMEIDA)
    aparelho.religar(-UM_DIA + HORA, UM_DIA)
    aparelho.confirmar()
    aparelho.tocar(ALMEIDA, False)
    aparelho.tocar(ALMEIDA)

    assert ciclo() is True

    # Só o de ontem se perde, e o de hoje chega certo.
    conferir_toque(servidor, aparelho.toques[-1])
    assert len(servidor.certos) == 1


def test_contrato_desfazer_depois_de_religar_no_mesmo_dia_vale_no_servidor(
    aparelho, servidor, ciclo
):
    aparelho.tocar(ALMEIDA)
    assert ciclo() is True
    aparelho.religar(timedelta(0), 5 * MINUTO)
    aparelho.tocar(ALMEIDA, False)

    assert ciclo() is True

    conferir_tudo(aparelho, servidor)


# --- Ligado de um dia para o outro ------------------------------------------


@pytest.mark.parametrize("vai_comer", [True, False], ids=["registrar", "desfazer"])
@pytest.mark.parametrize("enviado", [0, 1], ids=["pendente", "enviado"])
@pytest.mark.parametrize(
    ("passou", "outro_id"),
    [(12 * HORA - MINUTO, False), (12 * HORA, True), (13 * HORA, True)],
    ids=["11h59", "12h", "13h"],
)
def test_contrato_linha_desta_ligada_com_12_horas_ou_mais_ganha_id_novo(
    aparelho, passou, outro_id, enviado, vai_comer
):
    antiga = aparelho.guardar(
        ALMEIDA, aparelho.verdade, aparelho.verdade, enviado=enviado
    )
    # Quem conta é o tempo ligado: o relógio só andou uma hora.
    aparelho.passar(passou)
    aparelho.erro = HORA - passou

    aparelho.tocar(ALMEIDA, vai_comer)

    (linha,) = aparelho.ler()
    assert (linha["id"] != antiga["id"]) is outro_id
    assert (linha["vai_comer"], linha["enviado"]) == (int(vai_comer), 0)
    assert linha["segundos_ligado"] == aparelho.tempo_ligado()
    guardadas = [antiga] if outro_id and not enviado else []
    assert aparelho.ler("registro_incerto") == guardadas
    aparelho.tocar(ALMEIDA, not vai_comer)
    assert ids(aparelho.ler()) == {linha["id"]}


def test_contrato_as_12_horas_contam_da_ultima_mudanca(aparelho):
    aparelho.erro = -HORA
    aparelho.tocar(ALMEIDA)
    (antes,) = aparelho.ler()
    for _ in range(2):
        aparelho.passar(6 * HORA)
        aparelho.erro -= 6 * HORA
        aparelho.tocar(ALMEIDA, False)

    assert ids(aparelho.ler()) == {antes["id"]}
    assert aparelho.ler("registro_incerto") == []


@pytest.mark.parametrize("envia", [True, False], ids=["enviado", "pendente"])
@pytest.mark.parametrize("so_desfaz", [False, True], ids=["de-novo", "so-desfaz"])
def test_contrato_dois_dias_ligado_com_a_hora_errada_guarda_os_dois_almocos(
    aparelho, servidor, ajustador, ciclo, envia, so_desfaz
):
    # No segundo dia, a tela ainda mostra o dia do primeiro. O script falha.
    ajustador.responder("exit 1")
    aparelho.erro = -UM_DIA if envia else timedelta(0)
    aparelho.confirmar()
    aparelho.tocar(ALMEIDA)
    if envia:
        ciclo()
        assert len(servidor.certos) == 1
    aparelho.passar(UM_DIA)
    aparelho.erro = -UM_DIA
    aparelho.tocar(ALMEIDA, False)
    aparelho.passar(MINUTO)
    if not so_desfaz:
        aparelho.tocar(ALMEIDA)

    ciclo()

    conferir_tudo(aparelho, servidor)
    assert len(servidor.certos) == 2


# --- A hora que não volta -----------------------------------------------------


@pytest.mark.parametrize("vai_comer", [True, False], ids=["registrar", "desfazer"])
@pytest.mark.parametrize(
    "outros",
    [{}, {"enviado": 1}, {"enviado": 1, "boot_id": "outra-ligada"}],
    ids=["pendente", "enviado", "de-outra-ligada"],
)
@pytest.mark.parametrize("voltou", [0, 30, 60, 61], ids="{}s".format)
def test_contrato_a_hora_gravada_nao_volta_ate_60_segundos(
    aparelho, voltou, outros, vai_comer
):
    antes = aparelho.verdade
    aparelho.guardar(ALMEIDA, antes, antes, **outros)
    aparelho.passar(10 * SEGUNDO)
    aparelho.erro = -(10 + voltou) * SEGUNDO

    aparelho.tocar(ALMEIDA, vai_comer)

    (linha,) = aparelho.ler()
    esperada = antes + timedelta(milliseconds=1) if voltou <= 60 else aparelho.relogio()
    assert ler_instante(linha["registrado_em"]) == esperada
    assert linha["data"] == dia(antes)
    assert linha["segundos_ligado"] == aparelho.tempo_ligado()


@pytest.mark.parametrize("ultimo", [True, False], ids=["almocar", "desfazer"])
def test_contrato_mudar_logo_depois_do_ajuste_vale_no_servidor(
    aparelho, servidor, ajustador, ciclo, ultimo
):
    aparelho.erro = -HORA
    aparelho.confirmar()
    aparelho.passar(29 * SEGUNDO)
    aparelho.tocar(ALMEIDA)
    if ultimo:
        aparelho.tocar(ALMEIDA, False)
    assert ciclo() is True
    # O ajuste arredondou para baixo: o relógio ficou antes do que já foi enviado.
    assert aparelho.erro == -29 * SEGUNDO

    aparelho.passar(5 * SEGUNDO)
    aparelho.tocar(ALMEIDA, ultimo)
    assert ciclo() is True

    conferir_tudo(aparelho, servidor)


@pytest.mark.parametrize(("milesimos", "vale"), [(-1, False), (0, False), (1, True)])
def test_apoio_o_servidor_falso_so_troca_por_uma_hora_maior(servidor, milesimos, vale):
    """Como no spec 022: com a hora igual, o registro é aceito e nada muda."""
    servidor.agora = VERDADE + HORA
    registro = {
        "id": "um", "matricula": ALMEIDA, "turma_id": 1, "data": dia(VERDADE),
        "refeicao": "almoco", "tipo": "presenca", "vai_comer": True,
        "registrado_em": VERDADE.isoformat(), "data_incerta": False,
    }
    depois = VERDADE + timedelta(milliseconds=milesimos)
    mudado = registro | {"vai_comer": False, "registrado_em": depois.isoformat()}

    for enviado in (registro, mudado):
        assert servidor.processar({"registros": [enviado]})["aceitos"] == ["um"]

    assert (servidor.achar(ALMEIDA, VERDADE) == mudado) is vale


# --- A pessoa e a rotina ao mesmo tempo --------------------------------------


@pytest.mark.parametrize("primeiro", ["pessoa", "rotina"])
def test_contrato_pessoa_ajustando_ao_mesmo_tempo_que_a_rotina(
    aparelho, servidor, ajustador, configuracao, iniciar_ciclo, tmp_path, primeiro
):
    from refeitorio_terminal import criar_app

    aparelho.erro = UM_DIA
    aparelho.tocar(ALMEIDA)
    comecou, solto = prender_script(ajustador, tmp_path, ajustador.acerta)
    tela = criar_app(configuracao).test_client()
    respostas = []

    def pessoa():
        # A data que ela escolhe também está errada.
        nova = escrever(aparelho.verdade - 5 * HORA)
        respostas.append(tela.post(
            "/api/relogio/ajustar", json={"nova": nova, "confirmar_volta": True}
        ).status_code)

    linha = threading.Thread(target=pessoa, daemon=True)
    if primeiro == "pessoa":
        linha.start()
        aguardar(comecou.exists, "chamar o script")
        esperar_fim = iniciar_ciclo()
    else:
        esperar_fim = iniciar_ciclo()
        aguardar(comecou.exists, "chamar o script")
        linha.start()
    time.sleep(0.1)
    solto.touch()
    linha.join(10)
    esperar_fim()

    assert respostas and respostas[0] in (200, 409)
    aparelho.tocar(BARBOSA)
    assert iniciar_ciclo()() is True
    assert aparelho.confirmado
    conferir_relogio_certo(aparelho)
    conferir_tudo(aparelho, servidor)


# --- Hora do servidor que não vale --------------------------------------------


def conferir_ciclo_sem_hora(aparelho, servidor, ajustador, ciclo):  # noqa: F811
    aparelho.erro = UM_DIA
    aparelho.tocar(ALMEIDA)
    antes = aparelho.ler()

    assert ciclo() is False

    assert servidor.envios == []
    assert ajustador.chamadas == []
    assert aparelho.ler() == antes
    assert not aparelho.confirmado
    # No próximo ciclo, tudo segue.
    servidor.no_caminho = lambda: None
    servidor.falhas_da_hora = []
    assert ciclo() is True
    conferir_tudo(aparelho, servidor)


@pytest.mark.parametrize("hora", HORAS_ERRADAS.values(), ids=HORAS_ERRADAS)
def test_contrato_hora_absurda_nao_vale_e_nada_e_enviado(
    aparelho, servidor, ajustador, ciclo, hora
):
    servidor.falhas_da_hora = [responder(200, {"agora": hora})]

    conferir_ciclo_sem_hora(aparelho, servidor, ajustador, ciclo)


@pytest.mark.parametrize(
    "falha",
    [
        responder(200, {}), responder(200, []), responder(200, b""), responder(200, b"null"),
        responder(200, b"<html>Portal da rede</html>"), responder(200, b"\xff\xfe"),
        responder(401, {"agora": VERDADE.isoformat()}),
        responder(500, {"agora": VERDADE.isoformat()}),
        responder(302, {"agora": VERDADE.isoformat()}, Location="/api/v1/outra"),
    ],
    ids=["sem-agora", "lista", "vazia", "nula", "html", "bytes", "401", "500", "302"],
)
def test_contrato_resposta_errada_da_hora_nao_vale(
    aparelho, servidor, ajustador, ciclo, falha
):
    servidor.falhas_da_hora = [falha]

    conferir_ciclo_sem_hora(aparelho, servidor, ajustador, ciclo)


def test_contrato_a_data_fixa_e_a_primeira_hora_que_vale(aparelho, ajustador, ciclo):
    aparelho.religar(HORA, DATA_FIXA - aparelho.verdade)

    assert ciclo() is True

    assert ajustador.chamadas == [["2026-12-01T00:00"]]


@pytest.mark.parametrize(
    "ajuste_no_meio", [timedelta(0), -HORA, UM_DIA], ids=["parado", "atrasa", "adianta"]
)
def test_contrato_resposta_que_demorou_mais_de_10_segundos_nao_vale(
    aparelho, servidor, ajustador, ciclo, ajuste_no_meio
):
    # Pelo relógio, a demora poderia parecer outra: quem conta é o tempo ligado.
    def demorar():
        aparelho.passar(11 * SEGUNDO)
        aparelho.erro += ajuste_no_meio

    servidor.no_caminho = demorar

    conferir_ciclo_sem_hora(aparelho, servidor, ajustador, ciclo)


@pytest.mark.parametrize("ajuste_no_meio", [-HORA, HORA, UM_DIA], ids=str)
def test_contrato_o_relogio_que_pula_no_meio_do_pedido_nao_conta_como_demora(
    aparelho, servidor, ciclo, turma, ajuste_no_meio
):
    aparelho.erro = 3 * HORA
    almocar(aparelho, turma)

    def pular():
        aparelho.passar(8 * SEGUNDO)
        aparelho.erro += ajuste_no_meio

    servidor.no_caminho = pular

    assert ciclo() is True

    conferir_tudo(aparelho, servidor)
    assert abs(aparelho.erro) <= 40 * SEGUNDO


def test_contrato_servidor_preso_na_hora_e_abandonado_no_prazo(
    aparelho, servidor, ajustador, iniciar_ciclo, prazos
):
    prazos(PRAZO_DA_REDE=0.3, PRAZO_DO_CICLO=0.3)
    aparelho.erro = UM_DIA
    aparelho.tocar(ALMEIDA)
    servidor.falhas_da_hora = [prender]

    assert iniciar_ciclo()() is False

    assert iniciar_ciclo.duracao < 3
    assert servidor.envios == [] and ajustador.chamadas == []


def test_ca03_do_025_resposta_perdida_e_relogio_errado_nao_duplicam(
    aparelho, servidor, ciclo, turma
):
    aparelho.erro = UM_DIA
    almocar(aparelho, turma)
    servidor.falhas = [gravar_e_sumir]
    assert ciclo() is False
    aparelho.passar(MINUTO)

    assert ciclo() is True

    conferir_tudo(aparelho, servidor)


# --- `procurando` -------------------------------------------------------------


@pytest.mark.parametrize(
    ("ambiente", "procurando"),
    [
        ({}, True),
        ({"TERMINAL_SERVIDOR_URL": "https://refeitorio.invalid"}, True),
        ({"TERMINAL_SERVIDOR_URL": ""}, False),
        ({"TERMINAL_TOKEN": ""}, False),
        ({"TERMINAL_SERVIDOR_URL": "http://refeitorio.invalid"}, False),
        ({"TERMINAL_SERVIDOR_URL": "refeitorio.invalid"}, False),
    ],
    ids=["local", "https", "sem-endereco", "sem-token", "sem-https", "sem-esquema"],
)
def test_ca06_procurando_segue_a_conferencia_da_rotina(
    aparelho, servidor, configuracao, rede, ambiente, procurando
):
    from refeitorio_terminal import criar_app

    corpo = ler_json(
        criar_app(configuracao | ambiente).test_client().get("/api/relogio")
    )

    assert corpo["procurando"] is procurando
    assert servidor.pedidos == [] and rede == []


@pytest.mark.parametrize("rota", ["confirmar", "ajustar"])
def test_ca06_confirmar_e_ajustar_devolvem_procurando(aparelho, cliente, rota):
    corpo = {"nova": escrever(aparelho.verdade)} if rota == "ajustar" else {}

    resposta = cliente.post(f"/api/relogio/{rota}", json=corpo)

    conferir_situacao(resposta)
    assert ler_json(resposta)["procurando"] is True


def test_ca06_sem_servidor_a_pessoa_confirma_como_no_018(aparelho, servidor, ciclo, cliente):
    servidor.parar()

    assert ciclo() is False

    corpo = ler_json(cliente.get("/api/relogio"))
    assert (corpo["confirmado"], corpo["pode_confirmar"]) == (False, True)
    assert cliente.post("/api/relogio/confirmar", json={}).status_code == 200
    assert postar(cliente, ALMEIDA).status_code == 200
