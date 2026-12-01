import argparse
import json
import math
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

URL_PADRAO: str = "http://127.0.0.1:8080"
CLIENTES_PADRAO: int = 20
DURACAO_PADRAO: float = 60.0
TIMEOUT_PADRAO: float = 10.0
MAX_ERROS_LISTADOS: int = 5
LARGURA_ROTA: int = 40

ROTAS: Dict[str, Tuple[str, float]] = {
    "estado": ("/api/estado", 2.0),
    "historico": ("/api/historico", 3.0),
}


def encurtar(texto: str, largura: int) -> str:
    return texto if len(texto) <= largura else texto[: largura - 3] + "..."


def percentil(valores: Sequence[float], p: float) -> Optional[float]:
    if not valores:
        return None
    ordenados = sorted(valores)
    posicao = max(1, math.ceil(p / 100.0 * len(ordenados)))
    return ordenados[posicao - 1]


@dataclass
class EstatisticaRota:
    caminho: str
    tempos_ms: List[float] = field(default_factory=list)
    tamanhos: List[int] = field(default_factory=list)
    erros: int = 0
    exemplos_erro: Dict[str, int] = field(default_factory=dict)
    trava: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def registrar_sucesso(self, tempo_ms: float, tamanho: int) -> None:
        with self.trava:
            self.tempos_ms.append(tempo_ms)
            self.tamanhos.append(tamanho)

    def registrar_erro(self, motivo: str) -> None:
        with self.trava:
            self.erros += 1
            self.exemplos_erro[motivo] = self.exemplos_erro.get(motivo, 0) + 1

    @property
    def requisicoes(self) -> int:
        return len(self.tempos_ms) + self.erros

    def resumo(self, duracao: float) -> Dict[str, Optional[float]]:
        with self.trava:
            tempos = list(self.tempos_ms)
            tamanhos = list(self.tamanhos)
            erros = self.erros
        total = len(tempos) + erros
        return {
            "requisicoes": total,
            "erros": erros,
            "por_segundo": round(total / duracao, 1) if duracao > 0 else None,
            "medio_ms": round(sum(tempos) / len(tempos), 1) if tempos else None,
            "p95_ms": round(percentil(tempos, 95), 1) if tempos else None,
            "max_ms": round(max(tempos), 1) if tempos else None,
            "tamanho_kb": round(sum(tamanhos) / len(tamanhos) / 1024, 1) if tamanhos else None,
        }


def requisitar(url: str, timeout: float) -> Tuple[float, int]:
    inicio = time.perf_counter()
    requisicao = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(requisicao, timeout=timeout) as resposta:
        corpo = resposta.read()
    tempo_ms = (time.perf_counter() - inicio) * 1000.0
    json.loads(corpo)
    return tempo_ms, len(corpo)


def descrever_erro(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc, urllib.error.URLError):
        return f"falha de conexão ({exc.reason})"
    if isinstance(exc, (TimeoutError, OSError)) and "timed out" in str(exc):
        return "tempo esgotado"
    if isinstance(exc, ValueError):
        return "resposta sem JSON válido"
    return f"{type(exc).__name__}: {exc}"


class ClienteHttp(threading.Thread):
    def __init__(
        self,
        indice: int,
        url_base: str,
        rotas: List[str],
        estatisticas: Dict[str, EstatisticaRota],
        parar: threading.Event,
        rajada: bool,
        atraso_inicial: float,
        timeout: float,
    ) -> None:
        super().__init__(name=f"http-{indice}", daemon=True)
        self.url_base = url_base
        self.rotas = rotas
        self.estatisticas = estatisticas
        self.parar = parar
        self.rajada = rajada
        self.atraso_inicial = atraso_inicial
        self.timeout = timeout

    def _executar_rota(self, rota: str) -> None:
        estatistica = self.estatisticas[rota]
        try:
            tempo_ms, tamanho = requisitar(self.url_base + estatistica.caminho, self.timeout)
        except Exception as exc:
            if not self.parar.is_set():
                estatistica.registrar_erro(descrever_erro(exc))
            return
        estatistica.registrar_sucesso(tempo_ms, tamanho)

    def run(self) -> None:
        if self.parar.wait(self.atraso_inicial):
            return
        if self.rajada:
            while not self.parar.is_set():
                for rota in self.rotas:
                    if self.parar.is_set():
                        return
                    self._executar_rota(rota)
            return

        agora = time.monotonic()
        proximo = {rota: agora for rota in self.rotas}
        while not self.parar.is_set():
            agora = time.monotonic()
            for rota in self.rotas:
                if proximo[rota] <= agora:
                    self._executar_rota(rota)
                    proximo[rota] += ROTAS[rota][1]
                    if proximo[rota] < time.monotonic():
                        proximo[rota] = time.monotonic()
            espera = min(proximo.values()) - time.monotonic()
            if espera > 0:
                self.parar.wait(espera)


