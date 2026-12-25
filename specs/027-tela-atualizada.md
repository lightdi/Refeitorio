# 027: terminal: tela atualizada e fotos

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** 025
- **Pode ser paralelo com:** 026, 028, 030

## Objetivo

A tela do aluno mostra os dados novos sem ninguém reabrir, e as fotos vindas do servidor.

## Contrato

- `GET /` passa a dizer a versão dos dados no cabeçalho `X-Dados`, no mesmo pedido que já confere o dia. Se mudou, a tela recarrega turmas, lista e cardápio.
- Nunca recarrega com uma confirmação aberta nem durante o aviso "Registrado". Mantém curso, turma e posição da lista, se a turma ainda existir.
- `GET /fotos/<nome>` serve só arquivos de `TERMINAL_FOTOS`. Foto que falta não impede de ver os itens.
- Terminal sem nenhum aluno mostra "Aguardando os dados do servidor".
- `X-Dados` é a `versao_dados` guardada, ou vazio se ainda não houve sincronização. Uma falha ao ler o banco não derruba a tela, que tenta de novo na próxima conferência.
- A tela confere a cada 30 segundos. Se a mudança chega com uma confirmação ou um aviso abertos, recarrega assim que fecharem.
- Recarregar não muda a turma que o aluno está vendo nem pula a lista. Se a turma sumiu, vai para a primeira turma do mesmo curso ou, sem o curso, para a primeira de todas.
- `GET /fotos/<nome>` aceita só nomes no formato do 025, e responde com `nosniff` e cache longo, porque o nome muda com o conteúdo. As fotos fictícias do desenvolvimento passam pelo mesmo caminho, e `static/pratos/` deixa de ser usada, se nada mais precisar dela.
- "Aguardando os dados do servidor" some sozinho quando os alunos chegam.
- **Foto que falhou:** os dados chegam antes das fotos. Por isso, enquanto a foto do dia não abrir, a tela tenta de novo a cada conferência, sem esconder os itens nem piscar.
- **Banco falhando:** a tela responde sem `X-Dados`, e quem recebe assim não recarrega nada. O 404 de foto não vai para o cache.
- **Curso que ficou sem turma:** vai para a primeira turma de todas.
- **Painel de curso ou turma aberto:** a recarga pode fechá-lo. Os dados mudam poucas vezes por dia, e um painel esquecido aberto não pode impedir a atualização.
- `GET /` diz também se há alunos, em `X-Tem-Alunos` (0 ou 1), lido na mesma consulta. É assim que a tela sabe quando mostrar "Aguardando os dados do servidor".

## Critérios de aceite

- **CA-01:** Dado um aluno novo sincronizado, então aparece em até 1 minuto, sem reabrir a tela.
- **CA-02:** Dada a confirmação aberta, quando chegam dados novos, então ela não fecha nem troca de aluno.
- **CA-03:** Dada a turma escolhida que deixou de existir, então a tela vai para a primeira.
- **CA-04:** Dado um nome de foto com caminho, então 404.
- **CA-05:** (conferido à mão) A foto e os itens aparecem como em `docs/tela-aluno/`.

## Arquivos

- Criar: testes
- Alterar: `terminal/refeitorio_terminal/rotas.py`, `services.py`, `ficticios.py`, `static/tela.js`, `static/LEIA-ME.md`, `templates/tela.html`

## Fora deste spec

- Cardápio de café e janta.

## Dúvidas

Nenhuma.
