"use strict";

// Prazos, em milissegundos.
const FECHAR_CONFIRMACAO = 10000;
const FECHAR_AVISO = 1600;
// O banco travado pode segurar a resposta por 5 s; o prazo precisa ser maior.
const PRAZO_DO_PEDIDO = 12000;
const TENTAR_DE_NOVO = 5000;
const CONFERIR = 30000;
// O segundo toque de um toque duplo cairia no que acabou de aparecer.
const IGNORAR_TOQUE = 350;

const ALUNOS_POR_PASSO = 5;
const LETRA_MINIMA_DO_CARDAPIO = 0.75; // rem

const AGUARDANDO = "Aguardando os dados do servidor";
const FALHA_NA_LISTA = "Não foi possível abrir a lista. Tentando de novo…";

const DIAS = ["Domingo", "Segunda-feira", "Terça-feira", "Quarta-feira",
  "Quinta-feira", "Sexta-feira", "Sábado"];
const MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
  "agosto", "setembro", "outubro", "novembro", "dezembro"];

const el = (id) => document.getElementById(id);
const lista = el("lista");
const trilho = el("trilho");
const marcador = el("marcador");

let hoje = null; // AAAA-MM-DD, no relógio do terminal
let versao = null; // dos dados na tela, como o terminal a informa
let semAlunos = false; // em nenhuma turma
let cursos = [];
let turmaAberta = null; // id
let cursoEscolhido = null; // curso tocado, enquanto a turma não é escolhida
let linhas = new Map(); // matrícula -> {aluno, linha}
let confirmacao = null; // {aluno, vaiComer, enviando, encerrada}
let toquesValemDesde = 0;
let fotoDoDia = null; // nome do arquivo
let acerto = null; // {hora, em}: a hora do terminal e quando ela chegou
let proximoSegundo = null;

// Pedidos ao terminal

/** Devolve {dados, resposta}. No erro, `situacao` só existe se houve resposta. */
async function pedir(endereco, opcoes) {
  const controle = new AbortController();
  const prazo = setTimeout(() => controle.abort(), PRAZO_DO_PEDIDO);
  try {
    const resposta = await fetch(endereco, Object.assign(
      { cache: "no-store", signal: controle.signal }, opcoes));
    if (!resposta.ok) {
      const corpo = await resposta.json().catch(() => null);
      const erro = new Error("O terminal recusou o pedido.");
      erro.situacao = resposta.status;
      erro.mensagem = corpo && corpo.erro;
      throw erro;
    }
    const semCorpo = opcoes && opcoes.method === "HEAD";
    return { dados: semCorpo ? null : await resposta.json(), resposta };
  } finally {
    clearTimeout(prazo);
  }
}

const buscar = async (endereco) => (await pedir(endereco)).dados;

const enviar = async (metodo, endereco, corpo) => (await pedir(endereco, {
  method: metodo,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(corpo),
})).dados;

/** Uma carga que se repete até dar certo. Só a mais nova vale. */
function criarCarga(carregar, aoFalhar) {
  let ultima = 0;
  let espera = null;
  return async function rodar() {
    const esta = ++ultima;
    clearTimeout(espera);
    try {
      const mostrar = await carregar();
      if (esta !== ultima) return false;
      mostrar();
      return true;
    } catch (erro) {
      if (esta !== ultima) return false;
      aoFalhar(erro);
      espera = setTimeout(rodar, TENTAR_DE_NOVO);
      return false;
    }
  };
}

// Espera a vez

let esperando = []; // quem quer mudar a tela e ainda não pode

/** Volta quando `ocupada` não valer mais. Quem fecha uma camada chama `liberar`. */
async function esperarEnquanto(ocupada) {
  while (ocupada()) await new Promise((pronto) => esperando.push(pronto));
}

function liberar() {
  const prontos = esperando;
  esperando = [];
  prontos.forEach((pronto) => pronto());
}

const comConfirmacaoOuAviso = () => confirmacao !== null || !el("aviso").hidden;
/** Durante o envio e o aviso a lista pode mudar: é ela que mostra o registro. */
const comPergunta = () => confirmacao !== null && !confirmacao.enviando;

