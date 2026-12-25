"""Testes do spec 025: troca dos dados locais e das fotos."""

import copy
import hashlib
import json
import os
import time

import pytest

from apoio_sincronizar import (  # noqa: F401 (as fixtures são usadas pelo nome)
    DANTAS,
    MEGA,
    aguardar,
    aluno,
    avisos,
    caminho,
    cardapio,
    ciclo,
    configuracao,
    cortar_no_meio,
    criar_servidor,
    demorar,
    enviar,
    fotos,
    gotejar,
    gotejar_o_cabecalho,
    gravar_e_sumir,
    iniciar_ciclo,
    ler_configuracao,
    ler_dados,
    matriculas,
    pacote,
    pendentes,
    prazos,
    prender,
    rede,
    registro_do_log,
    responder,
    semear,
    servidor,
    sudo,
)
from test_registro_do_aluno import (
    ALMEIDA,
    BARBOSA,
    CAVALCANTE,
    consultar,
    executar,
    postar,
)

FOTO_A, FOTO_B = b"\xff\xd8 foto inventada A" * 900, b"\xff\xd8 foto inventada B" * 900


def nome_de(conteudo):
    return f"{hashlib.sha256(conteudo).hexdigest()}.jpg"


def com_fotos(*nomes):
    return pacote(cardapios=[cardapio(dia, nome) for dia, nome in enumerate(nomes)])


def listar(pasta):
    return set(os.listdir(pasta)) if pasta.exists() else set()


@pytest.fixture
def cliente(caminho):
    from refeitorio_terminal import criar_app

    return criar_app({"TERMINAL_BANCO": str(caminho)}).test_client()


# --- Pacote bom ----------------------------------------------------------


def test_contrato_o_pacote_troca_todos_os_dados_e_guarda_a_versao(
    caminho, servidor, ciclo
):
    dados = pacote()
    servidor.publicar(dados)

    assert ciclo() is True

    lidos = ler_dados(caminho)
    assert lidos["versao"] == servidor.versao
    assert lidos["curso"] == sorted((c["id"], c["nome"]) for c in dados["cursos"])
    assert lidos["turma"] == sorted(
        (t["id"], t["curso_id"], t["nome"], t["ordem"]) for t in dados["turmas"]
    )
    assert lidos["aluno"] == sorted(
        (a["matricula"], a["nome"], a["turma_id"]) for a in dados["alunos"]
    )
    assert [linha[:3] for linha in lidos["cardapio"]] == [
        (c["data"], c["refeicao"], c["foto"]) for c in dados["cardapios"]
    ]
    assert [json.loads(linha[3]) for linha in lidos["cardapio"]] == [
        c["itens"] for c in dados["cardapios"]
    ]
    assert ler_configuracao(caminho, "ultima_turma") == "1"


def test_contrato_a_versao_recebida_vai_no_proximo_envio(caminho, servidor, ciclo):
    servidor.publicar(pacote())
    assert ciclo() is True
    dados = ler_dados(caminho)

    assert ciclo() is True

    assert servidor.envios[-1]["versao_dados"] == servidor.versao
    assert ler_dados(caminho) == dados


def test_contrato_versao_nova_sem_os_dados_nao_e_guardada(caminho, servidor, ciclo):
    # Guardar faria o servidor achar que o terminal já tem o pacote.
    dados = ler_dados(caminho)
    servidor.falhas = [
        lambda servidor, pedido, corpo: enviar(
            pedido, 200, servidor.processar(corpo) | {"versao_dados": "versao-nova"}
        )
    ]

    ciclo()

    assert ler_dados(caminho) == dados


