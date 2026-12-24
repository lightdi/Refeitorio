# 019: ajustes de acesso

- **Fase:** 1
- **Situação:** Aprovado
- **Depende de:** 009
- **Pode ser paralelo com:** qualquer spec do terminal

## Objetivo

Corrige dois comportamentos vistos na revisão do 009: a sessão antiga que volta a valer quando a pessoa é reativada, e o login que diferencia maiúsculas.

## Contrato

- Inativar alguém encerra todas as sessões dele de vez. Reativado, ele entra de novo com a mesma senha.
- Isso usa um campo próprio no usuário, um contador de acessos encerrados, com migração. A data de cadastro (`date_joined`) não muda.
- `/entrar/` aceita o login sem diferenciar maiúsculas de minúsculas. A senha continua diferenciando.
- Se dois logins só diferirem na caixa, o que só acontece criando um deles fora da tela, cada um entra com a caixa exata, e qualquer outra é recusada.
- Login que não existe e senha errada continuam com a mesma mensagem e levam um tempo parecido.

## Critérios de aceite

- **CA-01:** Dada uma pessoa com sessão aberta, quando é inativada e reativada, então a sessão antiga leva a `/entrar/`.
- **CA-02:** Dada essa pessoa reativada, quando entra com a senha dela, então consegue.
- **CA-03:** Dado o login `Pessoa.Exemplo`, quando entro com `pessoa.exemplo` e a senha certa, então consigo; com a senha em outra caixa, não.
- **CA-04:** Dada a inativação de uma pessoa, então as sessões das outras continuam.

## Arquivos

- Criar: migração em `servidor/contas/migrations/` e testes
- Alterar: `servidor/contas/services.py`, `servidor/contas/models.py` ou `servidor/contas/forms.py`

## Fora deste spec

- Limite de tentativas de entrada (antes da fase 5).

## Dúvidas

Nenhuma.