// Relógio e última atualização

/**
 * A hora escrita pelo terminal, lida como se fosse UTC: assim o fuso do navegador
 * não entra na conta.
 */
function lerHora(texto) {
  return Date.parse(texto.slice(0, 19) + "Z") + 1000 * Number("0" + texto.slice(19, -6));
}

const doisDigitos = (numero) => String(numero).padStart(2, "0");

/** Conta com `performance.now()`, que não muda se ajustarem a hora do navegador. */
function mostrarHora() {
  clearTimeout(proximoSegundo);
  const agora = new Date(acerto.hora + performance.now() - acerto.em);
  el("hora").textContent = [agora.getUTCHours(), agora.getUTCMinutes(),
    agora.getUTCSeconds()].map(doisDigitos).join(":");
  proximoSegundo = setTimeout(mostrarHora, 1000 - agora.getUTCMilliseconds());
}

function mostrarMomento(cabecalhos) {
  const hora = cabecalhos.get("X-Agora");
  if (hora) {
    acerto = { hora: lerHora(hora), em: performance.now() };
    mostrarHora();
  }
  const atualizado = cabecalhos.get("X-Atualizado-Em");
  // Sem o cabeçalho, o banco falhou: fica o que já estava na tela.
  if (atualizado === null) return;
  const [, mes, dia] = atualizado.slice(0, 10).split("-");
  const quando = atualizado && `${dia}/${mes} às ${atualizado.slice(11, 16)}`;
  const falhou = cabecalhos.get("X-Ultima-Tentativa") === "falhou";
  // Num elemento próprio, para o fundo vermelho não pegar o separador.
  const texto = document.createElement("span");
  if (falhou) {
    texto.className = "nao-atualizou";
    texto.textContent = quando ? `Não atualizou. Última: ${quando}` : "Não atualizou";
  } else {
    texto.textContent = quando ? `Atualizado em ${quando}` : "Ainda não atualizado";
  }
  el("atualizado").replaceChildren(texto);
}

// Dia e versão dos dados

/** Mostra o dia e a versão novos. Devolve se algum deles mudou. */
async function conferir() {
  const { resposta } = await pedir("/", { method: "HEAD" });
  // Antes da espera: o relógio não para com a confirmação, e a hora ainda é nova.
  mostrarMomento(resposta.headers);
  await esperarEnquanto(comConfirmacaoOuAviso);
  if (resposta.redirected) {
    // A data do terminal ainda não foi confirmada.
    location.replace(resposta.url);
    return false;
  }
  const diaMudou = mostrarDia(resposta.headers.get("X-Hoje"));
  const nova = resposta.headers.get("X-Dados");
  // Sem a versão, o banco falhou: a próxima conferência tenta de novo.
  if (nova === null) return diaMudou;
  semAlunos = resposta.headers.get("X-Tem-Alunos") === "0";
  const dadosMudaram = nova !== versao;
  versao = nova;
  return diaMudou || dadosMudaram;
}

function mostrarDia(dia) {
  if (!dia || dia === hoje) return false;
  hoje = dia;
  const data = new Date(dia + "T00:00:00Z");
  const nome = DIAS[data.getUTCDay()];
  const numero = data.getUTCDate() === 1 ? "1º" : data.getUTCDate();
  el("hoje").textContent = `${nome}, ${numero} de ${MESES[data.getUTCMonth()]}`;
  el("dia").textContent = nome.replace("-feira", "");
  // Nada do dia anterior pode ficar na tela.
  limparLista("Carregando…");
  mostrarCardapio(null, "");
  return true;
}

async function acompanhar() {
  try {
    if (await conferir()) {
      carregarTurmas();
      carregarCardapio();
    } else {
      if (turmaAberta === null) carregarTurmas();
      buscarFoto();
    }
  } catch (erro) {
    if (hoje === null) mostrarRecado(FALHA_NA_LISTA);
  }
  // Sem a primeira resposta, a tela ainda está vazia: tenta logo.
  setTimeout(acompanhar, hoje === null ? TENTAR_DE_NOVO : CONFERIR);
}

// Curso e turma

const cursoDaTurma = (id) =>
  cursos.find((curso) => curso.turmas.some((turma) => turma.id === id));

