"""Corrige os registros pela hora do servidor. Não usa a rede nem o relógio.

`ligou_em` é a hora certa em que o aparelho ligou. Somada aos `segundos_ligado` de um
registro desta ligada, dá a hora certa dele, por mais que o relógio tenha mudado.
"""

from datetime import timedelta

from . import relogio

FOLGA = timedelta(seconds=60)
# Outra ligada pode ter ficado um pouco adiantada, e o servidor aceita isto.
FUTURO_ACEITO = timedelta(minutes=5)
COLUNAS = relogio.COLUNAS_DO_REGISTRO.split(", ")


def corrigir(conexao, boot_id, ligou_em, agora):
    """Corrige os não enviados. Repetir dá no mesmo. `agora` é a hora do servidor.

    Só dentro de uma transação de escrita.
    """
    # Antes dos conflitos: um registro de amanhã não disputa com o de hoje.
    _separar_futuros_de_outra_ligada(conexao, boot_id, agora + FUTURO_ACEITO)
    for registro in _tirar_errados(conexao, boot_id, ligou_em):
        _encaixar(conexao, registro, boot_id, ligou_em)


def _separar_futuros_de_outra_ligada(conexao, boot_id, limite):
    ids = conexao.execute(
        "SELECT id FROM registro WHERE enviado = 0 "
        "AND (boot_id IS NOT ? OR segundos_ligado IS NULL) "
        "AND julianday(registrado_em) > julianday(?)",
        (boot_id, limite.isoformat()),
    ).fetchall()
    relogio.separar(conexao, [id_registro for (id_registro,) in ids])


def _tirar_errados(conexao, boot_id, ligou_em):
    """Os desta ligada com a hora errada ou incerta, já com a hora certa.

    Todos saem antes de algum voltar: o dia certo de um pode ser o errado de outro.
    """
    errados = []
    for tabela in ("registro", "registro_incerto"):
        for registro in _ler(
            conexao, tabela, "enviado = 0 AND boot_id = ? AND segundos_ligado NOT NULL",
            (boot_id,),
        ):
            certa = _hora_certa(registro, ligou_em)
            if abs(certa - relogio.ler_instante(registro["registrado_em"])) > FOLGA:
                _mudar_hora(registro, certa)
            elif tabela == "registro":
                continue
            conexao.execute(f"DELETE FROM {tabela} WHERE id = ?", (registro["id"],))
            errados.append(registro)
    return errados


def _encaixar(conexao, registro, boot_id, ligou_em):
    """Põe em `registro`, onde só cabe um por aluno, dia, refeição e tipo."""
    chave = [registro[nome] for nome in ("data", "refeicao", "tipo", "matricula")]
    for outro in _ler(
        conexao, "registro", "data = ? AND refeicao = ? AND tipo = ? AND matricula = ?",
        chave,
    ):
        desta_ligada = outro["boot_id"] == boot_id and outro["segundos_ligado"] is not None
        hora_do_outro = relogio.ler_instante(outro["registrado_em"])
        if desta_ligada or outro["enviado"]:
            feito_em = _hora_certa(outro, ligou_em) if desta_ligada else hora_do_outro
            if feito_em > _hora_certa(registro, ligou_em):
                return
            # O servidor pode já ter o outro, e só troca por uma hora maior.
            hora = relogio.ler_instante(registro["registrado_em"])
            _mudar_hora(registro, relogio.nao_voltar(hora, hora_do_outro))
        elif hora_do_outro > relogio.ler_instante(registro["registrado_em"]):
            # A hora do outro não é comprovada: a deste registro é.
            relogio.separar(conexao, [outro["id"]])
        conexao.execute("DELETE FROM registro WHERE id = ?", (outro["id"],))
    conexao.execute(
        f"INSERT INTO registro ({relogio.COLUNAS_DO_REGISTRO}) "
        f"VALUES ({', '.join('?' * len(COLUNAS))})",
        [registro[nome] for nome in COLUNAS],
    )


def _hora_certa(registro, ligou_em):
    return ligou_em + timedelta(seconds=registro["segundos_ligado"])


def _mudar_hora(registro, instante):
    instante = instante.astimezone(relogio.FORTALEZA)
    registro["registrado_em"] = instante.isoformat()
    registro["data"] = instante.date().isoformat()


def _ler(conexao, tabela, condicao, valores):
    linhas = conexao.execute(
        f"SELECT {relogio.COLUNAS_DO_REGISTRO} FROM {tabela} WHERE {condicao}", valores
    ).fetchall()
    return [dict(zip(COLUNAS, linha)) for linha in linhas]
