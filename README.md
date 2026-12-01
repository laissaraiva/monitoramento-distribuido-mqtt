# Monitoramento Distribuído de Desempenho via MQTT

**Universidade Federal de Pernambuco (UFPE)**
**Centro de Informática (CIn)**
**Disciplina:** CIN0143 — Introdução aos Sistemas Distribuídos e Redes de Computadores
**Equipe:** 06

## 1. Descrição do projeto

Sistema distribuído para monitorar o desempenho de computadores usando o protocolo MQTT e a arquitetura Publisher/Subscriber.

Cada computador monitorado roda um **agente** que coleta CPU e memória RAM e publica no broker **Eclipse Mosquitto**. O **monitor central** assina os tópicos com wildcards, valida as mensagens, guarda o estado e o histórico em memória e serve um **dashboard web** que pode ser aberto no navegador de qualquer máquina da rede.

Na Entrega 3, a interface principal deixou de ser a tabela no terminal e passou a ser o dashboard gráfico (`python -m server.dashboard`), com:

- tabela de todas as máquinas com as duas métricas;
- gráficos de evolução de CPU e memória por máquina;
- alerta visual de máquina indisponível quando o agente para de publicar;
- filtros e ordenação na tela;
- aviso visual de perda de conexão com o broker e com o servidor do dashboard;
- troca do filtro de assinatura MQTT e do broker (host e porta) pela própria tela.

Na Entrega 4, o sistema ganhou **testes de carga** (`tools/carga_mqtt.py` e `tools/carga_http.py`) e ajustes para funcionar bem com muitas máquinas. A faixa de alertas mostra no máximo 10 nomes, a tabela tem rolagem própria, os gráficos mostram as 10 máquinas com maior uso e a API de histórico aceita filtros (`?maquina=` e `?pontos=`).

## 2. Tecnologias utilizadas

| Tecnologia | Finalidade |
|---|---|
| Python 3 | Agentes, monitor central e servidor do dashboard |
| MQTT / Eclipse Mosquitto | Protocolo e broker de mensagens |
| Paho MQTT | Cliente MQTT em Python |
| psutil | Coleta das métricas de CPU e memória |
| Flask | Servidor web do dashboard e API JSON |
| HTML, CSS e JavaScript | Interface gráfica no navegador |
| Chart.js 4.4.7 | Gráficos (cópia local em `web/vendor/`, funciona sem internet) |
| unittest | Testes automatizados |

### Justificativa da escolha

O MQTT é leve e apropriado para envio periódico de métricas. O Publisher/Subscriber desacopla os agentes do monitor: nenhum agente conhece o monitor, só o broker.

A interface é **web local** porque qualquer máquina do laboratório abre `http://<ip-do-servidor>:8080` sem instalar nada, permitindo vários usuários ao mesmo tempo. Uma janela desktop só apareceria na máquina que a executa.

O navegador consulta a API a cada 2 s (tabela) e a cada 3 s (gráficos). Isso basta para a tela se atualizar sozinha, sem WebSocket nem SSE.

## 3. Arquitetura do sistema

```text
 Agente maquina01 ─┐
 Agente maquina02 ─┼──► Broker MQTT ───► MonitorCentral (paho, thread própria)
 Agente maquinaNN ─┘    (Mosquitto)        │ valida (common/validation.py)
                                           ▼
                                      EstadoCentral (server/state.py)
                                      última leitura + histórico + status
                                           │
                                           ▼
                                  Servidor Flask (server/dashboard.py)
                                  GET /api/estado   GET /api/historico
                                  POST /api/filtro  POST /api/broker
                                           │  HTTP (consulta a cada 2–3 s)
                                           ▼
                         Navegadores em qualquer máquina da rede
                         (web/index.html, app.js, filtros.js, charts.js)
```

