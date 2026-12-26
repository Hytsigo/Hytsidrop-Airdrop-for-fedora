import io
import struct
import unittest

from tools.medir_aire import AWDL, BSSID, classify, records

USB = b"\x01" * 6
PEER = b"\x02" * 6


class TestAirMonitor(unittest.TestCase):
    def test_awdl_tcp_ack(self):
        radiotap = struct.pack("<BBHIB", 0, 0, 9, 4, 12)
        wlan = b"\x08\x00\x00\x00" + PEER + USB + BSSID + b"\x00\x00"
        ip = b"\x60\x00\x00\x00\x00\x14\x06\x40" + bytes(32)
        tcp = struct.pack("!HH", 8771, 1234) + bytes(8) + b"\x50\x10" + bytes(6)
        packet = radiotap + wlan + AWDL + bytes(4) + b"\x86\xdd" + ip + tcp
        key, airtime = classify(packet, USB, len(packet))
        self.assertEqual(key, ("usb_tx", "tcp_ack", "legacy_6", False))
        self.assertEqual(airtime, 164)
        self.assertIsNone(classify(packet, PEER[::-1] + b"x", len(packet)))

    def test_block_ack_receiver(self):
        radiotap = struct.pack("<BBHIB", 0, 0, 9, 4, 24)
        wlan = b"\x94\x00\x00\x00" + USB + PEER + bytes(12)
        self.assertEqual(
            classify(radiotap + wlan, USB, len(radiotap + wlan)),
            (("usb_rx", "block_ack", "legacy_12", False), 0),
        )

    def test_stream_preserves_wire_length(self):
        header = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 256, 127)
        data = header + struct.pack("<IIII", 42, 0, 3, 123) + b"abc"
        self.assertEqual(list(records(io.BytesIO(data))), [(42, b"abc", 123)])

    def test_sender_data_with_dynamic_receiver_port(self):
        radiotap = struct.pack("<BBHIB", 0, 0, 9, 4, 48)
        wlan = b"\x08\x00\x00\x00" + PEER + USB + BSSID + b"\x00\x00"
        ip = b"\x60\x00\x00\x00\x04\x14\x06\x40" + bytes(32)
        tcp = struct.pack("!HH", 50000, 9123) + bytes(8) + b"\x50\x18" + bytes(6)
        packet = radiotap + wlan + AWDL + bytes(4) + b"\x86\xdd" + ip + tcp
        key, _ = classify(packet, USB, len(packet) + 1024)
        self.assertEqual(key, ("usb_tx", "sender_data", "legacy_24", False))

    def test_ht40_mcs7_long_guard(self):
        from tools.medir_aire import radio_header
        packet = struct.pack("<BBHIBBB", 0, 0, 11, 1 << 19, 7, 1, 7)
        self.assertEqual(radio_header(packet)[2], "ht_mcs_7_40_lgi")

    def test_upload_rates_only_count_usb_sender(self):
        import json
        from tools.resumir_aire import summarize
        sample = {"unix_s": 2, "ack_ofdm_airtime_us": 0, "counts": [
            ["usb_tx", "sender_data", "legacy_54", False, 10],
            ["usb_tx", "awdl_amsdu_2", "ht_mcs_7_40_lgi", False, 9],
            ["usb_rx", "awdl_amsdu_3", "ht_mcs_7_40_lgi", False, 4],
            ["usb_rx", "sender_data", "legacy_54", False, 7],
            ["usb_tx", "sender_data", "ht_mcs_7_40_lgi", False, 12],
            ["usb_tx", "tcp_ack", "legacy_24", False, 3],
        ]}
        result = summarize([json.dumps(sample)], 1.1, 3.5)
        self.assertEqual(result["usb_tx_aggregates"], {"awdl_amsdu_2": 9})
        self.assertEqual(result["usb_upload_by_rate"],
                         {"legacy_54": 10, "ht_mcs_7_40_lgi": 12})

    def test_count_subframes(self):
        from tools.medir_aire import aggregate_kind
        entry = bytes(12) + struct.pack("!H", 16) + AWDL + bytes(6)
        for n in (2, 3, 4, 5):
            body = (entry + bytes(2)) * (n - 1) + entry
            self.assertEqual(aggregate_kind(body), f"awdl_amsdu_{n}")
            self.assertEqual(aggregate_kind(body[:-1]), "awdl_amsdu")

    def test_tx_block_ack_needs_same_peer_tid_group_and_two_sequences(self):
        from tools.medir_aire import TxBlockAck
        def data(seq, ref):
            return (struct.pack("<BBHIII", 0, 0, 16, 1 << 20, ref, 0)
                    + bytes.fromhex("88000000") + PEER + USB + BSSID
                    + struct.pack("<HH", seq << 4, 3))
        def ba(mask, tid=3, peer=PEER):
            return (struct.pack("<BBHI", 0, 0, 8, 0) + bytes.fromhex("94000000")
                    + USB + peer + struct.pack("<HHQ", tid << 12 | 4, 4095 << 4, mask))
        for ref, ack, sec, expected in [
            (5, ba(3), 1, "tx_ampdu_ba_match"), (5, ba(1), 1, None),
            (6, ba(3), 1, None), (5, ba(3, 2), 1, None),
            (5, ba(3, peer=bytes(6)), 1, None), (5, ba(3), 4, None),
        ]:
            tracker = TxBlockAck()
            self.assertIsNone(tracker.observe(data(4095, 5), USB, 1))
            self.assertIsNone(tracker.observe(data(4095, 5), USB, 1))
            event = tracker.observe(data(0, ref), USB, 1)
            self.assertEqual(event, "tx_ampdu_multi" if ref == 5 else None)
            self.assertEqual(tracker.observe(ack, USB, sec), expected)
            self.assertIsNone(tracker.observe(ack, USB, sec))
