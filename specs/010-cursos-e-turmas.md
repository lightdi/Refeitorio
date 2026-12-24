# 010: refeitórios, cursos e turmas

- **Fase:** 1
- **Situação:** Aprovado
- **Depende de:** 008
- **Pode ser paralelo com:** 012

## Objetivo

O perfil Alunos cadastra cursos e turmas, e o superusuário também cadastra refeitórios.

## Contrato

- `/cursos/` mostra os cursos com as turmas e a quantidade de alunos ativos, e leva às telas de incluir e editar de cada um. Perfil Alunos e superusuário.
- `/refeitorios/`: só o superusuário.
- `cadastros.services`: `limpar_nome(texto)` tira espaços das pontas e junta os repetidos no meio; `salvar_refeitorio`, `salvar_curso` e `salvar_turma` criam ou alteram. Erro de regra: `cadastros.excecoes.RegraDeCadastro`, com mensagem para a tela.
- Nome vazio, ou repetido depois da limpeza e sem diferenciar maiúsculas, é recusado com mensagem clara, sem erro 500.
- Nada é apagado, só inativado. Turma com aluno ativo não pode ser inativada, nem curso com turma ativa: a mensagem diz quantos restam.
- Inativo some das listas de escolha das outras telas e continua nesta, marcado.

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
- Alterar: `servidor/cadastros/services.py`, `servidor/cadastros/excecoes.py`, `servidor/config/urls.py`, menu em `servidor/templates/`

## Fora deste spec

- Alunos e importação.

## Dúvidas

Nenhuma.
