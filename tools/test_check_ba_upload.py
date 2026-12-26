"""Pruebas sintéticas por carga de check_ba_upload (sin radio ni sudo)."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools import check_ba_upload as chk

MAC = "02:00:00:00:00:25"
INV = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
INV2 = "0123456789abcdef0123456789abcdef"


def fase(phase, value=0, cookie=7, token=9, tid=3, sta=MAC, hora="23:03:10"):
    return (f"Dec 25 {hora} host ensayo[1]:    kworker/u66:3 [002] 100.000001: "
            f"awdl_tx_ba: phy1 sta:{sta} tid:{tid} cookie:{cookie} token:{token} "
            f"phase:{phase} value:{value}")


def cadena(**kw):
    return [
        fase("bound", **kw),
        fase("driver_start", **kw),
        fase("request", 100, **kw),
        fase("response_status", 0, **kw),
        fase("response_window", 64, **kw),
        fase("operational", 0, **kw),
    ]


def upload_ok(hora="23:04:00"):
    return [
        f"Dec 25 {hora} host emisor: POST /Upload iniciado",
        f"Dec 25 {hora} host emisor: POST /Upload -> HTTP 200",
    ]


class PorCargaTest(unittest.TestCase):
    def test_acreditado_local_no_es_aire(self):
        texto = "\n".join([f"invocación {INV}"] + cadena() + upload_ok())
        r = chk.analizar(texto, INV)
        self.assertEqual(r["veredicto"], "acreditado_local")
        self.assertEqual(r["por_aire"], "no_verificado")
        self.assertTrue(r["cargas"][0]["tx_operational_local"])
        self.assertNotIn(MAC, json.dumps(r))
        self.assertNotIn(INV, json.dumps(r))

    def test_caso_0310_sin_operational_y_rx_no_cuenta(self):
        lineas = [fase("bound"), fase("request", 100),
                  "Dec 25 17:12:00 host filin: AWDL ADDBA response sent"] + upload_ok()
        r = chk.analizar("\n".join(lineas))
        self.assertEqual(r["veredicto"], "upload_sin_tx_operational")
        self.assertFalse(r["cargas"][0]["tx_operational_local"])
        self.assertEqual(r["respuesta_addba_rx_filin"], 1)

    def test_operational_sin_upload(self):
        lineas = cadena() + ["Dec 25 23:05:00 host emisor: /Ask timeout sin estado HTTP"]
        r = chk.analizar("\n".join(lineas))
        self.assertEqual(r["veredicto"], "operacional_sin_upload")
        self.assertEqual(r["cargas"], [])

    def test_upload_incompleto_aunque_operational(self):
        lineas = cadena() + [
            "Dec 25 23:04:00 host emisor: POST /Upload bytes 19989664",
            "Dec 25 23:04:52 host emisor: /Upload BrokenPipeError tras 19989664 bytes",
        ]
        r = chk.analizar("\n".join(lineas))
        self.assertEqual(r["veredicto"], "operacional_sin_upload_completado")
        self.assertEqual(r["cargas"][0]["estado"], "upload_incompleto")

    def test_stop_tras_operational_invalida_la_carga(self):
        lineas = cadena() + upload_ok()[:1] + [fase("stop", 1, hora="23:03:50")] + upload_ok()[1:]
        r = chk.analizar("\n".join(lineas))
        self.assertEqual(r["veredicto"], "upload_sin_tx_operational")

    def test_token_ventana_y_retorno_invalidan(self):
        casos = {
            "token": cadena(token=9)[:-1] + [fase("operational", 0, token=8)],
            "ventana0": [fase("bound"), fase("request", 100), fase("response_status", 0),
                        fase("response_window", 0), fase("operational", 0)],
            "retorno": cadena()[:-1] + [fase("operational", -5)],
            "tid": cadena(tid=0),
        }
        for nombre, cuerpo in casos.items():
            with self.subTest(caso=nombre):
                r = chk.analizar("\n".join(cuerpo + upload_ok()))
                self.assertNotEqual(r["veredicto"], "acreditado_local")

    def test_por_carga_no_se_arrastra_entre_cargas_tras_stop(self):
        lineas = (cadena() + upload_ok() + [fase("stop", 2, hora="23:04:10"),
                  fase("bound", cookie=8, token=4, hora="23:05:00")] + upload_ok("23:05:30"))
        r = chk.analizar("\n".join(lineas))
        self.assertEqual(r["veredicto"], "parcial")
        self.assertEqual([c["estado"] for c in r["cargas"]],
                         ["acreditado_local", "upload_sin_tx_operational"])

    def test_doble_invocacion_rechazada(self):
        texto = "\n".join([f"invocación {INV}", f"invocación {INV2}"] + cadena() + upload_ok())
        with self.assertRaises(ValueError):
            chk.analizar(texto)
        with self.assertRaises(ValueError):
            chk.analizar("\n".join(cadena() + upload_ok()), "nope")

    def test_hora_operational_posterior_al_ok_no_acredita(self):
        lineas = upload_ok("23:03:00") + cadena(hora="23:09:00")
        r = chk.analizar("\n".join(lineas))
        self.assertNotEqual(r["veredicto"], "acreditado_local")


class CliTest(unittest.TestCase):
    def test_cli_fichero_y_stdin(self):
        texto = "\n".join(cadena() + upload_ok())
        with tempfile.TemporaryDirectory() as d:
            ruta = Path(d) / "evidencia.txt"
            ruta.write_text(texto, encoding="utf-8")
            salida = io.StringIO()
            with redirect_stdout(salida), redirect_stderr(io.StringIO()):
                self.assertEqual(chk.main(["--entrada", str(ruta)]), 0)
            self.assertEqual(json.loads(salida.getvalue())["veredicto"], "acreditado_local")
        salida = io.StringIO()
        with patch("sys.stdin", io.StringIO(texto)), redirect_stdout(salida), \
                redirect_stderr(io.StringIO()):
            self.assertEqual(chk.main([]), 0)

    def test_cli_sin_upload_sale_1_y_error_no_filtra(self):
        texto = "\n".join(cadena())
        salida = io.StringIO()
        with patch("sys.stdin", io.StringIO(texto)), redirect_stdout(salida), \
                redirect_stderr(io.StringIO()):
            self.assertEqual(chk.main(["--entrada", "-"]), 1)
        self.assertEqual(json.loads(salida.getvalue())["veredicto"], "operacional_sin_upload")
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                chk.main(["--entrada", f"/no/{MAC}"])
        self.assertEqual(e.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
