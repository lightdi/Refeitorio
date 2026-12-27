# 036: servidor: painel do dia

- **Fase:** 4
- **Situação:** Rascunho
- **Depende de:** 035
- **Pode ser paralelo com:** 038

## Objetivo

Quem entra no sistema vê a situação do almoço de hoje, como em `docs/administrativo/1-painel.png`.

## Contrato

- `GET /` (`painel`), para quem tem perfil:
  - **Almoçaram hoje:** total e porcentagem dos alunos ativos.
  - **Sem registro:** alunos ativos que não almoçaram.
  - **Terminais:** cada terminal ativo, com a hora da última sincronização. Há mais de 15 minutos sem sincronizar, aparece como desconectado; se nunca sincronizou, diz isso.
  - **Refeições nas últimas duas semanas:** gráfico de barras, com o valor em cada barra.
  - **Aviso** quando falta cardápio de almoço em algum dia útil da próxima semana. O botão "Cadastrar cardápio" só aparece para quem pode abrir a tela.
- Sem o cartão "Marcaram que não vão". Os atalhos e a troca de senha continuam.
- Quem não tem perfil continua vendo só o aviso atual, sem nenhum número.
- **Gráficos:** Apache ECharts 6.1.0, servido localmente em `static/echarts-6.1.0/`, com a licença. O desenho fica em `static/graficos.js`, que os specs seguintes reaproveitam. Os dados vão na página por `json_script`, nunca montados em JavaScript. Ao lado de cada gráfico, os mesmos números numa tabela, para leitor de tela e para quando o JavaScript falhar.

## Critérios de aceite

- **CA-01:** Dados almoços de hoje e alunos ativos, então os números do painel batem com a contagem à mão, sem contar desfeito nem inativo.
- **CA-02:** Dado um terminal com sincronização recente, um antigo e um que nunca sincronizou, então cada um aparece na situação certa.
- **CA-03:** Dado um dia útil da próxima semana sem cardápio, então o aviso aparece; com todos cadastrados, não.
- **CA-04:** Dado quem não tem perfil, então a página não traz nenhum número.
- **CA-05:** (conferido no navegador) A tela segue a imagem de referência, e o gráfico aparece sem acesso à internet.

## Arquivos

- Criar: `servidor/static/echarts-6.1.0/`, `servidor/static/graficos.js`
- Alterar: `servidor/contas/views.py`, `servidor/templates/contas/painel.html`, `servidor/static/LEIA-ME.md`, `servidor/static/estilo.css`

## Fora deste spec

- Atualizar o painel sozinho, sem recarregar a página.

## Dúvidas

Nenhuma.
