import unittest

from tools.analizar_bandas import sessions, summaries, summarize


class TestBandAnalysis(unittest.TestCase):
    def test_clock_reset(self):
        rows = [{"start_ms": x} for x in (100, 200, 0, 100)]
        self.assertEqual(list(sessions(rows)), [rows[:2], rows[2:]])

    def test_pauses_and_overlapping_peers(self):
        samples = [
            {
                "radio_ms": t,
                "monotonic_ms": t,
                "partial_bytes": t * 6000,
                "active_sequences": [[149, 6], [149, 6], [44, 6]],
                "gro_ns": 250000,
                "awdl0": {"index": 3, "tx_dropped": i},
            }
            for i, t in enumerate([2000, 3000])
        ]
        windows = [
            {
                "start_ms": t,
                "rx_gaps": {"max_us": gap},
                "rx_tcp_payload_bytes": 1200,
                "return_bare_acks": 1,
                "rx_payload_mpdus": 1,
                "retry_set": {"frames": 0},
            }
            for t, gap in [
                (100, 80000),
                (900, 65000),
                (2000, 70000),
                (2100, 135000),
                (3000, 204000),
                (3200, 300000),
                (4200, 75000),
            ]
        ]
        result = summarize(samples, windows, 149)
        self.assertEqual(result["gap_families"], [1, 1, 1])
        self.assertEqual(result["gap_sum_s"], 0.409)
        self.assertEqual(result["sequences"], [([149, 6], 2)])
        self.assertEqual(result["partial_median_MB_s"], 6)
        self.assertEqual(result["tx_drops"], 1)
        self.assertEqual(result["acks"], 5)
        self.assertIsNone(result["gap_bin_sum_us"])
        self.assertIsNone(result["af_packet_drops_observed"])
        with self.assertRaises(ValueError):
            summarize(samples, [], 149)

    def test_weighted_rate_resets_and_nonoverlapping_windows(self):
        samples = [
            {
                "radio_ms": t,
                "monotonic_ms": t,
                "partial_bytes": size,
                "gro_ns": 250000,
                "awdl0": {"index": 4, "tx_dropped": drops},
            }
            for t, size, drops in [
                (100, 0, 2),
                (600, 500000, 0),
                (1600, 4500000, 5),
                (1800, 0, 5),
            ]
        ]
        windows = [
            {
                "start_ms": t,
                "rx_gaps": {"max_us": 6000, "bin_sum_us": [0, 0, 6000, 0, 0, 0]},
                "monitor": {"af_packet_drops": 0},
                "rx_tcp_payload_bytes": 100,
                "return_bare_acks": 1,
                "rx_payload_mpdus": 1,
                "retry_set": {"frames": 0},
            }
            for t in (1600, 1700, 1800)
        ]
        a, b = list(summaries(samples, windows, 149))
        self.assertEqual(a["partial_weighted_MB_s"], 3)
        self.assertIsNone(a["tx_drops"])
        self.assertEqual(a["gap_bin_sum_us"][2], 12000)
        self.assertEqual(a["af_packet_drops_observed"], 0)
        self.assertEqual(a["frames"] + b["frames"], 3)
