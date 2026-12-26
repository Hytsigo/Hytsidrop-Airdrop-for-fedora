import unittest
from tools.medir_estacion import BSSID, classify

RADIO = bytes.fromhex("00000c000800000071168000")
LOCAL = bytes([2]) * 6
PEER = bytes([4]) * 6


class StationCapture(unittest.TestCase):
    def test_qos_is_scoped_to_pair_and_frequency(self):
        packet = RADIO + b'\x88\0\0\0' + LOCAL + PEER + BSSID + bytes(4)
        self.assertEqual(classify(packet, len(packet), PEER, LOCAL), "qos_unicast_awdl")
        self.assertIsNone(classify(packet, len(packet), LOCAL, PEER))
        self.assertIsNone(classify(packet.replace(b'\x71', b'\x72'), len(packet), PEER, LOCAL))

    def test_supported_rates_alone_are_insufficient(self):
        packet = RADIO + b'\x40\0\0\0' + LOCAL + PEER + BSSID + bytes(2) + bytes([1, 1, 12])
        self.assertEqual(classify(packet, len(packet), PEER, LOCAL), "anuncio_ie_incompleto")
        self.assertIsNone(classify(packet, len(packet)+1, PEER, LOCAL))
