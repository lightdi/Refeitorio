"""Simulador do spec 026: ligadas, relógios errados, toques e quedas ao acaso.

Só o simulador sabe a hora certa. No fim, cada toque de uma ligada em que a hora do
servidor chegou depois dele tem de estar no servidor, no dia e na hora certos.

Não se cobra:
- a ligada em que a internet não veio depois do toque: ninguém sabe a hora certa dele,
  nem a do dia em que ele foi parar;
- a perda aceita no spec: almoço ainda não enviado, coberto noutra ligada por um toque
  feito com o relógio mostrando o dia dele.
Os toques são sempre de dia: ninguém almoça perto da meia-noite.

A suíte usa poucas sementes. Para muitas, ou para repetir uma:
`SIMULADOR_SEMENTES=1500 .venv/bin/pytest tests/test_relogio_simulador.py`, com
`-k semente-123-` no fim.
"""

import os
import random
from datetime import timedelta

import pytest

from apoio_relogio import (  # noqa: F401 (as fixtures são usadas pelo nome)
    HORA,
    MINUTO,
    SEGUNDO,
    UM_DIA,
    Queda,
    ajustador,
    ajustes,
    aparelho,
    conferir_toque,
    configuracao,
    dia,
    servidor,
    ultimos,
    vigiar,
)
from apoio_sincronizar import (  # noqa: F401
    caminho,
    gravar_e_sumir,
    rede,
    registro_do_log,
    responder,
    sudo,
)
from test_registro_do_aluno import ALMEIDA, BARBOSA, CAVALCANTE

SEMENTES = range(int(os.environ.get("SIMULADOR_SEMENTES", "25")))
DE_DIA = range(10, 20)


