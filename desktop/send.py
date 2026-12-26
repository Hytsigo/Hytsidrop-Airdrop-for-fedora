"""Discover receivers on the live local AirDrop interface only."""

import concurrent.futures
import fcntl
import hashlib
import io
import struct
import threading
import http.client
import ipaddress
import json
import os
import plistlib
import re
import select
import ssl
import socket
import subprocess
import sys
import time
import termios
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import NamedTuple
from urllib.request import ProxyHandler, build_opener


INTERFACE = "awdl0"
LEGACY_PORT = 8770
LUFTLIFT = "/usr/local/libexec/hytsidrop/luftlift"
LOCAL_HTTP = build_opener(ProxyHandler({}))
MDNS_ROW = re.compile(
    r"  \S+\._airdrop\._tcp\.local\. \(([^()]+):([0-9]{1,5})\)", re.I
)


def candidates():
    with LOCAL_HTTP.open("http://127.0.0.1:9930/peers", timeout=2) as r:
        peers = json.load(r)
    for peer in peers:
        try:
            if not 0 <= peer["last_seen_ms_ago"] <= 3000:
                continue
            m = bytearray.fromhex(peer["mac"].replace(":", ""))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if len(m) != 6 or m[0] & 1:
            continue
        m[0] ^= 2
        addr = ipaddress.IPv6Address(
            b"\xfe\x80" + bytes(6) + m[:3] + b"\xff\xfe" + m[3:]
        )
        yield (f"{addr}%{INTERFACE}", LEGACY_PORT)


def mdns_endpoints(output):
    # `luftlift find` is already restricted to awdl0 and excludes our receiver.
    # Connect only to IPv6 link-local addresses; do not resolve remote names.
    for line in output.splitlines():
        match = MDNS_ROW.fullmatch(line)
        if not match:
            continue
        addrs, raw_port = match.groups()
        port = int(raw_port)
        if not 0 < port <= 65535:
            continue
        for raw_addr in addrs.split(", "):
            try:
                addr = ipaddress.IPv6Address(raw_addr)
            except ValueError:
                continue
            if addr.is_link_local and addr.scope_id is None:
                yield (f"{addr}%{INTERFACE}", port)


def browse():
    try:
        result = subprocess.run(
            [LUFTLIFT, "--interface", INTERFACE, "find", "--duration", "3"],
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            timeout=6,
        )
    except (OSError, subprocess.SubprocessError) as e:
        # The direct probe is still useful when an older installation lacks
        # the browser or the phone omits its service announcement.
        print(f"Hytsidrop DNS-SD: {e}", file=sys.stderr)
        return []
    return list(mdns_endpoints(result.stdout))


def connection(endpoint):
    addr, port = endpoint
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return http.client.HTTPSConnection(addr, port, context=ctx, timeout=4)


def triple_socket(address, timeout, source_address=None):
    # Only the IPv6 AWDL upload connection uses this factory. getaddrinfo
    # preserves the interface index in link-local destinations.
    host, port = address
    target = socket.getaddrinfo(host, port, socket.AF_INET6, socket.SOCK_STREAM)[0][4]
    sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, 1180)
        if source_address:
            sock.bind(source_address)
        sock.connect(target)
        return sock
    except BaseException:
        sock.close()
        raise


def discover(endpoint):
    c = connection(endpoint)
    try:
        c.connect()
        cert = c.sock.getpeercert(binary_form=True)
        c.request(
            "POST",
            "/Discover",
            plistlib.dumps({}, fmt=plistlib.FMT_BINARY),
            {
                "User-Agent": "AirDrop/1.0",
                "Content-Type": "application/octet-stream",
                "Connection": "close",
            },
        )
        r = c.getresponse()
        if r.status != 200:
            return None
        v = plistlib.loads(r.read(131072))
        name = v.get("ReceiverComputerName") if isinstance(v, dict) else None
        if isinstance(name, str) and name.strip() and cert:
            return (endpoint, cert, name)
    except (
        OSError,
        ValueError,
        http.client.HTTPException,
        plistlib.InvalidFileException,
    ):
        return None
    finally:
        c.close()


@contextmanager
def advertising(*, ba_registration=False):
    command = [sys.executable, str(Path(__file__).with_name("wake.py"))]
    if ba_registration:
        command.append("--ba-registration")
    wake = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
    )
    try:
        readable, _, _ = select.select([wake.stdout], [], [], 10)
        if not readable:
            raise RuntimeError("Bluetooth no respondió al iniciar la búsqueda AirDrop.")
        status = os.read(wake.stdout.fileno(), 4096).decode(errors="replace").strip()
        if status != "ready":
            raise RuntimeError(
                status.removeprefix("error ")
                or "No se pudo anunciar AirDrop por Bluetooth."
            )
        yield wake
    finally:
        wake.stdout.close()
        wake.terminate()
        try:
            wake.wait(timeout=3)
        except subprocess.TimeoutExpired:
            wake.kill()
            wake.wait()


