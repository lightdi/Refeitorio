# 014: tabelas e dados fictícios do terminal

- **Fase:** 2
- **Situação:** Aprovado
- **Depende de:** 005
- **Pode ser paralelo com:** qualquer spec do servidor (007 a 013)

## Objetivo

O SQLite do terminal guarda cursos, turmas, alunos, cardápios e registros, e um comando o enche com dados inventados.

## Contrato

- `banco.preparar` cria também, sem perder dado de quem já tem o banco:
  - `curso(id, nome)`, `turma(id, curso_id, nome, ordem)`, `aluno(matricula, nome, turma_id)`, com matrícula em texto;
  - `cardapio(data, refeicao, foto, itens)`, um por data e refeição, com os itens em ordem;
  - `registro(id, matricula, turma_id, data, refeicao, tipo, vai_comer, registrado_em, enviado)`: `id` é UUID, `registrado_em` tem fuso e aluno + data + refeição + tipo é único.
- `cardapio.itens` é uma lista de textos em JSON. `cardapio.foto` é só o nome do arquivo, ou nulo.
- `registro` não tem chave estrangeira para aluno nem turma: a sincronização troca essas tabelas, e o registro não pode se perder com elas.
- `refeitorio_terminal.ficticios.gerar(caminho, hoje)` e o comando `python -m refeitorio_terminal.ficticios`: as mesmas 17 turmas e 595 alunos do spec 003, com matrícula `FICT`, e o cardápio do almoço da semana de `hoje`, de segunda a sexta, como no protótipo.
- `gerar` prepara o banco antes, então funciona numa instalação nova. A foto de cada dia é o nome da imagem do protótipo (`segunda.jpg` a `sexta.jpg`); o arquivo entra no spec 016. Cardápio de outra semana fica.
- Gerar de novo não muda o `id` de curso nem de turma, porque os registros apontam para eles.
- O comando recusa, sem gravar nada, um banco que tenha aluno com matrícula sem `FICT`. Rodar de novo não duplica e não apaga registro.

## Critérios de aceite

- **CA-01:** Dado um banco do spec 005 com valor em `configuracao`, quando preparo, então as tabelas novas existem e o valor continua lá.
- **CA-02:** Dado um registro, quando insiro outro do mesmo aluno, data, refeição e tipo, então o banco recusa.
- **CA-03:** Dado um registro, quando apago o aluno e a turma dele, então o registro continua inteiro.
- **CA-04:** Dado um banco vazio, quando gero, então há 3 cursos, 17 turmas, 595 alunos e 5 cardápios da semana.
- **CA-05:** Dado que já gerei e há um registro, quando gero de novo, então os totais não mudam e o registro continua lá.
- **CA-06:** Dado um aluno sem `FICT`, quando gero, então falha e nada muda.

## Arquivos

- Criar: `terminal/refeitorio_terminal/ficticios.py`, testes
- Alterar: `terminal/refeitorio_terminal/banco.py`, `CLAUDE.md` (Comandos)

## Fora deste spec

- Sincronização (fase 3).

## Dúvidas

Nenhuma.
