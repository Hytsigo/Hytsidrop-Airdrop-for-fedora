import io
import json
from pathlib import Path
import signal
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from tools import observar_awdl_wlo1 as obs


LOCAL = bytes.fromhex("021122334455")
PEER = bytes.fromhex("0266778899aa")
OTHER = bytes.fromhex("02bbccddeeff")
BSSID = obs.BSSID
PARAMS = 64 << 6 | 3 << 2 | 2
INFO_WLO1 = (
    "Interface wlo1\n\ttype managed\n"
    "\tchannel 149 (5745 MHz), width: 80 MHz, center1: 5775 MHz\n"
)
INFO_USB = (
    "Interface awdlibss0\n\ttype IBSS\n"
    "\tchannel 149 (5745 MHz), width: 40 MHz, center1: 5755 MHz\n"
)


def radiotap(fields):
    present = 0
    for bit, _, _ in fields:
        present |= 1 << bit
    raw = bytearray(8)
    raw[4:8] = present.to_bytes(4, "little")
    offset = 8
    for _, alignment, data in sorted(fields, key=lambda field: field[0]):
        aligned = (offset + alignment - 1) // alignment * alignment
        raw.extend(b"\0" * (aligned - offset))
        raw.extend(data)
        offset = aligned + len(data)
    raw[2:4] = len(raw).to_bytes(2, "little")
    return bytes(raw)


def rt(freq=5745, flags=None, ht=None, vht=None, ampdu=None, rate=None):
    fields = []
    if flags is not None:
        fields.append((1, 1, bytes([flags])))
    if rate is not None:
        fields.append((2, 1, bytes([rate])))
    if freq is not None:
        fields.append((3, 2, struct.pack("<HH", freq, 0)))
    if ht is not None:
        mcs, width40, short_gi = ht
        known = 7
        banderas = (1 if width40 else 0) | (4 if short_gi else 0)
        fields.append((19, 1, bytes([known, banderas, mcs])))
    if ampdu is not None:
        fields.append((20, 4, struct.pack("<IHBB", ampdu, 0, 0, 0)))
    if vht is not None:
        mcs, nss, width, short_gi = vht
        known = 0x40 | 0x04
        banderas = 4 if short_gi else 0
        mcs_nss = (mcs << 4) | nss
        data = struct.pack("<HBBIBBH", known, banderas, width, mcs_nss, 0, 0, 0)
        fields.append((21, 2, data))
    return radiotap(fields)


def frame(fc, ra, ta):
    return struct.pack("<HH", fc, 0) + ra + ta


def request(ra=PEER, ta=LOCAL):
    return frame(0xD0, ra, ta) + BSSID + b"\0\0" + struct.pack(
        "<BBBHHH", 3, 0, 9, PARAMS, 0, 0
    )


def response(token=9, params=PARAMS, status=0):
    return frame(0xD0, LOCAL, PEER) + BSSID + b"\0\0" + struct.pack(
        "<BBBHHH", 3, 1, token, status, params, 0
    )


def qos(seq, ra=PEER, ta=LOCAL, tid=3, retry=False, bssid=BSSID, payload=b""):
    fc = 0x88 | (0x0800 if retry else 0)
    return frame(fc, ra, ta) + bssid + struct.pack("<HH", seq << 4, tid) + payload


def ack(tid=3, bitmap=3, ra=LOCAL, ta=PEER):
    return frame(0x94, ra, ta) + struct.pack(
        "<HHQ", tid << 12 | 4, 4095 << 4, bitmap
    )


def pcap(packets):
    data = bytearray(struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 127))
    for index, packet in enumerate(packets):
        data.extend(struct.pack("<IIII", 1, index * 1000, len(packet), len(packet)))
        data.extend(packet)
    return bytes(data)


class FakeProc:
    def __init__(self, data, code=0, running=False):
        self.stdout = io.BytesIO(data)
        self.code = code
        self.running = running
        self.waited = False
        self.pid = 4242

    def wait(self, timeout=None):
        self.waited = True
        return self.code

    def poll(self):
        if self.running and not self.waited:
            return None
        return self.code


