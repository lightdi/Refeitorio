"""Apoio dos testes do spec 026: um aparelho com relógio errado e um servidor fiel ao 022.

Nada aqui muda a hora da máquina. O relógio, o tempo ligado e o `boot_id` são trocados
dentro do Python, e o "script" que ajusta é um substituto que só escreve num arquivo.
O código é obrigado a ler o relógio por `datetime.now()` ou `rotas.agora`, e a chamar
`relogio.ler_boot_id` e `relogio.ler_tempo_ligado` pelo módulo.
"""

import importlib
import sys
import uuid
from collections import namedtuple
from datetime import datetime, timedelta
from threading import RLock

import pytest

from apoio_sincronizar import FORTALEZA, ServidorFalso
from test_data_ao_ligar import Substituto
from test_registro_do_aluno import consultar, inserir

ROTA_DA_HORA = "/api/v1/hora"
SEGUNDO, MINUTO = timedelta(seconds=1), timedelta(minutes=1)
HORA, UM_DIA = timedelta(hours=1), timedelta(days=1)
FOLGA = MINUTO
FUTURO = 5 * MINUTO
VERDADE = datetime(2027, 3, 10, 11, 0, tzinfo=FORTALEZA)
COLUNAS = (
    "id", "matricula", "turma_id", "data", "refeicao", "tipo", "vai_comer",
    "registrado_em", "enviado", "boot_id", "segundos_ligado",
)
MODULOS = ("banco", "relogio", "services", "fotos", "pacote", "rede", "rotas", "sincronizar")

Toque = namedtuple("Toque", "matricula instante vai_comer boot_id")


def dia(instante):
    return instante.astimezone(FORTALEZA).date().isoformat()


def ler_instante(texto):
    return datetime.fromisoformat(texto)


# --- Aparelho ------------------------------------------------------------


def criar_datetime(ler_relogio):
    """Um `datetime` igual ao de verdade, menos no `now()`."""

    class Tipo(type):
        def __instancecheck__(cls, valor):
            return isinstance(valor, datetime)

    class DatetimeDoAparelho(datetime, metaclass=Tipo):
        @classmethod
        def now(cls, tz=None):
            instante = ler_relogio()
            if tz is None:
                return instante.astimezone(FORTALEZA).replace(tzinfo=None)
            return instante.astimezone(tz)

    return DatetimeDoAparelho


class Aparelho:
    """Só ele sabe a hora certa (`verdade`). O relógio mostra `verdade + erro`."""

    def __init__(self, caminho, ajustes, verdade=VERDADE, erro=timedelta(0)):
        self.caminho = str(caminho)
        self.ajustes = ajustes  # o script escreve aqui a data que recebeu
        self.verdade = verdade
        self.toques = []
        self._trava = RLock()
        self._lidos = 0
        self.religar(erro)

    def instalar(self, trocar):
        """`trocar` é o `setattr`, ou o do monkeypatch."""
        for nome in MODULOS:
            importlib.import_module(f"refeitorio_terminal.{nome}")
        relogio = sys.modules["refeitorio_terminal.relogio"]
        trocar(relogio, "ler_boot_id", lambda: self.boot_id)
        trocar(relogio, "ler_tempo_ligado", self.tempo_ligado)
        falso = criar_datetime(self.relogio)
        for nome, modulo in list(sys.modules.items()):
            if nome.startswith("refeitorio_terminal") and (
                getattr(modulo, "datetime", None) is datetime
            ):
                trocar(modulo, "datetime", falso)

    # O tempo.

    @property
    def erro(self):
        with self._trava:
            linhas = self.ajustes.read_text().splitlines() if self.ajustes.exists() else []
            for linha in linhas[self._lidos:]:
                nova = datetime.fromisoformat(linha).replace(tzinfo=FORTALEZA)
                self._erro = nova - self.verdade
            self._lidos = len(linhas)
            return self._erro

    @erro.setter
    def erro(self, valor):
        with self._trava:
            assert self.erro is not None  # antes, o que o script já tinha feito
            self._erro = valor

    def relogio(self):
        with self._trava:
            return self.verdade + self.erro

    def tempo_ligado(self):
        return (self.verdade - self.ligou_em).total_seconds()

    def passar(self, tempo):
        with self._trava:
            assert self.erro is not None
            self.verdade += tempo

    def religar(self, erro=timedelta(0), depois_de=timedelta(0)):
        self._erro = timedelta(0)
        self.passar(depois_de)
        self.erro = erro
        self.boot_id = str(uuid.uuid4())
        self.ligou_em = self.verdade - 90 * SEGUNDO

    # As pessoas.

    def confirmar(self):
        """Alguém aperta "Está certo", sem reparar no erro."""
        from refeitorio_terminal import relogio

        relogio.confirmar(self.caminho, self.relogio(), confirmar_parada=True)

    @property
    def confirmado(self):
        from refeitorio_terminal import relogio

        return relogio.esta_confirmado(self.caminho)

    def tocar(self, matricula, vai_comer=True):
        from refeitorio_terminal import services

        mudar = services.registrar if vai_comer else services.desfazer
        with self._trava:
            mudar(self.caminho, matricula, self.relogio)
            self.toques.append(Toque(matricula, self.verdade, vai_comer, self.boot_id))

    # O banco.

    def ler(self, tabela="registro"):
        linhas = consultar(
            self.caminho, f"SELECT {', '.join(COLUNAS)} FROM {tabela} ORDER BY rowid"
        )
        return [dict(zip(COLUNAS, linha)) for linha in linhas]

    def guardar(self, matricula, mostrado, verdade=None, tabela="registro", **outros):
        """Uma linha pronta. Com `verdade`, foi feita nesta ligada, naquela hora."""
        desta = {}
        if verdade:
            segundos = (verdade - self.ligou_em).total_seconds()
            desta = {"boot_id": self.boot_id, "segundos_ligado": segundos}
        linha = {
            "id": str(uuid.uuid4()), "matricula": matricula, "turma_id": 1,
            "data": dia(mostrado), "refeicao": "almoco", "tipo": "presenca",
            "vai_comer": 1, "registrado_em": mostrado.astimezone(FORTALEZA).isoformat(),
            "enviado": 0, "boot_id": "outra-ligada", "segundos_ligado": 600.0,
        } | desta | outros
        inserir(self.caminho, tabela, **linha)
        return linha


