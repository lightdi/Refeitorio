# 027: terminal: tela atualizada e fotos

- **Fase:** 3
- **Situação:** Rascunho
- **Depende de:** 025
- **Pode ser paralelo com:** 026, 028, 030

## Objetivo

A tela do aluno mostra os dados novos sem ninguém reabrir, e as fotos vindas do servidor.

## Contrato

- `GET /` passa a dizer a versão dos dados no cabeçalho `X-Dados`, no mesmo pedido que já confere o dia. Se mudou, a tela recarrega turmas, lista e cardápio.
- Nunca recarrega com uma confirmação aberta nem durante o aviso "Registrado". Mantém curso, turma e posição da lista, se a turma ainda existir.
- `GET /fotos/<nome>` serve só arquivos de `TERMINAL_FOTOS`. Foto que falta não impede de ver os itens.
- Terminal sem nenhum aluno mostra "Aguardando os dados do servidor".

## Critérios de aceite

- **CA-01:** Dado um aluno novo sincronizado, então aparece em até 1 minuto, sem reabrir a tela.
- **CA-02:** Dada a confirmação aberta, quando chegam dados novos, então ela não fecha nem troca de aluno.
- **CA-03:** Dada a turma escolhida que deixou de existir, então a tela vai para a primeira.
- **CA-04:** Dado um nome de foto com caminho, então 404.
- **CA-05:** (conferido à mão) A foto e os itens aparecem como em `docs/tela-aluno/`.

## Arquivos

- Criar: testes
- Alterar: `terminal/refeitorio_terminal/rotas.py`, `static/tela.js`, `templates/tela.html`

## Fora deste spec

- Cardápio de café e janta.

## Dúvidas

Nenhuma.
