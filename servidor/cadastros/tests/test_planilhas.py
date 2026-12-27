"""Spec 012: leitura da planilha. Todos os dados são fictícios.

As planilhas são geradas na hora, em memória ou em tmp_path. O módulo
`cadastros.planilhas` é importado dentro das funções para cada critério falhar por si.
Nada aqui usa o banco.
"""

import io
import re
import sys
import unicodedata
import zipfile

import openpyxl
import pytest
import xlwt
from django.template import Context, Template

MODELO = "google_classroom"
CABECALHO = ["#", "Matricula", "Nome", "E-mail do Google Classroom"]
DOMINIO = "exemplo.invalid"

# Fora da ordem alfabética, como no arquivo de exemplo. Um e-mail vem como "-".
ALUNOS = [
    ("000000000123", "Bruna Exemplo Nóbrega", f"bruna.ficticia@{DOMINIO}"),
    ("202500000002", "Aluno Exemplo Almeida", "-"),
    ("002500000003", "Caio Exemplo D'Ávila", f"caio.ficticio@{DOMINIO}"),
]
ESPERADO = [(n, m, nome) for n, (m, nome, _) in enumerate(ALUNOS, start=2)]

FORMATOS = ["xls", "xlsx"]


# Geração das planilhas


def gerar_xlsx(*abas, aba_ativa=0):
    livro = openpyxl.Workbook()
    livro.remove(livro.active)
    for numero, linhas in enumerate(abas, start=1):
        aba = livro.create_sheet(f"Aba {numero}")
        for i, linha in enumerate(linhas, start=1):
            for j, valor in enumerate(linha, start=1):
                if valor is not None:
                    aba.cell(row=i, column=j, value=valor)
    livro.active = aba_ativa
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


def gerar_xls(*abas, aba_ativa=0):
    livro = xlwt.Workbook()
    for numero, linhas in enumerate(abas, start=1):
        aba = livro.add_sheet(f"Aba {numero}")
        for i, linha in enumerate(linhas):
            for j, valor in enumerate(linha):
                if valor is not None:
                    aba.write(i, j, valor)
    livro.set_active_sheet(aba_ativa)
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


GERADORES = {"xls": gerar_xls, "xlsx": gerar_xlsx}


def linhas_do_modelo(alunos=ALUNOS):
    """Cabeçalho mais uma linha por aluno, com todas as células em texto."""
    return [CABECALHO] + [[str(n), *aluno] for n, aluno in enumerate(alunos, start=1)]


def muitos_alunos(quantidade):
    return [
        (f"{n:012d}", f"Aluno Exemplo {n}", f"ficticio{n}@{DOMINIO}")
        for n in range(1, quantidade + 1)
    ]


def xlsx_com_tamanho(tamanho):
    """Um .xlsx válido, com exatamente `tamanho` bytes."""
    base = gerar_xlsx(linhas_do_modelo())

    def encher(bytes_a_mais):
        saida = io.BytesIO(base)
        with zipfile.ZipFile(saida, "a", zipfile.ZIP_STORED) as pacote:
            pacote.writestr("enchimento.bin", b"\0" * bytes_a_mais)
        return saida.getvalue()

    conteudo = encher(tamanho - len(encher(0)))
    assert len(conteudo) == tamanho
    return conteudo


# Leitura e conferência


def ler(conteudo):
    from cadastros.planilhas import ler_planilha

    return ler_planilha(io.BytesIO(conteudo), MODELO)


def como_tuplas(planilha):
    return [(item.linha, item.matricula, item.nome) for item in planilha.linhas]


def erros_de(conteudo):
    """Confere que a planilha é recusada e devolve as mensagens."""
    from cadastros.planilhas import PlanilhaInvalida

    with pytest.raises(PlanilhaInvalida) as captura:
        ler(conteudo)
    return conferir_mensagens(captura.value)


def conferir_mensagens(erro):
    assert isinstance(erro.erros, list)
    assert erro.erros, "recusou sem dizer o motivo"
    assert all(isinstance(m, str) and m.strip() for m in erro.erros)
    return erro.erros


def aponta_linha(erros, numero):
    # Aceita "linha 7" e "célula B7", mas não o 7 dentro de uma matrícula.
    return any(re.search(rf"(?<!\d){numero}(?!\d)", mensagem) for mensagem in erros)


