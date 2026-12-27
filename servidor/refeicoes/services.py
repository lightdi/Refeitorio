import hashlib
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta

from django.db import IntegrityError, OperationalError, connection, transaction
from django.utils import timezone
from psycopg.errors import DeadlockDetected, UniqueViolation

from cadastros.excecoes import RegraDeCadastro
from cadastros.models import Aluno, Turma
from cadastros.services import gravar, travar
from refeicoes.models import Refeicao, Registro, RegistroIncerto, Terminal, Tipo

BYTES_DO_TOKEN = 32
PRAZO_SEM_CONTATO = timedelta(hours=24)

FOLGA_DO_RELOGIO = timedelta(minutes=5)
TENTATIVAS = 4

MATRICULA_DESCONHECIDA = "matricula desconhecida"
TURMA_DESCONHECIDA = "turma desconhecida"
VALOR_INVALIDO = "valor invalido"
DATA_DIFERENTE = "data diferente do dia do registro"
ID_JA_USADO = "id ja usado"
INCERTO_RESOLVIDO = "registro incerto ja resolvido"


class TokenNovo(str):
    """O token em claro. Não se mostra na página de erro, que exibe as variáveis.

    O `sensitive_variables` do Django não serve: com DEPURAR=1 ele não esconde nada.
    """

    def __repr__(self):
        return "<token escondido>"


def _resumir(token):
    # `surrogatepass`: um cabeçalho malformado não pode dar erro, só não achar ninguém.
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


def terminal_do_token(token):
    """O terminal ativo dono do token, ou None."""
    if not token:
        return None
    return Terminal.objects.filter(ativo=True, resumo_do_token=_resumir(token)).first()


def listar_terminais():
    """Cada terminal traz `situacao`, o texto que aparece na lista."""
    terminais = list(Terminal.objects.select_related("refeitorio"))
    limite = timezone.now() - PRAZO_SEM_CONTATO
    for terminal in terminais:
        terminal.situacao = _situacao(terminal, limite)
    return terminais


def _situacao(terminal, limite):
    if not terminal.ativo:
        return "Inativo"
    if not terminal.resumo_do_token:
        return "Sem token"
    ultima = terminal.ultima_sincronizacao
    if ultima is None or ultima < limite:
        return "Sem contato"
    return "Conectado"


@transaction.atomic
def salvar_terminal(objeto=None, *, nome, refeitorio, ativo):
    # Lidos de novo, com a linha travada: o refeitório pode ter sido inativado, ou o
    # token revogado, há pouco. Sempre o refeitório antes, como a turma e o aluno.
    refeitorio = travar(refeitorio)
    terminal = travar(objeto) if objeto else Terminal()
    # O terminal pode continuar no refeitório inativo em que já está, mas não ir para outro.
    if not refeitorio.ativo and refeitorio.pk != terminal.refeitorio_id:
        raise RegraDeCadastro("O refeitório está inativo. Escolha um refeitório ativo.")
    terminal.refeitorio = refeitorio
    terminal.ativo = ativo
    return gravar(terminal, nome, "Já existe um terminal com esse nome.")


@transaction.atomic
def gerar_token(terminal):
    """Devolve o token, que não fica guardado em lugar nenhum. O anterior deixa de valer."""
    atual = travar(terminal)
    if not atual.ativo:
        raise RegraDeCadastro("Terminal inativo. Ative antes de gerar o token.")
    token = TokenNovo(secrets.token_urlsafe(BYTES_DO_TOKEN))
    atual.resumo_do_token = _resumir(token)
    atual.save(update_fields=["resumo_do_token"])
    return token


def revogar_token(terminal):
    Terminal.objects.filter(pk=terminal.pk).update(resumo_do_token="")


# Recebimento dos registros


class TokenNaoVale(Exception):
    """Ausente, errado, revogado, trocado ou de terminal inativo."""


class RegistroRecusado(Exception):
    """O texto é o motivo devolvido ao terminal."""


def receber_registros(terminal, enviados):
    """Grava o lote e devolve os `id` aceitos e os recusados, com o motivo.

    `enviados` é a lista de dicionários do JSON, ainda sem conferir. Aceito quer dizer
    que está no banco, ou que perdeu para um mais recente que está.

    `terminal` é o que `terminal_do_token` devolveu. Se o token dele deixou de valer
    desde então, levanta `TokenNaoVale` e não grava nada.
    """
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            with transaction.atomic():
                return _receber(terminal, enviados)
        except (IntegrityError, OperationalError) as erro:
            # Outro envio gravou ao mesmo tempo: a nova tentativa já lê o que ele deixou.
            disputa = isinstance(erro.__cause__, (DeadlockDetected, UniqueViolation))
            if not disputa or tentativa == TENTATIVAS:
                raise


