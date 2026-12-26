"""Summarize radiotap pcap from stdin without retaining frames or addresses."""

import collections
import json
import struct
import sys

AWDL = bytes.fromhex("aaaa030017f208000304")
BSSID = bytes.fromhex("002500ff9473")


def radio_header(packet, references=None, frequencies=None):
    if len(packet) < 8 or packet[0]:
        return None
    length, present = struct.unpack_from("<HI", packet, 2)
    offset = 8
    word = present
    while word & (1 << 31):
        if offset + 4 > min(length, len(packet)):
            return None
        word = struct.unpack_from("<I", packet, offset)[0]
        offset += 4
    if not offset <= length <= len(packet):
        return None
    rate, flags = None, 0
    ampdu = False
    layouts = (
        [(8, 8), (1, 1), (1, 1), (2, 4), (2, 2), (1, 1), (1, 1)]
        + [(2, 2)] * 3
        + [(1, 1)] * 4
        + [(2, 2)] * 2
        + [(1, 1)] * 2
        + [(4, 8)]
    )
    for bit, (alignment, size) in enumerate(layouts + [(1, 3), (4, 8), (2, 12)]):
        if not present & (1 << bit):
            continue
        offset = (offset + alignment - 1) // alignment * alignment
        if offset + size > length:
            break
        if bit == 1:
            flags = packet[offset]
        elif bit == 2:
            rate = f"legacy_{packet[offset] / 2:g}"
        elif bit == 3 and frequencies is not None:
            frequencies.append(struct.unpack_from("<H", packet, offset)[0])
        elif bit == 19 and packet[offset] & 2:
            rate = f"ht_mcs_{packet[offset + 2]}"
            if packet[offset] & 1:
                rate += "_40" if packet[offset + 1] & 3 == 1 else "_20"
            if packet[offset] & 4:
                rate += "_sgi" if packet[offset + 1] & 4 else "_lgi"
        elif bit == 20:
            ampdu = True
            if references is not None:
                references.append(struct.unpack_from("<I", packet, offset)[0])
        elif bit == 21 and packet[offset + 4] & 15:
            rate = f"vht_mcs_{packet[offset + 4] >> 4}_nss_{packet[offset + 4] & 15}"
        offset += size
    return length, flags, rate or "unknown", ampdu


def tcp_kind(body, outgoing):
    if not body.startswith(AWDL) or len(body) < 16:
        return None
    ip = body[16:]
    ethertype = body[14:16]
    if ethertype == b"\x86\xdd" and len(ip) >= 40 and ip[6] == 6:
        offset, length = 40, int.from_bytes(ip[4:6], "big")
    elif ethertype == b"\x08\x00" and len(ip) >= 20 and ip[9] == 6:
        if int.from_bytes(ip[6:8], "big") & 0x3FFF:
            return None
        offset = (ip[0] & 15) * 4
        length = int.from_bytes(ip[2:4], "big") - offset
        if offset < 20:
            return None
    else:
        return None
    tcp = ip[offset:]
    port_offset = 0 if outgoing else 2
    if len(tcp) < 20:
        return None
    header = (tcp[12] >> 4) * 4
    if not 20 <= header <= length or len(tcp) < header:
        return None
    if length > header:
        if int.from_bytes(tcp[port_offset : port_offset + 2], "big") != 8771:
            return "sender_data"
        return "tcp_data"
    if int.from_bytes(tcp[port_offset : port_offset + 2], "big") != 8771:
        return None
    return "tcp_ack" if tcp[13] & 0x3F == 0x10 else "tcp_control"


def aggregate_kind(body):
    count = 0
    while len(body) >= 14:
        length = int.from_bytes(body[12:14], "big")
        end = 14 + length
        if length < 16 or end > len(body) or not body[14:end].startswith(AWDL):
            break
        count += 1
        if end == len(body) and 2 <= count <= 5:
            return f"awdl_amsdu_{count}"
        body = body[(end + 3) & ~3:]
    return "awdl_amsdu"


def classify(packet, address, wire_length):
    decoded = radio_header(packet)
    if decoded is None:
        return None
    offset, flags, rate, ampdu = decoded
    frame = packet[offset:]
    if len(frame) < 10 or flags & 0x40:
        return None
    fc = int.from_bytes(frame[:2], "little")
    outgoing = len(frame) >= 16 and frame[10:16] == address
    incoming = frame[4:10] == address
    kind = None
    frame_type = fc & 0xFC
    if frame_type in (0x84, 0x94, 0xD4) and (incoming or outgoing):
        kind = {0x84: "block_ack_request", 0x94: "block_ack", 0xD4: "link_ack"}[
            frame_type
        ]
        # An ordinary ACK carries only a receiver address.
        if frame_type == 0xD4:
            if not incoming:
                return None
            outgoing = False
    elif (
        fc & 0x470C == 8
        and len(frame) >= 24
        and frame[16:22] == BSSID
        and (incoming or outgoing)
    ):
        qos = bool(fc & 0x80)
        header = 24 + (2 if qos else 0) + (4 if qos and fc & 0x8000 else 0)
        padding = (-header) % 4 if flags & 0x20 else 0
        header += padding
        if qos and len(frame) >= 26 and frame[24] & 0x80:
            end = len(frame) - (4 if flags & 0x10 else 0)
            kind = aggregate_kind(frame[header:end]) if outgoing and len(packet) == wire_length else "awdl_amsdu"
        else:
            kind = tcp_kind(frame[header:], outgoing) or "awdl_other"
    if kind:
        airtime = 0
        if outgoing and kind == "tcp_ack" and not ampdu and rate.startswith("legacy_"):
            mbps = float(rate.removeprefix("legacy_"))
            if mbps in (6, 9, 12, 18, 24, 36, 48, 54):
                mpdu_bytes = wire_length - offset + (0 if flags & 0x10 else 4)
                mpdu_bytes -= padding
                bits_per_symbol = int(mbps * 4)
                airtime = 20 + 4 * (
                    (22 + 8 * mpdu_bytes + bits_per_symbol - 1) // bits_per_symbol
                )
        return ("usb_tx" if outgoing else "usb_rx", kind, rate, ampdu), airtime
    return None


