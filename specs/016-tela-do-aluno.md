# 016: tela do aluno

- **Fase:** 2
- **Situação:** Aprovado
- **Depende de:** 015
- **Pode ser paralelo com:** qualquer spec do servidor (007 a 013)

## Objetivo

A tela aprovada em `docs/tela-aluno/`, com as mudanças anotadas no `LEIA-ME.md` de lá. É aparência e interação, então não passa pelo testador.

## Contrato

- `GET /`: HTML, CSS e JavaScript puros, com Open Sans, imagens e tudo mais servido pelo próprio terminal.
- "Almoçar" e "Desfazer" abrem a confirmação, que fecha sozinha em 10 segundos sem gravar. Dois toques rápidos não registram duas vezes.
- "Registrado" só aparece depois da resposta de sucesso e some em 1,6 segundo. A lista volta ao topo e a turma continua a mesma.
- Erro ao gravar: "Não foi possível registrar. Tente de novo.", sem perder a turma escolhida.
- Sem cardápio: "Cardápio não cadastrado", e o registro continua funcionando.
- Virou o dia com a tela aberta: a lista e o cardápio se atualizam sozinhos.
- Tudo por toque ou mouse, com alvos de pelo menos 48 px.

## Critérios de aceite

- **CA-01:** A tela bate com as imagens em 1366 × 768 e não corta nada em 1280 × 720 e 1920 × 1080.
- **CA-02:** Com a turma aberta, registrar leva 2 toques. Trocando curso e turma, até 6, sem contar a rolagem.
- **CA-03:** A confirmação fecha sozinha em 10 segundos e nada é gravado.
- **CA-04:** Só o final da matrícula aparece, e não há "Não" nem link para a área administrativa.
- **CA-05:** Nenhuma requisição sai do endereço local.
- **CA-06:** Dá para fazer tudo só com o mouse, inclusive rolar pela barra e pelos botões.

## Arquivos

- Criar: `terminal/refeitorio_terminal/templates/`, `terminal/refeitorio_terminal/static/`
- Alterar: `terminal/refeitorio_terminal/rotas.py`

## Fora deste spec

- Teste no TV Box, que fecha a fase 2 e depende do aparelho.

## Dúvidas

Nenhuma.
