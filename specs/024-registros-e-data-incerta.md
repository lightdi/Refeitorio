# 024: terminal: preparo dos registros e data incerta

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** 018
- **Pode ser paralelo com:** 020, 021, 022, 029

## Objetivo

Prepara o banco local para a sincronização e completa a data ao ligar com as duas decisões novas do responsável.

## Contrato

- Cada registro guarda também o `boot_id` e há quantos segundos o aparelho estava ligado. Banco já existente ganha as colunas sem perder dados.
- A hora do registro é lida depois da trava do banco, para a última mudança ter sempre a maior hora.
- Índice dos registros não enviados. Tabela `registro_incerto`, com os mesmos campos.
- **Muda o spec 018:** ao voltar a data com confirmação, os registros não enviados que ficaram à frente vão para `registro_incerto`, na mesma transação da confirmação, com `id`, data e hora como estavam. Os já enviados ficam onde estão.
- **Muda o spec 018:** uma data além dos 120 dias, até 5 anos depois da data fixa ou do último uso, o que for maior, deixa de ser recusada. Responde 409 com `precisa_confirmar: true`, `motivo: "parada_longa"` e `ate`, e é aceita com `confirmar_parada: true`. Ao voltar, o `motivo` é `volta`. "Está certo" segue o mesmo caminho.
- Na parada longa, `ate` é a data mínima, como na volta. Em `GET /api/relogio`, `pode_confirmar` é verdadeiro até o limite de 5 anos, e `maxima` continua nos 120 dias, contando também o que foi para `registro_incerto`.
- **Colunas:** `boot_id` e `segundos_ligado`, nas duas tabelas, nulas em registro antigo e trocadas a cada mudança do registro. Em `registro_incerto`, só o `id` é único.
- **Funções:** `services.registrar` e `desfazer` recebem `agora` como função, chamada depois da trava, e o dia sai dessa leitura. `relogio.ler_tempo_ligado()`. `confirmar(caminho, agora, confirmar_parada=False)` e `ajustar(..., confirmar_volta=False, confirmar_parada=False)`. Uma confirmação não vale pela outra, e tipo errado dá 400.
- O preparo do banco trava a escrita antes de conferir as colunas, porque o Flask e a rotina do 025 abrem o banco ao mesmo tempo.

## Critérios de aceite

- **CA-01:** Dado um engano com a data em 24/01 e a volta confirmada, quando chega 24/01, então os alunos aparecem como pendentes.
- **CA-02:** Dada essa volta, então os registros errados estão em `registro_incerto`, nenhum se perdeu, e se o script falhar nada é movido.
- **CA-03:** Dado um terminal parado há 121 dias, então a data certa é aceita com a segunda confirmação e recusada sem ela.
- **CA-04:** Dada uma data além do limite de 5 anos, então é recusada mesmo com a confirmação.
- **CA-05:** Dado um banco criado antes deste spec, quando o terminal liga, então os registros continuam lá e novos podem ser feitos.
- **CA-06:** Dados dois toques opostos simultâneos, então a hora gravada acompanha a ordem da gravação.
- **CA-07:** (conferido à mão) A tela diz desde quando o terminal não é usado.

## Arquivos

- Criar: testes
- Alterar: `terminal/refeitorio_terminal/banco.py`, `services.py`, `relogio.py`, `rotas.py`, `static/relogio.js`

## Fora deste spec

- Envio ao servidor (025).

## Dúvidas

Nenhuma.
