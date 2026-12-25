"use strict";

// Prazos, em milissegundos.
// O ajuste espera até 30 s pelo script, e o banco travado, mais 5 s por consulta.
const PRAZO_DO_PEDIDO = 50000;
const CONFERIR_DE_NOVO = 10000;
const TENTAR_DE_NOVO = 5000;
// Ao abrir, a rotina de sincronização tem este tempo para achar a data sozinha.
const PROCURAR_ATE = 30000;
const CONFERIR_PROCURANDO = 1000;
// O segundo toque de um toque duplo cairia no que acabou de aparecer.
const IGNORAR_TOQUE = 350;
const SEGURAR = 500;
const REPETIR = 110;

const DIAS = ["domingo", "segunda-feira", "terça-feira", "quarta-feira",
  "quinta-feira", "sexta-feira", "sábado"];
const MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
  "agosto", "setembro", "outubro", "novembro", "dezembro"];
const MINUTO = 60000;

const el = (id) => document.getElementById(id);
const doisDigitos = (numero) => String(numero).padStart(2, "0");

let situacao = null; // resposta de /api/relogio
let lidaEm = 0; // performance.now() de quando ela chegou
let escolha = null; // {dia, mes, ano, hora, minuto}, com mes de 1 a 12
let ocupado = false;
let procurando = false; // ainda não perguntou, à espera da internet
let recusado = null; // {endereco, corpo} do pedido que espera a segunda confirmação
let proximaLeitura = null;
let toquesValemDesde = 0;

// Datas
// O terminal responde na hora de Fortaleza. Ela é guardada como se fosse UTC, para
// o fuso do navegador não mudar nada.

const lerData = (texto) => new Date(texto.slice(0, 19) + "Z");

const agora = () => new Date(
  lerData(situacao.agora).getTime() + performance.now() - lidaEm);

const escreverDia = (data) => `${DIAS[data.getUTCDay()]}, `
  + `${data.getUTCDate() === 1 ? "1º" : data.getUTCDate()} de ${MESES[data.getUTCMonth()]}`;

const escreverHora = (data) =>
  `${doisDigitos(data.getUTCHours())}:${doisDigitos(data.getUTCMinutes())}`;

const escreverCompleta = (data) =>
  `${escreverDia(data)} de ${data.getUTCFullYear()}, ${escreverHora(data)}`;

const escreverCurta = (data) => `${doisDigitos(data.getUTCDate())}/`
  + `${doisDigitos(data.getUTCMonth() + 1)}/${data.getUTCFullYear()}`;

const diasNoMes = (ano, mes) => new Date(Date.UTC(ano, mes, 0)).getUTCDate();

// Pedidos ao terminal

/** No erro, `corpo` só existe se o terminal respondeu. */
async function pedir(endereco, corpo) {
  const controle = new AbortController();
  const prazo = setTimeout(() => controle.abort(), PRAZO_DO_PEDIDO);
  const opcoes = { cache: "no-store", signal: controle.signal };
  if (corpo) {
    Object.assign(opcoes, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corpo),
    });
  }
  try {
    const resposta = await fetch(endereco, opcoes);
    const dados = await resposta.json();
    if (!resposta.ok) {
      const erro = new Error("O terminal recusou o pedido.");
      erro.corpo = dados;
      throw erro;
    }
    return dados;
  } finally {
    clearTimeout(prazo);
  }
}

const mensagemDe = (erro) =>
  (erro.corpo && erro.corpo.erro) || "O terminal não respondeu. Tente de novo.";

/** Lê a hora do aparelho de tempo em tempo; entre uma e outra, a tela conta. */
async function lerSituacao() {
  clearTimeout(proximaLeitura);
  let espera = CONFERIR_DE_NOVO;
  try {
    const nova = await pedir("/api/relogio");
    // Uma leitura feita antes do ajuste não vale mais.
    if (!ocupado) receber(nova);
    if (procurando) espera = CONFERIR_PROCURANDO;
  } catch (erro) {
    espera = TENTAR_DE_NOVO;
    if (!situacao) {
      el("espera").textContent = "Não foi possível ler a data do aparelho. Tentando de novo…";
    }
  }
  clearTimeout(proximaLeitura);
  proximaLeitura = setTimeout(lerSituacao, espera);
}

function receber(nova) {
  const primeira = !situacao;
  situacao = nova;
  lidaEm = performance.now();
  if (nova.confirmado) {
    location.replace("/");
    return;
  }
  if (primeira) procurarOuPerguntar();
  mostrarAgora();
}

