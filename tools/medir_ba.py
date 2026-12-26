"""Read an independent radiotap pcap from stdin; report TX BA for one pair."""

import argparse
from collections import Counter
import json
import re
import struct
import sys

from medir_aire import BSSID, radio_header, records


class TxBa:
    VENTANA_QOS_BA_NS = 20_000_000

    def __init__(self, local, peer, tid=3):
        self.local, self.peer, self.tid = local, peer, tid
        self.pending = None
        self.active = False
        self.group = None
        self.qos_observados = {}
        self.counts = Counter()

    def _confirmados(self, stamp, ssn, bitmap):
        base = ssn >> 4
        confirmados = 0
        for seq, visto in self.qos_observados.items():
            if not 0 <= stamp - visto <= self.VENTANA_QOS_BA_NS:
                continue
            offset = (seq - base) & 4095
            if offset < 64 and (bitmap >> offset) & 1:
                confirmados += 1
        return confirmados

    def observe(self, stamp, packet, wire_length):
        refs, frequencies = [], []
        radio = radio_header(packet, refs, frequencies)
        if not radio or radio[1] & 0x40 or (frequencies and frequencies[0] != 5745):
            return
        frame = packet[radio[0]:]
        if radio[1] & 0x10 and len(packet) == wire_length:
            frame = frame[:-4]
        if len(frame) < 16:
            return
        fc = int.from_bytes(frame[:2], "little")
        addresses = (frame[4:10], frame[10:16])
        tx = addresses == (self.peer, self.local)
        rx = addresses == (self.local, self.peer)
        if not (tx or rx):
            return
        if fc & 0x47ff == 0xd0 and len(frame) >= 26 and frame[16:22] == BSSID:
            if frame[22] & 15 or frame[24] != 3:  # fragments / non-BA actions
                return
            self.action(stamp, tx, frame[25:])
        elif (tx and fc & 0x47ff == 0x88 and len(frame) >= 26
              and frame[16:22] == BSSID and frame[24] & 15 == self.tid):
            sc = int.from_bytes(frame[22:24], "little")
            if sc & 15:
                return
            self.counts["tx_qos"] += 1
            self.qos_observados[sc >> 4] = stamp
            if not refs:
                self.group = None
                return
            if (not self.group or self.group[0] != refs[0]
                    or not 0 <= stamp - self.group[1] <= 20_000_000):
                self.group = (refs[0], stamp, set())
            seqs = self.group[2]
            if len(seqs) < 64:
                before = len(seqs)
                seqs.add(sc >> 4)
                if before == 1 and len(seqs) == 2:
                    self.counts["tx_ampdu_multi"] += 1
        elif rx and fc & 0xff == 0x94 and len(frame) == 28:
            control, ssn, bitmap = struct.unpack_from("<HHQ", frame, 16)
            if control & 0xffe != 4 or control >> 12 != self.tid or ssn & 15:
                return
            self.counts["rx_compressed_ba"] += 1
            if self._confirmados(stamp, ssn, bitmap) >= 2:
                self.counts["rx_compressed_ba_qos_match"] += 1
            if self.group and 0 <= stamp - self.group[1] <= 20_000_000:
                offsets = [(seq - (ssn >> 4)) & 4095 for seq in self.group[2]]
                if sum(i < 64 and (bitmap >> i) & 1 for i in offsets) >= 2:
                    self.counts["tx_ampdu_ba_match"] += 1
                    if self.active:
                        self.counts["tx_ampdu_ba_after_addba"] += 1
            self.group = None

    def action(self, stamp, tx, body):
        if body[0] == 0 and tx and len(body) >= 8:
            token, params = struct.unpack_from("<BH", body, 1)
            if params >> 2 & 15 == self.tid and params & 2:
                self.pending = (token, stamp)
                self.group = None
                self.active = False
                self.counts["tx_addba_request"] += 1
        elif body[0] == 1 and not tx and len(body) >= 8:
            token, status, params = struct.unpack_from("<BHH", body, 1)
            if params >> 2 & 15 != self.tid:
                return
            if (not self.pending or token != self.pending[0]
                    or not 0 <= stamp - self.pending[1] <= 1_000_000_000):
                self.counts["rx_addba_unmatched"] += 1
                return
            self.pending = None
            self.active = status == 0 and bool(params & 2) and bool(params >> 6)
            key = "rx_addba_success" if self.active else "rx_addba_rejected_or_invalid"
            self.counts[key] += 1
        elif body[0] == 2 and len(body) >= 5:
            params = struct.unpack_from("<H", body, 1)[0]
            if params >> 12 == self.tid and bool(params & (1 << 11)) == tx:
                self.pending = self.group = None
                self.active = False
                self.counts["tx_delba" if tx else "rx_delba"] += 1


def mac(value):
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", value):
        raise argparse.ArgumentTypeError("Se esperaba MAC unicast XX:XX:XX:XX:XX:XX")
    result = bytes.fromhex(value.replace(":", ""))
    if not any(result) or result[0] & 1:
        raise argparse.ArgumentTypeError("Se esperaba MAC unicast no nula")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", required=True, type=mac)
    parser.add_argument("--peer", required=True, type=mac)
    args = parser.parse_args()
    if args.local == args.peer:
        parser.error("Las dos MAC deben ser distintas")
    tracker = TxBa(args.local, args.peer)
    count = 0
    try:
        for stamp, packet, wire_length in records(sys.stdin.buffer, nanoseconds=True):
            tracker.observe(stamp, packet, wire_length)
            count += 1
    except ValueError as exc:
        parser.exit(2, f"Captura inválida: {exc}\n")
    print(json.dumps({"tid": tracker.tid, "pcap_records": count, "counts": tracker.counts}))


if __name__ == "__main__":
    main()
