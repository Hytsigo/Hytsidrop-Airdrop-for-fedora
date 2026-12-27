"""Offline coverage of the short-lived report sampler, no debugfs or network."""
import json
import unittest
from unittest.mock import MagicMock, patch

import par_ensayo_ba as ba


class ReportProbeTest(unittest.TestCase):
    def test_only_usb_phy_syntax(self):
        for value in ("phy1/../../x", "", "phy", "phy2a", "/tmp/phy2"):
            with self.assertRaises(ValueError):
                ba.ReportProbe(value)

    def test_sampling_preserves_depth_drop_and_purge_counter(self):
        probe = ba.ReportProbe("phy5")
        raw = "\n".join(f"{key} {n}" for n, key in enumerate(probe.fields, 1))
        second = raw.replace("phy_report_depth 1", "phy_report_depth 0").replace(
            "phy_report_purges 2", "phy_report_purges 3")
        with (patch.object(ba.Path, "open") as file, patch("builtins.print") as out):
            file.return_value.__enter__.side_effect = [
                (raw + "\nprivate_field 1234").splitlines(), second.splitlines()]
            probe.sample(123)
            probe.sample(123.02)
            probe.sample(123.125)
            probe.flush()
            probe.flush()
        out.assert_called_once()
        data = json.loads(out.call_args.args[1])
        self.assertNotIn("private_field", data["fields"])
        self.assertEqual([x[:3] for x in data["samples"]], [[123000, 1, 2], [123125, 0, 3]])

    def test_invalid_samples_never_count_as_empty_queues(self):
        for text in ("", "phy_report_depth -1", "phy_report_depth 4\nphy_report_depth 5"):
            with patch.object(ba.Path, "open") as file, self.assertRaises(ValueError):
                file.return_value.__enter__.return_value = text.splitlines()
                ba.ReportProbe("phy0").sample(1)

    def test_missing_probe_does_not_end_registration(self):
        server, client, probe = MagicMock(), MagicMock(), MagicMock()
        probe.sample.side_effect = [None, OSError()]
        probe.disarm.side_effect = OSError(19, "device removed")
        server.__enter__.return_value = server
        server.accept.side_effect = [TimeoutError(), (client, None), TimeoutError()]
        client.recv.return_value = b"estado"
        selection = dict(pin="a" * 64, address="fe80::1", port=8770)
        with (patch.object(ba.socket, "socket", return_value=server),
              patch.object(ba, "uid_of", return_value=1000),
              patch.object(ba.time, "sleep"), patch("builtins.print")):
            ba.serve_alta("1" * 32, 1000, selection, manual=True, probe=probe)
        client.sendall.assert_called_once_with(b"MANUAL")
        self.assertEqual(server.settimeout.call_args_list[0].args, (0.1,))
        self.assertGreater(server.settimeout.call_args_list[-1].args[0], 300)
        with self.assertRaises(ValueError):
            ba.serve_alta("1" * 32, 1000, selection, probe=probe)


