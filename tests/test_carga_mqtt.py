import argparse
import io
import json
import random
import threading
import unittest
from contextlib import redirect_stderr
from unittest.mock import MagicMock, patch

from common.validation import validar_mensagem_mqtt
from tools import carga_mqtt
from tools.carga_mqtt import (
    ClienteCarga,
    Estatisticas,
    Resumo,
    calcular_perda,
    contar_maquinas_da_carga,
    dividir_em_grupos,
    gerar_ids,
    ler_argumentos,
    payload_cpu_aleatorio,
    payload_memoria_aleatorio,
    quantidade_de_clientes,
)

TIMESTAMP = "2026-12-01T10:00:00-03:00"


class TestIds(unittest.TestCase):
    def test_gera_ids_com_tres_digitos(self):
        self.assertEqual(gerar_ids("carga", 3), ["carga001", "carga002", "carga003"])

    def test_largura_cresce_acima_de_999(self):
        ids = gerar_ids("c", 1200)
        self.assertEqual(ids[0], "c0001")
        self.assertEqual(ids[-1], "c1200")
        self.assertEqual(len(set(ids)), 1200)

    def test_dividir_em_grupos_cobre_todos_os_ids(self):
        ids = gerar_ids("carga", 53)
        grupos = dividir_em_grupos(ids, 3)
        self.assertEqual(len(grupos), 3)
        self.assertEqual(sorted(sum(grupos, [])), ids)

    def test_dividir_nunca_cria_grupo_vazio(self):
        grupos = dividir_em_grupos(gerar_ids("carga", 2), 10)
        self.assertEqual(len(grupos), 2)
        self.assertTrue(all(grupos))

    def test_quantidade_de_clientes(self):
        self.assertEqual(quantidade_de_clientes(1), 1)
        self.assertEqual(quantidade_de_clientes(25), 1)
        self.assertEqual(quantidade_de_clientes(26), 2)
        self.assertEqual(quantidade_de_clientes(10000), carga_mqtt.MAX_CLIENTES)


class TestPayloads(unittest.TestCase):
    def test_payloads_seguem_o_protocolo(self):
        gerador = random.Random(1)
        for _ in range(200):
            cpu = payload_cpu_aleatorio(gerador, TIMESTAMP)
            memoria = payload_memoria_aleatorio(gerador, TIMESTAMP)
            self.assertTrue(validar_mensagem_mqtt("monitoramento/carga001/cpu", cpu).valido)
            self.assertTrue(validar_mensagem_mqtt("monitoramento/carga001/memoria", memoria).valido)

    def test_memoria_traz_percentual_para_o_historico(self):
        memoria = payload_memoria_aleatorio(random.Random(2), TIMESTAMP)
        detalhes = memoria["detalhes"]
        self.assertIn("percentual", detalhes)
        self.assertAlmostEqual(detalhes["total"], detalhes["livre"] + memoria["valor"], places=0)

    def test_cpu_e_a_media_dos_nucleos(self):
        cpu = payload_cpu_aleatorio(random.Random(3), TIMESTAMP)
        nucleos = cpu["detalhes"]["por_nucleo"]
        self.assertAlmostEqual(cpu["valor"], sum(nucleos) / len(nucleos), places=0)


class TestMedicao(unittest.TestCase):
    def test_perda(self):
        self.assertEqual(calcular_perda(100, 100), 0.0)
        self.assertEqual(calcular_perda(200, 150), 25.0)
        self.assertEqual(calcular_perda(100, 120), 0.0)

    def test_perda_sem_dados(self):
        self.assertIsNone(calcular_perda(100, None))
        self.assertIsNone(calcular_perda(0, 0))

    def test_conta_so_maquinas_online_da_carga(self):
        estado = {"maquinas": [
            {"id_maquina": "carga001", "status": "online"},
            {"id_maquina": "carga002", "status": "indisponivel"},
            {"id_maquina": "maquina01", "status": "online"},
            {"id_maquina": "carga003", "status": "online"},
        ]}
        self.assertEqual(contar_maquinas_da_carga(estado, "carga"), 2)
        self.assertEqual(contar_maquinas_da_carga({}, "carga"), 0)

    def test_ler_estado_devolve_none_sem_dashboard(self):
        with patch("tools.carga_mqtt.urllib.request.urlopen", side_effect=OSError("recusado")):
            self.assertIsNone(carga_mqtt.ler_estado("http://127.0.0.1:1"))

    def test_ler_estado_le_json(self):
        resposta = MagicMock()
        resposta.read.return_value = json.dumps({"contadores": {"recebidas": 7}}).encode()
        resposta.__enter__.return_value = resposta
        with patch("tools.carga_mqtt.urllib.request.urlopen", return_value=resposta) as abrir:
            estado = carga_mqtt.ler_estado("http://x:8080/")
        self.assertEqual(estado["contadores"]["recebidas"], 7)
        self.assertEqual(abrir.call_args[0][0], "http://x:8080/api/estado")

    def test_resumo_sem_dashboard(self):
        resumo = Resumo(10, 20.0, 400, 0, None, None, None, None)
        self.assertIsNone(resumo.perda)
        self.assertEqual(resumo.taxa, 20.0)
        self.assertIn("dashboard inacessível", resumo.texto())

    def test_resumo_com_perda(self):
        resumo = Resumo(10, 10.0, 200, 0, 190, 0, 10, 5.0)
        self.assertEqual(resumo.perda, 5.0)
        self.assertIn("5.0 %", resumo.texto())


