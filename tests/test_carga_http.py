import io
import threading
import unittest
import urllib.error
from contextlib import redirect_stderr
from unittest.mock import patch

from werkzeug.serving import WSGIRequestHandler, make_server

from server.dashboard import criar_app
from server.state import EstadoCentral
from server.subscriber import MonitorCentral
from tools.carga_http import (
    ROTAS,
    EstatisticaRota,
    Resultado,
    descrever_erro,
    encurtar,
    executar,
    ler_argumentos,
    percentil,
)

TS = "2026-12-01T10:00:00-03:00"


class RequisicaoSilenciosa(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


class TestPercentil(unittest.TestCase):
    def test_lista_vazia(self):
        self.assertIsNone(percentil([], 95))

    def test_um_valor(self):
        self.assertEqual(percentil([7.0], 95), 7.0)

    def test_p95_de_cem_valores(self):
        self.assertEqual(percentil([float(i) for i in range(1, 101)], 95), 95.0)

    def test_independe_da_ordem(self):
        self.assertEqual(percentil([5.0, 1.0, 3.0, 2.0, 4.0], 50), 3.0)

    def test_p100_e_o_maximo(self):
        self.assertEqual(percentil([1.0, 9.0, 4.0], 100), 9.0)


class TestEncurtar(unittest.TestCase):
    def test_texto_curto_fica_igual(self):
        self.assertEqual(encurtar("/api/estado", 40), "/api/estado")

    def test_texto_longo_e_cortado_com_reticencias(self):
        texto = encurtar("/api/historico?" + "maquina=carga001&" * 10, 40)
        self.assertEqual(len(texto), 40)
        self.assertTrue(texto.endswith("..."))


class TestEstatisticaRota(unittest.TestCase):
    def test_resumo_sem_requisicoes(self):
        resumo = EstatisticaRota("/api/estado").resumo(10.0)
        self.assertEqual(resumo["requisicoes"], 0)
        self.assertIsNone(resumo["medio_ms"])
        self.assertIsNone(resumo["p95_ms"])
        self.assertIsNone(resumo["tamanho_kb"])

    def test_resumo_com_sucessos_e_erros(self):
        estatistica = EstatisticaRota("/api/estado")
        estatistica.registrar_sucesso(10.0, 1024)
        estatistica.registrar_sucesso(30.0, 3072)
        estatistica.registrar_erro("HTTP 500")
        estatistica.registrar_erro("HTTP 500")
        resumo = estatistica.resumo(2.0)
        self.assertEqual(resumo["requisicoes"], 4)
        self.assertEqual(resumo["erros"], 2)
        self.assertEqual(resumo["por_segundo"], 2.0)
        self.assertEqual(resumo["medio_ms"], 20.0)
        self.assertEqual(resumo["max_ms"], 30.0)
        self.assertEqual(resumo["tamanho_kb"], 2.0)
        self.assertEqual(estatistica.exemplos_erro, {"HTTP 500": 2})

    def test_registro_concorrente(self):
        estatistica = EstatisticaRota("/api/estado")

        def registrar():
            for _ in range(500):
                estatistica.registrar_sucesso(1.0, 10)

        threads = [threading.Thread(target=registrar) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(estatistica.requisicoes, 4000)


class TestDescreverErro(unittest.TestCase):
    def test_http(self):
        erro = urllib.error.HTTPError("http://x", 503, "Service Unavailable", {}, None)
        self.assertEqual(descrever_erro(erro), "HTTP 503")

    def test_conexao(self):
        erro = urllib.error.URLError(ConnectionRefusedError("recusada"))
        self.assertTrue(descrever_erro(erro).startswith("falha de conexão"))

    def test_tempo_esgotado(self):
        self.assertEqual(descrever_erro(TimeoutError("timed out")), "tempo esgotado")

    def test_json_invalido(self):
        self.assertEqual(descrever_erro(ValueError("Expecting value")), "resposta sem JSON válido")


class TestArgumentos(unittest.TestCase):
    def test_padroes(self):
        args = ler_argumentos([])
        self.assertEqual(args.url, "http://127.0.0.1:8080")
        self.assertEqual(args.clientes, 20)
        self.assertEqual(args.duracao, 60.0)
        self.assertFalse(args.rajada)
        self.assertEqual(args.rotas, ["estado", "historico"])

    def test_rotas_escolhidas(self):
        self.assertEqual(ler_argumentos(["--rotas", "historico"]).rotas, ["historico"])
        self.assertEqual(ler_argumentos(["--rotas", "estado,estado"]).rotas, ["estado"])

    def test_valores_invalidos(self):
        for argv in (
            ["--clientes", "0"],
            ["--clientes", "x"],
            ["--duracao", "-1"],
            ["--rotas", "outra"],
            ["--rotas", ""],
            ["--url", "127.0.0.1:8080"],
        ):
            with self.subTest(argv=argv):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    ler_argumentos(argv)


class TestResultado(unittest.TestCase):
    def test_texto_lista_rotas_e_erros(self):
        resultado = Resultado(
            clientes=2,
            duracao=10.0,
            rajada=False,
            maquinas=3,
            rotas={"estado": EstatisticaRota("/api/estado").resumo(10.0)},
            erros={"estado": {"HTTP 500": 4}},
        )
        texto = resultado.texto()
        self.assertIn("/api/estado", texto)
        self.assertIn("HTTP 500 (4x)", texto)
        self.assertIn("Máquinas no dashboard: 3", texto)


class TestExecucaoContraDashboard(unittest.TestCase):
    def setUp(self):
        patcher = patch("server.subscriber.mqtt.Client")
        patcher.start()
        self.addCleanup(patcher.stop)

        estado = EstadoCentral()
        for id_maquina in ("maquina01", "maquina02"):
            estado.atualizar(id_maquina, "cpu", {"valor": 10.0, "unidade": "%", "timestamp": TS})
        app = criar_app(MonitorCentral(estado=estado))
        self.servidor = make_server("127.0.0.1", 0, app, threaded=True, request_handler=RequisicaoSilenciosa)
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        self.addCleanup(self.servidor.shutdown)
        self.url = f"http://127.0.0.1:{self.servidor.server_port}"

    def executar(self, *extras):
        args = ler_argumentos(["--url", self.url, "--clientes", "3", "--duracao", "0.5", *extras])
        with patch("builtins.print"):
            return executar(args)

    def test_modo_rajada_mede_as_duas_rotas_sem_erros(self):
        resultado = self.executar("--rajada")
        self.assertEqual(resultado.maquinas, 2)
        for rota in ROTAS:
            with self.subTest(rota=rota):
                self.assertGreater(resultado.rotas[rota]["requisicoes"], 0)
                self.assertEqual(resultado.rotas[rota]["erros"], 0)
                self.assertGreater(resultado.rotas[rota]["tamanho_kb"], 0)

    def test_modo_navegador_faz_a_primeira_consulta(self):
        resultado = self.executar("--rotas", "estado")
        self.assertEqual(list(resultado.rotas), ["estado"])
        self.assertGreaterEqual(resultado.rotas["estado"]["requisicoes"], 1)
        self.assertEqual(resultado.rotas["estado"]["erros"], 0)

    def test_consulta_historico_vai_na_url(self):
        resultado = self.executar("--rajada", "--rotas", "historico", "--consulta-historico", "?maquina=maquina01&pontos=1")
        self.assertEqual(resultado.caminhos["historico"], "/api/historico?maquina=maquina01&pontos=1")
        self.assertEqual(resultado.rotas["historico"]["erros"], 0)
        self.assertIn("Consulta do histórico: /api/historico?maquina=maquina01&pontos=1", resultado.texto())

    def test_consulta_historico_invalida_conta_como_erro(self):
        resultado = self.executar("--rajada", "--rotas", "historico", "--consulta-historico", "pontos=0")
        self.assertEqual(resultado.rotas["historico"]["erros"], resultado.rotas["historico"]["requisicoes"])
        self.assertIn("HTTP 400", resultado.erros["historico"])

    def test_dashboard_fora_levanta_connection_error(self):
        args = ler_argumentos(["--url", "http://127.0.0.1:9", "--duracao", "0.5", "--timeout", "1"])
        with self.assertRaises(ConnectionError):
            executar(args)


if __name__ == "__main__":
    unittest.main()
