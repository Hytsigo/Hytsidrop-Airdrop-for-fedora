"""Validate compact AWDL evidence from a single live, filtered radiotap stream."""
import argparse
import json
import struct
import subprocess
import sys
import time
from pathlib import Path

if __package__:
    from .ibss_sta import DEBUGFS, OFDM_RATES, parse_mac, register
    from .medir_aire import BSSID, radio_header, records
    from .medir_estacion import classify
    from .par_ensayo_ba import revalidate
else:
    from ibss_sta import DEBUGFS, OFDM_RATES, parse_mac, register
    from medir_aire import BSSID, radio_header, records
    from medir_estacion import classify
    from par_ensayo_ba import revalidate

CELL = bytes.fromhex("022500ff9473")
MANDATORY = bytes((12, 24, 48))
MODELS = ("8", "14", "14-pro-max")
REVALIDATION_INTERVAL = 1.0


class EvidenceExpired(ValueError):
    pass


class RegistrationPending(ValueError):
    pass


def elements(data, header):
    while data:
        if len(data) < header:
            raise ValueError("cabecera incompleta")
        n = int.from_bytes(data[1:header], "little")
        if len(data) < header + n:
            raise ValueError("elemento truncado")
        yield data[0], data[header:header + n]
        data = data[header + n:]


def mif(data):
    """Return the compact HT and only explicitly advertised OFDM rates."""
    fields = {}
    for key, value in elements(data, 3):
        if key in (7, 17):
            if key in fields:
                raise ValueError("TLV ambiguo")
            fields[key] = value
    ht = fields.get(7, b"")
    if not 8 <= len(ht) <= 11 or ht[4] & 0xe0 or not ht[5] or 0 in ht[5:-2]:
        raise ValueError("HT compacto inválido")
    ies = {}
    for key, value in elements(fields.get(17, b""), 2):
        if key in (1, 50):
            if key in ies or not value or (key == 1 and len(value) > 8):
                raise ValueError("tasas ambiguas")
            ies[key] = value
    if 50 in ies and 1 not in ies:
        raise ValueError("tasas extendidas sin básicas")
    rates = bytes(x & 127 for x in ies.get(1, b"") + ies.get(50, b""))
    if len(set(rates)) != len(rates) or not set(rates) <= OFDM_RATES:
        raise ValueError("tasas OFDM inválidas")
    return ht, rates


class Evidence:
    def __init__(self, peer, local):
        if peer in (local, CELL, BSSID):
            raise ValueError("dirección de par inválida")
        self.peer, self.local = peer, local
        self.ht, self.rates = b"", b""
        self.seen = {}

    def observe(self, sec, packet, wire):
        event = classify(packet, wire, self.peer, self.local)
        if not event or len(packet) != wire:
            return
        off, flags, _, _ = radio_header(packet)
        frame = packet[off:len(packet) - (4 if flags & 16 else 0)]
        if len(frame) < 24 or frame[22] & 15 or frame[1] & 0x44:
            return
        if event == "accion_awdl" and frame[30:31] == b"\x03":
            try:
                ht, rates = mif(frame[40:])
            except ValueError:
                self.seen.clear()
                self.ht, self.rates = b"", b""
                return
            if self.ht and (ht, rates) != (self.ht, self.rates):
                self.seen.clear()
            self.ht, self.rates = ht, rates
            self.seen["mif"] = sec
        elif event == "qos_unicast_awdl" and len(frame) > 26 and frame[24] & 15 < 8:
            self.seen["qos"] = sec
        elif event == "addba_request" and len(frame) == 33:
            params = int.from_bytes(frame[27:29], "little")
            if params & 2 and (params >> 2) & 15 < 8 and 1 <= params >> 6 <= 64:
                self.seen["addba"] = sec

    def request(self, now, simulate_mandatory=False, kernel_minimum=False,
                require_ht40_mcs7=False):
        for name, ttl in (("mif", 2), ("qos", 15), ("addba", 15)):
            if name not in self.seen or not 0 <= now - self.seen[name] < ttl:
                raise EvidenceExpired("falta evidencia reciente de " + name)
        if kernel_minimum and simulate_mandatory:
            raise ValueError("políticas de tasa incompatibles")
        if require_ht40_mcs7:
            cap = int.from_bytes(self.ht[2:4], "little")
            if not cap & 0x0002 or cap & 0x4000 or not self.ht[5] & 0x80:
                raise ValueError("el MIF del par no confirma HT40 y RX MCS7")
        rates = self.rates
        if not rates and simulate_mandatory:
            rates = MANDATORY
        if not rates and not kernel_minimum:
            raise ValueError("sin tasas OFDM anunciadas")
        return struct.pack("!B6s6sHBBB", 2 if rates else 3, CELL, self.peer, 5745,
                           len(self.ht), len(rates), 3) + self.ht + rates