const carregarTurmas = criarCarga(async () => {
  const [novos, escolha] = await Promise.all([
    buscar("/api/turmas"), buscar("/api/escolha"),
  ]);
  await esperarEnquanto(comConfirmacaoOuAviso);
  return () => {
    const cursoAntigo = cursoDaTurma(turmaAberta);
    cursos = novos;
    if (!cursoDaTurma(turmaAberta)) {
      turmaAberta = cursoAntigo ? turmaNoLugar(cursoAntigo) : escolha.turma_id;
      limparLista("Carregando…");
    }
    fecharPaineis();
    if (turmaAberta === null) {
      limparLista(AGUARDANDO);
    } else {
      carregarAlunos();
    }
  };
}, () => {
  if (!linhas.size) mostrarRecado(FALHA_NA_LISTA);
});

/** A primeira turma do mesmo curso ou, se não houver, a primeira de todas. */
function turmaNoLugar(cursoAntigo) {
  const comTurma = cursos.filter((curso) => curso.turmas.length);
  const curso = comTurma.find((um) => um.id === cursoAntigo.id) || comTurma[0];
  return curso ? curso.turmas[0].id : null;
}

function mostrarEscolha() {
  const curso = cursoEscolhido || cursoDaTurma(turmaAberta);
  const turma = curso && curso.turmas.find((uma) => uma.id === turmaAberta);
  el("curso").textContent = curso ? curso.nome : "";
  el("turma").textContent = turma ? turma.nome : curso ? "Escolha a turma" : "";
}

function fecharPaineis() {
  cursoEscolhido = null;
  for (const qual of ["curso", "turma"]) {
    el("painel-" + qual).hidden = true;
    el("abrir-" + qual).setAttribute("aria-expanded", "false");
  }
  mostrarEscolha();
}

function abrirPainel(qual, opcoes, atual, semOpcoes, aoEscolher) {
  const painel = el("painel-" + qual);
  painel.textContent = "";
  for (const opcao of opcoes) {
    const botao = document.createElement("button");
    botao.type = "button";
    botao.textContent = opcao.nome;
    botao.classList.toggle("atual", opcao === atual);
    botao.addEventListener("click", () => aoEscolher(opcao));
    painel.appendChild(botao);
  }
  if (!opcoes.length) {
    const texto = document.createElement("p");
    texto.textContent = semOpcoes;
    painel.appendChild(texto);
  }
  painel.hidden = false;
  painel.scrollTop = 0;
  el("abrir-" + qual).setAttribute("aria-expanded", "true");
}

function abrirCursos() {
  const aberto = !el("painel-curso").hidden;
  fecharPaineis();
  if (aberto) return;
  el("painel-curso").classList.toggle("duas-colunas", cursos.length > 7);
  abrirPainel("curso", cursos, cursoDaTurma(turmaAberta), "Nenhum curso cadastrado.",
    (curso) => {
      fecharPaineis();
      abrirTurmas(curso);
    });
}

function abrirTurmas(curso) {
  cursoEscolhido = curso || null;
  mostrarEscolha();
  const turmas = curso ? curso.turmas : [];
  abrirPainel("turma", turmas, turmas.find((turma) => turma.id === turmaAberta),
    curso ? "Este curso não tem turma. Escolha outro." : "Escolha o curso primeiro.",
    (turma) => escolherTurma(turma.id));
}

function escolherTurma(id) {
  const mudou = id !== turmaAberta;
  turmaAberta = id;
  fecharPaineis();
  ignorarToqueDuplo();
  if (mudou) {
    limparLista("Carregando…");
    // Só serve para reabrir nesta turma ao ligar: se falhar, nada se perde.
    enviar("PUT", "/api/escolha", { turma_id: id }).catch(() => {});
  }
  lista.scrollTop = 0;
  carregarAlunos();
}

// Lista de alunos

const carregarAlunos = criarCarga(async () => {
  const alunos = await buscar(`/api/turmas/${turmaAberta}/alunos`);
  await esperarEnquanto(comPergunta);
  return () => mostrarAlunos(alunos);
}, (erro) => {
  if (erro.situacao === 404) {
    // A turma saiu do cadastro.
    carregarTurmas();
  } else if (!linhas.size) {
    mostrarRecado(FALHA_NA_LISTA);
  }
});