def find():
    with advertising():
        return find_while_advertising()


def find_while_advertising():
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        for _ in range(3):
            endpoints = browse()
            try:
                announced = {addr for addr, _ in endpoints}
                endpoints.extend(ep for ep in candidates() if ep[0] not in announced)
            except (OSError, ValueError) as e:
                if not endpoints:
                    raise RuntimeError("No se pudo consultar la radio AWDL local.") from e
            endpoints = list(dict.fromkeys(endpoints))[:12]
            peers = [result for result in pool.map(discover, endpoints) if result]
            if peers:
                return peers
    return []


def entry(i, path, mode, size):
    n = path.encode() + b"\0"
    if size >= 1 << 33:
        return (
            f"070727{0:08x}{i:016x}m{mode:06o}{0:016x}00000001{0:08x}"
            f"{int(time.time()):016x}n{len(n):04x}00000000s{size:016x}:"
        ).encode() + n
    return (
        "070707"
        + "".join(f"{x:06o}" for x in (0, i, mode, 0, 0, 1, 0))
        + (f"{int(time.time()):011o}{len(n):06o}{size:011o}")
    ).encode() + n


BLOCK = 64 * 1024


def archive(file, name, size):
    """Stream Finder-sized DVZip frames with a known HTTP length in one pass."""
    import struct
    import zlib

    prefix = entry(1, ".", 0o40755, 0) + entry(2, "./" + name, 0o100644, size)
    trailer = entry(0, "TRAILER!!!", 0, 0)
    total = len(prefix) + size + len(trailer)

    def read_exact(n):
        data = file.read(n)
        if len(data) != n:
            raise OSError("El archivo cambió durante el envío.")
        return data

    # Compress the first frame (metadata, and the entire archive for small
    # files). Stored DVZip frames keep the rest seek-free even for huge MOVs.
    n = min(size, BLOCK - len(prefix))
    first = prefix + read_exact(n)
    room = BLOCK - len(first)
    first += trailer[:room]
    tail = trailer[room:]
    compressed = zlib.compress(first)
    if len(compressed) < len(first):
        head = struct.pack(">I", len(compressed)) + compressed
    else:
        head = struct.pack(">I", len(first) | 0x80000000) + first
    remaining = total - len(first)
    length = len(head) + remaining + 4 * ((remaining + BLOCK - 1) // BLOCK)

    def frames():
        yield head
        left = size - n
        suffix = tail
        while left or suffix:
            data = read_exact(min(left, BLOCK))
            left -= len(data)
            room = BLOCK - len(data)
            data += suffix[:room]
            suffix = suffix[room:]
            yield struct.pack(">I", len(data) | 0x80000000) + data

    return length, frames()


RATE_FILE = Path("/run/hytsidrop-upload-rate")


def configure_upload_queue(sock):
    """Limit the unsent tail without limiting data already in flight."""
    # A fixed SO_SNDBUF disables Linux TCP autotuning and includes unacked
    # skbs and their bookkeeping. Keep that fallback for older kernels.
    lowat = getattr(socket, "TCP_NOTSENT_LOWAT", None)
    if lowat is not None:
        try:
            sock.setsockopt(socket.IPPROTO_TCP, lowat, 128 * 1024)
            return
        except OSError:
            pass
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 128 * 1024)


def upload_progress(sock, sent, length, size, elapsed):
    """Approximate file progress without crediting queued writes to the peer."""
    try:
        # Linux SIOCOUTQ includes unsent and unacknowledged TCP bytes. It
        # counts TLS overhead too, so this deliberately errs on the low side.
        pending, = struct.unpack("=I", fcntl.ioctl(sock, termios.TIOCOUTQ, bytes(4)))
    except OSError:
        return f"Enviando · {sent / 1e6:.1f} MB procesados en el PC"
    fraction = min(0.999, max(0, sent - pending) / length)
    progress = fraction * size / 1e6
    return (f"Enviando · {fraction:.1%} · {progress / elapsed:.2f} MB/s"
            f"\n≈ {progress:.1f} de {size / 1e6:.1f} MB")


class TcpSample(NamedTuple):
    acked: int
    pending: bool
    window: int
    notsent: int
    unacked: int
    retrans_bytes: int
    busy_us: int
    rwnd_limited_us: int
    sndbuf_limited_us: int


