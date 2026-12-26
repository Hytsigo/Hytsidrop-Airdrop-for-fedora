#!/usr/bin/env python3
"""Cuenta avisos de informes TX de rtw88 en un journal, sin conservar líneas crudas."""

import argparse
import collections
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys


AVISO = "failed to get tx report from firmware"
DRIVER = re.compile(r"\b(rtw88_[a-z0-9]+)\b")
INSTANTE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?"
    r"(?:Z|[+-]\d{2}:\d{2}))(?:\s|$)"
)
CLASES = ("usb_rtl8821cu", "pci_rtl8821ce", "otro_rtw88", "desconocido")
LIMITACIONES = (
    "Cada aviso indica que la cola de informes TX seguía no vacía al vencer "
    "purge_timer; no cuenta por sí solo pérdida de paquetes ni fallo de trama.",
    "El instante es el de la purga, no el comienzo de la espera ni el momento "
    "en que el firmware dejó de responder.",
    "El aviso no identifica la versión del módulo ni el timeout aplicado; hay "
    "que verificarlos en el binario o las fuentes correspondientes.",
    "La ausencia de avisos en una ventana no demuestra que todos los informes "
    "llegaran a tiempo ni que no existieran colas cortas.",
    "Los recuentos dependen de la retención del journal y de la ventana "
    "elegida; no atribuir avisos a una transferencia sin alinear sus tiempos.",
    "Solo los avisos con instante ISO 8601 con zona se incluyen en los "
    "recuentos; los demás se informan aparte y no permiten calcular tasas.",
    "La clase se deduce del nombre del módulo rtw88; los demás chips se "
    "agrupan como otro_rtw88. No se emiten rutas USB, BDF, MAC ni líneas crudas.",
)


def clase_driver(driver):
    if driver == "rtw88_8821cu":
        return "usb_rtl8821cu"
    if driver == "rtw88_8821ce":
        return "pci_rtl8821ce"
    if driver:
        return "otro_rtw88"
    return "desconocido"


def instante_iso(valor):
    return None if valor is None else valor.isoformat()


