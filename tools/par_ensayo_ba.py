#!/usr/bin/env python3
"""Ancla TLS local y selección del par AWDL actual para el ensayo BA."""

import argparse
from contextlib import contextmanager
import hashlib
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import struct
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener


IFACE = "awdl0"
UNIT = "hytsidrop-ensayo-ba.service"
PEERS = "http://127.0.0.1:9930/peers"
HTTP = build_opener(ProxyHandler({}))
WINDOW = 120
ALTA_WINDOW = 180
SAMPLE = Path(__file__).resolve().parents[1] / "target/diagnostico/Hytsidrop-32MB.bin"
SAMPLE_SIZE = 32 * 1024 * 1024
SAMPLE_PIN = "ec5a76c24810d8851a46c1ab24d6f66656ab0aa052b190c4ccc6e569273be6dd"
ASK_TIMEOUT = b"ASK_STATUS_TIMEOUT"
REVALIDATION_FAILED = b"REVALIDATION_FAILED"


def pin_format(value):
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("huella SHA-256 inválida")
    return value


def fingerprint(cert):
    return hashlib.sha256(cert).hexdigest()


def endpoint(address, port):
    if not isinstance(address, str):
        raise ValueError("IPv6 inválida")
    ip = ipaddress.IPv6Address(address)
    if (not ip.is_link_local or ip.scope_id not in (None, IFACE)
            or type(port) is not int or not 1 <= port <= 65535):
        raise ValueError("se requiere un endpoint IPv6 link-local en awdl0")
    return ip.compressed.split("%", 1)[0], port


def discovered(results, *, name=None, pin=None):
    matches = set()
    for (address, port), cert, label in results:
        if not cert or (label != name if pin is None else fingerprint(cert) != pin):
            continue
        if ipaddress.IPv6Address(address).scope_id != IFACE:
            raise ValueError("el descubrimiento no está en awdl0")
        matches.add((endpoint(address, port), fingerprint(cert)))
    if len(matches) != 1:
        raise ValueError("sin coincidencia única en awdl0; comprueba el iPhone y reintenta")
    return matches.pop()


def valid_mac(value, local):
    if not isinstance(value, str):
        return None
    mac = value.lower()
    if (not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac)
            or int(mac[:2], 16) & 1
            or mac in {local, "00:00:00:00:00:00", "00:25:00:ff:94:73", "02:25:00:ff:94:73"}):
        return None
    return mac


def neighbor_mac(rows, address, local):
    # ip ya restringió la consulta al dispositivo; puede omitir "dev" del JSON.
    matching = [row for row in object_rows(rows)
                if row.get("dst") == address and row.get("dev", IFACE) == IFACE]
    if len(matching) == 1:
        row = matching[0]
        if row.get("state") in (["PERMANENT"], ["REACHABLE"]):
            return valid_mac(row.get("lladdr"), local)
    return None


def neighbor(address, local):
    rows = json.loads(subprocess.check_output(
        ["ip", "-j", "-6", "neigh", "show", "to", address, "dev", IFACE], timeout=2))
    return neighbor_mac(rows, address, local)


def fresh_mif(rows, mac):
    peers = [p for p in object_rows(rows) if str(p.get("mac", "")).lower() == mac]
    if len(peers) != 1:
        return False
    peer = peers[0]
    if not all(
            type(age) is int and 0 <= age < 2000
            for age in (peer.get("last_seen_ms_ago"), peer.get("station_mif_age_ms"))):
        return False
    mif = peer.get("station_mif")
    if not isinstance(mif, dict) or mif.get("frequency_mhz") != 5745:
        return False
    ht = mif.get("awdl_ht")
    # Mismo perfil TLV 7 que exige la captura de alta en awdl_compacto.py.
    return (isinstance(ht, list) and 8 <= len(ht) <= 11
            and all(type(b) is int and 0 <= b <= 255 for b in ht)
            and not ht[4] & 0xe0 and ht[5] != 0 and 0 not in ht[5:-2])


def object_rows(rows):
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("tabla de pares o vecinos inválida")
    return rows