# --- Servidor ------------------------------------------------------------


class ServidorFiel(ServidorFalso):
    """Guarda como o spec 022: um por aluno, dia, refeição e tipo, e recusa `id` usado.

    `falhas_da_hora` valem uma vez cada; `hora_sempre`, enquanto estiver ali.
    `no_caminho` roda depois de a hora ser lida e antes de a resposta sair.
    """

    def __init__(self, ler_hora, **opcoes):
        self.ler_hora = ler_hora
        self.falhas_da_hora = []
        self.hora_sempre = None
        self.no_caminho = lambda: None
        self.certos = {}  # chave: registro
        self.incertos = {}  # id: registro
        self.recebidos = []
        self.recusas = []
        super().__init__(**opcoes)

    @property
    def horas_pedidas(self):
        return [p for p in self.pedidos if p["rota"] == ROTA_DA_HORA]

    def _responder(self, pedido, corpo):
        self.agora = self.ler_hora()
        if pedido.path == ROTA_DA_HORA:
            self.no_caminho()
            falha = self.falhas_da_hora.pop(0) if self.falhas_da_hora else self.hora_sempre
            if falha:
                return falha(self, pedido, corpo)
        return super()._responder(pedido, corpo)

    def processar(self, corpo):
        aceitos, recusados = [], []
        with self._trava:
            for registro in corpo["registros"]:
                self.recebidos.append(registro)
                motivo = self._guardar(registro)
                if motivo:
                    recusados.append({"id": registro["id"], "motivo": motivo})
                else:
                    aceitos.append(registro["id"])
        self.recusas += recusados
        return {
            "agora": self.agora.isoformat(), "aceitos": aceitos, "recusados": recusados,
            "versao_dados": None, "dados": None,
        }

    def _guardar(self, novo):
        """Devolve o motivo da recusa, se houver."""
        id_novo, instante = novo["id"], ler_instante(novo["registrado_em"])
        if novo["data"] != dia(instante):
            return "data diferente do dia do registro"
        chave = novo["matricula"], novo["data"], novo["refeicao"], novo["tipo"]
        incerto = novo["data_incerta"] or instante > self.agora + FUTURO
        guardado = self.incertos.get(id_novo)
        if guardado:
            antes = ler_instante(guardado["registrado_em"])
            if instante == antes or (incerto and instante < antes):
                return None
        usado = next((c for c, r in self.certos.items() if r["id"] == id_novo), None)
        if usado and usado != chave:
            return "id ja usado"
        if incerto:
            if not usado or self.certos[usado]["registrado_em"] != novo["registrado_em"]:
                self.incertos[id_novo] = novo
            return None
        self.incertos.pop(id_novo, None)
        atual = self.certos.get(chave)
        if atual is None or instante > ler_instante(atual["registrado_em"]):
            self.certos[chave] = novo
        return None

    def achar(self, matricula, no_dia):
        return self.certos.get((matricula, dia(no_dia), "almoco", "presenca"))


# --- Conferência ---------------------------------------------------------


