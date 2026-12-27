# 038: servidor: quem almoçou no dia

- **Fase:** 4
- **Situação:** Rascunho
- **Depende de:** 035
- **Pode ser paralelo com:** 036

## Objetivo

O responsável confere, por dia, quem almoçou, em que refeitório e a que horas.

## Contrato

- `GET /almocos/` (`quem_almocou`), no menu como "Quem almoçou", só para o perfil Alunos e o superusuário.
- **Filtros** na URL: `dia`, `refeicao`, `refeitorio` e `turma`. Sem nada, hoje, almoço. Dia inválido ou no futuro mostra a mensagem, sem erro 500.
- Tabela em ordem de nome: nome, matrícula, curso e turma do dia, refeitório e hora. Acima dela, o total e os botões de dia anterior e seguinte.
- `GET /almocos/excel/` (`quem_almocou_excel`), com os mesmos filtros e as mesmas colunas. Matrícula como texto. Texto que começa com `=`, `+`, `-` ou `@` nunca vira fórmula. O arquivo é gerado na hora e não fica no servidor.
- Antes do botão de exportar, a tela lembra que o arquivo tem dados de menores e não deve ser repassado.
- Cada exportação fica no log do servidor com o usuário, o dia e a quantidade de linhas, sem nome nem matrícula de aluno.
- As respostas saem com `Cache-Control: no-store`.

## Critérios de aceite

- **CA-01:** Dados almoços de dois dias, então a tela e o Excel mostram só os do dia e do filtro escolhidos, com a hora de Fortaleza.
- **CA-02:** Dado registro desfeito ou sem data certa, então ele não aparece.
- **CA-03:** Dado o perfil Cardápio, quem não tem perfil ou quem não entrou, então a tela e o Excel são recusados, e o item não aparece no menu.
- **CA-04:** Dada matrícula com zeros à esquerda e nome que começa com `=`, então o Excel guarda os dois como texto.
- **CA-05:** Dada uma exportação, então o log diz quem exportou, sem nome nem matrícula de aluno.
- **CA-06:** Dado dia inválido ou no futuro, então a tela explica, sem erro 500.

## Arquivos

- Criar: `servidor/relatorios/` (`views_dia.py`, `urls_dia.py`, `planilha_dia.py`), `servidor/templates/relatorios/dia.html`
- Alterar: `servidor/config/urls.py`, o menu

## Fora deste spec

- Incluir, corrigir ou apagar um almoço à mão.

## Dúvidas

Nenhuma.