def tls_fingerprint(address, port, ifindex):
    # Solo el handshake en la IPv6 exacta: ninguna petición HTTP privilegiada.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # Se autentica por el pin DER, no por PKI/nombre.
    with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as raw:
        raw.settimeout(3)
        raw.connect((address, port, 0, ifindex))
        with context.wrap_socket(raw) as conn:
            return fingerprint(conn.getpeercert(binary_form=True))


def peer_rows():
    with HTTP.open(PEERS, timeout=2) as response:
        return json.load(response)


def interface_identity(net=Path("/sys/class/net")):
    links = {}
    phys = []
    for name in (IFACE, "mon0", "awdlibss0"):
        link = net / name
        index = socket.if_nametoindex(name)
        mac = (link / "address").read_text().strip()
        if int((link / "ifindex").read_text()) != index or not valid_mac(mac, None):
            raise ValueError(f"identidad de interfaz ambigua: {name}")
        links[name] = {"index": index, "mac": mac}
        if name != IFACE:
            phys.append(str((link / "phy80211").resolve(strict=True)))
    if phys[0] != phys[1] or links["mon0"]["mac"] != links["awdlibss0"]["mac"]:
        raise ValueError("IBSS y monitor no comparten identidad")
    return {"links": links, "phy": phys[0]}


def verify(address, port, pin, identity, expected_mac=None):
    if interface_identity() != identity:
        raise ValueError("cambió la identidad de la interfaz antes de verificar")
    links = identity["links"]
    local = links["mon0"]["mac"]
    mac = neighbor(address, local)
    if not valid_mac(mac, links[IFACE]["mac"]) or (expected_mac is not None and mac != expected_mac):
        raise ValueError("vecino unicast ausente o cambiado para esa IPv6 en awdl0")
    try:
        observed_pin = tls_fingerprint(address, port, links[IFACE]["index"])
    except ConnectionRefusedError:
        # El alta puede repetir la verificación completa dentro de la captura.
        raise
    except OSError as exc:
        raise ValueError(f"conexión TCP/TLS con el par en {IFACE}: {exc}") from exc
    if observed_pin != pin:
        raise ValueError("el certificado TLS no coincide con el pin previo")
    try:
        rows = peer_rows()
    except (OSError, ValueError) as exc:
        raise ValueError(f"lectura de /peers local para verificar el MIF: {exc}") from exc
    if not fresh_mif(rows, mac):
        raise ValueError("el vecino no tiene MIF válido de menos de 2 s a 5745 MHz")
    if neighbor(address, local) != mac or interface_identity() != identity:
        raise ValueError("cambió la asociación IPv6/MAC durante la verificación")
    return mac


def mailbox(invocation, alta=False):
    if not re.fullmatch(r"[0-9a-f]{32}", invocation):
        raise ValueError("no hay una invocación válida del ensayo")
    return "\0hytsidrop-ensayo-ba." + invocation + (".alta" if alta else "")


def uid_of(conn):
    creds = struct.Struct("iII")
    return creds.unpack(conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, creds.size))[1]


def listen(invocation, uid, pin, local):
    identity = interface_identity()
    if identity["links"]["mon0"]["mac"] != local:
        raise ValueError("cambió la MAC del monitor antes de la selección")
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as server:
        server.bind(mailbox(invocation))
        server.listen(4)
        deadline = time.monotonic() + WINDOW
        print("Ventana de selección abierta: abre AirDrop en el iPhone y ejecuta el helper verificar.",
              file=sys.stderr, flush=True)
        while (remaining := deadline - time.monotonic()) > 0:
            server.settimeout(remaining)
            try:
                conn, _ = server.accept()
            except TimeoutError:
                break
            with conn:
                if uid_of(conn) != uid:
                    continue
                conn.settimeout(min(1, remaining))
                try:
                    packet = conn.recv(257)
                    if not 0 < len(packet) <= 256:
                        raise ValueError("endpoint ausente o inválido")
                    addr, port = json.loads(packet)
                    addr, port = endpoint(addr, port)
                    mac = verify(addr, port, pin, identity)
                    if time.monotonic() >= deadline:
                        break
                except (ValueError, TypeError, OSError, subprocess.SubprocessError) as exc:
                    print(f"Selección pendiente: {exc}", file=sys.stderr, flush=True)
                    try:
                        conn.send(b"REINTENTA")
                    except OSError:
                        pass
                    continue
                try:
                    conn.send(b"OK")
                except OSError:
                    continue
                return {"address": addr, "port": port, "pin": pin, "mac": mac, "identity": identity}
    raise ValueError("ventana agotada sin un par TLS verificable y MIF reciente")


