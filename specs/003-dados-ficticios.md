# 003: dados fictícios do servidor

- **Fase:** 0
- **Situação:** Aprovado
- **Depende de:** 002
- **Pode ser paralelo com:** 005

## Objetivo

Um comando enche o banco de desenvolvimento com dados inventados, para ninguém precisar de dado real.

## Contrato

- Comando: `python manage.py gerar_dados_ficticios`.
- Serviço: `cadastros.services.gerar_dados_ficticios()`, que devolve um dicionário com os totais `refeitorios`, `cursos`, `turmas` e `alunos` existentes no fim.
- Cria os refeitórios Sede e São Gonçalo, 3 cursos (Informática, Agropecuária e Educação Física), 17 turmas como no protótipo da tela do aluno e 35 alunos por turma: 595 alunos.
- Todo nome segue "Aluno Exemplo Sobrenome" ou "Aluna Exemplo Sobrenome". Toda matrícula começa com `FICT`, para nunca bater com uma real.
- Com `DEPURAR` desligado, o comando falha com `CommandError` e não grava nada.

## Critérios de aceite

- **CA-01:** Dado um banco vazio, quando rodo, então ficam 2 refeitórios, 3 cursos, 17 turmas e 595 alunos.
- **CA-02:** Dado que já rodei, quando rodo de novo, então os totais e os dados não mudam.
- **CA-03:** Todo aluno criado tem "Exemplo" no nome e matrícula iniciada por `FICT`.
- **CA-04:** Dado `DEPURAR` desligado, quando rodo o comando, então ele falha e o banco continua vazio.
- **CA-05:** Dado um aluno que não é fictício, quando rodo, então ele não é alterado.

## Arquivos

- Criar: `servidor/cadastros/services.py`, `__init__.py` das pastas `management` e `commands`, `servidor/cadastros/management/commands/gerar_dados_ficticios.py`, testes em `servidor/cadastros/tests/`
- Alterar: `CLAUDE.md` (Comandos)

## Fora deste spec

- Dados fictícios do terminal (fase 2, com as tabelas dele), cardápios e registros.

## Dúvidas

Nenhuma.
