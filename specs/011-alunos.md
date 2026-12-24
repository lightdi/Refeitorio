# 011: lista e correção de alunos

- **Fase:** 1
- **Situação:** Aprovado
- **Depende de:** 010
- **Pode ser paralelo com:** 012

## Objetivo

O perfil Alunos encontra um aluno, inclui quem chegou no meio do ano e corrige turma, nome e situação sem precisar de planilha.

## Contrato

- `/alunos/`: filtro por curso, turma e situação (padrão: ativos) e busca por nome ou matrícula, com 50 por página. Mostra o total de ativos e de turmas.
- `/alunos/novo/` e `/alunos/<matricula>/`. Perfil Alunos e superusuário.
- `cadastros.services`: `incluir_aluno(matricula, nome, turma)` e `alterar_aluno(aluno, nome, turma, ativo)`. Erro de regra: `RegraDeCadastro`.
- A busca por nome não diferencia maiúsculas nem acentos: "jose" acha "José". Sem extensão nova no banco, o texto é comparado em Python ou por função do próprio PostgreSQL.
- Matrícula: texto sem espaços, até 30 letras ou números. Não muda depois de criada.
- Incluir matrícula que já existe é recusado, e a mensagem leva ao aluno existente, mesmo inativo.
- Só turma ativa pode ser escolhida. Aluno nunca é apagado.

## Critérios de aceite

- **CA-01:** Dado o filtro por turma, então só aparecem os alunos dela, por nome.
- **CA-02:** Dada "Aluna Exemplo Nóbrega", quando busco `nobrega`, então ela aparece; também por parte da matrícula.
- **CA-03:** Dada uma matrícula nova, quando incluo, então o aluno fica ativo na turma, com o nome limpo e os zeros à esquerda mantidos.
- **CA-04:** Dada a matrícula de um inativo, quando incluo, então é recusado, com o caminho para ele.
- **CA-05:** Dado um aluno, quando troco a turma ou inativo, então a mudança fica e ele não é apagado.
- **CA-06:** Dada matrícula vazia, só com espaços ou com espaço no meio, então é recusada.
- **CA-07:** Dado o perfil Cardápio, então recebe 403 em todas as rotas, por `GET` e `POST`.

## Arquivos

- Criar: templates, testes
- Alterar: `servidor/cadastros/services.py`, `servidor/cadastros/views.py`, `servidor/cadastros/urls.py`, `servidor/cadastros/forms.py`, menu em `servidor/templates/`

## Fora deste spec

- Importação.

## Dúvidas

Nenhuma.