// Procurar a internet

function procurarOuPerguntar() {
  // Conta desde que a tela abriu, e não desde a primeira resposta.
  const resta = PROCURAR_ATE - performance.now();
  procurando = situacao.procurando && resta > 0;
  mostrar(procurando ? "procurando" : "conferir");
  if (procurando) setTimeout(perguntar, resta);
}

function perguntar() {
  if (!procurando) return;
  procurando = false;
  mostrar("conferir");
}

// Conferir

function mostrar(qual) {
  el("espera").hidden = true;
  el("procurando").hidden = qual !== "procurando";
  el("conferir").hidden = qual !== "conferir";
  el("ajustar").hidden = qual !== "ajustar";
  mostrarErro("");
  ignorarToqueDuplo();
}

function mostrarErro(texto) {
  for (const id of ["erro-conferir", "erro-ajustar"]) {
    el(id).textContent = texto;
    el(id).hidden = !texto;
  }
}

function mostrarAgora() {
  if (!situacao) return;
  const data = agora();
  const pode = situacao.pode_confirmar;
  el("chamada").textContent = pode ? "Hoje é"
    : "A data do aparelho está errada. Aperte Ajustar para corrigir.";
  el("dia").textContent = escreverDia(data);
  el("hora").textContent =
    `de ${data.getUTCFullYear()}, ${escreverHora(data)}${pode ? "?" : ""}`;
  el("esta-certo").hidden = !pode;
  el("abrir-ajuste").classList.toggle("unico", !pode);
}

function ocupar(sim) {
  ocupado = sim;
  for (const id of ["abrir-ajuste", "esta-certo", "voltar", "salvar"]) {
    el(id).disabled = sim;
  }
  el("esta-certo").textContent = sim ? "Confirmando…" : "Está certo";
  el("salvar").textContent = sim ? "Ajustando…" : "Salvar data e hora";
}

/** Envia e, se der certo, vai para a tela do aluno. */
async function enviar(endereco, corpo) {
  if (ocupado) return;
  mostrarErro("");
  ocupar(true);
  try {
    receber(await pedir(endereco, corpo));
  } catch (erro) {
    ocupar(false);
    if (erro.corpo && erro.corpo.precisa_confirmar) {
      recusado = { endereco, corpo };
      abrirVolta(erro.corpo);
      return;
    }
    mostrarErro(mensagemDe(erro));
    // Sem resposta, pode ter dado certo: a leitura mostra.
    lerSituacao();
  }
}

// Ajustar

const CAMPOS = [
  { chave: "dia", nome: "Dia", menor: () => 1, maior: () => diasNoMes(escolha.ano, escolha.mes) },
  { chave: "mes", nome: "Mês", menor: () => 1, maior: () => 12, escrever: (mes) => MESES[mes - 1] },
  { chave: "ano", nome: "Ano", menor: () => 2000, maior: () => 2099 },
  { chave: "hora", nome: "Hora", menor: () => 0, maior: () => 23, escrever: doisDigitos },
  { chave: "minuto", nome: "Minuto", menor: () => 0, maior: () => 59, escrever: doisDigitos },
];

function abrirAjuste() {
  let data = agora();
  if (!situacao.pode_confirmar) {
    // Arredonda para cima: o mesmo minuto da mínima já contaria como voltar.
    const minima = lerData(situacao.minima);
    data = new Date(Math.ceil(minima.getTime() / MINUTO) * MINUTO);
  }
  escolha = {
    dia: data.getUTCDate(), mes: data.getUTCMonth() + 1, ano: data.getUTCFullYear(),
    hora: data.getUTCHours(), minuto: data.getUTCMinutes(),
  };
  mostrarEscolha();
  mostrar("ajustar");
}

const dataEscolhida = () => new Date(Date.UTC(
  escolha.ano, escolha.mes - 1, escolha.dia, escolha.hora, escolha.minuto));

function mostrarEscolha() {
  el("escolhida").textContent = escreverCompleta(dataEscolhida());
  for (const { chave, valor, escrever } of CAMPOS) {
    valor.textContent = escrever ? escrever(escolha[chave]) : escolha[chave];
  }
}

