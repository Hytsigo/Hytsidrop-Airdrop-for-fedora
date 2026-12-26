"""Validación offline de la sonda VHT80, sin abrir interfaces."""
import unittest
from probar_vht80 import header, rate_matches
from observar_awdl_wlo1 import parse_radiotap


class Vht80Tests(unittest.TestCase):
    def test_injection_fields(self):
        for width in (40, 80):
            encoded = header(width)
            radio, length = parse_radiotap(encoded + bytes(64))
            self.assertEqual(length, len(encoded))
            self.assertEqual(radio["width_mhz"], width)
            self.assertFalse(radio["short_gi"])
            self.assertEqual(radio["vht_mcs" if width == 80 else "ht_mcs"], 7)
            if width == 80:
                self.assertEqual(radio["vht_nss"], 1)
            radio["frecuencia_mhz"] = 5745
            self.assertTrue(rate_matches(width, radio))
            self.assertFalse(rate_matches(120 - width, radio))
            self.assertFalse(rate_matches(width, dict(radio, frecuencia_mhz=5220)))
            if width == 80:
                self.assertFalse(rate_matches(width, dict(radio, vht_nss=2)))

    def test_invalid_width(self):
        with self.assertRaises(ValueError):
            header(20)
