// Gráficos da área administrativa. Precisa do ECharts carregado antes.
//
// Cada `<div data-grafico="id" data-tabela="id" hidden>` lê {titulo, rotulos, valores} do
// `json_script` com o primeiro id. A tabela só sai da vista se o gráfico foi desenhado.
// Os textos vão para o canvas e não há tooltip: nada do banco vira HTML.
//
// Opcionais: `textos`, o valor já formatado de cada barra; `marcas`, o que o eixo mostra
// quando as barras são muitas; `deitado`, barras horizontais, para nome longo, `em_colunas`
// lado a lado se houver largura.

(function () {
  "use strict";

  // Abaixo disto por barra, os rótulos deitados não cabem.
  var LARGURA_MINIMA_DO_ROTULO = 40;
  // Acima disto, com `marcas`, só a maior e a última barra mostram o valor.
  var MUITAS_BARRAS = 12;
  var LARGURA_PARA_DUAS_COLUNAS = 760;
  // Uma cor só em todos os gráficos.
  var COR = "#2E8B4A";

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

    var medida = document.createElement("canvas").getContext("2d");
    function larguraDoTexto(valor, tamanho) {
      medida.font = "600 " + tamanho + "px " + fonte;
      return Math.ceil(medida.measureText(valor).width);
    }

    // Em quantas linhas o nome quebra, palavra por palavra.
    function linhasDoNome(nome, largura) {
      var linhas = 1;
      var linha = "";
      nome.split(" ").forEach(function (palavra) {
        var junto = linha ? linha + " " + palavra : palavra;
        if (linha && larguraDoTexto(junto, 14) > largura) {
          linhas++;
          linha = palavra;
        } else {
          linha = junto;
        }
      });
      return Math.max(linhas, Math.ceil(larguraDoTexto(linha, 14) / largura));
    }

    function emPe() {
      var muitas = Boolean(dados.marcas) && rotulos.length > MUITAS_BARRAS;
      var apertado = !muitas && elemento.clientWidth / rotulos.length < LARGURA_MINIMA_DO_ROTULO;
      var maior = dados.valores.indexOf(Math.max.apply(null, dados.valores));
      var opcoes = {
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
          itemStyle: { color: COR, borderRadius: [4, 4, 0, 0] },
          label: { show: true, position: "top", color: texto, fontSize: apertado ? 11 : 14, fontWeight: 600 }
        }]
      };
      if (dados.textos) {
        opcoes.series[0].label.formatter = function (barra) {
          var escondido = muitas && barra.dataIndex !== maior && barra.dataIndex !== rotulos.length - 1;
          return escondido ? "" : dados.textos[barra.dataIndex];
        };
      }
      if (muitas) {
        // Espaço para o valor da primeira e da última barra.
        opcoes.grid.left = opcoes.grid.right = 16;
        var util = elemento.clientWidth - 32;
        // A marca começa na barra; a que passaria da borda termina nela.
        opcoes.xAxis.data = dados.marcas.map(function (marca, i) {
          var passa = (i + 0.5) * util / rotulos.length + larguraDoTexto(marca, 12) > util;
          return { value: marca, textStyle: { align: passa ? "right" : "left" } };
        });
        opcoes.xAxis.axisLabel = { interval: 0, hideOverlap: true, color: suave, fontSize: 12 };
        opcoes.series[0].labelLayout = { hideOverlap: true };
        // O valor pode cair sobre as barras vizinhas.
        opcoes.series[0].label.textBorderColor = "#FFFFFF";
        opcoes.series[0].label.textBorderWidth = 4;
      }
      grafico.setOption(opcoes, true);
    }

    function deitado() {
      var largura = elemento.clientWidth;
      var colunas = largura >= LARGURA_PARA_DUAS_COLUNAS ? dados.em_colunas || 1 : 1;
      var porColuna = largura / colunas;
      var larguraDoNome = Math.min(230, Math.floor(porColuna * 0.45));
      var larguraDoValor = 12 + Math.max.apply(null, dados.textos.map(function (t) { return larguraDoTexto(t, 14); }));
      var linhas = Math.max.apply(null, rotulos.map(function (r) {
        return linhasDoNome(r.join(" "), larguraDoNome);
      }));
      var alturaDaLinha = Math.max(32, linhas * 17 + 8);
      var altura = Math.ceil(rotulos.length / colunas) * alturaDaLinha;
      var maximo = Math.max.apply(null, dados.valores) || 1;
      var opcoes = { animation: false, textStyle: { fontFamily: fonte }, grid: [], xAxis: [], yAxis: [], series: [] };

      // Da esquerda para a direita e depois para baixo, como se lê.
      function daColuna(lista, coluna) {
        return lista.filter(function (_, i) { return i % colunas === coluna; });
      }

      for (var coluna = 0; coluna < colunas; coluna++) {
        var nomes = daColuna(rotulos, coluna);
        var textos = daColuna(dados.textos, coluna);
        opcoes.grid.push({
          left: coluna * porColuna + larguraDoNome + 8,
          width: porColuna - larguraDoNome - 8 - larguraDoValor - (coluna < colunas - 1 ? 24 : 0),
          top: 0,
          // Todas as linhas com a mesma altura, mesmo se a segunda coluna tiver uma a menos.
          height: nomes.length * alturaDaLinha,
          outerBoundsMode: "none"
        });
        opcoes.xAxis.push({ gridIndex: coluna, type: "value", min: 0, max: maximo, show: false });
        opcoes.yAxis.push({
          gridIndex: coluna,
          type: "category",
          inverse: true,
          data: nomes.map(function (r) { return r.join(" "); }),
          axisLine: { show: false },
          axisTick: { show: false },
          axisLabel: {
            interval: 0, margin: larguraDoNome + 8, align: "left", width: larguraDoNome,
            overflow: "break", color: texto, fontSize: 14, lineHeight: 17
          }
        });
        opcoes.series.push({
          type: "bar",
          xAxisIndex: coluna,
          yAxisIndex: coluna,
          data: daColuna(dados.valores, coluna),
          barWidth: 18,
          silent: true,
          itemStyle: { color: COR, borderRadius: [0, 4, 4, 0] },
          label: {
            show: true, position: "right", color: texto, fontSize: 14, fontWeight: 600,
            formatter: (function (daSerie) {
              return function (barra) { return daSerie[barra.dataIndex]; };
            })(textos)
          }
        });
      }

      elemento.style.height = altura + "px";
      grafico.resize();
      grafico.setOption(opcoes, true);
    }

    var desenhar = dados.deitado ? deitado : emPe;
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
