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
- **Estrutura:** `sincronizar.sincronizar(configuracao)` faz um ciclo e devolve se deu certo. `sincronizar.principal()` repete os ciclos.
- **Prazos:** 10 segundos por operação de rede e 60 por ciclo, sem contar as fotos. Resposta acima de 10 MB é descartada. Nenhuma transação do banco fica aberta durante a rede.
- **Pendentes:** `enviado = 0`, escrito no SQL por causa do índice parcial, primeiro os mais antigos, das duas tabelas. O ciclo repete os lotes até acabar. Um `id` que não volta em `aceitos` nem em `recusados` continua pendente, e `id` que não foi enviado é ignorado.
- **Recusados:** tabela `recusa` (`id`, `registrado_em`, `recusado_em`). Mudou o `registrado_em`, vale como registro novo.
- **Depois do sucesso:** grava `ultima_sincronizacao` com o `agora` do servidor, nunca com o relógio do aparelho. A versão recebida fica em `versao_dados`, na mesma transação dos dados. Pacote descartado não muda a versão.
- **Pacote coerente:** todos os campos do contrato, com o tipo certo, sem chave repetida, com todo aluno numa turma do pacote e toda turma num curso do pacote.
- **Fotos:** só nomes no formato `<64 letras ou números hexadecimais>.jpg`. Falha numa foto não desfaz os dados nem impede as outras; tenta de novo no próximo ciclo.
- **Banco:** a rotina nunca renomeia nem cria o banco no lugar do Flask. Se ele faltar ou estiver corrompido, avisa e espera. Abre a conexão a cada ciclo, porque o Flask pode trocar o arquivo ao ligar.
- A rotina abre o banco sem mudar o modo do diário (`journal_mode`) e espera enquanto as tabelas não existirem, para não atrapalhar o Flask na primeira ligada.
- `agora` ausente, sem fuso, anterior à data fixa do 018 ou depois de 2100 invalida a resposta inteira: nada é marcado como enviado nem gravado.
- Pacote descartado ou foto que falhou não anula o contato: os registros aceitos ficam marcados, `ultima_sincronizacao` é gravada e o motivo vai ao log. Com `versao_dados` nova e `dados` nulo, a versão não é guardada.
- Sem configuração, o processo avisa uma vez e fica parado, em vez de sair, para o systemd não o reiniciar sem parar.
- O prazo de 10 segundos vale para o pedido inteiro, inclusive cada foto. Recusado com `recusado_em` no futuro é reenviado.
- Só uma rotina por banco: a segunda avisa e sai.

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
