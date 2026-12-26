import contextlib
import io
from pathlib import Path
import unittest
from unittest.mock import patch

import ibss_sta


def ie(eid, body):
    return bytes((eid, len(body))) + body


# Synthetic fixtures only; not capabilities taken from a real peer.
HT = ie(45, bytes.fromhex("62001bff") + bytes(22))
RATES = ie(1, bytes.fromhex("8c9812")) + ie(50, bytes.fromhex("b06c"))
WMM_INFO = ie(221, bytes.fromhex("0050f202000100"))
WMM_PARAM = ie(221, bytes.fromhex("0050f2020101000003a4000027a4000042435e0062322f00"))
IES = RATES + HT + WMM_INFO
TARGET = ("phy0", "awdlibss0", "02:00:00:00:00:01", "02:00:00:00:00:02", 5745)


def arguments(ies=IES):
    phy, interface, cell, peer, freq = TARGET
    return ["--phy", phy, "--interface", interface, "--cell-bssid", cell,
            "--peer", peer, "--frequency", str(freq), "--ies-hex", ies.hex()]


class IbssStationTest(unittest.TestCase):
    def test_request_wire_format_and_no_synthetic_rates(self):
        path, request = ibss_sta.build_request(*TARGET, IES.hex())
        self.assertEqual(path, Path("/sys/kernel/debug/ieee80211/phy0/"
                                    "netdev:awdlibss0/ibss_sta_register"))
        self.assertEqual(request, bytes.fromhex(
            "01020000000001020000000002167162001bff"
            + "00" * 22 + "05078c9812b06c0050f202000100"))

    def test_accepts_full_wmm_parameter_and_unrelated_vendor_ie(self):
        ies = ie(221, bytes.fromhex("0017f203")) + RATES + HT + WMM_PARAM
        _, request = ibss_sta.build_request(*TARGET, ies.hex())
        self.assertEqual(request[42], 24)
        self.assertEqual(request[-24:], WMM_PARAM[2:])

    def test_rejects_bad_or_missing_evidence(self):
        invalid = [
            RATES + HT, RATES + WMM_INFO, HT + WMM_INFO,
            IES + b"\x01", IES[:-1], IES + HT, IES + WMM_PARAM,
            IES + ie(50, b"\x0c"), RATES + ie(45, bytes(26)) + WMM_INFO,
            RATES + ie(45, HT[2:-1]) + WMM_INFO,
            RATES + HT + ie(221, bytes.fromhex("0050f202000200")),
            RATES + HT + ie(221, bytes.fromhex("0050f20201010000") + bytes(16)),
            ie(1, b"\x8c\x0c") + HT + WMM_INFO,
            ie(1, b"\x82") + HT + WMM_INFO,
            ie(1, b"\xff") + HT + WMM_INFO,
        ]
        for value in invalid:
            with self.subTest(value=value.hex()), self.assertRaises(ValueError):
                ibss_sta.build_request(*TARGET, value.hex())

    def test_rejects_unsafe_targets(self):
        for index, value in [(0, "../phy0"), (1, "../other"), (2, TARGET[3]),
                             (3, "01:02:03:04:05:06"), (3, "00:00:00:00:00:00"),
                             (4, 5955)]:
            target = list(TARGET)
            target[index] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                ibss_sta.build_request(*target, IES.hex())

    def test_dry_run_never_opens_debugfs(self):
        output = io.StringIO()
        with patch("ibss_sta.register") as register, contextlib.redirect_stdout(output):
            self.assertEqual(ibss_sta.main(arguments()), 0)
            register.assert_not_called()
        self.assertIn("Dry-run only", output.getvalue())

    def test_bad_evidence_ends_before_apply(self):
        with patch("ibss_sta.register") as register, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                ibss_sta.main(arguments(HT) + ["--apply"])
            register.assert_not_called()

    def test_apply_uses_exactly_one_write(self):
        path, request = ibss_sta.build_request(*TARGET, IES.hex())
        with (patch("ibss_sta.os.open", return_value=17) as op,
              patch("ibss_sta.os.write", return_value=len(request)) as wr,
              patch("ibss_sta.os.close") as cl,
              contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(ibss_sta.main(arguments() + ["--apply"]), 0)
            self.assertEqual(op.call_args.args[0], path)
            wr.assert_called_once_with(17, request)
            cl.assert_called_once_with(17)

    def test_short_write_is_not_retried(self):
        with (patch("ibss_sta.os.open", return_value=17),
              patch("ibss_sta.os.write", return_value=1) as wr,
              patch("ibss_sta.os.close") as cl):
            with self.assertRaises(OSError):
                ibss_sta.register(Path("unused"), b"abc")
            wr.assert_called_once_with(17, b"abc")
            cl.assert_called_once_with(17)


if __name__ == "__main__":
    unittest.main()