- **Agente (`agent/`)**: coleta CPU e memória com `psutil` e publica a cada 5 s.
- **Broker (Mosquitto)**: encaminha as publicações aos assinantes.
- **MonitorCentral (`server/subscriber.py`)**: assina `monitoramento/+/+` (ou outro filtro), valida cada mensagem e atualiza o estado. Mensagens inválidas são descartadas e registradas nos eventos. Pode rodar com a tabela no terminal (`python -m server.subscriber`, da Entrega 2) ou em segundo plano dentro do dashboard.
- **EstadoCentral (`server/state.py`)**: guarda, por máquina, a última leitura de CPU e memória, o horário da última atualização e um **histórico** de até 120 pontos por métrica. O **status** (`online` ou `indisponivel`) é calculado a cada consulta: a máquina fica indisponível quando passa mais tempo que o `--timeout-agente` (padrão 15 s) sem publicar, e volta a `online` sozinha ao chegar uma nova leitura.
- **Dashboard (`server/dashboard.py` + `web/`)**: Flask servindo a página e a API JSON. Toda rota `/api/*` responde JSON, inclusive em erro. O `GET /api/historico` aceita `?maquina=<id>` (repetível, só as máquinas pedidas) e `?pontos=N` (só os N pontos mais recentes). Os gráficos usam esses filtros para não baixar o histórico de todas as máquinas a cada 3 s.

A documentação detalhada da arquitetura está em [docs/architecture.md](docs/architecture.md).

## 4. Métricas monitoradas

- **CPU:** percentual geral de uso (e uso por núcleo no campo `detalhes`).
- **Memória RAM:** memória usada em MB (e total, livre e percentual no campo `detalhes`).

O intervalo de publicação padrão é **5 segundos** (`--intervalo` no agente). Os gráficos mostram o **percentual de uso** das duas métricas.

## 5. Hierarquia de tópicos MQTT

```text
monitoramento/<id_maquina>/cpu
monitoramento/<id_maquina>/memoria
```

### Utilização de wildcards

| Assinatura | Finalidade |
|---|---|
| `monitoramento/+/+` | CPU e memória de todas as máquinas (padrão) |
| `monitoramento/+/cpu` | Só CPU de todas as máquinas |
| `monitoramento/+/memoria` | Só memória de todas as máquinas |
| `monitoramento/maquina01/+` | Todas as métricas de uma máquina |
| `monitoramento/#` | Tudo abaixo de `monitoramento` |

`+` representa exatamente um nível e `#` todos os níveis restantes (só no último nível). O filtro pode ser trocado **na tela** e é validado por `common/filtros.py`. Ele precisa começar com `monitoramento/`, não pode ter níveis vazios nem espaços, e `+`/`#` precisam ocupar o nível inteiro.

### Qualidade de serviço (QoS)

Usamos **QoS 0**: as leituras são periódicas, então uma mensagem perdida é substituída pela seguinte, sem o custo de confirmações.

## 6. Formato das mensagens

Mensagens em JSON, conforme [docs/protocol.md](docs/protocol.md):

```json
{ "valor": 25.5, "unidade": "%",  "timestamp": "2026-11-29T18:00:00-03:00" }
{ "valor": 8192, "unidade": "MB", "timestamp": "2026-11-29T18:00:00-03:00" }
```

O agente também envia o campo opcional `detalhes` (uso por núcleo; memória total, livre e percentual). Mensagens sem campos obrigatórios ou com valores fora da faixa (por exemplo, CPU acima de 100%) são descartadas, e o motivo aparece no painel de eventos do dashboard.

## 7. Modelagem do estado central

O `EstadoCentral` (`server/state.py`) guarda tudo em memória, protegido por `threading.Lock`, porque o cliente MQTT e as requisições do Flask rodam em threads diferentes:

- por máquina: identificador, última CPU, última memória e horário da última atualização;
- histórico por máquina e métrica: fila com no máximo 120 pontos `{"t": <ISO>, "valor": <percentual>}`, ou seja, cerca de 10 minutos a 5 s por leitura;
- `snapshot_dashboard()`: calcula o status de cada máquina comparando o horário atual com a última atualização e o `timeout_agente`.

