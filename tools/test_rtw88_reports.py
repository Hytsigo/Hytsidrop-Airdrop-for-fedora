import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from tools import rtw88_reports as reports


USB = "1-1.3:1.0"
PCI = "0000:01:00.0"
MAC = "02:aa:bb:cc:dd:ee"


def aviso(instante, driver="rtw88_8821cu", unidad=USB,
          mensaje=reports.AVISO):
    return f"{instante} host kernel: {driver} {unidad}: {mensaje}"


class AnalisisTest(unittest.TestCase):
    def test_clasifica_usb_pci_otros_y_no_expone_lineas_crudas(self):
        texto = "\n".join([
            aviso("2026-12-25T17:10:00.000000-05:00"),
            aviso("2026-12-25T17:10:30.000000-05:00", unidad=USB),
            aviso("2026-12-25T17:11:00.000000-05:00", "rtw88_8821ce", PCI),
            aviso("2026-12-25T17:11:10.000000-05:00", "rtw88_8822bu", "2-1:1.0"),
            "2026-12-25T17:11:20.000000-05:00 host kernel: "
            "rtw88_8821cu 1-1.3:1.0: mon0: entered promiscuous mode",
            "2026-12-25T17:11:30.000000-05:00 host kernel: "
            f"failed to get tx report from firmware {MAC}",
            f"host kernel: rtw88_8821cu {USB}: {reports.AVISO}",
            aviso("2026-12-25T17:09:59.999999-05:00"),
        ])
        desde = datetime.fromisoformat("2026-12-25T17:10:00-05:00")
        hasta = datetime.fromisoformat("2026-12-25T17:12:00-05:00")
        r = reports.analizar(texto, desde, hasta)
        self.assertEqual(r["avisos"], 4)
        self.assertEqual(r["avisos_por_minuto"], 2.0)
        self.assertEqual(r["avisos_por_dispositivo"], {
            "usb_rtl8821cu": 2,
            "pci_rtl8821ce": 1,
            "otro_rtw88": 1,
            "desconocido": 0,
        })
        self.assertEqual(r["avisos_fuera_de_ventana"], 1)
        self.assertEqual(r["avisos_sin_instante"], 1)
        self.assertEqual(r["por_intervalo"], [
            {"inicio": "2026-12-25T17:10:00-05:00", "avisos": 2},
            {"inicio": "2026-12-25T17:11:00-05:00", "avisos": 2},
        ])
        self.assertEqual([d["clase"] for d in r["dispositivos"]],
                         ["usb_rtl8821cu", "pci_rtl8821ce", "otro_rtw88"])
        salida = json.dumps(r, ensure_ascii=False)
        for crudo in (USB, PCI, MAC, "2-1:1.0", "promiscuous"):
            self.assertNotIn(crudo, salida)

    def test_limites_inclusivos_y_ventana_de_la_prueba(self):
        inicio = datetime.fromisoformat("2026-12-25T17:10:16-05:00")
        fin = inicio + timedelta(seconds=108.210)
        lineas = [aviso((inicio + timedelta(seconds=i * 1.1)).isoformat())
                  for i in range(92)]
        lineas.append(aviso((inicio - timedelta(microseconds=1)).isoformat()))
        lineas.append(aviso((fin + timedelta(microseconds=1)).isoformat()))
        r = reports.analizar("\n".join(lineas), inicio, fin)
        self.assertEqual(r["avisos"], 92)
        self.assertEqual(r["avisos_fuera_de_ventana"], 2)
        self.assertEqual(r["primero"], inicio.isoformat())
        self.assertEqual(r["ultimo"],
                         (inicio + timedelta(seconds=91 * 1.1)).isoformat())

    def test_sin_instante_no_entra_en_recuentos_ni_tasas(self):
        texto = "\n".join([
            "rtw88_8821cu 1-1.3:1.0: failed to get tx report from firmware",
            "rtw88_8821cu 1-1.3:1.0: "
            "failed to get tx report from firmware",
        ])
        r = reports.analizar(texto)
        self.assertEqual(r["avisos"], 0)
        self.assertIsNone(r["avisos_por_minuto"])
        self.assertEqual(r["avisos_sin_instante"], 2)
        self.assertEqual(r["por_intervalo"], [])

    def test_sin_avisos_y_cubos_vacios(self):
        desde = datetime.fromisoformat("2026-12-25T17:10:00-05:00")
        hasta = desde + timedelta(seconds=125)
        r = reports.analizar(aviso("2026-12-25T17:10:00-05:00"), desde, hasta)
        self.assertEqual(r["avisos"], 1)
        self.assertEqual(r["avisos_por_minuto"], 0.48)
        self.assertEqual(r["por_intervalo"], [
            {"inicio": "2026-12-25T17:10:00-05:00", "avisos": 1},
            {"inicio": "2026-12-25T17:11:00-05:00", "avisos": 0},
            {"inicio": "2026-12-25T17:12:00-05:00", "avisos": 0},
        ])
        vacio = reports.analizar("solo texto sin avisos", desde, hasta)
        self.assertEqual(vacio["avisos"], 0)
        self.assertEqual(vacio["avisos_por_minuto"], 0.0)
        self.assertEqual([c["avisos"] for c in vacio["por_intervalo"]], [0, 0, 0])

    def test_ventana_invalida_y_fecha_sin_zona(self):
        with self.assertRaises(ValueError):
            reports.analizar("", datetime(2026, 12, 25), None)
        with self.assertRaises(ValueError):
            reports.analizar("", datetime(2026, 12, 25))
        with self.assertRaises(ValueError):
            reports.analizar("", None, None, intervalo_s=0)
        desde = datetime.fromisoformat("2026-12-25T17:10:00-05:00")
        with self.assertRaises(ValueError):
            reports.analizar("", desde + timedelta(seconds=1), desde)
        with self.assertRaises(ValueError):
            reports.analizar("", desde, desde + timedelta(days=2), intervalo_s=1)

    def test_comparacion_solo_recuentos(self):
        desde = datetime.fromisoformat("2026-12-25T17:10:00-05:00")
        hasta = desde + timedelta(seconds=60)
        actual = reports.analizar("\n".join(
            aviso(desde.isoformat()) for _ in range(3)
        ), desde, hasta)
        base = reports.analizar(aviso(desde.isoformat()), desde, hasta)
        comparacion = reports.comparar(actual, base)
        self.assertEqual(comparacion["tipo"], "recuentos_sin_atribucion_causal")
        self.assertEqual(comparacion["avisos"], 1)
        self.assertEqual(comparacion["delta_avisos"], 2)
        self.assertEqual(comparacion["delta_avisos_por_minuto"], 2.0)


