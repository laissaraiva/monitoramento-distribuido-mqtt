
# Arquitetura do Sistema — Equipe 06

## Objetivo

Desenvolver um sistema distribuído de monitoramento de desempenho que utiliza MQTT para transmitir métricas de CPU e memória RAM de diferentes computadores para um monitor central, com um dashboard web acessível de qualquer máquina da rede.

## Arquitetura adotada

O sistema utiliza o modelo Publisher/Subscriber, composto por quatro elementos:

1. **Agente (Publisher):** coleta periodicamente as métricas da máquina com a biblioteca psutil e publica mensagens MQTT (`agent/`).
2. **Broker (Mosquitto):** recebe as publicações dos agentes e as distribui aos assinantes interessados.
3. **Monitor central (Subscriber):** recebe as métricas usando wildcards, valida cada mensagem e atualiza o estado em memória (`server/subscriber.py` e `server/state.py`).
4. **Dashboard web (Entrega 3):** servidor Flask que roda o monitor em segundo plano e expõe o estado por uma API JSON. Uma página HTML/JS consulta essa API e mostra tabela, gráficos, alertas e erros (`server/dashboard.py` e `web/`).

## Diagrama da arquitetura

```mermaid
flowchart TD
    A[Agente 1 - CPU e RAM] --> B[Broker MQTT - Mosquitto]
    C[Agente 2 - CPU e RAM] --> B
    D[Agente N - CPU e RAM] --> B
    B --> E[MonitorCentral - Subscriber]
    E --> F[EstadoCentral: última leitura, histórico e status]
    F --> G[Servidor Flask - API /api/*]
    G --> H[Navegador 1]
    G --> I[Navegador 2]
    G --> J[Navegador N]
```

O cliente MQTT (paho) roda em thread própria (`loop_start`), e o Flask atende as requisições em outras threads (`threaded=True`). O `EstadoCentral` é protegido por `threading.Lock`.

## Hierarquia de tópicos

- `monitoramento/<id_maquina>/cpu`
- `monitoramento/<id_maquina>/memoria`

Exemplos:

- `monitoramento/maquina01/cpu`
- `monitoramento/maquina01/memoria`
- `monitoramento/maquina02/cpu`
- `monitoramento/maquina02/memoria`

## Wildcards

- `monitoramento/+/cpu`: CPU de todas as máquinas.
- `monitoramento/+/memoria`: memória de todas as máquinas.
- `monitoramento/+/+`: as duas métricas de todas as máquinas (padrão).
- `monitoramento/#`: todos os tópicos abaixo de monitoramento.

O filtro de assinatura pode ser trocado em tempo de execução pela interface (`POST /api/filtro`). O novo filtro é validado por `common/filtros.py` antes do `unsubscribe`/`subscribe`.

## Qualidade de serviço

É utilizado QoS 0 nas publicações periódicas.

Essa escolha reduz o custo de comunicação e é adequada ao cenário de monitoramento contínuo, no qual novas leituras são publicadas regularmente.

A entrega de cada mensagem não é garantida.

## Métricas monitoradas

1. CPU: uso geral e por núcleo lógico.
2. Memória RAM: total, utilizada e livre.

Intervalo de coleta: 5 segundos, configurável.

## Estado central

O monitor central mantém uma estrutura em memória organizada pelo identificador de cada máquina (`server/state.py`):

- últimas métricas de CPU e memória e horário da última atualização;
- histórico de até 120 pontos por máquina e métrica (percentual de uso), usado nos gráficos;
- status de disponibilidade, calculado a cada consulta: `indisponivel` quando a máquina passa mais que `timeout_agente` segundos (padrão 15 s, três vezes o intervalo do agente) sem publicar, e `online` de novo assim que chega uma leitura.

O estado não é persistido: ao reiniciar o monitor, ele recomeça vazio.

## API do dashboard

| Rota | Função |
|---|---|
| `GET /api/estado` | Broker (conectado, host, porta, erro), filtro, timeout, contadores, máquinas com status e eventos recentes |
| `GET /api/historico` | Histórico de CPU e memória (%) por máquina. Aceita `?maquina=<id>` (repetível) e `?pontos=N` (só os N pontos mais recentes) |
| `POST /api/filtro` | Troca o filtro de assinatura; filtro inválido devolve 400 com erro em português |
| `POST /api/broker` | Troca host e porta do broker e reconecta; dados inválidos devolvem 400 |

Toda rota `/api/*` devolve JSON, inclusive em erros 400, 404, 405 e 500. O navegador consulta `/api/estado` a cada 2 s e `/api/historico` a cada 3 s. Os gráficos pedem primeiro `?pontos=1` (a leitura mais recente de cada máquina, para escolher as 10 com maior uso) e depois o histórico completo só dessas máquinas, com `?maquina=`. Assim, o tamanho da resposta não cresce com o número de máquinas monitoradas.

## Formato das mensagens

As mensagens são transmitidas em JSON. A definição dos campos, das unidades, dos timestamps e das regras de validação está em `docs/protocol.md`.

## Segurança e ambiente

- `config/mosquitto.conf`: broker em `127.0.0.1:1883`, só acesso local.
- `config/mosquitto-lan.conf`: broker em `0.0.0.0:1883`, para agentes de outras máquinas da rede do laboratório.
- O dashboard escuta em `0.0.0.0:8080` por padrão.

Não há autenticação nem TLS no broker nem no dashboard. Essa configuração deve ser usada apenas em rede confiável. Autenticação e comunicação segura deveriam ser configuradas antes de expor o sistema a uma rede externa.
