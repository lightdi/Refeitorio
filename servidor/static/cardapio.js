// Edição do cardápio: incluir, tirar e ordenar os itens, e avisar antes de perder mudança.
// Sem este arquivo, o formulário ainda salva o que veio do servidor.
(() => {
  "use strict";

  const formulario = document.getElementById("editar-cardapio");
  const lista = formulario.querySelector(".escolhidos");
  const molde = formulario.querySelector("template");
  const semItens = formulario.querySelector(".sem-itens");
  const anuncio = formulario.querySelector("[role=status]");
  const acrescentar = document.getElementById("acrescentar");

  const nomeDe = (linha) => linha.querySelector(".nome-do-item").textContent;
  const botao = (linha, acao) => linha.querySelector(`[data-acao=${acao}]`);

  function atualizar() {
    const linhas = [...lista.children];
    const escolhidos = new Set(linhas.map((linha) => linha.querySelector("input").value));
    linhas.forEach((linha, posicao) => {
      botao(linha, "subir").disabled = posicao === 0;
      botao(linha, "descer").disabled = posicao === linhas.length - 1;
    });
    for (const opcao of acrescentar.options) {
      opcao.hidden = opcao.disabled = escolhidos.has(opcao.value);
    }
    semItens.hidden = linhas.length > 0;
  }

  function incluir(numero, nome) {
    const linha = molde.content.firstElementChild.cloneNode(true);
    linha.querySelector("input").value = numero;
    linha.querySelector(".nome-do-item").textContent = nome;
    for (const texto of linha.querySelectorAll(".visually-hidden")) {
      texto.textContent = `${texto.textContent.trim()} ${nome}`;
    }
    lista.append(linha);
    anuncio.textContent = `${nome} incluído.`;
  }

  function mover(linha, acao) {
    if (acao === "subir") linha.previousElementSibling.before(linha);
    else linha.nextElementSibling.after(linha);
    const posicao = [...lista.children].indexOf(linha) + 1;
    anuncio.textContent = `${nomeDe(linha)} na posição ${posicao} de ${lista.children.length}.`;
  }

  function tirar(linha) {
    const vizinha = linha.nextElementSibling || linha.previousElementSibling;
    anuncio.textContent = `${nomeDe(linha)} tirado.`;
    linha.remove();
    return vizinha ? botao(vizinha, "tirar") : acrescentar;
  }

  acrescentar.addEventListener("change", () => {
    const opcao = acrescentar.selectedOptions[0];
    if (!opcao.value) return;
    incluir(opcao.value, opcao.textContent);
    acrescentar.value = "";
    atualizar();
  });

  lista.addEventListener("click", (evento) => {
    const clicado = evento.target.closest("button");
    if (!clicado) return;
    const linha = clicado.closest("li");
    const acao = clicado.dataset.acao;
    let foco = clicado;
    if (acao === "tirar") foco = tirar(linha);
    else mover(linha, acao);
    atualizar();
    // Na ponta da lista, o botão usado fica desligado e não pode ter o foco.
    if (foco.disabled) foco = botao(linha, acao === "subir" ? "descer" : "subir");
    foco.focus();
  });

  // Mudança não salva

  const retrato = () => new URLSearchParams(new FormData(formulario)).toString();
  const inicial = retrato();
  let enviando = false;

  for (const enviado of [formulario, document.getElementById("excluir-cardapio")]) {
    enviado?.addEventListener("submit", () => { enviando = true; });
  }
  // Ao voltar pelo navegador, a página pode reaparecer como estava.
  window.addEventListener("pageshow", () => { enviando = false; });
  window.addEventListener("beforeunload", (evento) => {
    const mudou = "naoSalvo" in formulario.dataset || retrato() !== inicial;
    if (mudou && !enviando) evento.preventDefault();
  });

  formulario.classList.add("com-javascript");
  atualizar();
})();
