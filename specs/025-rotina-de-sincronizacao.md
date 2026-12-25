# 025: terminal: rotina de sincronização

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** 024 e os contratos do 022 e do 023
- **Pode ser paralelo com:** 022, 023, 028, 029, 030

## Objetivo

O terminal envia os almoços e recebe alunos, turmas, cardápios e fotos em segundo plano. Atende aos critérios de pronto 2 e 7.

## Contrato

- `python -m refeitorio_terminal.sincronizar`: processo próprio, separado do Flask, para o aluno nunca esperar. Usa só a biblioteca padrão do Python.
- Roda ao iniciar, a cada 5 minutos e cerca de 10 segundos depois de um registro novo. Depois de uma falha, espera o próximo ciclo de 5 minutos.
- Configuração: `TERMINAL_SERVIDOR_URL` e `TERMINAL_TOKEN`. Só aceita `https://`, menos para o próprio aparelho. Sem elas, avisa no log e não faz nada. Não segue redirecionamento, para o token não ir a outro endereço.
- Envia em lotes de até 500, com os incertos marcados. Só marca como enviado se o registro não mudou desde o envio. Recusado fica guardado, vai ao log sem matrícula nem nome e só é reenviado se mudar ou uma vez por dia.
- Troca os dados locais numa transação. Pacote incompleto, incoerente ou sem nenhum aluno, quando o terminal já tem alunos, é descartado, e valem os antigos.
- Fotos em `TERMINAL_FOTOS`, gravadas por inteiro antes de valer. As que nenhum cardápio usa são apagadas.
- Registro enviado há mais de 30 dias é apagado do terminal. Os não enviados, nunca.

## Critérios de aceite

- **CA-01:** Dado o servidor fora do ar, quando 35 alunos registram, então nada falha; quando ele volta, os 35 chegam uma vez só.
- **CA-02:** Dado um "Desfazer" durante o envio do mesmo aluno, então a mudança continua pendente e vai no próximo ciclo.
- **CA-03:** Dada a energia cortada depois de o servidor gravar e antes da resposta, então o reenvio não duplica.
- **CA-04:** Dado um pacote cortado, inválido ou vazio, então a lista de alunos continua a de antes.
- **CA-05:** Dado um aluno que saiu do pacote, então some da lista, e o registro dele continua sendo enviado.
- **CA-06:** Dado um registro recusado, então continua no banco e não trava os outros.
- **CA-07:** Dado um token recusado (401), então o terminal continua registrando e o log diz o motivo.
- **CA-08:** Dada uma sincronização lenta ou presa, então registrar responde no mesmo tempo de sempre e a rotina desiste no prazo.

## Arquivos

- Criar: `terminal/refeitorio_terminal/sincronizar.py` e testes
- Alterar: `terminal/refeitorio_terminal/__init__.py`, `terminal/.env.exemplo`

## Fora deste spec

- Acerto do relógio (026) e aviso à tela (027). Serviço do systemd (fase 5).

## Dúvidas

Nenhuma.