def tcp_sample(sock):
    # Linux UAPI struct tcp_info. Require all fields, including snd_wnd.
    data = sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 256)
    if len(data) < 232:
        raise OSError("TCP_INFO incompleto")
    acked = struct.unpack_from("=Q", data, 120)[0]
    unacked = struct.unpack_from("=I", data, 24)[0]
    notsent = struct.unpack_from("=I", data, 144)[0]
    window = struct.unpack_from("=I", data, 228)[0]
    retrans = struct.unpack_from("=Q", data, 208)[0]
    return TcpSample(acked, bool(unacked or notsent), window, notsent, unacked, retrans,
                     *struct.unpack_from("=QQQ", data, 168))


class RatePolicy:
    ACK_CONFIRM_BYTES = 256 * 1024

    def __init__(self, acked):
        self.base = self.last = acked
        self.samples = self.stalls = 0
        self.blocked = None
        self.fast = True
        self.startup = True

    def update(self, now, acked, pending, window):
        if acked > self.last:
            self.samples += 1
            self.last = acked
            self.blocked = now if pending and window else None
            if acked - self.base >= self.ACK_CONFIRM_BYTES:
                self.startup = False
            if (not self.fast and self.stalls < 2 and self.samples >= 3
                    and acked - self.base >= self.ACK_CONFIRM_BYTES and pending and window):
                self.fast = True
                return True
        elif not pending or not window:
            self.blocked = None
        elif self.fast:
            if self.blocked is None:
                self.blocked = now
            elif now - self.blocked >= (0.75 if self.startup else 2):
                self.fast = False
                self.startup = False
                self.stalls += 1
                self.base, self.samples, self.blocked = acked, 0, None
                return False
        return None


@contextmanager
def adaptive_upload(sock, started, baseline):
    # Observe precisely this TCP connection even while the TLS writer blocks.
    # The observer never reads or writes the socket stream.
    if baseline is None:
        yield
        return
    with ExitStack() as stack:
        try:
            observer = stack.enter_context(
                socket.fromfd(sock.fileno(), sock.family, socket.SOCK_STREAM)
            )
        except OSError:
            yield
            return

        # One owner, one source port. Manual/stock selectors are never written.
        policy = expected = selector = None

        def request(fast, reason):
            nonlocal expected
            if os.pread(selector.fileno(), 16, 0) != expected:
                raise OSError("El selector cambió")
            token = active if fast else idle
            if os.pwrite(selector.fileno(), token, 0) != len(token):
                raise OSError("Selector incompleto")
            expected = token
            mode = "HT40 pairs" if fast else "OFDM24"
            elapsed = time.monotonic() - started
            print(f"AirDrop adaptive: {mode} elapsed={elapsed:.3f}s reason={reason}",
                  file=sys.stderr, flush=True)

        try:
            selector = stack.enter_context(RATE_FILE.open("r+b", buffering=0))
            fcntl.flock(selector, fcntl.LOCK_EX | fcntl.LOCK_NB)
            idle = expected = os.pread(selector.fileno(), 16, 0)
            port = sock.getsockname()[1]
            if idle in (b"auto:00000\n", b"auto:00000") and 0 < port <= 65535:
                active = idle.replace(b"00000", f"{port:05d}".encode())
                # Request before the /Upload headers and first DVZip frame.
                # filin still decides when to apply it and which frames qualify.
                request(True, "startup")
                policy = RatePolicy(baseline)
        except OSError:
            pass
        if policy is None and selector is not None:
            selector.close()

        stop = threading.Event()

        def monitor():
            nonlocal policy
            marks = iter((0.5, 1, 2, 5))
            mark = next(marks)
            previous, last_elapsed = None, 0
            first_progress = True
            try:
                while True:
                    delay = max(0, started + mark - time.monotonic())
                    if first_progress and mark <= 2:
                        delay = min(delay, 0.025)
                    if policy is not None:
                        delay = min(delay, 0.05 if policy.startup else 0.1)
                    if stop.wait(delay):
                        return
                    sample = tcp_sample(observer)
                    acked, pending, window = sample[:3]
                    now = time.monotonic()
                    elapsed = now - started
                    if first_progress and acked > baseline:
                        first_progress = False
                        print(f"AirDrop /Upload first-progress: elapsed={elapsed:.3f}s"
                              f" tcp_acked={acked - baseline} unacked_segs={sample.unacked}"
                              f" retrans_bytes={sample.retrans_bytes}", file=sys.stderr, flush=True)
                    if elapsed >= mark:
                        phase = "startup" if mark <= 5 else "steady"
                        last_acked = baseline if previous is None else previous.acked
                        details = ""
                        if phase == "steady":
                            details = (f" notsent={sample.notsent} unacked_segs={sample.unacked}"
                                       f" delta_retrans_bytes={sample.retrans_bytes - previous.retrans_bytes}"
                                       f" delta_busy_us={sample.busy_us - previous.busy_us}"
                                       f" delta_rwnd_us={sample.rwnd_limited_us - previous.rwnd_limited_us}"
                                       f" delta_sndbuf_us={sample.sndbuf_limited_us - previous.sndbuf_limited_us}")
                        print(f"AirDrop /Upload {phase}: target={mark:g}s elapsed={elapsed:.3f}s"
                              f" tcp_acked={max(0, acked - baseline)}"
                              f" interval={elapsed - last_elapsed:.3f}s"
                              f" delta_acked={max(0, acked - last_acked)}"
                              f" pending={pending} window={window}{details}", file=sys.stderr, flush=True)
                        previous, last_elapsed = sample, elapsed
                        # If descheduled, don't pass one late sample off as several.
                        mark = next((m for m in marks if m > elapsed), max(6, int(elapsed) + 1))
                    if policy is not None:
                        startup = policy.startup
                        change = policy.update(now, acked, pending, window)
                        if change is not None:
                            reason = ("ack-recovery" if change else
                                      "startup-no-ack" if startup else "no-ack")
                            try:
                                request(change, reason)
                            except OSError:
                                policy = None
                                restore("selector-error")
            except OSError:
                print("AirDrop adaptive: monitor stopped", file=sys.stderr, flush=True)
            finally:
                restore("end")

        def restore(reason):
            if expected is not None and expected != idle:
                try:
                    request(False, reason)
                except OSError:
                    print("AirDrop adaptive: selector not restored", file=sys.stderr, flush=True)

        worker = threading.Thread(target=monitor, daemon=True)
        try:
            worker.start()
        except RuntimeError:
            restore("observer-error")
            yield
            return
        try:
            yield
        finally:
            stop.set()
            worker.join()