@dataclass
class Resultado:
    clientes: int
    duracao: float
    rajada: bool
    maquinas: Optional[int]
    rotas: Dict[str, Dict[str, Optional[float]]]
    erros: Dict[str, Dict[str, int]]
    caminhos: Dict[str, str] = field(default_factory=dict)

    def texto(self) -> str:
        def valor(v: Optional[float]) -> str:
            return "---" if v is None else f"{v:g}"

        modo = "rajada (sem espera)" if self.rajada else "navegador (estado a cada 2 s, histórico a cada 3 s)"
        linhas = [
            "",
            "Resumo da carga HTTP",
            "--------------------",
            f"Clientes simultâneos:  {self.clientes}",
            f"Modo:                  {modo}",
            f"Duração real:          {self.duracao:.1f} s",
            f"Máquinas no dashboard: {valor(self.maquinas)}",
        ]
        consulta = self.caminhos.get("historico", "")
        if "?" in consulta:
            linhas.append(f"Consulta do histórico: {consulta}")
        linhas.append("")
        cabecalho = ("Rota", "Req.", "Erros", "Req/s", "Médio ms", "p95 ms", "Máx ms", "Tam. KB")
        tabela = [cabecalho]
        for rota, dados in self.rotas.items():
            tabela.append((
                encurtar(self.caminhos.get(rota, ROTAS[rota][0]), LARGURA_ROTA),
                valor(dados["requisicoes"]),
                valor(dados["erros"]),
                valor(dados["por_segundo"]),
                valor(dados["medio_ms"]),
                valor(dados["p95_ms"]),
                valor(dados["max_ms"]),
                valor(dados["tamanho_kb"]),
            ))
        larguras = [max(len(linha[i]) for linha in tabela) for i in range(len(cabecalho))]
        for i, linha in enumerate(tabela):
            linhas.append("  ".join(
                celula.ljust(larguras[j]) if j == 0 else celula.rjust(larguras[j])
                for j, celula in enumerate(linha)
            ))
            if i == 0:
                linhas.append("  ".join("-" * largura for largura in larguras))

        for rota, motivos in self.erros.items():
            if motivos:
                listados = sorted(motivos.items(), key=lambda item: -item[1])[:MAX_ERROS_LISTADOS]
                detalhes = "; ".join(f"{motivo} ({quantidade}x)" for motivo, quantidade in listados)
                linhas.append(f"Erros em {self.caminhos.get(rota, ROTAS[rota][0])}: {detalhes}")
        return "\n".join(linhas)


def contar_maquinas(url_base: str, timeout: float) -> int:
    with urllib.request.urlopen(url_base + ROTAS["estado"][0], timeout=timeout) as resposta:
        estado = json.loads(resposta.read().decode("utf-8"))
    return len(estado.get("maquinas", []))


