"""Diagnóstico anónimo de capacidad de registro. Nunca escribe en debugfs."""
import json
import urllib.request

if __package__:
    from .ibss_sta import parse_ies
else:
    from ibss_sta import parse_ies


def vht_mcs(raw, offset):
    if len(raw) != 12:
        return None
    bitmap = int.from_bytes(bytes(raw[offset:offset + 2]), "little")
    return [(7, 8, 9, None)[(bitmap >> (2 * i)) & 3] for i in range(8)]


def validate_mif(peer):
    """Check one fresh 149 MIF against the registration tool without fabricating IEs."""
    e = peer.get("station_mif") or {}
    age = peer.get("station_mif_age_ms")
    if type(age) is not int or not 0 <= age < 2000:
        return "sin MIF reciente"
    if e.get("frequency_mhz") != 5745 or peer.get("current_channel") != 149:
        return "canal 149 sin confirmar"
    ids = {"rates": 1, "extended_rates": 50, "ht_ie": 45, "wmm_ie": 221}
    missing = [key for key in ("ht_ie", "rates", "wmm_ie") if not e.get(key)]
    if missing:
        return "faltan " + ", ".join(missing)
    try:
        ies = bytearray()
        for name, tag in ids.items():
            value = e.get(name)
            if value is not None:
                if not isinstance(value, list) or len(value) > 255:
                    return "longitud de IE inválida"
                ies.extend((tag, len(value)))
                ies.extend(value)
        parse_ies(ies.hex(), False)
    except (TypeError, ValueError, OverflowError):
        return "IE incompatibles"
    return "IE válidos para simulación"


def summary(peer):
    evidence = peer.get("station_mif") or {}
    ht = evidence.get("awdl_ht") or []
    vht = evidence.get("vht_ie") or []
    rates = (evidence.get("rates") or []) + (evidence.get("extended_rates") or [])
    return {
        "edad_mif_ms": peer.get("station_mif_age_ms"),
        "frecuencia_mhz": evidence.get("frequency_mhz"),
        "ht_awdl_bytes": len(ht),
        "ht_awdl_40mhz": bool(ht[2] & 2) if 8 <= len(ht) <= 11 else None,
        "ht_awdl_mcs_0_7": ht[5] if 8 <= len(ht) <= 11 else None,
        "ht_ie_bytes": len(evidence.get("ht_ie") or []),
        "vht_ie_bytes": len(vht),
        "vht_rx_mcs_max_por_nss": vht_mcs(vht, 4),
        "vht_tx_mcs_max_por_nss": vht_mcs(vht, 8),
        "tasas_anunciadas": len(rates),
        "wmm_ie_bytes": len(evidence.get("wmm_ie") or []),
        "registro": validate_mif(peer),
    }


if __name__ == "__main__":
    with urllib.request.urlopen("http://127.0.0.1:9930/peers", timeout=2) as response:
        print(json.dumps([summary(p) for p in json.load(response)], indent=2))
