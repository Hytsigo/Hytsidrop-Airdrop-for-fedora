import json
import unittest

from tools.resumir_aire import summarize


class AggregateRates(unittest.TestCase):
    def test_separate_known_and_truncated_aggregates(self):
        sample = {"unix_s": 1, "ack_ofdm_airtime_us": 0, "counts": [
            ["usb_tx", "awdl_amsdu_2", "ht7", False, 20],
            ["usb_tx", "awdl_amsdu_2", "ht7", True, 2],
            ["usb_tx", "awdl_amsdu_2", "ht6", False, 3],
            ["usb_tx", "awdl_amsdu", "unknown", False, 4],
            ["usb_rx", "awdl_amsdu", "unknown", False, 8],
            ["evidence", "tx_ampdu_multi", "unknown", False, 3],
            ["evidence", "tx_ampdu_ba_match", "unknown", False, 2],
            ["usb_tx", "sender_data", "ht7", False, 5],
        ]}
        result = summarize([json.dumps(sample)], 1, 2)
        self.assertEqual(result["usb_tx_aggregates_by_rate"], {
            "awdl_amsdu_2": {"ht7": 22, "ht6": 3},
            "awdl_amsdu": {"unknown": 4},
        })
        self.assertEqual(result["usb_tx_ampdu_evidence"], {
            "tx_ampdu_multi": 3, "tx_ampdu_ba_match": 2,
        })
        self.assertEqual(result["usb_upload_by_rate"], {"ht7": 5})
