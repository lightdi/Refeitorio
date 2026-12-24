# 005: base do terminal

- **Fase:** 0
- **Situação:** Aprovado
- **Depende de:** 001
- **Pode ser paralelo com:** 002, 003 ou 004

## Objetivo

O terminal sobe direto no Python, sem Docker, com o banco local configurado para aguentar queda de energia.

## Contrato

- `refeitorio_terminal.banco.conectar(caminho)`: devolve uma conexão SQLite com `journal_mode=WAL`, `synchronous=FULL` e `foreign_keys=ON`. Cria o arquivo e a pasta se faltarem.
- `refeitorio_terminal.banco.preparar(caminho)`: cria as tabelas que faltarem. Por enquanto só `configuracao(chave, valor)`. Pode rodar várias vezes sem perder dado.
- `criar_app(configuracao=None)` chama `preparar` no caminho de `TERMINAL_BANCO`. O dicionário `configuracao` vale mais que o ambiente.
- `GET /saude/`: 200 e `{"situacao": "ok"}`, ou 503 e `{"situacao": "erro"}` se o banco falhar.
- `python -m refeitorio_terminal`: sobe com `waitress`, só em `127.0.0.1`, na porta `TERMINAL_PORTA`.

## Critérios de aceite

- **CA-01:** Dado um caminho novo, quando conecto, então o banco usa WAL, `synchronous` 2 (FULL) e chaves estrangeiras ligadas.
- **CA-02:** Dado um valor gravado em `configuracao`, quando rodo `preparar` de novo, então ele continua lá.
- **CA-03:** Dado o banco no ar, quando chamo `/saude/`, então recebo 200 e `ok`; com o banco inacessível, 503.
- **CA-04:** Dado o módulo iniciado, quando chamo por `127.0.0.1`, então responde; pelo endereço de rede da máquina, recusa.
- **CA-05:** Dado um valor confirmado, quando o processo é morto à força (`SIGKILL`), então ele está no banco ao reabrir.

## Arquivos

- Criar: `terminal/refeitorio_terminal/banco.py`, `terminal/refeitorio_terminal/rotas.py`, `terminal/refeitorio_terminal/__main__.py`, `terminal/tests/`
- Alterar: `terminal/refeitorio_terminal/__init__.py`, `CLAUDE.md` (Comandos)

## Fora deste spec

- Tela do aluno, tabelas de alunos e registros, systemd e quiosque.
- Prova de que resiste à tomada: `SIGKILL` não simula queda de energia. Isso só se confirma no TV Box, na fase 3.

## Dúvidas

Nenhuma.