def sem_acento(texto):
    decomposto = unicodedata.normalize("NFD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


def cita(erros, palavra):
    return re.search(rf"\b{palavra}\b", sem_acento("\n".join(erros))) is not None


# Modelos


def test_modelo_do_google_classroom_e_o_primeiro_e_tem_nome_para_a_tela():
    from cadastros.planilhas import MODELOS

    assert next(iter(MODELOS)) == MODELO
    # Lido como a tela lê: o contrato não diz se `nome` é atributo ou chave.
    tela = Template("{% autoescape off %}{{ modelo.nome }}{% endautoescape %}")
    nome = tela.render(Context({"modelo": MODELOS[MODELO]}))
    assert nome == "Relatório de e-mails (Google Classroom)"


# CA-01: os dois formatos


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca01_le_o_formato_do_modelo(formato):
    planilha = ler(GERADORES[formato](linhas_do_modelo()))

    assert como_tuplas(planilha) == ESPERADO
    assert all(isinstance(item.matricula, str) for item in planilha.linhas)
    assert planilha.turma is None


def test_ca01_xls_e_xlsx_dao_o_mesmo_resultado():
    linhas = linhas_do_modelo()

    assert como_tuplas(ler(gerar_xls(linhas))) == como_tuplas(ler(gerar_xlsx(linhas)))


@pytest.mark.parametrize("formato, extensao", [("xls", "xlsx"), ("xlsx", "xls")])
def test_ca01_formato_e_reconhecido_pelo_conteudo_e_nao_pela_extensao(
    tmp_path, formato, extensao
):
    from cadastros.planilhas import ler_planilha

    caminho = tmp_path / f"ficticia.{extensao}"
    caminho.write_bytes(GERADORES[formato](linhas_do_modelo()))

    with caminho.open("rb") as arquivo:
        assert como_tuplas(ler_planilha(arquivo, MODELO)) == ESPERADO


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca01_le_so_a_primeira_aba_mesmo_com_outra_ativa(formato):
    outra = linhas_do_modelo([("202599999999", "Outra Aba Exemplo", "-")])

    planilha = ler(GERADORES[formato](linhas_do_modelo(), outra, aba_ativa=1))

    assert como_tuplas(planilha) == ESPERADO


@pytest.mark.parametrize("vazia", [[], ["", "", "", ""], [" ", "  ", " ", " "]])
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca01_linha_vazia_e_ignorada_sem_mudar_a_numeracao(formato, vazia):
    cabecalho, primeira, segunda, terceira = linhas_do_modelo()

    planilha = ler(
        GERADORES[formato]([cabecalho, primeira, vazia, segunda, vazia, terceira])
    )

    assert [item.linha for item in planilha.linhas] == [2, 4, 6]
    assert [item.matricula for item in planilha.linhas] == [a[0] for a in ALUNOS]


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca01_espacos_sobrando_sao_limpos(formato):
    linhas = linhas_do_modelo([("  000000000123 ", "  Aluno   Exemplo  Almeida ", "-")])

    planilha = ler(GERADORES[formato](linhas))

    assert como_tuplas(planilha) == [(2, "000000000123", "Aluno Exemplo Almeida")]


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca01_matricula_com_30_caracteres_e_aceita(formato):
    matricula = "0" * 29 + "1"

    planilha = ler(GERADORES[formato](linhas_do_modelo([(matricula, "Aluno Exemplo", "-")])))

    assert [item.matricula for item in planilha.linhas] == [matricula]


# CA-02: colunas pelo cabeçalho


@pytest.mark.parametrize(
    "matricula, nome",
    [
        ("Matrícula", "Nome"),
        ("MATRÍCULA", "NOME"),
        ("matricula", "nome"),
        ("  Matricula ", " Nome  "),
        # Acento em dois caracteres, como alguns programas gravam.
        ("Matri\u0301cula", "Nome"),
    ],
)
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca02_outra_ordem_e_cabecalhos_escritos_de_outro_jeito(
    formato, matricula, nome
):
    linhas = [["E-MAIL DO GOOGLE CLASSROOM", nome, "#", matricula]]
    linhas += [[a[2], a[1], str(n), a[0]] for n, a in enumerate(ALUNOS, start=1)]

    assert como_tuplas(ler(GERADORES[formato](linhas))) == ESPERADO


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca02_colunas_ignoradas_podem_faltar(formato):
    linhas = [["Nome", "Matricula"]] + [[a[1], a[0]] for a in ALUNOS]

    assert como_tuplas(ler(GERADORES[formato](linhas))) == ESPERADO


# CA-03: coluna obrigatória faltando ou repetida


@pytest.mark.parametrize(
    "faltando, presente", [("Matricula", "Nome"), ("Nome", "Matricula")]
)
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca03_mensagem_diz_a_coluna_que_falta(formato, faltando, presente):
    posicao = CABECALHO.index(faltando)
    linhas = [linha[:posicao] + linha[posicao + 1 :] for linha in linhas_do_modelo()]

    erros = erros_de(GERADORES[formato](linhas))

    assert cita(erros, sem_acento(faltando))
    assert not cita(erros, sem_acento(presente))


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca03_faltando_as_duas_colunas_a_mensagem_diz_as_duas(formato):
    linhas = [[linha[0], linha[3]] for linha in linhas_do_modelo()]

    erros = erros_de(GERADORES[formato](linhas))

    assert cita(erros, "matricula")
    assert cita(erros, "nome")


@pytest.mark.parametrize(
    "repetida, outra_grafia", [("Matricula", "MATRÍCULA"), ("Nome", " nome ")]
)
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca03_coluna_obrigatoria_repetida_e_recusada(formato, repetida, outra_grafia):
    posicao = CABECALHO.index(repetida)
    linhas = [linha + [linha[posicao]] for linha in linhas_do_modelo()]
    linhas[0][-1] = outra_grafia

    assert cita(erros_de(GERADORES[formato](linhas)), sem_acento(repetida))


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca03_cabecalho_fora_da_linha_1_e_recusado(formato):
    linhas = [["Relatório fictício"]] + linhas_do_modelo()

    erros = erros_de(GERADORES[formato](linhas))

    assert cita(erros, "matricula")
    assert cita(erros, "nome")


# CA-04: erros por linha


def planilha_com_problemas(formato, problemas):
    """Vinte alunos certos, trocando as linhas do Excel em `problemas`.

    Cada problema é {linha: (matricula, nome)}.
    """
    linhas = linhas_do_modelo(muitos_alunos(20))
    for numero, (matricula, nome) in problemas.items():
        linhas[numero - 1][1:3] = [matricula, nome]
    return GERADORES[formato](linhas)


def conferir_linhas_apontadas(erros, com_erro, certas=(8, 14, 18)):
    for numero in com_erro:
        assert aponta_linha(erros, numero), f"não apontou a linha {numero}"
    for numero in certas:
        assert not aponta_linha(erros, numero), f"apontou a linha certa {numero}"


@pytest.mark.parametrize("vazia", [None, "", "   "])
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca04_matricula_vazia_aponta_cada_linha(formato, vazia):
    conteudo = planilha_com_problemas(
        formato, {7: (vazia, "Aluno Exemplo"), 13: (vazia, "Aluna Exemplo")}
    )

    conferir_linhas_apontadas(erros_de(conteudo), [7, 13])


@pytest.mark.parametrize("vazio", [None, "", "   "])
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca04_nome_vazio_aponta_cada_linha(formato, vazio):
    conteudo = planilha_com_problemas(
        formato, {7: ("202500000007", vazio), 13: ("202500000013", vazio)}
    )

    conferir_linhas_apontadas(erros_de(conteudo), [7, 13])


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca04_linha_so_com_numero_e_email_nao_conta_como_vazia(formato):
    conteudo = planilha_com_problemas(formato, {7: (None, None)})

    conferir_linhas_apontadas(erros_de(conteudo), [7])


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca04_matricula_repetida_aponta_cada_repeticao(formato):
    # Na linha 17, só fica igual depois de limpar os espaços.
    conteudo = planilha_com_problemas(
        formato,
        {
            7: ("202500000099", "Aluno Exemplo"),
            13: ("202500000099", "Aluna Exemplo"),
            17: (" 202500000099 ", "Aluno Exemplo"),
        },
    )

    conferir_linhas_apontadas(erros_de(conteudo), [13, 17])


@pytest.mark.parametrize("numerica", [202500000099, 202500000099.0, 123, 0])
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca04_matricula_em_celula_numerica_aponta_a_linha(formato, numerica):
    conteudo = planilha_com_problemas(formato, {7: (numerica, "Aluno Exemplo")})

    conferir_linhas_apontadas(erros_de(conteudo), [7])


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca04_varias_matriculas_numericas_apontam_cada_linha(formato):
    conteudo = planilha_com_problemas(
        formato, {7: (202500000098, "Aluno Exemplo"), 13: (202500000099, "Aluna Exemplo")}
    )

    conferir_linhas_apontadas(erros_de(conteudo), [7, 13])


@pytest.mark.parametrize("matricula", ["2025 00000099", "0" * 31])
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca04_matricula_com_espaco_no_meio_ou_longa_demais(formato, matricula):
    conteudo = planilha_com_problemas(formato, {7: (matricula, "Aluno Exemplo")})

    conferir_linhas_apontadas(erros_de(conteudo), [7])


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca04_numero_da_linha_conta_as_linhas_vazias(formato):
    linhas = linhas_do_modelo(muitos_alunos(3))
    linhas[3][1] = ""
    linhas[3:3] = [[], [], []]

    erros = erros_de(GERADORES[formato](linhas))

    assert aponta_linha(erros, 7)
    assert not aponta_linha(erros, 4)


@pytest.mark.parametrize("linhas", [[], [CABECALHO], [CABECALHO, ["", " ", "", ""]]])
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca04_planilha_sem_nenhum_aluno_e_recusada(formato, linhas):
    erros_de(GERADORES[formato](linhas))


# CA-05: todos os erros de uma vez


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca05_todos_os_erros_aparecem_de_uma_vez(formato):
    conteudo = planilha_com_problemas(
        formato,
        {
            4: ("202500000099", "Aluno Exemplo"),
            5: ("", "Aluno Exemplo"),
            7: ("202500000007", ""),
            9: (202500000009, "Aluno Exemplo"),
            11: ("2025 00000011", "Aluno Exemplo"),
            13: ("0" * 31, "Aluno Exemplo"),
            17: ("202500000099", "Aluna Exemplo"),
        },
    )

    conferir_linhas_apontadas(erros_de(conteudo), [5, 7, 9, 11, 13, 17])


# CA-06: arquivo que não é Excel ou está corrompido


def conferir_recusa_de_arquivo(tmp_path, conteudo, extensao):
    from cadastros.planilhas import PlanilhaInvalida, ler_planilha

    caminho = tmp_path / f"ficticia.{extensao}"
    caminho.write_bytes(conteudo)
    with caminho.open("rb") as arquivo, pytest.raises(PlanilhaInvalida) as captura:
        ler_planilha(arquivo, MODELO)
    conferir_mensagens(captura.value)


def zip_qualquer():
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w") as pacote:
        pacote.writestr("leia.txt", "arquivo fictício")
    return saida.getvalue()


def xlsx_com_aba_estragada():
    saida = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(gerar_xlsx(linhas_do_modelo()))) as original,
        zipfile.ZipFile(saida, "w") as copia,
    ):
        for nome in original.namelist():
            dados = original.read(nome)
            if nome.startswith("xl/worksheets/"):
                dados = dados[: len(dados) // 2]
            copia.writestr(nome, dados)
    return saida.getvalue()


@pytest.mark.parametrize(
    "gerar",
    [
        pytest.param(lambda: b"", id="vazio"),
        pytest.param(
            lambda: "Matricula\tNome\n000000000123\tAluno Exemplo\n".encode(), id="texto"
        ),
        pytest.param(
            lambda: b"<html><table><tr><td>Matricula</td></tr></table></html>", id="html"
        ),
        pytest.param(zip_qualquer, id="zip"),
        pytest.param(lambda: bytes.fromhex("d0cf11e0a1b11ae1"), id="so_assinatura_xls"),
        pytest.param(xlsx_com_aba_estragada, id="aba_estragada"),
    ],
)
@pytest.mark.parametrize("extensao", FORMATOS)
def test_ca06_arquivo_que_nao_e_excel_e_recusado(tmp_path, gerar, extensao):
    conferir_recusa_de_arquivo(tmp_path, gerar(), extensao)


@pytest.mark.parametrize("fracao", [0.1, 0.5, 0.9])
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca06_excel_cortado_e_recusado(tmp_path, formato, fracao):
    conteudo = GERADORES[formato](linhas_do_modelo(muitos_alunos(200)))

    conferir_recusa_de_arquivo(
        tmp_path, conteudo[: int(len(conteudo) * fracao)], formato
    )


# CA-07: nem e-mail, nem nome de aluno nas mensagens

NOME_SECRETO = "Zoraide Fictícia Quixabeira"
EMAIL_SECRETO = f"zoraide.ficticia.quixabeira@{DOMINIO}"


def conferir_sigilo(conteudo):
    from cadastros.planilhas import PlanilhaInvalida

    with pytest.raises(PlanilhaInvalida) as captura:
        ler(conteudo)
    erro = captura.value
    tudo = "\n".join([*conferir_mensagens(erro), str(erro), repr(erro), repr(vars(erro))])
    tudo = sem_acento(tudo)
    for parte in ["zoraide", "ficticia", "quixabeira", DOMINIO]:
        assert parte not in tudo, "a mensagem mostra dado do aluno"


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca07_email_nao_aparece_no_resultado(formato):
    planilha = ler(
        GERADORES[formato](
            linhas_do_modelo([("202500000001", "Aluno Exemplo", EMAIL_SECRETO)])
        )
    )

    assert como_tuplas(planilha) == [(2, "202500000001", "Aluno Exemplo")]
    for objeto in [planilha, *planilha.linhas]:
        assert DOMINIO not in repr(objeto)
        assert DOMINIO not in repr(getattr(objeto, "__dict__", ""))


@pytest.mark.parametrize(
    "matricula",
    ["", 202500000001, "2025 00000001", "0" * 31, "202500000099"],
    ids=["vazia", "numerica", "espaco", "longa", "repetida"],
)
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca07_erro_na_linha_nao_mostra_nome_nem_email(formato, matricula):
    conferir_sigilo(
        GERADORES[formato](
            linhas_do_modelo(
                [
                    ("202500000099", NOME_SECRETO, EMAIL_SECRETO),
                    (matricula, NOME_SECRETO, EMAIL_SECRETO),
                ]
            )
        )
    )


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca07_nome_vazio_nao_mostra_o_email(formato):
    conferir_sigilo(
        GERADORES[formato](linhas_do_modelo([("202500000001", "", EMAIL_SECRETO)]))
    )


@pytest.mark.parametrize(
    "trocado",
    [NOME_SECRETO, EMAIL_SECRETO, "Zoraide"],
    ids=["nome", "email", "primeiro_nome_repetido"],
)
@pytest.mark.parametrize("formato", FORMATOS)
def test_ca07_nome_ou_email_na_coluna_da_matricula_nao_vai_para_o_erro(formato, trocado):
    # Colunas trocadas por engano: citar a "matrícula" mostraria o dado do aluno.
    conferir_sigilo(
        GERADORES[formato](
            linhas_do_modelo(
                [(trocado, "202500000001", "-"), (trocado, "202500000002", "-")]
            )
        )
    )


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca07_planilha_sem_cabecalho_nao_mostra_a_primeira_linha(formato):
    conferir_sigilo(
        GERADORES[formato]([["1", "202500000001", NOME_SECRETO, EMAIL_SECRETO]])
    )


# CA-08: limites de tamanho e de linhas


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca08_mil_alunos_sao_aceitos(formato):
    planilha = ler(GERADORES[formato](linhas_do_modelo(muitos_alunos(1000))))

    assert len(planilha.linhas) == 1000
    assert planilha.linhas[-1].linha == 1001


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca08_mil_e_um_alunos_sao_recusados(formato):
    erros_de(GERADORES[formato](linhas_do_modelo(muitos_alunos(1001))))


@pytest.mark.parametrize("formato", FORMATOS)
def test_ca08_linha_vazia_nao_conta_no_limite(formato):
    linhas = linhas_do_modelo(muitos_alunos(1000))
    linhas.insert(500, [])

    assert len(ler(GERADORES[formato](linhas)).linhas) == 1000


def test_ca08_arquivo_de_2_mb_e_aceito():
    assert como_tuplas(ler(xlsx_com_tamanho(2 * 1024 * 1024))) == ESPERADO


def test_ca08_arquivo_acima_de_2_mb_e_recusado():
    erros_de(xlsx_com_tamanho(2 * 1024 * 1024 + 1))


# CA-09: caracteres invisíveis


@pytest.mark.parametrize("coluna", ["matricula", "nome"])
@pytest.mark.parametrize(
    ("formato", "invisivel"),
    [
        pytest.param("xls", "\x00", id="xls-nul"),
        pytest.param("xls", "\x07", id="xls-controle"),
        pytest.param("xls", "\u200b", id="xls-largura-zero"),
        pytest.param("xlsx", "\u200b", id="xlsx-largura-zero"),
        pytest.param("xlsx", "\u202e", id="xlsx-inverte-texto"),
    ],
)
def test_ca09_caractere_invisivel_aponta_a_linha(formato, invisivel, coluna):
    matricula, nome, email = ALUNOS[1]
    if coluna == "matricula":
        matricula = matricula[:4] + invisivel + matricula[4:]
    else:
        nome = nome[:4] + invisivel + nome[4:]
    alunos = [ALUNOS[0], (matricula, nome, email), ALUNOS[2]]

    erros = erros_de(GERADORES[formato](linhas_do_modelo(alunos)))

    assert len(erros) == 1
    assert aponta_linha(erros, 3)
    assert invisivel not in erros[0]
    assert "Exemplo" not in erros[0]


# CA-10: .xlsx montado para enganar


def trocar_na_aba(conteudo, trocar):
    """Devolve o .xlsx com o XML da primeira aba passado por `trocar`."""
    saida = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(conteudo)) as original,
        zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as copia,
    ):
        for parte in original.namelist():
            dados = original.read(parte)
            if parte == "xl/worksheets/sheet1.xml":
                trocado = trocar(dados)
                assert trocado != dados
                dados = trocado
            copia.writestr(parte, dados)
    return saida.getvalue()


