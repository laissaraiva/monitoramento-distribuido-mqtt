"""Simulador de carga MQTT para o monitor central.

Simula vários agentes publicando CPU e memória ao mesmo tempo e mede, pelo
dashboard, quantas mensagens o monitor recebeu e quanto tempo levou para todas
as máquinas simuladas aparecerem.

Uso:
    python -m tools.carga_mqtt --agentes 50 --intervalo 5 --duracao 60

Os contadores do dashboard são globais: rode sem outros agentes publicando
para que a perda medida seja só a da carga.
"""

import argparse
import json
import logging
import random
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import paho.mqtt.client as mqtt

from agent.collector import timestamp_atual
from agent.publisher import (
    QOS,
    _porta_valida,
    montar_payload_cpu,
    montar_payload_memoria,
    montar_topico,
)
from common.validation import validar_id_maquina, validar_mensagem_mqtt

HOST_PADRAO: str = "127.0.0.1"
PORTA_PADRAO: int = 1883
AGENTES_PADRAO: int = 50
INTERVALO_PADRAO: float = 5.0
DURACAO_PADRAO: float = 60.0
PREFIXO_PADRAO: str = "carga"
DASHBOARD_PADRAO: str = "http://127.0.0.1:8080"
AGENTES_POR_CLIENTE: int = 25
MAX_CLIENTES: int = 20
NUCLEOS_SIMULADOS: int = 4
MEMORIA_TOTAL_MB: float = 8192.0
ESPERA_FINAL: float = 3.0
INTERVALO_CONSULTA: float = 1.0
TIMEOUT_HTTP: float = 5.0
TIMEOUT_CONEXAO: float = 10.0

logger = logging.getLogger("carga_mqtt")


# ---------------------------------------------------------------------------
# Funções puras (testadas em tests/test_carga_mqtt.py)
# ---------------------------------------------------------------------------

def gerar_ids(prefixo: str, quantidade: int) -> List[str]:
    """carga001, carga002, ...; a largura cresce se houver mais de 999."""
    largura = max(3, len(str(quantidade)))
    return [f"{prefixo}{i:0{largura}d}" for i in range(1, quantidade + 1)]


def dividir_em_grupos(ids: List[str], grupos: int) -> List[List[str]]:
    """Distribui os ids entre os clientes MQTT, sem grupos vazios."""
    grupos = max(1, min(grupos, len(ids)))
    return [ids[i::grupos] for i in range(grupos)]


