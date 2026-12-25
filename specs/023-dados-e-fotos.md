# 023: API que entrega alunos, cardápios e fotos

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** 022
- **Pode ser paralelo com:** 025, 029

## Objetivo

O terminal recebe turmas, alunos ativos, cardápios e fotos.

## Contrato

- `POST /api/v1/sincronizar` passa a devolver `versao_dados` e `dados`. Se a versão enviada for a atual, `dados` é nulo.
- `dados`: `cursos` (`id`, `nome`), `turmas` (`id`, `curso_id`, `nome`, `ordem`), `alunos` (`matricula`, `nome`, `turma_id`) e `cardapios` (`data`, `refeicao`, `foto`, `itens`), de hoje até 14 dias à frente. Só o que está ativo. Aluno ativo em turma ou curso inativo não vai.
- A versão é um resumo do conteúdo: muda quando ele muda, inclusive na virada do dia, e só então.
- `GET /api/v1/fotos/<nome>`: a foto reduzida, com token. O nome é o resumo do conteúdo, então nunca muda de imagem.
- Só saem os campos listados.
- **Pacote sempre coerente:** todo aluno está numa turma do pacote e toda turma num curso dele, mesmo que alguém altere o cadastro na mesma hora. O terminal descarta o que não for.
- `foto` é `<resumo>.jpg` ou nulo, e `itens` é a lista de nomes, na ordem. Item ou foto inativos que estão num cardápio vão junto.
- "Hoje" é o dia em Fortaleza, pelo relógio do servidor. `versao_dados` enviada nula, desconhecida ou de tipo errado recebe o pacote inteiro.
- A versão não depende da ordem em que o banco devolve as linhas. O pacote sai na mesma resposta dos registros, e uma falha ao montá-lo não desfaz os registros já aceitos: a resposta vai com `dados` nulo e a versão que o terminal enviou.
- Foto cujo arquivo sumiu do servidor dá 404.
- A falha ao montar o pacote vai ao log só com o tipo e o lugar do erro. Se a versão enviada for de tipo errado, volta nula.
- Curso ativo sem turma e turma ativa sem aluno também vão.

## Critérios de aceite

- **CA-01:** Dada a versão atual, quando sincronizo, então `dados` vem nulo; depois de mudar um aluno, vem o pacote inteiro.
- **CA-02:** Dado um aluno inativo, ou de turma ou curso inativo, então ele não está no pacote.
- **CA-03:** Dados cardápios de ontem, de hoje, de 14 e de 15 dias à frente, então só vêm o de hoje e o de 14.
- **CA-04:** Dada uma foto que não existe, ou um nome com caminho, então 404; sem token, 401.
- **CA-05:** Dados 1.000 alunos, então o número de consultas não cresce com o de alunos.

## Arquivos

- Criar: testes
- Criar: `servidor/refeicoes/pacote.py`
- Alterar: `servidor/refeicoes/api.py`, `servidor/config/urls.py`, `servidor/cardapios/views.py`

## Fora deste spec

- Cadastro de fotos e de cardápio (029 e 030).

## Dúvidas

Nenhuma.