class TestClienteCarga(unittest.TestCase):
    def _cliente(self, ids, intervalo=5.0):
        with patch("tools.carga_mqtt.mqtt.Client") as fabrica:
            mqtt_falso = fabrica.return_value
            mqtt_falso.is_connected.return_value = True
            mqtt_falso.publish.return_value = MagicMock(rc=carga_mqtt.mqtt.MQTT_ERR_SUCCESS)
            fases = {i: 0.0 for i in ids}
            cliente = ClienteCarga(1, ids, fases, "127.0.0.1", 1883, intervalo,
                                   threading.Event(), Estatisticas())
        return cliente, mqtt_falso

    def test_cada_agente_publica_cpu_e_memoria_por_ciclo(self):
        cliente, mqtt_falso = self._cliente(["carga001", "carga002"])
        # início e um ciclo; na leitura seguinte o relógio "acaba" e pede a parada,
        # assim o teste não espera o intervalo de verdade.
        tempos = iter([0.0, 0.0])

        def relogio():
            try:
                return next(tempos)
            except StopIteration:
                cliente.parar.set()
                return 0.0

        cliente.relogio = relogio
        cliente.run()
        topicos = sorted(chamada.args[0] for chamada in mqtt_falso.publish.call_args_list)
        self.assertEqual(topicos, [
            "monitoramento/carga001/cpu", "monitoramento/carga001/memoria",
            "monitoramento/carga002/cpu", "monitoramento/carga002/memoria",
        ])
        self.assertEqual(cliente.estatisticas.enviadas, 4)
        for chamada in mqtt_falso.publish.call_args_list:
            self.assertEqual(chamada.kwargs["qos"], 0)

    def test_sem_conexao_conta_falha(self):
        cliente, mqtt_falso = self._cliente(["carga001"])
        mqtt_falso.is_connected.return_value = False
        cliente._publicar("carga001", "cpu", {})
        self.assertEqual(cliente.estatisticas.falhas, 1)
        mqtt_falso.publish.assert_not_called()


class TestArgumentos(unittest.TestCase):
    def _erro(self, argv):
        with redirect_stderr(io.StringIO()) as saida, self.assertRaises(SystemExit):
            ler_argumentos(argv)
        return saida.getvalue()

    def test_padroes(self):
        args = ler_argumentos([])
        self.assertEqual((args.agentes, args.intervalo, args.duracao), (50, 5.0, 60.0))
        self.assertEqual(args.prefixo, "carga")

    def test_rejeita_valores_invalidos(self):
        self.assertIn("pelo menos 1", self._erro(["--agentes", "0"]))
        self.assertIn("maior que zero", self._erro(["--intervalo", "0"]))
        self.assertIn("porta", self._erro(["--porta", "99999"]))

    def test_rejeita_prefixo_fora_do_protocolo(self):
        self.assertIn("Prefixo inválido", self._erro(["--prefixo", "a b"]))
        self.assertIn("Prefixo inválido", self._erro(["--prefixo", "x/y"]))

    def test_main_sem_broker_devolve_1(self):
        with patch("tools.carga_mqtt.executar", side_effect=ConnectionError("sem broker")), \
                redirect_stderr(io.StringIO()):
            self.assertEqual(carga_mqtt.main(["--duracao", "1"]), 1)


if __name__ == "__main__":
    unittest.main()