def quantidade_de_clientes(agentes: int) -> int:
    return max(1, min(MAX_CLIENTES, -(-agentes // AGENTES_POR_CLIENTE)))


def payload_cpu_aleatorio(gerador: random.Random, timestamp: str) -> Dict[str, Any]:
    por_nucleo = [round(gerador.uniform(0.0, 100.0), 1) for _ in range(NUCLEOS_SIMULADOS)]
    percentual = round(sum(por_nucleo) / len(por_nucleo), 1)
    return montar_payload_cpu({"percentual": percentual, "por_nucleo": por_nucleo}, timestamp)


def payload_memoria_aleatorio(gerador: random.Random, timestamp: str) -> Dict[str, Any]:
    percentual = round(gerador.uniform(20.0, 95.0), 1)
    utilizada = round(MEMORIA_TOTAL_MB * percentual / 100.0, 1)
    memoria = {
        "total": MEMORIA_TOTAL_MB,
        "utilizada": utilizada,
        "livre": round(MEMORIA_TOTAL_MB - utilizada, 1),
        "percentual": percentual,
    }
    return montar_payload_memoria(memoria, timestamp)


def calcular_perda(enviadas: int, recebidas: Optional[int]) -> Optional[float]:
    """Percentual de mensagens enviadas que o monitor não contou."""
    if recebidas is None or enviadas <= 0:
        return None
    return round(max(0.0, (enviadas - recebidas) / enviadas * 100.0), 2)


def contar_maquinas_da_carga(estado: Dict[str, Any], prefixo: str) -> int:
    return sum(
        1
        for maquina in estado.get("maquinas", [])
        if str(maquina.get("id_maquina", "")).startswith(prefixo)
        and maquina.get("status") == "online"
    )


# ---------------------------------------------------------------------------
# Leitura do dashboard
# ---------------------------------------------------------------------------

def ler_estado(url_dashboard: str) -> Optional[Dict[str, Any]]:
    url = url_dashboard.rstrip("/") + "/api/estado"
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_HTTP) as resposta:
            return json.loads(resposta.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        logger.warning("Não foi possível ler %s: %s", url, exc)
        return None


def _contadores(estado: Optional[Dict[str, Any]]) -> Optional[Dict[str, int]]:
    if not estado or "contadores" not in estado:
        return None
    contadores = estado["contadores"]
    return {
        "recebidas": int(contadores.get("recebidas", 0)),
        "descartadas": int(contadores.get("descartadas", 0)),
    }


# ---------------------------------------------------------------------------
# Publicação
# ---------------------------------------------------------------------------

@dataclass
class Estatisticas:
    enviadas: int = 0
    falhas: int = 0
    trava: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def registrar(self, sucesso: bool) -> None:
        with self.trava:
            if sucesso:
                self.enviadas += 1
            else:
                self.falhas += 1


def _criar_cliente(id_cliente: str) -> mqtt.Client:
    if hasattr(mqtt, "CallbackAPIVersion"):
        return mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=id_cliente,
        )
    return mqtt.Client(client_id=id_cliente)


class ClienteCarga(threading.Thread):
    """Um cliente MQTT que publica em nome de vários agentes simulados.

    Cada agente tem uma fase própria dentro do intervalo, para que as
    publicações se espalhem no tempo em vez de saírem todas juntas.
    """

    def __init__(
        self,
        indice: int,
        ids: List[str],
        fases: Dict[str, float],
        host: str,
        porta: int,
        intervalo: float,
        parar: threading.Event,
        estatisticas: Estatisticas,
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(name=f"carga-{indice}", daemon=True)
        self.ids = ids
        self.fases = fases
        self.host = host
        self.porta = porta
        self.intervalo = intervalo
        self.parar = parar
        self.estatisticas = estatisticas
        self.relogio = relogio
        self.gerador = random.Random(indice)
        self.cliente = _criar_cliente(f"carga-{indice}-{random.randint(0, 999999)}")
        self.conectado = threading.Event()
        self.cliente.on_connect = self._ao_conectar
        self.cliente.on_disconnect = self._ao_desconectar

    def _ao_conectar(self, cliente, userdata, flags, codigo, *_args) -> None:
        if getattr(codigo, "is_failure", False) or (isinstance(codigo, int) and codigo != 0):
            logger.error("%s: broker recusou a conexão (%s).", self.name, codigo)
            return
        self.conectado.set()

    def _ao_desconectar(self, cliente, userdata, *args) -> None:
        self.conectado.clear()

    def conectar(self) -> None:
        self.cliente.connect_async(self.host, self.porta, keepalive=60)
        self.cliente.loop_start()

    def _publicar(self, id_maquina: str, metrica: str, payload: Dict[str, Any]) -> None:
        topico = montar_topico(id_maquina, metrica)
        if not self.cliente.is_connected():
            self.estatisticas.registrar(False)
            return
        info = self.cliente.publish(topico, json.dumps(payload), qos=QOS)
        self.estatisticas.registrar(info.rc == mqtt.MQTT_ERR_SUCCESS)

    def run(self) -> None:
        inicio = self.relogio()
        proximo = {id_maquina: inicio + self.fases[id_maquina] for id_maquina in self.ids}
        while not self.parar.is_set():
            agora = self.relogio()
            for id_maquina in self.ids:
                if proximo[id_maquina] <= agora:
                    timestamp = timestamp_atual()
                    self._publicar(id_maquina, "cpu", payload_cpu_aleatorio(self.gerador, timestamp))
                    self._publicar(id_maquina, "memoria", payload_memoria_aleatorio(self.gerador, timestamp))
                    proximo[id_maquina] += self.intervalo
            espera = min(proximo.values()) - self.relogio()
            if espera > 0:
                self.parar.wait(espera)

    def encerrar(self) -> None:
        self.cliente.disconnect()
        self.cliente.loop_stop()


# ---------------------------------------------------------------------------
# Execução
# ---------------------------------------------------------------------------

@dataclass
class Resumo:
    agentes: int
    duracao: float
    enviadas: int
    falhas: int
    recebidas: Optional[int]
    descartadas: Optional[int]
    maquinas_online: Optional[int]
    tempo_todas_online: Optional[float]

    @property
    def perda(self) -> Optional[float]:
        return calcular_perda(self.enviadas, self.recebidas)

    @property
    def taxa(self) -> float:
        return round(self.enviadas / self.duracao, 1) if self.duracao > 0 else 0.0

    def texto(self) -> str:
        def ou_traco(valor: Any, sufixo: str = "") -> str:
            return "---" if valor is None else f"{valor}{sufixo}"

        linhas = [
            "",
            "Resumo da carga",
            "---------------",
            f"Agentes simulados:        {self.agentes}",
            f"Duração real:             {self.duracao:.1f} s",
            f"Mensagens enviadas:       {self.enviadas}",
            f"Falhas de envio:          {self.falhas}",
            f"Taxa média de envio:      {self.taxa} msg/s",
            f"Recebidas pelo monitor:   {ou_traco(self.recebidas)}",
            f"Descartadas pelo monitor: {ou_traco(self.descartadas)}",
            f"Perda:                    {ou_traco(self.perda, ' %')}",
            f"Máquinas online no fim:   {ou_traco(self.maquinas_online)} de {self.agentes}",
            f"Todas online após:        {ou_traco(self.tempo_todas_online, ' s')}",
        ]
        if self.recebidas is None:
            linhas.append("(dashboard inacessível: recebidas e perda não foram medidas)")
        return "\n".join(linhas)


def executar(args: argparse.Namespace, parar: Optional[threading.Event] = None) -> Resumo:
    parar = parar or threading.Event()
    ids = gerar_ids(args.prefixo, args.agentes)
    fases = {id_maquina: i * args.intervalo / len(ids) for i, id_maquina in enumerate(ids)}
    estatisticas = Estatisticas()

    contadores_iniciais = _contadores(ler_estado(args.dashboard))
    if contadores_iniciais is None:
        logger.warning("Seguindo sem o dashboard: só o envio será medido.")

    grupos = dividir_em_grupos(ids, quantidade_de_clientes(len(ids)))
    clientes = [
        ClienteCarga(i, grupo, fases, args.host, args.porta, args.intervalo, parar, estatisticas)
        for i, grupo in enumerate(grupos, start=1)
    ]
    for cliente in clientes:
        cliente.conectar()

    limite = time.monotonic() + TIMEOUT_CONEXAO
    for cliente in clientes:
        if not cliente.conectado.wait(max(0.0, limite - time.monotonic())):
            for c in clientes:
                c.encerrar()
            raise ConnectionError(
                f"Não foi possível conectar a {args.host}:{args.porta} em {TIMEOUT_CONEXAO:.0f} s."
            )

    print(
        f"Carga iniciada: {len(ids)} agentes ({ids[0]} a {ids[-1]}), "
        f"{len(clientes)} cliente{'s' if len(clientes) > 1 else ''} MQTT, intervalo {args.intervalo:g} s, "
        f"duração {args.duracao:g} s. Ctrl+C para encerrar antes."
    )

    inicio = time.monotonic()
    for cliente in clientes:
        cliente.start()

    tempo_todas_online: Optional[float] = None
    ultimo_estado: Optional[Dict[str, Any]] = None
    fim = inicio + args.duracao
    while not parar.is_set() and time.monotonic() < fim:
        if contadores_iniciais is not None and tempo_todas_online is None:
            ultimo_estado = ler_estado(args.dashboard)
            if ultimo_estado and contar_maquinas_da_carga(ultimo_estado, args.prefixo) >= len(ids):
                tempo_todas_online = round(time.monotonic() - inicio, 1)
                print(f"Todas as {len(ids)} máquinas apareceram online em {tempo_todas_online} s.")
        parar.wait(min(INTERVALO_CONSULTA, max(0.0, fim - time.monotonic())))

    parar.set()
    duracao = time.monotonic() - inicio
    for cliente in clientes:
        cliente.join(timeout=2)
        cliente.encerrar()

    recebidas = descartadas = maquinas_online = None
    if contadores_iniciais is not None:
        time.sleep(ESPERA_FINAL)
        estado_final = ler_estado(args.dashboard)
        contadores_finais = _contadores(estado_final)
        if contadores_finais is not None:
            recebidas = contadores_finais["recebidas"] - contadores_iniciais["recebidas"]
            descartadas = contadores_finais["descartadas"] - contadores_iniciais["descartadas"]
            maquinas_online = contar_maquinas_da_carga(estado_final, args.prefixo)

    return Resumo(
        agentes=len(ids),
        duracao=duracao,
        enviadas=estatisticas.enviadas,
        falhas=estatisticas.falhas,
        recebidas=recebidas,
        descartadas=descartadas,
        maquinas_online=maquinas_online,
        tempo_todas_online=tempo_todas_online,
    )


# ---------------------------------------------------------------------------
# Linha de comando
# ---------------------------------------------------------------------------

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


def ler_argumentos(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m tools.carga_mqtt",
        description="Simula vários agentes publicando ao mesmo tempo e mede o que o monitor recebeu.",
    )
    parser.add_argument("--host", default=HOST_PADRAO,
                        help=f"endereço do broker MQTT (padrão: {HOST_PADRAO})")
    parser.add_argument("--porta", type=_porta_valida, default=PORTA_PADRAO,
                        help=f"porta do broker MQTT (padrão: {PORTA_PADRAO})")
    parser.add_argument("--agentes", type=_inteiro_positivo, default=AGENTES_PADRAO,
                        help=f"quantidade de agentes simulados (padrão: {AGENTES_PADRAO})")
    parser.add_argument("--intervalo", type=_segundos_positivos, default=INTERVALO_PADRAO,
                        help=f"segundos entre publicações de cada agente (padrão: {INTERVALO_PADRAO:g})")
    parser.add_argument("--duracao", type=_segundos_positivos, default=DURACAO_PADRAO,
                        help=f"duração do teste em segundos (padrão: {DURACAO_PADRAO:g})")
    parser.add_argument("--prefixo", default=PREFIXO_PADRAO,
                        help=f"prefixo dos ids simulados, ex.: carga001 (padrão: {PREFIXO_PADRAO})")
    parser.add_argument("--dashboard", default=DASHBOARD_PADRAO,
                        help=f"URL do dashboard para ler os contadores (padrão: {DASHBOARD_PADRAO})")
    args = parser.parse_args(argv)

    ultimo_id = gerar_ids(args.prefixo, args.agentes)[-1]
    validacao = validar_id_maquina(ultimo_id)
    if not validacao.valido:
        parser.error(f"Prefixo inválido para gerar ids de máquina: {validacao.erro}")
    exemplo = montar_topico(ultimo_id, "cpu")
    if not validar_mensagem_mqtt(exemplo, payload_cpu_aleatorio(random.Random(0), timestamp_atual())).valido:
        parser.error("O prefixo gera tópicos fora do protocolo.")
    return args


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s [%(levelname)s] %(message)s",
                        datefmt="%H:%M:%S")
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
        resumo = executar(args, parar)
    except ConnectionError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    print(resumo.texto())
    return 0


if __name__ == "__main__":
    sys.exit(main())
