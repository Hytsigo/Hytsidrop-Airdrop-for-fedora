import unittest
from tools.estado_estacion import summary


class StationSummary(unittest.TestCase):
    def test_partial_ht_is_not_wmm(self):
        result = summary({"mac": "hidden", "station_mif": {
            "awdl_ht": [0, 0, 110, 17, 19, 255, 255, 0, 0],
            "frequency_mhz": 5745, "rates": [12], "extended_rates": [24],
        }})
        self.assertNotIn("hidden", str(result))
        self.assertTrue(result["ht_awdl_40mhz"])
        self.assertEqual(result["ht_ie_bytes"], 0)
        self.assertEqual(result["wmm_ie_bytes"], 0)
        self.assertEqual(result["tasas_anunciadas"], 2)

    def test_missing_is_unknown(self):
        self.assertIsNone(summary({})["ht_awdl_40mhz"])

    def test_iphone14_mif_149(self):
        result = summary({"station_mif_age_ms": 12, "current_channel": 149, "station_mif": {
            "frequency_mhz": 5745, "awdl_ht": [0, 0, 111, 0, 31, 255, 255, 0, 0],
            "vht_ie": [50, 0, 128, 3, 250, 255, 0, 0, 250, 255, 0, 0],
        }})
        self.assertEqual(result["registro"], "faltan ht_ie, rates, wmm_ie")
        self.assertEqual(result["vht_rx_mcs_max_por_nss"], [9, 9] + [None] * 6)
        self.assertEqual(result["vht_tx_mcs_max_por_nss"], [9, 9] + [None] * 6)

    def test_complete_snapshot_and_expiry(self):
        peer = {"station_mif_age_ms": 100, "current_channel": 149, "station_mif": {
            "frequency_mhz": 5745, "ht_ie": [0, 0, 0, 255] + [0] * 22,
            "rates": [12, 24, 48], "wmm_ie": [0, 80, 242, 2, 0, 1, 0],
        }}
        self.assertEqual(summary(peer)["registro"], "IE válidos para simulación")
        peer["station_mif_age_ms"] = 2000
        self.assertEqual(summary(peer)["registro"], "sin MIF reciente")
        peer["station_mif_age_ms"] = 0
        peer["station_mif"]["rates"] = [2]
        self.assertEqual(summary(peer)["registro"], "IE incompatibles")
