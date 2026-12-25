"""Roda dentro do contêiner `web` recém-criado: enche o banco só com dados inventados.

A última linha da saída é um JSON com o que o roteiro precisa saber.
"""

import io
import json
from datetime import timedelta

from django.utils import timezone
from openpyxl import Workbook
from PIL import Image

from cadastros.models import Aluno
from cadastros.planilhas import ler_planilha
from cadastros.services import (
    calcular_previa, importar, salvar_curso, salvar_refeitorio, salvar_turma,
)
from cardapios.services import incluir_foto, salvar_cardapio, salvar_item
from contas.services import criar_usuario
from refeicoes.services import gerar_token, salvar_terminal

if Aluno.objects.exists():
    raise SystemExit("O banco já tem alunos: este não é o banco do roteiro.")

ALUNOS = {f"FICT{n:04}": f"Aluno Exemplo Número {n:04}" for n in range(1, 501)}
ITENS = ["Arroz Exemplo", "Frango Exemplo"]

tokens = {}
for nome in ("Sede", "São Gonçalo"):
    refeitorio = salvar_refeitorio(nome=nome, ativo=True)
    terminal = salvar_terminal(nome=f"Terminal {nome}", refeitorio=refeitorio, ativo=True)
    tokens[nome] = str(gerar_token(terminal))

curso = salvar_curso(nome="Curso Exemplo", ativo=True)
turma = salvar_turma(curso=curso, nome="1º Ano", ordem=1, ativa=True)
planilha = Workbook()
planilha.active.append(["Matricula", "Nome"])
for linha in ALUNOS.items():
    planilha.active.append(linha)
arquivo = io.BytesIO()
planilha.save(arquivo)
arquivo.seek(0)
modelo = "google_classroom"
lida = ler_planilha(arquivo, modelo)
usuario, _ = criar_usuario("Pessoa Exemplo", "exemplo", [], superusuario=True)
importar(turma, lida, modelo, usuario, calcular_previa(turma, lida).assinatura)

imagem = io.BytesIO()
Image.new("RGB", (640, 480), "orange").save(imagem, "JPEG")
foto, _ = incluir_foto(descricao="Prato exemplo", conteudo=imagem.getvalue())
itens = [salvar_item(nome=nome, principal=False, ativo=True).pk for nome in ITENS]
# Amanhã também, para o caso de o roteiro passar da meia-noite.
for dias in (0, 1):
    dia = timezone.localdate() + timedelta(days=dias)
    salvar_cardapio(dia, "almoco", itens=itens, foto=foto.pk, versao="")

print(json.dumps(
    {"tokens": tokens, "alunos": ALUNOS, "itens": ITENS, "foto": f"{foto.resumo}.jpg"}
))
