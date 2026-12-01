(() => {
    "use strict";

    // No modo "Todas as máquinas" só as máquinas de maior uso entram nos gráficos
    const LIMITE_LINHAS = 10;

    // Pontos pedidos só para montar o ranking (1 = leitura mais recente de cada máquina)
    const PONTOS_RANKING = 3;

    const INTERVALO_ATUALIZACAO_MS = 3000;

    // Paleta fixa de doze cores (precisa ter pelo menos LIMITE_LINHAS cores)
    const CORES = [
        "#2563eb",
        "#dc2626",
        "#16a34a",
        "#9333ea",
        "#ea580c",
        "#0891b2",
        "#db2777",
        "#65a30d",
        "#ca8a04",
        "#475569",
        "#7c2d12",
        "#0f766e"
    ];

    let graficoCPU = null;
    let graficoMemoria = null;
    let requisicaoEmAndamento = false;
    let recarregarDepois = false;
    let assinaturaSeletor = null;
    let avisoLimite = null;

    const seletorMaquina = document.querySelector("#select-maquina");
    const campoErro = document.querySelector("#erro-graficos");

    // Exibe mensagens de erro na área de gráficos
    function mostrarMensagem(mensagem) {
        if (campoErro) {
            campoErro.textContent = mensagem;
        }
    }

    // Aviso (não é erro) de que o gráfico mostra só parte das máquinas
    function mostrarAviso(texto) {
        if (!campoErro) {
            return;
        }

        if (!avisoLimite) {
            avisoLimite = document.createElement("p");
            avisoLimite.id = "aviso-graficos";
            avisoLimite.className = "painel-nota";
            avisoLimite.setAttribute("role", "status");
            avisoLimite.style.margin = "0 0 10px";
            campoErro.insertAdjacentElement("afterend", avisoLimite);
        }

        avisoLimite.textContent = texto;
        avisoLimite.hidden = !texto;
    }

    function compararIds(a, b) {
        return String(a).localeCompare(String(b), "pt-BR", {
            numeric: true,
            sensitivity: "base"
        });
    }

    // Gera um índice de cor estável a partir do ID da máquina
    function indiceCor(idMaquina) {
        let hash = 0;

        for (const caractere of String(idMaquina)) {
            hash = (hash * 31 + caractere.charCodeAt(0)) >>> 0;
        }

        return hash % CORES.length;
    }

    // Cada máquina tenta a cor do seu hash; se já estiver em uso no gráfico, pega a próxima livre
    function atribuirCores(ids) {
        const usadas = new Set();
        const cores = {};

        ids.slice().sort(compararIds).forEach((id) => {
            let indice = indiceCor(id);

            if (usadas.size < CORES.length) {
                while (usadas.has(indice)) {
                    indice = (indice + 1) % CORES.length;
                }
            }

            usadas.add(indice);
            cores[id] = CORES[indice];
        });

        return cores;
    }

    // Converte os pontos recebidos da API para o formato do Chart.js
    function converterPontos(pontos) {
        if (!Array.isArray(pontos)) {
            return [];
        }

        return pontos
            .filter((ponto) =>
                ponto &&
                ponto.t !== null &&
                ponto.t !== undefined &&
                ponto.valor !== null &&
                ponto.valor !== undefined
            )
            .map((ponto) => {
                const instante = Date.parse(ponto.t);
                const valor = Number(ponto.valor);

                return {
                    x: instante / 1000,
                    y: valor
                };
            })
            .filter((ponto) =>
                Number.isFinite(ponto.x) &&
                Number.isFinite(ponto.y) &&
                ponto.y >= 0 &&
                ponto.y <= 100
            )
            .sort((a, b) => a.x - b.x);
    }

    // Formata o horário do eixo X
    function formatarHorario(valor) {
        const data = new Date(Number(valor) * 1000);

        if (Number.isNaN(data.getTime())) {
            return "";
        }

        return data.toLocaleTimeString("pt-BR", {
            hour: "2-digit",
            minute: "2-digit",
            second: "2-digit",
            hour12: false
        });
    }

    // Cria um gráfico de linha.
    function criarGrafico(idCanvas, titulo) {
        const canvas = document.querySelector(idCanvas);

        if (!canvas) {
            throw new Error(`Elemento ${idCanvas} não encontrado no HTML.`);
        }

        return new Chart(canvas, {
            type: "line",

            data: {
                datasets: []
            },

            options: {
                responsive: true,
                animation: false,
                parsing: false,

                interaction: {
                    mode: "nearest",
                    intersect: false
                },

                plugins: {
                    title: {
                        display: true,
                        text: titulo
                    },

                    legend: {
                        display: true,
                        position: "bottom"
                    }
                },

                scales: {
                    x: {
                        type: "linear",

                        title: {
                            display: true,
                            text: "Horário"
                        },

                        ticks: {
                            callback: formatarHorario
                        }
                    },

                    y: {
                        min: 0,
                        max: 100,

                        title: {
                            display: true,
                            text: "Uso (%)"
                        },

                        ticks: {
                            callback: (valor) => `${valor}%`
                        }
                    }
                }
            }
        });
    }

    // Atualiza as opções do seletor de máquinas (só recria a lista se ela mudou,
    // para não fechar o menu enquanto a pessoa está com ele aberto)
    function atualizarSeletor(idsMaquinas) {
        if (!seletorMaquina) {
            return "todas";
        }

        const selecaoAnterior = seletorMaquina.value || "todas";
        const total = idsMaquinas.length;

        const rotuloTodas = total > LIMITE_LINHAS
            ? `Top ${LIMITE_LINHAS} com maior uso (de ${total})`
            : "Todas as máquinas";

        const assinatura = `${rotuloTodas}|${idsMaquinas.join(",")}`;

        if (assinatura !== assinaturaSeletor) {
            assinaturaSeletor = assinatura;
            seletorMaquina.replaceChildren();

            const opcaoTodas = document.createElement("option");
            opcaoTodas.value = "todas";
            opcaoTodas.textContent = rotuloTodas;
            seletorMaquina.appendChild(opcaoTodas);

            idsMaquinas.forEach((id) => {
                const opcao = document.createElement("option");

                opcao.value = id;
                opcao.textContent = id;

                seletorMaquina.appendChild(opcao);
            });
        }

        // Preserva a escolha se a máquina ainda existir.
        if (selecaoAnterior !== "todas" && idsMaquinas.includes(selecaoAnterior)) {
            seletorMaquina.value = selecaoAnterior;
        } else {
            seletorMaquina.value = "todas";
        }

        return seletorMaquina.value;
    }

    // Último valor numérico de uma lista de pontos {t, valor}.
    function ultimoValor(pontos) {
        if (!Array.isArray(pontos)) {
            return null;
        }

        for (let i = pontos.length - 1; i >= 0; i -= 1) {
            const valor = Number(pontos[i]?.valor);

            if (pontos[i]?.valor !== null && Number.isFinite(valor)) {
                return valor;
            }
        }

        return null;
    }

    // Uso atual da máquina: o maior entre CPU e memória (%). Sem dados, -1 (vai para o fim).
    function usoAtual(dadosMaquina) {
        const valores = [
            ultimoValor(dadosMaquina?.cpu),
            ultimoValor(dadosMaquina?.memoria)
        ].filter((valor) => valor !== null);

        return valores.length > 0 ? Math.max(...valores) : -1;
    }

    // Decide quais máquinas entram nos gráficos.
    function escolherMaquinas(resumo, idsMaquinas, selecao) {
        if (selecao !== "todas") {
            return [selecao];
        }

        return idsMaquinas
            .slice()
            .sort((a, b) => usoAtual(resumo[b]) - usoAtual(resumo[a]) || compararIds(a, b))
            .slice(0, LIMITE_LINHAS)
            .sort(compararIds);
    }

    // Monta uma série para cada máquina que veio na resposta.
    function criarSeries(historico, metrica) {
        const ids = Object.keys(historico).sort(compararIds);
        const cores = atribuirCores(ids);

        return ids.map((idMaquina) => {
            const pontos = converterPontos(historico[idMaquina]?.[metrica]);
            const cor = cores[idMaquina];

            return {
                label: idMaquina,
                machineId: idMaquina,
                data: pontos,

                borderColor: cor,
                backgroundColor: cor,

                borderWidth: 2,
                pointRadius: 2,
                pointHoverRadius: 5,
                tension: 0.2,
                fill: false
            };
        });
    }

    // Atualiza os dois gráficos com os dados recebidos.
    function atualizarGraficos(historico, totalMaquinas, selecao) {
        const idsExibidos = Object.keys(historico);

        graficoCPU.data.datasets = criarSeries(historico, "cpu");
        graficoMemoria.data.datasets = criarSeries(historico, "memoria");

        graficoCPU.update("none");
        graficoMemoria.update("none");

        if (selecao === "todas" && totalMaquinas > LIMITE_LINHAS) {
            mostrarAviso(
                `Exibindo as ${idsExibidos.length} máquinas com maior uso agora, de ${totalMaquinas} no total. ` +
                "Para ver uma máquina específica, escolha-a em \"Exibir\"."
            );
        } else {
            mostrarAviso("");
        }

        const possuiDados = idsExibidos.some((id) => {
            const dados = historico[id];

            return converterPontos(dados?.cpu).length > 0 ||
                converterPontos(dados?.memoria).length > 0;
        });

        if (possuiDados) {
            mostrarMensagem("");
        } else {
            mostrarMensagem("Aguardando dados dos agentes");
        }
    }

    // Faz uma consulta a /api/historico (ex.: "?pontos=1" ou "?maquina=carga001")
    async function buscarHistorico(parametros) {
        const resposta = await fetch(`/api/historico${parametros}`, {
            cache: "no-store"
        });

        let dados;

        try {
            dados = await resposta.json();
        } catch {
            throw new Error("O servidor não retornou um JSON válido.");
        }

        if (!resposta.ok || dados?.ok === false) {
            throw new Error(
                dados?.erro || `Erro HTTP ${resposta.status}`
            );
        }

        if (
            dados === null ||
            typeof dados !== "object" ||
            Array.isArray(dados)
        ) {
            throw new Error("Formato de histórico inválido.");
        }

        return dados;
    }

    // Busca o histórico na API em duas etapas:
    // 1) ?pontos=1 -> só a leitura mais recente de cada máquina (ranking e lista do seletor)
    // 2) ?maquina=...&maquina=... -> o histórico completo só das máquinas que serão desenhadas
    async function carregar(forcar = false) {
        if (!graficoCPU || !graficoMemoria) {
            return;
        }

        if (requisicaoEmAndamento) {
            // Troca no seletor durante uma consulta: repete logo depois com a nova escolha.
            if (forcar) {
                recarregarDepois = true;
            }
            return;
        }

        requisicaoEmAndamento = true;

        try {
            const resumo = await buscarHistorico(`?pontos=${PONTOS_RANKING}`);
            const ids = Object.keys(resumo).sort(compararIds);

            const selecao = atualizarSeletor(ids);
            const visiveis = escolherMaquinas(resumo, ids, selecao);

            let historico = {};

            if (visiveis.length > 0) {
                const consulta = visiveis
                    .map((id) => `maquina=${encodeURIComponent(id)}`)
                    .join("&");

                historico = await buscarHistorico(`?${consulta}`);
            }

            atualizarGraficos(historico, ids.length, selecao);

        } catch (erro) {
            mostrarMensagem(
                `Não foi possível carregar o histórico: ${erro.message}`
            );

        } finally {
            requisicaoEmAndamento = false;

            if (recarregarDepois) {
                recarregarDepois = false;
                carregar();
            }
        }
    }

    // Inicia os gráficos e as atualizações automáticas.
    document.addEventListener("DOMContentLoaded", () => {
        try {
            if (typeof Chart === "undefined") {
                throw new Error("A biblioteca Chart.js não foi carregada.");
            }

            graficoCPU = criarGrafico("#grafico-cpu", "Uso de CPU");
            graficoMemoria = criarGrafico(
                "#grafico-memoria",
                "Uso de memória"
            );

            if (seletorMaquina) {
                // Trocar a máquina busca o histórico dela na hora (não espera os 3 s).
                seletorMaquina.addEventListener("change", () => carregar(true));
            }

            carregar();

            // Atualiza o histórico a cada três segundos.
            setInterval(carregar, INTERVALO_ATUALIZACAO_MS);

        } catch (erro) {
            mostrarMensagem(
                `Não foi possível carregar os gráficos: ${erro.message}`
            );
        }
    });
})();
