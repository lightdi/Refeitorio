# 026: terminal: relógio pelo servidor

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** 025
- **Pode ser paralelo com:** 027, 028, 030

## Objetivo

Com internet, ninguém precisa confirmar a data, e os almoços feitos com a hora errada são corrigidos.

## Contrato

- Antes de cada envio, a rotina consulta `GET /api/v1/hora`. Diferença de até 60 segundos não mexe no relógio. Acima disso, chama o mesmo script do 018.
- Com a hora conferida, a data fica confirmada nesta ligada, e a tela da data segue sozinha para a do aluno.
- Ao ligar, `/relogio` mostra "Procurando a internet..." por até 30 segundos antes de perguntar, com um botão para não esperar.
- Corrige os registros não enviados desta ligada pela hora do servidor e pelo tempo desde que o aparelho ligou, sem depender do relógio. Se a correção levar a um dia em que o aluno já tem registro, vale o mais recente.
- A hora do servidor só vale se a resposta chegar em até 10 segundos e não for anterior à data fixa do 018.

## Critérios de aceite

- **CA-01:** Dado o aparelho com a data errada e internet, quando liga, então o relógio é acertado e a tela do aluno abre sem pergunta.
- **CA-02:** Dada uma data errada confirmada sem internet e 10 almoços, quando a internet volta na mesma ligada, então os 10 vão com o dia e a hora certos.
- **CA-03:** Dado que o sistema acertou o relógio sozinho no meio, então o resultado é o mesmo do CA-02.
- **CA-04:** Dado que o script falhou, então nada é enviado com a hora errada, e a tela de ajuste continua disponível.
- **CA-05:** Dados registros de uma ligada anterior, então a hora deles não muda.
- **CA-06:** Dado o servidor fora do ar, então em até 30 segundos a tela pergunta a data, como no 018.

## Arquivos

- Criar: testes
- Alterar: `terminal/refeitorio_terminal/sincronizar.py`, `relogio.py`, `rotas.py`, `static/relogio.js`, `templates/relogio.html`

## Fora deste spec

- Teste no TV Box de verdade (fase 5).

## Dúvidas

Nenhuma.