class FlowTest(unittest.TestCase):
    row = "0 0 [fe80::1%awdl0]:8771 [fe80::2]:41234 cubic bytes_received:65536"
    binding = "phy1/awdlibss0/02:00:00:00:00:02/3/00:25:00:ff:94:73\n"

    def test_selects_only_one_local_upload_from_verified_phone(self):
        for row in (self.row, self.row.replace("%awdl0]", "]%awdl0"),
                    self.row.replace("::2]", "::2%awdl0]")):
            self.assertEqual(ba.rx_flow(row, "fe80::2"), ("fe80::1", 41234))
        for old, new in (("65536", "65535"), ("8771", "8770"), ("41234", "0"),
                         ("::2]", "::3]"), ("awdl0", "wlo1"), ("%awdl0", ""),
                         ("::2]", "::2%wlo1]"), ("fe80::1", "2001:db8::1")):
            self.assertIsNone(ba.rx_flow(self.row.replace(old, new), "fe80::2"))
        self.assertIsNone(ba.rx_flow(self.row + "\n" + self.row.replace("41234", "41235"), "fe80::2"))

    def test_only_arms_verified_flow_then_disarms_on_close_or_change(self):
        probe = ba.ReportProbe("phy1")
        identity = {"phy": "/sys/example/phy1",
                    "links": {"mon0": {"mac": "02:00:00:00:00:01", "index": 4}}}
        selection = dict(identity=identity, mac="02:00:00:00:00:02", address="fe80::2", port=8770)
        with (patch.object(ba, "interface_identity", return_value=identity) as interfaces,
              patch.object(ba.subprocess, "check_output") as ss,
              patch.object(ba.Path, "read_text", return_value=self.binding),
              patch.object(ba.Path, "write_text") as write, patch("builtins.print") as out):
            ss.side_effect = [self.row, self.row, "", self.row, self.row.replace("41234", "41235")]
            for t in (1, 1.01, 2, 3, 4):
                probe.update_flow(t, selection)
            interfaces.return_value = dict(identity, phy="/sys/example/phy2")
            with self.assertRaises(ValueError):
                probe.update_flow(5, selection)
            record = "4 02:00:00:00:00:01 02:00:00:00:00:02 fe80::1 fe80::2 41234\n"
            self.assertEqual([c.args[0] for c in write.call_args_list], [record, "off\n", record, "off\n"])
            self.assertIsNone(probe.active)
            self.assertNotIn("fe80", str(out.call_args_list))
            self.assertNotIn(":41234", str(out.call_args_list))

    def test_existing_socket_loses_station_binding(self):
        probe = ba.ReportProbe("phy1")
        identity = {"phy": "/sys/example/phy1",
                    "links": {"mon0": {"mac": "02:00:00:00:00:01", "index": 4}}}
        selection = dict(identity=identity, mac="02:00:00:00:00:02", address="fe80::2", port=8770)
        with (patch.object(ba, "interface_identity", return_value=identity),
              patch.object(ba.subprocess, "check_output", return_value=self.row),
              patch.object(ba.Path, "read_text", side_effect=[self.binding, ""]),
              patch.object(ba.Path, "write_text") as write, patch("builtins.print")):
            probe.update_flow(1, selection)
            with self.assertRaises(ValueError):
                probe.update_flow(2, selection)
            self.assertIsNone(probe.active)
            write.assert_called_with("off\n", encoding="ascii")

    def test_partial_arm_rolls_back_mac80211(self):
        probe = ba.ReportProbe("phy1", 12)
        identity = {"phy": "/sys/example/phy1",
                    "links": {"mon0": {"mac": "02:00:00:00:00:01", "index": 4}}}
        selection = dict(identity=identity, mac="02:00:00:00:00:02", address="fe80::2", port=8770)
        with (patch.object(ba, "interface_identity", return_value=identity),
              patch.object(ba.subprocess, "check_output", return_value=self.row),
              patch.object(ba.Path, "read_text", return_value=self.binding),
              patch.object(ba.Path, "write_text", autospec=True,
                           side_effect=[1, OSError(), 4]) as write):
            with self.assertRaises(OSError):
                probe.update_flow(1, selection)
            self.assertIsNone(probe.active)
            first, second, rollback = write.call_args_list
            self.assertEqual(first.args[0], probe.mac_flow_path)
            self.assertEqual(second.args, (probe.flow_path, first.args[1]))
            self.assertEqual(rollback.args, (probe.mac_flow_path, "off\n"))

    def test_idle_station_warning_once_without_peer_details(self):
        selection = dict(mac="02:00:00:00:00:02", address="fe80::2", port=8770)
        for failure in (MagicMock(returncode=1), FileNotFoundError()):
            probe = ba.ReportProbe("phy1", 12)
            with (patch.object(ba.subprocess, "check_output", return_value=""),
                  patch.object(ba.subprocess, "run", side_effect=[MagicMock(returncode=0), failure]) as iw,
                  patch("builtins.print") as out):
                for t in (1, 2, 6, 12):
                    probe.update_flow(t, selection)
                self.assertEqual(iw.call_count, 2)
                out.assert_called_once()
                self.assertNotIn(selection["mac"], str(out.call_args))

    def test_both_probes_disarm_after_write_failure(self):
        probe = ba.ReportProbe("phy1", 4)
        probe.active = ("fe80::1", 41234)
        with patch.object(ba.Path, "write_text", autospec=True, side_effect=[OSError(), 4]) as write:
            with self.assertRaises(OSError):
                probe.disarm()
            self.assertEqual([c.args for c in write.call_args_list],
                             [(probe.flow_path, "off\n"), (probe.mac_flow_path, "off\n")])


class MultiProbeTest(unittest.TestCase):
    def test_correlates_only_matching_depth_and_activation(self):
        for configured, actual, armed in [(4, 4, 0), (12, 12, 0), (12, 4, 0), (4, 4, 1)]:
            probe = ba.ReportProbe("phy5", configured)
            values = {"armed": armed, "rx_urbs": actual, "monitor_in": 28, "rx_ok": 7}
            files = {path: [f"{k} {values.get(k, 0)}" for k in fields] + ["unrelated 31"]
                     for path, fields in probe.sources}
            with patch.object(ba.Path, "open", autospec=True) as stream:
                stream.side_effect = lambda p, **kw: MagicMock(__enter__=lambda _: files[p])
                if configured != actual or armed:
                    with self.assertRaises(ValueError):
                        probe.sample(47)
                    self.assertEqual(probe.rows, [])
                else:
                    probe.sample(47)
                    row = dict(zip(probe.fields, probe.rows[0][1:], strict=True))
                    self.assertEqual(row["monitor_in"], 28)
                    self.assertEqual(row["rx_ok"], 7)
                    self.assertNotIn("unrelated", row)
        with self.assertRaises(ValueError):
            ba.ReportProbe("phy5", 64)
