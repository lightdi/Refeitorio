# 017: banco corrompido ao ligar

- **Fase:** 2
- **Situação:** Aprovado
- **Depende de:** 014
- **Pode ser paralelo com:** qualquer spec do servidor (007 a 013)

## Objetivo

Se o SQLite estiver estragado, o terminal sobe assim mesmo, com um banco novo, e guarda o estragado para tentar recuperar depois.

## Contrato

- `banco.abrir_ou_recuperar(caminho)`, chamado por `criar_app` no lugar de `preparar`: confere o banco com `PRAGMA quick_check`. Se estiver corrompido, renomeia o arquivo e os auxiliares `-wal` e `-shm` com data e hora e prepara um novo.
- Só vale para corrupção. Disco cheio, falta de permissão ou banco em uso não renomeiam nada: o erro aparece e o serviço tenta de novo.
- O arquivo guardado fica na mesma pasta, com o nome `<nome do banco>.corrompido-AAAAMMDD-HHMMSS`, no fuso `America/Fortaleza`. Os auxiliares têm `-wal` e `-shm` no fim desse nome. Se o nome já existir, acrescenta um número: nunca sobrescreve.
- Arquivo de 0 byte conta como banco novo, não como corrompido.
- Fica no log, por `logging` em nível de erro, com o nome do arquivo guardado e sem dado de aluno.
- Nenhum arquivo guardado é apagado sozinho.

## Critérios de aceite

- **CA-01:** Dado um banco bom, quando ligo, então ele continua o mesmo, com os dados.
- **CA-02:** Dado um arquivo que não é banco, quando ligo, então o terminal sobe com um banco novo e o arquivo antigo está guardado, com o conteúdo igual.
- **CA-03:** Dado um banco com páginas estragadas no meio, então acontece o mesmo.
- **CA-04:** Dado um banco em uso por outro processo ou uma pasta sem permissão, então nada é renomeado.
- **CA-05:** Dado um banco com registro no `-wal` ainda não juntado, quando ligo, então o registro está lá.

## Arquivos

- Criar: testes
- Alterar: `terminal/refeitorio_terminal/banco.py`, `terminal/refeitorio_terminal/__init__.py`

## Fora deste spec

- Baixar os dados do servidor de novo (fase 3). Recuperar registros do arquivo guardado.

## Dúvidas

Nenhuma.
