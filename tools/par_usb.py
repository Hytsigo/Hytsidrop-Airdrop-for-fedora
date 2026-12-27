"""Register the pinned AirDrop peer as needed for the lifetime of the USB service."""
import ipaddress
import json
import os
from pathlib import Path
import pwd
import select
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import par_ensayo_ba as ba

BINDING = Path("/sys/module/mac80211/parameters/ibss_tx_ba")
ERRORS = (OSError, ValueError, TypeError, subprocess.SubprocessError)


def candidate(rows, identity, binding):
    local = identity["links"]["mon0"]["mac"]
    phy = Path(identity["phy"]).name
    for row in ba.object_rows(rows)[:12]:
        mac = ba.valid_mac(row.get("mac"), local)
        age = row.get("last_seen_ms_ago")
        if not mac or type(age) is not int or not 0 <= age < 2000:
            continue
        if sum(str(r.get("mac", "")).lower() == mac for r in rows) != 1:
            continue
        if binding and binding != f"{phy}/awdlibss0/{mac}/3/00:25:00:ff:94:73":
            continue
        raw = bytearray.fromhex(mac.replace(":", ""))
        raw[0] ^= 2
        addr = ipaddress.IPv6Address(b"\xfe\x80" + bytes(6) + raw[:3] + b"\xff\xfe" + raw[3:])
        yield mac, str(addr)


def present(mac):
    return subprocess.run(["iw", "dev", "awdlibss0", "station", "get", mac],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=1).returncode == 0


def register(selection, wake=False):
    mac = selection["mac"]
    query = (f"wlan addr2 {mac} and wlan addr3 00:25:00:ff:94:73 and "
             "(wlan[0] = 0xd0 or wlan[0] = 0x88)")
    # Feed only a bounded, peer-specific stream to the same verifier as the trial.
    # Keep the TLS identity in an anonymous pipe; no captured packets on disk.
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, "rb") as record, os.fdopen(write_fd, "w") as out:
        json.dump(selection, out)
        out.close()
        cmd = ["timeout", "-k", "1", "38", "tcpdump", "-n", "-Z", "tcpdump", "-i", "mon0",
               "-y", "IEEE802_11_RADIO", "-U", "-s", "8192", "-w", "-", query]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env={**os.environ, "LC_ALL": "C"}) as cap:
            beacon = None
            try:
                # Popen alone does not mean the filter is attached yet.
                if not capture_ready(cap.stderr):
                    raise OSError("tcpdump no confirmó la captura")
                if wake:
                    user = pwd.getpwuid(int((HERE / "uid").read_text()))
                    if not user.pw_uid:
                        raise ValueError("se requiere usuario local")
                    beacon = subprocess.Popen(
                        [sys.executable, "-I", "-B", str(HERE.parent / "usb-ba-wake.py")],
                        user=user.pw_uid, group=user.pw_gid, extra_groups=[],
                        stdout=subprocess.DEVNULL)
                args = [sys.executable, "-E", "-s", "-B", str(HERE / "awdl_compacto.py"),
                        "--modelo", "14", "--peer", mac, "--minimo-kernel", "--apply",
                        "--vincular", "--require-ht40-mcs7", "--seleccion-ba",
                        f"/proc/self/fd/{record.fileno()}"]
                with subprocess.Popen(args, stdin=cap.stdout, stdout=subprocess.PIPE,
                                      pass_fds=(record.fileno(),)) as worker:
                    try:
                        for _ in range(8):
                            try:
                                result, _ = worker.communicate(timeout=4)
                                break
                            except subprocess.TimeoutExpired:
                                try:
                                    ba.revalidate(selection)
                                except ERRORS:
                                    # A wake-up probe may time out before iOS starts
                                    # listening. Only the worker can authorize the
                                    # write, after its own fresh TLS/MIF checks.
                                    pass
                        else:
                            result, _ = worker.communicate(timeout=13)
                        if worker.returncode:
                            return False
                        report = json.loads(result)
                        if report.get("alta") is not True:
                            print("USB BA: registro pendiente:", report.get("estado"))
                            return False
                        return present(mac)
                    finally:
                        if worker.poll() is None:
                            worker.kill()
            finally:
                cap.terminate()
                if beacon is not None:
                    beacon.terminate()
                    try:
                        beacon.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        beacon.kill()
                        beacon.wait()


def capture_ready(stream):
    deadline = time.monotonic() + 2
    data = b""
    while len(data) < 4096:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([stream], [], [], remaining)[0]:
            return False
        chunk = os.read(stream.fileno(), 1024)
        if not chunk:
            return False
        data += chunk
        if b"listening on mon0," in data:
            return True
    return False


def select_peer(pin, identity, known_mac, next_wake):
    binding = BINDING.read_text().strip()
    peers = list(candidate(ba.peer_rows(), identity, binding))
    peers.sort(key=lambda pair: pair[0] != known_mac)
    for mac, addr in peers:
        selection = dict(mac=mac, address=addr, port=8770, pin=pin, identity=identity)
        # A rotated address is only a discovery hint. The worker still verifies
        # the original certificate, neighbor, MIF and evidence before binding.
        if (time.monotonic() >= next_wake and not present(mac)
                and (mac == known_mac or (not binding and len(peers) == 1))):
            next_wake = time.monotonic() + 120
            print("USB BA: búsqueda BLE y captura previa al alta",
                  "(dirección nueva)" if mac != known_mac else "(dirección conocida)")
            try:
                if register(selection, wake=True):
                    return selection, next_wake
            except ERRORS as exc:
                print("USB BA: alta pendiente", type(exc).__name__)
            continue
        try:
            ba.revalidate(selection)
        except ERRORS:
            continue
        if (binding and present(mac)) or register(selection):
            return selection, next_wake
    return None, next_wake


def main():
    pin = ba.pin_format((HERE / "pin").read_text().strip())
    known_mac = ba.valid_mac((HERE / "peer").read_text().strip(), None)
    next_wake = 0
    identity = ba.interface_identity()
    probe = ba.ReportProbe(Path(identity["phy"]).name, 12)
    # A restarted helper must not inherit a previous connection's tuple.
    for path in (probe.flow_path, probe.mac_flow_path):
        path.write_text("off\n", encoding="ascii")
    selection = None
    print("USB BA: esperando AirDrop del iPhone verificado")
    try:
        while True:
            if selection is None:
                try:
                    selection, next_wake = select_peer(pin, identity, known_mac, next_wake)
                except ERRORS as exc:
                    print("USB BA: registro pendiente", type(exc).__name__)
                if selection is None:
                    # Catch the first ADDBA exchange before the user taps Send.
                    time.sleep(.25 if time.monotonic() >= next_wake else 2)
                    continue
                print("USB BA: estación verificada y lista para ambos sentidos")
                if known_mac != selection["mac"]:
                    known_mac = selection["mac"]
                    try:
                        temp = HERE / "peer.new"
                        temp.write_text(known_mac + "\n", encoding="ascii")
                        temp.replace(HERE / "peer")
                    except OSError as exc:
                        print("USB BA: no se pudo guardar la dirección verificada", exc.errno)
                next_wake = time.monotonic() + 60
                next_check = 0
            now = time.monotonic()
            if now >= next_check:
                if not present(selection["mac"]) or ba.interface_identity() != identity:
                    probe.disarm()
                    selection = None
                    print("USB BA: estación caducada; esperando nueva verificación")
                    continue
                next_check = now + 2
                probe.next_station = next_check + 2
            probe.update_flow(now, selection)
            time.sleep(.2)
    finally:
        probe.disarm()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    main()