def require_local_user():
    if not os.getuid() or os.getuid() != os.geteuid():
        raise ValueError("ejecuta como usuario de la sesión local, sin sudo")


def desktop_send():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
    import send
    return send


def local_find():
    require_local_user()
    return desktop_send().find()


def current_invocation():
    return subprocess.check_output(
        ["systemctl", "show", UNIT, "-p", "InvocationID", "--value"], text=True, timeout=2).strip()


def revalidate(selection):
    verify(*endpoint(selection["address"], selection["port"]), pin_format(selection["pin"]),
           selection["identity"], selection["mac"])


def alta_request(pin, retry, sample_pin=None):
    digest = SAMPLE_PIN if sample_pin is None else pin_format(sample_pin)
    return f"{'reintentar' if retry else 'enviar'} {pin} {digest}".encode("ascii")


def ss_endpoint(text, *, local=False):
    # iproute2 may place the scope inside or outside the IPv6 brackets.
    scope = r"(?:\[([0-9a-fA-F:]+)%awdl0\]|\[([0-9a-fA-F:]+)\]%awdl0)"
    match = re.fullmatch(scope + r":(\d+)", text)
    if match:
        return endpoint(match[1] or match[2], int(match[3]))
    if not local:
        match = re.fullmatch(r"\[([0-9a-fA-F:]+)\]:(\d+)", text)
        if match:
            return endpoint(match[1], int(match[2]))
    raise ValueError("socket fuera de awdl0")


def rx_flow(output, peer):
    """Select one established inbound transfer, excluding short discovery sessions."""
    matches = []
    for line in output.splitlines():
        parts = line.split()
        count = re.search(r"\bbytes_received:(\d+)\b", line)
        if len(parts) < 4 or not count or int(count[1]) < 65536:
            continue
        try:
            # ss state established omits the state column.
            local, service = ss_endpoint(parts[2], local=True)
            remote, port = ss_endpoint(parts[3])
        except ValueError:
            continue
        if service == 8771 and remote == peer and local != peer:
            matches.append((local, port))
    return matches[0] if len(matches) == 1 else None


