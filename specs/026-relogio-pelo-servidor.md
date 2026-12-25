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
- Corrige os registros não enviados desta ligada pela hora do servidor e pelo tempo desde que o aparelho ligou, sem depender do relógio. Se a correção levar a um dia em que o aluno já tem registro, vale o mais recente.
- A hora do servidor só vale se a resposta chegar em até 10 segundos e não for anterior à data fixa do 018.
- **Hora do servidor:** vale `agora` com fuso, da data fixa a 2100. A demora é medida pelo tempo ligado, não pelo relógio. Sem hora válida, o ciclo falha e nada é enviado.
- **Enquanto a data não está confirmada nesta ligada,** a rotina tenta a cada 5 segundos, em vez de 5 minutos, com um pedido só: a hora.
- **Ajuste:** o script do 018 recebe o minuto mais próximo, para sobrar no máximo 30 segundos de diferença. A hora do servidor vale sem segunda confirmação, mesmo antes da mínima ou depois da máxima.
- **Correção,** numa transação, depois do ajuste e antes do envio:
  1. Registro não enviado desta ligada (`boot_id`), em `registro` ou `registro_incerto`: hora certa = hora do servidor menos o tempo passado desde o registro. Se a diferença passar de 60 segundos, muda `registrado_em` e `data`. O incerto desta ligada volta a ser certo.
  2. Se o aluno já tem registro naquele dia, refeição e tipo, fica o mais recente. O outro sai, porque o servidor faria a mesma escolha.
  3. Registro não enviado de outra ligada que ficou mais de 5 minutos à frente vai para `registro_incerto`, como na volta do 018. Os enviados ficam onde estão e fora da mínima.
  4. A data fica confirmada nesta ligada.
- Corrigir duas vezes dá no mesmo. Registro feito durante o ajuste também sai certo.
- **Script que falha:** a correção e o envio acontecem do mesmo jeito, porque não dependem do relógio, e cada ciclo tenta o ajuste de novo. A data não é confirmada, e a tela de ajuste continua disponível. Se alguém já tinha confirmado, o terminal segue como estava.
- **`/relogio`:** nos primeiros 30 segundos depois de a tela abrir, mostra "Procurando a internet..." e o botão "Não esperar". Confere a situação a cada segundo e, se a data for confirmada, segue para a tela do aluno. Sem servidor configurado, pergunta logo. `GET /api/relogio` ganha `procurando` (verdadeiro se há servidor configurado).

## Critérios de aceite

- **CA-01:** Dado o aparelho com a data errada e internet, quando liga, então o relógio é acertado e a tela do aluno abre sem pergunta.
- **CA-02:** Dada uma data errada confirmada sem internet e 10 almoços, quando a internet volta na mesma ligada, então os 10 vão com o dia e a hora certos.
- **CA-03:** Dado que o sistema acertou o relógio sozinho no meio, então o resultado é o mesmo do CA-02.
- **CA-04:** Dado que o script falhou, então os registros desta ligada vão com a hora certa mesmo assim, e a tela de ajuste continua disponível.
- **CA-05:** Dados registros de uma ligada anterior, então a hora deles não muda.
- **CA-06:** Dado o servidor fora do ar, então em até 30 segundos a tela pergunta a data, como no 018.

## Arquivos

- Criar: testes
- Alterar: `terminal/refeitorio_terminal/sincronizar.py`, `relogio.py`, `rotas.py`, `static/relogio.js`, `templates/relogio.html`

## Fora deste spec

- Teste no TV Box de verdade (fase 5).

## Dúvidas

Nenhuma.
