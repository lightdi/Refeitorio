# 034: terminal: última atualização em vermelho quando a tentativa falha

- **Fase:** 3 (pedido do responsável no teste do TV Box)
- **Situação:** Pronto
- **Depende de:** 033
- **Pode ser paralelo com:** nenhum

## Objetivo

Quem olha a tela do aluno percebe que a última tentativa de falar com o servidor falhou, sem abrir o log.

## Contrato

- **Rotina de sincronização:** cada tentativa grava em `configuracao` a chave `ultima_tentativa`: `ok` se terminou bem, `falhou` se não. Vale o que `sincronizar()` já devolve. Só grava quando o valor muda, para não gastar o cartão do TV Box, e só depois de conferir que o banco não está corrompido.
- Gravar o resultado nunca muda o que `sincronizar()` devolve nem derruba a rotina: se o banco falhar, segue como hoje. A `ultima_sincronizacao` não muda numa falha.
- Com a sincronização desligada (sem endereço ou token), não há tentativa e nada é gravado.
- `GET /` e `HEAD /` ganham `X-Ultima-Tentativa`: `ok`, `falhou` ou vazio, se nunca houve uma ou se o valor gravado é outro. Se o banco falhar, o cabeçalho não vem, como o `X-Atualizado-Em`.
- `X-Dados` não muda: uma falha não recarrega a lista nem o cardápio.
- **Na tela**, na linha do relógio (spec 033):

| Última tentativa | Texto | Cor |
|---|---|---|
| `ok` | `Atualizado em 27/12 às 14:30` | branco, como o resto do cabeçalho |
| `falhou`, já atualizou antes | `Não atualizou. Última: 27/12 às 14:30` | letra branca sobre fundo vermelho |
| `falhou`, nunca atualizou | `Não atualizou` | letra branca sobre fundo vermelho |
| vazia | como no 033 | branco |

- O vermelho é o da confirmação de desfazer (`#B3161B`). Vai no fundo, porque letra vermelha sobre o cabeçalho verde não se lê. O texto também muda, para quem não distingue as cores. O relógio não muda de cor.
- A cor muda sozinha na conferência que a tela já faz, em até 30 segundos, sem pedido novo.
- O aluno continua registrando normalmente: a falha não bloqueia nada.

## Critérios de aceite

- **CA-01:** Dada uma sincronização que dá certo, então `X-Ultima-Tentativa` é `ok`. Dada outra que falha depois, então passa a `falhou`, e `X-Atualizado-Em` e `X-Dados` não mudam. Dando certo de novo, volta a `ok`.
- **CA-02:** Dado que nunca houve tentativa, ou que o valor gravado é outro, então o cabeçalho vem vazio e a tela abre.
- **CA-03:** Dado que o resultado não pode ser gravado, quando a tentativa falha, então `sincronizar()` devolve falso, sem exceção, e os registros pendentes continuam no banco.
- **CA-06:** Dado um banco que já sincronizou e se corrompeu depois, com o servidor fora do ar, quando a tentativa falha, então `sincronizar()` devolve falso e nenhum byte do arquivo muda: ele pode ter almoços ainda não enviados.
- **CA-04:** (conferido no navegador) O texto e a cor de cada linha da tabela aparecem certos, a mudança vem sozinha, e a lista não recarrega nem perde a posição.
- **CA-05:** (conferido no navegador) O texto mais longo cabe em 1366 x 768 e em 1280 x 720, numa linha só, sem mudar a altura do cabeçalho.

## Arquivos

- Alterar: `terminal/refeitorio_terminal/sincronizar.py`, `services.py`, `rotas.py`, `static/tela.js`, `static/tela.css`; `docs/tela-aluno/LEIA-ME.md`
- Testes: `terminal/tests/test_ultima_tentativa.py` (novo)

## Fora deste spec

- Aviso de que a rotina de sincronização parou: sem tentativa nova, vale a última.

## Dúvidas

Nenhuma.
