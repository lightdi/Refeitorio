# Arquivos estáticos

| Pasta | Origem | Versão | Licença |
|---|---|---|---|
| `bootstrap-5.3.9/` | pacote `bootstrap` do npm, só o CSS minificado | 5.3.9 | MIT |
| `open-sans-5.3.1/` | pacote `@fontsource/open-sans` do npm, só o alfabeto latino, pesos 400, 600, 700 e 800 | 5.3.1 | OFL 1.1 |
| `echarts-6.1.0/` | pacote `echarts` do npm, só `dist/echarts.min.js`, `LICENSE` e `NOTICE` | 6.1.0 | Apache 2.0 |

Não edite o que está nessas pastas: os ajustes ficam em `estilo.css`. Para atualizar, crie a pasta da versão nova e troque os caminhos em `templates/base.html`, `estilo.css` e, no caso do ECharts, `templates/contas/painel.html`.

`graficos.js` é nosso: desenha os gráficos com o ECharts, sempre com os dados que a página traz por `json_script`.
