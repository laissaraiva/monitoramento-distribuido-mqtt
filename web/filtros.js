(() => {
    "use strict";

    // Converte um valor em número. Valores ausentes ou inválidos viram null.
    function numeroValido(valor) {
        if (valor === null || valor === undefined || valor === "") {
            return null;
        }

        const numero = Number(valor);
        return Number.isFinite(numero) ? numero : null;
    }

    // Obtém o percentual da métrica escolhida.
    function obterValor(maquina, metrica) {
        if (metrica === "cpu") {
            return numeroValido(maquina.cpu?.valor);
        }

        if (metrica === "memoria") {
            return numeroValido(maquina.memoria?.percentual);
        }

        return null;
    }

    // Aplica os filtros e a ordenação sem modificar a lista original.
    function aplicar(maquinas) {
        if (!Array.isArray(maquinas)) {
            return [];
        }

        const busca = document.querySelector("#f-busca")?.value
            .trim()
            .toLowerCase() || "";

        const status = document.querySelector("#f-status")?.value || "todos";
        const metrica = document.querySelector("#f-metrica")?.value || "todas";

        const minimoTexto = document.querySelector("#f-minimo")?.value ?? "";
        const minimo = minimoTexto.trim() === "" ? null : numeroValido(minimoTexto);

        const ordem = document.querySelector("#f-ordem")?.value || "maquina";
        const direcao = document.querySelector("#f-direcao")?.value || "asc";

        let resultado = maquinas.filter((maquina) => {
            const nome = String(maquina.id_maquina || "").toLowerCase();

            // Busca pelo nome da máquina.
            if (busca && !nome.includes(busca)) {
                return false;
            }

            // Filtra pelo status.
            if (status !== "todos" && maquina.status !== status) {
                return false;
            }

            // Filtra pela existência da métrica selecionada.
            if (metrica !== "todas" && obterValor(maquina, metrica) === null) {
                return false;
            }

            // Filtra pelo valor mínimo, em percentual.
            if (minimo !== null) {
                const cpu = obterValor(maquina, "cpu");
                const memoria = obterValor(maquina, "memoria");

                if (metrica === "cpu" && (cpu === null || cpu < minimo)) {
                    return false;
                }

                if (metrica === "memoria" && (memoria === null || memoria < minimo)) {
                    return false;
                }

                if (
                    metrica === "todas" &&
                    !((cpu !== null && cpu >= minimo) ||
                      (memoria !== null && memoria >= minimo))
                ) {
                    return false;
                }
            }

            return true;
        });

        // Ordena sem alterar a lista recebida.
        resultado.sort((a, b) => {
            let valorA;
            let valorB;

            if (ordem === "maquina") {
                valorA = String(a.id_maquina || "");
                valorB = String(b.id_maquina || "");

                const comparacao = valorA.localeCompare(
                    valorB,
                    "pt-BR",
                    { numeric: true, sensitivity: "base" }
                );

                return direcao === "desc" ? -comparacao : comparacao;
            }

            valorA = obterValor(a, ordem);
            valorB = obterValor(b, ordem);

            // Valores ausentes ficam sempre no final, inclusive na ordem decrescente.
            if (valorA === null && valorB === null) {
                return 0;
            }

            if (valorA === null) {
                return 1;
            }

            if (valorB === null) {
                return -1;
            }

            return direcao === "desc"
                ? valorB - valorA
                : valorA - valorB;
        });

        return resultado;
    }

    // Disponibiliza a função para o app.js.
    window.Filtros = {
        aplicar: aplicar
    };

    // Configura os controles da página.
    document.addEventListener("DOMContentLoaded", () => {
        const controles = [
            "#f-busca",
            "#f-metrica",
            "#f-status",
            "#f-minimo",
            "#f-ordem",
            "#f-direcao"
        ];

        controles.forEach((seletor) => {
            const controle = document.querySelector(seletor);

            if (controle) {
                const evento = controle.tagName === "INPUT" ? "input" : "change";

                controle.addEventListener(evento, () => {
                    if (typeof window.renderizar === "function") {
                        window.renderizar();
                    }
                });
            }
        });

        const botaoLimpar = document.querySelector("#f-limpar");

        if (botaoLimpar) {
            botaoLimpar.addEventListener("click", (evento) => {
                evento.preventDefault();

                document.querySelector("#f-busca").value = "";
                document.querySelector("#f-metrica").value = "todas";
                document.querySelector("#f-status").value = "todos";
                document.querySelector("#f-minimo").value = "";
                document.querySelector("#f-ordem").value = "maquina";
                document.querySelector("#f-direcao").value = "asc";

                if (typeof window.renderizar === "function") {
                    window.renderizar();
                }
            });
        }
    });
})();