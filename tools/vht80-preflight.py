#!/usr/bin/env python3
"""Inventario local de solo lectura para el ensayo AP 149/VHT80."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys


CHANNELS = {149: 5745, 153: 5765, 157: 5785, 161: 5805}
# Límites del bloque de 80 MHz, no solo las frecuencias centrales de 20 MHz.
LOW, HIGH = 5735, 5815


def query(*args):
    return subprocess.run(
        args, capture_output=True, text=True, check=True, timeout=5,
        env={**os.environ, "LC_ALL": "C"},
    ).stdout


def wireless_interfaces(text):
    interfaces = {}
    iface = None
    phy = None
    for line in map(str.strip, text.splitlines()):
        if match := re.fullmatch(r"phy#(\d+)", line):
            phy = "phy" + match[1]
            iface = None
        elif line.startswith("Interface "):
            if phy is None:
                raise ValueError("interfaz sin PHY en iw dev")
            iface = interfaces[line.split(maxsplit=1)[1]] = {"phy": phy}
        elif line.startswith("Unnamed/non-netdev"):
            iface = interfaces[f"[VIF sin netdev {len(interfaces)}]"] = {"phy": phy}
        elif iface is not None and " " in line:
            key, value = line.split(maxsplit=1)
            if key in {"type", "ssid", "channel", "addr"}:
                iface[key] = value
    return interfaces


def phy_requirements(text):
    missing = []
    for heading, value in (
        ("Supported interface modes:", "AP"),
        ("Supported commands:", "start_ap"),
        ("software interface modes (can always be added):", "monitor"),
    ):
        section = re.search(rf"^\s*{re.escape(heading)}\n((?:[^\S\n]*\*[^\n]*\n?)+)", text, re.M)
        if not section or not re.search(rf"^\s*\* {value}\s*$", section[1], re.M):
            missing.append(f"no se anuncia {value} en «{heading}»")

    bands = re.split(r"^\s*Band \d+:\s*$", text, flags=re.M)[1:]
    band = next((b for b in bands if re.search(r"\[149\]", b)), "")
    if not re.search(r"^\s*VHT Capabilities \(", band, re.M):
        missing.append("no se anuncia VHT en la banda de 149")
    if not re.search(r"^\s*HT20/HT40\s*$", band, re.M):
        missing.append("no se anuncia HT40 en la banda de 149")
    for channel, mhz in CHANNELS.items():
        row = re.search(rf"^\s*\* {mhz}(?:\.0+)? MHz \[{channel}\]([^\n]*)", band, re.M)
        if not row:
            missing.append(f"no se anuncia el canal {channel} ({mhz} MHz)")
            continue
        flags = r"disabled|no ir|no-ir|passive scan|radar detection|no 80\s*mhz|indoor only|no ofdm"
        if channel == 149:
            flags += r"|no ht40\+"
        if re.search(flags, row[1], re.I):
            missing.append(f"canal {channel} restringido:{row[1]}")
    return missing


def regulatory_requirements(text, phy):
    sections = re.split(r"^\s*(global|phy#\d+)(?:[^\S\n]+\([^\n]*\))?[^\S\n]*$", text, flags=re.M)
    domains = dict(zip(sections[1::2], sections[2::2]))
    domain = domains.get("phy#" + phy.removeprefix("phy"), domains.get("global", ""))
    country = re.search(r"^country ([A-Z]{2}):", domain, re.M)
    if not country:
        return None, "no se pudo identificar un país efectivo para el PHY"
    rules = re.findall(r"^\s*\((\d+) - (\d+) @ (\d+)\)([^\n]*)", domain, re.M)
    for start, end, width, flags in rules:
        if int(start) <= LOW and int(end) >= HIGH and int(width) >= 80:
            if not re.search(r"NO-IR|DFS|PASSIVE|NO-OUTDOOR|NO-80MHZ|NO-OFDM|NO-HT40", flags, re.I):
                return country[1], None
    return country[1], "sin regla no DFS que permita iniciar un AP en todo el bloque 5735–5815 MHz a 80 MHz"


def preflight(usb, uplink):
    blockers = []
    if not shutil.which("hostapd"):
        blockers.append("hostapd no está en PATH")
    else:
        print("hostapd presente (build nl80211/802.11ac no comprobada)")

    wireless = wireless_interfaces(query("iw", "dev"))
    if usb not in wireless:
        return blockers + [f"{usb} no aparece en iw dev; indica la interfaz managed de la USB"]
    target = wireless[usb]
    phy = target["phy"]
    driver = re.search(r"^driver:\s*(\S+)", query("ethtool", "-i", usb), re.M)
    driver = driver[1] if driver else "desconocido"
    print(f"USB: {usb} en {phy}, driver {driver}")
    if driver != "rtw88_8821cu" or target.get("type") != "managed":
        blockers.append("el destino debe ser la interfaz managed de rtw88_8821cu")

    links = {link["ifname"]: link["flags"] for link in json.loads(query("ip", "-j", "link", "show"))}
    for name, info in wireless.items():
        if info["phy"] != phy:
            continue
        kind = info.get("type", "?")
        active = "UP" in links.get(name, ()) or "ssid" in info or "channel" in info
        print(f"  {name} ({kind}): " + ("activo" if active else "sin contexto activo")
              + (f", canal {info['channel']}" if "channel" in info else ""))
        if name not in links or kind == "?":
            blockers.append(f"estado no verificable para {name}")
        elif kind != "monitor" and active:
            blockers.append(f"{name} ({kind}) ocupa la USB; el AP necesita la única VIF de hardware activa")

    routes = set()
    for family in ("-4", "-6"):
        for route in json.loads(query("ip", "-j", family, "route", "show", "default")):
            routes.update(r["dev"] for r in [route, *route.get("nexthops", [])] if "dev" in r)
    print("Interfaces con ruta por defecto (tabla principal): " + (", ".join(sorted(routes)) or "ninguna"))
    if uplink not in wireless or wireless[uplink]["phy"] == phy or uplink not in routes:
        blockers.append(f"no se confirma {uplink} como salida por defecto en otro PHY")
    if any(wireless.get(name, {}).get("phy") == phy for name in routes):
        blockers.append("existe una ruta por defecto por el PHY USB")

    missing = phy_requirements(query("iw", "phy", phy, "info"))
    if not missing:
        print("PHY: AP + monitor de software, HT40/VHT; bloque 149/153/157/161 visible")
    blockers.extend(missing)
    country, problem = regulatory_requirements(query("iw", "reg", "get"), phy)
    if problem:
        blockers.append(problem)
    else:
        print(f"Regulación visible ({country}): primario 149, ancho 80 MHz, centro 155 (5775 MHz)")
    return blockers


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("usb", help="interfaz managed de la RTL8821CU (no el monitor ni el IBSS)")
    cli.add_argument("--uplink", default="wlo1", help="interfaz Wi-Fi a preservar (por defecto: wlo1)")
    args = cli.parse_args()
    if not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}", name) for name in (args.usb, args.uplink)):
        cli.error("nombre de interfaz inválido")
    print("Preflight VHT80; solo lectura.")
    try:
        blockers = preflight(args.usb, args.uplink)
    except (OSError, ValueError, LookupError, subprocess.SubprocessError) as exc:
        print(f"INCOMPLETO: fallo de inventario: {exc}", file=sys.stderr)
        return 2
    if blockers:
        print("BLOQUEADO:")
        for item in blockers:
            print(f"  - {item}")
        return 1
    print("CANDIDATO EN SECO: comprobaciones básicas superadas; AP y AWDL sin validar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