/** Depois do último vem o primeiro, sem mexer nos outros campos. */
function mudarCampo(campo, passo) {
  const menor = campo.menor();
  const quantos = campo.maior() - menor + 1;
  escolha[campo.chave] =
    (escolha[campo.chave] - menor + passo + quantos) % quantos + menor;
  // 31 de janeiro, com um mês a mais, vira o último dia de fevereiro.
  escolha.dia = Math.min(escolha.dia, diasNoMes(escolha.ano, escolha.mes));
  mostrarErro("");
  mostrarEscolha();
}

let repeticao = null;

function pararDeRepetir() {
  clearTimeout(repeticao);
}

/** Um toque muda um; segurar continua mudando. */
function ligarPasso(botao, campo, passo, rotulo) {
  botao.setAttribute("aria-label", rotulo);
  const repetir = () => {
    mudarCampo(campo, passo);
    repeticao = setTimeout(repetir, REPETIR);
  };
  botao.addEventListener("pointerdown", (evento) => {
    if (evento.button !== 0 || ocupado || performance.now() < toquesValemDesde) return;
    pararDeRepetir();
    mudarCampo(campo, passo);
    repeticao = setTimeout(repetir, SEGURAR);
  });
  for (const fim of ["pointerup", "pointercancel", "pointerleave"]) {
    botao.addEventListener(fim, pararDeRepetir);
  }
}

function criarCampos() {
  for (const campo of CAMPOS) {
    const caixa = el("modelo-campo").content.firstElementChild.cloneNode(true);
    caixa.classList.add("campo-" + campo.chave);
    caixa.querySelector(".campo-nome").textContent = campo.nome;
    campo.valor = caixa.querySelector(".campo-valor");
    ligarPasso(caixa.querySelector(".mais"), campo, 1, campo.nome + ": mais");
    ligarPasso(caixa.querySelector(".menos"), campo, -1, campo.nome + ": menos");
    el("campos").appendChild(caixa);
  }
}

function salvar() {
  const nova = `${escolha.ano}-${doisDigitos(escolha.mes)}-${doisDigitos(escolha.dia)}`
    + `T${doisDigitos(escolha.hora)}:${doisDigitos(escolha.minuto)}`;
  enviar("/api/relogio/ajustar", { nova });
}

// Segunda confirmação: ao voltar a data ou depois de uma parada longa

const CONFIRMACOES = {
  volta: { campo: "confirmar_volta", aviso: "já foi usado até" },
  parada_longa: { campo: "confirmar_parada", aviso: "não é usado desde" },
};

const ajustando = () => !el("ajustar").hidden;

function abrirVolta({ motivo, ate }) {
  const { campo, aviso } = CONFIRMACOES[motivo];
  recusado.corpo = { ...recusado.corpo, [campo]: true };
  const limite = lerData(ate);
  const data = ajustando() ? dataEscolhida() : agora();
  const mesmoDia = escreverCurta(limite) === escreverCurta(data);
  // No mesmo dia, só a hora explica o aviso.
  const quando = escreverCurta(limite) + (mesmoDia ? `, às ${escreverHora(limite)}` : "");
  el("data-volta").textContent = escreverCompleta(data);
  el("aviso-volta").textContent =
    `Este terminal ${aviso} ${quando}. A data de hoje está certa mesmo?`;
  el("volta").hidden = false;
  ignorarToqueDuplo();
}

function fecharVolta() {
  el("volta").hidden = true;
  ignorarToqueDuplo();
}

// Toques

function ignorarToqueDuplo() {
  toquesValemDesde = performance.now() + IGNORAR_TOQUE;
}

document.addEventListener("click", (evento) => {
  if (performance.now() < toquesValemDesde) evento.stopPropagation();
}, true);
document.addEventListener("contextmenu", (evento) => evento.preventDefault());
document.addEventListener("dragstart", (evento) => evento.preventDefault());

el("nao-esperar").addEventListener("click", perguntar);
el("esta-certo").addEventListener("click", () => enviar("/api/relogio/confirmar", {}));
el("abrir-ajuste").addEventListener("click", abrirAjuste);
el("voltar").addEventListener("click", () => mostrar("conferir"));
el("salvar").addEventListener("click", salvar);
el("corrigir").addEventListener("click", () => {
  fecharVolta();
  // Quem veio do "Está certo" ainda não abriu o ajuste.
  if (!ajustando()) abrirAjuste();
});
el("confirmar-volta").addEventListener("click", () => {
  fecharVolta();
  enviar(recusado.endereco, recusado.corpo);
});

criarCampos();
setInterval(mostrarAgora, 1000);
lerSituacao();
