import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from tools import medir_tcp as meter


class TestMeter(unittest.TestCase):
    def test_filter(self):
        line = "[fe80::123%awdl0]:8771 bytes_received:1024 data_segs_in:2"
        self.assertEqual(meter.parse_ss(line + "\n" + line), {})
        self.assertEqual(meter.parse_ss(line.replace("awdl0", "lo")), {})
        self.assertEqual(
            meter.parse_ss(line),
            {"bytes_received": 1024, "data_segs_in": 2, "rcv_ooopack": 0},
        )

    def test_socket_gauges(self):
        line = "32 0 [fe80::1%awdl0]:8771 skmem:(r123,rb456,t0) bytes_received:99"
        info = meter.parse_ss(line)
        self.assertEqual(
            info,
            {"recv_q": 32, "rmem_alloc": 123, "rcv_buf": 456, "bytes_received": 99},
        )
        self.assertEqual(meter.delta(info, info), {"bytes_received": 0})

    def test_unavailable_counters(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = meter.Path(tmp)
            self.assertEqual(meter.host_counters(root, root), {})
            (root / "meminfo").write_text("Dirty: 4 kB\nWriteback: 2 kB\n")
            (root / "pressure").mkdir()
            (root / "pressure/io").write_text("some avg10=0 total=152\n")
            self.assertEqual(
                meter.host_counters(root, root),
                {"dirty_kib": 4, "writeback_kib": 2, "io_some_us": 152},
            )

    def test_transfer(self):
        output = io.StringIO()
        readings = (
            [0, OSError(), 0] + [600000 * i for i in range(1, 32)] + [600000 * 31] * 20
        )
        with (
            patch.object(meter, "rx_bytes", side_effect=readings),
            patch.object(
                meter,
                "socket_info",
                side_effect=[
                    {"bytes_received": 50},
                    {"bytes_received": 5900050},
                    {},
                    {},
                    {},
                    {},
                ],
            ),
            patch.object(meter.time, "sleep"),
            patch.object(
                meter.time, "monotonic", side_effect=[i / 10 for i in range(60)]
            ),
            redirect_stdout(output),
            self.assertRaises(StopIteration),
        ):
            meter.measure()
        first, data, _, busy, _, _, last = output.getvalue().splitlines()
        self.assertFalse(json.loads(busy)["socket_observed"])
        self.assertEqual((first, last), ("TCP inicio", "TCP fin"))
        record = json.loads(data)
        self.assertEqual(record["tap_MB_s"], 6)
        self.assertEqual(record["tcp_delta"], {"bytes_received": 5900000})
        self.assertEqual(record["bins_ms"], [100] * 10)

    def test_reset_closes_the_interval(self):
        output = io.StringIO()
        with (
            patch.object(
                meter, "rx_bytes", side_effect=[0, 100000, 0, 100000, OSError()]
            ),
            patch.object(meter, "socket_info", return_value={"bytes_received": 1}),
            patch.object(meter.time, "sleep"),
            redirect_stdout(output),
            self.assertRaises(StopIteration),
        ):
            meter.measure()
        self.assertEqual(output.getvalue().splitlines(), ["TCP inicio", "TCP fin"] * 2)

    def test_host_pressure_and_irqs(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = meter.Path(tmp)
            (root / "pressure").mkdir()
            (root / "pressure/cpu").write_text("some avg10=1 total=333\n")
            (root / "interrupts").write_text(
                " CPU0 CPU3\n 39: 2 7 PCI xhci_hcd\n40: 1 5 other\n"
            )
            (root / "softirqs").write_text(" CPU0 CPU3\n NET_RX: 901 14\n")
            self.assertEqual(
                meter.host_counters(root, root),
                {
                    "xhci_irq_39": {"CPU0": 2, "CPU3": 7},
                    "softirq_net_rx": {"CPU0": 901, "CPU3": 14},
                    "cpu_some_us": 333,
                },
            )
