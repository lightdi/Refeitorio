"""Spec 030: duas pessoas ao mesmo tempo, com transação de verdade. Dados fictícios.

Nos primeiros testes, a ordem é controlada pelas travas do PostgreSQL. Nos últimos,
as duas saem juntas, e o resultado tem de estar certo com qualquer ordem.
"""

import threading
import time

import pytest
from apoio_cardapio import (
    QUARTA,
    QUINTA,
    SEGUNDA,
    SEMANA,
    TERCA,
    Pagina,
    cliente,
    confere_volta,
    copiar,
    criar_cardapio,
    criar_foto,
    criar_itens,
    editar,
    excluir,
    gravado,
    hoje_e_quarta,  # noqa: F401
    relogio,  # noqa: F401
    salvar,
)
from django.db import connection, transaction

from cardapios.models import Cardapio, Item, ItemDoCardapio

pytestmark = pytest.mark.django_db(transaction=True)

PRAZO = 10  # segundos


@pytest.fixture
def pessoa():
    # Superusuário: estes testes esvaziam o banco, e os grupos vêm da migração.
    return cliente(superusuario=True)


class Pedido:
    """Faz o pedido em outra conexão e guarda a resposta ou o erro."""

    def __init__(self, acao):
        self.acao = acao
        self.resposta = self.erro = None
        self.linha = threading.Thread(target=self._rodar, daemon=True)

    def _rodar(self):
        try:
            self.resposta = self.acao()
        except Exception as erro:  # noqa: BLE001 - conferido em `terminar`
            self.erro = erro
        finally:
            connection.close()

    def esperar_trava(self):
        """Volta quando ele terminar ou estiver parado numa trava desta conexão."""
        self.linha.start()
        limite = time.monotonic() + PRAZO
        with connection.cursor() as cursor:
            while self.linha.is_alive():
                cursor.execute(
                    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted"
                    " AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
                )
                if cursor.fetchone()[0]:
                    return
                assert time.monotonic() < limite, "não terminou nem ficou esperando"
                time.sleep(0.01)

    def terminar(self):
        self.linha.join(timeout=PRAZO)
        assert not self.linha.is_alive()
        assert self.erro is None, repr(self.erro)
        return self.resposta


def enquanto(mudar, acao):
    """Pede `acao` com `mudar` já gravado, mas ainda não confirmado."""
    pedido = Pedido(acao)
    with transaction.atomic():
        mudar()
        pedido.esperar_trava()
    return pedido.terminar()


def ao_mesmo_tempo(*acoes):
    largada = threading.Barrier(len(acoes))

    def com_largada(acao):
        def rodar():
            largada.wait(PRAZO)
            return acao()

        return rodar

    pedidos = [Pedido(com_largada(acao)) for acao in acoes]
    for pedido in pedidos:
        pedido.linha.start()
    return [pedido.terminar() for pedido in pedidos]


def versao_de(navegador, dia):
    return editar(navegador, dia).edicao(dia).versao


def trocar_por(nome):
    """Outra pessoa troca os itens da quinta."""
    cardapio = Cardapio.objects.select_for_update().get(data=QUINTA)
    cardapio.itens.all().delete()
    cardapio.itens.create(item=Item.objects.get(nome=nome), ordem=1)
    cardapio.save()


def confere_aviso(resposta):
    pagina = Pagina(resposta)
    assert any("outra pessoa" in aviso.lower() for aviso in pagina.avisos)
    return pagina


def test_ca04_salvar_enquanto_a_outra_cria_o_mesmo_dia(pessoa):
    (suco,) = criar_itens("Suco")
    versao = versao_de(pessoa, QUINTA)

    resposta = enquanto(
        lambda: criar_cardapio(QUINTA, "Bife"),
        lambda: salvar(pessoa, QUINTA, [suco], versao=versao),
    )

    assert gravado(QUINTA) == (["Bife"], None)
    pagina = confere_aviso(resposta)
    assert "Bife" in pagina.dias[QUINTA].texto
    assert pagina.edicao(QUINTA).itens == [suco.pk]


def test_ca04_salvar_enquanto_a_outra_altera(pessoa):
    criar_cardapio(QUINTA, "Feijão")
    _, suco = criar_itens("Bife", "Suco")
    versao = versao_de(pessoa, QUINTA)

    resposta = enquanto(
        lambda: trocar_por("Bife"),
        lambda: salvar(pessoa, QUINTA, [suco], versao=versao),
    )

    assert gravado(QUINTA) == (["Bife"], None)
    pagina = confere_aviso(resposta)
    assert "Bife" in pagina.dias[QUINTA].texto
    assert pagina.edicao(QUINTA).itens == [suco.pk]


def test_ca04_salvar_enquanto_a_outra_exclui(pessoa):
    criar_cardapio(QUINTA, "Feijão")
    (suco,) = criar_itens("Suco")
    versao = versao_de(pessoa, QUINTA)

    resposta = enquanto(
        lambda: Cardapio.objects.get(data=QUINTA).delete(),
        lambda: salvar(pessoa, QUINTA, [suco], versao=versao),
    )

    assert gravado(QUINTA) is None
    assert confere_aviso(resposta).edicao(QUINTA).itens == [suco.pk]


