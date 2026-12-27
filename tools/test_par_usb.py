import os
import unittest
from unittest.mock import patch

import par_usb as usb


class StartupTest(unittest.TestCase):
    identity = {"phy": "/sys/example/phy9", "links": {"mon0": {"mac": "02:00:00:00:00:01"}}}
    known = "02:00:00:00:00:02"
    new = "02:00:00:00:00:03"
    pin = "a" * 64

    def setUp(self):
        self.rows = [{"mac": self.new, "last_seen_ms_ago": 5}]
        def mock(target, name, **kwargs):
            p = patch.object(target, name, **kwargs)
            self.addCleanup(p.stop)
            return p.start()
        mock(usb.ba, "peer_rows", return_value=self.rows)
        mock(usb.time, "monotonic", return_value=10)
        mock(usb, "present", return_value=False)
        self.binding = mock(usb, "BINDING")
        self.binding.read_text.return_value = ""
        self.verify = mock(usb.ba, "revalidate", side_effect=ConnectionRefusedError())
        self.register = mock(usb, "register", return_value=False)

    def choose(self, cooldown=0):
        return usb.select_peer(self.pin, self.identity, self.known, cooldown)

    def test_new_address_before_mif_uses_original_pin(self):
        self.register.return_value = True
        selection, _ = self.choose()
        self.register.assert_called_once_with(selection, wake=True)
        self.assertEqual(selection["pin"], self.pin)
        self.assertEqual(selection["address"], "fe80::ff:fe00:3")
        self.verify.assert_not_called()

    def test_failed_capture_cannot_register_or_repeat_beacon(self):
        self.register.side_effect = OSError()
        selection, deadline = self.choose()
        self.assertIsNone(selection)
        self.assertEqual(deadline, 130)
        self.assertIsNone(self.choose(deadline)[0])
        self.register.assert_called_once()

    def test_wrong_binding_or_old_evidence(self):
        self.binding.read_text.return_value = f"phy9/awdlibss0/{self.known}/3/00:25:00:ff:94:73"
        self.assertIsNone(self.choose()[0])
        self.binding.read_text.return_value = ""
        self.rows[0]["last_seen_ms_ago"] = 2000
        self.assertIsNone(self.choose()[0])
        self.register.assert_not_called()

    def test_ambiguous_peers_do_not_trigger_blind_wake(self):
        self.rows.append({"mac": "02:00:00:00:00:04", "last_seen_ms_ago": 10})
        self.assertIsNone(self.choose()[0])
        self.register.assert_not_called()
        self.rows[1]["mac"] = self.known
        self.choose()
        self.assertEqual(self.register.call_args.args[0]["mac"], self.known)


class CaptureTest(unittest.TestCase):
    def test_wait_for_filter(self):
        for message, expected in [(b"tcpdump: listening on mon0, link-type IEEE802_11_RADIO", True),
                                  (b"tcpdump: permission denied", False)]:
            r, w = os.pipe()
            os.write(w, message)
            os.close(w)
            with os.fdopen(r, "rb") as stream:
                self.assertEqual(usb.capture_ready(stream), expected)
