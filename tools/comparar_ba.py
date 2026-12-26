#!/usr/bin/env python3
"""Compara dos journals del ensayo BA sin atribuir pérdidas ni conservar líneas crudas."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys


MARCA_FILIN = "BA filin:"
MARCA_RESTAURACION = "Restauración terminada; sin cambios persistentes."
MARCA_INCOMPLETA = "Restauración incompleta"
SNAPSHOT = re.compile(r"^BA rtw88 \(([^()\s]+)\):$")
CONTADOR = re.compile(r"^([a-z][a-z0-9_]*) ([0-9]+)$")
INVOCACION = re.compile(r"^[0-9a-f]{32}$")
CLAVES_ERROR = (
    "would_block", "enobufs", "enomem", "interrupted",
    "device_unavailable", "emsgsize", "short_write", "other",
)
CLAVES_POLLOUT = ("useful", "would_block", "awdl", "other", "dropped")
CAUSAS = ("would_block", "awdl", "other")
LIMITACIONES = (
    "Comparación observacional de dos ejecuciones; las diferencias no permiten "
    "atribuir causalidad ni demostrar mejora por sí solas.",
    "Los contadores BA pertenecen a la ventana de filin, que puede no coincidir "
    "con los segundos HTTP confirmados; no descomponer la espera sobre la "
    "duración HTTP.",
    "would_block mide contrapresión local del socket; no cuenta retransmisiones "
    "por aire ni pérdidas aguas abajo.",
    "pollout_wakes solo se incrementa con el experimento POLLOUT QoS activo; "
    "menos intentos o más despertares sin menor espera y mejor caudal no "
    "prueban una mejora de la transferencia.",
    "El delta de phy_report_collisions es un contador agregado del driver y no "
    "identifica tramas ni pérdidas de la transferencia.",
    "El análisis no verifica HTTP 200 ni la integridad del archivo; la ausencia "
    "de errores en estas métricas no demuestra que no hubiera pérdidas.",
)


def _no_negativo(valor):
    return type(valor) is int and valor >= 0


def _validar_metricas(datos):
    if not isinstance(datos, dict):
        raise ValueError("métricas BA inválidas")
    for clave in (
        "prepared", "prepared_bytes", "socket_accepted",
        "socket_accepted_bytes", "dropped", "unfinished", "send_errors",
    ):
        if not _no_negativo(datos.get(clave)):
            raise ValueError("métricas BA incompletas o inválidas")
    if datos["socket_accepted"] <= 0:
        raise ValueError("métricas BA sin tramas aceptadas")
    if (datos["socket_accepted"] + datos["dropped"] + datos["unfinished"]
            != datos["prepared"]):
        raise ValueError("métricas BA inconsistentes")
    if datos["socket_accepted_bytes"] > datos["prepared_bytes"]:
        raise ValueError("métricas BA inconsistentes")

    clases = datos.get("send_error_classes")
    if (not isinstance(clases, dict)
            or set(clases) != set(CLAVES_ERROR)
            or not all(_no_negativo(valor) for valor in clases.values())):
        raise ValueError("métricas BA incompletas o inválidas")
    if sum(clases.values()) != datos["send_errors"]:
        raise ValueError("métricas BA inconsistentes")

    wakes = datos.get("pollout_wakes")
    if (not isinstance(wakes, dict)
            or set(wakes) != set(CLAVES_POLLOUT)
            or not all(_no_negativo(valor) for valor in wakes.values())):
        raise ValueError("métricas BA incompletas o inválidas")

    hold = datos.get("hold_time")
    if not isinstance(hold, dict) or not _no_negativo(hold.get("sum_us")):
        raise ValueError("métricas BA incompletas o inválidas")
    por_causa = datos.get("hold_time_by_cause")
    if not isinstance(por_causa, dict) or set(por_causa) != set(CAUSAS):
        raise ValueError("métricas BA incompletas o inválidas")
    suma_causas = 0
    for causa in CAUSAS:
        item = por_causa[causa]
        if not isinstance(item, dict) or not _no_negativo(item.get("sum_us")):
            raise ValueError("métricas BA incompletas o inválidas")
        suma_causas += item["sum_us"]
    if suma_causas != hold["sum_us"]:
        raise ValueError("métricas BA inconsistentes")

    return {
        "prepared": datos["prepared"],
        "prepared_bytes": datos["prepared_bytes"],
        "socket_accepted": datos["socket_accepted"],
        "socket_accepted_bytes": datos["socket_accepted_bytes"],
        "dropped": datos["dropped"],
        "unfinished": datos["unfinished"],
        "send_errors": datos["send_errors"],
        "send_error_classes": {clave: clases[clave] for clave in CLAVES_ERROR},
        "pollout_wakes": {clave: wakes[clave] for clave in CLAVES_POLLOUT},
        "hold_time": {"sum_us": hold["sum_us"]},
        "hold_time_by_cause": {
            causa: {"sum_us": por_causa[causa]["sum_us"]}
            for causa in CAUSAS
        },
    }


def _cargar_json(texto):
    def rechazar(_):
        raise ValueError

    try:
        return json.loads(texto, parse_constant=rechazar)
    except (ValueError, TypeError):
        raise ValueError("métricas BA inválidas") from None


def _instantaneas(lineas):
    salida = []
    actual = None
    for linea in lineas:
        limpia = linea.strip()
        coincidencia = SNAPSHOT.match(limpia)
        if coincidencia:
            if actual is not None:
                salida.append(actual)
            actual = {"phy": coincidencia.group(1), "valores": {}}
            continue
        if actual is None:
            continue
        contador = CONTADOR.match(limpia)
        if contador:
            clave = contador.group(1)
            if clave in actual["valores"]:
                raise ValueError("instantánea BA inválida")
            actual["valores"][clave] = int(contador.group(2))
        else:
            salida.append(actual)
            actual = None
    if actual is not None:
        salida.append(actual)
    return salida


def _colisiones(instantaneas):
    if len(instantaneas) < 2:
        raise ValueError("instantáneas BA insuficientes")
    phy = instantaneas[0]["phy"]
    anterior = None
    for instantanea in instantaneas:
        if instantanea["phy"] != phy:
            raise ValueError("instantáneas BA de PHY distintas")
        valor = instantanea["valores"].get("phy_report_collisions")
        if not _no_negativo(valor):
            raise ValueError("instantánea BA incompleta")
        if anterior is not None and valor < anterior:
            raise ValueError("contador BA decreciente")
        anterior = valor
    return (instantaneas[-1]["valores"]["phy_report_collisions"]
            - instantaneas[0]["valores"]["phy_report_collisions"])


USB_RELEASE = (
    "usb_release_selected", "usb_released", "usb_release_err", "usb_sock_owned",
    "usb_sock_truesize", "usb_submit_err", "usb_complete_err", "desc",
    "ht40_selected", "ht40_desc_ok", "ht40_desc_mismatch", "spe_rpt", "report_queued",
)


def _retiro_usb(instantaneas):
    # Prior probes lack these keys. Never interpret an absent counter as zero.
    filas = [i["valores"] for i in instantaneas]
    if not any(any(k in fila for k in USB_RELEASE[:5]) for fila in filas):
        return None
    delta = {}
    campos = USB_RELEASE
    if any("sgi40_eligible" in fila for fila in filas):
        campos += ("sgi40_eligible", "sgi40_skip_caps", "sgi40_selected",
                   "sgi40_desc_ok", "sgi40_desc_mismatch", "desc_short_gi")
    for k in campos:
        valores = [fila.get(k) for fila in filas]
        if not all(_no_negativo(n) for n in valores) or valores != sorted(valores):
            raise ValueError("contadores USB incompletos o decrecientes")
        delta[k] = valores[-1] - valores[0]
    # A difference is a diagnostic, not necessarily a lost MPDU. The
    # readings are non-atomic and a submission can fail before the callback.
    delta["sin_callback"] = (delta["usb_release_selected"] - delta["usb_released"]
                             - delta["usb_release_err"])
    delta["truesize_medio"] = (round(delta["usb_sock_truesize"] / delta["usb_sock_owned"], 1)
                               if delta["usb_sock_owned"] else None)
    return delta


def analizar_journal(texto):
    if not isinstance(texto, str):
        raise ValueError("journal BA inválido")
    if MARCA_INCOMPLETA in texto:
        raise ValueError("restauración BA incompleta")
    if MARCA_RESTAURACION not in texto:
        raise ValueError("restauración BA no terminada")

    lineas = texto.splitlines()
    filins = []
    for linea in lineas:
        posicion = linea.find(MARCA_FILIN)
        if posicion < 0:
            continue
        resto = linea[posicion + len(MARCA_FILIN):].strip()
        if resto.startswith("{"):
            filins.append(resto)
    if len(filins) != 1:
        raise ValueError("métricas BA ausentes o duplicadas")

    metricas = _validar_metricas(_cargar_json(filins[0]))
    snapshots = _instantaneas(lineas)
    datos = {"metricas": metricas, "colisiones_delta": _colisiones(snapshots)}
    retiro = _retiro_usb(snapshots)
    if retiro is not None:
        datos["retiro_usb"] = retiro
    return datos


def resumir(texto, bytes_http, segundos_http):
    if type(bytes_http) is not int or bytes_http <= 0:
        raise ValueError("bytes HTTP inválidos")
    if (type(segundos_http) not in (int, float)
            or isinstance(segundos_http, bool)
            or not math.isfinite(segundos_http)
            or segundos_http <= 0):
        raise ValueError("segundos HTTP inválidos")

    datos = analizar_journal(texto)
    metricas = datos["metricas"]
    would_block = metricas["send_error_classes"]["would_block"]
    aceptadas = metricas["socket_accepted"]
    retenciones = {
        causa: round(
            metricas["hold_time_by_cause"][causa]["sum_us"] / 1_000_000, 6
        )
        for causa in CAUSAS
    }
    return {
        "caudal_MB_s": round(
            bytes_http / segundos_http / 1_000_000, 6
        ),
        "bytes_http": bytes_http,
        "segundos_http": segundos_http,
        "would_block": would_block,
        "socket_accepted": aceptadas,
        "would_block_por_aceptada": round(would_block / aceptadas, 6),
        "retenciones_por_causa_s": retenciones,
        "despertares_utiles_pollout": metricas["pollout_wakes"]["useful"],
        "colisiones_delta": datos["colisiones_delta"],
        **({"retiro_usb": datos["retiro_usb"]} if "retiro_usb" in datos else {}),
    }


def comparar(control, variante):
    retenciones = {
        causa: round(
            variante["retenciones_por_causa_s"][causa]
            - control["retenciones_por_causa_s"][causa],
            6,
        )
        for causa in CAUSAS
    }
    return {
        "tipo": "comparacion_observacional_sin_atribucion_de_perdidas",
        "control": control,
        "variante": variante,
        "delta_variante_menos_control": {
            "caudal_MB_s": round(
                variante["caudal_MB_s"] - control["caudal_MB_s"], 6
            ),
            "bytes_http": variante["bytes_http"] - control["bytes_http"],
            "segundos_http": round(
                variante["segundos_http"] - control["segundos_http"], 6
            ),
            "would_block": variante["would_block"] - control["would_block"],
            "socket_accepted": (
                variante["socket_accepted"] - control["socket_accepted"]
            ),
            "would_block_por_aceptada": round(
                variante["would_block_por_aceptada"]
                - control["would_block_por_aceptada"],
                6,
            ),
            "retenciones_por_causa_s": retenciones,
            "despertares_utiles_pollout": (
                variante["despertares_utiles_pollout"]
                - control["despertares_utiles_pollout"]
            ),
            "colisiones_delta": (
                variante["colisiones_delta"] - control["colisiones_delta"]
            ),
        },
        "limitaciones": list(LIMITACIONES),
    }


def leer_journal(invocacion):
    if not isinstance(invocacion, str) or not INVOCACION.fullmatch(invocacion):
        raise ValueError("invocación inválida")
    orden = [
        "journalctl",
        f"_SYSTEMD_INVOCATION_ID={invocacion}",
        "-o", "cat", "--no-pager",
    ]
    try:
        resultado = subprocess.run(
            orden, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30,
            env={**os.environ, "LC_ALL": "C"}, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise ValueError("journal no disponible") from None
    if resultado.returncode:
        raise ValueError("journal no disponible")
    return resultado.stdout


def leer_entrada(ruta):
    try:
        if ruta == "-":
            return sys.stdin.read()
        return Path(ruta).read_text(encoding="utf-8", errors="replace")
    except (OSError, UnicodeError):
        raise ValueError("entrada no disponible") from None


class Argumentos(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Argumentos o entrada no válidos. Usa --help.\n")


def _invocacion(texto):
    if not INVOCACION.fullmatch(texto):
        raise argparse.ArgumentTypeError("invocación")
    return texto


def _bytes_positivos(texto):
    try:
        valor = int(texto, 10)
    except ValueError:
        raise argparse.ArgumentTypeError("bytes") from None
    if valor <= 0:
        raise argparse.ArgumentTypeError("bytes")
    return valor


def _segundos_positivos(texto):
    try:
        valor = float(texto)
    except ValueError:
        raise argparse.ArgumentTypeError("segundos") from None
    if not math.isfinite(valor) or valor <= 0:
        raise argparse.ArgumentTypeError("segundos")
    return valor


def main(argv=None):
    parser = Argumentos(
        prog="comparar_ba.py", allow_abbrev=False,
        description=(
            "Comparación offline y anónima de dos journals del ensayo BA; "
            "no cambia el sistema."
        ),
    )
    parser.add_argument("--control", required=True, type=_invocacion,
                        help="ID de invocación de 32 hex del control")
    parser.add_argument("--variante", required=True, type=_invocacion,
                        help="ID de invocación de 32 hex de la variante")
    parser.add_argument("--bytes-control", required=True,
                        type=_bytes_positivos,
                        help="bytes HTTP confirmados del control")
    parser.add_argument("--segundos-control", required=True,
                        type=_segundos_positivos,
                        help="segundos HTTP confirmados del control")
    parser.add_argument("--bytes-variante", required=True,
                        type=_bytes_positivos,
                        help="bytes HTTP confirmados de la variante")
    parser.add_argument("--segundos-variante", required=True,
                        type=_segundos_positivos,
                        help="segundos HTTP confirmados de la variante")
    parser.add_argument(
        "--entrada-control", "--journal-control",
        dest="entrada_control",
        help="journal guardado del control o - para stdin",
    )
    parser.add_argument(
        "--entrada-variante", "--journal-variante",
        dest="entrada_variante",
        help="journal guardado de la variante o - para stdin",
    )
    args = parser.parse_args(argv)

    try:
        if args.control == args.variante:
            raise ValueError("las invocaciones deben ser distintas")
        if args.entrada_control == "-" and args.entrada_variante == "-":
            raise ValueError("entrada estándar duplicada")
        texto_control = (
            leer_journal(args.control)
            if args.entrada_control is None
            else leer_entrada(args.entrada_control)
        )
        texto_variante = (
            leer_journal(args.variante)
            if args.entrada_variante is None
            else leer_entrada(args.entrada_variante)
        )
        control = resumir(
            texto_control, args.bytes_control, args.segundos_control
        )
        variante = resumir(
            texto_variante, args.bytes_variante, args.segundos_variante
        )
        resultado = comparar(control, variante)
    except ValueError as error:
        parser.error(str(error))

    print(json.dumps(resultado, ensure_ascii=False, allow_nan=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