@pytest.mark.parametrize("com_alunos", [True, False], ids=["com-alunos", "sem-alunos"])
def test_contrato_terminal_sem_alunos_aceita_o_primeiro_pacote(
    caminho, servidor, ciclo, com_alunos
):
    for tabela in ("aluno", "turma", "curso", "cardapio"):
        executar(caminho, f"DELETE FROM {tabela}")
    executar(caminho, "DELETE FROM configuracao WHERE chave = 'versao_dados'")
    servidor.publicar(pacote() if com_alunos else pacote(alunos=[]))

    assert ciclo() is True

    assert not servidor.envios[0]["versao_dados"]
    assert len(consultar(caminho, "SELECT id FROM turma")) == 2
    assert len(matriculas(caminho)) == (3 if com_alunos else 0)
    assert ler_configuracao(caminho, "versao_dados") == servidor.versao


# --- CA-04: pacote ruim --------------------------------------------------

CAMPOS = {
    "cursos": {"id": "1", "nome": None},
    "turmas": {"id": "1", "curso_id": "1", "nome": 5, "ordem": True},
    "alunos": {"matricula": 20270001, "nome": None, "turma_id": "1"},
    "cardapios": {"data": 20270210, "refeicao": None, "foto": 7, "itens": "Arroz"},
}


def montar_ruins():
    """Nome do caso e o pacote. Um defeito por vez, sobre um pacote bom."""
    ruins = {
        "lista": [], "texto": "dados", "objeto-vazio": {},
        "sem-nenhum-aluno": pacote(alunos=[]),
        "turma-sem-curso": pacote(cursos=[{"id": 1, "nome": "Curso Novo"}]),
        "aluno-sem-turma": pacote(alunos=[aluno(ALMEIDA), aluno(DANTAS, turma_id=99)]),
        "itens-que-nao-sao-texto": pacote(cardapios=[cardapio(itens=[1, 2])]),
        "numero-grande-demais": pacote(
            turmas=[{"id": 10**30, "curso_id": 1, "nome": "Turma", "ordem": 1}],
            alunos=[aluno(ALMEIDA, turma_id=10**30)],
        ),
        "texto-que-nao-se-grava": pacote(alunos=[aluno(ALMEIDA, nome="\ud800")]),
    }
    for lista, campos in CAMPOS.items():
        ruins[f"sem-{lista}"] = pacote()
        del ruins[f"sem-{lista}"][lista]
        ruins[f"{lista}-nulo"] = pacote(**{lista: None})
        ruins[f"{lista}-com-texto"] = pacote(**{lista: ["texto"]})
        bom = pacote()[lista]
        ruins[f"{lista}-repetido"] = pacote(**{lista: [*bom, bom[0]]})
        for campo, errado in campos.items():
            sem_campo, trocado = copy.deepcopy(bom), copy.deepcopy(bom)
            del sem_campo[-1][campo]
            trocado[-1][campo] = errado
            ruins[f"{lista}-sem-{campo}"] = pacote(**{lista: sem_campo})
            ruins[f"{lista}-{campo}-errado"] = pacote(**{lista: trocado})
    return ruins


RUINS = montar_ruins()


@pytest.mark.parametrize("ruim", RUINS.values(), ids=RUINS)
def test_ca04_pacote_ruim_e_descartado_e_valem_os_dados_antigos(
    caminho, servidor, ciclo, avisos, ruim
):
    antes = ler_dados(caminho)
    servidor.publicar(ruim)

    ciclo()

    assert ler_dados(caminho) == antes
    assert ler_configuracao(caminho, "ultima_turma") == "1"
    assert avisos().strip()

    servidor.publicar(pacote())
    assert ciclo() is True
    assert matriculas(caminho) == {ALMEIDA, BARBOSA, DANTAS}


def test_ca04_pacote_ruim_nao_impede_o_envio_dos_registros(caminho, servidor, ciclo):
    ids = semear(caminho, 3)
    servidor.publicar(pacote(alunos=[]))

    ciclo()
    servidor.publicar(pacote())
    assert ciclo() is True

    assert set(servidor.registros) == set(ids)
    assert not pendentes(caminho)


