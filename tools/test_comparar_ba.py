import copy
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from tools import comparar_ba as ba


CONTROL = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
VARIANTE = "0123456789abcdef0123456789abcdef"
PHY = "phy41"
MAC = "02:00:00:00:00:25"
RUTA_USB = "1-1.3:1.0"


def metricas_control():
    return {
        "runtime_ms": 199200,
        "dropped": 0,
        "hold_time": {
            "bin_sum_us": [1893401, 29527326, 301593, 399120, 1964775, 60538248],
            "bins": [2648, 18037, 38, 8, 26, 116],
            "max_us": 657064,
            "sum_us": 94624463,
        },
        "hold_time_by_cause": {
            "awdl": {"sum_us": 44349257},
            "other": {"sum_us": 0},
            "would_block": {"sum_us": 50275206},
        },
        "pollout_wakes": {
            "awdl": 0, "dropped": 0, "other": 0,
            "useful": 0, "would_block": 0,
        },
        "prepared": 24548,
        "prepared_bytes": 36673724,
        "send_error_classes": {
            "device_unavailable": 0, "emsgsize": 0, "enobufs": 0,
            "enomem": 0, "interrupted": 0, "other": 0,
            "short_write": 0, "would_block": 65570,
        },
        "send_errors": 65570,
        "socket_accepted": 24548,
        "socket_accepted_bytes": 36673724,
        "unfinished": 0,
    }


def instantanea(phy, colisiones, prepared="prepared 0"):
    return "\n".join([
        f"BA rtw88 ({phy}):",
        prepared,
        f"phy_report_collisions {colisiones}",
        "phy_report_unmatched 0",
    ])


def journal(metricas=None, phy=PHY, colisiones=(17, 9112),
            terminada=True, incompleta=False, filin_extra=None):
    if metricas is None:
        metricas = metricas_control()
    lineas = [
        "Preflight OK: ruta por wlo1",
        instantanea(phy, colisiones[0]),
        "BA kernel: instantánea TID 3",
        f"   kworker/u66:3 [002] awdl_tx_ba: {phy} sta:{MAC} tid:3",
        f"BA filin: {json.dumps(metricas, ensure_ascii=False)}",
    ]
    if filin_extra is not None:
        lineas.append(filin_extra)
    lineas.extend([
        instantanea(phy, colisiones[1], "prepared 24548"),
        f"BA rtw88: última muestra RA: {RUTA_USB}",
        "Restauración terminada; sin cambios persistentes." if terminada else "restauración pendiente",
    ])
    if incompleta:
        lineas.append("Restauración incompleta; se retiene el estado")
    return "\n".join(lineas)


