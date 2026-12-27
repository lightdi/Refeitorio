"""Almoços gravados com a data errada do terminal: a pessoa informa o dia ou descarta.

São dois passos. Cada passo leva uma prova assinada dos registros que a tela mostrou, e
só eles são resolvidos. A prova não é secreta: não leva nome nem matrícula.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import groupby

from django.core import signing
from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone
from psycopg.errors import DeadlockDetected, UniqueViolation

from cadastros.excecoes import RegraDeCadastro
from cadastros.services import travar
from refeicoes.models import Refeicao, Registro, RegistroIncerto, Resultado, Terminal, Tipo
from refeicoes.services import TENTATIVAS, _chave

# Um para cada passo: a prova da lista não serve para confirmar.
DA_LISTA = "refeicoes.sem_data.lista"
DA_CONFIRMACAO = "refeicoes.sem_data.confirmacao"

UM_MINUTO = timedelta(minutes=1)

PROVA_INVALIDA = "Não deu para conferir o pedido. Escolha de novo na lista."
JA_RESOLVIDO = "Estes registros já foram resolvidos ou mudaram. Nada foi alterado agora."


@dataclass
class Grupo:
    """O que a tela mostra de um grupo. `dia` só existe na confirmação."""

    terminal: str
    refeitorio: str
    data: date
    refeicao: str
    tipo: str
    chegou_de: date
    chegou_ate: date
    almocos: str
    cancelamentos: str
    prova: str
    dia: date | None = None


def ha_pendencia():
    return RegistroIncerto.objects.filter(resolvido_em=None).exists()


def periodo():
    """O primeiro e o último dia que podem ser informados."""
    hoje = timezone.localdate()
    try:
        return hoje.replace(year=hoje.year - 1), hoje
    except ValueError:  # 29 de fevereiro
        return hoje.replace(year=hoje.year - 1, day=28), hoje


def listar_grupos():
    pendentes = _para_a_tela().filter(resolvido_em=None)
    return [
        _grupo(list(registros), DA_LISTA)
        for _, registros in groupby(pendentes, key=_chave_do_grupo)
    ]


def _para_a_tela():
    return (
        RegistroIncerto.objects.select_related("terminal", "refeitorio")
        .defer("aluno")
        .order_by(
            "refeitorio__nome", "data", "refeicao", "tipo", "terminal__nome", "terminal", "pk"
        )
    )


def _chave_do_grupo(registro):
    return (
        registro.refeitorio_id,
        registro.data,
        registro.refeicao,
        registro.tipo,
        registro.terminal_id,
    )


def _grupo(registros, passo, dia=None):
    um = registros[0]
    chegadas = [timezone.localdate(registro.recebido_em) for registro in registros]
    comer = sum(registro.vai_comer for registro in registros)
    prova = {
        "terminal": um.terminal_id,
        "vistos": {registro.pk.hex: _versao(registro) for registro in registros},
        "dia": dia and dia.isoformat(),
    }
    return Grupo(
        terminal=um.terminal.nome,
        refeitorio=um.refeitorio.nome,
        data=um.data,
        refeicao=um.get_refeicao_display(),
        tipo=um.get_tipo_display(),
        chegou_de=min(chegadas),
        chegou_ate=max(chegadas),
        almocos=_contar_almocos(comer, um),
        cancelamentos=_contar(len(registros) - comer, "cancelamento"),
        prova=signing.dumps(prova, salt=passo, compress=True),
        dia=dia,
    )


def _versao(registro):
    """Muda sempre que o terminal muda o registro: ele só aceita uma hora mais recente."""
    return registro.registrado_em.isoformat()


def _contar(quantos, singular, plural=None):
    """Texto vazio se não houver nenhum."""
    if not quantos:
        return ""
    return f"{quantos} {singular if quantos == 1 else plural or singular + 's'}"


def _contar_almocos(quantos, registro):
    refeicao = Refeicao(registro.refeicao).label.lower()
    if registro.tipo == Tipo.INTENCAO:
        return _contar(quantos, f"intenção de {refeicao}", f"intenções de {refeicao}")
    return _contar(quantos, refeicao)


# Primeiro passo


def ler_dia(texto):
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise RegraDeCadastro("Informe o dia em que os almoços aconteceram.") from None


def preparar(prova, dia):
    """O grupo para a pessoa confirmar. `dia` None é para descartar. Não grava nada."""
    vistos = _ler_prova(prova, DA_LISTA)["vistos"]
    registros = _ainda_pendentes(_para_a_tela(), vistos)
    _conferir_dia(dia, registros)
    return _grupo(registros, DA_CONFIRMACAO, dia)


def _ler_prova(prova, passo):
    try:
        return signing.loads(prova, salt=passo)
    except signing.BadSignature:
        raise RegraDeCadastro(PROVA_INVALIDA) from None


def _ainda_pendentes(consulta, vistos):
    """Os vistos que ninguém resolveu e o terminal não mudou."""
    registros = [
        registro
        for registro in consulta.filter(pk__in=vistos, resolvido_em=None)
        if _versao(registro) == vistos[registro.pk.hex]
    ]
    if not registros:
        raise RegraDeCadastro(JA_RESOLVIDO)
    return registros


def _conferir_dia(dia, registros):
    if dia is None:
        return
    primeiro, hoje = periodo()
    if dia > hoje:
        raise RegraDeCadastro("O dia não pode ser depois de hoje.")
    if dia < primeiro:
        raise RegraDeCadastro(f"O dia não pode ser antes de {primeiro:%d/%m/%Y}.")
    # Com hora no futuro, um "Desfazer" de verdade feito antes dela seria ignorado.
    ultima = max(_no_dia(dia, registro) for registro in registros)
    if ultima > timezone.now():
        raise RegraDeCadastro(
            "Ainda não dá para escolher hoje, porque há registro com hora que não chegou."
            f" Tente de novo {_a_partir_de(ultima)} ou confira se o dia é outro."
        )


def _no_dia(dia, registro):
    """A hora que o aparelho mostrava, no dia informado."""
    hora = timezone.localtime(registro.registrado_em).time()
    return datetime.combine(dia, hora, timezone.get_default_timezone())


def _a_partir_de(hora):
    minuto = hora.replace(second=0, microsecond=0)
    if minuto < hora:
        minuto += UM_MINUTO
    if minuto.date() > hora.date():
        return "amanhã"
    return f"a partir das {minuto:%H:%M}"


# Segundo passo


def confirmar(prova, usuario):
    """Resolve o que a confirmação mostrou.

    Devolve a mensagem final e um aviso, vazio se nada do que a pessoa viu ficou de fora.
    """
    conferida = _ler_prova(prova, DA_CONFIRMACAO)
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            with transaction.atomic():
                return _resolver(conferida, usuario)
        except (IntegrityError, OperationalError) as erro:
            # Como no recebimento: a nova tentativa já lê o que o outro deixou.
            disputa = isinstance(erro.__cause__, (DeadlockDetected, UniqueViolation))
            if not disputa or tentativa == TENTATIVAS:
                raise


def _resolver(conferida, usuario):
    # A ordem das travas é a do recebimento: terminal, incertos e registros.
    travar(Terminal(pk=conferida["terminal"]))
    vistos = conferida["vistos"]
    travados = RegistroIncerto.objects.select_for_update().order_by("pk")
    registros = _ainda_pendentes(travados, vistos)
    dia = conferida["dia"] and date.fromisoformat(conferida["dia"])
    _conferir_dia(dia, registros)

    ids = {registro.pk for registro in registros}
    if dia:
        aceitos = _passar_a_contar(registros, dia)
        _marcar(aceitos, Resultado.ACEITO, usuario)
        _marcar(ids - aceitos, Resultado.REPETIDO, usuario)
        mensagem = _mensagem_do_dia(registros, aceitos, dia)
    else:
        _marcar(ids, Resultado.DESCARTADO, usuario)
        mensagem = f"Descartado: {_resumo(registros)}. Nada disso conta em nenhum dia."
    return mensagem, _aviso_dos_que_ficaram(len(vistos) - len(registros))


def _passar_a_contar(registros, dia):
    """Cria os registros do dia e devolve os `id` criados."""
    ids = [registro.pk for registro in registros]
    usados = set(Registro.objects.filter(pk__in=ids).values_list("pk", flat=True))
    novos = {}  # o mais recente de cada aluno
    for registro in registros:
        if registro.pk in usados:
            continue
        novo = _registro_no_dia(registro, dia)
        chave = _chave(novo)
        if chave not in novos or novo.registrado_em > novos[chave].registrado_em:
            novos[chave] = novo
    # Na ordem da chave, como o recebimento. Quem já tem registro no dia fica com ele,
    # mesmo que tenha chegado neste instante: por isso quem decide é o banco.
    Registro.objects.bulk_create([novos[c] for c in sorted(novos)], ignore_conflicts=True)
    criados = Registro.objects.filter(pk__in=[novo.pk for novo in novos.values()], data=dia)
    return set(criados.values_list("pk", flat=True))


def _registro_no_dia(incerto, dia):
    return Registro(
        id=incerto.pk,
        aluno_id=incerto.aluno_id,
        turma_id=incerto.turma_id,
        refeitorio_id=incerto.refeitorio_id,
        terminal_id=incerto.terminal_id,
        data=dia,
        refeicao=incerto.refeicao,
        tipo=incerto.tipo,
        vai_comer=incerto.vai_comer,
        registrado_em=_no_dia(dia, incerto),
        recebido_em=incerto.recebido_em,
    )


def _marcar(ids, resultado, usuario):
    RegistroIncerto.objects.filter(pk__in=ids).update(
        resultado=resultado, resolvido_por=usuario, resolvido_em=timezone.now()
    )


def _resumo(registros):
    comer = sum(registro.vai_comer for registro in registros)
    partes = [
        _contar_almocos(comer, registros[0]),
        _contar(len(registros) - comer, "cancelamento"),
    ]
    return " e ".join(parte for parte in partes if parte)


def _mensagem_do_dia(registros, aceitos, dia):
    contam = [registro for registro in registros if registro.pk in aceitos]
    repetidos = len(registros) - len(contam)
    frases = []
    if contam:
        frases.append(f"Passou a contar em {dia:%d/%m/%Y}: {_resumo(contam)}.")
    if repetidos:
        frases.append(
            f"{_contar(repetidos, 'repetido')} não"
            f" {'entrou' if repetidos == 1 else 'entraram'}: o aluno já tinha registro."
        )
    return " ".join(frases)


def _aviso_dos_que_ficaram(quantos):
    if not quantos:
        return ""
    ficaram = "ficou" if quantos == 1 else "ficaram"
    return (
        f"{_contar(quantos, 'registro')} da tela {ficaram} de fora: outra pessoa resolveu"
        " ou o terminal mudou enquanto você confirmava."
    )
