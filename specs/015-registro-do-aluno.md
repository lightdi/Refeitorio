# 015: registrar e desfazer

- **Fase:** 2
- **Situação:** Aprovado
- **Depende de:** 014
- **Pode ser paralelo com:** qualquer spec do servidor (007 a 013)

## Objetivo

O terminal lista a turma, registra e desfaz, gravando no SQLite antes de responder. Atende às regras 1 e 2 do `CLAUDE.md`.

## Contrato

- `refeitorio_terminal.services`, com `agora` recebido por parâmetro, para poder testar:
  - `listar_turmas()`: cursos por `id`, com as turmas por `ordem`. A primeira turma da lista é "a primeira" do CA-09;
  - `listar_alunos(turma_id, agora)`: pendentes primeiro, depois quem registrou, cada grupo em ordem alfabética do português ("Ângela" antes de "Bruno"). Cada um traz `matricula`, `final` (4 últimos dígitos), `nome` e `registrado`;
  - `registrar(matricula, agora)` e `desfazer(matricula, agora)`: atualizam o mesmo registro, mudam `registrado_em` e marcam `enviado` como falso;
  - `cardapio_do_dia(agora)`: `None` se não houver;
  - `ultima_escolha()` e `guardar_escolha(turma_id)`.
  - todas recebem o caminho do banco como primeiro argumento, antes dos citados aqui, como `banco.preparar`.
- Erros de regra usam exceções próprias do pacote, em `refeitorio_terminal/excecoes.py`.
- Rotas em JSON, só locais: `GET /api/turmas`, `GET /api/turmas/<id>/alunos`, `POST /api/registros` com `{"matricula", "vai_comer"}`, `GET /api/cardapio`, `GET` e `PUT /api/escolha`.
- Respostas:

  | Rota | Resposta |
  |---|---|
  | `GET /api/turmas` | `[{"id", "nome", "turmas": [{"id", "nome"}]}]` |
  | `GET /api/turmas/<id>/alunos` | `[{"matricula", "final", "nome", "registrado"}]` |
  | `POST /api/registros` | 200 com `{"matricula", "registrado"}` |
  | `GET /api/cardapio` | `{"itens": [...], "foto": ...}` ou `null` |
  | `GET /api/escolha` | `{"turma_id"}`, nulo se não há turma |
  | `PUT /api/escolha` | recebe e devolve `{"turma_id"}`; 404 se ela não existe |
  | Qualquer erro | `{"erro": "<mensagem>"}` |

- `vai_comer` só aceita booleano de verdade.
- As rotas que gravam só aceitam JSON, o que já impede formulário de outra página.
- O relógio das rotas vem de `refeitorio_terminal.rotas.agora()`, que o teste pode trocar.
- A data do registro é a de `America/Fortaleza`. Refeição sempre `almoco` e tipo sempre `presenca`.
- Registrar duas vezes seguidas não cria outro registro nem dá erro. Desfazer sem ter registrado naquele dia responde 409. Desfazer de novo responde 200 e atualiza o mesmo registro, como ao registrar de novo.
- Matrícula ou turma desconhecida: 404. Corpo inválido: 400. Falha ao gravar: 503, e a tela não pode dizer "Registrado".

## Critérios de aceite

- **CA-01:** Dado um pendente, quando registro, então há um registro com data, hora com fuso, refeição, tipo e turma, e ele aparece no fim da lista.
- **CA-02:** Dado um registrado, quando desfaço, então volta a pendente, no mesmo registro (`id` igual), com `vai_comer` falso.
- **CA-03:** Dado um registro já enviado, quando mudo, então `enviado` volta a falso.
- **CA-04:** Dada a resposta 200 do registro, quando o processo é morto à força logo depois, então o registro está no banco.
- **CA-05:** Dada falha ao gravar, então a resposta é 503 e nada fica pela metade.
- **CA-06:** Dadas 23h30 em Fortaleza, que já é o dia seguinte em UTC, então a data gravada é a de Fortaleza.
- **CA-07:** Dado um registro de ontem, então hoje o aluno está pendente.
- **CA-08:** Dados nomes com acento, então a ordem é a do português.
- **CA-09:** Dada uma escolha guardada, quando o terminal reinicia, então ela volta; se a turma não existe mais, volta a primeira.
- **CA-10:** Dados 35 alunos registrando em sequência, então todos ficam gravados, uma vez cada.

## Arquivos

- Criar: `terminal/refeitorio_terminal/services.py`, `terminal/refeitorio_terminal/excecoes.py`, testes
- Alterar: `terminal/refeitorio_terminal/rotas.py`

## Fora deste spec

- Tela e trava da data ao ligar.

## Dúvidas

Nenhuma.