class RadiotapTest(unittest.TestCase):
    def test_ht40_and_vht80_fields_and_ampdu_presence(self):
        radio, _ = obs.parse_radiotap(rt(ht=(7, True, False)))
        self.assertEqual(
            (radio["ht_mcs"], radio["width_mhz"], radio["short_gi"]),
            (7, 40, False),
        )
        self.assertEqual(radio["ampdu_status"], "desconocido")
        self.assertFalse(radio["ampdu_present"])

        radio, _ = obs.parse_radiotap(rt(vht=(9, 1, 4, True), ampdu=17))
        self.assertEqual(
            (radio["vht_mcs"], radio["vht_nss"], radio["width_mhz"], radio["short_gi"]),
            (9, 1, 80, True),
        )
        self.assertEqual(
            (radio["ampdu_status"], radio["ampdu_present"], radio["ampdu_ref"]),
            ("presente", True, 17),
        )

    def test_vht_width_codes_and_ht20(self):
        for code, esperado in [(0, 20), (1, 40), (4, 80), (11, 160)]:
            with self.subTest(code=code):
                radio, _ = obs.parse_radiotap(rt(vht=(5, 2, code, False)))
                self.assertEqual(radio["width_mhz"], esperado)
        radio, _ = obs.parse_radiotap(rt(ht=(3, False, False)))
        self.assertEqual(radio["width_mhz"], 20)

    def test_legacy_rate_and_malformed(self):
        radio, _ = obs.parse_radiotap(rt(rate=24, freq=None))
        self.assertEqual(radio["legacy_mbps"], 12.0)
        self.assertIsNone(obs.parse_radiotap(b"\x01\0\x08\0\0\0\0\0"))
        self.assertIsNone(obs.parse_radiotap(b"\0\0\x10\0\0\0\0\0"))
        self.assertIsNone(obs.parse_radiotap(b""))