def test_ca04_excluir_enquanto_a_outra_altera(pessoa):
    criar_cardapio(QUINTA, "Feijão")
    criar_itens("Bife")
    versao = versao_de(pessoa, QUINTA)

    resposta = enquanto(
        lambda: trocar_por("Bife"), lambda: excluir(pessoa, QUINTA, versao=versao)
    )

    assert gravado(QUINTA) == (["Bife"], None)
    if resposta.status_code == 302:
        resposta = pessoa.get(resposta["Location"])
    confere_aviso(resposta)


def test_ca02_copiar_enquanto_a_outra_monta_um_dos_dias(pessoa):
    for dia in (SEGUNDA, TERCA, QUARTA):
        criar_cardapio(dia, f"Suco de {dia}", "Arroz")

    resposta = enquanto(
        lambda: criar_cardapio(TERCA + SEMANA, "Bife"),
        lambda: copiar(pessoa, SEGUNDA),
    )

    confere_volta(resposta)
    assert gravado(TERCA + SEMANA) == (["Bife"], None)
    for dia in (SEGUNDA, QUARTA):
        assert gravado(dia + SEMANA) == ([f"Suco de {dia}", "Arroz"], None)


def test_ca02_dia_alterado_no_meio_da_copia_nao_sai_misturado(pessoa):
    """A outra salva depois de a cópia ler o cardápio e antes de ela ler os itens.

    Sem a trava na origem, a cópia sairia com a foto antiga e os itens novos.
    """
    outra = cliente(superusuario=True, login="outra.pessoa")
    antiga, nova = criar_foto("Foto antiga"), criar_foto("Foto nova")
    criar_cardapio(QUINTA, "Feijão", "Arroz", foto=antiga)
    (bife,) = criar_itens("Bife")
    versao = versao_de(outra, QUINTA)
    pedido = Pedido(lambda: salvar(outra, QUINTA, [bife], nova, versao=versao))

    def no_meio(executar, sql, *outros):
        if pedido.linha.ident is None and f'FROM "{ItemDoCardapio._meta.db_table}"' in sql:
            pedido.esperar_trava()
        return executar(sql, *outros)

    with connection.execute_wrapper(no_meio):
        confere_volta(copiar(pessoa, SEGUNDA))
    assert pedido.linha.ident is not None, "a cópia não leu os itens"
    confere_volta(pedido.terminar())

    assert gravado(QUINTA) == (["Bife"], "Foto nova")
    assert gravado(QUINTA + SEMANA) in [
        (["Feijão", "Arroz"], "Foto antiga"),
        (["Bife"], "Foto nova"),
    ]


@pytest.mark.parametrize("com_cardapio", [True, False], ids=["existente", "novo"])
def test_ca04_duas_salvando_juntas_so_uma_grava(pessoa, com_cardapio):
    outra = cliente(superusuario=True, login="outra.pessoa")
    if com_cardapio:
        criar_cardapio(QUINTA, "Feijão")
    bife, suco, arroz = criar_itens("Bife", "Suco", "Arroz")
    versao = versao_de(pessoa, QUINTA)

    respostas = ao_mesmo_tempo(
        lambda: salvar(pessoa, QUINTA, [bife, arroz], versao=versao),
        lambda: salvar(outra, QUINTA, [suco, arroz], versao=versao),
    )

    assert sorted(r.status_code for r in respostas) == [200, 302]
    primeira = "Bife" if respostas[0].status_code == 302 else "Suco"
    assert gravado(QUINTA) == ([primeira, "Arroz"], None)
    confere_aviso(next(r for r in respostas if r.status_code == 200))


def test_ca02_duas_copiando_juntas_nao_duplicam_nem_dao_erro(pessoa):
    outra = cliente(superusuario=True, login="outra.pessoa")
    dias = [SEGUNDA, TERCA, QUARTA, QUINTA]
    for dia in dias:
        criar_cardapio(dia, f"Suco de {dia}", "Arroz")

    for resposta in ao_mesmo_tempo(
        lambda: copiar(pessoa, SEGUNDA), lambda: copiar(outra, SEGUNDA)
    ):
        confere_volta(resposta)

    assert Cardapio.objects.count() == 8
    for dia in dias:
        assert gravado(dia + SEMANA) == ([f"Suco de {dia}", "Arroz"], None)


def test_ca02_copiar_e_salvar_juntos_nao_misturam_os_itens(pessoa):
    outra = cliente(superusuario=True, login="outra.pessoa")
    criar_cardapio(QUINTA, "Feijão", "Arroz")
    bife, suco = criar_itens("Bife", "Suco")

    copia, gravacao = ao_mesmo_tempo(
        lambda: copiar(pessoa, SEGUNDA),
        lambda: salvar(outra, QUINTA + SEMANA, [bife, suco], versao=""),
    )

    confere_volta(copia)
    if gravacao.status_code == 302:
        assert gravado(QUINTA + SEMANA) == (["Bife", "Suco"], None)
    else:
        confere_aviso(gravacao)
        assert gravado(QUINTA + SEMANA) == (["Feijão", "Arroz"], None)
