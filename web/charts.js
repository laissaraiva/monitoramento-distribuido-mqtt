(() => {
    "use strict";

    // Paleta fixa de oito cores.
    const CORES = [
        "#2563eb",
        "#dc2626",
        "#16a34a",
        "#9333ea",
        "#ea580c",
        "#0891b2",
        "#db2777",
        "#65a30d"
    ];

    let graficoCPU = null;
    let graficoMemoria = null;
    let requisicaoEmAndamento = false;

    const seletorMaquina = document.querySelector("#select-maquina");
    const campoErro = document.querySelector("#erro-graficos");

    // Exibe mensagens na área de gráficos.
    function mostrarMensagem(mensagem) {
        if (campoErro) {
            campoErro.textContent = mensagem;
        }
    }

    // Gera um índice de cor estável a partir do ID da máquina.
    function indiceCor(idMaquina) {
        let hash = 0;

        for (const caractere of String(idMaquina)) {
            hash = (hash * 31 + caractere.charCodeAt(0)) >>> 0;
        }

        return hash % CORES.length;
    }

    function corDaMaquina(idMaquina) {
        return CORES[indiceCor(idMaquina)];
    }

    // Converte os pontos recebidos da API para o formato do Chart.js.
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

    // Formata o horário do eixo X.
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

    // Atualiza as opções do seletor de máquinas.
    function atualizarSeletor(idsMaquinas) {
        if (!seletorMaquina) {
            return "todas";
        }

        const selecaoAnterior = seletorMaquina.value || "todas";

        seletorMaquina.replaceChildren();

        const opcaoTodas = document.createElement("option");
        opcaoTodas.value = "todas";
        opcaoTodas.textContent = "Todas as máquinas";
        seletorMaquina.appendChild(opcaoTodas);

        idsMaquinas.forEach((id) => {
            const opcao = document.createElement("option");

            opcao.value = id;
            opcao.textContent = id;

            seletorMaquina.appendChild(opcao);
        });

        // Preserva a escolha se a máquina ainda existir.
        if (idsMaquinas.includes(selecaoAnterior)) {
            seletorMaquina.value = selecaoAnterior;
        } else {
            seletorMaquina.value = "todas";
        }

        return seletorMaquina.value;
    }

    // Monta uma série para cada máquina.
    function criarSeries(historico, metrica, selecao) {
        return Object.entries(historico).map(([idMaquina, dados]) => {
            const pontos = converterPontos(dados?.[metrica]);
            const cor = corDaMaquina(idMaquina);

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
                fill: false,

                hidden: selecao !== "todas" && selecao !== idMaquina
            };
        });
    }

    // Atualiza os dois gráficos com os dados recebidos.
    function atualizarGraficos(historico) {
        const idsMaquinas = Object.keys(historico).sort();

        const selecao = atualizarSeletor(idsMaquinas);

        graficoCPU.data.datasets = criarSeries(
            historico,
            "cpu",
            selecao
        );

        graficoMemoria.data.datasets = criarSeries(
            historico,
            "memoria",
            selecao
        );

        graficoCPU.update("none");
        graficoMemoria.update("none");

        const possuiDados = idsMaquinas.some((id) => {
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

    // Busca o histórico na API.
    async function carregar() {
        if (requisicaoEmAndamento || !graficoCPU || !graficoMemoria) {
            return;
        }

        requisicaoEmAndamento = true;

        try {
            const resposta = await fetch("/api/historico", {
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

            atualizarGraficos(dados);

        } catch (erro) {
            mostrarMensagem(
                `Não foi possível carregar o histórico: ${erro.message}`
            );

        } finally {
            requisicaoEmAndamento = false;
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
                seletorMaquina.addEventListener("change", () => {
                    const selecao = seletorMaquina.value || "todas";

                    [graficoCPU, graficoMemoria].forEach((grafico) => {
                        grafico.data.datasets.forEach((serie) => {
                            serie.hidden =
                                selecao !== "todas" &&
                                selecao !== serie.machineId;
                        });

                        grafico.update("none");
                    });
                });
            }

            carregar();

            // Atualiza o histórico a cada três segundos.
            setInterval(carregar, 3000);

        } catch (erro) {
            mostrarMensagem(
                `Não foi possível carregar os gráficos: ${erro.message}`
            );
        }
    });
})();