class AskResponseTimeout(RuntimeError):
    """Timed out waiting for the /Ask status line, before any /Upload."""


class AskResponse(http.client.HTTPResponse):
    def _read_status(self):
        # getresponse() can also time out in the headers after parsing a
        # rejection or a 200. Require silence, not even a partial status line.
        try:
            self.fp.peek(1)
        except TimeoutError as exc:
            raise AskResponseTimeout(
                "AirDrop /Ask: timeout esperando el estado HTTP; /Upload no iniciado."
            ) from exc
        return super()._read_status()


def send(target, path, sender, report=None, *, expected_pin=None, payload=None, before_ask=None):
    import secrets
    import uuid

    endpoint, cert, _ = target
    c = connection(endpoint)
    try:
        try:
            if RATE_FILE.read_bytes().strip() == b"amsdu3":
                c._create_connection = triple_socket
        except OSError:
            pass
        # GTK prompts for a recipient after find() has stopped advertising.
        # Wake AWDL again after the user confirms, before opening TLS.
        source = path.open("rb") if payload is None else io.BytesIO(payload)
        with source as file, advertising():
            size = os.fstat(file.fileno()).st_size if payload is None else len(payload)
            if size >= 32 << 30:
                raise ValueError("Selecciona un archivo de menos de 32 GiB.")
            try:
                c.connect()
            except OSError as e:
                raise RuntimeError(
                    "No se pudo conectar al destinatario. Vuelve a buscar con AirDrop activo."
                ) from e
            actual = c.sock.getpeercert(binary_form=True)
            if expected_pin is not None:
                if not actual or hashlib.sha256(actual).hexdigest() != expected_pin:
                    raise RuntimeError("El certificado TLS no coincide con el pin del ensayo.")
                # Ni /Ask ni /Upload pueden reconectar sin comprobar el pin.
                c.auto_open = 0
            elif not cert or cert != actual:
                raise RuntimeError("El destinatario cambió. Vuelve a buscar.")
            sock = c.sock
            sock.settimeout(55)
            tid = str(uuid.uuid4()).upper()
            name = path.name
            types = {
                ".jpg": "public.jpeg",
                ".jpeg": "public.jpeg",
                ".mov": "com.apple.quicktime-movie",
                ".mp4": "public.mpeg-4",
                ".png": "public.png",
                ".txt": "public.plain-text",
                ".pdf": "com.adobe.pdf",
                ".heic": "public.heic",
            }
            info = {
                "FileName": name,
                "FileType": types.get(path.suffix.lower(), "public.data"),
                "FileSize": size,
                "FileBomPath": "./" + name,
                "FileIsDirectory": False,
                "ShouldConvertMediaFormats": False,
            }
            ask = {
                "TransferID": {"id": tid},
                "TransferType": {"files": {}},
                "SenderComputerName": sender,
                "SenderModelName": "MacBookPro",
                "SenderID": secrets.token_hex(6),
                "BundleID": "com.hytsidrop.app",
                "ConvertMediaFormats": False,
                "Files": [info],
                "Items": [],
            }
            headers = {
                "User-Agent": "AirDrop/1.0",
                "Connection": "keep-alive",
                "Content-Type": "application/octet-stream",
            }
            body = plistlib.dumps(ask, fmt=plistlib.FMT_BINARY)
            if before_ask is not None:
                before_ask()
            try:
                c.request("POST", "/Ask", body, headers)
            except TimeoutError as exc:
                raise RuntimeError("AirDrop /Ask: timeout al escribir la solicitud.") from exc
            response_class = c.response_class
            c.response_class = AskResponse
            try:
                r = c.getresponse()
            except TimeoutError as e:
                raise RuntimeError(
                    "AirDrop /Ask: timeout con respuesta HTTP incompleta."
                ) from e
            finally:
                c.response_class = response_class
            if r.status != 200:
                raise RuntimeError(
                    f"El destinatario no aceptó la solicitud (HTTP {r.status})."
                )
            print("AirDrop /Ask: HTTP 200", file=sys.stderr, flush=True)
            try:
                r.read(131072)
            except TimeoutError as exc:
                raise RuntimeError("AirDrop /Ask: timeout leyendo el cuerpo tras HTTP 200.") from exc
            if c.sock is not sock or not r.isclosed():
                raise ConnectionError("Conexión interrumpida.")
            headers.update(
                {
                    "TransferID": tid,
                    "TotalBytes": str(size),
                    "Content-Type": "application/x-dvzip",
                }
            )
            if report:
                report("Aceptado · Preparando la carga…")
            configure_upload_queue(sock)
            length, frames = archive(file, name, size)
            headers["Content-Length"] = str(length)
            sent = 0
            started = last_update = time.monotonic()
            try:
                baseline = tcp_sample(sock)[0]
            except OSError:
                baseline = None

            def diagnostics():
                elapsed = time.monotonic() - started
                details = f"elapsed={elapsed:.2f}s"
                if baseline is not None:
                    try:
                        acked, pending, window = tcp_sample(sock)[:3]
                        details += (f" tcp_acked={acked - baseline}"
                                    f" pending={pending} window={window}")
                    except OSError:
                        pass
                return details
            last_log = started
            phase = "inicio de la carga"
            if report:
                report("Aceptado · Iniciando el envío…")
            try:
                with adaptive_upload(sock, started, baseline):
                    c.request("POST", "/Upload", headers=headers)
                    phase = "envío del archivo"
                    if report:
                        report("Enviando · Esperando el primer avance…")
                    for frame in frames:
                        c.send(frame)
                        sent += len(frame)
                        now = time.monotonic()
                        if report and now - last_update >= 0.5:
                            report(upload_progress(sock, sent, length, size, now - started))
                            last_update = now
                        if now - last_log >= 15:
                            print(f"AirDrop /Upload: {sent}/{length} bytes {diagnostics()}",
                                  file=sys.stderr, flush=True)
                            last_log = now
                    phase = "confirmación final"
                    if report:
                        report("Esperando confirmación final del iPhone…")
                    r = c.getresponse()
            except (OSError, http.client.HTTPException) as exc:
                print(f"AirDrop /Upload: {phase}, {sent}/{length}, "
                       f"{type(exc).__name__} {diagnostics()}", file=sys.stderr, flush=True)
                if isinstance(exc, ConnectionResetError):
                    raise RuntimeError(
                        f"Se reinició la conexión con el iPhone durante {phase} "
                        f"({sent / length:.0%} enviado desde el PC). "
                        "El iPhone no confirmó la recepción."
                    ) from exc
                if isinstance(exc, TimeoutError):
                    raise RuntimeError(
                        f"AirDrop agotó el tiempo de espera durante {phase}."
                    ) from exc
                raise RuntimeError(
                    f"AirDrop interrumpido durante {phase} ({sent}/{length} bytes locales)."
                ) from exc
            elapsed = time.monotonic() - started
            print(f"AirDrop /Upload: HTTP {r.status}, {sent}/{length} "
                  f"elapsed={elapsed:.3f}s file_bytes={size}",
                  file=sys.stderr, flush=True)
            if r.status != 200:
                raise RuntimeError(f"El receptor respondió HTTP {r.status}.")
    finally:
        c.close()