Cada máquina tem seu próprio registro, então a atualização de um agente não sobrescreve a dos outros. O estado **não é persistido**: ao reiniciar o dashboard, o histórico recomeça vazio.

## 8. Estrutura do repositório

```text
monitoramento-distribuido-mqtt/
├── agent/
│   ├── collector.py          # coleta CPU e memória com psutil
│   └── publisher.py          # agente MQTT (python -m agent.publisher)
├── common/
│   ├── validation.py         # validação do protocolo das mensagens
│   └── filtros.py            # validação do filtro de assinatura digitado na tela
├── config/
│   ├── mosquitto.conf        # broker só local (127.0.0.1)
│   └── mosquitto-lan.conf    # broker aberto na rede do laboratório (0.0.0.0)
├── docs/
│   ├── architecture.md
│   ├── protocol.md
│   ├── testing.md            # testes da Entrega 2
│   ├── testes-agentes-entrega2.md
│   ├── testing-entrega3.md   # relatório de testes da Entrega 3
│   └── testes-carga.md       # relatório dos testes de carga (Entrega 4)
├── server/
│   ├── state.py              # EstadoCentral: última leitura, histórico e status
│   ├── subscriber.py         # MonitorCentral (terminal ou segundo plano)
│   └── dashboard.py          # servidor Flask + API (python -m server.dashboard)
├── web/
│   ├── index.html            # página única do dashboard
│   ├── style.css
│   ├── app.js                # tabela, faixas, eventos, formulários de filtro e broker
│   ├── filtros.js            # filtros e ordenação locais da tabela
│   ├── charts.js             # gráficos de evolução (Chart.js)
│   └── vendor/chart.umd.min.js
├── tools/
│   ├── carga_mqtt.py         # simula muitos agentes publicando (python -m tools.carga_mqtt)
│   └── carga_http.py         # simula muitos navegadores no dashboard (python -m tools.carga_http)
├── tests/                    # testes automatizados (unittest)
├── requirements.txt
└── README.md
```

## 9. Instalação do ambiente

### Pré-requisitos

- **Python 3.9 ou superior** (testado com 3.13).
- **Eclipse Mosquitto**, só na máquina que vai rodar o broker:
  - Windows: instalador em https://mosquitto.org/download/ (instala em `C:\Program Files\mosquitto`).
  - macOS: `brew install mosquitto`.
  - Linux (Debian/Ubuntu): `sudo apt install mosquitto mosquitto-clients`.
- Um navegador atual (Chrome, Edge, Safari ou Firefox). Não é preciso internet: o Chart.js está no repositório.

### Clonar e criar o ambiente Python

```bash
git clone https://github.com/laissaraiva/monitoramento-distribuido-mqtt.git
cd monitoramento-distribuido-mqtt
```

Windows (PowerShell):

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

O `requirements.txt` instala `paho-mqtt`, `psutil` e `flask`. Faça isso em **todas** as máquinas que vão rodar agente ou dashboard.

Para conferir a instalação:

```bash
python -m server.dashboard --help
```

No Windows, sem ativar o `.venv`, use sempre `.\.venv\Scripts\python.exe` no lugar de `python` nos comandos abaixo.

### Configuração do broker

| Arquivo | Uso |
|---|---|
| `config/mosquitto.conf` | `listener 1883 127.0.0.1`: só aceita conexões da própria máquina (testes locais). |
| `config/mosquitto-lan.conf` | `listener 1883 0.0.0.0`: aceita agentes de outras máquinas da rede. |

> **Atenção:** as duas configurações usam `allow_anonymous true`, sem senha e sem TLS. Use a de rede só na rede do laboratório.

### Firewall

Na máquina do broker e do dashboard, libere as portas **1883** (MQTT) e **8080** (dashboard).

Windows, em um PowerShell **como administrador**:

```powershell
netsh advfirewall firewall add rule name="Mosquitto 1883" dir=in action=allow protocol=TCP localport=1883
netsh advfirewall firewall add rule name="Dashboard 8080" dir=in action=allow protocol=TCP localport=8080
```

