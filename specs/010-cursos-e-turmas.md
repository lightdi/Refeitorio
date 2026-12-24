# 010: refeitórios, cursos e turmas

- **Fase:** 1
- **Situação:** Aprovado
- **Depende de:** 008
- **Pode ser paralelo com:** 012

## Objetivo

O perfil Alunos cadastra cursos e turmas, e o superusuário também cadastra refeitórios.

## Contrato

- `/cursos/` mostra os cursos com as turmas e a quantidade de alunos ativos, por turma e por curso, e leva às telas de incluir e editar de cada um. Perfil Alunos e superusuário.
- `/refeitorios/`: só o superusuário.
- `cadastros.services`: `limpar_nome(texto)` tira espaços das pontas e junta os repetidos no meio; `salvar_refeitorio`, `salvar_curso` e `salvar_turma` criam ou alteram. Erro de regra: `cadastros.excecoes.RegraDeCadastro`, com mensagem para a tela.
- Nome vazio, ou repetido depois da limpeza e sem diferenciar maiúsculas, é recusado com mensagem clara, sem erro 500.
- Se duas pessoas trocam nomes entre si ao mesmo tempo (A vira B e B vira A), o PostgreSQL detecta o impasse e derruba uma das gravações. Ela é recusada com a mesma mensagem de nome repetido, sem erro 500.
- Nada é apagado, só inativado. Turma com aluno ativo não pode ser inativada, nem curso com turma ativa: a mensagem diz quantos restam.
- Inativo some das listas de escolha das outras telas e continua nesta, marcado.
- Endereços: `/cursos/`, `/cursos/novo/`, `/cursos/<id>/`, `/turmas/nova/` (aceita `?curso=<id>`), `/turmas/<id>/`, `/refeitorios/`, `/refeitorios/novo/` e `/refeitorios/<id>/`. Id inexistente dá 404.
- Os campos dos formulários têm os nomes dos campos do modelo. Depois de salvar, volta à lista: `/cursos/` para curso e turma, `/refeitorios/` para refeitório. Erro de regra volta 200, com a mensagem e o que a pessoa digitou.
- `salvar_x(objeto=None, *, <campos do modelo>)` devolve o objeto gravado; sem objeto, cria. Inativar é salvar com o campo de situação do modelo (`ativo` ou `ativa`).
- Turma ativa só existe em curso ativo: vale para turma nova, reativada ou movida de curso. A inativa pode ficar em curso inativo. Nome maior que o campo é recusado, como os outros erros de regra.
- O menu ganha "Cursos e turmas" (perfil Alunos) e "Refeitórios" (só o superusuário).

## Critérios de aceite

- **CA-01:** Dado `"  Informática   Integrado "`, quando salvo, então fica `"Informática Integrado"`.
- **CA-02:** Dado um curso "Informática", quando crio `"informática "`, então vejo que já existe e nada é gravado.
- **CA-03:** Dada a mesma turma em outro curso, então é aceita.
- **CA-04:** Dada uma turma com aluno ativo, quando inativo, então é recusado, com a quantidade; sem aluno ativo, aceita.
- **CA-05:** Dado um curso com turma ativa, quando inativo, então é recusado.
- **CA-06:** Dado o perfil Cardápio, então recebe 403 em `/cursos/` e `/refeitorios/`; o perfil Alunos, só em `/refeitorios/`. Vale para `GET` e `POST`.
- **CA-07:** Dadas as turmas de um curso, então aparecem pela ordem definida.

## Arquivos

- Criar: `servidor/cadastros/views.py`, `servidor/cadastros/urls.py`, `servidor/cadastros/forms.py`, templates, testes
- Alterar: `servidor/cadastros/services.py`, `servidor/cadastros/excecoes.py`, `servidor/config/urls.py`, `servidor/contas/menu.py`

## Fora deste spec

- Alunos e importação.

## Dúvidas

Nenhuma.