def _receber(terminal, enviados):
    # Com a linha travada, os envios do mesmo terminal entram um de cada vez.
    travado = travar(terminal)
    if not travado.ativo or travado.resumo_do_token != terminal.resumo_do_token:
        raise TokenNaoVale
    terminal = travado
    agora = timezone.now()
    aceitos, recusados = [], []

    def recusar(enviado, motivo):
        # Só devolve texto: um número como 1e400 não caberia no JSON da resposta.
        id_enviado = enviado.get("id")
        id_enviado = id_enviado if isinstance(id_enviado, str) else None
        recusados.append({"id": id_enviado, "motivo": str(motivo)})

    matriculas = _matriculas_conhecidas(enviados)
    turmas = set(Turma.objects.values_list("pk", flat=True))
    conferidos = []
    for enviado in enviados:
        try:
            registro = _conferir(enviado, matriculas, turmas, terminal, agora)
            conferidos.append((enviado, registro))
        except RegistroRecusado as motivo:
            recusar(enviado, motivo)

    # Os incertos são lidos primeiro e travados: se outro envio estiver passando um deles
    # para `Registro`, a segunda consulta já o encontra lá.
    ids = [registro.pk for _, registro in conferidos]
    no_banco = RegistroIncerto.objects.select_for_update().order_by("pk").in_bulk(ids)
    usados = Registro.objects.in_bulk(ids)

    incertos = dict(no_banco)  # como a tabela deve ficar, para estes `id`
    certos = {}  # o mais recente de cada chave
    chaves = {}  # a chave de cada `id` neste lote
    for enviado, novo in conferidos:
        chave = _chave(novo)
        try:
            if chaves.setdefault(novo.pk, chave) != chave:
                raise RegistroRecusado(ID_JA_USADO)
            muda = _decidir(novo, incertos.get(novo.pk), usados.get(novo.pk))
        except RegistroRecusado as motivo:
            recusar(enviado, motivo)
            continue
        aceitos.append(enviado["id"])
        if not muda:
            continue
        if isinstance(novo, RegistroIncerto):
            incertos[novo.pk] = novo
        else:
            incertos.pop(novo.pk, None)
            usados[novo.pk] = novo
            if chave not in certos or novo.registrado_em > certos[chave].registrado_em:
                certos[chave] = novo

    _gravar_incertos(no_banco, incertos)
    _gravar_certos(certos)
    terminal.ultima_sincronizacao = agora
    terminal.recusados = len(recusados)
    terminal.save(update_fields=["ultima_sincronizacao", "recusados"])
    return aceitos, recusados


def _chave(registro):
    """A chave única de `Registro`, que também dá a ordem de gravação."""
    return registro.data, registro.refeicao, registro.tipo, registro.aluno_id


def _matriculas_conhecidas(enviados):
    matriculas = {
        enviado["matricula"]
        for enviado in enviados
        if _texto_cabe_no_banco(enviado.get("matricula"))
    }
    return set(Aluno.objects.filter(pk__in=matriculas).values_list("pk", flat=True))


def _texto_cabe_no_banco(valor):
    """O PostgreSQL não aceita o caractere nulo nem Unicode pela metade."""
    if not isinstance(valor, str) or "\x00" in valor:
        return False
    try:
        valor.encode()
    except UnicodeEncodeError:
        return False
    return True


