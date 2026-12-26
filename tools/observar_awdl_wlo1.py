#!/usr/bin/env python3
"""Observador pasivo optativo desde el PHY de wlo1, independiente de la USB AWDL."""

import argparse
import collections
import contextlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys

if __package__:
    _tools_dir = str(Path(__file__).resolve().parent)
    sys.path.insert(0, _tools_dir)
    try:
        from medir_aire import BSSID, records
        from medir_ba import TxBa
    finally:
        sys.path.remove(_tools_dir)
else:
    from medir_aire import BSSID, records
    from medir_ba import TxBa


INTERFAZ_OBSERVADORA = "wlo1"
INTERFAZ_USB = "awdlibss0"
INTERFAZ_USB_MONITOR = "mon0"
MONITOR_TEMPORAL = "hytmonwlo1"
FRECUENCIA_AWDL = 5745
CANAL_AWDL = 149
BSSID_IBSS = bytes.fromhex("022500ff9473")
MAC_TEXTO = re.compile(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}")
INTERFAZ_TEXTO = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}")
CANAL_TEXTO = re.compile(
    r"channel\s+(\d+)\s+\((\d+)\s+MHz\),\s*"
    r"width:\s*(\d+)\s+MHz(?:,\s*center1:\s*(\d+)\s+MHz)?"
)

CLAVES_BA = (
    "tx_qos",
    "tx_ampdu_multi",
    "rx_compressed_ba",
    "rx_compressed_ba_qos_match",
    "tx_ampdu_ba_match",
    "tx_ampdu_ba_after_addba",
    "tx_addba_request",
    "rx_addba_unmatched",
    "rx_addba_success",
    "rx_addba_rejected_or_invalid",
    "tx_delba",
    "rx_delba",
)

LIMITACIONES = (
    "Captura pasiva desde otro PHY; no guarda pcap, cargas ni direcciones. "
    "Los recuentos dependen de las pérdidas de captura y de lo que exponga el radiotap.",
    "La ausencia de AMPDU_STATUS en radiotap se informa como desconocido; "
    "no demuestra que la trama no fuera parte de un A-MPDU.",
    "No observar un Block Ack no demuestra que no exista; solo no hubo evidencia observable.",
    "MCS, ancho, GI y Retry son metadatos radiotap del observador; no confirman "
    "entrega, corrección ni rendimiento de la transferencia.",
    "tx_ampdu_multi y tx_ampdu_ba_match dependen de referencias radiotap y del "
    "bitmap del Block Ack; no son una tasa de éxito ni cuentan pérdidas.",
    "rx_compressed_ba_qos_match no exige AMPDU_STATUS ni confirma un A-MPDU: "
    "solo cuenta Block Acks comprimidos del receptor cuyo bitmap cubre al menos "
    "dos secuencias QoS distintas observadas antes, en la misma ventana acotada.",
)

RADIOTAP_LAYOUT = (
    (8, 8),
    (1, 1),
    (1, 1),
    (2, 4),
    (2, 2),
    (1, 1),
    (1, 1),
    (2, 2),
    (2, 2),
    (2, 2),
    (1, 1),
    (1, 1),
    (1, 1),
    (1, 1),
    (2, 2),
    (2, 2),
    (1, 1),
    (1, 1),
    (4, 8),
    (1, 3),
    (4, 8),
    (2, 12),
    (8, 12),
)


class ObservacionError(RuntimeError):
    pass