def test_ca10_xlsx_pequeno_que_se_expande_demais_e_recusado():
    conteudo = trocar_na_aba(
        gerar_xlsx(linhas_do_modelo()), lambda xml: xml + b" " * (30 * 1024 * 1024)
    )
    assert len(conteudo) < 100 * 1024

    erros_de(conteudo)


def test_ca10_xlsx_com_doctype_e_recusado():
    conteudo = trocar_na_aba(
        gerar_xlsx(linhas_do_modelo()),
        lambda xml: b'<!DOCTYPE a [<!ENTITY b "c">]>' + xml[xml.index(b"<worksheet") :],
    )

    erros_de(conteudo)


def test_ca10_dimensao_falsa_nao_esconde_linhas():
    conteudo = trocar_na_aba(
        gerar_xlsx(linhas_do_modelo()),
        lambda xml: re.sub(rb'<dimension ref="[^"]*"', b'<dimension ref="A1:D2"', xml),
    )

    assert como_tuplas(ler(conteudo)) == ESPERADO


# Isolamento do processo que abre o arquivo


def test_ca11_o_processo_da_leitura_nao_recebe_o_ambiente(tmp_path, monkeypatch):
    """Um arquivo malicioso não pode alcançar a chave secreta nem a senha do banco.

    No lugar do Python entra um programa que anota o ambiente e chama o Python.
    """
    anotado = tmp_path / "ambiente"
    programa = tmp_path / "python"
    programa.write_text(
        f"#!{sys.executable} -I\n"
        "import os, sys\n"
        "ambiente = open('/proc/self/environ', 'rb').read()\n"
        f"open({str(anotado)!r}, 'wb').write(ambiente)\n"
        f"os.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[1:]])\n"
    )
    programa.chmod(0o700)
    monkeypatch.setenv("CHAVE_SECRETA", "chave-ficticia-do-teste")
    monkeypatch.setenv("BANCO_SENHA", "senha-ficticia-do-teste")
    monkeypatch.setattr(sys, "executable", str(programa))

    planilha = ler(gerar_xls(linhas_do_modelo()))

    assert como_tuplas(planilha) == ESPERADO
    ambiente = anotado.read_bytes()
    assert b"CHAVE_SECRETA" not in ambiente
    assert b"ficticia-do-teste" not in ambiente