@pytest.mark.parametrize("falha", [cortar_no_meio, gravar_e_sumir], ids=["cortado", "sumiu"])
def test_ca04_pacote_cortado_mantem_os_dados_antigos(caminho, servidor, ciclo, falha):
    antes = ler_dados(caminho)
    servidor.publicar(pacote())
    servidor.falhas = [falha]

    assert ciclo() is False

    assert ler_dados(caminho) == antes


@pytest.mark.parametrize(
    "gatilho",
    [
        "INSERT ON aluno WHEN NEW.matricula = 'FICT0104'",
        "INSERT ON cardapio",
        "UPDATE ON configuracao WHEN NEW.chave = 'versao_dados'",
        "INSERT ON configuracao WHEN NEW.chave = 'versao_dados'",
    ],
    ids=["no-aluno", "no-cardapio", "na-versao", "na-versao-inserida"],
)
def test_ca04_falha_no_meio_da_troca_desfaz_tudo(caminho, servidor, ciclo, gatilho):
    # Antes ou depois da gravação da versão, tudo está na mesma transação.
    momento = "BEFORE" if gatilho.startswith("INSERT ON configuracao") else "AFTER"
    executar(
        caminho,
        f"CREATE TRIGGER falha {momento} {gatilho} "
        "BEGIN SELECT RAISE(FAIL, 'falha simulada'); END",
    )
    antes = ler_dados(caminho)
    servidor.publicar(pacote())

    assert ciclo() is False

    assert ler_dados(caminho) == antes
    executar(caminho, "DROP TRIGGER falha")
    assert ciclo() is True
    assert ler_configuracao(caminho, "versao_dados") == servidor.versao


# --- CA-05: aluno que saiu -----------------------------------------------


def test_ca05_aluno_fora_do_pacote_some_da_lista_e_o_registro_dele_vai(
    caminho, servidor, ciclo, cliente
):
    assert postar(cliente, ALMEIDA).status_code == 200
    (primeiro,) = pendentes(caminho)
    # Registra enquanto o pacote sem ele está a caminho.
    servidor.antes = lambda corpo: (
        len(servidor.envios) == 1 and postar(cliente, CAVALCANTE)
    )
    servidor.ignorar = {primeiro}
    servidor.publicar(pacote(alunos=[aluno(BARBOSA)]))

    ciclo()

    lista = cliente.get("/api/turmas/1/alunos").get_json()
    assert [linha["matricula"] for linha in lista] == [BARBOSA]
    assert matriculas(caminho) == {BARBOSA}
    assert primeiro in pendentes(caminho)

    servidor.ignorar = set()
    assert ciclo() is True

    recebidos = {r["matricula"]: r["turma_id"] for r in servidor.registros.values()}
    assert recebidos == {ALMEIDA: 1, CAVALCANTE: 2}
    assert not pendentes(caminho)


# --- Fotos ---------------------------------------------------------------


def test_contrato_fotos_que_faltam_sao_baixadas_uma_vez(caminho, fotos, servidor, ciclo):
    a, b = servidor.publicar_foto(FOTO_A), servidor.publicar_foto(FOTO_B)
    servidor.publicar(com_fotos(a, b, a, None))

    assert ciclo() is True
    assert ciclo() is True

    assert (fotos / a).read_bytes() == FOTO_A
    assert (fotos / b).read_bytes() == FOTO_B
    assert listar(fotos) == {a, b}
    assert sorted(servidor.fotos_pedidas) == sorted([a, b])


