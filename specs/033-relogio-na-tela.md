# 033: terminal: relógio e última atualização no cabeçalho

- **Fase:** 3 (pedido do responsável no teste do TV Box)
- **Situação:** Aprovado
- **Depende de:** 027
- **Pode ser paralelo com:** nenhum

## Objetivo

Quem olha a tela do aluno vê a hora contando e quando os dados chegaram do servidor pela última vez.

## Contrato

- `GET /` e `HEAD /` ganham dois cabeçalhos:
  - `X-Agora`: a hora do terminal, em ISO 8601, com o fuso de Fortaleza.
  - `X-Atualizado-Em`: a `ultima_sincronizacao` gravada, em ISO 8601, no fuso de Fortaleza. Vazio se nunca houve uma ou se o valor gravado não é uma hora. Se o banco falhar, o cabeçalho não vem, como o `X-Dados`.
- `X-Dados` não muda: uma sincronização sem novidade não recarrega a lista nem o cardápio.
- **Na tela**, embaixo da data, em letra pequena, numa linha só: `14:32:07 · Atualizado em 27/12 às 14:30`. Sem nenhuma sincronização: `14:32:07 · Ainda não atualizado`.
- O relógio anda de segundo em segundo, a partir da hora do terminal e não da hora do navegador, e se acerta a cada conferência que a tela já faz. Não cria pedido novo. Se o terminal não responder, continua contando.
- Só o texto do relógio muda a cada segundo, sem mexer no resto da tela, com algarismos da mesma largura. Vale também durante a confirmação e o aviso, sem os interromper.
- A altura do cabeçalho não muda, e tudo cabe em 1366 x 768 e em 1280 x 720.

## Critérios de aceite

- **CA-01:** Dada uma sincronização gravada, quando a tela é pedida, então `X-Agora` e `X-Atualizado-Em` trazem as horas certas, no fuso de Fortaleza.
- **CA-02:** Dado que nunca houve sincronização, ou que o valor gravado está estragado, então `X-Atualizado-Em` vem vazio e a tela abre.
- **CA-03:** Dada uma nova sincronização sem dado novo, então `X-Atualizado-Em` muda e `X-Dados` não.
- **CA-04:** (conferido no navegador) O relógio conta, a última atualização aparece e muda sozinha, e a lista não recarrega nem perde a posição.
- **CA-05:** (conferido no navegador) O cabeçalho cabe nos dois tamanhos, sem cortar nem quebrar linha, também na quarta-feira, com a data mais comprida.

## Arquivos

- Alterar: `terminal/refeitorio_terminal/rotas.py`, `services.py`, `templates/tela.html`, `static/tela.js`, `static/tela.css`; `docs/tela-aluno/LEIA-ME.md`
- Testes: `terminal/tests/test_tela_atualizada.py`

## Fora deste spec

- Aviso de que o terminal está há muito tempo sem atualizar.

## Dúvidas

Nenhuma.