class AnalizadorTest(unittest.TestCase):
    def setUp(self):
        self.analizador = obs.Analizador(LOCAL, PEER)

    def see(self, *packets):
        for index, packet in enumerate(packets):
            self.analizador.observar(
                1000 + index * 1_000_000, packet, len(packet)
            )

    def test_ht40_retry_and_unknown_ampdu_status(self):
        self.see(
            rt(ht=(7, True, False)) + qos(10, payload=b"SECRETPAYLOAD"),
            rt(ht=(7, True, False)) + qos(11, retry=True),
        )
        resultado = self.analizador.resultado(180)
        datos = resultado["datos_qos"]
        self.assertEqual(datos["total"], 2)
        self.assertEqual(datos["retry"], {"no": 1, "si": 1, "pct": 50.0})
        self.assertEqual(
            datos["ampdu_status"], {"presente": 0, "desconocido": 2}
        )
        filas = {fila["retry"]: fila for fila in datos["por_combinacion"]}
        self.assertEqual(
            (filas[False]["tipo_tasa"], filas[False]["mcs"], filas[False]["ancho_mhz"],
             filas[False]["gi_corto"], filas[False]["ampdu_status"]),
            ("ht", 7, 40, False, "desconocido"),
        )
        self.assertTrue(filas[True]["retry"])

    def test_vht80_sgi_and_ampdu_present(self):
        packet = rt(vht=(9, 1, 4, True), ampdu=17) + qos(1)
        self.see(packet)
        resultado = self.analizador.resultado(180)
        self.assertEqual(
            resultado["datos_qos"]["ampdu_status"],
            {"presente": 1, "desconocido": 0},
        )
        fila = resultado["datos_qos"]["por_combinacion"][0]
        self.assertEqual(
            (fila["tipo_tasa"], fila["mcs"], fila["nss"], fila["ancho_mhz"],
             fila["gi_corto"], fila["ampdu_status"]),
            ("vht", 9, 1, 80, True, "presente"),
        )

    def test_filters_pair_bssid_frequency_fcs_and_types(self):
        no_qos = frame(0x80, PEER, LOCAL) + BSSID + b"\0\0"
        self.see(
            rt(ht=(7, True, False)) + qos(1, ra=OTHER, ta=LOCAL),
            rt(ht=(7, True, False)) + qos(2, bssid=OTHER),
            rt(freq=5180, ht=(7, True, False)) + qos(3),
            rt(flags=0x40, ht=(7, True, False)) + qos(4),
            rt(ht=(7, True, False)) + no_qos,
            rt(ht=(7, True, False)) + qos(9, payload=b"SECRETPAYLOAD"),
            rt(ht=(7, True, False)) + qos(10, ra=LOCAL, ta=PEER),
        )
        resultado = self.analizador.resultado(180)
        self.assertEqual(resultado["tramas_enlace"]["total"], 2)
        self.assertEqual(
            resultado["tramas_enlace"]["por_direccion"],
            {"usb_tx": 1, "usb_rx": 1},
        )
        self.assertEqual(resultado["datos_qos"]["total"], 2)
        self.assertEqual(resultado["block_ack"]["intercambio_tid3"]["tx_qos"], 1)

    def test_addba_dialogue_and_block_ack(self):
        self.see(
            rt(ht=(7, True, False)) + request(),
            rt(ht=(7, True, False)) + response(),
            rt(ht=(7, True, False), ampdu=17) + qos(4095),
            rt(ht=(7, True, False), ampdu=17) + qos(0),
            rt(ht=(7, True, False)) + ack(bitmap=3),
        )
        resultado = self.analizador.resultado(180)
        self.assertEqual(resultado["tramas_enlace"]["total"], 5)
        self.assertEqual(
            resultado["tramas_enlace"]["por_tipo"],
            {"accion": 2, "datos_qos": 2, "block_ack": 1},
        )
        self.assertEqual(
            resultado["block_ack"]["tramas_ba"], {"usb_tx": 0, "usb_rx": 1}
        )
        self.assertTrue(resultado["block_ack"]["observado"])
        self.assertTrue(resultado["block_ack"]["acuse_hacia_usb_observado"])
        conteo = resultado["block_ack"]["intercambio_tid3"]
        for clave in (
            "tx_qos", "tx_ampdu_multi", "rx_compressed_ba",
            "tx_ampdu_ba_match", "tx_ampdu_ba_after_addba",
            "tx_addba_request", "rx_addba_success",
        ):
            with self.subTest(clave=clave):
                self.assertGreater(conteo[clave], 0)
        self.assertEqual(conteo["tx_qos"], 2)
        self.assertEqual(conteo["tx_ampdu_multi"], 1)
        self.assertEqual(conteo["tx_ampdu_ba_match"], 1)
        self.assertEqual(conteo["tx_ampdu_ba_after_addba"], 1)

    def test_fcs_strip_allows_block_ack_length(self):
        packet = rt(flags=0x10, ht=(7, True, False)) + ack() + bytes(4)
        self.analizador.observar(0, packet, len(packet))
        resultado = self.analizador.resultado(180)
        self.assertEqual(
            resultado["block_ack"]["tramas_ba"], {"usb_tx": 0, "usb_rx": 1}
        )

    def test_block_ack_qos_match_without_ampdu_status(self):
        self.see(
            rt(ht=(7, True, False)) + qos(4095),
            rt(ht=(7, True, False)) + qos(0),
            rt(ht=(7, True, False)) + ack(bitmap=3),
        )
        resultado = self.analizador.resultado(180)
        self.assertEqual(
            resultado["datos_qos"]["ampdu_status"], {"presente": 0, "desconocido": 2}
        )
        conteo = resultado["block_ack"]["intercambio_tid3"]
        self.assertEqual(conteo["tx_qos"], 2)
        self.assertEqual(conteo["rx_compressed_ba"], 1)
        self.assertEqual(conteo["rx_compressed_ba_qos_match"], 1)
        self.assertEqual(conteo["tx_ampdu_multi"], 0)
        self.assertEqual(conteo["tx_ampdu_ba_match"], 0)

    def test_json_has_no_addresses_or_payload(self):
        self.see(rt(ht=(7, True, False)) + qos(1, payload=b"SECRETPAYLOAD"))
        texto = json.dumps(self.analizador.resultado(180), ensure_ascii=False)
        for mac in (LOCAL, PEER, OTHER, BSSID):
            self.assertNotIn(obs.formatear_mac(mac), texto)
        self.assertNotIn("SECRETPAYLOAD", texto)
        self.assertIn("desconocido", texto)