Se o Windows perguntar se o Python ou o Mosquitto podem acessar a rede, permita em **redes privadas**. No macOS, aceite o aviso *"Permitir conexões de entrada"* para o Python e o Mosquitto. No Linux com `ufw`: `sudo ufw allow 1883/tcp` e `sudo ufw allow 8080/tcp`.

## 10. Como executar o projeto

Todos os comandos são executados na raiz do repositório. Os passos abaixo seguem a ordem recomendada, mas ela é flexível: agentes e dashboard reconectam sozinhos quando o broker sobe depois.

Para descobrir o IP da máquina do broker: `ipconfig` no Windows, `ipconfig getifaddr en0` no macOS ou `ip addr` no Linux. Use o IPv4 da rede local, por exemplo `192.168.0.10`.

### Passo 1 — Broker (máquina A)

Em rede (várias máquinas):

```powershell
# Windows
& "C:\Program Files\mosquitto\mosquitto.exe" -c ".\config\mosquitto-lan.conf" -v
```

```bash
# Linux/macOS
mosquitto -c config/mosquitto-lan.conf -v
```

Só local (tudo na mesma máquina): troque `mosquitto-lan.conf` por `mosquitto.conf`.

> Se aparecer erro de porta em uso, já há um Mosquitto rodando como serviço. Pare-o (Windows: `net stop mosquitto` como administrador; macOS: `brew services stop mosquitto`) ou use o serviço existente.

### Passo 2 — Dashboard (normalmente na máquina A)

```bash
python -m server.dashboard --host 127.0.0.1
```

Se o dashboard estiver em outra máquina, use `--host <ip-do-broker>`. Opções úteis:

| Opção | Padrão | Descrição |
|---|---|---|
| `--host` / `--porta` | `127.0.0.1` / `1883` | Broker inicial (dá para trocar na tela) |
| `--filtro` | `monitoramento/+/+` | Filtro de assinatura inicial (dá para trocar na tela) |
| `--timeout-agente` | `15` (mínimo 2) | Segundos sem dados até a máquina ficar indisponível |
| `--web-host` / `--web-porta` | `0.0.0.0` / `8080` | Onde o dashboard escuta |
| `--log` | `monitor.log` | Arquivo de log |

Ao subir, ele imprime os endereços de acesso:

```text
Broker MQTT: 127.0.0.1:1883 | filtro: monitoramento/+/+ | timeout: 15 s
Dashboard disponível em:
  http://localhost:8080
  http://192.168.0.10:8080
Ctrl+C para encerrar.
```

### Passo 3 — Agentes (um por máquina monitorada)

Em cada máquina, com um `--id` **diferente**:

```bash
python -m agent.publisher --id maquina01 --host <ip-do-broker>
python -m agent.publisher --id maquina02 --host <ip-do-broker>   # em outra máquina
python -m agent.publisher --id maquina03 --host <ip-do-broker>   # em outra máquina
```

Sem `--id`, o agente usa o nome da máquina. Para testar tudo num só computador, abra três terminais e use `--host 127.0.0.1` com ids diferentes.

### Passo 4 — Abrir a interface

No navegador da máquina A: **http://localhost:8080**. Em qualquer outra máquina da rede, use o endereço com o IP que o dashboard imprimiu, por exemplo **http://192.168.0.10:8080**.

Em cerca de 10 s as máquinas aparecem na tabela e nos gráficos, sem precisar apertar F5. Host, porta do broker e filtro de assinatura podem ser trocados pela própria tela, sem reiniciar nada.

> No macOS, a porta 5000 costuma estar ocupada pelo AirPlay, mas a 8080 (padrão) não. Se a 8080 estiver em uso, rode com `--web-porta 8081`.

### Modo terminal (Entrega 2)

O monitor com tabela no terminal continua disponível:

```bash
python -m server.subscriber --host <ip-do-broker>
```

## 11. Interface gráfica

