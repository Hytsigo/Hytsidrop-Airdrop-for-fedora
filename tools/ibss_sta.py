#!/usr/bin/env python3
"""Build an experimental mac80211 IBSS registration from captured raw IEs."""

import argparse
import os
from pathlib import Path
import re
import struct


DEBUGFS = Path("/sys/kernel/debug/ieee80211")
WMM_OUI_TYPE = bytes.fromhex("0050f202")
OFDM_RATES = frozenset((12, 18, 24, 36, 48, 72, 96, 108))
DSSS_RATES = frozenset((2, 4, 11, 22))


def parse_mac(text: str) -> bytes:
    if not re.fullmatch(r"[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}", text):
        raise ValueError("MAC must have six colon-separated octets")
    mac = bytes.fromhex(text.replace(":", ""))
    if not any(mac) or mac[0] & 1:
        raise ValueError("MAC must be nonzero unicast")
    return mac


def parse_ies(text: str, band_2ghz: bool) -> tuple[bytes, bytes, bytes]:
    if len(text) > 4608 or not re.fullmatch(r"(?:[0-9a-fA-F]{2})+", text):
        raise ValueError("IEs must be 1–2304 complete octets in contiguous hex")
    data = bytes.fromhex(text)
    found: dict[int, bytes] = {}
    offset = 0
    while offset < len(data):
        if len(data) - offset < 2:
            raise ValueError("truncated IE header")
        eid, length = data[offset:offset + 2]
        offset += 2
        if len(data) - offset < length:
            raise ValueError("truncated IE payload")
        payload = data[offset:offset + length]
        offset += length
        if eid not in (1, 45, 50) and not (
            eid == 221 and payload.startswith(WMM_OUI_TYPE)
        ):
            continue
        if eid in found:
            raise ValueError(f"duplicate relevant IE (ID {eid})")
        found[eid] = payload

    ht = found.get(45, b"")
    if len(ht) != 26 or not any(ht[3:7]):
        raise ValueError("need a 26-byte HT Capabilities IE advertising RX MCS 0–31")
    supported = found.get(1, b"")
    rates = supported + found.get(50, b"")
    if not (1 <= len(supported) <= 8 and len(rates) <= 12) or found.get(50) == b"":
        raise ValueError("invalid Supported/Extended Supported Rates lengths")
    allowed = OFDM_RATES | DSSS_RATES if band_2ghz else OFDM_RATES
    masked_rates = {rate & 0x7f for rate in rates}
    if len(masked_rates) != len(rates) or not masked_rates <= allowed:
        raise ValueError("rates must be distinct legacy rates of the specified band")
    wmm = found.get(221, b"")
    if not ((len(wmm) == 7 and wmm[4:6] == b"\x00\x01") or
            (len(wmm) == 24 and wmm[4:6] == b"\x01\x01")):
        raise ValueError("need a complete WMM Information or Parameter IE, version 1")
    if len(wmm) == 24:
        ac_records = wmm[8::4]
        if any(not (record & 0x0f) for record in ac_records) or len({
            (record >> 5) & 3 for record in ac_records
        }) != 4:
            raise ValueError("WMM Parameter IE must contain four distinct AC records with AIFSN")
    return ht, rates, wmm


def build_request(phy: str, interface: str, cell_bssid: str, peer: str,
                  frequency: int, ies_hex: str) -> tuple[Path, bytes]:
    if not re.fullmatch(r"phy[0-9]{1,10}", phy):
        raise ValueError("expected a phy name such as phy0")
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,14}", interface):
        raise ValueError("invalid interface name")
    cell, remote = parse_mac(cell_bssid), parse_mac(peer)
    if cell == remote:
        raise ValueError("peer and IBSS cell BSSID must be distinct")
    band_2ghz = 2412 <= frequency <= 2472 and (frequency - 2412) % 5 == 0
    if not (band_2ghz or (5005 <= frequency <= 5895 and frequency % 5 == 0)):
        raise ValueError("expected a 2.4/5 GHz primary HT channel frequency in MHz")
    ht, rates, wmm = parse_ies(ies_hex, band_2ghz)
    payload = struct.pack("!B6s6sH26sBB", 1, cell, remote, frequency, ht,
                          len(rates), len(wmm)) + rates + wmm
    return DEBUGFS / phy / f"netdev:{interface}" / "ibss_sta_register", payload


def register(path: Path, payload: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if os.write(fd, payload) != len(payload):
            raise OSError("short debugfs write; check station state before retrying")
    finally:
        os.close(fd)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--phy", required=True)
    parser.add_argument("--interface", required=True)
    parser.add_argument("--cell-bssid", required=True, help="local fixed IBSS BSSID")
    parser.add_argument("--peer", required=True, help="transmitter MAC from the capture")
    parser.add_argument("--frequency", required=True, type=int, help="primary MHz")
    parser.add_argument("--ies-hex", required=True, help="captured IE list, including ID/length")
    parser.add_argument("--apply", action="store_true", help="perform the debugfs write")
    options = parser.parse_args(argv)
    try:
        path, payload = build_request(options.phy, options.interface, options.cell_bssid,
                                      options.peer, options.frequency, options.ies_hex)
        if options.apply:
            register(path, payload)
            print(f"Kernel accepted station {options.peer} on {options.interface}")
        else:
            print(f"Dry-run only: {path}\nv1 request: {payload.hex()}")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"ibss_sta: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
