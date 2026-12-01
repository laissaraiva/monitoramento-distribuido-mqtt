# Testes de carga — Entrega 4

Relatório dos testes de carga do monitoramento distribuído. Os testes medem se o monitor recebe todas as mensagens quando muitos agentes publicam ao mesmo tempo e se o dashboard continua respondendo rápido com vários navegadores abertos.

## 1. Ambiente

**Data:** 01/12/2026
**Commit testado:** `f657ec2`

| Item | Valor |
|---|---|
| Máquina | Ambiente Linux em nuvem, 2 vCPUs Intel Xeon 2,1 GHz, 8 GB de RAM |
| Sistema operacional | Ubuntu 24.04 |
| Python | 3.13, paho-mqtt 2.2.0, Flask 3.1.3 |
| Broker | amqtt 0.12.2 (broker MQTT em Python) em `127.0.0.1:1883`, sem autenticação, como o `config/mosquitto.conf` |
| Dashboard | `python -m server.dashboard` (padrões: timeout 15 s, porta 8080) |

Broker, dashboard e os dois simuladores rodaram no mesmo computador. O Mosquitto não pôde ser instalado nesse ambiente, então foi usado o amqtt, outro broker MQTT 3.1.1. O monitor e os simuladores são os mesmos do repositório e não dependem do broker. Com o Mosquitto, que é escrito em C, espera-se no mínimo o mesmo desempenho do lado do broker. A cada cenário, o dashboard foi reiniciado para começar sem máquinas nem histórico.

## 2. Ferramentas

- **`tools/carga_mqtt.py`** simula agentes. Cada agente simulado publica CPU e memória válidas (mesmo formato de `docs/protocol.md`), com QoS 0, espalhadas ao longo do intervalo. A perda é calculada pela diferença entre as mensagens enviadas e o aumento do contador `recebidas` do dashboard.
- **`tools/carga_http.py`** simula navegadores. Cada cliente consulta `/api/estado` a cada 2 s e `/api/historico` a cada 3 s, como a página faz, e mede o tempo de cada resposta.
- **CPU e memória do processo do dashboard** foram lidas com `ps -o %cpu=,rss=` no meio de cada cenário.

A carga HTTP começa 10 s depois da carga MQTT, para as máquinas já estarem no dashboard.

## 3. Cenários

| Cenário | Agentes | Intervalo | Mensagens/s esperadas | Navegadores | Duração da carga HTTP |
|---|---|---|---|---|---|
| Real | 10 | 5 s | 4 | 5 | 60 s |
| Médio | 50 | 5 s | 20 | 10 | 60 s |
| Alto | 200 | 5 s | 80 | 20 | 120 s |
| Estresse | 200 | 1 s | 400 | 20 | 60 s |

Comando usado (exemplo do cenário Alto):

```bash
python -m tools.carga_mqtt --agentes 200 --intervalo 5 --duracao 135 --prefixo alto & sleep 10; \
  (sleep 60; ps -o %cpu=,rss= -p $(pgrep -f server.dashboard)) & \
  python -m tools.carga_http --clientes 20 --duracao 120; wait
```

## 4. Resultados

### MQTT (agentes → broker → monitor)

| Cenário | Enviadas | Recebidas | Perda | Taxa de envio | Todas online após |
|---|---|---|---|---|---|
| Real | 300 | 300 | 0.0 % | 4.0 msg/s | 5.0 s |
| Médio | 1500 | 1500 | 0.0 % | 20.0 msg/s | 5.0 s |
| Alto | 10800 | 10800 | 0.0 % | 80.0 msg/s | 5.0 s |
| Estresse | 30000 | 30000 | 0.0 % | 400.0 msg/s | 1.0 s |

Nenhuma falha de envio e nenhuma mensagem descartada em todos os cenários. No fim de cada cenário, todas as máquinas simuladas estavam online no dashboard.

### HTTP (navegadores → dashboard)

| Cenário | Rota | Requisições | Erros | Médio (ms) | p95 (ms) | Máx (ms) | Resposta (KB) |
|---|---|---|---|---|---|---|---|
| Real | `/api/estado` | 150 | 0 | 2.1 | 2.6 | 5.4 | 2.5 |
| Real | `/api/historico` | 101 | 0 | 1.9 | 2.4 | 5.3 | 7.7 |
| Médio | `/api/estado` | 298 | 0 | 2.3 | 3.1 | 11 | 9.4 |
| Médio | `/api/historico` | 201 | 0 | 2.8 | 4.1 | 8.7 | 38.3 |
| Alto | `/api/estado` | 1195 | 0 | 3 | 4.2 | 15 | 30.9 |
| Alto | `/api/historico` | 801 | 0 | 9.1 | 18.2 | 40.3 | 263.3 |
| Estresse | `/api/estado` | 595 | 0 | 3.2 | 4.6 | 23.9 | 31.8 |
| Estresse | `/api/historico` | 401 | 0 | 24.4 | 45 | 75 | 740.4 |

Nenhuma requisição deu erro. Nos testes, os clientes pedem `/api/historico` **sem filtros**, que é o pior caso: o histórico de todas as máquinas. A página real pede só `?pontos=1` e o histórico das 10 máquinas exibidas (`?maquina=`).

### Processo do dashboard

| Cenário | CPU do processo | Memória (RSS) |
|---|---|---|
| Real | 1.0 % | 34 MB |
| Médio | 2.2 % | 35 MB |
| Alto | 7.7 % | 39 MB |
| Estresse | 19.8 % | 46 MB |

O `ps` mostra a CPU média desde o início do processo, que foi reiniciado a cada cenário, e a memória residente no meio do teste.

## 5. Conclusão

O sistema aguentou todos os cenários **sem perda de mensagens e sem erros HTTP**, até 200 agentes publicando a cada 1 s (400 mensagens/s) com 20 navegadores abertos.

- **MQTT:** a perda foi 0% em todos os cenários. As máquinas apareceram no dashboard dentro do primeiro intervalo de publicação (5 s, ou 1 s no estresse). O monitor usou menos de 20% de uma CPU no pior caso.
- **`/api/estado`:** ficou abaixo de 5 ms no p95 em todos os cenários. A resposta cresce com o número de máquinas (cerca de 31 KB com 200), mas continua pequena.
- **Limite encontrado:** o `/api/historico` sem filtros. A resposta cresce com máquinas × pontos guardados e chegou a 740 KB e 45 ms de p95 no estresse. Com o histórico cheio (120 pontos), passaria de 1 MB por requisição, a cada 3 s por navegador. Por isso a página usa `?pontos=1` e `?maquina=`, e o custo para quem usa a interface não cresce com o total de máquinas.
- **Memória:** subiu de 34 MB para 46 MB com 200 máquinas, limitada pelo teto de 120 pontos por métrica.

O próximo gargalo provável é o servidor de desenvolvimento do Flask com muitos navegadores, e não o MQTT. Para mais de 20 usuários simultâneos, valeria um servidor WSGI de produção.

## 6. Como repetir

1. Suba o broker (`mosquitto -c config/mosquitto.conf -v`) e o dashboard (`python -m server.dashboard`).
2. Rode o comando do cenário (seção 3), sem outros agentes publicando.
3. Reinicie o dashboard antes do próximo cenário.

Para testar em rede, rode os simuladores em outra máquina com `--host <ip-do-broker>` e `--dashboard http://<ip-do-dashboard>:8080` (carga MQTT) ou `--url http://<ip-do-dashboard>:8080` (carga HTTP).