def executar(args: argparse.Namespace, parar: Optional[threading.Event] = None) -> Resultado:
    parar = parar or threading.Event()
    url_base = args.url.rstrip("/")

    try:
        maquinas: Optional[int] = contar_maquinas(url_base, args.timeout)
    except Exception as exc:
        raise ConnectionError(f"Não foi possível acessar {url_base}{ROTAS['estado'][0]}: {descrever_erro(exc)}")

    estatisticas = {rota: EstatisticaRota(ROTAS[rota][0]) for rota in args.rotas}
    if "historico" in estatisticas and args.consulta_historico:
        estatisticas["historico"].caminho += "?" + args.consulta_historico
    espalhamento = 0.0 if args.rajada else max(ROTAS[rota][1] for rota in args.rotas)
    clientes = [
        ClienteHttp(
            indice=i,
            url_base=url_base,
            rotas=args.rotas,
            estatisticas=estatisticas,
            parar=parar,
            rajada=args.rajada,
            atraso_inicial=espalhamento * i / args.clientes,
            timeout=args.timeout,
        )
        for i in range(args.clientes)
    ]

    rotas_texto = ", ".join(estatisticas[rota].caminho for rota in args.rotas)
    print(
        f"Carga HTTP em {url_base}: {args.clientes} cliente{'s' if args.clientes > 1 else ''}, "
        f"{'modo rajada' if args.rajada else 'ritmo de navegador'}, rotas {rotas_texto}, "
        f"duração {args.duracao:g} s, {maquinas} máquina{'s' if maquinas != 1 else ''} no dashboard. "
        "Ctrl+C para encerrar antes."
    )

    inicio = time.monotonic()
    for cliente in clientes:
        cliente.start()
    parar.wait(args.duracao)
    parar.set()
    duracao = time.monotonic() - inicio
    for cliente in clientes:
        cliente.join(timeout=args.timeout + 1)

    try:
        maquinas = contar_maquinas(url_base, args.timeout)
    except Exception:
        pass

    return Resultado(
        clientes=args.clientes,
        duracao=duracao,
        rajada=args.rajada,
        maquinas=maquinas,
        rotas={rota: estatisticas[rota].resumo(duracao) for rota in args.rotas},
        erros={rota: dict(estatisticas[rota].exemplos_erro) for rota in args.rotas},
        caminhos={rota: estatisticas[rota].caminho for rota in args.rotas},
    )


def _inteiro_positivo(texto: str) -> int:
    try:
        valor = int(texto)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{texto}' não é um número inteiro.")
    if valor < 1:
        raise argparse.ArgumentTypeError("O valor deve ser pelo menos 1.")
    return valor


def _segundos_positivos(texto: str) -> float:
    try:
        valor = float(texto)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{texto}' não é um número.")
    if valor <= 0:
        raise argparse.ArgumentTypeError("O valor deve ser maior que zero.")
    return valor


def _lista_de_rotas(texto: str) -> List[str]:
    rotas = [parte.strip() for parte in texto.split(",") if parte.strip()]
    invalidas = [rota for rota in rotas if rota not in ROTAS]
    if not rotas or invalidas:
        raise argparse.ArgumentTypeError(
            f"Rotas válidas: {', '.join(ROTAS)} (separadas por vírgula)."
        )
    return list(dict.fromkeys(rotas))


def ler_argumentos(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m tools.carga_http",
        description=(
            "Simula vários navegadores consultando o dashboard e mede o tempo de resposta de cada rota."
        ),
    )
    parser.add_argument("--url", default=URL_PADRAO,
                        help=f"endereço do dashboard (padrão: {URL_PADRAO})")
    parser.add_argument("--clientes", type=_inteiro_positivo, default=CLIENTES_PADRAO,
                        help=f"quantidade de navegadores simulados (padrão: {CLIENTES_PADRAO})")
    parser.add_argument("--duracao", type=_segundos_positivos, default=DURACAO_PADRAO,
                        help=f"duração do teste em segundos (padrão: {DURACAO_PADRAO:g})")
    parser.add_argument("--rajada", action="store_true",
                        help="faz as requisições sem espera entre elas, para achar o limite de req/s")
    parser.add_argument("--rotas", type=_lista_de_rotas, default=list(ROTAS),
                        help="rotas consultadas, separadas por vírgula (padrão: estado,historico)")
    parser.add_argument("--consulta-historico", default="", metavar="PARAMETROS",
                        help="parâmetros acrescentados a /api/historico, ex.: 'pontos=60' ou "
                             "'maquina=carga001&maquina=carga002'")
    parser.add_argument("--timeout", type=_segundos_positivos, default=TIMEOUT_PADRAO,
                        help=f"segundos até uma requisição contar como erro (padrão: {TIMEOUT_PADRAO:g})")
    args = parser.parse_args(argv)
    if not args.url.startswith(("http://", "https://")):
        parser.error("--url deve começar com http:// ou https://")
    args.consulta_historico = args.consulta_historico.strip().lstrip("?")
    return args


def main(argv: Optional[List[str]] = None) -> int:
    args = ler_argumentos(argv)
    parar = threading.Event()

    def interromper(*_args) -> None:
        if not parar.is_set():
            print("\nEncerrando a carga...")
        parar.set()

    signal.signal(signal.SIGINT, interromper)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, interromper)

    try:
        resultado = executar(args, parar)
    except ConnectionError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    print(resultado.texto())
    return 0


if __name__ == "__main__":
    sys.exit(main())
