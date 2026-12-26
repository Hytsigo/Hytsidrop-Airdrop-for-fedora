#!/usr/bin/env python3
"""Instantánea de solo lectura de los requisitos TX A-MPDU; ver docs/ampdu-driver.md."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys


MAC = r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}"
AWDL_BSSID = "00:25:00:ff:94:73"  # BSSID de las tramas AWDL de filin
DEBUGFS = Path("/sys/kernel/debug/ieee80211")
TIDS = set(range(16))


def consultar_iw(interfaz, *consulta):
    try:
        result = subprocess.run(
            ["iw", "dev", interfaz, *consulta],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=3,
            env={**os.environ, "LC_ALL": "C"},
        )
    except FileNotFoundError:
        return "iw_no_disponible", ""
    except subprocess.TimeoutExpired:
        return "tiempo_agotado", ""
    except OSError:
        return "error_de_ejecucion", ""
    if result.returncode or result.stderr.strip():
        return "consulta_fallida", ""
    return "leido", result.stdout


def leer_debugfs(ruta):
    try:
        return "leido", ruta.read_text(encoding="ascii")
    except PermissionError:
        return "sin_permiso", ""
    except FileNotFoundError:
        return "no_visible", ""
    except UnicodeError:
        return "formato_no_reconocido", ""
    except OSError:
        return "error_de_lectura", ""


def campo(texto, nombre, formato):
    valores = re.findall(rf"(?m)^[ \t]*{nombre}[ \t]+({formato})[ \t]*$", texto)
    return valores[0] if len(valores) == 1 else None


def analizar_estaciones(texto, interfaz):
    estaciones = {}
    actual = None
    for linea in texto.splitlines():
        if not linea.strip():
            continue
        if not linea[0].isspace():
            m = re.fullmatch(rf"Station ({MAC}) \(on {re.escape(interfaz)}\)[ \t]*", linea)
            if not m or m[1].lower() in estaciones:
                return None
            actual = []
            estaciones[m[1].lower()] = actual
        elif actual is None:
            return None
        else:
            actual.append(linea)
    return estaciones


def analizar_agg_status(texto):
    """TX=!!tid_tx en mac80211; la tabla no exporta el estado OPERATIONAL."""
    lineas = [linea.split() for linea in texto.splitlines() if linea.strip()]
    if lineas and lineas[0][:2] == ["next", "dialog_token:"]:
        lineas.pop(0)
    if not lineas or lineas.pop(0) != "TID RX DTKN SSN TX DTKN pending".split():
        return None
    tx = {}
    for fila in lineas:
        if len(fila) != 7 or not re.fullmatch(r"[0-9]{1,2}", fila[0]):
            return None
        tid, rx, token_rx, ssn, presente, token_tx, pendientes = fila
        if (int(tid) not in TIDS or int(tid) in tx or rx not in {"0", "1"}
                or presente not in {"0", "1"} or not re.fullmatch(r"[0-9]+", pendientes)
                or not all(re.fullmatch(r"(?:0[xX][0-9a-fA-F]+|0+)", valor)
                           for valor in (token_rx, ssn, token_tx))):
            return None
        tx[int(tid)] = presente == "1"
    return dict(sorted(tx.items())) if tx.keys() == TIDS else None


def diagnosticar(interfaz, par, consultar=consultar_iw, leer=leer_debugfs):
    instante = datetime.now(timezone.utc).isoformat(timespec="seconds")
    info_estado, info = consultar(interfaz, "info")
    tipo = campo(info, "type", r"[A-Za-z0-9_ /-]+?")
    phy = campo(info, "wiphy", r"[0-9]{1,10}")
    vif = ("ibss" if tipo == "IBSS" else "no_ibss") if tipo else (
        "formato_no_reconocido" if info_estado == "leido" else info_estado)
    bssid_estado = estaciones_estado = "no_consultado"
    estaciones = None
    par_estado = "no_indicado" if par is None else "indeterminado"
    agg_estado = ht_estado = "no_consultado"
    tx = ht = wmm = None

    if vif == "ibss":
        bssid_estado, link = consultar(interfaz, "link")
        if bssid_estado == "leido":
            bssid = re.findall(
                rf"(?m)^Joined IBSS ({MAC}) \(on {re.escape(interfaz)}\)[ \t]*$", link)
            if len(bssid) == 1:
                bssid_estado = "coincide" if bssid[0].lower() == AWDL_BSSID else "distinto"
            elif link.strip() == "Not connected.":
                bssid_estado = "sin_celda"
            else:
                bssid_estado = "formato_no_reconocido"

        estaciones_estado, dump = consultar(interfaz, "station", "dump")
        if estaciones_estado == "leido":
            estaciones = analizar_estaciones(dump, interfaz)
            if estaciones is None:
                estaciones_estado = "formato_no_reconocido"
            elif par is not None:
                par_estado = "presente" if par in estaciones else "ausente"

    if par_estado == "presente":
        qos = campo("\n".join(estaciones[par]), r"WMM/WME:", "yes|no")
        wmm = None if qos is None else qos == "yes"
        if phy is None:
            agg_estado = ht_estado = "phy_no_identificado"
        else:
            ruta = DEBUGFS / f"phy{int(phy)}" / f"netdev:{interfaz}" / "stations" / par
            agg_estado, agg = leer(ruta / "agg_status")
            if agg_estado == "leido":
                tx = analizar_agg_status(agg)
                if tx is None:
                    agg_estado = "formato_no_reconocido"

            ht_estado, ht_capa = leer(ruta / "ht_capa")
            if ht_estado == "leido":
                cabecera = ht_capa.partition("\n")[0].strip()
                if cabecera in {"ht supported", "ht not supported"}:
                    ht = cabecera == "ht supported"
                else:
                    ht_estado = "formato_no_reconocido"

    return {
        "inicio_utc": instante,
        "vif_ibss": vif,
        "bssid_ibss_vs_awdl_filin": bssid_estado,
        "station_dump": estaciones_estado,
        "total_estaciones": None if estaciones is None else len(estaciones),
        "estacion_del_par": par_estado,
        "wmm_del_par": wmm,
        "ht_capa": ht_estado,
        "ht_del_par": ht,
        "agg_status": agg_estado,
        "contexto_tx_por_tid": tx,
        "tx_operacional": "no_verificado",
    }


class Argumentos(argparse.ArgumentParser):
    def error(self, message):
        # argparse y las excepciones de lectura pueden incluir datos sin filtrar.
        self.exit(2, "Argumentos o entrada no válidos. Usa --help.\n")


def main(argv=None):
    parser = Argumentos(
        prog="diagnosticar_ampdu.py", allow_abbrev=False,
        description="Instantánea JSON sin MAC de IBSS, par y contextos TX BA (solo lectura).",
        epilog="TX=1 en agg_status indica un contexto, no TX_OPERATIONAL ni A-MPDU por aire.",
    )
    parser.add_argument("--interfaz", default="awdlibss0", help="VIF IBSS (por defecto: awdlibss0)")
    parser.add_argument("--par-stdin", action="store_true",
                        help="leer la RA unicast del par de una línea por stdin no interactivo")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}", args.interfaz):
        parser.error("interfaz")
    par = None
    if args.par_stdin:
        if sys.stdin.isatty():
            parser.error("stdin interactivo")
        try:
            par = sys.stdin.readline(64).strip().lower()
        except (OSError, UnicodeError):
            parser.error("stdin")
        if not re.fullmatch(MAC, par) or int(par[:2], 16) & 1 or not int(par.replace(":", ""), 16):
            parser.error("RA")
    print(json.dumps(diagnosticar(args.interfaz, par), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