function mostrarRecado(texto) {
  el("recado").textContent = texto;
  el("recado").hidden = !texto;
}

function limparLista(recado) {
  linhas = new Map();
  lista.textContent = "";
  mostrarRecado(recado);
  mostrarRolagem();
}

function criarLinha(aluno) {
  const linha = el("modelo-linha").content.firstElementChild.cloneNode(true);
  linha.querySelector(".almocar").addEventListener(
    "click", () => abrirConfirmacao(aluno.matricula, true));
  linha.querySelector(".desfazer").addEventListener(
    "click", () => abrirConfirmacao(aluno.matricula, false));
  return linha;
}

function preencherLinha(linha, aluno) {
  linha.querySelector(".nome").textContent = aluno.nome;
  linha.querySelector(".final").textContent = textoDaMatricula(aluno);
  linha.querySelector(".almocar").setAttribute("aria-label", aluno.nome + ": almoçar");
  linha.querySelector(".desfazer").setAttribute("aria-label", aluno.nome + ": desfazer");
  linha.classList.toggle("registrado", aluno.registrado);
}

const textoDaMatricula = (aluno) => "Matrícula final " + aluno.final;

/** Reaproveita as linhas que já existem e move só as que mudaram de lugar. */
function mostrarAlunos(alunos) {
  const antigas = linhas;
  linhas = new Map();
  for (const aluno of alunos) {
    const antiga = antigas.get(aluno.matricula);
    const linha = antiga ? antiga.linha : criarLinha(aluno);
    if (!antiga || antiga.aluno.registrado !== aluno.registrado
        || antiga.aluno.nome !== aluno.nome) {
      preencherLinha(linha, aluno);
    }
    antigas.delete(aluno.matricula);
    linhas.set(aluno.matricula, { aluno, linha });
  }
  antigas.forEach((sobra) => sobra.linha.remove());
  // De trás para a frente, quem registrou é a única linha a mudar de lugar.
  let seguinte = null;
  for (const { linha } of Array.from(linhas.values()).reverse()) {
    if (linha.parentNode !== lista || linha.nextElementSibling !== seguinte) {
      lista.insertBefore(linha, seguinte);
    }
    seguinte = linha;
  }
  mostrarRecado(alunos.length ? "" : semAlunos ? AGUARDANDO : "Nenhum aluno nesta turma.");
  mostrarRolagem();
}

// Rolagem

function medirRolagem() {
  const sobra = lista.scrollHeight - lista.clientHeight;
  return { sobra, curso: trilho.clientHeight - marcador.offsetHeight };
}

function mostrarRolagem() {
  marcador.hidden = lista.scrollHeight <= lista.clientHeight;
  marcador.style.height = 100 * lista.clientHeight / lista.scrollHeight + "%";
  moverMarcador();
}

function moverMarcador() {
  const { sobra, curso } = medirRolagem();
  const posicao = sobra > 0 ? Math.min(1, lista.scrollTop / sobra) : 0;
  marcador.style.transform = `translateY(${posicao * curso}px)`;
  el("subir").classList.toggle("no-limite", lista.scrollTop < 1);
  el("descer").classList.toggle("no-limite", lista.scrollTop > sobra - 1);
}

function rolarAlunos(quantos) {
  const [primeira, segunda] = lista.children;
  if (!segunda) return;
  const passo = segunda.getBoundingClientRect().top - primeira.getBoundingClientRect().top;
  lista.scrollTop += quantos * passo;
}

let pegada = null; // distância entre o ponteiro e o topo do marcador

function pegarBarra(evento) {
  if (evento.button !== 0 || marcador.hidden) return;
  const area = marcador.getBoundingClientRect();
  const noMarcador = evento.clientY >= area.top && evento.clientY <= area.bottom;
  pegada = noMarcador ? evento.clientY - area.top : area.height / 2;
  trilho.setPointerCapture(evento.pointerId);
  arrastarBarra(evento);
}

