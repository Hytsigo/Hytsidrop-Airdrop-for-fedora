"""Inspect a filtered radiotap stream without retaining frames, addresses or SSIDs."""
import collections
import json
import sys
from pathlib import Path

if __package__:
    from .medir_aire import BSSID, radio_header, records
    from .ibss_sta import parse_ies, parse_mac
else:
    from medir_aire import BSSID, radio_header, records
    from ibss_sta import parse_ies, parse_mac


def classify(packet, wire, peer, local):
    freqs = []
    rt = radio_header(packet, frequencies=freqs)
    if not rt or freqs != [5745] or rt[1] & 0x40:
        return None
    offset, flags = rt[:2]
    frame = packet[offset:]
    if len(frame) < 24 or frame[10:16] != peer:
        return None
    fc = int.from_bytes(frame[:2], "little")
    if fc & 0xc7ff == 0x88 and len(frame) >= 26:
        if frame[4:10] == local and frame[16:22] == BSSID:
            return "qos_unicast_awdl"
        return None
    if len(packet) != wire or fc & 0x47ff != frame[0] or frame[22] & 15:
        return None
    if flags & 16:
        frame = frame[:-4]
    if frame[0] == 0xd0 and frame[16:22] == BSSID:
        if frame[4:10] == local and len(frame) >= 33 and frame[24:26] == b'\x03\x00':
            return "addba_request"
        if frame[24:30] == bytes.fromhex('7f0017f20810'):
            return "accion_awdl"
        return None
    start = {0x40: 24, 0x50: 36, 0x80: 36}.get(frame[0])
    if start is None:
        return None
    try:
        parse_ies(frame[start:].hex(), False)
    except ValueError:
        return "anuncio_ie_incompleto"
    return "anuncio_ie_completo"


if __name__ == "__main__":
    peer = parse_mac(sys.argv[1])
    local = parse_mac(Path("/sys/class/net/mon0/address").read_text().strip())
    counts = collections.Counter()
    for _, packet, wire in records(sys.stdin.buffer):
        if event := classify(packet, wire, peer, local):
            counts[event] += 1
    print(json.dumps(counts))