NOMES_RUINS = {
    "sobe-de-pasta": "../fora.jpg",
    "sobe-com-nome-certo": f"../{'a' * 64}.jpg",
    "absoluto": f"/{'a' * 64}.jpg",
    "dentro-de-pasta": f"pasta/{'a' * 64}.jpg",
    "codificado": "..%2f..%2ffora.jpg",
    "contrabarra": f"..\\{'a' * 64}.jpg",
    "outra-extensao": f"{'a' * 64}.py",
    "curto": f"{'a' * 63}.jpg",
    "comprido": f"{'a' * 65}.jpg",
    "nao-hexadecimal": f"{'g' * 64}.jpg",
    "quebra-de-linha": f"{'a' * 64}.jpg\n",
    "com-consulta": f"{'a' * 64}.jpg?x=1",
    "algarismo-de-outra-escrita": f"{'٣' * 64}.jpg",
    "vazio": "",
}


@pytest.mark.parametrize("ruim", NOMES_RUINS.values(), ids=NOMES_RUINS)
def test_contrato_foto_com_nome_ruim_nem_e_pedida(
    tmp_path, caminho, fotos, servidor, ciclo, ruim
):
    boa = servidor.publicar_foto(FOTO_A)
    servidor.publicar(com_fotos(ruim, boa))
    servidor.falhas_das_fotos = [
        lambda servidor, pedido, nome: enviar(pedido, 200, FOTO_A) for _ in range(2)
    ]

    ciclo()

    assert servidor.fotos_pedidas == [boa]
    assert listar(fotos) == {boa}
    assert [f for f in tmp_path.rglob("*.jpg")] == [fotos / boa]
    # A foto não desfaz os dados.
    assert matriculas(caminho) == {ALMEIDA, BARBOSA, DANTAS}


FALHAS_DA_FOTO = {
    "404": responder(404, {"erro": "não existe"}),
    "500": responder(500, FOTO_A),
    "cortada": cortar_no_meio,
    "enorme": responder(200, b"\xff" * (11 * MEGA)),
    "presa": prender,
    "byte-a-byte": gotejar,
    "cabecalho-byte-a-byte": gotejar_o_cabecalho,
}


@pytest.mark.parametrize("falha", FALHAS_DA_FOTO.values(), ids=FALHAS_DA_FOTO)
def test_contrato_falha_numa_foto_nao_impede_as_outras_e_tenta_de_novo(
    caminho, fotos, servidor, ciclo, iniciar_ciclo, prazos, falha
):
    prazos(PRAZO_DA_REDE=0.7)
    a, b = servidor.publicar_foto(FOTO_A), servidor.publicar_foto(FOTO_B)
    servidor.publicar(com_fotos(a, b))
    servidor.falhas_das_fotos = [falha]

    ciclo()

    assert iniciar_ciclo.duracao < 8
    (falhou,) = {a, b} - listar(fotos)
    assert sorted(servidor.fotos_pedidas) == sorted([a, b])
    assert matriculas(caminho) == {ALMEIDA, BARBOSA, DANTAS}
    assert ler_configuracao(caminho, "versao_dados") == servidor.versao

    # Os dados não mudaram, e mesmo assim a foto que falta é buscada.
    assert ciclo() is True

    assert servidor.fotos_pedidas.count(falhou) == 2
    assert (fotos / falhou).read_bytes() == servidor.fotos[falhou]
    assert listar(fotos) == {a, b}


def test_contrato_a_foto_so_aparece_depois_de_inteira(fotos, servidor, iniciar_ciclo):
    nome = servidor.publicar_foto(FOTO_A)
    servidor.publicar(com_fotos(nome))
    metade = len(FOTO_A) // 2
    chegou = []

    def em_duas_partes(servidor, pedido, _):
        enviar(pedido, 200, FOTO_A[:metade], tamanho=len(FOTO_A))
        for _ in range(10):
            time.sleep(0.02)
            chegou.append((fotos / nome).exists())
        pedido.wfile.write(FOTO_A[metade:])

    servidor.falhas_das_fotos = [em_duas_partes]

    assert iniciar_ciclo()() is True

    assert chegou == [False] * 10
    assert (fotos / nome).read_bytes() == FOTO_A


