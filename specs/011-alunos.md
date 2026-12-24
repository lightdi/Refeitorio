# 011: lista e correção de alunos

- **Fase:** 1
- **Situação:** Aprovado
- **Depende de:** 010
- **Pode ser paralelo com:** 012

## Objetivo

O perfil Alunos encontra um aluno, inclui quem chegou no meio do ano e corrige turma, nome e situação sem precisar de planilha.

## Contrato

- `/alunos/`: filtro por curso, turma e situação (padrão: ativos) e busca por nome ou matrícula, com 50 por página. Mostra o total de alunos ativos e de turmas ativas do campus, sempre o geral, mesmo com filtro. Nomes iguais são ordenados pela matrícula, para a paginação não repetir nem perder aluno.
- `/alunos/novo/` e `/alunos/<matricula>/`. Perfil Alunos e superusuário.
- `cadastros.services`: `incluir_aluno(*, matricula, nome, turma)` e `alterar_aluno(aluno, *, nome, turma, ativo)` devolvem o aluno. Erro de regra: `RegraDeCadastro`.
- Os campos dos formulários têm os nomes dos parâmetros. `ativo` só aparece ao editar, e matrícula enviada ao editar é ignorada. Depois de salvar, volta a `/alunos/`.
- Filtros por endereço: `?curso=<id>&turma=<id>&situacao=ativos|inativos|todos&busca=<texto>&pagina=<n>`. Valor inválido é ignorado, sem erro 500. Turma que não é do curso escolhido também é ignorada: vale o curso. Página fora do intervalo abre a última; texto no lugar do número abre a primeira. A paginação mantém os filtros.
- A busca por nome não diferencia maiúsculas nem acentos: "jose" acha "José". Sem extensão nova no banco, o texto é comparado em Python ou por função do próprio PostgreSQL. `%` e `_` são texto comum.
- Matrícula: texto de até 30 letras ou números, sem acento, com a caixa mantida. Espaços nas pontas são limpos. Precisa ter ao menos um número: assim nunca se confunde com um endereço, como `/alunos/novo/`. Não muda depois de criada.
- Matrícula que só difere em maiúsculas de outra já existente é repetida. Quem garante é o banco, com uma restrição única sem diferenciar maiúsculas.
- Nome e matrícula com caractere invisível ou de controle são recusados, como na planilha (spec 012).
- O endereço aceita qualquer matrícula já existente. A que não existe dá 404.
- Incluir matrícula que já existe é recusado, e a mensagem leva ao aluno existente, mesmo inativo.
- O PostgreSQL do `compose.yaml` não registra no log os valores de um comando recusado (`log_min_error_statement=panic` e `log_error_verbosity=terse`). Sem isso, toda matrícula repetida deixaria nome e matrícula no log.
- O aluno existente é procurado com a mesma regra da restrição do banco, para um caractere parecido não virar erro 500.
- Só turma ativa pode ser escolhida, também para aluno inativo. A exceção é a turma inativa em que ele já está. Aluno nunca é apagado.
- Aluno ativo exige turma ativa, seja incluído, reativado ou movido. O inativo pode ter o nome corrigido mesmo em turma inativa. Incluir, reativar e mover travam a turma, para ela não ser inativada no mesmo instante.
- O menu ganha "Alunos" (perfil Alunos), e `/turmas/...` passa a destacar "Cursos e turmas".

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
- Criar: `servidor/cadastros/migrations/0003_*.py`
- Alterar: `servidor/compose.yaml`, `servidor/cadastros/models.py`, `servidor/cadastros/services.py`, `servidor/cadastros/views.py`, `servidor/cadastros/urls.py`, `servidor/cadastros/forms.py`, `servidor/contas/menu.py`

## Fora deste spec

- Importação.

## Dúvidas

Nenhuma.
