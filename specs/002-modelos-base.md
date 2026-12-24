# 002: usuário e cadastros básicos

- **Fase:** 0
- **Situação:** Rascunho
- **Depende de:** 001
- **Pode ser paralelo com:** 005

## Objetivo

O banco do servidor guarda usuários, refeitórios, cursos, turmas e alunos com as restrições de `docs/regras-e-dados.md`. Os outros modelos entram na fase que os usa.

## Contrato

- `contas.models.Usuario`: herda de `AbstractUser`, sem campo extra, e é o `AUTH_USER_MODEL`. Precisa existir antes da primeira migração, porque trocar depois é trabalhoso.
- `cadastros.models`:
  - `Refeitorio(nome, ativo=True)`
  - `Curso(nome, ativo=True)`
  - `Turma(curso, nome, ordem=0, ativa=True)`
  - `Aluno(matricula, nome, turma, ativo=True)`, com `matricula` em texto como chave primária.
- Nome repetido é recusado pelo banco, com `IntegrityError`, sem diferenciar maiúsculas: "Informática" e "informática" são o mesmo curso. Em `Turma`, vale dentro do curso.
- Ordem padrão: turma por `ordem` e nome. Aluno, refeitório e curso por nome.
- `cadastros.excecoes.ExclusaoProibida`: erro ao tentar apagar aluno.
- Curso com turma e turma com aluno não podem ser apagados: `ProtectedError`.

## Critérios de aceite

- **CA-01:** Dado o aluno de matrícula `"00123"`, quando leio do banco, então ela continua `"00123"`, em texto.
- **CA-02:** Dada uma matrícula já existente, quando crio outro aluno com ela, então o banco recusa.
- **CA-03:** Dado um aluno, quando crio outro com matrícula vazia, então o banco recusa.
- **CA-04:** Dado um refeitório ou curso, quando crio outro com o mesmo nome mudando só maiúsculas, então o banco recusa.
- **CA-05:** Dada a turma "1º ano" de um curso, quando a repito no mesmo curso, então o banco recusa; em outro curso, aceita.
- **CA-06:** Dado um aluno, quando chamo `aluno.delete()` ou `Aluno.objects.filter(...).delete()`, então ocorre `ExclusaoProibida` e ele continua no banco.
- **CA-07:** Dado um curso com turma, ou uma turma com aluno, quando apago, então ocorre `ProtectedError`.
- **CA-08:** `get_user_model()` devolve `contas.Usuario`.
- **CA-09:** Não há mudança de modelo sem migração (`makemigrations --check`).

## Arquivos

- Criar: `servidor/contas/models.py`, `servidor/cadastros/models.py`, `servidor/cadastros/excecoes.py`, migrações iniciais, `servidor/contas/tests/`, `servidor/cadastros/tests/`
- Alterar: `servidor/config/settings.py` (`AUTH_USER_MODEL`)

## Fora deste spec

- Telas, grupos e permissões (fase 1). Cardápio, terminal e registro (fases 2 e 3).

## Dúvidas

Nenhuma.