def analizar(texto, desde=None, hasta=None, intervalo_s=60):
    """Analiza líneas con timestamp ISO al inicio, como short-iso-precise."""
    if intervalo_s <= 0 or intervalo_s > 86400:
        raise ValueError("intervalo fuera de rango")
    if (desde is None) != (hasta is None):
        raise ValueError("ventana incompleta")
    for valor in (desde, hasta):
        if valor is not None and valor.utcoffset() is None:
            raise ValueError("instante sin zona horaria")
    if desde is not None and hasta < desde:
        raise ValueError("ventana invertida")

    avisos = []
    por_clase = collections.Counter()
    fuera = 0
    sin_instante = 0
    for linea in texto.splitlines():
        if AVISO not in linea:
            continue
        coincidencia = DRIVER.search(linea)
        if coincidencia is None:
            continue
        clase = clase_driver(coincidencia.group(1))
        marca = INSTANTE.match(linea)
        instante = None
        if marca:
            try:
                instante = datetime.fromisoformat(marca.group(1))
            except ValueError:
                instante = None
        if instante is None:
            sin_instante += 1
            continue
        if desde is not None and not desde <= instante <= hasta:
            fuera += 1
            continue
        avisos.append((instante, clase))
        por_clase[clase] += 1

    duracion = None if desde is None else (hasta - desde).total_seconds()
    if duracion and math.ceil(duracion / intervalo_s) > 10000:
        raise ValueError("demasiados intervalos")
    tasa = None
    if duracion:
        tasa = round(len(avisos) * 60 / duracion, 3)

    if desde is not None:
        cantidad = max(1, math.ceil(duracion / intervalo_s)) if duracion else 1
        cubos = [0] * cantidad
        for instante, _ in avisos:
            if duracion == 0:
                indice = 0
            else:
                indice = int((instante - desde).total_seconds() // intervalo_s)
                indice = min(indice, cantidad - 1)
            cubos[indice] += 1
        por_intervalo = [
            {
                "inicio": instante_iso(desde + timedelta(seconds=i * intervalo_s)),
                "avisos": valor,
            }
            for i, valor in enumerate(cubos)
        ]
    else:
        agrupados = collections.Counter(
            int(instante.timestamp() // intervalo_s)
            for instante, _ in avisos
        )
        por_intervalo = [
            {
                "inicio": datetime.fromtimestamp(
                    inicio * intervalo_s, tz=timezone.utc
                ).isoformat(),
                "avisos": valor,
            }
            for inicio, valor in sorted(agrupados.items())
        ]

    fechados = [instante for instante, _ in avisos]
    dispositivos = []
    for clase in CLASES:
        if not por_clase[clase]:
            continue
        suyos = [instante for instante, c in avisos if c == clase]
        dispositivos.append({
            "clase": clase,
            "avisos": por_clase[clase],
            "primero": instante_iso(min(suyos)),
            "ultimo": instante_iso(max(suyos)),
        })

    return {
        "ventana": {
            "desde": instante_iso(desde),
            "hasta": instante_iso(hasta),
            "duracion_s": duracion,
        },
        "avisos": len(avisos),
        "avisos_por_minuto": tasa,
        "avisos_por_dispositivo": {clase: por_clase[clase] for clase in CLASES},
        "dispositivos": dispositivos,
        "primero": instante_iso(min(fechados)) if fechados else None,
        "ultimo": instante_iso(max(fechados)) if fechados else None,
        "por_intervalo": por_intervalo,
        "intervalo_s": intervalo_s,
        "avisos_sin_instante": sin_instante,
        "avisos_fuera_de_ventana": fuera,
        "limitaciones": list(LIMITACIONES),
    }


def comparar(actual, base):
    delta_tasa = None
    if (actual["avisos_por_minuto"] is not None
            and base["avisos_por_minuto"] is not None):
        delta_tasa = round(
            actual["avisos_por_minuto"] - base["avisos_por_minuto"], 3
        )
    return {
        "tipo": "recuentos_sin_atribucion_causal",
        "avisos": base["avisos"],
        "avisos_por_minuto": base["avisos_por_minuto"],
        "avisos_por_dispositivo": base["avisos_por_dispositivo"],
        "delta_avisos": actual["avisos"] - base["avisos"],
        "delta_avisos_por_minuto": delta_tasa,
    }


def leer_journal(desde, hasta):
    if desde is None or hasta is None:
        raise ValueError("ventana incompleta")
    orden = [
        "journalctl", "-k",
        "--since", desde.isoformat(),
        "--until", hasta.isoformat(),
        "-o", "short-iso-precise", "--no-pager",
    ]
    try:
        resultado = subprocess.run(
            orden, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30,
            env={**os.environ, "LC_ALL": "C"},
            check=False,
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


def fecha(texto):
    try:
        valor = datetime.fromisoformat(texto)
    except ValueError:
        raise argparse.ArgumentTypeError("fecha") from None
    if valor.utcoffset() is None:
        raise argparse.ArgumentTypeError("zona horaria")
    return valor


def main(argv=None):
    parser = Argumentos(
        prog="rtw88_reports.py", allow_abbrev=False,
        description=(
            "Recuento offline de avisos TX report de rtw88; "
            "no cambia el sistema."
        ),
    )
    parser.add_argument(
        "--entrada",
        help="journal guardado o - para stdin; si falta usa journalctl -k",
    )
    parser.add_argument("--desde", type=fecha,
                        help="inicio ISO 8601 con zona, inclusivo")
    parser.add_argument("--hasta", type=fecha,
                        help="fin ISO 8601 con zona, inclusivo")
    parser.add_argument("--intervalo-s", type=int, default=60,
                        help="tamaño de cubo (por defecto 60 s)")
    parser.add_argument(
        "--linea-base", help="journal guardado de referencia o - para stdin"
    )
    parser.add_argument("--linea-base-desde", type=fecha,
                        help="inicio de la línea base")
    parser.add_argument("--linea-base-hasta", type=fecha,
                        help="fin de la línea base")
    args = parser.parse_args(argv)

    try:
        if (args.desde is None) != (args.hasta is None):
            parser.error("ventana incompleta")
        if (args.linea_base_desde is None) != (args.linea_base_hasta is None):
            parser.error("ventana de línea base incompleta")
        if args.entrada is None and args.desde is None:
            parser.error("se requiere --desde y --hasta sin --entrada")
        if args.entrada is None and args.linea_base is not None:
            parser.error("--entrada y --linea-base")
        if args.entrada == "-" and args.linea_base == "-":
            parser.error("entrada estándar duplicada")

        if args.entrada is None:
            texto = leer_journal(args.desde, args.hasta)
        else:
            texto = leer_entrada(args.entrada)
        resultado = analizar(texto, args.desde, args.hasta, args.intervalo_s)

        hay_base = (
            args.linea_base is not None or args.linea_base_desde is not None
        )
        if hay_base:
            if args.linea_base is not None:
                texto_base = leer_entrada(args.linea_base)
            else:
                texto_base = leer_journal(args.linea_base_desde, args.linea_base_hasta)
            base = analizar(
                texto_base, args.linea_base_desde, args.linea_base_hasta,
                args.intervalo_s,
            )
            resultado["linea_base"] = comparar(resultado, base)
    except ValueError as error:
        parser.error(str(error))

    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
