# 018: data e hora ao ligar, sem internet

- **Fase:** 2
- **Situação:** Pronto
- **Depende de:** 015 e 016
- **Pode ser paralelo com:** qualquer spec do servidor (007 a 013)

## Objetivo

Ao ligar, ninguém registra antes de a data ser confirmada ou ajustada, sem teclado. Atende ao critério de pronto 10. O acerto pelo servidor entra na fase 3.

> **Mudado pelo spec 024:** passar dos 120 dias pede uma segunda confirmação em vez de recusar, até 5 anos; e, ao voltar a data, os registros não enviados que ficaram à frente vão para `registro_incerto`. Onde este texto disser outra coisa, vale o 024.

## Contrato

- A confirmação vale até o aparelho religar, reconhecido pelo `boot_id` do Linux. Reiniciar só o serviço não pergunta de novo.
- `refeitorio_terminal.relogio`: `situacao(agora)`, `confirmar(agora)` e `ajustar(caminho, nova, agora, comando, confirmar_volta=False)`, com `nova` em texto. `situacao` e `confirmar` também recebem o `caminho` primeiro. Todas recebem o caminho do banco como primeiro argumento, antes dos citados aqui, como em `services`. Erros de regra ficam em `excecoes.py`.
- `relogio.ler_boot_id()` lê `/proc/sys/kernel/random/boot_id`, e o teste pode trocá-la. Se não der para ler, conta como não confirmado.
- A confirmação fica na tabela `configuracao`, chave `relogio_confirmado`. A última sincronização fica na chave `ultima_sincronizacao`, em ISO com fuso, e ainda não é gravada por ninguém. Valor ilegível é tratado como ausente.
- **Data mínima:** a maior entre o último registro, a última sincronização e uma data fixa no código. Abaixo dela, "Está certo" não aparece, e o ajuste pede uma segunda confirmação. A data fixa é 1º/12/2026, 0h, e nada é aceito antes dela.
- **Voltar a data:** `POST /api/relogio/ajustar` recebe `{"nova": "AAAA-MM-DDTHH:MM", "confirmar_volta": true}`; o segundo campo é opcional, e valor que não seja booleano dá 400. Com `nova` entre a data fixa e a mínima, sem `confirmar_volta`, responde 409 com `erro`, `precisa_confirmar: true` e `ate` (a mínima), sem mexer no relógio. As outras recusas não trazem `precisa_confirmar`.
- **Depois de voltar:** o que ficou gravado entre a data aceita e a mais recente que havia deixa de contar para a mínima, que passa a ser a data aceita. Sem isso, o aviso se repetiria a cada vez que o aparelho ligasse. A volta só é guardada se o script der certo, junto com a confirmação. Nenhum registro é apagado nem alterado. Só fica de fora o que já existia na hora da volta, com o `registrado_em` que tinha: registro feito ou refeito depois sobe a mínima normalmente. O mesmo vale para a sincronização.
- **Data máxima do ajuste e do "Está certo":** 120 dias depois do mais recente entre o último registro, a última sincronização e a data fixa. Aqui conta tudo, até o que a volta deixou de lado. Cobre as férias e impede que um engano no ano trave o terminal. Sem registro nem sincronização, vale até 5 anos depois da data fixa.
- Os limites valem pelo instante, não só pelo dia: hora anterior ao último registro também é recusada.
- Rotas: `GET /relogio` (tela), `GET /api/relogio`, `POST /api/relogio/confirmar` e `POST /api/relogio/ajustar`. Depois de confirmado, as duas últimas respondem 409. As duas só aceitam corpo em JSON; outro tipo dá 400. O sucesso devolve o mesmo corpo de `GET /api/relogio`, com 200.
- `boot_id` ilegível: `confirmar` e `ajustar` respondem 503, e o terminal continua travado.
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
- `terminal/instalacao/ajustar-relogio`: script liberado no `sudo` só para isso. Recebe uma data em formato fixo, valida de novo, desliga a hora automática, ajusta com `timedatectl` e religa. Recusa qualquer outro argumento. Usa `#!/bin/sh` e `/usr/bin/timedatectl` por extenso. Cada chamada tem limite de 5 segundos, dentro do script, porque o Flask não consegue encerrar um processo do `root`. Interrompido no meio, religa a hora automática antes de sair. Até a versão 255 do systemd, o `timedatectl` pode recusar o ajuste por um instante, porque a hora automática ainda está parando: o script repete o `set-time`, com pausa curta, por até 10 segundos. Só repete depois de recusa, não depois de estourar o limite. Se desligar a hora automática falhar, como num aparelho sem esse serviço, avisa na saída de erro e tenta o ajuste assim mesmo: quem decide o resultado é o `set-time`. No pior caso, o script inteiro termina em menos de 30 segundos. Se só o religar falhar, avisa na saída de erro e sai com 0, porque a data já está certa. O Flask espera até 30 segundos.
  - É em `sh` e recebe um argumento só, `AAAA-MM-DDTHH:MM`.
  - Usa caminho fixo para o `timedatectl`. O teste o troca numa cópia do script em pasta temporária, e não por variável de ambiente, porque o script roda como root.
  - Se o ajuste falhar no meio, ainda religa a hora automática e sai com erro.

## Critérios de aceite

- **CA-01:** Dado o aparelho recém-ligado, então `/` leva à data e o registro responde 409.
- **CA-02:** Dada a data confirmada, quando só o serviço reinicia, então não pergunta de novo; com outro `boot_id`, pergunta.
- **CA-03:** Dada uma data anterior ao último registro, então "Está certo" não vale, nem chamando a rota direto.
- **CA-04:** Dado um ajuste para antes da data fixa ou depois da máxima, então é recusado e o relógio não muda, mesmo com `confirmar_volta`.
- **CA-05:** Dado um ajuste válido, então o script recebe a data certa e o terminal é liberado.
- **CA-06:** Dado que o script falhou, então o terminal continua travado e mostra o erro.
- **CA-07:** Dada uma data impossível, como 31 de fevereiro, ou texto malicioso no argumento, então o script recusa sem chamar o `timedatectl`.
- **CA-09:** Dado um registro feito numa data adiantada por engano, quando ajusto para a data certa, então a tela diz até que dia o terminal já foi usado e pede para confirmar. Só depois disso o relógio muda e o terminal é liberado.
- **CA-10:** Dada essa volta, quando o aparelho religa no dia seguinte com a data certa, então "Está certo" aparece. Se o ajuste tivesse falhado, a mínima continuaria a de antes.
- **CA-08:** (conferido à mão) A tela mostra a data bem grande, com botões de mais e de menos, e funciona só com o mouse.

## Arquivos

- Criar: `terminal/refeitorio_terminal/relogio.py`, `terminal/instalacao/ajustar-relogio`, templates, testes
- Alterar: `rotas.py`, `excecoes.py` e `__init__.py` em `terminal/refeitorio_terminal/`, `terminal/.env.exemplo` e o preparo dos testes do 015, que passam a precisar da data confirmada

## Fora deste spec

- Hora pelo servidor, NTP e correção de registros depois que a internet volta (fase 3). Instalação do `sudo` e do quiosque (fase 5).

## Dúvidas

Nenhuma.
