# 031: prova de ponta a ponta

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** todos da fase
- **Pode ser paralelo com:** nenhum

## Objetivo

Prova, com as duas aplicações no ar, que nada se perde nem se repete. Atende aos critérios de pronto 2, 3 e 7.

## Contrato

- Um roteiro repetível sobe o servidor pelo Compose e dois terminais, Sede e São Gonçalo, com dados fictícios, corta a rede e encerra processos no meio.
- Antes do roteiro, cobre com teste as lacunas da revisão do 030: CSRF nos formulários de salvar e de copiar, semana mostrada depois de copiar, `dia` fora da semana, trava da semana de origem e inclusão de item sem JavaScript.
- Fica fora do Docker de produção e nunca roda contra banco em uso.

## Critérios de aceite

- **CA-01:** Dada a rede cortada, quando 35 alunos registram e a rede volta, então o servidor tem os 35, uma vez cada.
- **CA-02:** Dados o terminal e a rotina encerrados à força em momentos aleatórios, então todo registro que mostrou "Registrado" chega ao servidor.
- **CA-03:** Dados dois terminais no mesmo dia, então cada registro fica no refeitório certo.
- **CA-04:** Dado um aluno importado e um cardápio com foto, então os dois terminais os mostram.
- **CA-05:** Dado o servidor reiniciado durante o envio, então nada se perde nem se repete.

## Arquivos

- Criar: roteiro em `testes-integrados/` e o comando no `CLAUDE.md`

## Fora deste spec

- Teste no TV Box e na VPS (fase 5).

## Dúvidas

Nenhuma.