class EntornoTest(unittest.TestCase):
    @patch.object(reports.subprocess, "run")
    def test_journal_es_solo_lectura_y_redacta_errores(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "", "")
        reports.leer_journal(
            datetime.fromisoformat("2026-12-25T17:10:00-05:00"),
            datetime.fromisoformat("2026-12-25T17:11:00-05:00"),
        )
        orden = run.call_args.args[0]
        self.assertEqual(orden[:2], ["journalctl", "-k"])
        self.assertIn("short-iso-precise", orden)
        run.return_value = subprocess.CompletedProcess([], 1, "", MAC)
        with self.assertRaises(ValueError) as error:
            reports.leer_journal(
                datetime.fromisoformat("2026-12-25T17:10:00-05:00"),
                datetime.fromisoformat("2026-12-25T17:11:00-05:00"),
            )
        self.assertNotIn(MAC, str(error.exception))

    def test_cli_stdin_y_linea_base_sin_identificadores(self):
        desde = "2026-12-25T17:10:00-05:00"
        hasta = "2026-12-25T17:11:00-05:00"
        actual = aviso("2026-12-25T17:10:10-05:00") + "\n" + aviso(
            "2026-12-25T17:10:20-05:00", "rtw88_8821ce", PCI)
        base = aviso("2026-12-25T17:10:30-05:00")
        salida, errores = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "base.log"
            ruta.write_text(base, encoding="utf-8")
            with patch("sys.stdin", io.StringIO(actual)), \
                    redirect_stdout(salida), redirect_stderr(errores):
                codigo = reports.main([
                    "--entrada", "-", "--desde", desde, "--hasta", hasta,
                    "--linea-base", str(ruta), "--linea-base-desde", desde,
                    "--linea-base-hasta", hasta,
                ])
        self.assertEqual(codigo, 0)
        r = json.loads(salida.getvalue())
        self.assertEqual(r["avisos"], 2)
        self.assertEqual(r["linea_base"]["avisos"], 1)
        self.assertEqual(r["linea_base"]["delta_avisos"], 1)
        self.assertNotIn(USB, salida.getvalue())
        self.assertNotIn(PCI, salida.getvalue())

    def test_cli_entrada_invalida_no_refleja_el_valor(self):
        salida, errores = io.StringIO(), io.StringIO()
        with redirect_stdout(salida), redirect_stderr(errores):
            with self.assertRaises(SystemExit) as error:
                reports.main(["--entrada", f"/no/{MAC}", "--desde", "--hasta"])
        self.assertEqual(error.exception.code, 2)
        self.assertNotIn(MAC, errores.getvalue())
        self.assertEqual(salida.getvalue(), "")

    def test_cli_rechaza_ventana_incompleta_y_doble_stdin(self):
        for argumentos in (
            ["--entrada", "-", "--desde", "2026-12-25T17:10:00-05:00"],
            ["--entrada", "-", "--linea-base", "-", "--desde",
             "2026-12-25T17:10:00-05:00", "--hasta",
             "2026-12-25T17:11:00-05:00"],
            ["--entrada", "-", "--desde", "2026-12-25T17:10:00",
             "--hasta", "2026-12-25T17:11:00-05:00"],
        ):
            with self.subTest(argumentos=argumentos):
                with redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as error:
                        reports.main(argumentos)
                self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
