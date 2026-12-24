# 018: data e hora ao ligar, sem internet

- **Fase:** 2
- **Situação:** Aprovado
- **Depende de:** 015 e 016
- **Pode ser paralelo com:** qualquer spec do servidor (007 a 013)

## Objetivo

Ao ligar, ninguém registra antes de a data ser confirmada ou ajustada, sem teclado. Atende ao critério de pronto 10. O acerto pelo servidor entra na fase 3.

## Contrato

- A confirmação vale até o aparelho religar, reconhecido pelo `boot_id` do Linux. Reiniciar só o serviço não pergunta de novo.
- `refeitorio_terminal.relogio`: `situacao(agora)`, `confirmar(agora)` e `ajustar(nova, agora)`. Todas recebem o caminho do banco como primeiro argumento, antes dos citados aqui, como em `services`. Erros de regra ficam em `excecoes.py`.
- `relogio.ler_boot_id()` lê `/proc/sys/kernel/random/boot_id`, e o teste pode trocá-la. Se não der para ler, conta como não confirmado.
- A confirmação fica na tabela `configuracao`, chave `relogio_confirmado`. A última sincronização fica na chave `ultima_sincronizacao`, em ISO com fuso, e ainda não é gravada por ninguém. Valor ilegível é tratado como ausente.
- **Data mínima:** a maior entre o último registro, a última sincronização e uma data fixa no código. Abaixo dela, "Está certo" não aparece, e o ajuste para antes dela é recusado.
- **Data máxima do ajuste e do "Está certo":** 120 dias depois do último registro ou da última sincronização. Cobre as férias e impede que um engano no ano trave o terminal. Sem nenhum dos dois, vale até 5 anos depois da data fixa.
- Os limites valem pelo instante, não só pelo dia: hora anterior ao último registro também é recusada.
- Rotas: `GET /relogio` (tela), `GET /api/relogio`, `POST /api/relogio/confirmar` e `POST /api/relogio/ajustar`. Depois de confirmado, as duas últimas respondem 409.
- Respostas:

  | Rota | Resposta |
  |---|---|
  | `GET /api/relogio` | `{"agora", "confirmado", "pode_confirmar", "minima", "maxima"}`, datas em ISO com fuso |
  | `POST /api/relogio/ajustar` | recebe `{"nova": "AAAA-MM-DDTHH:MM"}`, data e hora no fuso de Fortaleza |
  | Fora dos limites | 409 |
  | Formato inválido | 400 |
  | Falha do script | 503 |

- Enquanto não confirmar, `/` leva a `/relogio` e `POST /api/registros` responde 409, também para desfazer. As rotas de leitura continuam livres.
- O comando que ajusta vem da configuração `TERMINAL_AJUSTAR_RELOGIO`, lista ou texto separado por espaços. O padrão é `sudo -n /usr/local/sbin/ajustar-relogio`. É chamado sem shell e com tempo limite.
- `terminal/instalacao/ajustar-relogio`: script liberado no `sudo` só para isso. Recebe uma data em formato fixo, valida de novo, desliga a hora automática, ajusta com `timedatectl` e religa. Recusa qualquer outro argumento.
  - É em `sh` e recebe um argumento só, `AAAA-MM-DDTHH:MM`.
  - Usa caminho fixo para o `timedatectl`. O teste o troca numa cópia do script em pasta temporária, e não por variável de ambiente, porque o script roda como root.
  - Se o ajuste falhar no meio, ainda religa a hora automática e sai com erro.

## Critérios de aceite

- **CA-01:** Dado o aparelho recém-ligado, então `/` leva à data e o registro responde 409.
- **CA-02:** Dada a data confirmada, quando só o serviço reinicia, então não pergunta de novo; com outro `boot_id`, pergunta.
- **CA-03:** Dada uma data anterior ao último registro, então "Está certo" não vale, nem chamando a rota direto.
- **CA-04:** Dado um ajuste para antes da mínima ou depois da máxima, então é recusado e o relógio não muda.
- **CA-05:** Dado um ajuste válido, então o script recebe a data certa e o terminal é liberado.
- **CA-06:** Dado que o script falhou, então o terminal continua travado e mostra o erro.
- **CA-07:** Dada uma data impossível, como 31 de fevereiro, ou texto malicioso no argumento, então o script recusa sem chamar o `timedatectl`.
- **CA-08:** (conferido à mão) A tela mostra a data bem grande, com botões de mais e de menos, e funciona só com o mouse.

## Arquivos

- Criar: `terminal/refeitorio_terminal/relogio.py`, `terminal/instalacao/ajustar-relogio`, templates, testes
- Alterar: `rotas.py`, `excecoes.py` e `__init__.py` em `terminal/refeitorio_terminal/`, `terminal/.env.exemplo` e o preparo dos testes do 015, que passam a precisar da data confirmada

## Fora deste spec

- Hora pelo servidor, NTP e correção de registros depois que a internet volta (fase 3). Instalação do `sudo` e do quiosque (fase 5).

## Dúvidas

Nenhuma.