class PreflightTest(unittest.TestCase):
    def preflight(self, *, existe=False, info_observador=INFO_WLO1,
                 info_usb=INFO_USB, ruta=True, phy_observador=None,
                 phy_usb=None, phy_monitor=None, mac_usb=LOCAL,
                 mac_monitor=LOCAL, peer=PEER):
        phy_observador = phy_observador or Path("/sys/devices/phy0")
        phy_usb = phy_usb or Path("/sys/devices/phy1")
        phy_monitor = phy_monitor or phy_usb
        phys = {
            obs.INTERFAZ_OBSERVADORA: phy_observador,
            obs.INTERFAZ_USB: phy_usb,
            obs.INTERFAZ_USB_MONITOR: phy_monitor,
        }
        macs = {obs.INTERFAZ_USB: mac_usb, obs.INTERFAZ_USB_MONITOR: mac_monitor}
        infos = {obs.INTERFAZ_OBSERVADORA: info_observador, obs.INTERFAZ_USB: info_usb}
        with patch.object(obs, "existe_interfaz", return_value=existe), \
                patch.object(obs, "resolver_phy", side_effect=lambda nombre: phys[nombre]), \
                patch.object(obs, "ruta_por", return_value=ruta), \
                patch.object(obs, "info_interfaz", side_effect=lambda nombre: infos[nombre]), \
                patch.object(obs, "leer_mac", side_effect=lambda nombre: macs[nombre]):
            return obs.verificar_preflight(peer)

    def test_contexto_valido(self):
        contexto = self.preflight()
        self.assertEqual(contexto["phy_observador"], "phy0")
        self.assertEqual(contexto["phy_usb"], "phy1")
        self.assertEqual(contexto["local"], LOCAL)
        self.assertEqual(contexto["peer"], PEER)
        self.assertEqual(contexto["canal_observador"]["ancho_mhz"], 80)
        self.assertEqual(contexto["canal_observador"]["centro_mhz"], 5775)
        self.assertEqual(contexto["canal_usb"]["ancho_mhz"], 40)
        self.assertEqual(contexto["canal_usb"]["centro_mhz"], 5755)

    def test_rechaza_phy_compartido_ruta_canal_monitor_y_par(self):
        casos = [
            {"phy_observador": Path("/sys/devices/phy1"), "phy_usb": Path("/sys/devices/phy1")},
            {"ruta": False},
            {"info_usb": INFO_USB.replace("width: 40 MHz, center1: 5755", "width: 20 MHz")},
            {"existe": True},
            {"peer": LOCAL},
            {"peer": BSSID},
            {"peer": obs.BSSID_IBSS},
            {"mac_monitor": OTHER},
            {"info_observador": INFO_WLO1.replace("type managed", "type monitor")},
        ]
        for cambios in casos:
            with self.subTest(cambios=cambios):
                with self.assertRaises(obs.ObservacionError):
                    self.preflight(**cambios)