function arrastarBarra(evento) {
  if (pegada === null) return;
  const { sobra, curso } = medirRolagem();
  const topo = evento.clientY - pegada - trilho.getBoundingClientRect().top;
  lista.scrollTop = curso > 0 ? topo / curso * sobra : 0;
}

function soltarBarra() {
  pegada = null;
}

// Cardápio

const carregarCardapio = criarCarga(async () => {
  const cardapio = await buscar("/api/cardapio");
  await esperarEnquanto(comConfirmacaoOuAviso);
  return () => mostrarCardapio(cardapio, "Cardápio não cadastrado");
}, () => {
  // Com itens na tela, eles são do dia: ficam até a próxima tentativa.
  if (el("pratos").hidden) {
    mostrarCardapio(null, "Não foi possível abrir o cardápio. Tentando de novo…");
  }
});

function mostrarCardapio(cardapio, recado) {
  const itens = cardapio ? cardapio.itens : [];
  const pratos = el("pratos");
  pratos.textContent = "";
  for (const item of itens) {
    const linha = document.createElement("li");
    linha.textContent = item;
    pratos.appendChild(linha);
  }
  pratos.hidden = !itens.length;
  el("ressalva").hidden = !itens.length;
  el("sem-cardapio").hidden = itens.length > 0;
  el("sem-cardapio").textContent = recado;
  const foto = cardapio && cardapio.foto;
  if (foto !== fotoDoDia) {
    fotoDoDia = foto;
    el("foto").hidden = true;
    el("foto").removeAttribute("src");
  }
  buscarFoto();
  ajustarCardapio();
}

/** Só aparece depois de abrir. Enquanto falta, cada conferência tenta de novo. */
function buscarFoto() {
  if (fotoDoDia && el("foto").hidden) {
    el("foto").src = "/fotos/" + encodeURIComponent(fotoDoDia);
  }
}

/** Se os itens não cabem, diminui a letra e, por último, tira a foto. */
function ajustarCardapio() {
  const pratos = el("pratos");
  const naoCabe = () => pratos.scrollHeight > pratos.clientHeight;
  let letra = 1.25;
  pratos.style.fontSize = "";
  el("foto").classList.remove("sem-espaco");
  while (naoCabe() && letra > LETRA_MINIMA_DO_CARDAPIO) {
    letra -= 0.0625;
    pratos.style.fontSize = letra + "rem";
  }
  el("foto").classList.toggle("sem-espaco", naoCabe());
}

// Confirmação e registro

let fecharDepois = null;

function abrirConfirmacao(matricula, vaiComer) {
  const { aluno } = linhas.get(matricula);
  confirmacao = { aluno, vaiComer, enviando: false, encerrada: false };
  el("nome-escolhido").textContent = aluno.nome;
  el("matricula-escolhida").textContent = textoDaMatricula(aluno);
  el("pergunta").textContent = vaiComer
    ? "Você vai almoçar hoje?" : "Desfazer o registro de hoje?";
  el("confirmar").classList.toggle("vermelho", !vaiComer);
  prepararConfirmacao("");
  el("confirmacao").hidden = false;
  ignorarToqueDuplo();
}

/** Deixa os botões prontos e recomeça a contagem para fechar. */
function prepararConfirmacao(erro) {
  confirmacao.enviando = false;
  el("erro").textContent = erro;
  el("erro").hidden = !erro;
  el("voltar").disabled = false;
  el("confirmar").disabled = false;
  el("confirmar").hidden = confirmacao.encerrada;
  el("confirmar").textContent = confirmacao.vaiComer ? "Sim, vou almoçar" : "Sim, desfazer";
  clearTimeout(fecharDepois);
  fecharDepois = setTimeout(fecharConfirmacao, FECHAR_CONFIRMACAO);
}

function fecharConfirmacao() {
  clearTimeout(fecharDepois);
  confirmacao = null;
  el("confirmacao").hidden = true;
  liberar();
}