def records(stream, *, nanoseconds=False):
    header = stream.read(24)
    formats = {
        b"\xd4\xc3\xb2\xa1": "<",
        b"\xa1\xb2\xc3\xd4": ">",
        b"\x4d\x3c\xb2\xa1": "<",
        b"\xa1\xb2\x3c\x4d": ">",
    }
    endian = formats.get(header[:4])
    if (
        not endian
        or len(header) != 24
        or struct.unpack_from(endian + "I", header, 20)[0] & 0xFFFF != 127
    ):
        raise ValueError("Se esperaba pcap con IEEE802_11_RADIO")
    scale = 1000 if header[:4] in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4") else 1
    while record := stream.read(16):
        if len(record) != 16:
            raise ValueError("Cabecera de registro pcap incompleta")
        sec, fraction, captured, wire_length = struct.unpack(endian + "IIII", record)
        if captured > min(65536, wire_length):
            raise ValueError("Longitud pcap fuera del límite")
        frame = stream.read(captured)
        if len(frame) != captured:
            raise ValueError("Registro pcap incompleto")
        yield (sec * 10**9 + fraction * scale if nanoseconds else sec), frame, wire_length


def emit(second, counts, airtime):
    if counts:
        print(
            json.dumps(
                {
                    "unix_s": second,
                    "ack_ofdm_airtime_us": airtime,
                    "counts": [list(k) + [v] for k, v in counts.items()],
                }
            ),
            flush=True,
        )


class TxBlockAck:
    """Passive TX evidence only. Retain one bounded group, never frame contents."""

    def __init__(self):
        self.group = None
        self.sequences = set()
        self.second = None

    def observe(self, packet, local, sec):
        refs = []
        parsed = radio_header(packet, refs)
        if not parsed or parsed[1] & 0x40:
            return None
        frame = packet[parsed[0]:]
        if parsed[1] & 0x10:
            frame = frame[:-4]
        if len(frame) < 16:
            return None
        fc = int.from_bytes(frame[:2], "little")
        ra, ta = frame[4:10], frame[10:16]
        if self.second is not None and not 0 <= sec - self.second <= 1:
            self.group = None
        if (fc & 0x47ff == 0x88 and ta == local and len(frame) >= 26
                and frame[16:22] == BSSID and refs and not ra[0] & 1):
            key = (ra, frame[24] & 15, refs[0])
            if key != self.group:
                self.group = key
                self.second = sec
                self.sequences.clear()
            sc = int.from_bytes(frame[22:24], "little")
            if sc & 15 or len(self.sequences) >= 64:
                return None
            previous = len(self.sequences)
            self.sequences.add(sc >> 4)
            if previous == 1 and len(self.sequences) == 2:
                return "tx_ampdu_multi"
        elif (fc & 0x00ff == 0x94 and ra == local and len(frame) == 28
              and self.group is not None):
            control, start, bitmap = struct.unpack_from("<HHQ", frame, 16)
            # Compressed single-TID BA, no extended bitmap or fragments.
            if control & 0xffe != 4 or start & 15 or (ta, control >> 12) != self.group[:2]:
                return None
            offsets = [(seq - (start >> 4)) & 4095 for seq in self.sequences]
            matched = sum(i < 64 and (bitmap >> i) & 1 for i in offsets)
            self.group = None
            if matched >= 2:
                return "tx_ampdu_ba_match"
        return None


def main():
    address = bytes.fromhex(sys.argv[1].replace(":", ""))
    tracker = TxBlockAck()
    second = None
    counts = collections.Counter()
    airtime = 0
    for sec, packet, wire_length in records(sys.stdin.buffer):
        if sec != second:
            emit(second, counts, airtime)
            airtime = 0
            second = sec
            counts.clear()
        if event := tracker.observe(packet, address, sec):
            counts["evidence", event, "unknown", False] += 1
        if classified := classify(packet, address, wire_length):
            key, estimated_us = classified
            counts[key] += 1
            airtime += estimated_us
    emit(second, counts, airtime)


if __name__ == "__main__":
    main()
