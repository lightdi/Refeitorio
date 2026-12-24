# 013: prévia e confirmação da importação

- **Fase:** 1
- **Situação:** Aprovado
- **Depende de:** 011 e 012
- **Pode ser paralelo com:** nenhum

## Objetivo

A pessoa escolhe modelo, curso, turma e arquivo, vê o que vai mudar e só então confirma. Atende aos critérios de pronto 5, 6 e 7.

## Contrato

- `/alunos/importar/` (escolha e envio) e `/alunos/importar/previa/` (`GET` mostra, `POST` confirma ou cancela). Perfil Alunos e superusuário.
- `cadastros.services.calcular_previa(turma, planilha)`: não grava nada. Cada aluno fica em uma categoria só, nesta prioridade: `novos`, `de_outra_turma`, `reativados`, `atualizados` (só o nome), `sem_mudanca`. À parte, `inativados`: ativos nesta turma que não vieram. Traz também `alerta_inativos` e `assinatura`, um resumo do que vai mudar.
- `alerta_inativos`: verdadeiro quando os inativados passam de 30% dos ativos atuais da turma. Exatamente 30% não alerta.
- `cadastros.services.importar(turma, planilha, modelo, usuario, assinatura, confirmou_inativos=False)`: recalcula e grava numa transação só, com a turma travada. Se a assinatura mudou desde a prévia, nada é gravado e a prévia nova aparece. Com alerta e sem a segunda confirmação, é recusado.
- Matrícula só com letras é recusada, como no spec 011. Duas que só diferem em maiúsculas são a mesma: repetida dentro da planilha, é recusada; igual a uma do banco, é o mesmo aluno, e a matrícula gravada não muda.
- `totais` só guarda números. Incluir e reativar aluno travam a turma, como no spec 011.
- Grava `Importacao` com os totais. Importar de novo a mesma planilha não muda nenhum aluno.
- Se o modelo trouxer a turma e ela for diferente da escolhida, recusa tudo.
- O arquivo não é gravado em disco. Entre a prévia e a confirmação, só matrícula e nome ficam na sessão, no banco, por até 30 minutos, e saem ao confirmar ou cancelar.
- A tela orienta a importar do último ano para o primeiro na virada do ano.

## Critérios de aceite

- **CA-01:** Dada uma turma vazia, quando importo, então todos ficam ativos nela e há uma `Importacao` com os totais.
- **CA-02:** Dada a mesma planilha pela segunda vez, então nenhum aluno muda.
- **CA-03:** Dado um aluno de outra turma, um inativo e um com nome diferente, então a prévia os separa e a gravação reflete cada um.
- **CA-04:** Dado um aluno da turma fora da planilha, então fica inativo e continua no banco.
- **CA-05:** Dados 3 de 10 inativados, então não há alerta; com 4 de 10, há, e sem a segunda confirmação nada é gravado.
- **CA-06:** Dado um erro no meio da gravação, então nada muda.
- **CA-07:** Dado que o banco mudou entre a prévia e a confirmação, então nada é gravado e vejo a prévia nova.
- **CA-08:** Dada só a prévia, sem confirmar, então o banco de alunos não muda.
- **CA-09:** Dada a confirmação, o cancelamento ou 30 minutos passados, então a sessão não tem mais nome nem matrícula.
- **CA-10:** Dado um modelo que traga a turma, diferente da escolhida, então é recusado inteiro.
- **CA-11:** Dado o perfil Cardápio, então recebe 403 em todas as rotas, por `GET` e `POST`.
- **CA-12:** (conferido à mão) As telas batem com `4-importar.png` e `5-importar-recusada.png`.

## Arquivos

- Criar: templates, testes
- Alterar: `servidor/cadastros/services.py`, `servidor/cadastros/views.py`, `servidor/cadastros/urls.py`, `servidor/cadastros/forms.py`

## Fora deste spec

- Validar com a planilha real. Isso fecha a fase 1 e é feito fora do Git.

## Dúvidas

Nenhuma.
