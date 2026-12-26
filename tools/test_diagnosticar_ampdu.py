import io
import json
from pathlib import Path
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock, patch

from tools import diagnosticar_ampdu as ampdu


PAR = "02:11:22:33:44:55"
OTRO = "02:aa:bb:cc:dd:ee"
VIF = "awdlibss0"
INFO = f"Interface {VIF}\n\taddr {OTRO}\n\ttype IBSS\n\twiphy 16\n"
ESTACION = f"Station {PAR.upper()} (on {VIF})\n\tWMM/WME:\tyes\n"
AGG = "next dialog_token: 0x4\nTID\tRX\tDTKN\tSSN\tTX\tDTKN\tpending\n" + "\n".join(
    {3: "03\t1\t0x02\t0x00a\t0\t00\t000", 7: "07\t0\t00\t000\t1\t0x03\t004"}.get(
        tid, f"{tid:02d}\t0\t00\t000\t0\t00\t000")
    for tid in range(16)
)


class DiagnosticoTest(unittest.TestCase):
    def muestra(self, dump=("leido", ESTACION), bssid=ampdu.AWDL_BSSID, info=INFO,
                debug=None, par=PAR):
        respuestas = {
            (VIF, "info"): ("leido", info),
            (VIF, "link"): ("leido", f"Joined IBSS {bssid.upper()} (on {VIF})\n"
                                     if bssid else "Not connected.\n"),
            (VIF, "station", "dump"): dump,
        }
        consulta = Mock(side_effect=lambda *args: respuestas[args])
        leer = Mock(side_effect=debug if debug is not None else [
            ("leido", AGG), ("leido", "ht supported\ncap: 0x0002\n")])
        return ampdu.diagnosticar(VIF, par, consulta, leer), consulta, leer

    def test_par_exacto_tx_distinto_de_rx_y_salida_sin_mac(self):
        r, _, leer = self.muestra(dump=("leido", f"Station {OTRO} (on {VIF})\n" + ESTACION))
        self.assertEqual((r["total_estaciones"], r["estacion_del_par"]), (2, "presente"))
        self.assertEqual(r["bssid_ibss_vs_awdl_filin"], "coincide")
        self.assertTrue(r["wmm_del_par"])
        self.assertTrue(r["ht_del_par"])
        self.assertEqual(len(r["contexto_tx_por_tid"]), 16)
        self.assertEqual([t for t, tx in r["contexto_tx_por_tid"].items() if tx], [7])
        self.assertEqual(r["tx_operacional"], "no_verificado")
        self.assertEqual(leer.call_args_list[0].args[0],
                         Path(f"/sys/kernel/debug/ieee80211/phy16/netdev:{VIF}/stations/{PAR}/agg_status"))
        self.assertNotRegex(json.dumps(r), ampdu.MAC)

    def test_vacio_otro_par_y_error_no_son_equivalentes(self):
        casos = [
            (("leido", ""), (0, "ausente")),
            (("leido", f"Station {OTRO} (on {VIF})\n"), (1, "ausente")),
            (("consulta_fallida", ""), (None, "indeterminado")),
            (("leido", f"Station {PAR} (on mon0)\n"), (None, "indeterminado")),
        ]
        for dump, esperado in casos:
            with self.subTest(esperado=esperado):
                r, _, leer = self.muestra(dump=dump, bssid=OTRO)
                self.assertEqual(r["bssid_ibss_vs_awdl_filin"], "distinto")
                self.assertEqual((r["total_estaciones"], r["estacion_del_par"]), esperado)
                leer.assert_not_called()

    def test_sin_ra_no_atribuye_unico_par(self):
        r, _, leer = self.muestra(par=None)
        self.assertEqual((r["total_estaciones"], r["estacion_del_par"]), (1, "no_indicado"))
        leer.assert_not_called()

    def test_no_ibss_y_sin_celda(self):
        r, consulta, leer = self.muestra(info=INFO.replace("IBSS", "monitor"))
        self.assertEqual(r["vif_ibss"], "no_ibss")
        consulta.assert_called_once_with(VIF, "info")
        leer.assert_not_called()
        r, _, _ = self.muestra(bssid=None)
        self.assertEqual(r["bssid_ibss_vs_awdl_filin"], "sin_celda")

    def test_debugfs_no_disponible_o_tabla_incompleta(self):
        for lectura, estado in [(('sin_permiso', ''), 'sin_permiso'),
                                (('no_visible', ''), 'no_visible'),
                                (('leido', AGG.rsplit('\n', 1)[0]), 'formato_no_reconocido'),
                                (('leido', AGG.replace('TID\tRX', 'TID\tTX')), 'formato_no_reconocido')]:
            with self.subTest(estado=estado):
                r, _, _ = self.muestra(debug=[lectura, ("leido", "ht not supported\n")])
                self.assertEqual(r["agg_status"], estado)
                self.assertIsNone(r["contexto_tx_por_tid"])
                self.assertFalse(r["ht_del_par"])

    @patch.object(ampdu.subprocess, "run")
    def test_iw_error_redactado_y_consulta_pasiva(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, ESTACION, f"error para {PAR}")
        self.assertEqual(ampdu.consultar_iw(VIF, "station", "dump"), ("consulta_fallida", ""))
        self.assertEqual(run.call_args.args[0], ["iw", "dev", VIF, "station", "dump"])
        self.assertTrue(run.call_args.kwargs["capture_output"])
        run.side_effect = FileNotFoundError()
        self.assertEqual(ampdu.consultar_iw(VIF, "info"), ("iw_no_disponible", ""))

    def test_cli_lee_par_por_stdin_y_no_refleja_argumentos_erroneos(self):
        salida, errores = io.StringIO(), io.StringIO()
        r, _, _ = self.muestra()
        with patch("sys.stdin", io.StringIO(PAR.upper() + "\n")), redirect_stdout(salida), \
                patch.object(ampdu, "diagnosticar", return_value=r) as diagnosticar:
            self.assertEqual(ampdu.main(["--par-stdin"]), 0)
        diagnosticar.assert_called_once_with(VIF, PAR)
        self.assertEqual(json.loads(salida.getvalue())["estacion_del_par"], "presente")
        self.assertNotRegex(salida.getvalue(), ampdu.MAC)
        with redirect_stderr(errores), self.assertRaises(SystemExit) as error:
            ampdu.main(["--interfaz", PAR])
        self.assertEqual(error.exception.code, 2)
        self.assertNotRegex(errores.getvalue(), ampdu.MAC)


if __name__ == "__main__":
    unittest.main()