class ReportProbe:
    """Sample the USB report queue without reading packet contents."""

    fields = ("phy_report_depth", "phy_report_purges", "phy_report_collisions",
              "rx_ack_matched", "rx_ack_skip_owner", "rx_ack_skip_feedback",
              "rx_ack_selected", "rx_ack_usb_ok", "rx_ack_usb_err", "rx_ack_usb_submit_err",
              "rx_ack_sock_truesize",
              "rx_ack_report_queued", "rx_ack_report_c2h", "rx_ack_report_purged",
              "rx_ack_last_purge_ns")

    usb_fields = ("rx_urbs", "rx_flight", "rx_peak", "rx_depth", "rx_ok", "rx_bytes",
                  "rx_empty", "rx_errors", "rx_submit_errors", "rx_overflow", "rx_retry_count")
    stop_fields = tuple(f"hwq_stop_{reason}_{unit}"
                        for reason in ("driver", "ps", "csa", "aggregation", "suspend",
                                       "skb_add", "offchannel", "flush", "tdls_teardown",
                                       "reserve_tid", "iftype_change")
                        for unit in ("ns", "count"))
    mac_fields = ("armed", "generation", "sample_ns", "monitor_in", "txq_enqueued",
                  "txq_dequeued", "driver_txq", "driver_direct", "direct_pending", "sta_ps_buffered",
                  "hwq_stop_mask", "txq_block_aql", "txq_block_stop",
                  "sched_block_aql", "sched_block_deficit", "monitor_ready", "fq_dropped",
                  "txq_wake", "txq_block_hw", "txq_present", "txq_depth", "txq_stopped",
                  "txq_dirty", "sta_ps_mask", "queue_mismatch", "txq_sojourn_max_us",
                  "txq_sojourn_ge_100ms", "txq_sojourn_ge_500ms") + stop_fields

    def __init__(self, phy, urbs=None):
        if not re.fullmatch(r"phy[0-9]+", phy):
            raise ValueError("PHY de la sonda inválido")
        if urbs not in (None, 4, 12):
            raise ValueError("profundidad USB inválida")
        self.urbs = urbs
        self.path = Path("/sys/kernel/debug/ieee80211") / phy / "rtw88_awdl_ba_tx"
        self.flow_path = self.path.with_name("rtw88_awdl_rx_ack_flow")
        self.mac_flow_path = self.path.with_name("mac80211_awdl_rx_ack_flow")
        self.sources = [(self.path, self.fields)]
        if urbs:
            self.fields += ("rx_ack_ba_candidate", "rx_ack_ba_skipped")
            self.sources[0] = (self.path, self.fields)
            self.sources.extend([
                (self.path.with_name("rtw88_awdl_rx_usb"), self.usb_fields),
                (self.path.with_name("mac80211_awdl_rx_ack_queues"), self.mac_fields),
            ])
            self.fields = self.fields + self.usb_fields + self.mac_fields
        self.active = None
        self.next_flow = 0
        self.next_station = 0
        self.next_sample = 0
        self.rows = []

    def update_flow(self, now, selection):
        if now < self.next_flow:
            return
        self.next_flow = now + 0.2
        peer, _ = endpoint(selection["address"], selection["port"])
        output = subprocess.check_output(
            ["ss", "-Htin6O", "state", "established", "( sport = :8771 )"],
            text=True, timeout=0.5)
        flow = rx_flow(output, peer)
        if self.active != flow:
            self.disarm()
        if flow is None:
            if self.urbs and now >= self.next_station:
                self.next_station = now + 5
                try:
                    status = subprocess.run(
                        ["iw", "dev", "awdlibss0", "station", "get", selection["mac"]],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=0.5)
                    confirmed = status.returncode == 0
                except (OSError, subprocess.TimeoutExpired):
                    confirmed = False
                if not confirmed:
                    print("RX rtw88: estación IBSS sin confirmar; repetir el alta antes de enviar",
                          file=sys.stderr, flush=True)
                    self.next_station = float("inf")
            return
        identity = interface_identity()
        mon = identity["links"]["mon0"]
        binding = Path("/sys/module/mac80211/parameters/ibss_tx_ba").read_text().strip()
        expected = f'{self.path.parent.name}/awdlibss0/{selection["mac"]}/3/00:25:00:ff:94:73'
        if (identity != selection["identity"] or Path(identity["phy"]).name != self.path.parent.name
                or binding != expected or not valid_mac(selection["mac"], mon["mac"])):
            self.disarm()
            raise ValueError("identidad de retorno distinta")
        if self.active == flow:
            return
        addr, port = flow
        record = f'{mon["index"]} {mon["mac"]} {selection["mac"]} {addr} {peer} {port}\n'
        if self.urbs:
            try:
                self.mac_flow_path.write_text(record, encoding="ascii")
            except OSError as exc:
                print(f"RX rtw88: fallo al armar mac80211 errno={exc.errno}",
                      file=sys.stderr, flush=True)
                raise
        try:
            self.flow_path.write_text(record, encoding="ascii")
        except OSError:
            if self.urbs:
                self.mac_flow_path.write_text("off\n", encoding="ascii")
            raise
        self.active = flow
        print(f"RX rtw88: flujo de retorno activo mono_ms={int(time.monotonic() * 1000)}", flush=True)

    def disarm(self):
        if self.active is not None:
            try:
                self.flow_path.write_text("off\n", encoding="ascii")
            finally:
                if self.urbs:
                    self.mac_flow_path.write_text("off\n", encoding="ascii")
            self.active = None
            print(f"RX rtw88: flujo de retorno desactivado mono_ms={int(time.monotonic() * 1000)}", flush=True)

    def sample(self, now):
        if now < self.next_sample:
            return
        self.next_sample = now + 0.1
        counters = {}
        for path, fields in self.sources:
            with path.open(encoding="ascii") as stream:
                for line in stream:
                    key, _, value = line.strip().partition(" ")
                    if key in fields:
                        if key in counters or not value.isdecimal():
                            raise ValueError("contador de sonda inválido")
                        counters[key] = int(value)
        if len(counters) != len(self.fields):
            raise ValueError("sonda incompleta")
        if self.urbs and (counters["rx_urbs"] != self.urbs or
                          counters["armed"] != int(self.active is not None)):
            raise ValueError("configuración de las colas RX inesperada")
        self.rows.append([int(now * 1000), *(counters[k] for k in self.fields)])
        if len(self.rows) >= 10:
            self.flush()

    def flush(self):
        if self.rows:
            print("RX rtw88:", json.dumps({"fields": ["mono_ms", *self.fields],
                                           "samples": self.rows}), flush=True)
            self.rows.clear()