class EjecucionTest(unittest.TestCase):
    def contexto(self):
        return {
            "phy_observador": "phy0",
            "phy_observador_path": Path("/sys/devices/phy0"),
            "phy_usb": "phy1",
            "local": LOCAL,
            "peer": PEER,
            "canal_observador": {
                "primario": 149, "frecuencia_mhz": 5745,
                "ancho_mhz": 80, "centro_mhz": 5775,
            },
            "canal_usb": {
                "primario": 149, "frecuencia_mhz": 5745,
                "ancho_mhz": 40, "centro_mhz": 5755,
            },
            "monitor": obs.MONITOR_TEMPORAL,
        }

    def test_monitor_temporal_limpia_si_falla_verificacion(self):
        calls = []
        with patch.object(obs, "agregar_monitor", side_effect=lambda *a: calls.append("add")), \
                patch.object(obs, "levantar_monitor", side_effect=lambda *a: calls.append("up")), \
                patch.object(obs, "verificar_monitor",
                             side_effect=obs.ObservacionError("fallo")), \
                patch.object(obs, "eliminar_monitor", side_effect=lambda *a: calls.append("del")):
            with self.assertRaises(obs.ObservacionError):
                with obs.monitor_temporal(self.contexto()):
                    pass
        self.assertEqual(calls, ["add", "up", "del"])

    def test_ejecutar_observacion_limpia_tras_error_e_interrupcion(self):
        for error in (obs.ObservacionError("fallo"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                with patch.object(obs, "verificar_preflight",
                                  return_value=self.contexto()) as preflight, \
                        patch.object(obs, "agregar_monitor") as agregar, \
                        patch.object(obs, "levantar_monitor") as levantar, \
                        patch.object(obs, "verificar_monitor") as verificar, \
                        patch.object(obs, "eliminar_monitor") as eliminar, \
                        patch.object(obs, "capturar_y_analizar",
                                     side_effect=error) as capturar:
                    with self.assertRaises(type(error)):
                        obs.ejecutar_observacion(PEER, 10)
                preflight.assert_called_once_with(PEER, obs.MONITOR_TEMPORAL)
                agregar.assert_called_once_with("phy0", obs.MONITOR_TEMPORAL)
                levantar.assert_called_once_with(obs.MONITOR_TEMPORAL)
                verificar.assert_called_once_with(obs.MONITOR_TEMPORAL, self.contexto())
                capturar.assert_called_once_with(
                    obs.MONITOR_TEMPORAL, self.contexto(), 10
                )
                eliminar.assert_called_once_with(obs.MONITOR_TEMPORAL)

    def test_timeout_124_se_acepta_y_filtro_es_del_par(self):
        packet = rt(ht=(7, True, False)) + qos(1)
        proceso = FakeProc(pcap([packet]), code=124)
        with patch.object(obs.subprocess, "Popen", return_value=proceso) as popen:
            resultado = obs.capturar_y_analizar(
                obs.MONITOR_TEMPORAL, self.contexto(), 180
            )
        self.assertEqual(resultado["datos_qos"]["total"], 1)
        self.assertEqual(resultado["ventana"]["duracion_solicitada_s"], 180)
        self.assertEqual(resultado["verificacion"]["canal_observador"]["ancho_mhz"], 80)
        orden = popen.call_args.args[0]
        self.assertEqual(
            orden[:6],
            ["timeout", "--foreground", "--signal=INT", "--kill-after=3s",
             "180s", "tcpdump"],
        )
        self.assertEqual(orden[orden.index("-i") + 1], obs.MONITOR_TEMPORAL)
        filtro = orden[-1]
        self.assertIn(f"wlan addr1 {obs.formatear_mac(LOCAL)}", filtro)
        self.assertIn(f"wlan addr2 {obs.formatear_mac(PEER)}", filtro)
        self.assertIn("wlan[0] = 0xd0", filtro)
        self.assertIn("wlan[0] = 0x88", filtro)
        self.assertIn("wlan[0] = 0x94", filtro)
        self.assertTrue(popen.call_args.kwargs["start_new_session"])

    def test_pcap_invalido_termina_grupo(self):
        proceso = FakeProc(b"no es pcap", running=True)
        with patch.object(obs.subprocess, "Popen", return_value=proceso), \
                patch.object(obs.os, "killpg") as killpg:
            with self.assertRaises(obs.ObservacionError):
                obs.capturar_y_analizar(obs.MONITOR_TEMPORAL, self.contexto(), 5)
        killpg.assert_called_once_with(proceso.pid, signal.SIGTERM)

    def test_codigo_de_salida_no_esperado(self):
        packet = rt(ht=(7, True, False)) + qos(1)
        proceso = FakeProc(pcap([packet]), code=1)
        with patch.object(obs.subprocess, "Popen", return_value=proceso):
            with self.assertRaises(obs.ObservacionError):
                obs.capturar_y_analizar(obs.MONITOR_TEMPORAL, self.contexto(), 5)


class CliTest(unittest.TestCase):
    def test_lee_peer_archivo_y_stdin_sin_mostrar_mac(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "peer"
            ruta.write_text(obs.formatear_mac(PEER) + "\n", encoding="ascii")
            self.assertEqual(obs.leer_peer(peer_archivo=ruta), PEER)
        with patch("sys.stdin", io.StringIO(obs.formatear_mac(PEER).upper() + "\n")):
            self.assertEqual(obs.leer_peer(peer_stdin=True), PEER)
        salida, errores = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "peer"
            ruta.write_text(obs.formatear_mac(PEER) + "\n", encoding="ascii")
            with patch.object(obs, "ejecutar_observacion",
                              return_value={"ok": True}) as ejecutar, \
                    redirect_stdout(salida), redirect_stderr(errores):
                self.assertEqual(
                    obs.main(["--peer-archivo", str(ruta), "--duracion", "5"]), 0
                )
        ejecutar.assert_called_once_with(PEER, 5, obs.MONITOR_TEMPORAL)
        self.assertEqual(json.loads(salida.getvalue()), {"ok": True})
        self.assertNotIn(obs.formatear_mac(PEER), salida.getvalue() + errores.getvalue())

    def test_error_de_peer_no_refleja_la_mac(self):
        salida, errores = io.StringIO(), io.StringIO()
        with patch("sys.stdin", io.StringIO("01:11:22:33:44:55\n")), \
                redirect_stdout(salida), redirect_stderr(errores):
            self.assertEqual(obs.main(["--peer-stdin"]), 1)
        texto = salida.getvalue() + errores.getvalue()
        self.assertNotIn("01:11:22:33:44:55", texto)
        self.assertIn("MAC de par válida", texto)

    def test_argumentos_invalidos_no_filtran_valor(self):
        salida, errores = io.StringIO(), io.StringIO()
        with redirect_stdout(salida), redirect_stderr(errores):
            with self.assertRaises(SystemExit) as error:
                obs.main(["--duracion", "00:11:22:33:44:55", "--peer-stdin"])
        self.assertEqual(error.exception.code, 2)
        self.assertNotIn("00:11:22:33:44:55", errores.getvalue())


if __name__ == "__main__":
    unittest.main()