class Simulador:
    def __init__(self, sorte, aparelho, servidor, ajustador, rodar, vira_a_noite):  # noqa: F811
        self.sorte, self.aparelho, self.servidor = sorte, aparelho, servidor
        self.ajustador, self.rodar = ajustador, rodar
        self.vira_a_noite = vira_a_noite
        self.comprovados = set()
        self.aceitos = set()
        self.mostrados = {}  # toque: o dia que o relógio mostrava
        self.historia = []

    def anotar(self, o_que):
        self.historia.append(
            f"{self.aparelho.verdade:%d/%m %H:%M:%S} mostra "
            f"{self.aparelho.relogio():%d/%m/%Y %H:%M:%S}: {o_que}"
        )

    def sortear_erro(self):
        sorte = self.sorte
        return sorte.choice([
            timedelta(0),
            sorte.randint(-90, 90) * SEGUNDO,
            sorte.randint(-600, 600) * MINUTO,
            sorte.choice([-1, 1]) * UM_DIA,
            sorte.randint(-60, 60) * UM_DIA + sorte.randint(-600, 600) * MINUTO,
            sorte.randint(300, 900) * UM_DIA,
        ])

    def ligar(self):
        aparelho, sorte = self.aparelho, self.sorte
        mostrava = aparelho.relogio()
        parado = sorte.choice([
            sorte.randint(1, 20) * MINUTO, UM_DIA - HORA, UM_DIA, 3 * UM_DIA + HORA,
        ])
        if (aparelho.verdade + parado).hour not in DE_DIA:
            parado = self.ate_amanha()
        aparelho.religar(depois_de=parado)
        # Sem bateria, muitos voltam à hora em que desligaram.
        aparelho.erro = (
            mostrava - aparelho.verdade if sorte.random() < 0.3 else self.sortear_erro()
        )
        self.ajustador.responder(
            self.ajustador.acerta if sorte.random() < 0.7 else "exit 1"
        )
        self.anotar(f"ligou ({aparelho.boot_id[:4]})")

    def tocar(self):
        """O aluno faz o que a tela deixa: ela mostra o dia do relógio."""
        aparelho = self.aparelho
        matricula = self.sorte.choice([ALMEIDA, BARBOSA, CAVALCANTE])
        hoje = dia(aparelho.relogio())
        registrado = any(
            linha["vai_comer"]
            for linha in aparelho.ler()
            if (linha["matricula"], linha["data"]) == (matricula, hoje)
        )
        self._aceitar_perda(matricula, hoje)
        opcoes = [[False], [False, True]] if registrado else [[True]]
        for vai_comer in self.sorte.choice(opcoes):
            aparelho.tocar(matricula, vai_comer)
            self.mostrados[aparelho.toques[-1]] = hoje
            self.anotar(f"{matricula[-1]} {'almoçar' if vai_comer else 'desfazer'}")
            aparelho.passar(self.sorte.randint(2, 40) * SEGUNDO)

    def _aceitar_perda(self, matricula, hoje):
        for toque in ultimos(self.aparelho.toques):
            if (toque.matricula, dia(toque.instante)) == (matricula, hoje) and (
                toque.boot_id != self.aparelho.boot_id and not self.chegou(toque)
            ):
                self.aceitos.add(toque)

    def chegou(self, toque):
        try:
            conferir_toque(self.servidor, toque)
        except AssertionError:
            return False
        return True

    def sincronizar(self):
        sorte, servidor = self.sorte, self.servidor
        servidor.falhas_da_hora = [responder(500, {})] if sorte.random() < 0.2 else []
        servidor.falhas = sorte.choice([[], [], [gravar_e_sumir], [responder(500, {})]])
        corte = sorte.randint(1, 60) if sorte.random() < 0.3 else None
        contagem = 0

        def cortar(sql):
            nonlocal contagem
            contagem += 1
            if contagem == corte:
                raise Queda

        falhou_a_hora = bool(servidor.falhas_da_hora)
        resultado = self.rodar(self.aparelho.configuracao, cortar)
        self.anotar(f"ciclo: {resultado}")
        servidor.falhas = []
        # Com a rotina morta no meio, não dá para saber se a correção já foi feita.
        if resultado is not None and not falhou_a_hora:
            self.comprovar()

    def comprovar(self):
        self.comprovados |= {
            t for t in self.aparelho.toques if t.boot_id == self.aparelho.boot_id
        }

    def andar(self, *passos):
        passo = self.sorte.choice(passos)
        depois = self.aparelho.verdade + passo
        if depois.hour in DE_DIA and dia(depois) == dia(self.aparelho.verdade):
            self.aparelho.passar(passo)
        elif self.vira_a_noite:
            self.aparelho.passar(self.ate_amanha())

    def ate_amanha(self):
        minutos = self.sorte.randint(0, 480)
        amanha = (self.aparelho.verdade + UM_DIA).replace(hour=10, minute=0)
        return amanha + minutos * MINUTO - self.aparelho.verdade

    def viver(self):
        for _ in range(self.sorte.randint(2, 5)):
            self.ligar()
            for _ in range(self.sorte.randint(2, 9)):
                acao = self.sorte.random()
                if acao < 0.55:
                    self.tocar()
                elif acao < 0.8:
                    self.sincronizar()
                elif acao < 0.9:
                    self.aparelho.erro = timedelta(0)
                    self.anotar("o sistema acertou o relógio")
                self.andar(MINUTO, 5 * MINUTO, HORA, 20 * HORA)

    def acabar(self):
        """Por fim, a internet fica."""
        self.servidor.falhas_da_hora = []
        self.ajustador.responder(self.ajustador.acerta)
        assert self.rodar(self.aparelho.configuracao, None) is True
        self.comprovar()

    def conferir(self):
        toques = self.aparelho.toques
        perdidos_de_vista = {
            (t.matricula, self.mostrados[t]) for t in toques if t not in self.comprovados
        }
        for toque in ultimos(toques):
            if (
                toque in self.comprovados and toque not in self.aceitos
                and (toque.matricula, dia(toque.instante)) not in perdidos_de_vista
            ):
                conferir_toque(self.servidor, toque)
        assert self.servidor.recusas == []
        pendentes = self.aparelho.ler() + self.aparelho.ler("registro_incerto")
        assert not [linha for linha in pendentes if not linha["enviado"]]


@pytest.mark.parametrize("vira_a_noite", [False, True], ids=["so-de-dia", "dias-ligado"])
@pytest.mark.parametrize("semente", SEMENTES, ids="semente-{}".format)
def test_todo_registro_comprovado_chega_com_a_hora_certa(
    aparelho, servidor, ajustador, configuracao, vigiar, semente, vira_a_noite
):
    aparelho.configuracao = configuracao
    simulador = Simulador(
        random.Random(semente), aparelho, servidor, ajustador, vigiar, vira_a_noite
    )
    simulador.viver()
    simulador.acabar()
    try:
        simulador.conferir()
    except AssertionError as erro:
        pytest.fail("\n".join([str(erro), *simulador.historia]))
