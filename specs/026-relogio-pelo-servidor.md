# 026: terminal: relógio pelo servidor

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** 025
- **Pode ser paralelo com:** 027, 028, 030

## Objetivo

Com internet, ninguém precisa confirmar a data, e os almoços feitos com a hora errada são corrigidos.

## Contrato

- Antes de cada ciclo, a rotina consulta `GET /api/v1/hora`. Diferença de até 60 segundos não mexe no relógio. Acima disso, chama o mesmo script do 018.
- Com a hora conferida, a data fica confirmada nesta ligada, e a tela da data segue sozinha para a do aluno.
- Ao ligar, `/relogio` mostra "Procurando a internet..." por até 30 segundos antes de perguntar, com um botão para não esperar.
- Corrige os registros não enviados desta ligada pela hora do servidor e pelo tempo desde que o aparelho ligou, sem depender do relógio.
- A hora do servidor só vale se a resposta chegar em até 10 segundos e não for anterior à data fixa do 018.
- **Hora do servidor:** vale `agora` com fuso, da data fixa a 2100. A demora é medida pelo tempo ligado, não pelo relógio. Sem hora válida, o ciclo falha e nada é enviado.
- **Enquanto a data não está confirmada nesta ligada,** a rotina tenta a cada 5 segundos, em vez de 5 minutos, com um pedido só: a hora.
- **Ajuste:** o script do 018 recebe o minuto mais próximo, para sobrar no máximo 30 segundos de diferença. A hora do servidor vale sem segunda confirmação, mesmo antes da mínima ou depois da máxima.
- **Correção,** numa transação só, antes do ajuste, logo depois dele e antes de cada lote enviado. Usa a última hora do servidor somada ao tempo ligado, sem pedir de novo:
  1. Registro não enviado desta ligada (`boot_id`), em `registro` ou `registro_incerto`: hora certa = hora do servidor menos o tempo passado desde o registro. Se a diferença passar de 60 segundos, muda `registrado_em` e `data`. O incerto desta ligada volta a ser certo.
  2. Registro não enviado de outra ligada que ficou mais de 5 minutos à frente vai para `registro_incerto`, como na volta do 018. Isso acontece antes de resolver qualquer conflito. Os enviados ficam onde estão e fora da mínima.
  3. Conflito no mesmo aluno, dia, refeição e tipo: entre dois desta ligada, ou com um já enviado, fica o mais recente. Com um não enviado de outra ligada, fica sempre o desta, que tem a hora comprovada: o outro sai se for mais antigo, ou vai para `registro_incerto` se tiver hora maior.
- Registro sem `segundos_ligado` é tratado como de outra ligada.
- A data fica confirmada nesta ligada depois do ajuste, ou logo, se ele não for preciso.
- Corrigir duas vezes dá no mesmo. Registro feito durante o ajuste também sai certo.
- **`id` novo:** `registrar` e `desfazer` dão outro `id` à linha que veio de outra ligada. Senão, um almoço de hoje gravado por cima do de ontem, com o relógio um dia atrasado, seria recusado pelo servidor para sempre.
- **Aparelho ligado de um dia para o outro com a hora errada:** se a linha desta ligada mudou pela última vez há 12 horas ou mais, pelo tempo ligado, `registrar` e `desfazer` também dão outro `id`. A antiga, se ainda não foi enviada, vai para `registro_incerto`, e a correção a devolve ao dia certo.
- **Hora que não volta:** quando a nova hora ficaria igual ou até 60 segundos antes da hora da linha que muda, `registrar` e `desfazer` gravam a da linha mais 1 milésimo. O ajuste arredonda para o minuto e pode atrasar o relógio em até 30 segundos, e sem isso o servidor ignoraria a mudança.
- **Perda aceita:** se o almoço de ontem ainda não foi enviado, o relógio liga um dia atrasado, alguém confirma, e o aluno desfaz e registra de novo, o de ontem é substituído pelo de hoje.
- **Sem data confirmada:** a cada 5 segundos vai só o pedido da hora. O envio acontece se houver pendentes ou a cada 5 minutos.
- **Script que falha:** a correção e o envio acontecem do mesmo jeito, porque não dependem do relógio, e cada ciclo tenta o ajuste de novo. A data não é confirmada, e a tela de ajuste continua disponível. Se alguém já tinha confirmado, o terminal segue como estava.
- **`/relogio`:** nos primeiros 30 segundos depois de a tela abrir, mostra "Procurando a internet..." e o botão "Não esperar". Confere a situação a cada segundo e, se a data for confirmada, segue para a tela do aluno. Sem servidor configurado, pergunta logo. `GET /api/relogio` ganha `procurando`, verdadeiro se o endereço e o token passam na mesma conferência da rotina.
- **Log:** sem a data confirmada, a mesma falha só é anotada de novo depois de 5 minutos.
- **Trava entre o Flask e a rotina:** só um dos dois ajusta o relógio por vez. O registro do aluno não usa essa trava.
- **Limite conhecido:** um registro perto da meia-noite, refeito depois dela com o relógio errado, pode ser recusado. Não acontece no almoço. Rever antes de usar a janta.
- **Limite conhecido, a decidir pelo responsável:** se o relógio voltar entre dois toques do mesmo aluno, com menos de cerca de 1 minuto entre eles e um envio no meio, o servidor pode ficar com o primeiro toque em vez do segundo. O almoço refeito se perde, ou o desfeito continua contado. O próprio ajuste pode causar isso quando a hora volta mais de 60 segundos.

## Critérios de aceite

- **CA-01:** Dado o aparelho com a data errada e internet, quando liga, então o relógio é acertado e a tela do aluno abre sem pergunta.
- **CA-02:** Dada uma data errada confirmada sem internet e 10 almoços, quando a internet volta na mesma ligada, então os 10 vão com o dia e a hora certos.
- **CA-03:** Dado que o sistema acertou o relógio sozinho no meio, então o resultado é o mesmo do CA-02.
- **CA-04:** Dado que o script falhou, então os registros desta ligada vão com a hora certa mesmo assim, e a tela de ajuste continua disponível.
- **CA-05:** Dados registros de uma ligada anterior, então a hora deles não muda.
- **CA-06:** Dado o servidor fora do ar, então em até 30 segundos a tela pergunta a data, como no 018.

## Arquivos

- Criar: `terminal/refeitorio_terminal/correcao.py` e testes
- Alterar: `terminal/refeitorio_terminal/sincronizar.py`, `relogio.py`, `services.py`, `rotas.py`, `static/relogio.js`, `templates/relogio.html`

## Fora deste spec

- Teste no TV Box de verdade (fase 5).

## Dúvidas

Nenhuma.
