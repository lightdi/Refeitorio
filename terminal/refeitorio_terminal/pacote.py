"""O pacote de cursos, turmas, alunos e cardápios que vem do servidor."""

import json
from datetime import date

CHAVE_VERSAO = "versao_dados"


class PacoteInvalido(Exception):
    """A mensagem vai para o log: diz o campo, nunca o valor."""


def eh_texto(valor):
    try:
        # O JSON aceita metade de um caractere, que o SQLite não grava.
        return isinstance(valor, str) and valor.encode() is not None
    except UnicodeEncodeError:
        return False


def _eh_inteiro(valor):
    # `type`, porque True também é int. O SQLite guarda até 64 bits.
    return type(valor) is int and -(2**63) <= valor < 2**63


def _eh_data(valor):
    try:
        return date.fromisoformat(valor).isoformat() == valor
    except (TypeError, ValueError):
        return False


def _eh_foto(valor):
    return valor is None or eh_texto(valor)


def _sao_itens(valor):
    return isinstance(valor, list) and all(map(eh_texto, valor))


CAMPOS = {
    "cursos": {"id": _eh_inteiro, "nome": eh_texto},
    "turmas": {
        "id": _eh_inteiro, "curso_id": _eh_inteiro, "nome": eh_texto, "ordem": _eh_inteiro,
    },
    "alunos": {"matricula": eh_texto, "nome": eh_texto, "turma_id": _eh_inteiro},
    "cardapios": {
        "data": _eh_data, "refeicao": eh_texto, "foto": _eh_foto, "itens": _sao_itens,
    },
}
CHAVES = {
    "cursos": ("id",), "turmas": ("id",), "alunos": ("matricula",),
    "cardapios": ("data", "refeicao"),
}


def conferir(dados):
    """Levanta PacoteInvalido se faltar algo ou se uma parte não combinar com a outra."""
    if not isinstance(dados, dict):
        raise PacoteInvalido("não é um objeto")
    for lista, campos in CAMPOS.items():
        _conferir_lista(lista, dados.get(lista), campos)
    _conferir_ligacao(dados, "turmas", "curso_id", "cursos")
    _conferir_ligacao(dados, "alunos", "turma_id", "turmas")


def _conferir_lista(lista, linhas, campos):
    if not isinstance(linhas, list):
        raise PacoteInvalido(f"falta a lista {lista}")
    chaves = set()
    for linha in linhas:
        if not isinstance(linha, dict):
            raise PacoteInvalido(f"há em {lista} algo que não é um objeto")
        for campo, vale in campos.items():
            if campo not in linha or not vale(linha[campo]):
                raise PacoteInvalido(f"campo {campo} ausente ou errado em {lista}")
        chaves.add(tuple(linha[campo] for campo in CHAVES[lista]))
    if len(chaves) != len(linhas):
        raise PacoteInvalido(f"há repetição em {lista}")


def _conferir_ligacao(dados, lista, campo, alvo):
    if not {linha[campo] for linha in dados[lista]} <= {linha["id"] for linha in dados[alvo]}:
        raise PacoteInvalido(f"há em {lista} um {campo} que não está em {alvo}")


def trocar(conexao, dados, versao):
    """Põe os dados, já conferidos, no lugar dos antigos. Quem chama abre a transação."""
    tem_alunos = conexao.execute("SELECT 1 FROM aluno LIMIT 1").fetchone()
    if tem_alunos and not dados["alunos"]:
        raise PacoteInvalido("veio sem nenhum aluno")
    # Do filho ao pai, por causa das chaves estrangeiras; depois, ao contrário.
    for tabela in ("aluno", "turma", "curso", "cardapio"):
        conexao.execute(f"DELETE FROM {tabela}")
    conexao.executemany("INSERT INTO curso (id, nome) VALUES (:id, :nome)", dados["cursos"])
    conexao.executemany(
        "INSERT INTO turma (id, curso_id, nome, ordem) "
        "VALUES (:id, :curso_id, :nome, :ordem)",
        dados["turmas"],
    )
    conexao.executemany(
        "INSERT INTO aluno (matricula, nome, turma_id) VALUES (:matricula, :nome, :turma_id)",
        dados["alunos"],
    )
    conexao.executemany(
        "INSERT INTO cardapio (data, refeicao, foto, itens) VALUES (?, ?, ?, ?)",
        [
            (c["data"], c["refeicao"], c["foto"], json.dumps(c["itens"], ensure_ascii=False))
            for c in dados["cardapios"]
        ],
    )
    conexao.execute(
        "INSERT INTO configuracao (chave, valor) VALUES (?, ?) "
        "ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
        (CHAVE_VERSAO, versao),
    )