def bind_once(parameter, expected, allowed):
    current = parameter.read_text().strip()
    if not current and allowed:
        parameter.write_text(expected)
        current = parameter.read_text().strip()
    if current != expected:
        raise ValueError("sesión del kernel no vinculada al par")


def apply_registration(path, parameter, binding, ev, args, selection):
    if selection is not None:
        try:
            revalidate(selection)
        except ConnectionRefusedError as exc:
            raise RegistrationPending("el endpoint TLS seleccionado rechazó la conexión (ECONNREFUSED)") from exc
    # El handshake y /peers pueden consumir la ventana de la captura.
    try:
        payload = ev.request(time.time(), args.simular_obligatorias, args.minimo_kernel,
                             args.require_ht40_mcs7)
    except EvidenceExpired as exc:
        raise RegistrationPending(str(exc)) from exc
    bind_once(parameter, binding, args.vincular)
    register(path, payload)


def capture_evidence(ev, packets, args, apply=None):
    result = {"modelo": args.modelo, "alta": False}
    next_attempt = 0.0
    pending = None
    for ns, packet, wire in packets:
        ev.observe(ns / 1e9, packet, wire)
        try:
            payload = ev.request(time.time(), args.simular_obligatorias, args.minimo_kernel,
                                 args.require_ht40_mcs7)
        except ValueError as exc:
            result["estado"] = str(exc)
            continue
        if apply is not None:
            if time.monotonic() < next_attempt:
                continue
            try:
                apply()
            except RegistrationPending as exc:
                if str(exc) != pending:
                    print(f"Alta BA pendiente: {exc}; continúa la captura.", file=sys.stderr, flush=True)
                pending = str(exc)
                next_attempt = time.monotonic() + REVALIDATION_INTERVAL
                continue
            result["alta"] = True
        result["estado"] = f"solicitud v{payload[0]} validada en memoria"
        result["bytes"] = len(payload)
        if args.require_ht40_mcs7:
            result["ht40_mcs7_confirmado"] = True
        break
    if pending is not None and not result["alta"]:
        result["revalidacion_pendiente"] = pending
        result.setdefault("estado", "captura válida sin revalidación simultánea")
    result.setdefault("estado", "sin observaciones")
    result.update(evidencia=sorted(ev.seen), tasas_anunciadas=list(ev.rates),
                  ht_bytes=len(ev.ht), simulacion_obligatorias=args.simular_obligatorias)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--modelo", required=True, choices=MODELS)
    cli.add_argument("--peer", required=True, type=parse_mac)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--simular-obligatorias", action="store_true")
    mode.add_argument("--apply", action="store_true")
    cli.add_argument("--minimo-kernel", action="store_true",
                     help="si faltan tasas, pedir al kernel su mínimo obligatorio de 5 GHz (v3)")
    cli.add_argument("--vincular", action="store_true",
                     help="vincular una sola vez si el parámetro del módulo está vacío")
    cli.add_argument("--seleccion-ba", type=Path, help="selección TLS privada de esta invocación")
    cli.add_argument("--require-ht40-mcs7", action="store_true",
                     help="exigir HT40 y RX MCS7 en el MIF reciente del par")
    args = cli.parse_args()
    if args.vincular and not args.apply:
        cli.error("--vincular requiere --apply")
    if args.minimo_kernel and args.simular_obligatorias:
        cli.error("selecciona una sola política de tasas")
    if args.seleccion_ba and not args.apply:
        cli.error("--seleccion-ba requiere --apply")
    selection = json.loads(args.seleccion_ba.read_text()) if args.seleccion_ba else None
    net = Path("/sys/class/net")
    local = parse_mac((net / "mon0/address").read_text().strip())
    if args.seleccion_ba and (selection["mac"] != args.peer.hex(":") or
            selection["identity"]["links"]["mon0"]["mac"] != local.hex(":")):
        cli.error("la captura no corresponde al par TLS seleccionado")
    ev = Evidence(args.peer, local)

    def apply():
        phy = (net / "awdlibss0/phy80211").resolve(strict=True)
        if phy != (net / "mon0/phy80211").resolve(strict=True) or local != parse_mac(
                (net / "awdlibss0/address").read_text().strip()):
            raise ValueError("la identidad de la USB ha cambiado")
        if selection is not None and selection["identity"]["phy"] != str(phy):
            raise ValueError("la PHY cambió desde la selección TLS")
        path = DEBUGFS / phy.name / "netdev:awdlibss0/ibss_sta_register"
        if not path.is_file():
            raise ValueError("registro experimental no disponible")
        apply_registration(path, Path("/sys/module/mac80211/parameters/ibss_tx_ba"),
                           f"{phy.name}/awdlibss0/{args.peer.hex(':')}/3/{BSSID.hex(':')}",
                           ev, args, selection)

    try:
        result = capture_evidence(ev, records(sys.stdin.buffer, nanoseconds=True), args,
                                  apply if args.apply else None)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        cli.exit(1, f"Alta BA: {exc}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
