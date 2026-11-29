# Relatório de testes — Entrega 3

Relatório dos testes do dashboard web. Os oito cenários seguem o roteiro do plano de divisão da Entrega 3.

## 1. Ambiente

**Data:** 29/11/2026
**Execução:** Pessoa 4, em uma única máquina Windows, com broker, dashboard, três agentes e navegador no mesmo computador (`127.0.0.1`).

| Máquina | Papel | Sistema operacional |
|---|---|---|
| Computador da Pessoa 4 | Broker, dashboard, agentes `maquina01` a `maquina03` e navegador | Windows |

**Commit testado:** `c9cd0f7` (main com filtros locais e gráficos)

### Comandos usados

```bash
mosquitto -c config/mosquitto.conf -v
python -m server.dashboard --host 127.0.0.1
python -m agent.publisher --id maquina01 --host 127.0.0.1
python -m agent.publisher --id maquina02 --host 127.0.0.1
python -m agent.publisher --id maquina03 --host 127.0.0.1
# navegador: http://localhost:8080
```

Para repetir em máquinas diferentes, use `config/mosquitto-lan.conf` no broker e `--host <ip-do-broker>` nos agentes, e abra `http://<ip-do-broker>:8080` nos navegadores (ver README, seção 10).

## 2. Testes automatizados

Comando: `python -m unittest discover -s tests -p "test*.py" -v`

| Sistema | Python | Resultado |
|---|---|---|
| Linux | 3.13 | 221 testes, todos OK |

## 3. Cenários

> **Execução registrada:** os oito cenários foram executados pela Pessoa 4 em uma única máquina Windows (broker em `127.0.0.1:1883`, três agentes locais com ids diferentes e navegador no mesmo computador), e todos se comportaram como o esperado. Nos cenários 1, 2 e 4, "máquinas diferentes" foram simuladas por agentes e abas de navegador no mesmo computador.

| # | Cenário | Como executar | Resultado esperado | Resultado obtido | OK/NOK |
|---|---|---|---|---|---|
| 1 | Subida em rede | Subir broker, dashboard e agentes B, C e D, nessa ordem | Em cerca de 10 s as 3 máquinas aparecem com CPU e memória, e as 3 linhas nos gráficos, sem F5 | Conforme o esperado (relato da Pessoa 4) | OK |
| 2 | Vários usuários | 3 ou mais navegadores em máquinas diferentes, cada um com um filtro e uma ordenação | Todos veem os mesmos dados ao mesmo tempo; filtros locais não interferem entre si | Conforme o esperado (relato da Pessoa 4) | OK |
| 3 | Filtro de assinatura | Um navegador aplica `monitoramento/+/cpu`; depois tenta `x`; depois volta para `monitoramento/+/+` | Só CPU passa a ser atualizada e o filtro ativo muda em todos os navegadores em até 2 s; `x` mostra erro em português e nada muda; voltar normaliza | Conforme o esperado (relato da Pessoa 4) | OK |
| 4 | Queda de um agente | Ctrl+C no agente da máquina C; depois reiniciar | Em até 15 s a linha fica vermelha, com faixa de indisponíveis e gráfico parado; as outras seguem normais; ao reiniciar, volta sozinha | Conforme o esperado (relato da Pessoa 4) | OK |
| 5 | Queda do broker | Parar o Mosquitto na máquina A; esperar 20 s; subir de novo | Faixa do broker com o erro; máquinas em "sem dados (broker offline)"; ao subir, a faixa some e os dados voltam | Conforme o esperado (relato da Pessoa 4) | OK |
| 6 | Queda do dashboard | Encerrar `server.dashboard` e subir de novo | Faixa "Sem conexão com o servidor do dashboard"; ao subir, some sozinha. O histórico recomeça vazio (estado só em memória) | Conforme o esperado (relato da Pessoa 4) | OK |
| 7 | Mensagem inválida | `mosquitto_pub -h <ip-de-A> -t monitoramento/maquina01/cpu -m "{}"` e uma com CPU acima de 100 | O painel de eventos de todos os navegadores mostra o motivo e "descartadas" sobe; a máquina real não muda | Conforme o esperado (relato da Pessoa 4) | OK |
| 8 | Troca de broker pela tela | Em um navegador, informar porta 99999; depois o IP de A e a porta 1883 | Erro em português sob o campo para a porta inválida; com os dados corretos o broker reconecta e os dados continuam chegando | Conforme o esperado (relato da Pessoa 4) | OK |

Comando do cenário 7 com CPU acima de 100:

```bash
mosquitto_pub -h <ip-de-A> -t monitoramento/maquina01/cpu -m '{"valor": 150, "unidade": "%", "timestamp": "2026-11-29T18:00:00-03:00"}'
```

## 4. Verificações complementares

Antes da execução da seção 3, o sistema foi executado de ponta a ponta em uma só máquina (broker local, dashboard, três agentes `maquina01` a `maquina03` e navegador) para conferir os comandos do README. Resultados observados:

| # | Resultado |
|---|---|
| 1 | As 3 máquinas apareceram online com CPU e memória, e `/api/historico` já tinha pontos das 3; arquivos `app.js`, `charts.js`, `filtros.js`, `style.css` e o Chart.js servidos com HTTP 200; sem erros no console do navegador. |
| 3 | `x` → HTTP 400 *"O filtro deve começar com 'monitoramento/', por exemplo 'monitoramento/+/cpu'."*; `monitoramento/+/cpu` → HTTP 200; a troca apareceu no painel de eventos. |
| 4 | Após Ctrl+C no `maquina02`, a máquina ficou `indisponivel` (17 s sem dados) e as outras seguiram `online`; ao reiniciar o agente, voltou a `online`. |
| 5 | Com o broker parado: faixa âmbar *"Broker MQTT desconectado (127.0.0.1:1883). Não foi possível conectar a 127.0.0.1:1883"* e linhas em "sem dados (broker offline)"; ao subir o broker, reconectou sozinho e as 3 máquinas voltaram. |
| 7 | `{}` e CPU = 150 foram descartadas (descartadas = 2), com os motivos *"Campos obrigatórios ausentes no payload: timestamp, unidade, valor."* e *"Valor de CPU fora da faixa válida [0.0, 100.0]: recebido 150.0."* no painel de eventos. |
| 8 | Porta 99999 → HTTP 400 *"A porta deve estar entre 1 e 65535."* |
| — | Rota inexistente `/api/nada` → HTTP 404 em JSON (*"Rota não encontrada: /api/nada"*). |

Também em 29/11, a Pessoa 4 executou o sistema em uma única máquina **Windows**, com broker em `127.0.0.1:1883` e três agentes (`maquina01` a `maquina03`). As três máquinas apareceram como ONLINE com CPU e memória, os gráficos de CPU e memória mostraram a evolução das três, e o painel de eventos registrou as máquinas e a conexão com o broker (cenário 1, local: OK).