def serve_alta(invocation, uid, selection, sample_pin=None, manual=False, probe=None):
    if probe is not None and not manual:
        raise ValueError("sonda de retorno solo en modo manual")
    pin = pin_format(selection["pin"])
    ep = endpoint(selection["address"], selection["port"])
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as server:
        server.bind(mailbox(invocation, alta=True))
        server.listen(4)
        deadline = time.monotonic() + (360 if manual else ALTA_WINDOW)
        grant = json.dumps((*ep, deadline)).encode("ascii")
        print("ALTA OK: prueba manual de ida y vuelta durante 6 minutos." if manual else
              "ALTA OK: estación IBSS registrada. Ya puedes ejecutar enviar.", flush=True)
        retry = False
        while (remaining := deadline - time.monotonic()) > 0:
            if probe is not None:
                try:
                    now = time.monotonic()
                    probe.sample(now)
                    probe.update_flow(now, selection)
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    # Measurement failure must not cut short a live upload.
                    probe.flush()
                    try:
                        probe.disarm()
                    except OSError as cleanup:
                        print(f"RX rtw88: fallo al desarmar errno={cleanup.errno}",
                              file=sys.stderr, flush=True)
                    print(f"RX rtw88: sonda interrumpida ({type(exc).__name__}, "
                          f"errno={getattr(exc, 'errno', None)})", file=sys.stderr, flush=True)
                    probe = None
            server.settimeout(min(remaining, 0.1) if probe is not None else remaining)
            try:
                conn, _ = server.accept()
            except TimeoutError:
                if probe is not None:
                    continue
                break
            with conn:
                if uid_of(conn) != uid:
                    continue
                try:
                    conn.settimeout(min(1, remaining))
                    request = alta_request(pin, retry, sample_pin)
                    message = conn.recv(len(request) + 1)
                    if message == b"estado":
                        conn.sendall(b"MANUAL" if manual else b"ALTA")
                        continue
                    if manual or message != request:
                        continue
                except OSError:
                    continue

                # Desde aquí un fallo o desconexión cierra el alta para envíos.
                try:
                    if time.monotonic() >= deadline:
                        break
                    if retry:
                        try:
                            revalidate(selection)
                        except (OSError, ValueError, subprocess.SubprocessError) as exc:
                            print(f"Falló la revalidación BA del par: {exc}",
                                  file=sys.stderr, flush=True)
                            remaining = deadline - time.monotonic()
                            if remaining > 0:
                                conn.settimeout(min(1, remaining))
                                conn.sendall(REVALIDATION_FAILED)
                            break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    conn.settimeout(min(1, remaining))
                    conn.sendall(grant)
                    if retry:
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    # Solo el cliente que recibió el primer permiso puede
                    # informar el resultado, en la misma conexión autenticada.
                    conn.settimeout(remaining)
                    if conn.recv(len(ASK_TIMEOUT) + 1) != ASK_TIMEOUT:
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    conn.settimeout(min(1, remaining))
                    conn.sendall(b"OK")
                    retry = True
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    if retry:
                        print(f"Reintento BA no autorizado: {exc}", file=sys.stderr, flush=True)
                    break
        if probe is not None:
            probe.flush()
            probe.disarm()
        # Conservar la ventana original de transferencia/restauración del servicio.
        time.sleep(max(0, deadline - time.monotonic()))


