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
- A matrícula da planilha segue a regra de `validar_matricula`, do spec 011: símbolo, letra com acento ou fora do ASCII e só letras são recusados, com o número da linha. O nome segue `validar_nome_de_aluno`. Duas matrículas que só diferem em maiúsculas são a mesma: repetida dentro da planilha, é recusada; igual a uma do banco, é o mesmo aluno, e a matrícula gravada não muda.
- `totais` só guarda números. Incluir e reativar aluno travam a turma, como no spec 011.
- Grava `Importacao` com os totais. Importar de novo a mesma planilha não muda nenhum aluno.
- Se o modelo trouxer a turma e ela for diferente da escolhida, recusa tudo.
- O arquivo não é gravado em disco. Entre a prévia e a confirmação, só matrícula e nome ficam na sessão, no banco, por até 30 minutos, e saem ao confirmar ou cancelar.
- Quem vem de outra turma e estava inativo continua em `de_outra_turma`, mas o item traz `estava_inativo`, a tela diz que ele volta a ficar ativo e a assinatura cobre isso. Nenhuma mudança é gravada sem ter aparecido na prévia.
- Um arquivo por envio: com mais de um, só o primeiro ocupa memória, e o envio é recusado.
- A importação não conta com erro do banco no uso normal, como tentar incluir matrícula que já existe: o PostgreSQL registra os valores no log dele. Erro do banco fica só para a disputa entre duas gravações.
- A tela orienta a importar do último ano para o primeiro na virada do ano.

### Nomes e formatos

- Cada categoria da prévia, e `inativados`, é uma lista de itens com `matricula` e `nome`. As chaves de `totais` são os nomes dessas seis listas.
- `assinatura` é um texto. Cobre a turma e tudo o que a prévia mostra, inclusive a turma de onde o aluno vem.
- `importar` devolve a `Importacao`. Problema da planilha, inclusive a turma diferente, é `PlanilhaInvalida`, nas duas funções. Cada erro de linha começa com `Linha N: ` e não cita o conteúdo. As outras recusas são `RegraDeCadastro`: turma inativa, assinatura que não confere, falta da segunda confirmação e disputa perdida.
- Campos do envio: `modelo`, `curso`, `turma` e `planilha`. Turma que não é do curso escolhido é recusada. Aceito, leva a `/alunos/importar/previa/`; recusado, a mesma tela mostra os erros.
- Campos da prévia: `acao` (`confirmar` ou `cancelar`; outro valor não grava nada), `assinatura` e a caixa `confirmou_inativos`, que só aparece com alerta. Confirmar e cancelar levam a `/alunos/`. Na recusa, a prévia atual aparece.
- Sem prévia, ou com ela vencida, `/alunos/importar/previa/` leva a `/alunos/importar/`. Os 30 minutos contam do envio, por `django.utils.timezone.now`, e nada os renova. A prévia vencida sai da sessão quando a pessoa abre uma das duas telas.
- `/alunos/` ganha o link para a importação, como em `3-alunos.png`.
- O arquivo não vai para o disco nem quando passa do limite de memória do Django (2,5 MB). A conferência do CSRF continua valendo no envio.

## Critérios de aceite

- **CA-01:** Dada uma turma vazia, quando importo, então todos ficam ativos nela e há uma `Importacao` com os totais.
- **CA-02:** Dada a mesma planilha pela segunda vez, então nenhum aluno muda.
- **CA-03:** Dado um aluno de outra turma, um inativo e um com nome diferente, então a prévia os separa e a gravação reflete cada um.
- **CA-04:** Dado um aluno da turma fora da planilha, então fica inativo e continua no banco.
- **CA-05:** Dados 3 de 10 inativados, então não há alerta; com 4 de 10, há, e sem a segunda confirmação nada é gravado.
- **CA-06:** Dado um erro no meio da gravação, então nada muda.
- **CA-07:** Dado que o banco mudou entre a prévia e a confirmação, então nada é gravado e vejo a prévia nova.
- **CA-13:** Dado um aluno inativo em outra turma, então a prévia diz que ele vem de lá e volta a ficar ativo. Se ele for inativado depois da prévia, então nada é gravado e vejo a prévia nova.
- **CA-08:** Dada só a prévia, sem confirmar, então o banco de alunos não muda.
- **CA-09:** Dada a confirmação, o cancelamento ou 30 minutos passados, então a sessão não tem mais nome nem matrícula.
- **CA-10:** Dado um modelo que traga a turma, diferente da escolhida, então é recusado inteiro.
- **CA-11:** Dado o perfil Cardápio, então recebe 403 em todas as rotas, por `GET` e `POST`.
- **CA-12:** (conferido à mão) As telas batem com `4-importar.png` e `5-importar-recusada.png`.

## Arquivos

- Criar: templates, testes
- Alterar: `servidor/cadastros/services.py`, `servidor/cadastros/views.py`, `servidor/cadastros/urls.py`, `servidor/cadastros/forms.py`, `servidor/templates/cadastros/alunos.html`

## Fora deste spec

- Validar com a planilha real. Isso fecha a fase 1 e é feito fora do Git.

## Dúvidas

Nenhuma.
