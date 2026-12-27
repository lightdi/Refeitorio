# 037: servidor: tela de relatórios e Excel

- **Fase:** 4
- **Situação:** Aprovado
- **Depende de:** 035 e 036
- **Pode ser paralelo com:** nenhum

## Objetivo

Os relatórios do `INTENT.md` numa tela só, com filtros, gráficos, tabelas e exportação, como em `docs/administrativo/7-relatorios.png`.

## Contrato

- `GET /relatorios/` (`relatorios`), no menu, para os perfis Cardápio e Alunos e para o superusuário.
- **Filtros** na URL: `inicio`, `fim`, `refeicao`, `refeitorio`, `curso` e `turma`. Sem nada, os últimos 30 dias, almoço. Valor inválido mostra a mensagem e não dá erro 500.
- Mostra todas as contas do spec 035, menos `quem_comeu`, cada uma com gráfico e tabela. Por dia, semana ou mês é uma escolha na tela.
- **Alunos que quase nunca almoçam:** só para o perfil Alunos e o superusuário. Para o perfil Cardápio, o servidor nem calcula nem manda.
- Se o período começa há mais de 6 meses, a tela avisa que a adesão usa os alunos ativos de hoje.
- `GET /relatorios/excel/` (`relatorios_excel`), com os mesmos filtros: `.xlsx` com uma aba por conta. A aba dos alunos segue a mesma permissão da tela.
- Texto que começa com `=`, `+`, `-` ou `@` vai para a planilha como texto, nunca como fórmula. O arquivo é gerado na hora e não fica no servidor.
- As respostas saem com `Cache-Control: no-store`.

## Critérios de aceite

- **CA-01:** Dados almoços contados à mão, então a tela e o Excel mostram os mesmos números, com e sem filtro.
- **CA-02:** Dado o perfil Cardápio, então nenhum nome nem matrícula aparece na página nem no Excel, mesmo digitando o endereço.
- **CA-03:** Dado quem não entrou ou não tem perfil, então os dois endereços são recusados.
- **CA-04:** Dado filtro inválido, então a tela explica, sem erro 500.
- **CA-05:** Dado um nome que começa com `=`, então a célula é texto.
- **CA-06:** Dado um período sem refeição, então a tela diz isso e o Excel abre.
- **CA-07:** (conferido no navegador) A tela segue a imagem de referência, e os gráficos aparecem sem acesso à internet.

## Arquivos

- Criar: `servidor/relatorios/` (`views.py`, `urls.py`, `forms.py`, `planilha.py`), `servidor/templates/relatorios/relatorios.html`
- Alterar: `servidor/config/urls.py`, o menu, `servidor/static/graficos.js`, `servidor/static/estilo.css`

## Fora deste spec

- PDF e impressão.
- Envio por e-mail.

## Dúvidas

Nenhuma.
