import io
import struct
import unittest

from medir_aire import BSSID, records
from medir_ba import TxBa

LOCAL = bytes.fromhex("021122334455")
PEER = bytes.fromhex("0266778899aa")
OTHER = bytes.fromhex("02bbccddeeff")
PARAMS = 64 << 6 | 3 << 2 | 2
RT = struct.pack("<BBHI", 0, 0, 8, 0)
AMPDU = struct.pack("<BBHIIHH", 0, 0, 16, 1 << 20, 17, 0, 0)


def frame(fc, ra, ta):
    return struct.pack("<HH", fc, 0) + ra + ta


def request(ra=PEER, ta=LOCAL):
    return RT + frame(0xd0, ra, ta) + BSSID + b"\0\0" + struct.pack("<BBBHHH", 3, 0, 9, PARAMS, 0, 0)


def response(token=9, params=PARAMS, status=0):
    return RT + frame(0xd0, LOCAL, PEER) + BSSID + b"\0\0" + struct.pack("<BBBHHH", 3, 1, token, status, params, 0)


def qos(seq, ra=PEER, tid=3, radiotap=AMPDU, ta=LOCAL):
    return radiotap + frame(0x88, ra, ta) + BSSID + struct.pack("<HH", seq << 4, tid)


def ack(tid=3, bitmap=3, ra=LOCAL, ta=PEER):
    return RT + frame(0x94, ra, ta) + struct.pack("<HHQ", tid << 12 | 4, 4095 << 4, bitmap)


class TestTxBa(unittest.TestCase):
    def setUp(self):
        self.tracker = TxBa(LOCAL, PEER)

    def see(self, *packets):
        for index, packet in enumerate(packets):
            self.tracker.observe(1000 + index * 1_000_000, packet, len(packet))
        return self.tracker.counts

    def test_forward_dialogue_and_bitmap_wrap(self):
        count = self.see(request(LOCAL, PEER), request(), response(8), response(),
                         qos(4095), qos(0), ack())
        self.assertEqual(count["tx_addba_request"], 1)
        self.assertEqual(count["rx_addba_unmatched"], 1)
        self.assertEqual(count["rx_addba_success"], 1)
        self.assertEqual(count["tx_ampdu_ba_after_addba"], 1)

    def test_wrong_pair_tid_and_duplicate_sequence_not_aggregate(self):
        count = self.see(request(), response(), qos(4095), qos(4095), qos(0, ra=OTHER),
                         qos(0, tid=4), ack(tid=4), ack())
        self.assertEqual(count["tx_qos"], 2)
        self.assertEqual(count["rx_compressed_ba"], 1)
        self.assertEqual(count["tx_ampdu_ba_match"], 0)

    def test_rejected_addba_and_one_bit_do_not_prove_agreement(self):
        count = self.see(request(), response(status=37), qos(4095), qos(0), ack(bitmap=1))
        self.assertEqual(count["rx_addba_rejected_or_invalid"], 1)
        self.assertEqual(count["tx_ampdu_multi"], 1)
        self.assertEqual(count["tx_ampdu_ba_match"], 0)

    def test_data_without_ampdu_metadata_does_not_prove_aggregation(self):
        count = self.see(request(), response(), qos(4095, radiotap=RT), qos(0), ack())
        self.assertEqual(count["rx_addba_success"], 1)
        self.assertEqual(count["tx_ampdu_ba_match"], 0)

    def test_stale_group_does_not_match(self):
        self.see(qos(4095), qos(0))
        packet = ack()
        self.tracker.observe(50_000_000, packet, len(packet))
        self.assertEqual(self.tracker.counts["tx_ampdu_ba_match"], 0)

    def test_qos_ba_match_without_ampdu_status_and_with_wrap(self):
        count = self.see(qos(4095, radiotap=RT), qos(0, radiotap=RT), ack(bitmap=3))
        self.assertEqual(count["rx_compressed_ba"], 1)
        self.assertEqual(count["rx_compressed_ba_qos_match"], 1)
        self.assertEqual(count["tx_ampdu_multi"], 0)
        self.assertEqual(count["tx_ampdu_ba_match"], 0)

    def test_qos_ba_bitmap_needs_two_distinct_observed_sequences(self):
        tracker = TxBa(LOCAL, PEER)
        tracker.observe(1000, qos(4095), 64)
        tracker.observe(1_001_000, qos(0), 64)
        packet = ack(bitmap=1)
        tracker.observe(1_002_000, packet, len(packet))
        self.assertEqual(tracker.counts["rx_compressed_ba_qos_match"], 0)

        tracker = TxBa(LOCAL, PEER)
        tracker.observe(1000, qos(4095), 64)
        tracker.observe(1_001_000, qos(4095), 64)
        packet = ack(bitmap=3)
        tracker.observe(1_002_000, packet, len(packet))
        self.assertEqual(tracker.counts["tx_qos"], 2)
        self.assertEqual(tracker.counts["rx_compressed_ba_qos_match"], 0)

        tracker = TxBa(LOCAL, PEER)
        tracker.observe(1000, qos(4095), 64)
        tracker.observe(1_001_000, qos(1), 64)
        packet = ack(bitmap=3)
        tracker.observe(1_002_000, packet, len(packet))
        self.assertEqual(tracker.counts["rx_compressed_ba_qos_match"], 0)

    def test_qos_ba_match_filters_pair_tid_and_direction(self):
        tracker = TxBa(LOCAL, PEER)
        for index, packet in enumerate((
            qos(4095), qos(0, ra=OTHER), qos(0, tid=4),
            qos(0, ra=LOCAL, ta=PEER),
            ack(tid=4), ack(ra=PEER, ta=LOCAL), ack(bitmap=3),
        )):
            tracker.observe(1000 + index * 1_000_000, packet, len(packet))
        self.assertEqual(tracker.counts["rx_compressed_ba"], 1)
        self.assertEqual(tracker.counts["rx_compressed_ba_qos_match"], 0)
        self.assertEqual(tracker.counts["tx_qos"], 1)

    def test_qos_ba_match_expires_old_sequence(self):
        tracker = TxBa(LOCAL, PEER)
        tracker.observe(0, qos(4095, radiotap=RT), 64)
        tracker.observe(15_000_000, qos(0, radiotap=RT), 64)
        packet = ack(bitmap=3)
        tracker.observe(25_000_000, packet, len(packet))
        self.assertEqual(tracker.counts["rx_compressed_ba_qos_match"], 0)
        tracker.observe(26_000_000, qos(1, radiotap=RT), 64)
        packet = ack(bitmap=7)
        tracker.observe(27_000_000, packet, len(packet))
        self.assertEqual(tracker.counts["rx_compressed_ba_qos_match"], 1)

    def test_pcap_timestamp_precision(self):
        for endian, magic, result in [("<", 0xa1b2c3d4, 1_000_050_000),
                                      (">", 0xa1b2c3d4, 1_000_050_000),
                                      ("<", 0xa1b23c4d, 1_000_000_050)]:
            header = struct.pack(endian + "IHHIIII", magic, 2, 4, 0, 0, 128, 127)
            record = struct.pack(endian + "IIII", 1, 50, len(RT), len(RT)) + RT
            self.assertEqual(list(records(io.BytesIO(header + record), nanoseconds=True)),
                             [(result, RT, len(RT))])


if __name__ == "__main__":
    unittest.main()