@contextmanager
def alta_endpoint(pin, retry, sample_pin=None):
    invocation = current_invocation()
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as conn:
        conn.settimeout(3)
        try:
            conn.connect(mailbox(invocation, alta=True))
        except (ConnectionError, ValueError) as exc:
            raise ValueError("no hay ALTA OK en la invocación actual") from exc
        if uid_of(conn) != 0:
            raise ValueError("el buzón de alta no pertenece a root")
        conn.sendall(alta_request(pin, retry, sample_pin))
        if retry:
            conn.settimeout(15)  # Revalidación del par por el servicio.
        packet = conn.recv(257)
        if retry and packet == REVALIDATION_FAILED:
            raise ValueError("falló la revalidación del par; no se inició un nuevo /Ask. "
                             f"Consulta el journal de {UNIT} para ver la causa.")
        if not 0 < len(packet) <= 256:
            raise ValueError("envío no autorizado para este UID, pin, muestra o estado del alta")
        address, port, deadline = json.loads(packet)
        if type(deadline) not in (float, int) or not math.isfinite(deadline):
            raise ValueError("vigencia inválida del alta")
        yield conn, endpoint(address, port), invocation, deadline


def sample_bytes():
    return checked_bytes(SAMPLE, SAMPLE_SIZE, SAMPLE_PIN)


def checked_bytes(path, size, digest):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != size:
            raise ValueError("la muestra no es el archivo regular del tamaño esperado")
        data = file.read(size + 1)
    if len(data) != size or fingerprint(data) != digest:
        raise ValueError("el SHA-256 de la muestra no coincide")
    return data


def send_sample(pin, retry=False, video=None):
    require_local_user()
    if video is None:
        path, data = SAMPLE, sample_bytes()
        grant = alta_endpoint(pin, retry)
    else:
        path, digest = Path(video[0]), pin_format(video[1])
        if path.suffix.lower() != '.mp4':
            raise ValueError('se requiere el MP4 del ensayo')
        data = checked_bytes(path, 61_227_027, digest)
        grant = alta_endpoint(pin, retry, digest)
    with grant as (conn, (address, port), invocation, deadline):
        sender = desktop_send()

        def before_ask():
            if current_invocation() != invocation or time.monotonic() >= deadline:
                raise ValueError("el alta venció o cambió de invocación antes de /Ask")

        try:
            sender.send(((f"{address}%{IFACE}", port), None, ""), path, "Hytsidrop",
                        expected_pin=pin, payload=data, before_ask=before_ask)
        except sender.AskResponseTimeout as exc:
            if not retry and time.monotonic() < deadline:
                try:
                    conn.settimeout(min(2, max(0, deadline - time.monotonic())))
                    conn.sendall(ASK_TIMEOUT)
                    authorized = conn.recv(3) == b"OK"
                except OSError:
                    authorized = False
                if authorized:
                    raise RuntimeError(f"{exc} Puedes ejecutar reintentar con el mismo pin "
                                       "una vez, dentro de la vigencia original del alta.") from exc
            raise


def submit_endpoint(address, ep):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as conn:
        conn.settimeout(15)
        conn.connect(address)
        if uid_of(conn) != 0:
            raise ValueError("el buzón del ensayo no pertenece a root")
        conn.send(json.dumps(ep).encode("ascii"))
        if conn.recv(32) != b"OK":
            raise ValueError("par todavía no confirmado; vuelve a ejecutar verificar dentro de la ventana")