async function confirmar() {
  if (!confirmacao || confirmacao.enviando) return;
  const { aluno, vaiComer } = confirmacao;
  confirmacao.enviando = true;
  clearTimeout(fecharDepois);
  el("erro").hidden = true;
  el("voltar").disabled = true;
  el("confirmar").disabled = true;
  el("confirmar").textContent = vaiComer ? "Registrando…" : "Desfazendo…";

  try {
    await enviar("POST", "/api/registros", {
      matricula: aluno.matricula, vai_comer: vaiComer,
    });
  } catch (erro) {
    await tratarFalha(erro, aluno, vaiComer);
    return;
  }
  // A linha muda já; a carga seguinte a põe no lugar certo.
  const atual = linhas.get(aluno.matricula);
  if (atual) {
    atual.aluno = Object.assign({}, atual.aluno, { registrado: vaiComer });
    preencherLinha(atual.linha, atual.aluno);
  }
  concluir(vaiComer ? "Registrado" : "Desfeito",
    vaiComer ? "Bom almoço!" : "Seu registro de hoje foi desfeito.");
  carregarAlunos();
}

async function tratarFalha(erro, aluno, vaiComer) {
  const recusado = Boolean(erro.situacao);
  if (!recusado) {
    // Sem resposta, o registro pode ter sido gravado: quem sabe é a lista.
    const conferida = await carregarAlunos();
    const atual = linhas.get(aluno.matricula);
    if (conferida && atual && atual.aluno.registrado === vaiComer) {
      concluir("Tudo certo", vaiComer
        ? "Seu almoço já está na lista." : "Seu registro de hoje foi desfeito.");
      return;
    }
  }
  // 404 e 409: tentar de novo não resolve, e a mensagem do terminal diz por quê.
  confirmacao.encerrada = erro.situacao === 404 || erro.situacao === 409;
  prepararConfirmacao((confirmacao.encerrada && erro.mensagem) || (vaiComer
    ? "Não foi possível registrar. Tente de novo."
    : "Não foi possível desfazer. Tente de novo."));
  if (recusado) carregarAlunos();
}

function concluir(titulo, texto) {
  fecharConfirmacao();
  lista.scrollTop = 0;
  el("aviso-titulo").textContent = titulo;
  el("aviso-texto").textContent = texto;
  el("aviso").hidden = false;
  setTimeout(() => {
    el("aviso").hidden = true;
    liberar();
  }, FECHAR_AVISO);
}

// Toques

function ignorarToqueDuplo() {
  toquesValemDesde = performance.now() + IGNORAR_TOQUE;
}

/** Vê o toque antes de qualquer botão. */
function filtrarToque(evento) {
  if (performance.now() < toquesValemDesde) {
    evento.stopPropagation();
    return;
  }
  const painelAberto = !el("painel-curso").hidden || !el("painel-turma").hidden;
  if (painelAberto && !evento.target.closest(".escolha")) {
    // Tocar fora só fecha o painel, sem acionar o que está embaixo.
    evento.stopPropagation();
    fecharPaineis();
  }
}

document.addEventListener("click", filtrarToque, true);
document.addEventListener("contextmenu", (evento) => evento.preventDefault());
document.addEventListener("dragstart", (evento) => evento.preventDefault());

el("abrir-curso").addEventListener("click", abrirCursos);
el("abrir-turma").addEventListener("click", () => {
  const aberto = !el("painel-turma").hidden;
  fecharPaineis();
  if (!aberto) abrirTurmas(cursoDaTurma(turmaAberta));
});
el("subir").addEventListener("click", () => rolarAlunos(-ALUNOS_POR_PASSO));
el("descer").addEventListener("click", () => rolarAlunos(ALUNOS_POR_PASSO));
trilho.addEventListener("pointerdown", pegarBarra);
trilho.addEventListener("pointermove", arrastarBarra);
trilho.addEventListener("pointerup", soltarBarra);
trilho.addEventListener("pointercancel", soltarBarra);
lista.addEventListener("scroll", moverMarcador, { passive: true });
el("voltar").addEventListener("click", fecharConfirmacao);
el("confirmar").addEventListener("click", confirmar);
el("foto").addEventListener("load", () => {
  el("foto").hidden = false;
  ajustarCardapio();
});
window.addEventListener("resize", () => {
  mostrarRolagem();
  ajustarCardapio();
});

mostrarRolagem();
acompanhar();