Tudo fica numa única página, `web/index.html`:

| Área | O que faz |
|---|---|
| **Faixas no topo** | Vermelha *"Sem conexão com o servidor do dashboard"* quando o navegador não alcança a API. Âmbar quando o **broker está desconectado**, com o motivo. Vermelha listando as **máquinas indisponíveis**, com no máximo 10 nomes e um botão *e mais N*, que filtra a tabela pelas indisponíveis. As faixas somem sozinhas quando o problema é resolvido. |
| **Resumo** | Estado do broker (host:porta), filtro ativo, nº de máquinas (online e indisponíveis, timeout), mensagens recebidas e descartadas, horário do servidor. |
| **Tabela de máquinas** | Todas as máquinas com status, CPU (% com barra), memória (MB e % com barra) e tempo desde a última leitura. Máquina indisponível fica com a **linha vermelha**. Com o broker fora, as linhas ficam âmbar com *"sem dados (broker offline)"*. A tabela tem rolagem própria, para continuar usável com centenas de máquinas. |
| **Filtros e ordenação** | Busca por nome da máquina, métrica (todas, CPU, memória), status, valor mínimo (%), ordenação por máquina, CPU ou memória, crescente ou decrescente, e botão *Limpar*. Valem **só no seu navegador**: cada usuário filtra sem afetar os outros. |
| **Gráficos de evolução** | Uso de CPU (%) e de memória (%) ao longo do tempo, uma linha por máquina. O seletor *Exibir* mostra todas ou uma máquina. Com mais de 10 máquinas, *Todas* vira *Top 10 com maior uso (de N)*, para os gráficos continuarem legíveis. Mostram o histórico já guardado ao abrir a página. Falha ao carregar o histórico aparece em texto sobre os gráficos. |
| **Filtro de assinatura MQTT** | Muda o tópico assinado **pelo servidor** (vale para todos os navegadores). Tem atalhos *Todas*, *Só CPU* e *Só memória*, e o botão *Aplicar* mostra "Aplicando...". Filtro inválido mostra o erro em português abaixo do campo e nada muda. |
| **Broker MQTT** | Troca host e porta do broker e reconecta. Dados inválidos (por exemplo, porta 99999) mostram o erro abaixo do campo. |
| **Eventos recentes** | Últimos eventos do monitor: conexões, quedas, trocas de filtro e **mensagens descartadas com o motivo**. Avisos aparecem destacados. |

## 12. Demonstrações

### 12.1 Queda de um agente

1. Suba o broker, o dashboard e **três agentes** (`maquina01`, `maquina02`, `maquina03`). Confira as três como **ONLINE**.
2. No terminal do `maquina02`, aperte **Ctrl+C**.
3. Resultado esperado em até **15 s** (o `--timeout-agente` padrão):
   - a linha do `maquina02` fica **vermelha** com status *INDISPONÍVEL*;
   - aparece a **faixa vermelha** de máquinas indisponíveis;
   - a linha do `maquina02` nos gráficos **para de crescer**;
   - as outras máquinas seguem normais.
4. Rode de novo `python -m agent.publisher --id maquina02 --host <ip-do-broker>`. Em até 5 s a máquina **volta a ONLINE sozinha** e a faixa some.

### 12.2 Queda do broker

1. Pare o Mosquitto (Ctrl+C no terminal dele).
2. Em poucos segundos aparece a **faixa âmbar** *"Broker MQTT desconectado"* com o motivo, as linhas ficam âmbar com *"sem dados (broker offline)"* e o painel de eventos mostra as tentativas de reconexão.
3. Suba o Mosquitto de novo. O dashboard e os agentes reconectam sozinhos, a faixa some e os dados voltam.

### 12.3 Troca de broker pela tela

1. No painel *Broker MQTT*, informe a porta `99999` e clique em *Reconectar*. Aparece *"A porta deve estar entre 1 e 65535."* e nada muda.
2. Informe o IP e a porta `1883` do broker correto. O monitor reconecta, refaz a assinatura e os dados continuam chegando.