def _conferir(enviado, matriculas, turmas, terminal, agora):
    """O registro enviado, pronto para gravar: `Registro` ou `RegistroIncerto`."""
    try:
        id_lido = uuid.UUID(_exigir(str, enviado["id"]))
        matricula = _exigir(str, enviado["matricula"])
        turma_id = _exigir(int, enviado["turma_id"])
        data = date.fromisoformat(_exigir(str, enviado["data"]))
        refeicao = enviado["refeicao"]
        tipo = enviado["tipo"]
        vai_comer = _exigir(bool, enviado["vai_comer"])
        data_incerta = _exigir(bool, enviado["data_incerta"])
        registrado_em = datetime.fromisoformat(_exigir(str, enviado["registrado_em"]))
        if registrado_em.tzinfo is None:
            raise ValueError
        # Perto do ano 1 ou do 9999, a hora pode não caber em UTC ou em Fortaleza.
        registrado_em = registrado_em.astimezone(UTC)
        dia = timezone.localtime(registrado_em).date()
    except (KeyError, TypeError, ValueError, OverflowError):
        raise RegistroRecusado(VALOR_INVALIDO) from None
    if refeicao not in Refeicao.values or tipo not in Tipo.values:
        raise RegistroRecusado(VALOR_INVALIDO)
    if data.isoformat() != enviado["data"]:  # o Python também lê "20260310"
        raise RegistroRecusado(VALOR_INVALIDO)
    if matricula not in matriculas:
        raise RegistroRecusado(MATRICULA_DESCONHECIDA)
    if turma_id not in turmas:
        raise RegistroRecusado(TURMA_DESCONHECIDA)
    if data != dia:
        raise RegistroRecusado(DATA_DIFERENTE)

    incerto = data_incerta or registrado_em > agora + FOLGA_DO_RELOGIO
    modelo = RegistroIncerto if incerto else Registro
    return modelo(
        id=id_lido,
        aluno_id=matricula,
        turma_id=turma_id,
        refeitorio_id=terminal.refeitorio_id,
        terminal_id=terminal.pk,
        data=data,
        refeicao=refeicao,
        tipo=tipo,
        vai_comer=vai_comer,
        registrado_em=registrado_em,
        recebido_em=agora,
    )


def _exigir(tipo, valor):
    # Sem `isinstance`: para ele, True também é um número.
    if type(valor) is not tipo:
        raise TypeError
    return valor


def _decidir(novo, guardado, usado):
    """Diz se o registro muda alguma coisa. Falso: é aceito e nada muda.

    `guardado` e `usado` são os que já têm o mesmo `id`: o incerto e o certo.
    """
    incerto = isinstance(novo, RegistroIncerto)
    if guardado:
        # A data do incerto está errada: pode mudar. O resto da chave, não.
        if _chave(guardado)[1:] != _chave(novo)[1:]:
            raise RegistroRecusado(ID_JA_USADO)
        if novo.registrado_em == guardado.registrado_em:
            return False
        if incerto and novo.registrado_em < guardado.registrado_em:
            return False
        if guardado.resolvido_em:
            raise RegistroRecusado(INCERTO_RESOLVIDO)
        if incerto:
            return True
    if usado:
        if _chave(usado) != _chave(novo):
            raise RegistroRecusado(ID_JA_USADO)
        if incerto and novo.registrado_em == usado.registrado_em:
            return False
    # Entre os certos, quem compara a hora é o próprio comando de gravação.
    return True


def _gravar_incertos(antes, depois):
    """Leva a tabela de `antes`, que está travado, para `depois`."""
    novos = [depois[pk] for pk in sorted(depois.keys() - antes.keys())]
    mudados = [depois[pk] for pk in antes if pk in depois and depois[pk] is not antes[pk]]
    saem = antes.keys() - depois.keys()
    # Se outro envio criar o mesmo `id` agora, dá erro de disputa e tudo é avaliado de novo.
    RegistroIncerto.objects.bulk_create(novos)
    RegistroIncerto.objects.bulk_update(
        mudados,
        [
            "turma",
            "refeitorio",
            "terminal",
            "data",
            "vai_comer",
            "registrado_em",
            "recebido_em",
        ],
    )
    if saem:
        RegistroIncerto.objects.filter(pk__in=saem).delete()


def _gravar_certos(certos):
    """Insere, ou atualiza se for mais recente que o gravado.

    Em SQL porque o `bulk_create` não troca o `id` nem aceita a condição. Ela fica no
    comando para valer também contra o que outro terminal gravou neste instante.
    """
    if not certos:
        return
    chave = ["data", "refeicao", "tipo", "aluno_id"]
    demais = [
        "id",
        "turma_id",
        "refeitorio_id",
        "terminal_id",
        "vai_comer",
        "registrado_em",
        "recebido_em",
    ]
    colunas = chave + demais
    # Ordem fixa: dois envios com os mesmos alunos esperam um pelo outro, sem impasse.
    em_ordem = [certos[c] for c in sorted(certos)]
    valores = [getattr(registro, coluna) for registro in em_ordem for coluna in colunas]
    linha = f"({', '.join(['%s'] * len(colunas))})"
    tabela = Registro._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {tabela} ({', '.join(colunas)})"
            f" VALUES {', '.join([linha] * len(em_ordem))}"
            f" ON CONFLICT ({', '.join(chave)}) DO UPDATE"
            f" SET {', '.join(f'{coluna} = EXCLUDED.{coluna}' for coluna in demais)}"
            f" WHERE EXCLUDED.registrado_em > {tabela}.registrado_em",
            valores,
        )
