"use strict";

(function () {
  const INTERVALO_ATUALIZACAO_MS = 2000;
  const TEMPO_LIMITE_REQUISICAO_MS = 5000;
  const DURACAO_FAIXA_RECONECTADO_MS = 5000;
  const TITULO_BASE = document.title;

  const el = {};

  let ultimoEstado = null;
  let horaUltimoEstado = null;
  let atualizando = false;

  let brokerConectadoAntes = null;
  let temporizadorReconectado = null;

  let assinaturaEventos = null;

  function criar(tag, classe, texto) {
    const elemento = document.createElement(tag);
    if (classe) elemento.className = classe;
    if (texto !== undefined && texto !== null) elemento.textContent = String(texto);
    return elemento;
  }

  function ehNumero(valor) {
    return typeof valor === "number" && Number.isFinite(valor);
  }

  function formatarNumero(valor, casas) {
    return valor.toLocaleString("pt-BR", {
      minimumFractionDigits: casas,
      maximumFractionDigits: casas,
    });
  }

  function plural(n, singular, pluralTexto) {
    return n === 1 ? singular : pluralTexto;
  }

  function horaLocal(data) {
    return data.toLocaleTimeString("pt-BR", { hour12: false });
  }

  function mostrarMensagem(elemento, texto, tipo) {
    elemento.textContent = texto;
    elemento.classList.toggle("mensagem-erro", tipo === "erro");
    elemento.classList.toggle("mensagem-sucesso", tipo === "sucesso");
  }

  function limparMensagem(elemento) {
    mostrarMensagem(elemento, "", null);
  }

  async function requisitarJson(url, opcoes) {
    const controle = new AbortController();
    const temporizador = setTimeout(() => controle.abort(), TEMPO_LIMITE_REQUISICAO_MS);
    try {
      let resposta;
      try {
        resposta = await fetch(url, Object.assign({ cache: "no-store", signal: controle.signal }, opcoes));
      } catch (erro) {
        if (erro.name === "AbortError") {
          throw new Error("O servidor do dashboard não respondeu a tempo.");
        }
        throw new Error("Não foi possível se comunicar com o servidor do dashboard.");
      }

      let dados;
      try {
        dados = await resposta.json();
      } catch (erro) {
        throw new Error(`Resposta inválida do servidor (HTTP ${resposta.status}).`);
      }
      return { resposta, dados };
    } finally {
      clearTimeout(temporizador);
    }
  }

  function erroDaResposta(resposta, dados) {
    if (dados && typeof dados.erro === "string" && dados.erro) {
      return new Error(dados.erro);
    }
    return new Error(`O servidor respondeu com erro (HTTP ${resposta.status}).`);
  }

  function validarEstado(dados) {
    const valido =
      dados !== null &&
      typeof dados === "object" &&
      Array.isArray(dados.maquinas) &&
      dados.broker !== null &&
      typeof dados.broker === "object" &&
      dados.contadores !== null &&
      typeof dados.contadores === "object";
    if (!valido) {
      throw new Error("Resposta do servidor fora do formato esperado.");
    }
  }

  async function atualizar() {
    if (atualizando) return;
    atualizando = true;
    try {
      const { resposta, dados } = await requisitarJson("/api/estado");
      if (!resposta.ok || (dados && dados.ok === false)) {
        throw erroDaResposta(resposta, dados);
      }
      validarEstado(dados);

      ultimoEstado = dados;
      horaUltimoEstado = new Date();
      el.bannerServidor.hidden = true;
      aplicarEstado(dados);
    } catch (erro) {
      mostrarFalhaServidor(erro);
      console.error("Falha ao consultar /api/estado:", erro);
    } finally {
      atualizando = false;
    }
  }

  function aplicarEstado(estado) {
    atualizarResumo(estado);
    atualizarFaixaBroker(estado.broker);
    atualizarAlertaIndisponiveis(estado);
    renderizar();
    atualizarEventos(Array.isArray(estado.eventos) ? estado.eventos : []);
    sincronizarCampo(el.campoFiltro, estado.filtro);
    sincronizarCampo(el.campoHost, estado.broker.host);
    sincronizarCampo(el.campoPorta, estado.broker.porta);
  }

  function mostrarFalhaServidor(erro) {
    let detalhe = erro.message;
    if (horaUltimoEstado) {
      detalhe += ` Exibindo os dados recebidos às ${horaLocal(horaUltimoEstado)}.`;
    }
    detalhe += " Nova tentativa a cada 2 s.";
    el.bannerServidor.querySelector(".faixa-detalhe").textContent = detalhe;
    el.bannerServidor.hidden = false;
  }

  function formatarHoraServidor(iso) {
    const partes = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2}:\d{2})/.exec(String(iso || ""));
    if (!partes) return { hora: iso ? String(iso) : "---", data: "" };
    return { hora: partes[4], data: `${partes[3]}/${partes[2]}/${partes[1]}` };
  }

  function atualizarResumo(estado) {
    const broker = estado.broker;
    el.resumoBroker.textContent = broker.conectado ? "Conectado" : "Desconectado";
    el.resumoBroker.classList.toggle("estado-ok", Boolean(broker.conectado));
    el.resumoBroker.classList.toggle("estado-alerta", !broker.conectado);
    el.resumoBrokerEndereco.textContent = `${broker.host}:${broker.porta}`;

    el.resumoFiltro.textContent = estado.filtro || "---";

    const total = estado.maquinas.length;
    const indisponiveis = estado.maquinas.filter((m) => m.status === "indisponivel").length;
    el.resumoMaquinas.textContent = String(total);
    const limite = ehNumero(estado.timeout_agente) ? ` · limite ${formatarNumero(estado.timeout_agente, 0)} s` : "";
    el.resumoTimeout.textContent =
      `${total - indisponiveis} online, ${indisponiveis} ${plural(indisponiveis, "indisponível", "indisponíveis")}${limite}`;

    const recebidas = estado.contadores.recebidas;
    const descartadas = estado.contadores.descartadas;
    el.resumoRecebidas.textContent = ehNumero(recebidas)
      ? `${formatarNumero(recebidas, 0)} ${plural(recebidas, "recebida", "recebidas")}`
      : "---";
    el.resumoDescartadas.textContent = ehNumero(descartadas)
      ? `${formatarNumero(descartadas, 0)} ${plural(descartadas, "descartada", "descartadas")}`
      : "";

    const hora = formatarHoraServidor(estado.servidor_hora);
    el.resumoHora.textContent = hora.hora;
    el.resumoData.textContent = hora.data;
  }

  function exibirFaixaBroker(tipo, titulo, detalhe) {
    const faixa = el.bannerBroker;
    faixa.classList.toggle("faixa-ambar", tipo === "desconectado");
    faixa.classList.toggle("faixa-verde", tipo === "reconectado");
    faixa.querySelector(".faixa-titulo").textContent = titulo;
    faixa.querySelector(".faixa-detalhe").textContent = detalhe;
    faixa.hidden = false;
  }

  function cancelarFaixaReconectado() {
    if (temporizadorReconectado !== null) {
      clearTimeout(temporizadorReconectado);
      temporizadorReconectado = null;
    }
  }

  function atualizarFaixaBroker(broker) {
    const endereco = `${broker.host}:${broker.porta}`;

    if (!broker.conectado) {
      cancelarFaixaReconectado();
      const motivo = broker.erro ? String(broker.erro) : "Aguardando a conexão com o broker.";
      exibirFaixaBroker("desconectado", `Broker MQTT desconectado (${endereco}).`, motivo);
      brokerConectadoAntes = false;
      return;
    }

    if (brokerConectadoAntes === false) {
      cancelarFaixaReconectado();
      exibirFaixaBroker("reconectado", "Broker reconectado.", `Conexão restabelecida com ${endereco}.`);
      temporizadorReconectado = setTimeout(() => {
        el.bannerBroker.hidden = true;
        temporizadorReconectado = null;
      }, DURACAO_FAIXA_RECONECTADO_MS);
    } else if (temporizadorReconectado === null) {
      el.bannerBroker.hidden = true;
    }
    brokerConectadoAntes = true;
  }

  function atualizarAlertaIndisponiveis(estado) {
    const faixa = el.bannerIndisponiveis;

    if (!estado.broker.conectado) {
      faixa.hidden = true;
      document.title = `(!) Broker desconectado - ${TITULO_BASE}`;
      return;
    }

    const nomes = estado.maquinas
      .filter((m) => m.status === "indisponivel")
      .map((m) => String(m.id_maquina));

    if (nomes.length === 0) {
      faixa.hidden = true;
      document.title = TITULO_BASE;
      return;
    }

    const rotulo = plural(nomes.length, "indisponível", "indisponíveis");
    let detalhe = nomes.join(", ");
    if (ehNumero(estado.timeout_agente)) {
      detalhe += ` (sem publicar há mais de ${formatarNumero(estado.timeout_agente, 0)} s)`;
    }
    faixa.querySelector(".faixa-titulo").textContent =
      `${nomes.length} ${plural(nomes.length, "máquina", "máquinas")} ${rotulo}:`;
    faixa.querySelector(".faixa-detalhe").textContent = detalhe;
    faixa.hidden = false;
    document.title = `(!) ${nomes.length} ${rotulo} - ${TITULO_BASE}`;
  }

  function criarBarra(percentual, rotulo) {
    const limitado = Math.min(100, Math.max(0, percentual));
    const barra = criar("div", "barra");
    barra.setAttribute("role", "progressbar");
    barra.setAttribute("aria-label", rotulo);
    barra.setAttribute("aria-valuemin", "0");
    barra.setAttribute("aria-valuemax", "100");
    barra.setAttribute("aria-valuenow", limitado.toFixed(1));

    const preenchimento = criar("div", "barra-preenchimento");
    if (limitado >= 90) preenchimento.classList.add("nivel-critico");
    else if (limitado >= 75) preenchimento.classList.add("nivel-alto");
    preenchimento.style.width = `${limitado}%`;
    barra.appendChild(preenchimento);
    return barra;
  }

  function celulaVazia() {
    const td = criar("td", "col-metrica");
    td.appendChild(criar("span", "metrica-texto metrica-vazia", "---"));
    return td;
  }

  function celulaCpu(cpu) {
    if (!cpu || !ehNumero(cpu.valor)) return celulaVazia();
    const td = criar("td", "col-metrica");
    td.appendChild(criar("span", "metrica-texto", `${formatarNumero(cpu.valor, 1)}%`));
    td.appendChild(criarBarra(cpu.valor, "Uso de CPU"));
    return td;
  }

  function celulaMemoria(memoria) {
    if (!memoria || !ehNumero(memoria.valor)) return celulaVazia();
    const td = criar("td", "col-metrica");
    const unidade = memoria.unidade ? ` ${memoria.unidade}` : "";
    const percentual = ehNumero(memoria.percentual) ? `${formatarNumero(memoria.percentual, 1)}%` : "---";
    td.appendChild(criar("span", "metrica-texto", `${formatarNumero(memoria.valor, 0)}${unidade} · ${percentual}`));
    if (ehNumero(memoria.percentual)) {
      td.appendChild(criarBarra(memoria.percentual, "Uso de memória"));
    }
    return td;
  }

  function descreverSituacao(maquina, brokerConectado, timeout) {
    const segundos = ehNumero(maquina.segundos_sem_dados) ? maquina.segundos_sem_dados : null;
    const ha = segundos === null ? "---" : `${formatarNumero(segundos, 0)} s`;

    if (maquina.status === "indisponivel") {
      if (!brokerConectado) {
        return { classe: "sem-broker", selo: "SEM DADOS", tempo: "sem dados (broker offline)" };
      }
      const limite = ehNumero(timeout) ? ` (limite ${formatarNumero(timeout, 0)} s)` : "";
      return { classe: "indisponivel", selo: "INDISPONÍVEL", tempo: `sem dados há ${ha}${limite}` };
    }
    if (maquina.status === "online") {
      return { classe: "online", selo: "ONLINE", tempo: `há ${ha}` };
    }
    return { classe: "", selo: String(maquina.status || "---").toUpperCase(), tempo: `há ${ha}` };
  }

  function criarLinha(maquina, brokerConectado, timeout) {
    const situacao = descreverSituacao(maquina, brokerConectado, timeout);
    const tr = criar("tr", situacao.classe);

    tr.appendChild(criar("td", "col-maquina", maquina.id_maquina));

    const tdStatus = criar("td", "col-status");
    tdStatus.appendChild(criar("span", `status status-${situacao.classe || "online"}`, situacao.selo));
    tr.appendChild(tdStatus);

    tr.appendChild(celulaCpu(maquina.cpu));
    tr.appendChild(celulaMemoria(maquina.memoria));
    tr.appendChild(criar("td", "col-tempo", situacao.tempo));
    return tr;
  }

  function linhaVazia(texto) {
    const tr = criar("tr", "linha-vazia");
    const td = criar("td", null, texto);
    td.colSpan = 5;
    tr.appendChild(td);
    return tr;
  }

  function aplicarFiltrosLocais(maquinas) {
    if (!window.Filtros || typeof window.Filtros.aplicar !== "function") return maquinas;
    try {
      const filtradas = window.Filtros.aplicar(maquinas);
      if (Array.isArray(filtradas)) return filtradas;
      console.error("Filtros.aplicar não devolveu uma lista; exibindo todas as máquinas.");
    } catch (erro) {
      console.error("Falha ao aplicar os filtros locais; exibindo todas as máquinas.", erro);
    }
    return maquinas;
  }

  function renderizar() {
    if (!ultimoEstado) return;

    const todas = ultimoEstado.maquinas;
    const maquinas = aplicarFiltrosLocais(todas);
    const brokerConectado = Boolean(ultimoEstado.broker.conectado);
    const timeout = ultimoEstado.timeout_agente;

    const linhas = maquinas.map((m) => criarLinha(m, brokerConectado, timeout));
    if (linhas.length === 0) {
      linhas.push(linhaVazia(
        todas.length === 0 ? "Nenhuma máquina para exibir" : "Nenhuma máquina para exibir com os filtros atuais"
      ));
    }
    el.corpoTabela.replaceChildren(...linhas);

    el.contagemExibidas.textContent = todas.length === 0
      ? ""
      : `${maquinas.length} de ${todas.length} ${plural(todas.length, "máquina", "máquinas")}`;
  }

  function classeDoEvento(linha) {
    if (/\[(ERROR|CRITICAL)\]/.test(linha)) return "evento evento-erro";
    if (/\[WARNING\]/.test(linha)) return "evento evento-aviso";
    return "evento";
  }

  function atualizarEventos(eventos) {
    const assinatura = eventos.join("\n");
    if (assinatura === assinaturaEventos) return;
    assinaturaEventos = assinatura;

    if (eventos.length === 0) {
      el.painelEventos.replaceChildren(criar("li", "evento evento-vazio", "Nenhum evento registrado."));
      return;
    }
    const itens = eventos
      .slice()
      .reverse()
      .map((linha) => criar("li", classeDoEvento(String(linha)), linha));
    el.painelEventos.replaceChildren(...itens);
  }

  function sincronizarCampo(campo, valor) {
    if (valor === undefined || valor === null) return;
    const texto = String(valor);
    if (campo.value === texto) {
      delete campo.dataset.editado;
      return;
    }
    if (document.activeElement === campo || campo.dataset.editado) return;
    campo.value = texto;
  }

  function marcarEditado(campo) {
    campo.dataset.editado = "true";
    campo.removeAttribute("aria-invalid");
  }

  async function enviarFormulario(config) {
    const { botao, mensagem, campos } = config;
    if (botao.disabled) return;

    const textoOriginal = botao.textContent;
    botao.disabled = true;
    botao.textContent = config.textoCarregando;
    config.formulario.setAttribute("aria-busy", "true");
    limparMensagem(mensagem);

    try {
      const { resposta, dados } = await requisitarJson(config.url, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(config.corpo),
      });
      if (!resposta.ok || !dados || dados.ok !== true) {
        throw erroDaResposta(resposta, dados);
      }

      campos.forEach((campo) => {
        delete campo.dataset.editado;
        campo.removeAttribute("aria-invalid");
      });
      mostrarMensagem(mensagem, config.textoSucesso(dados), "sucesso");
      atualizar();
    } catch (erro) {
      campos.forEach((campo) => campo.setAttribute("aria-invalid", "true"));
      mostrarMensagem(mensagem, erro.message, "erro");
    } finally {
      botao.disabled = false;
      botao.textContent = textoOriginal;
      config.formulario.removeAttribute("aria-busy");
    }
  }

  function aoEnviarFiltro(evento) {
    evento.preventDefault();
    enviarFormulario({
      formulario: el.formFiltro,
      botao: el.botaoFiltro,
      mensagem: el.erroFiltro,
      campos: [el.campoFiltro],
      textoCarregando: "Aplicando...",
      url: "/api/filtro",
      corpo: { filtro: el.campoFiltro.value.trim() },
      textoSucesso: (dados) => `Filtro aplicado: ${dados.filtro}`,
    });
  }

  function aoEnviarBroker(evento) {
    evento.preventDefault();
    const portaTexto = el.campoPorta.value.trim();
    enviarFormulario({
      formulario: el.formBroker,
      botao: el.botaoBroker,
      mensagem: el.erroBroker,
      campos: [el.campoHost, el.campoPorta],
      textoCarregando: "Reconectando...",
      url: "/api/broker",
      corpo: { host: el.campoHost.value.trim(), porta: /^\d+$/.test(portaTexto) ? Number(portaTexto) : portaTexto },
      textoSucesso: (dados) =>
        `Broker alterado para ${dados.host}:${dados.porta}. A conexão aparece na faixa e no resumo.`,
    });
  }

  function aoClicarAtalho(evento) {
    const filtro = evento.currentTarget.dataset.filtro;
    el.campoFiltro.value = filtro;
    marcarEditado(el.campoFiltro);
    limparMensagem(el.erroFiltro);
    el.campoFiltro.focus();
  }

  function iniciar() {
    el.bannerServidor = document.getElementById("banner-servidor");
    el.bannerBroker = document.getElementById("banner-broker");
    el.bannerIndisponiveis = document.getElementById("banner-indisponiveis");

    el.resumoBroker = document.getElementById("resumo-broker");
    el.resumoBrokerEndereco = document.getElementById("resumo-broker-endereco");
    el.resumoFiltro = document.getElementById("resumo-filtro");
    el.resumoMaquinas = document.getElementById("resumo-maquinas");
    el.resumoTimeout = document.getElementById("resumo-timeout");
    el.resumoRecebidas = document.getElementById("resumo-recebidas");
    el.resumoDescartadas = document.getElementById("resumo-descartadas");
    el.resumoHora = document.getElementById("resumo-hora");
    el.resumoData = document.getElementById("resumo-data");

    el.corpoTabela = document.querySelector("#tabela-maquinas tbody");
    el.contagemExibidas = document.getElementById("contagem-exibidas");
    el.painelEventos = document.getElementById("painel-eventos");

    el.formFiltro = document.getElementById("form-filtro");
    el.campoFiltro = document.getElementById("campo-filtro");
    el.botaoFiltro = el.formFiltro.querySelector('button[type="submit"]');
    el.erroFiltro = document.getElementById("erro-filtro");

    el.formBroker = document.getElementById("form-broker");
    el.campoHost = document.getElementById("campo-host");
    el.campoPorta = document.getElementById("campo-porta");
    el.botaoBroker = el.formBroker.querySelector('button[type="submit"]');
    el.erroBroker = document.getElementById("erro-broker");

    el.formFiltro.addEventListener("submit", aoEnviarFiltro);
    el.formBroker.addEventListener("submit", aoEnviarBroker);
    el.formFiltro.querySelectorAll("[data-filtro]").forEach((botao) => {
      botao.addEventListener("click", aoClicarAtalho);
    });

    el.campoFiltro.addEventListener("input", () => {
      marcarEditado(el.campoFiltro);
      limparMensagem(el.erroFiltro);
    });
    [el.campoHost, el.campoPorta].forEach((campo) => {
      campo.addEventListener("input", () => {
        marcarEditado(campo);
        limparMensagem(el.erroBroker);
      });
    });

    window.renderizar = renderizar;

    atualizar();
    setInterval(atualizar, INTERVALO_ATUALIZACAO_MS);
  }

  iniciar();
})();