### 12.4 Troca do filtro de assinatura

1. Clique em *Só CPU* e *Aplicar*. Só a CPU continua sendo atualizada, e o filtro ativo muda em todos os navegadores em até 2 s.
2. Digite `x` e aplique. Aparece o erro em português e o filtro não muda.
3. Clique em *Todas* e *Aplicar* para voltar ao normal.

### 12.5 Mensagem inválida

Com o `mosquitto_pub` (vem com o Mosquitto):

```bash
mosquitto_pub -h <ip-do-broker> -t monitoramento/maquina01/cpu -m "{}"
mosquitto_pub -h <ip-do-broker> -t monitoramento/maquina01/cpu -m '{"valor": 150, "unidade": "%", "timestamp": "2026-11-29T18:00:00-03:00"}'
```

No Windows (PowerShell), use `& "C:\Program Files\mosquitto\mosquitto_pub.exe"` no lugar de `mosquitto_pub`. O painel de eventos de **todos** os navegadores mostra o motivo do descarte (*campos obrigatórios ausentes* e *valor de CPU fora da faixa*), o contador de descartadas sobe e os dados da máquina real não mudam.

## 13. Testes realizados

### Testes automatizados

```powershell
# Windows
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py" -v
```

```bash
# Linux/macOS
python -m unittest discover -s tests -p "test*.py" -v
```

Resultado na `main` da Entrega 4: **274 testes, todos aprovados**.

| Arquivo | Testes | O que cobre |
|---|---|---|
| `test_validation.py` | 46 | Validação do protocolo das mensagens |
| `test_dashboard_api.py` | 56 | Rotas `/api/*`, formato do contrato, filtros `?maquina=` e `?pontos=`, erros 400/404/405/500 sempre em JSON |
| `test_subscriber_dashboard.py` | 39 | Execução em segundo plano, troca de filtro e de broker, estado do broker |
| `test_visualizacao.py` | 33 | Tabela do terminal (Entrega 2) |
| `test_state_dashboard.py` | 25 | Histórico, limite de 120 pontos, timeout e retorno a online |
| `test_state.py` | 17 | Estado central e concorrência |
| `test_carga_http.py` | 23 | Simulador de navegadores: medições, percentis, argumentos |
| `test_carga_mqtt.py` | 21 | Simulador de agentes: ids, mensagens no protocolo, perda, argumentos |
| `test_filtros.py` | 6 | Filtros de assinatura aceitos e rejeitados |
| `test_publisher.py` | 4 | Agente |
| `test_integration.py` | 4 | Integração agente → monitor |

### Testes de carga

Dois scripts, só com a biblioteca padrão e o `paho-mqtt`, medem o sistema sob carga:

- **`tools/carga_mqtt.py`**: simula N agentes (`carga001`, `carga002`...) publicando CPU e memória válidas. No fim, compara as mensagens enviadas com o contador de recebidas do dashboard (perda %) e mede em quanto tempo todas as máquinas apareceram online.
- **`tools/carga_http.py`**: simula N navegadores consultando `/api/estado` a cada 2 s e `/api/historico` a cada 3 s. Mede, por rota, requisições, erros, tempo médio, p95, máximo e tamanho das respostas. Com `--rajada`, faz requisições sem espera, para achar o limite.

Com o broker e o dashboard rodando:

```bash
python -m tools.carga_mqtt --agentes 200 --intervalo 5 --duracao 135
python -m tools.carga_http --clientes 20 --duracao 120      # em outro terminal, junto com a carga MQTT
```

Rode a carga sem outros agentes publicando: os contadores do dashboard são globais, e mensagens de fora entrariam na conta.

Resultados (detalhes, ambiente e conclusão em [docs/testes-carga.md](docs/testes-carga.md)):