def conferir_toque(servidor, toque):
    """O servidor tem o toque no dia certo, com a hora certa e só ali."""
    guardado = servidor.achar(toque.matricula, toque.instante)
    assert guardado, f"o registro de {toque.instante} não chegou"
    diferenca = abs(ler_instante(guardado["registrado_em"]) - toque.instante)
    assert diferenca <= FOLGA, f"{toque.instante} chegou como {guardado['registrado_em']}"
    assert guardado["vai_comer"] is toque.vai_comer, f"mudou o registro de {toque.instante}"


def ultimos(toques):
    """O último toque de cada aluno em cada dia de verdade: é o que vale."""
    return list({(t.matricula, dia(t.instante)): t for t in toques}.values())


def conferir_tudo(aparelho, servidor):
    """Cada almoço uma vez, na hora certa, e nada além deles nem com hora errada."""
    esperados = ultimos(aparelho.toques)
    for toque in esperados:
        conferir_toque(servidor, toque)
    assert len(servidor.certos) == len(esperados)
    assert servidor.incertos == {} and servidor.recusas == []
    for recebido in servidor.recebidos:
        instante = ler_instante(recebido["registrado_em"])
        assert any(
            toque.matricula == recebido["matricula"]
            and abs(toque.instante - instante) <= FOLGA
            for toque in aparelho.toques
        ), f"foi enviado com a hora errada: {instante}"
    assert not [r for r in aparelho.ler() if not r["enviado"]]


# --- Fixtures ------------------------------------------------------------


@pytest.fixture
def ajustes(tmp_path):
    return tmp_path / "ajustes.txt"


@pytest.fixture
def ajustador(tmp_path, ajustes):
    """No lugar do script do 018: só anota a data, que o aparelho falso passa a mostrar."""
    substituto = Substituto(tmp_path / "ajustador", "ajustador")
    substituto.acerta = f"echo \"$1\" >> '{ajustes}'"
    substituto.responder(substituto.acerta)
    return substituto


@pytest.fixture
def aparelho(caminho, ajustes, monkeypatch):
    aparelho = Aparelho(caminho, ajustes)
    aparelho.instalar(monkeypatch.setattr)
    return aparelho


@pytest.fixture
def servidor(aparelho):
    servidor = ServidorFiel(lambda: aparelho.verdade)
    yield servidor
    servidor.fechar()
    assert servidor.erros == []


@pytest.fixture
def configuracao(caminho, tmp_path, servidor, ajustador):
    from apoio_sincronizar import TOKEN

    return {
        "TERMINAL_BANCO": str(caminho),
        "TERMINAL_FOTOS": str(tmp_path / "fotos"),
        "TERMINAL_SERVIDOR_URL": servidor.url,
        "TERMINAL_TOKEN": TOKEN,
        "TERMINAL_AJUSTAR_RELOGIO": str(ajustador.caminho),
    }


@pytest.fixture
def cliente(aparelho, configuracao):
    from refeitorio_terminal import criar_app

    return criar_app(configuracao).test_client()


@pytest.fixture
def turma(caminho):
    """Dez alunos inventados."""
    matriculas = [f"FICT08{numero:02}" for numero in range(10)]
    for matricula in matriculas:
        inserir(caminho, "aluno", matricula=matricula, nome="Aluno Exemplo", turma_id=1)
    return matriculas


# --- Energia cortada e toques no meio do ciclo ------------------------------


class Queda(BaseException):
    """A energia caiu. Não é `Exception`: a rotina não pode tratá-la."""


@pytest.fixture
def vigiar(monkeypatch):
    """Chama `antes(sql)` antes de cada conexão (sql None) e de cada comando da rotina.

    Vale só durante o ciclo feito por `rodar`, e não dentro do próprio `antes`.
    """
    import sqlite3

    conectar = sqlite3.connect
    atual = {"antes": None, "dentro": False}

    def avisar(sql):
        if atual["antes"] and not atual["dentro"]:
            atual["dentro"] = True
            try:
                atual["antes"](sql)
            finally:
                atual["dentro"] = False

    class Vigiada(sqlite3.Connection):
        def execute(self, sql, *valores):
            avisar(sql)
            return super().execute(sql, *valores)

        def executemany(self, sql, *valores):
            avisar(sql)
            return super().executemany(sql, *valores)

    def conectar_vigiada(*argumentos, **outros):
        avisar(None)
        return conectar(*argumentos, **{"factory": Vigiada} | outros)

    monkeypatch.setattr(sqlite3, "connect", conectar_vigiada)

    def rodar(configuracao, antes):
        """Devolve o resultado do ciclo, ou None se a energia caiu."""
        from refeitorio_terminal import sincronizar

        atual["antes"] = antes
        try:
            return sincronizar.sincronizar(configuracao)
        except Queda:
            return None
        finally:
            atual["antes"] = None

    return rodar