class AnalisisTest(unittest.TestCase):
    def test_resumen_control_valores_esperados_y_anonimo(self):
        r = ba.resumir(journal(), 33554432, 97.920)
        self.assertEqual(r["caudal_MB_s"], 0.342672)
        self.assertEqual(r["bytes_http"], 33554432)
        self.assertEqual(r["segundos_http"], 97.92)
        self.assertEqual(r["would_block"], 65570)
        self.assertEqual(r["socket_accepted"], 24548)
        self.assertEqual(r["would_block_por_aceptada"], 2.671093)
        self.assertEqual(r["retenciones_por_causa_s"], {
            "would_block": 50.275206,
            "awdl": 44.349257,
            "other": 0.0,
        })
        self.assertEqual(r["despertares_utiles_pollout"], 0)
        self.assertEqual(r["colisiones_delta"], 9095)
        serializado = json.dumps(r, ensure_ascii=False, allow_nan=False)
        for crudo in (PHY, MAC, RUTA_USB, "17", "9112"):
            self.assertNotIn(crudo, serializado)

    def test_usb_release_keeps_old_journals_and_checks_both_snapshots(self):
        self.assertNotIn("retiro_usb", ba.analizar_journal(journal()))

        def with_usb(**values):
            return "\n".join(f"{k} {values.get(k, 0)}" for k in ba.USB_RELEASE)

        first, last = with_usb(), with_usb(usb_release_selected=9, usb_released=7,
                                         usb_release_err=1, usb_sock_owned=3,
                                         usb_sock_truesize=9216)
        log = journal().replace("prepared 0", first).replace("prepared 24548", last)
        data = ba.resumir(log, 1024, 1)["retiro_usb"]
        self.assertEqual(data["sin_callback"], 1)
        self.assertEqual(data["truesize_medio"], 3072)
        zero = ba.analizar_journal(log.replace(last, first))["retiro_usb"]
        self.assertIsNone(zero["truesize_medio"])
        def sgi(n):
            return (f"sgi40_eligible {n}\nsgi40_skip_caps 0\nsgi40_selected {n}\n"
                    f"sgi40_desc_ok {n}\nsgi40_desc_mismatch 0\ndesc_short_gi {n}\n")
        partial = log.replace(last, sgi(12) + last)
        both = partial.replace(first, sgi(2) + first)
        self.assertEqual(ba.analizar_journal(both)["retiro_usb"]["sgi40_selected"], 10)
        for bad in (partial, log.replace(first, ""), log.replace(first, with_usb(usb_released=10))):
            with self.assertRaises(ValueError):
                ba.analizar_journal(bad)

    def test_analizar_journal_extrae_metricas_y_delta(self):
        datos = ba.analizar_journal(journal())
        self.assertEqual(datos["colisiones_delta"], 9095)
        metricas = datos["metricas"]
        self.assertEqual(metricas["prepared"], 24548)
        self.assertEqual(metricas["send_error_classes"]["would_block"], 65570)
        self.assertEqual(metricas["pollout_wakes"]["useful"], 0)
        self.assertEqual(metricas["hold_time_by_cause"]["awdl"]["sum_us"],
                         44349257)

    def test_comparacion_variante_y_deltas(self):
        variante = metricas_control()
        variante["send_error_classes"]["would_block"] = 1000
        variante["send_errors"] = 1000
        variante["pollout_wakes"]["useful"] = 900
        variante["hold_time_by_cause"]["would_block"]["sum_us"] = 1000000
        variante["hold_time"]["sum_us"] = 44349257 + 1000000
        control = ba.resumir(journal(), 33554432, 97.920)
        otra = ba.resumir(
            journal(variante, colisiones=(5, 100)),
            33554432, 64,
        )
        resultado = ba.comparar(control, otra)
        self.assertEqual(
            resultado["tipo"],
            "comparacion_observacional_sin_atribucion_de_perdidas",
        )
        self.assertEqual(resultado["control"], control)
        self.assertEqual(resultado["variante"], otra)
        delta = resultado["delta_variante_menos_control"]
        self.assertEqual(delta["caudal_MB_s"], 0.181616)
        self.assertEqual(delta["segundos_http"], -33.92)
        self.assertEqual(delta["would_block"], 1000 - 65570)
        self.assertEqual(delta["socket_accepted"], 0)
        self.assertEqual(delta["would_block_por_aceptada"], -2.630356)
        self.assertEqual(delta["retenciones_por_causa_s"], {
            "would_block": -49.275206,
            "awdl": 0.0,
            "other": 0.0,
        })
        self.assertEqual(delta["despertares_utiles_pollout"], 900)
        self.assertEqual(delta["colisiones_delta"], 95 - 9095)
        self.assertTrue(resultado["limitaciones"])
        serializado = json.dumps(resultado, ensure_ascii=False, allow_nan=False)
        for crudo in (PHY, MAC, RUTA_USB, CONTROL, VARIANTE):
            self.assertNotIn(crudo, serializado)

    def test_journal_completo_rechaza_variantes_incompletas(self):
        base = metricas_control()

        def altera(cambio):
            datos = copy.deepcopy(base)
            cambio(datos)
            return journal(datos)

        casos = {
            "vacio": "",
            "sin_filin": journal().replace("BA filin:", "BA otro:"),
            "filin_duplicado": journal(
                filin_extra=f"BA filin: {json.dumps(base)}"
            ),
            "json_invalido": journal().replace("BA filin: {", "BA filin: {!"),
            "json_extra": journal().replace(
                f"BA filin: {json.dumps(base, ensure_ascii=False)}",
                f"BA filin: {json.dumps(base, ensure_ascii=False)} basura",
            ),
            "falta_prepared": altera(lambda d: d.pop("prepared")),
            "prepared_texto": altera(lambda d: d.__setitem__("prepared", "1")),
            "prepared_bool": altera(lambda d: d.__setitem__("prepared", True)),
            "negativo": altera(lambda d: d.__setitem__("dropped", -1)),
            "aceptadas_cero": altera(
                lambda d: d.update(prepared=0, socket_accepted=0, dropped=0)
            ),
            "suma_particion": altera(
                lambda d: d["send_error_classes"].__setitem__("would_block", 1)
            ),
            "falta_clase": altera(
                lambda d: d["send_error_classes"].pop("other")
            ),
            "clase_extra": altera(
                lambda d: d["send_error_classes"].__setitem__("extra", 0)
            ),
            "clase_negativa": altera(
                lambda d: d["send_error_classes"].__setitem__("other", -1)
            ),
            "falta_wake": altera(
                lambda d: d["pollout_wakes"].pop("useful")
            ),
            "wake_texto": altera(
                lambda d: d["pollout_wakes"].__setitem__("useful", "0")
            ),
            "hold_no_entero": altera(
                lambda d: d["hold_time"].__setitem__("sum_us", 1.5)
            ),
            "falta_causa": altera(
                lambda d: d["hold_time_by_cause"].pop("other")
            ),
            "causa_sin_sum": altera(
                lambda d: d["hold_time_by_cause"]["other"].pop("sum_us")
            ),
            "suma_causas": altera(
                lambda d: d["hold_time_by_cause"]["would_block"].__setitem__(
                    "sum_us", 1
                )
            ),
            "aceptadas_mayor": altera(
                lambda d: d.__setitem__("socket_accepted_bytes", 99999999)
            ),
            "contadores_incoherentes": altera(
                lambda d: d.__setitem__("unfinished", 1)
            ),
        }
        for nombre, texto in casos.items():
            with self.subTest(caso=nombre):
                with self.assertRaises(ValueError):
                    ba.analizar_journal(texto)

    def test_rechaza_instantaneas_y_restauracion_incompletas(self):
        una = "\n".join([
            instantanea(PHY, 17),
            f"BA filin: {json.dumps(metricas_control())}",
            "Restauración terminada; sin cambios persistentes.",
        ])
        casos = {
            "una_instantanea": una,
            "phy_distinto": journal().replace(
                "BA rtw88 (phy41):\nprepared 24548",
                "BA rtw88 (phy99):\nprepared 24548",
            ),
            "sin_colisiones": journal().replace(
                "phy_report_collisions 17\n", ""
            ),
            "decreciente": journal(colisiones=(100, 99)),
            "sin_terminar": journal(terminada=False),
            "incompleta": journal(incompleta=True),
        }
        for nombre, texto in casos.items():
            with self.subTest(caso=nombre):
                with self.assertRaises(ValueError):
                    ba.analizar_journal(texto)
                try:
                    ba.analizar_journal(texto)
                except ValueError as error:
                    for crudo in (PHY, MAC, RUTA_USB, "phy99"):
                        self.assertNotIn(crudo, str(error))

    def test_resumir_valida_bytes_y_segundos(self):
        texto = journal()
        for bytes_http in (0, -1, "1", True, 1.5):
            with self.assertRaises(ValueError):
                ba.resumir(texto, bytes_http, 10.0)
        for segundos in (0, -1, "1", True, float("nan"),
                         float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                ba.resumir(texto, 1, segundos)

    @unittest.skipUnless(
        Path("/tmp/opencode/control.journal").is_file(),
        "journal real del control no disponible",
    )
    def test_journal_real_control(self):
        texto = Path("/tmp/opencode/control.journal").read_text(
            encoding="utf-8"
        )
        r = ba.resumir(texto, 33554432, 97.920)
        self.assertEqual(r["caudal_MB_s"], 0.342672)
        self.assertEqual(r["would_block"], 65570)
        self.assertEqual(r["socket_accepted"], 24548)
        self.assertEqual(r["colisiones_delta"], 9095)
        self.assertEqual(r["retenciones_por_causa_s"], {
            "would_block": 50.275206,
            "awdl": 44.349257,
            "other": 0.0,
        })


class EntornoTest(unittest.TestCase):
    @patch.object(ba.subprocess, "run")
    def test_leer_journal_solo_lectura_sin_sudo_y_redactado(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "salida", "")
        self.assertEqual(ba.leer_journal(CONTROL), "salida")
        orden = run.call_args.args[0]
        self.assertEqual(orden, [
            "journalctl", f"_SYSTEMD_INVOCATION_ID={CONTROL}",
            "-o", "cat", "--no-pager",
        ])
        self.assertNotIn("sudo", orden)
        run.return_value = subprocess.CompletedProcess([], 1, "", MAC)
        with self.assertRaises(ValueError) as error:
            ba.leer_journal(CONTROL)
        self.assertNotIn(MAC, str(error.exception))
        run.side_effect = OSError(MAC)
        with self.assertRaises(ValueError) as error:
            ba.leer_journal(CONTROL)
        self.assertNotIn(MAC, str(error.exception))

    def test_leer_journal_rechaza_invocacion_invalida(self):
        with patch.object(ba.subprocess, "run") as run:
            for invocacion in ("", "abc", CONTROL + "0", "G" * 32,
                               MAC, None):
                with self.subTest(invocacion=invocacion):
                    with self.assertRaises(ValueError):
                        ba.leer_journal(invocacion)
        run.assert_not_called()

    def test_leer_entrada_archivo_y_stdin(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "journal.txt"
            ruta.write_text("contenido", encoding="utf-8")
            self.assertEqual(ba.leer_entrada(str(ruta)), "contenido")
        with patch("sys.stdin", io.StringIO("entrada")):
            self.assertEqual(ba.leer_entrada("-"), "entrada")
        with self.assertRaises(ValueError) as error:
            ba.leer_entrada(f"/no/{MAC}")
        self.assertNotIn(MAC, str(error.exception))

    def test_cli_archivos_y_alias(self):
        with tempfile.TemporaryDirectory() as carpeta:
            control = Path(carpeta) / "control.log"
            variante = Path(carpeta) / "variante.log"
            control.write_text(journal(), encoding="utf-8")
            base = metricas_control()
            base["send_error_classes"]["would_block"] = 1000
            base["send_errors"] = 1000
            variante.write_text(
                journal(base, colisiones=(5, 100)), encoding="utf-8"
            )
            salida, errores = io.StringIO(), io.StringIO()
            with redirect_stdout(salida), redirect_stderr(errores):
                codigo = ba.main([
                    "--control", CONTROL, "--variante", VARIANTE,
                    "--bytes-control", "33554432",
                    "--segundos-control", "97.920",
                    "--bytes-variante", "33554432",
                    "--segundos-variante", "64",
                    "--journal-control", str(control),
                    "--journal-variante", str(variante),
                ])
        self.assertEqual(codigo, 0)
        self.assertEqual(errores.getvalue(), "")
        r = json.loads(salida.getvalue())
        self.assertEqual(r["control"]["caudal_MB_s"], 0.342672)
        self.assertEqual(r["variante"]["caudal_MB_s"], 0.524288)
        self.assertEqual(r["delta_variante_menos_control"]["would_block"],
                         1000 - 65570)
        for crudo in (PHY, MAC, RUTA_USB, CONTROL, VARIANTE):
            self.assertNotIn(crudo, salida.getvalue())

    def test_cli_stdin_en_una_entrada_y_sin_entradas(self):
        with tempfile.TemporaryDirectory() as carpeta:
            variante = Path(carpeta) / "variante.log"
            variante.write_text(journal(), encoding="utf-8")
            salida = io.StringIO()
            with patch("sys.stdin", io.StringIO(journal())), \
                    redirect_stdout(salida), redirect_stderr(io.StringIO()):
                codigo = ba.main([
                    "--control", CONTROL, "--variante", VARIANTE,
                    "--bytes-control", "33554432",
                    "--segundos-control", "97.920",
                    "--bytes-variante", "33554432",
                    "--segundos-variante", "97.920",
                    "--entrada-control", "-",
                    "--entrada-variante", str(variante),
                ])
        self.assertEqual(codigo, 0)
        self.assertEqual(json.loads(salida.getvalue())["control"]["caudal_MB_s"],
                         0.342672)

        texto = journal()
        with patch.object(ba, "leer_journal", side_effect=[texto, texto]) as leer, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            codigo = ba.main([
                "--control", CONTROL, "--variante", VARIANTE,
                "--bytes-control", "33554432",
                "--segundos-control", "97.920",
                "--bytes-variante", "33554432",
                "--segundos-variante", "97.920",
            ])
        self.assertEqual(codigo, 0)
        self.assertEqual([c.args[0] for c in leer.call_args_list],
                         [CONTROL, VARIANTE])

    def test_cli_rechaza_argumentos_invalidos_sin_reflejarlos(self):
        with tempfile.TemporaryDirectory() as carpeta:
            control = Path(carpeta) / "control.log"
            control.write_text(journal(), encoding="utf-8")
            valores = {
                "control": CONTROL,
                "variante": VARIANTE,
                "bytes_control": "33554432",
                "segundos_control": "97.920",
                "bytes_variante": "33554432",
                "segundos_variante": "97.920",
                "entrada_control": str(control),
                "entrada_variante": str(control),
            }

            def argumentos(**cambios):
                datos = {**valores, **cambios}
                return [
                    "--control", datos["control"],
                    "--variante", datos["variante"],
                    "--bytes-control", datos["bytes_control"],
                    "--segundos-control", datos["segundos_control"],
                    "--bytes-variante", datos["bytes_variante"],
                    "--segundos-variante", datos["segundos_variante"],
                    "--entrada-control", datos["entrada_control"],
                    "--entrada-variante", datos["entrada_variante"],
                ]

            casos = [
                argumentos(control=f"no-{MAC}"),
                argumentos(variante=CONTROL),
                argumentos(bytes_control="0"),
                argumentos(bytes_control="-5"),
                argumentos(segundos_control="nan"),
                argumentos(segundos_control="inf"),
                argumentos(segundos_variante="0"),
                argumentos(entrada_control="-", entrada_variante="-"),
            ]
            for argumentos in casos:
                with self.subTest(argumentos=argumentos):
                    salida, errores = io.StringIO(), io.StringIO()
                    with redirect_stdout(salida), redirect_stderr(errores):
                        with self.assertRaises(SystemExit) as error:
                            ba.main(argumentos)
                    self.assertEqual(error.exception.code, 2)
                    self.assertEqual(salida.getvalue(), "")
                    self.assertNotIn(MAC, errores.getvalue())
                    self.assertNotIn(CONTROL, errores.getvalue())
                    self.assertNotIn(VARIANTE, errores.getvalue())

    def test_cli_journal_invalido_no_refleja_valores(self):
        with tempfile.TemporaryDirectory() as carpeta:
            control = Path(carpeta) / "control.log"
            variante = Path(carpeta) / "variante.log"
            control.write_text(journal(), encoding="utf-8")
            variante.write_text(journal(incompleta=True), encoding="utf-8")
            salida, errores = io.StringIO(), io.StringIO()
            with redirect_stdout(salida), redirect_stderr(errores):
                with self.assertRaises(SystemExit) as error:
                    ba.main([
                        "--control", CONTROL, "--variante", VARIANTE,
                        "--bytes-control", "33554432",
                        "--segundos-control", "97.920",
                        "--bytes-variante", "33554432",
                        "--segundos-variante", "97.920",
                        "--entrada-control", str(control),
                        "--entrada-variante", str(variante),
                    ])
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(salida.getvalue(), "")
        for crudo in (PHY, MAC, CONTROL, VARIANTE, str(variante)):
            self.assertNotIn(crudo, errores.getvalue())


if __name__ == "__main__":
    unittest.main()