| Cenário | Agentes / intervalo | Navegadores | Mensagens enviadas → recebidas | Perda | p95 `/api/estado` | p95 `/api/historico` (sem filtro) |
|---|---|---|---|---|---|---|
| Real | 10 / 5 s | 5 | 300 → 300 | 0 % | 2,6 ms | 2,4 ms |
| Médio | 50 / 5 s | 10 | 1.500 → 1.500 | 0 % | 3,1 ms | 4,1 ms |
| Alto | 200 / 5 s | 20 | 10.800 → 10.800 | 0 % | 4,2 ms | 18,2 ms |
| Estresse | 200 / 1 s | 20 | 30.000 → 30.000 | 0 % | 4,6 ms | 45 ms |

Nenhuma requisição HTTP deu erro. O ponto que mais cresce com a carga é o `/api/historico` sem filtros (740 KB por resposta no estresse). Por isso, a página pede só o histórico das máquinas exibidas.

### Testes dos cenários

Os oito cenários do roteiro foram executados com sucesso: subida, vários usuários, filtro de assinatura, queda de agente, queda do broker, queda do dashboard, mensagem inválida e troca de broker. A execução foi em uma máquina Windows, com broker, dashboard, três agentes e navegador no mesmo computador. O roteiro, o ambiente e os resultados estão em [docs/testing-entrega3.md](docs/testing-entrega3.md), que também traz os comandos para repetir o teste com os agentes em máquinas diferentes (`config/mosquitto-lan.conf` e `--host <ip-do-broker>`).

Os testes das entregas anteriores estão em [docs/testing.md](docs/testing.md) e [docs/testes-agentes-entrega2.md](docs/testes-agentes-entrega2.md).

## 14. Estado atual do projeto

- Agentes que publicam CPU e memória a cada 5 s, em várias máquinas ao mesmo tempo.
- Broker Mosquitto com configuração local e de rede.
- Monitor central com wildcards, validação das mensagens e reconexão automática.
- Estado em memória com histórico (120 pontos por métrica) e status de disponibilidade por timeout.
- Dashboard web acessível de qualquer máquina da rede, com:
  - tabela;
  - gráficos;
  - alertas de indisponibilidade;
  - filtros e ordenação locais;
  - troca de filtro de assinatura e de broker pela tela;
  - faixas de erro;
  - painel de eventos.
- Monitor em terminal da Entrega 2 mantido.
- Testes de carga com simuladores de agentes e de navegadores (até 200 agentes e 20 navegadores simultâneos).
- 274 testes automatizados.

## 15. Limitações

- **Sem autenticação nem criptografia:** o broker aceita conexões anônimas e sem TLS, e o dashboard não tem login. Qualquer pessoa na rede pode publicar no broker, abrir o dashboard e trocar o filtro ou o broker. Use só em rede confiável (laboratório).
- **Estado só em memória:** ao reiniciar o dashboard, a lista de máquinas e o histórico recomeçam vazios. O histórico guarda no máximo 120 pontos por métrica (cerca de 10 minutos).
- **Servidor de desenvolvimento do Flask:** adequado para o laboratório, não para produção.
- **Atualização por consulta periódica:** a tela consulta a API a cada 2 s (tabela) e 3 s (gráficos), então há até cerca de 2–3 s de atraso além do intervalo de 5 s do agente.
- **Configurações globais:** o filtro de assinatura e o broker valem para todos os usuários, porque há um único monitor. Só os filtros e a ordenação da tabela são individuais.
- **QoS 0:** uma leitura pode ser perdida. A seguinte a substitui.
- **Testes de carga em um único computador:** broker, dashboard e simuladores rodaram na mesma máquina, com o broker amqtt no lugar do Mosquitto (detalhes em `docs/testes-carga.md`). Os testes chegaram a 200 agentes e 20 navegadores; acima disso, o servidor de desenvolvimento do Flask é o limite provável.
- **Teste registrado em uma única máquina:** os cenários foram executados com todos os componentes no mesmo computador. A configuração de rede (`mosquitto-lan.conf`, dashboard em `0.0.0.0`) está pronta para máquinas diferentes, mas esse teste não está registrado.
