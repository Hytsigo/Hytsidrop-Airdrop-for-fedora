#!/usr/bin/env python3
"""Comprobación offline, por carga, de TX BA local + /Upload en UNA evidencia.

Lee una sola entrada (journal guardado del ensayo y, si aplica, la salida
del emisor de esa misma invocación, pegadas en un único fichero o por
stdin). No usa sudo, radio, red ni journalctl, y no modifica nada.

Acredita solo estado local: una generación TX (mismo par/TID 3/cookie/
token) con bound, request, respuesta 0, ventana > 0 y operational con
retorno 0, sin stop/timeout posterior antes del fin de esa carga, y un
/Upload completado con HTTP 200 atribuible a esa misma carga. Nunca
demuestra agregación por aire: eso requiere la captura independiente
(`medir_ba.py`). Las respuestas ADDBA de filin (sentido iPhone -> PC)
no cuentan como TX.

Salida: 0 acreditado, 1 evidencia válida sin acreditar, 2 entrada inválida.
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


MAC = r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}"
INVOCACION = re.compile(r"^[0-9a-f]{32}$")
INVOC_ETIQUETA = re.compile(r"(?i)(?:invoc(?:ación|acion)|invocation)[^0-9a-fA-F]*([0-9a-f]{32})")
FASE = re.compile(
    r"awdl_tx_ba:.*?\bsta:(" + MAC + r")\s+tid:(\d+)\s+cookie:(\d+)\s+token:(\d+)"
    r"\s+phase:([a-z_]+)\s+value:(-?\d+)"
)
ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?")
JOURNAL_TS = re.compile(r"^(?:[A-Z][a-z]{2}\s+\d{1,2} |\d{4}-\d{2}-\d{2} )?(\d{2}):(\d{2}):(\d{2})")
MESES = {m: i + 1 for i, m in enumerate(
    ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"))}
BARRERA = ("Restauración terminada", "Restauración incompleta")
LIMITACIONES = (
    "Solo estado local del kernel/driver en esta invocación; no demuestra "
    "agregación por aire ni A-MPDU medida por un observador independiente.",
    "Una sola entrada y una sola invocación: no se correlacionan sesiones, "
    "sentidos ni cargas de evidencias distintas.",
    "La hora de pared, si ambas líneas la traen, debe respetar el orden; "
    "sin hora comparable manda el orden de líneas de la única entrada.",
    "Ausencia de operational en esta evidencia no descarta TX BA por aire.",
)


def _hora(linea):
    m = ISO.search(linea)
    if m:
        try:
            return datetime(*map(int, m.groups()), tzinfo=timezone.utc).timestamp()
        except ValueError:
            return None
    m = JOURNAL_TS.search(linea)
    if m:
        mes = MESES.get(linea[:3], 1) if linea[:3] in MESES else 1
        dia = 1
        d = re.match(r"[A-Z][a-z]{2}\s+(\d{1,2})", linea)
        if d:
            dia = int(d.group(1))
        try:
            return datetime(2000, mes, dia, *map(int, m.groups()),
                            tzinfo=timezone.utc).timestamp()
        except ValueError:
            return None
    return None


def _es_upload_ok(linea):
    if "/Upload" not in linea and "upload" not in linea.lower():
        return False
    low = linea.lower()
    if "200" in linea and ("/Upload" in linea or "upload" in low):
        if any(w in low for w in ("failed", "falló", "fallo", "timeout", "brokenpipe")):
            return False
        return bool(re.search(r"(?:\b200\b|status[:= ]*200)", low))
    return bool(re.search(r"(?i)upload (?:complete|completed|ok|terminad|completad)", linea))


def _es_upload_inicio(linea):
    if "/Upload" not in linea and not re.search(r"(?i)\bupload\b", linea):
        return False
    if _es_upload_ok(linea):
        return False
    low = linea.lower()
    if any(w in low for w in ("brokenpipe", "timeout", "failed", "falló")):
        return False
    return bool(re.search(r"(?i)(/upload|upload\b.*(?:inicio|empie|start|writing|written|bytes|pose|POST))", linea)) \
        or bool(re.search(r"(?i)\bPOST\b.*\/Upload", linea))


def _es_upload_fallo(linea):
    low = linea.lower()
    return "/upload" in low and any(
        w in low for w in ("brokenpipe", "failed", "falló", "timeout de escritura", "sin respuesta"))


def _segmentos(lineas):
    """[(inicio, fin_ok|None, fallida)] por carga, en orden de líneas."""
    cargas, actual = [], None
    for i, linea in enumerate(lineas):
        if _es_upload_fallo(linea) and actual is not None:
            actual[2] = True
            cargas.append(tuple(actual))
            actual = None
            continue
        if _es_upload_inicio(linea) and actual is None:
            actual = [i, None, False]
            continue
        if _es_upload_ok(linea):
            if actual is None:
                actual = [i, i, False]  # ok sin inicio previo en la entrada
            else:
                actual[1] = i
            cargas.append(tuple(actual))
            actual = None
    if actual is not None:
        cargas.append(tuple(actual))
    return cargas


def _cadenas(lineas, tid):
    """Generaciones TX completas: clave -> índices por fase (sin MAC en salida)."""
    gens = {}
    for i, linea in enumerate(lineas):
        m = FASE.search(linea)
        if not m or int(m.group(2)) != tid:
            continue
        clave = (m.group(1).lower(), int(m.group(2)), int(m.group(3)), int(m.group(4)))
        gens.setdefault(clave, []).append((i, m.group(5), int(m.group(6)), linea))
    return gens


def _completa(fases, idxs):
    """bound<request<response0<window>0<operational0, en ese orden."""
    orden = ["bound", "request", "response_status", "response_window", "operational"]
    pos = -1
    for fase in orden:
        hallado = None
        for (i, f, v, _l) in fases:
            if f == fase and i > pos:
                if fase == "response_window" and v <= 0:
                    continue
                if fase in ("response_status", "driver_start", "operational") and v != 0:
                    continue
                hallado = i
                break
        if hallado is None:
            return None
        pos = hallado
        idxs[fase] = hallado
    return idxs


def _barrera_entre(lineas, a, b):
    return any(any(m in linea for m in BARRERA) for linea in lineas[a:b])


def analizar(texto, invocacion=None, tid=3):
    if not isinstance(texto, str) or not texto.strip():
        raise ValueError("evidencia vacía")
    if type(tid) is not int or not 0 <= tid <= 15:
        raise ValueError("tid inválido")
    if invocacion is not None and not INVOCACION.fullmatch(invocacion):
        raise ValueError("invocación inválida")
    lineas = texto.splitlines()
    vistas = {m.group(1) for linea in lineas for m in INVOC_ETIQUETA.finditer(linea)}
    if len(vistas) > 1 or (invocacion and vistas and vistas != {invocacion}):
        raise ValueError("evidencia de invocaciones distintas")
    rx_sent = sum("ADDBA response sent" in l for l in lineas)
    invoca = invocacion or (next(iter(vistas)) if len(vistas) == 1 else None)
    cargas = _segmentos(lineas)
    gens = _cadenas(lineas, tid)
    horas = [_hora(l) for l in lineas]

    resultados = []
    for (ini, fin, fallida) in cargas:
        if fin is None:
            resultados.append({"upload": ini, "estado": "upload_incompleto",
                               "tx_operational_local": False})
            continue
        ok = False
        for fases in gens.values():
            idxs = {}
            if not _completa(fases, idxs):
                continue
            op = idxs["operational"]
            if op > fin:
                continue
            if _barrera_entre(lineas, op, fin + 1):
                continue
            if any(f in ("stop", "response_timeout") and op < i <= fin
                   for (i, f, _v, _l) in fases):
                continue
            # construction time
            if op < ini:
                # permitir BA ya operativo antes de POST /Upload solo si
                # sigue vivo (sin stop ni barrera) y a <=180 s si hay hora
                hops = (horas[ini], horas[op])
                if None not in hops and not 0 <= hops[0] - hops[1] <= 180:
                    continue
            if None not in (horas[op], horas[fin]) and horas[op] > horas[fin]:
                continue
            if None not in (horas[ini], horas[fin]) and horas[ini] > horas[fin]:
                continue
            ok = True
            break
        resultados.append({"upload": ini, "estado": "acreditado_local" if ok else "upload_sin_tx_operational",
                           "tx_operational_local": ok})
    hay_op = any(_completa(f, {}) for f in gens.values())

    if resultados and all(r["estado"] == "acreditado_local" for r in resultados):
        veredicto = "acreditado_local"
    elif any(r["estado"] == "acreditado_local" for r in resultados):
        veredicto = "parcial"  # por carga: alguna sí, otra no
    elif resultados and all(r["estado"] == "upload_incompleto" for r in resultados) and not hay_op:
        veredicto = "upload_incompleto"
    elif resultados and all(r["estado"] == "upload_sin_tx_operational" for r in resultados):
        # Incluye operational presente pero no vigente para esta carga
        # (stop/timeout/barrera o fuera de hora): nunca se le arrastra crédito.
        veredicto = "upload_sin_tx_operational"
    elif hay_op and not resultados:
        veredicto = "operacional_sin_upload"
    elif hay_op and any(r["estado"] == "upload_incompleto" for r in resultados):
        veredicto = "operacional_sin_upload_completado"
    elif resultados:
        veredicto = "sin_acreditar"
    else:
        veredicto = "sin_evidencia_upload"

    return {
        "veredicto": veredicto,
        "alcance": "estado local TX BA por carga en esta única invocación",
        "por_aire": "no_verificado",
        "invocacion_presente": invoca is not None,
        "tid": tid,
        "cargas": [{"estado": r["estado"], "tx_operational_local": r["tx_operational_local"]}
                   for r in resultados],
        "respuesta_addba_rx_filin": rx_sent,
        "limitaciones": list(LIMITACIONES),
    }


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


def main(argv=None):
    p = Argumentos(prog="check_ba_upload.py", allow_abbrev=False, description=(
        "Offline: acredita por carga TX_OPERATIONAL local + /Upload HTTP 200 "
        "en una sola evidencia; no demuestra agregación por aire."))
    p.add_argument("--entrada", default="-", help="fichero de evidencia única o - (stdin, defecto)")
    p.add_argument("--invocacion", help="invocación esperada (32 hex), si va etiquetada en la evidencia")
    p.add_argument("--tid", type=int, default=3)
    args = p.parse_args(argv)
    try:
        resultado = analizar(leer_entrada(args.entrada), args.invocacion, args.tid)
    except ValueError:
        p.error("evidencia inválida")
    print(json.dumps(resultado, ensure_ascii=False, allow_nan=False, indent=2))
    return 0 if resultado["veredicto"] == "acreditado_local" else 1


if __name__ == "__main__":
    sys.exit(main())
