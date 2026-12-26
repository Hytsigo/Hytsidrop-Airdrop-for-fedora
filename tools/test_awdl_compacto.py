from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import awdl_compacto as compact
from tools.awdl_compacto import Evidence, mif, MANDATORY, BSSID

RADIO = bytes.fromhex("00000c000800000071168000")
LOCAL, PEER = bytes([2])*6, bytes([4])*6
HT = bytes.fromhex("00006f001fffff0000")
MIF = bytes.fromhex("7f0017f208100300") + bytes(8)
TLV = bytes([7,9,0]) + HT
RATES = bytes([17,5,0,1,3,140,24,48])


def packet(fc, body, peer=PEER):
    return RADIO + bytes([fc,0,0,0]) + LOCAL + peer + BSSID + bytes(2) + body


class CompactTests(unittest.TestCase):
    def setUp(self):
        self.ev = Evidence(PEER, LOCAL)

    def observe(self, packet, sec=100):
        self.ev.observe(sec, packet, len(packet))

    def confirm(self):
        self.observe(packet(0x88, bytes([3,0,1])))
        self.observe(packet(0xd0, bytes.fromhex("0300010e1000000000")))

    def test_iphone14_normal_dry_run_only(self):
        self.observe(packet(0xd0, MIF + TLV))
        self.confirm()
        with self.assertRaisesRegex(ValueError, "OFDM"):
            self.ev.request(101)
        self.assertEqual(self.ev.request(101, True)[18:], HT + MANDATORY)

    def test_wire_and_expiry(self):
        self.observe(packet(0xd0, MIF + TLV + RATES))
        self.confirm()
        req = self.ev.request(100)
        self.assertEqual(req[:18], bytes.fromhex("02022500ff94730404040404041671090303"))
        self.assertEqual(req[18:], HT + MANDATORY)
        with self.assertRaisesRegex(ValueError, "mif"):
            self.ev.request(102)
        self.observe(packet(0xd0, MIF + TLV + RATES), 115)
        with self.assertRaisesRegex(ValueError, "qos"):
            self.ev.request(115)

    def test_no_mix(self):
        self.observe(packet(0xd0, MIF + TLV + RATES))
        self.confirm()
        self.observe(packet(0xd0, MIF + TLV))
        self.assertEqual(set(self.ev.seen), {"mif"})
        self.observe(packet(0x88, bytes(5), bytes([6])*6))
        self.assertNotIn("qos", self.ev.seen)
        self.observe(packet(0xd0, MIF + TLV + TLV))
        self.assertFalse(self.ev.seen)

    def test_bad_fields(self):
        for data in [TLV[:-1], TLV + RATES[:-1], TLV + RATES*2,
                     TLV + bytes([17,3,0,1,1,2]), TLV.replace(b'\x1f', b'\xff')]:
            with self.assertRaises(ValueError):
                mif(data)

    def test_kernel_minimum_contains_no_fake_rates(self):
        self.observe(packet(0xd0, MIF + TLV))
        self.confirm()
        request = self.ev.request(100, kernel_minimum=True)
        self.assertEqual(request[0], 3)
        self.assertEqual(request[15:18], bytes([9, 0, 3]))
        self.assertEqual(request[18:], HT)
        with self.assertRaises(ValueError):
            self.ev.request(100, True, True)

    def test_never_replace_explicit_rates(self):
        self.observe(packet(0xd0, MIF + TLV + RATES))
        self.confirm()
        self.assertEqual(self.ev.request(100, kernel_minimum=True), self.ev.request(100))

    def test_ht40_variant_requires_peer_width_and_rx_mcs7(self):
        for cap, rx_mask, confirmed in ((0x0002, 0xff, True), (0, 0xff, False),
                                        (0x4002, 0xff, False), (0x0002, 0x7f, False)):
            with self.subTest(cap=cap, rx_mask=rx_mask):
                ht = HT[:2] + cap.to_bytes(2, "little") + HT[4:5] + bytes([rx_mask]) + HT[6:]
                self.observe(packet(0xd0, MIF + TLV[:3] + ht))
                self.confirm()
                control = self.ev.request(100, kernel_minimum=True)
                if confirmed:
                    self.assertEqual(self.ev.request(100, kernel_minimum=True,
                                                     require_ht40_mcs7=True), control)
                else:
                    with self.assertRaisesRegex(ValueError, "no confirma HT40 y RX MCS7"):
                        self.ev.request(100, kernel_minimum=True, require_ht40_mcs7=True)

    def test_single_stream_and_delayed_ba(self):
        self.observe(packet(0xd0, MIF + bytes([7,8,0]) + bytes.fromhex("00006f001fff0000")))
        self.observe(packet(0x88, bytes([3,0,1])))
        self.observe(packet(0xd0, bytes.fromhex("0300010c1000000000")))
        with self.assertRaisesRegex(ValueError, "addba"):
            self.ev.request(100, kernel_minimum=True)
        self.confirm()
        self.assertEqual(len(self.ev.request(100, kernel_minimum=True)), 26)

    def test_refused_tls_recovers_on_same_capture_with_fresh_evidence(self):
        self.check_refused_tls(recovers=True)

    def test_persistent_refusal_ends_without_kernel_writes(self):
        self.check_refused_tls(recovers=False)

    def check_refused_tls(self, recovers):
        args = SimpleNamespace(modelo="14", simular_obligatorias=False, minimo_kernel=True,
                               require_ht40_mcs7=False, vincular=True)
        selection = object()
        mif_packet = packet(0xd0, MIF + TLV)
        self.observe(mif_packet)
        self.confirm()
        now = 100

        def frames():
            nonlocal now
            for now, frame in ((100, mif_packet), (100.5, mif_packet),
                               (103, packet(0x88, bytes([3, 0, 1]))), (104, mif_packet)):
                yield int(now * 1e9), frame, len(frame)

        def apply():
            compact.apply_registration("path", "parameter", "binding", self.ev, args, selection)

        attempts = []

        def revalidate(value):
            self.assertIs(value, selection)
            attempts.append(now)
            bind.assert_not_called()
            register.assert_not_called()
            if len(attempts) == 1 or not recovers:
                raise ConnectionRefusedError(111, "Connection refused")

        with (patch.object(compact, "revalidate", side_effect=revalidate),
              patch.object(compact.time, "time", side_effect=lambda: now),
              patch.object(compact.time, "monotonic", side_effect=lambda: now),
              patch.object(compact, "bind_once") as bind,
              patch.object(compact, "register") as register,
              patch("builtins.print") as log):
            result = compact.capture_evidence(self.ev, frames(), args, apply)

        self.assertEqual(attempts, [100, 104])  # Ni ráfaga ni reintento con MIF caducado.
        self.assertIn("ECONNREFUSED", log.call_args.args[0])
        self.assertIs(result["alta"], recovers)
        if recovers:
            bind.assert_called_once_with("parameter", "binding", True)
            register.assert_called_once_with("path", self.ev.request(104, kernel_minimum=True))
            self.assertNotIn("revalidacion_pendiente", result)
        else:
            self.assertIn("ECONNREFUSED", result["revalidacion_pendiente"])
            bind.assert_not_called()
            register.assert_not_called()

    def test_binding_is_opt_in_and_immutable(self):
        from tools.awdl_compacto import bind_once
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            param = Path(directory) / "param"
            param.touch()
            with self.assertRaises(ValueError):
                bind_once(param, "first", False)
            self.assertEqual(param.read_text(), "")
            bind_once(param, "first", True)
            bind_once(param, "first", False)
            with self.assertRaises(ValueError):
                bind_once(param, "second", True)
            self.assertEqual(param.read_text(), "first")
