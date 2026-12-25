"""Roteiro do spec 031: o servidor no Compose e dois terminais, com quedas no meio."""

import hashlib
import random
import threading
import time
from http.client import HTTPException

from apoio import PRAZO, SEMENTE, esperar, pedir


def esperar_no_servidor(cena, esperados):
    """Espera chegarem todos e confere que ficaram exatamente esses, sem repetir."""
    matriculas = [matricula for matricula, _ in esperados]
    try:
        esperar(
            lambda: len(cena.servidor.registros(matriculas)) >= len(esperados),
            "todos os registros no servidor",
        )
    finally:
        assert cena.servidor.registros(matriculas) == sorted(esperados)


def test_ca01_registros_feitos_sem_rede_chegam_uma_vez_cada(cena):
    alunos = cena.novos_alunos(35)
    cena.sede.rede.cortar()
    for matricula in alunos:
        cena.sede.registrar(matricula)
    esperar(lambda: cena.sede.rede.recusadas, "tentativa de envio com a rede cortada")
    assert cena.servidor.registros(alunos) == []

    cena.sede.rede.normalizar()

    esperar_no_servidor(cena, cena.sede.esperados(alunos))


def test_ca02_registrado_sobrevive_a_processos_encerrados_a_forca(cena):
    sorteio = random.Random(SEMENTE)
    terminal = cena.sede
    # Rede lenta, para as quedas pegarem também envios no meio.
    terminal.rede.atraso = 0.3
    alunos = cena.novos_alunos(300)
    viram_registrado = []
    acabou = threading.Event()

    def almocar():
        for matricula in alunos:
            while not acabou.is_set():
                try:
                    terminal.registrar(matricula)
                except (OSError, HTTPException):
                    time.sleep(0.05)  # a tela caiu, e o aluno toca de novo
                else:
                    viram_registrado.append(matricula)
                    break
            acabou.wait(0.05)

    fila = threading.Thread(target=almocar, daemon=True)
    fila.start()
    try:
        for _ in range(12):
            time.sleep(sorteio.uniform(0.1, 1.5))
            quem = sorteio.choice([("tela",), ("rotina",), ("tela", "rotina")])
            assert terminal.matar(*quem), "um processo caiu sozinho"
            terminal.ligar()
    finally:
        acabou.set()
        fila.join(PRAZO)

    assert not fila.is_alive()
    assert len(viram_registrado) > 50
    # O último toque pode ter sido gravado sem a resposta chegar: só ele fica de fora.
    esperar_no_servidor(cena, terminal.esperados(viram_registrado))


def test_ca03_cada_registro_fica_no_refeitorio_do_seu_terminal(cena):
    da_sede, de_sao_goncalo = cena.novos_alunos(10), cena.novos_alunos(10)
    for um, outro in zip(da_sede, de_sao_goncalo, strict=True):
        cena.sede.registrar(um)
        cena.sao_goncalo.registrar(outro)

    esperar_no_servidor(
        cena, cena.sede.esperados(da_sede) + cena.sao_goncalo.esperados(de_sao_goncalo)
    )


def test_ca04_aluno_importado_e_cardapio_com_foto_nos_dois_terminais(cena):
    foto = cena.dados["foto"]
    for terminal in cena.terminais:
        assert terminal.alunos() == cena.dados["alunos"]
        assert terminal.ler("/api/cardapio") == {"itens": cena.dados["itens"], "foto": foto}

        def baixar(endereco=f"{terminal.endereco}/fotos/{foto}"):
            try:
                return pedir(endereco)
            except OSError:
                return None  # a foto chega logo depois dos dados

        assert f"{hashlib.sha256(esperar(baixar, 'foto')).hexdigest()}.jpg" == foto


def test_ca05_servidor_reiniciado_durante_o_envio(cena):
    servidor, terminal = cena.servidor, cena.sede

    def preparar_envio():
        """Com a rotina parada, para todos irem no mesmo lote."""
        alunos = cena.novos_alunos(20)
        terminal.matar("rotina")
        for matricula in alunos:
            terminal.registrar(matricula)
        return alunos, threading.Event()

    # Cai antes de gravar: o banco parado prende o envio dentro do servidor.
    antes, chegou = preparar_envio()

    def parar_banco():
        servidor.compose("pause", "banco")
        chegou.set()

    terminal.rede.ao_enviar = parar_banco
    try:
        terminal.ligar()
        assert chegou.wait(PRAZO), "o envio não começou"
        time.sleep(1)  # o pedido entra no servidor
        servidor.matar_web()
    finally:
        servidor.soltar_banco()
    assert servidor.registros(antes) == []
    servidor.subir()
    esperar_no_servidor(cena, terminal.esperados(antes))

    # Cai depois de gravar, e a resposta se perde: o terminal envia tudo de novo.
    depois, caiu = preparar_envio()

    def derrubar():
        servidor.matar_web()
        caiu.set()

    terminal.rede.ao_responder = derrubar
    terminal.ligar()
    assert caiu.wait(PRAZO), "o servidor não respondeu ao envio"
    assert servidor.registros(depois) == terminal.esperados(depois)
    assert terminal.a_enviar() == set(depois)
    servidor.subir()
    esperar(lambda: not terminal.a_enviar(), "novo envio aceito")
    assert servidor.registros(antes + depois) == terminal.esperados(antes + depois)
