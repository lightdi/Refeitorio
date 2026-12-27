// Gráficos da área administrativa. Precisa do ECharts carregado antes.
//
// Cada `<div data-grafico="id" data-tabela="id" hidden>` lê {titulo, rotulos, valores} do
// `json_script` com o primeiro id. A tabela só sai da vista se o gráfico foi desenhado.
// Os textos vão para o canvas e não há tooltip: nada do banco vira HTML.

(function () {
  "use strict";

  // Abaixo disto por barra, os rótulos deitados não cabem.
  var LARGURA_MINIMA_DO_ROTULO = 40;

  // `rotulos`: texto ou lista de linhas. `valores`: um número por rótulo.
  function graficoDeBarras(elemento, dados) {
    var estilo = getComputedStyle(document.documentElement);
    var texto = estilo.getPropertyValue("--bs-body-color").trim();
    var suave = estilo.getPropertyValue("--texto-suave").trim();
    var fonte = estilo.getPropertyValue("--bs-body-font-family").trim();
    var rotulos = dados.rotulos.map(function (rotulo) { return [].concat(rotulo); });

    elemento.setAttribute("role", "img");
    elemento.setAttribute("aria-label", "Gráfico de barras: " + dados.titulo);
    var grafico = echarts.init(elemento);

    function desenhar() {
      var apertado = elemento.clientWidth / rotulos.length < LARGURA_MINIMA_DO_ROTULO;
      grafico.setOption({
        animation: false,
        textStyle: { fontFamily: fonte },
        grid: { left: 0, right: 0, top: 24, bottom: apertado ? 68 : 40, outerBoundsMode: "none" },
        xAxis: {
          type: "category",
          data: rotulos.map(function (linhas) { return linhas.join(apertado ? " " : "\n"); }),
          axisLine: { lineStyle: { color: "#87958C" } },
          axisTick: { show: false },
          axisLabel: { interval: 0, rotate: apertado ? 90 : 0, color: suave, fontSize: apertado ? 11 : 13, lineHeight: 17 }
        },
        yAxis: { type: "value", min: 0, show: false },
        series: [{
          type: "bar",
          data: dados.valores,
          barMaxWidth: 44,
          silent: true,
          itemStyle: { color: "#2E8B4A", borderRadius: [4, 4, 0, 0] },
          label: { show: true, position: "top", color: texto, fontSize: apertado ? 11 : 14, fontWeight: 600 }
        }]
      });
    }

    desenhar();
    window.addEventListener("resize", function () {
      grafico.resize();
      desenhar();
    });
  }

  window.graficoDeBarras = graficoDeBarras;

  // Espera a fonte: o canvas não se redesenha sozinho quando ela chega.
  document.fonts.ready.then(function () {
    if (!window.echarts) return;
    document.querySelectorAll("[data-grafico]").forEach(function (elemento) {
      var dados = JSON.parse(document.getElementById(elemento.dataset.grafico).textContent);
      elemento.hidden = false;
      try {
        graficoDeBarras(elemento, dados);
      } catch (erro) {
        elemento.hidden = true;
        throw erro;
      }
      var tabela = document.getElementById(elemento.dataset.tabela);
      if (tabela) tabela.classList.add("visually-hidden");
    });
  });
})();