def wait_registration(invocation, wake, ep, pin):
    address = mailbox(invocation, alta=True)
    deadline = time.monotonic() + 100  # captura de 90 s más arranque y cierre
    # La captura empieza después de la selección, cuando ya terminó el tráfico TLS.
    index = socket.if_nametoindex(IFACE)
    next_probe = time.monotonic() + 2
    while time.monotonic() < deadline:
        if wake.poll() is not None:
            raise RuntimeError("el anuncio Bluetooth terminó antes del alta")
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as conn:
            conn.settimeout(2)
            try:
                conn.connect(address)
            except ConnectionRefusedError:
                if current_invocation() != invocation:
                    raise RuntimeError("el ensayo terminó durante el alta") from None
                if time.monotonic() >= next_probe and deadline - time.monotonic() > 12:
                    next_probe = time.monotonic() + 10
                    if socket.if_nametoindex(IFACE) != index:
                        raise RuntimeError("cambió awdl0 durante el alta")
                    try:
                        observed = tls_fingerprint(*ep, index)
                    except (ConnectionRefusedError, TimeoutError) as exc:
                        print(f"Sondeo TLS pendiente: {exc}", file=sys.stderr, flush=True)
                    else:
                        if observed != pin:
                            raise ValueError("cambió el certificado durante el alta")
                time.sleep(1)
                continue
            if uid_of(conn) != 0:
                raise ValueError("el buzón de alta no pertenece a root")
            conn.sendall(b"estado")
            response = conn.recv(16)
            if response == b"MANUAL":
                return True
            if response != b"ALTA":
                raise ValueError("respuesta de alta inválida")
            return
    raise RuntimeError("alta sin confirmar; consulta el registro del ensayo")


def submit(pin):
    require_local_user()
    invocation = current_invocation()
    address = mailbox(invocation)
    sender = desktop_send()
    with sender.advertising(ba_registration=True) as wake:
        ep, _ = discovered(sender.find_while_advertising(), pin=pin)
        submit_endpoint(address, ep)
        print("Par verificado; manteniendo el anuncio Bluetooth durante el alta.", flush=True)
        return wait_registration(invocation, wake, ep, pin)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest="mode", required=True)
    modes.add_parser("anclar").add_argument("nombre")
    modes.add_parser("verificar").add_argument("pin")
    for mode in ('enviar', 'reintentar'):
        transfer = modes.add_parser(mode)
        transfer.add_argument('pin')
        transfer.add_argument('--video', nargs=2, metavar=('MP4', 'SHA256'))
    internal = modes.add_parser("escuchar")
    internal.add_argument("invocation")
    internal.add_argument("uid", type=int)
    internal.add_argument("pin")
    internal.add_argument("local")
    alta = modes.add_parser("servir-alta")
    alta.add_argument("invocation")
    alta.add_argument("uid", type=int)
    alta.add_argument("selection", type=Path)
    alta.add_argument("--rx-probe-phy")
    alta.add_argument("--rx-urbs", type=int, choices=(4, 12))
    profile = alta.add_mutually_exclusive_group()
    profile.add_argument('--video-sha256', type=pin_format)
    profile.add_argument('--manual', action='store_true')
    args = cli.parse_args()
    try:
        if args.mode == "anclar":
            print(discovered(local_find(), name=args.nombre)[1])
        elif args.mode == "verificar":
            manual = submit(pin_format(args.pin))
            print("ALTA OK: usa Hytsidrop y AirDrop durante 6 minutos." if manual else
                  "ALTA OK: puedes ejecutar enviar.")
        elif args.mode in ("enviar", "reintentar"):
            send_sample(pin_format(args.pin), retry=args.mode == "reintentar", video=args.video)
        elif args.mode == "servir-alta":
            if os.geteuid() != 0 or args.uid <= 0:
                raise ValueError("se requiere un servicio root y un UID local no root")
            if args.rx_urbs and not (args.rx_probe_phy and args.manual):
                raise ValueError("colas RX solo con sonda y recepción manual")
            probe = ReportProbe(args.rx_probe_phy, args.rx_urbs) if args.rx_probe_phy is not None else None
            try:
                if probe is not None:
                    probe.sample(time.monotonic())  # Require all counters before announcing ALTA OK.
                serve_alta(args.invocation, args.uid, json.loads(args.selection.read_text()),
                           args.video_sha256, args.manual, probe)
            finally:
                if probe is not None:
                    probe.disarm()
        else:
            if os.geteuid() != 0 or args.uid <= 0:
                raise ValueError("se requiere un servicio root y un UID local no root")
            print(json.dumps(listen(args.invocation, args.uid, pin_format(args.pin), args.local)))
    except (OSError, ValueError, RuntimeError, TypeError, subprocess.SubprocessError) as exc:
        cli.exit(1, f"Selección BA: {exc}\n")


if __name__ == "__main__":
    main()