def test_contrato_foto_redirecionada_nao_leva_o_token_a_outro_endereco(
    fotos, servidor, criar_servidor, ciclo
):
    destino = criar_servidor()
    nome = servidor.publicar_foto(FOTO_A)
    destino.publicar_foto(FOTO_A)
    servidor.publicar(com_fotos(nome))
    servidor.falhas_das_fotos = [
        responder(302, b"", Location=f"{destino.url}/api/v1/fotos/{nome}")
    ]

    ciclo()

    assert destino.pedidos == []
    assert listar(fotos) == set()


def test_ca08_as_fotos_nao_contam_no_prazo_do_ciclo(fotos, servidor, ciclo, prazos):
    prazos(PRAZO_DA_REDE=5, PRAZO_DO_CICLO=1)
    nomes = [servidor.publicar_foto(b"foto inventada %d" % n) for n in range(4)]
    servidor.publicar(com_fotos(*nomes))
    servidor.falhas_das_fotos = [demorar(0.4) for _ in nomes]

    assert ciclo() is True

    assert listar(fotos) == set(nomes)


def test_contrato_foto_sem_uso_e_apagada_e_os_outros_arquivos_ficam(
    tmp_path, caminho, fotos, servidor, ciclo
):
    a, b = servidor.publicar_foto(FOTO_A), servidor.publicar_foto(FOTO_B)
    servidor.publicar(com_fotos(a, b))
    assert ciclo() is True
    alheios = {"LEIA-ME.md", "logo.jpg", f"{'a' * 63}.jpg", f"{'b' * 64}.png"}
    for nome in alheios:
        (fotos / nome).write_text("não é da rotina")
    (fotos / "pasta").mkdir()
    (fotos / "pasta" / nome_de(b"outra")).write_text("não é da rotina")
    (tmp_path / nome_de(b"de fora")).write_text("não é da rotina")

    servidor.publicar(com_fotos(b))
    assert ciclo() is True

    assert listar(fotos) == {b, "pasta"} | alheios
    assert (fotos / "pasta" / nome_de(b"outra")).exists()
    assert (tmp_path / nome_de(b"de fora")).exists()


@pytest.mark.parametrize("situacao", ["fora-do-ar", "pacote-ruim"])
def test_contrato_sem_pacote_novo_as_fotos_em_uso_ficam(
    caminho, fotos, servidor, ciclo, situacao
):
    a = servidor.publicar_foto(FOTO_A)
    servidor.publicar(com_fotos(a))
    assert ciclo() is True

    if situacao == "fora-do-ar":
        servidor.parar()
    else:
        servidor.publicar(pacote(alunos=[]))
    ciclo()

    assert (fotos / a).read_bytes() == FOTO_A
    if situacao == "fora-do-ar":
        servidor.voltar()


def test_contrato_pasta_de_fotos_que_nao_abre_nao_desfaz_os_dados(
    caminho, fotos, servidor, ciclo
):
    fotos.write_text("há um arquivo no lugar da pasta")
    servidor.publicar(com_fotos(servidor.publicar_foto(FOTO_A)))
    ids = semear(caminho)

    ciclo()

    assert matriculas(caminho) == {ALMEIDA, BARBOSA, DANTAS}
    assert set(servidor.registros) == set(ids)
    assert not pendentes(caminho)


def test_ca08_registrar_nao_espera_uma_foto_presa(
    caminho, servidor, iniciar_ciclo, prazos, cliente
):
    prazos(PRAZO_DA_REDE=1.5)
    servidor.publicar(com_fotos(servidor.publicar_foto(FOTO_A)))
    servidor.falhas_das_fotos = [prender]
    esperar_fim = iniciar_ciclo()
    aguardar(lambda: servidor.fotos_pedidas, "a rotina pedir a foto")

    comeco = time.monotonic()
    assert postar(cliente, ALMEIDA).status_code == 200
    assert time.monotonic() - comeco < 0.7

    esperar_fim()
    assert iniciar_ciclo.duracao < 6
