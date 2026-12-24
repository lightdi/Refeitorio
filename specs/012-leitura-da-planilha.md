# 012: leitura da planilha

- **Fase:** 1
- **Situação:** Aprovado
- **Depende de:** fase 0
- **Pode ser paralelo com:** 007, 008, 009, 010 ou 011

## Objetivo

O sistema lê a planilha pelo modelo escolhido e devolve só matrícula e nome, ou diz exatamente o que está errado. Não toca no banco.

## Contrato

- `cadastros.planilhas.MODELOS`: dicionário em ordem, da chave para o modelo, que tem o atributo `nome` para a tela. O primeiro é `google_classroom`, "Relatório de e-mails (Google Classroom)".
- `cadastros.planilhas.ler_planilha(arquivo, modelo)`: recebe um arquivo binário aberto e a chave do modelo. Devolve `PlanilhaLida(linhas, turma)`, em que `linhas` é uma lista de `LinhaAluno(linha, matricula, nome)` e `turma` é `None` neste modelo.
- Chave de modelo desconhecida é erro de programação: `ValueError`.
- Erro: `PlanilhaInvalida`, com `erros`, uma lista de mensagens para a tela. Aponta o número da linha como no Excel e nunca inclui nome de aluno.
- Aceita `.xls` e `.xlsx`, reconhecidos pelo conteúdo, não pela extensão. Lê só a primeira aba, com o cabeçalho na linha 1.
- Acha as colunas pelo cabeçalho, sem depender de posição, acento, maiúsculas ou espaços.
- Linha toda vazia é ignorada. Espaços sobrando são limpos.
- Recusa: arquivo que não é Excel ou está corrompido, mais de 2 MB (2 × 1024 × 1024 bytes), mais de 1.000 linhas, coluna obrigatória faltando ou repetida, nenhuma linha de aluno, matrícula ou nome vazio, matrícula repetida, matrícula com espaço no meio ou com mais de 30 caracteres, matrícula ou nome com caractere invisível ou de controle (o PostgreSQL recusa o NUL, e um invisível criaria outra matrícula), e matrícula em célula numérica, porque pode ter perdido zeros.
- As bibliotecas do Excel abrem o arquivo num processo separado, com limite de 512 MB de memória e 10 segundos. Passou do limite ou o processo morreu: a planilha é recusada, e o servidor segue de pé. No log vai só o tipo da falha, sem conteúdo.
- As outras colunas, como o e-mail, não são guardadas nem devolvidas.

## Critérios de aceite

- **CA-01:** Dado um `.xls` e um `.xlsx` no formato do modelo, então as linhas saem iguais, com a matrícula em texto e os zeros à esquerda.
- **CA-02:** Dadas colunas em outra ordem e cabeçalhos com acento e maiúsculas diferentes, então lê do mesmo jeito.
- **CA-03:** Dada uma coluna obrigatória faltando, então a mensagem diz qual.
- **CA-04:** Dada matrícula vazia, repetida ou numérica, então o erro aponta cada linha.
- **CA-05:** Dados vários erros, então todos aparecem de uma vez.
- **CA-06:** Dado um arquivo de texto com extensão `.xls`, ou um Excel cortado, então é recusado com mensagem clara, sem outro tipo de erro.
- **CA-07:** Dado qualquer resultado ou erro, então o e-mail não aparece nele, nem nome de aluno nas mensagens de erro.
- **CA-08:** Dado um arquivo acima do limite de tamanho ou de linhas, então é recusado.
- **CA-09:** Dado um caractere invisível ou de controle na matrícula ou no nome, então o erro aponta a linha.
- **CA-10:** Dado um `.xlsx` pequeno que se expande demais ou com DOCTYPE, então é recusado; com a dimensão declarada falsa, então nenhuma linha se perde.
- **CA-11:** Dado um `.xls` ou `.xlsx` montado para gastar memória ou tempo, então é recusado dentro do limite, sem crescer o processo principal.

## Arquivos

- Criar: `servidor/cadastros/planilhas.py`, testes, que geram as planilhas fictícias na hora
- Alterar: `servidor/requirements.txt` (`openpyxl` e `xlrd`), `servidor/requirements-dev.txt` (`xlwt`, só para o teste gerar `.xls`)

## Fora deste spec

- Tela, banco e outros modelos.

## Dúvidas

Nenhuma.
