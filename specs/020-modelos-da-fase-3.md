# 020: modelos da sincronização e do cardápio

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** 010
- **Pode ser paralelo com:** 024

## Objetivo

Cria no servidor as tabelas de terminais, registros e cardápio, numa migração só por aplicação. Nenhuma tela.

## Contrato

- Aplicação `refeicoes`: `Terminal`, `Registro` e `RegistroIncerto`. Aplicação `cardapios`: `Foto`, `Item`, `Cardapio` e `ItemDoCardapio` (com `ordem`). Campos e restrições de `docs/regras-e-dados.md`.
- `Terminal`: `nome` único sem diferenciar maiúsculas, `refeitorio`, `resumo_do_token` (vazio enquanto não gerado), `ativo`, `ultima_sincronizacao` e `recusados`, com quantos registros foram recusados na última.
- `RegistroIncerto`: os campos do `Registro`, mais `resolvido_em`, `resolvido_por` e `resultado` (`aceito`, `repetido` ou `descartado`).
- `Item` e `Foto` têm `ativo`. `Foto.resumo`, o SHA-256 da imagem gravada, é único e dá nome ao arquivo. `Cardapio.alterado_em` muda a cada gravação, para o 030 avisar quem edita por cima de outra pessoa.
- Num cardápio, não se repete item nem `ordem`. Apagar o cardápio apaga só a lista de itens dele.
- `resolvido_em`, `resolvido_por` e `resultado` são preenchidos juntos ou ficam vazios, conferido no banco.
- Item e foto em uso, refeitório com terminal e usuário que resolveu um incerto não podem ser apagados. A proteção do CA-05 vale também para o `RegistroIncerto`.
- O `id` do `RegistroIncerto` é o UUID que veio do terminal, único.
- `refeicao`, `tipo` e `resultado` são conferidos também no banco. Aluno, turma, refeitório e terminal com registro não podem ser apagados.

## Critérios de aceite

- **CA-01:** Dado um registro, quando gravo outro com o mesmo aluno, data, refeição e tipo, então o banco recusa.
- **CA-02:** Dada uma refeição ou um tipo fora da lista, então o banco recusa, mesmo sem passar pelo formulário.
- **CA-03:** Dados dois itens ou dois terminais que só diferem na caixa, então o banco recusa o segundo.
- **CA-04:** Dado um cardápio, quando repito data e refeição, então o banco recusa; os itens voltam na ordem gravada.
- **CA-05:** Dado um aluno, uma turma, um refeitório ou um terminal com registro, então apagá-lo falha.

## Arquivos

- Criar: `servidor/refeicoes/`, `servidor/cardapios/`, com migrações e testes
- Alterar: `servidor/config/settings.py`

## Fora deste spec

- Telas, API e regra de negócio.

## Dúvidas

Nenhuma.
