"""Tramas numeradas solo entre las radios del PC dentro de ensayo_vht80.sh."""
import collections
import concurrent.futures
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import observar_awdl_wlo1 as obs

MON = "hytvhtobs"
COUNT = 128
ROUNDS = 4


def header(width):
    # TX_FLAGS=0, DATA_RETRIES=0, then HT MCS7 or aligned VHT 1SS MCS7 LGI.
    if width == 40:
        return bytes.fromhex("00000e00 00800a00 0000 00 070107")
    if width == 80:
        return bytes.fromhex("00001800 00802200 0000 0000 4400 00 04 71000000 00000000")
    raise ValueError(width)


def rate_matches(width, radio):
    if radio["frecuencia_mhz"] != 5745 or radio["width_mhz"] != width:
        return False
    if width == 40:
        return radio["ht_mcs"] is not None and radio["vht_mcs"] is None
    return width == 80 and radio["vht_mcs"] is not None and radio["vht_nss"] == 1


def probe(width):
    if not Path("/sys/module/rtw88_usb/parameters/awdl_vht80").read_text().strip() == "Y":
        raise RuntimeError("Falta el módulo experimental")
    ctx = obs.verificar_preflight(obs.leer_mac("wlo1"), MON, ancho_usb=width)
    dst, src = ctx["peer"], ctx["local"]
    marker = bytes.fromhex("aaaa0300000088b5") + os.urandom(16)
    frames = {}
    for i in range(COUNT * ROUNDS):
        mac = b"\x88\0\0\0" + dst + src + obs.BSSID + struct.pack("<HH", i << 4, 0x83)
        body = marker + struct.pack("<H", i) + bytes([i % 251]) * 1420
        part = dst + src + struct.pack("!H", len(body)) + body
        frames[i] = mac + part + bytes(-len(part) % 4) + part

    def collect(stream):
        seen = {}
        rates = collections.Counter()
        for stamp, packet, _ in obs.records(stream, nanoseconds=True):
            parsed = obs.parse_radiotap(packet)
            if not parsed:
                continue
            radio, n = parsed
            data = packet[n:]
            if (radio["flags"] or 0) & 64 or data[40:64] != marker or len(data) < 66:
                continue
            i = struct.unpack_from("<H", data, 64)[0]
            if (i not in frames or data[26:len(frames[i])] != frames[i][26:] or i in seen
                    or not rate_matches(width, radio)):
                continue
            seen[i] = stamp
            rate = (radio["width_mhz"], radio["ht_mcs"], radio["vht_mcs"], radio["vht_nss"])
            rates[str(rate)] += 1
        return seen, rates

    filt = f"wlan addr1 {obs.formatear_mac(dst)} and wlan addr2 {obs.formatear_mac(src)} and wlan[0] = 0x88"
    accepted = 0
    with obs._senal_terminacion(), obs.monitor_temporal(ctx), concurrent.futures.ThreadPoolExecutor(1) as pool:
        with subprocess.Popen(["timeout", "-s", "INT", "-k", "1", "7", "tcpdump", "-i", MON,
                               "-U", "-s", "4096", "-w", "-", filt],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as cap:
            if not any(b"listening on" in line for line in cap.stderr):
                raise RuntimeError("Sin captura local")
            result = pool.submit(collect, cap.stdout)
            with socket.socket(socket.AF_PACKET, socket.SOCK_RAW) as tx:
                tx.bind(("mon0", 0))
                tx.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 32768)
                tx.setblocking(False)
                deadline = time.monotonic() + 5
                for batch in range(ROUNDS):
                    obs.verificar_monitor(MON, ctx)
                    if (obs.leer_mac("wlo1") != dst or obs.leer_mac("mon0") != src
                            or obs.leer_mac("awdlibss0") != src or cap.poll() is not None):
                        raise RuntimeError("Cambió la sesión")
                    for i in range(batch * COUNT, (batch + 1) * COUNT):
                        frame = header(width) + frames[i]
                        while time.monotonic() < deadline:
                            try:
                                if tx.send(frame) != len(frame):
                                    raise RuntimeError("Envío incompleto")
                                accepted += 1
                                break
                            except BlockingIOError:
                                time.sleep(.0002)
                        else:
                            break
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(0.07)
            seen, rates = result.result(timeout=9)
            drops = [line.strip().decode() for line in cap.stderr if b"dropped by kernel" in line]
            if cap.wait() != 124 or not drops:
                raise RuntimeError("Captura incompleta")
    measured = []
    for start in range(0, len(frames), COUNT):
        times = [seen[i] for i in range(start, start + COUNT) if i in seen]
        if len(times) == COUNT and max(times) > min(times):
            measured.append(round((COUNT - 1) * 2840 * 1000 / (max(times) - min(times)), 3))
    print(json.dumps(dict(width=width, accepted=accepted, unique=len(seen), drops=drops,
                          rates=rates, full_bursts_MBps=measured)), flush=True)
    if len(seen) != len(frames) or len(measured) != ROUNDS or drops != ["0 packets dropped by kernel"]:
        raise SystemExit("Recepción independiente incompleta")


if __name__ == "__main__":
    probe(int(sys.argv[1]))