class Argumentos(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Argumentos no válidos. Usa --help.\n")


def parse_mac(valor):
    if not isinstance(valor, str):
        raise ValueError("MAC inválida")
    texto = valor.strip()
    if not MAC_TEXTO.fullmatch(texto):
        raise ValueError("MAC inválida")
    mac = bytes.fromhex(texto.replace(":", ""))
    if not any(mac) or mac[0] & 1:
        raise ValueError("MAC inválida")
    return mac


def formatear_mac(mac):
    return ":".join(f"{octeto:02x}" for octeto in mac)


def validar_interfaz(nombre):
    if not isinstance(nombre, str) or not INTERFAZ_TEXTO.fullmatch(nombre):
        raise ObservacionError("Nombre de interfaz inválido")
    return nombre


def ejecutar(argv, timeout=3):
    try:
        resultado = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env={**os.environ, "LC_ALL": "C"},
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise ObservacionError(f"No se pudo ejecutar {argv[0]}") from None
    return resultado.returncode, resultado.stdout, resultado.stderr


def existe_interfaz(nombre, net=Path("/sys/class/net")):
    return (net / nombre).exists()


def resolver_phy(interfaz, net=Path("/sys/class/net")):
    validar_interfaz(interfaz)
    try:
        return (net / interfaz / "phy80211").resolve(strict=True)
    except (OSError, RuntimeError):
        raise ObservacionError("No se pudo resolver el PHY de las interfaces esperadas") from None


def leer_mac(interfaz, net=Path("/sys/class/net")):
    validar_interfaz(interfaz)
    try:
        valor = (net / interfaz / "address").read_text(encoding="ascii").strip()
        return parse_mac(valor)
    except (OSError, UnicodeError, ValueError):
        raise ObservacionError("No se pudo leer una MAC local válida") from None


def info_interfaz(interfaz):
    codigo, salida, _ = ejecutar(["iw", "dev", interfaz, "info"])
    if codigo:
        raise ObservacionError(f"No se pudo consultar {interfaz} con iw")
    return salida


def canal_de_info(texto):
    coincidencias = CANAL_TEXTO.findall(texto)
    if len(coincidencias) != 1:
        raise ObservacionError("Canal no reconocido en la salida de iw")
    canal, frecuencia, ancho, centro = coincidencias[0]
    return {
        "primario": int(canal),
        "frecuencia_mhz": int(frecuencia),
        "ancho_mhz": int(ancho),
        "centro_mhz": int(centro) if centro else None,
    }


def verificar_canal(interfaz, texto, esperado):
    canal = canal_de_info(texto)
    if canal != esperado:
        raise ObservacionError(
            f"{interfaz} no está en el canal esperado ({esperado['primario']}/"
            f"{esperado['ancho_mhz']} MHz)"
        )
    return canal


def ruta_por(interfaz):
    codigo, salida, _ = ejecutar(["ip", "-4", "route", "get", "1.1.1.1"])
    return codigo == 0 and re.search(rf"\bdev\s+{re.escape(interfaz)}\b", salida) is not None


def leer_peer(peer_archivo=None, peer_stdin=False):
    if bool(peer_archivo) == bool(peer_stdin):
        raise ObservacionError("Indica una sola fuente para la MAC del par")
    try:
        if peer_stdin:
            if sys.stdin.isatty():
                raise ObservacionError("stdin interactivo; canaliza la MAC del par")
            texto = sys.stdin.readline(66)
        else:
            with Path(peer_archivo).open("r", encoding="ascii") as entrada:
                texto = entrada.readline(66)
        if "\n" not in texto and len(texto) > 65:
            raise ValueError("línea demasiado larga")
        return parse_mac(texto)
    except ObservacionError:
        raise
    except (OSError, UnicodeError, ValueError):
        raise ObservacionError("No se pudo leer una MAC de par válida") from None


def verificar_preflight(peer, monitor=MONITOR_TEMPORAL, *, ancho_usb=40):
    if ancho_usb not in (40, 80):
        raise ObservacionError("Ancho USB no válido")
    validar_interfaz(monitor)
    if monitor in {INTERFAZ_OBSERVADORA, INTERFAZ_USB, INTERFAZ_USB_MONITOR}:
        raise ObservacionError("El nombre del monitor temporal no es válido")
    if existe_interfaz(monitor):
        raise ObservacionError("El monitor temporal ya existe; no se toca una interfaz ajena")

    phy_observador = resolver_phy(INTERFAZ_OBSERVADORA)
    phy_usb = resolver_phy(INTERFAZ_USB)
    phy_usb_monitor = resolver_phy(INTERFAZ_USB_MONITOR)
    if phy_usb != phy_usb_monitor:
        raise ObservacionError("awdlibss0 y mon0 no comparten PHY")
    if phy_observador == phy_usb:
        raise ObservacionError("El PHY de wlo1 coincide con el de la USB; se requiere un PHY separado")
    if not ruta_por(INTERFAZ_OBSERVADORA):
        raise ObservacionError("La ruta IPv4 principal no sale por wlo1")

    info_observador = info_interfaz(INTERFAZ_OBSERVADORA)
    if not re.search(r"(?m)^\s*type\s+managed\s*$", info_observador):
        raise ObservacionError("wlo1 no figura como interfaz managed")
    canal_observador = verificar_canal(
        INTERFAZ_OBSERVADORA,
        info_observador,
        {"primario": CANAL_AWDL, "frecuencia_mhz": FRECUENCIA_AWDL,
         "ancho_mhz": 80, "centro_mhz": 5775},
    )

    info_usb = info_interfaz(INTERFAZ_USB)
    if not re.search(r"(?m)^\s*type\s+IBSS\s*$", info_usb):
        raise ObservacionError("awdlibss0 no figura como interfaz IBSS")
    canal_usb = verificar_canal(
        INTERFAZ_USB,
        info_usb,
        {"primario": CANAL_AWDL, "frecuencia_mhz": FRECUENCIA_AWDL,
         "ancho_mhz": ancho_usb, "centro_mhz": 5755 if ancho_usb == 40 else 5775},
    )

    local = leer_mac(INTERFAZ_USB)
    local_monitor = leer_mac(INTERFAZ_USB_MONITOR)
    if local != local_monitor:
        raise ObservacionError("awdlibss0 y mon0 no comparten MAC")
    if peer == local or peer in (BSSID, BSSID_IBSS):
        raise ObservacionError("La MAC del par no corresponde al enlace AWDL propio")

    return {
        "phy_observador": phy_observador.name,
        "phy_observador_path": phy_observador,
        "phy_usb": phy_usb.name,
        "local": local,
        "peer": peer,
        "canal_observador": canal_observador,
        "canal_usb": canal_usb,
        "monitor": monitor,
    }


def agregar_monitor(phy, monitor):
    codigo, _, _ = ejecutar([
        "iw", "phy", phy, "interface", "add", monitor,
        "type", "monitor", "flags", "control", "otherbss",
    ])
    if codigo:
        raise ObservacionError("No se pudo crear el monitor software temporal")


def levantar_monitor(monitor):
    codigo, _, _ = ejecutar(["ip", "link", "set", monitor, "up"])
    if codigo:
        raise ObservacionError("No se pudo levantar el monitor software temporal")


def eliminar_monitor(monitor):
    if not existe_interfaz(monitor):
        return
    ejecutar(["iw", "dev", monitor, "del"])
    if existe_interfaz(monitor):
        raise ObservacionError("No se pudo retirar el monitor software temporal")


def verificar_monitor(monitor, contexto):
    if not existe_interfaz(monitor):
        raise ObservacionError("El monitor temporal no apareció")
    if resolver_phy(monitor) != contexto["phy_observador_path"]:
        raise ObservacionError("El monitor temporal no quedó en el PHY de wlo1")
    info = info_interfaz(monitor)
    if not re.search(r"(?m)^\s*type\s+monitor\s*$", info):
        raise ObservacionError("La interfaz temporal no es de tipo monitor")
    if not ruta_por(INTERFAZ_OBSERVADORA):
        raise ObservacionError("La ruta por wlo1 cambió al crear el monitor")
    verificar_canal(
        INTERFAZ_OBSERVADORA, info_interfaz(INTERFAZ_OBSERVADORA),
        {"primario": CANAL_AWDL, "frecuencia_mhz": FRECUENCIA_AWDL,
         "ancho_mhz": 80, "centro_mhz": 5775},
    )
    verificar_canal(
        INTERFAZ_USB, info_interfaz(INTERFAZ_USB),
        contexto["canal_usb"],
    )


def _alinear(desplazamiento, alineacion):
    return (desplazamiento + alineacion - 1) // alineacion * alineacion


def parse_radiotap(packet):
    if len(packet) < 8 or packet[0] != 0:
        return None
    longitud = int.from_bytes(packet[2:4], "little")
    if longitud < 8 or longitud > len(packet):
        return None
    desplazamiento = 4
    presentes = []
    while True:
        if desplazamiento + 4 > longitud:
            return None
        palabra = int.from_bytes(packet[desplazamiento:desplazamiento + 4], "little")
        presentes.append(palabra)
        desplazamiento += 4
        if not palabra & (1 << 31):
            break
    if not presentes:
        return None

    radio = {
        "flags": None,
        "frecuencia_mhz": None,
        "legacy_mbps": None,
        "ht_mcs": None,
        "vht_mcs": None,
        "vht_nss": None,
        "width_mhz": None,
        "short_gi": None,
        "ampdu_status": "desconocido",
        "ampdu_present": False,
        "ampdu_ref": None,
    }
    palabra = presentes[0]
    for bit in range(min(23, 31)):
        if not palabra & (1 << bit):
            continue
        if bit >= len(RADIOTAP_LAYOUT):
            break
        alineacion, tamano = RADIOTAP_LAYOUT[bit]
        desplazamiento = _alinear(desplazamiento, alineacion)
        if desplazamiento + tamano > longitud:
            return None
        campo = packet[desplazamiento:desplazamiento + tamano]
        if bit == 1:
            radio["flags"] = campo[0]
        elif bit == 2:
            if campo[0]:
                radio["legacy_mbps"] = campo[0] / 2
        elif bit == 3:
            radio["frecuencia_mhz"] = int.from_bytes(campo[:2], "little")
        elif bit == 19:
            conocido = campo[0]
            banderas = campo[1]
            radio["ht_mcs"] = campo[2] if conocido & 0x02 else None
            if conocido & 0x01:
                radio["width_mhz"] = 40 if banderas & 0x03 == 1 else 20
            if conocido & 0x04:
                radio["short_gi"] = bool(banderas & 0x04)
        elif bit == 20:
            radio["ampdu_status"] = "presente"
            radio["ampdu_present"] = True
            radio["ampdu_ref"] = int.from_bytes(campo[:4], "little")
        elif bit == 21:
            conocido = int.from_bytes(campo[:2], "little")
            mcs = campo[4] >> 4
            nss = campo[4] & 0x0F
            valido = 1 <= nss <= 8 and mcs <= 9
            radio["ht_mcs"] = None
            radio["vht_mcs"] = mcs if valido else None
            radio["vht_nss"] = nss if valido else None
            radio["short_gi"] = bool(campo[2] & 0x04) if conocido & 0x04 else None
            if conocido & 0x40:
                codigo = campo[3]
                if codigo in (0, 2, 3, 7, 8, 9, 10, 18, 19, 20, 21, 22, 23, 24, 25):
                    radio["width_mhz"] = 20
                elif codigo in (1, 5, 6, 14, 15, 16, 17):
                    radio["width_mhz"] = 40
                elif codigo in (4, 12, 13):
                    radio["width_mhz"] = 80
                elif codigo == 11:
                    radio["width_mhz"] = 160
                else:
                    radio["width_mhz"] = None
        desplazamiento += tamano
    return radio, longitud


def clasificar_enlace(packet, wire_length, local, peer):
    decodificado = parse_radiotap(packet)
    if decodificado is None:
        return None
    radio, encabezado = decodificado
    flags = radio["flags"] or 0
    if flags & 0x40 or radio["frecuencia_mhz"] != FRECUENCIA_AWDL:
        return None
    frame = packet[encabezado:]
    if flags & 0x10 and len(packet) == wire_length:
        if len(frame) < 4:
            return None
        frame = frame[:-4]
    if len(frame) < 16:
        return None
    fc = int.from_bytes(frame[:2], "little")
    ra, ta = frame[4:10], frame[10:16]
    if ta == local and ra == peer:
        direccion = "usb_tx"
    elif ta == peer and ra == local:
        direccion = "usb_rx"
    else:
        return None
    if fc & 0x47FF == 0xD0 and len(frame) >= 26 and frame[16:22] == BSSID:
        tipo, tid = "accion", None
    elif fc & 0x47FF == 0x88 and len(frame) >= 26 and frame[16:22] == BSSID:
        tipo, tid = "datos_qos", frame[24] & 15
    elif fc & 0xFF == 0x94 and len(frame) == 28:
        tipo, tid = "block_ack", None
    else:
        return None
    return direccion, tipo, tid, radio, frame


def _tipo_tasa(radio):
    if radio["vht_mcs"] is not None:
        return "vht"
    if radio["ht_mcs"] is not None:
        return "ht"
    if radio["legacy_mbps"] is not None:
        return "legacy"
    return "desconocida"


class Analizador:
    def __init__(self, local, peer):
        self.local = local
        self.peer = peer
        self.txba = TxBa(local, peer)
        self.registros = 0
        self.combos = collections.Counter()
        self.por_direccion = collections.Counter()
        self.por_tipo = collections.Counter()
        self.ba_tramas = collections.Counter()

    def observar(self, stamp, packet, wire_length):
        self.registros += 1
        clasificado = clasificar_enlace(packet, wire_length, self.local, self.peer)
        if clasificado is None:
            return
        self.txba.observe(stamp, packet, wire_length)
        direccion, tipo, tid, radio, frame = clasificado
        self.por_direccion[direccion] += 1
        self.por_tipo[tipo] += 1
        if tipo == "block_ack":
            self.ba_tramas[direccion] += 1
        elif tipo == "datos_qos":
            retry = bool(frame[1] & 0x08)
            tasa = _tipo_tasa(radio)
            mcs = radio["vht_mcs"] if tasa == "vht" else (
                radio["ht_mcs"] if tasa == "ht" else None)
            nss = radio["vht_nss"] if tasa == "vht" else None
            legacy = radio["legacy_mbps"] if tasa == "legacy" else None
            clave = (
                direccion, tid, tasa, mcs, nss, legacy,
                radio["width_mhz"], radio["short_gi"], retry,
                radio["ampdu_status"],
            )
            self.combos[clave] += 1

    def resultado(self, duracion):
        filas = []
        for clave, tramas in sorted(self.combos.items(), key=lambda item: str(item[0])):
            (direccion, tid, tasa, mcs, nss, legacy, ancho, gi,
             retry, ampdu) = clave
            filas.append({
                "direccion": direccion,
                "tid": tid,
                "tipo_tasa": tasa,
                "mcs": mcs,
                "nss": nss,
                "legacy_mbps": legacy,
                "ancho_mhz": ancho,
                "gi_corto": gi,
                "retry": retry,
                "ampdu_status": ampdu,
                "tramas": tramas,
            })
        total_qos = sum(fila["tramas"] for fila in filas)
        retry_si = sum(fila["tramas"] for fila in filas if fila["retry"])
        retry_no = total_qos - retry_si
        ampdu_presente = sum(
            fila["tramas"] for fila in filas if fila["ampdu_status"] == "presente"
        )
        ampdu_desconocido = total_qos - ampdu_presente
        intercambio = {
            clave: int(self.txba.counts.get(clave, 0)) for clave in CLAVES_BA
        }
        ba_tx = int(self.ba_tramas.get("usb_tx", 0))
        ba_rx = int(self.ba_tramas.get("usb_rx", 0))
        return {
            "tipo": "observacion_pasiva_independiente_wlo1",
            "ventana": {
                "duracion_solicitada_s": duracion,
                "registros_pcap": self.registros,
            },
            "verificacion": {
                "phy_observador": None,
                "phy_usb": None,
                "phy_separado": True,
                "ruta_por_wlo1": True,
                "canal_observador": None,
                "canal_usb": None,
                "monitor_temporal_retirado": True,
            },
            "tramas_enlace": {
                "total": sum(self.por_direccion.values()),
                "por_direccion": dict(self.por_direccion),
                "por_tipo": dict(self.por_tipo),
            },
            "datos_qos": {
                "total": total_qos,
                "retry": {
                    "no": retry_no,
                    "si": retry_si,
                    "pct": round(retry_si * 100 / total_qos, 2) if total_qos else None,
                },
                "ampdu_status": {
                    "presente": ampdu_presente,
                    "desconocido": ampdu_desconocido,
                },
                "por_combinacion": filas,
            },
            "block_ack": {
                "observado": (ba_tx + ba_rx) > 0,
                "acuse_hacia_usb_observado": ba_rx > 0,
                "tramas_ba": {"usb_tx": ba_tx, "usb_rx": ba_rx},
                "intercambio_tid3": intercambio,
            },
            "limitaciones": list(LIMITACIONES),
        }


def construir_filtro(local, peer):
    origen = formatear_mac(local)
    destino = formatear_mac(peer)
    tipos = "(wlan[0] = 0xd0 or wlan[0] = 0x88 or wlan[0] = 0x94)"
    return (
        f"((wlan addr1 {origen} and wlan addr2 {destino}) or "
        f"(wlan addr1 {destino} and wlan addr2 {origen})) and {tipos}"
    )


def _terminar_proceso(proceso):
    if proceso.poll() is not None:
        return
    try:
        os.killpg(proceso.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        try:
            proceso.terminate()
        except OSError:
            return
    try:
        proceso.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proceso.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            try:
                proceso.kill()
            except OSError:
                pass
        try:
            proceso.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass


def capturar_y_analizar(monitor, contexto, duracion):
    filtro = construir_filtro(contexto["local"], contexto["peer"])
    orden = [
        "timeout", "--foreground", "--signal=INT", "--kill-after=3s",
        f"{duracion}s", "tcpdump", "-i", monitor, "-y", "IEEE802_11_RADIO",
        "-U", "-s", "8192", "-w", "-", filtro,
    ]
    try:
        proceso = subprocess.Popen(
            orden,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        raise ObservacionError("No se pudo iniciar tcpdump") from None
    analizador = Analizador(contexto["local"], contexto["peer"])
    try:
        try:
            for stamp, packet, wire_length in records(proceso.stdout, nanoseconds=True):
                analizador.observar(stamp, packet, wire_length)
        except (ValueError, OSError):
            raise ObservacionError("La captura no produjo un pcap radiotap válido") from None
        try:
            codigo = proceso.wait(timeout=5)
        except subprocess.TimeoutExpired:
            raise ObservacionError("La captura no terminó tras cerrar la tubería") from None
        if codigo not in (0, 124, 130, 141, 143):
            raise ObservacionError(f"tcpdump terminó con código {codigo}")
    except BaseException:
        _terminar_proceso(proceso)
        raise
    resultado = analizador.resultado(duracion)
    resultado["verificacion"] = {
        "phy_observador": contexto["phy_observador"],
        "phy_usb": contexto["phy_usb"],
        "phy_separado": True,
        "ruta_por_wlo1": True,
        "canal_observador": contexto["canal_observador"],
        "canal_usb": contexto["canal_usb"],
        "monitor_temporal_retirado": True,
    }
    return resultado


@contextlib.contextmanager
def monitor_temporal(contexto):
    monitor = contexto["monitor"]
    agregar_monitor(contexto["phy_observador"], monitor)
    try:
        levantar_monitor(monitor)
        verificar_monitor(monitor, contexto)
        yield
    finally:
        eliminar_monitor(monitor)


def ejecutar_observacion(peer, duracion, monitor=MONITOR_TEMPORAL):
    contexto = verificar_preflight(peer, monitor)
    with monitor_temporal(contexto):
        return capturar_y_analizar(contexto["monitor"], contexto, duracion)


@contextlib.contextmanager
def _senal_terminacion():
    if not hasattr(signal, "SIGTERM"):
        yield
        return
    anterior = signal.getsignal(signal.SIGTERM)

    def manejar(_signum, _frame):
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, manejar)
        yield
    finally:
        signal.signal(signal.SIGTERM, anterior)


def duracion_valida(texto):
    if not re.fullmatch(r"[1-9][0-9]*", texto):
        raise argparse.ArgumentTypeError("duración inválida")
    valor = int(texto)
    if valor > 86400:
        raise argparse.ArgumentTypeError("duración inválida")
    return valor


def main(argv=None):
    parser = Argumentos(
        prog="observar_awdl_wlo1.py", allow_abbrev=False,
        description=(
            "Observación pasiva optativa desde el PHY de wlo1 en 149/80, "
            "con monitor software temporal y limpieza automática; no guarda capturas."
        ),
    )
    parser.add_argument("--duracion", type=duracion_valida, default=180,
                        help="segundos de captura (por defecto 180)")
    parser.add_argument("--monitor", default=MONITOR_TEMPORAL,
                        help="nombre del monitor software temporal")
    fuente = parser.add_mutually_exclusive_group(required=True)
    fuente.add_argument("--peer-archivo", type=Path,
                        help="archivo con la MAC unicast del par AWDL")
    fuente.add_argument("--peer-stdin", action="store_true",
                        help="leer la MAC del par de stdin no interactivo")
    args = parser.parse_args(argv)
    try:
        peer = leer_peer(args.peer_archivo, args.peer_stdin)
        with _senal_terminacion():
            resultado = ejecutar_observacion(peer, args.duracion, args.monitor)
    except KeyboardInterrupt:
        print("observar_awdl_wlo1: observación interrumpida; monitor retirado", file=sys.stderr)
        return 130
    except ObservacionError as exc:
        print(f"observar_awdl_wlo1: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
