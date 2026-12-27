"""Enche o banco local com dados inventados. Só para desenvolvimento."""

import hashlib
import json
import sys
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import banco, criar_app

# Cursos, turmas e sobrenomes iguais aos do comando do servidor.
TURMAS = {
    "Informática": ["1º ano", "2º ano", "3º ano"],
    "Agropecuária": ["1º A", "1º B", "2º A", "2º B", "3º A", "3º B"],
    "Educação Física": [f"{numero}º período" for numero in range(1, 9)],
}
# Um aluno por sobrenome em cada turma: 35.
SOBRENOMES = """
    Almeida Barbosa Cavalcante Dantas Estrela Ferreira Gomes Henriques Lacerda
    Leite Lima Lopes Macedo Marques Medeiros Moreira Nascimento Nóbrega Oliveira
    Pereira Pinto Queiroga Ramalho Ribeiro Rocha Sales Santos Sarmento Silva
    Soares Sousa Teixeira Vieira Xavier Zacarias
""".split()
# Os originais, que `gerar` copia com o nome que teriam no servidor.
FOTOS = Path(__file__).with_name("static") / "pratos"
# De segunda a sexta, como no protótipo em docs/tela-aluno/.
CARDAPIOS = [
    ("segunda.jpg", ["Salada", "Batata doce", "Carne suína / Frango assado",
                     "Feijão carioca", "Arroz refogado", "Suco"]),
    ("terca.jpg", ["Salada", "Carne moída", "Arroz", "Macarrão", "Feijão macaça",
                   "Fruta"]),
    ("quarta.jpg", ["Salada", "Batata doce", "Frango assado", "Arroz refogado",
                    "Feijão carioca", "Suco"]),
    ("quinta.jpg", ["Salada", "Bife acebolado", "Feijão carioca", "Arroz",
                    "Macarrão", "Fruta / Suco"]),
    ("sexta.jpg", ["Salada", "Frango cozido", "Feijão macaça", "Arroz", "Farofa",
                   "Suco"]),
]


class BancoComAlunoReal(Exception):
    """O banco tem aluno que não é fictício."""


def gerar(caminho, hoje, pasta):
    """Cria só o que falta, numa transação: não altera nem apaga o que já existe.

    As fotos vão para `pasta`, como as que vêm do servidor.
    """
    banco.preparar(caminho)
    with closing(banco.conectar(caminho)) as conexao, conexao:
        # Trava a escrita antes de conferir, para nenhum aluno real entrar no meio.
        conexao.execute("BEGIN IMMEDIATE")
        _recusar_aluno_real(conexao)
        _criar_alunos(conexao, _obter_ou_criar_turmas(conexao))
        _criar_cardapios(conexao, hoje, _guardar_fotos(Path(pasta)))


def _recusar_aluno_real(conexao):
    if conexao.execute(
        "SELECT 1 FROM aluno WHERE matricula NOT GLOB 'FICT*' LIMIT 1"
    ).fetchone():
        raise BancoComAlunoReal(
            "O banco tem aluno com matrícula sem FICT. Nada foi gravado."
        )


def _obter_ou_criar_turmas(conexao):
    """Devolve os ids das turmas, na ordem que define a matrícula dos alunos."""
    ids = []
    for nome_curso, nomes_turmas in TURMAS.items():
        curso_id = _obter_ou_criar(conexao, "curso", {"nome": nome_curso})
        for ordem, nome in enumerate(nomes_turmas, start=1):
            chave = {"curso_id": curso_id, "nome": nome}
            ids.append(_obter_ou_criar(conexao, "turma", chave, {"ordem": ordem}))
    return ids


def _obter_ou_criar(conexao, tabela, chave, outros_campos=None):
    """Mantém o id de quem já existe, porque os registros apontam para ele."""
    filtro = " AND ".join(f"{campo} = :{campo}" for campo in chave)
    linha = conexao.execute(f"SELECT id FROM {tabela} WHERE {filtro}", chave).fetchone()
    if linha:
        return linha[0]
    campos = chave | (outros_campos or {})
    marcas = ", ".join(f":{campo}" for campo in campos)
    return conexao.execute(
        f"INSERT INTO {tabela} ({', '.join(campos)}) VALUES ({marcas})", campos
    ).lastrowid


def _criar_alunos(conexao, turmas):
    conexao.executemany(
        "INSERT INTO aluno (matricula, nome, turma_id) VALUES (?, ?, ?) "
        "ON CONFLICT (matricula) DO NOTHING",
        (
            (
                f"FICT{numero_turma:02}{numero:02}",
                f"{'Aluno' if numero % 2 else 'Aluna'} Exemplo {sobrenome}",
                turma_id,
            )
            for numero_turma, turma_id in enumerate(turmas, start=1)
            for numero, sobrenome in enumerate(SOBRENOMES, start=1)
        ),
    )


def _guardar_fotos(pasta):
    """Devolve os nomes, na ordem dos cardápios. O nome é o resumo do conteúdo."""
    pasta.mkdir(parents=True, exist_ok=True)
    nomes = []
    for original, _ in CARDAPIOS:
        conteudo = (FOTOS / original).read_bytes()
        nome = f"{hashlib.sha256(conteudo).hexdigest()}.jpg"
        if not (pasta / nome).exists():
            (pasta / nome).write_bytes(conteudo)
        nomes.append(nome)
    return nomes


def _criar_cardapios(conexao, hoje, fotos):
    segunda = hoje - timedelta(days=hoje.weekday())
    conexao.executemany(
        "INSERT INTO cardapio (data, refeicao, foto, itens) "
        "VALUES (?, 'almoco', ?, ?) ON CONFLICT (data, refeicao) DO NOTHING",
        (
            (
                (segunda + timedelta(days=dia)).isoformat(),
                foto,
                json.dumps(itens, ensure_ascii=False),
            )
            for dia, (foto, (_, itens)) in enumerate(zip(fotos, CARDAPIOS))
        ),
    )


def principal():
    configuracao = criar_app().config
    caminho, pasta = configuracao["TERMINAL_BANCO"], configuracao["TERMINAL_FOTOS"]
    try:
        gerar(caminho, datetime.now(ZoneInfo("America/Fortaleza")).date(), pasta)
    except BancoComAlunoReal as erro:
        sys.exit(str(erro))
    print(f"Dados fictícios prontos em {caminho}.")


if __name__ == "__main__":
    principal()
