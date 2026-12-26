"""Summarize air measurements from complete seconds inside one upload."""

import argparse
import collections
import json
import math
import sys
from datetime import datetime


def summarize(lines, start, end):
    windows = {}
    for line in lines:
        if not line.startswith('{"unix_s":'):
            continue
        sample = json.loads(line)
        second = sample["unix_s"]
        if math.ceil(start) <= second < math.floor(end):
            if second in windows:
                raise ValueError(f"Segundo repetido en la captura: {second}")
            windows[second] = sample
    if not windows:
        raise ValueError("No se encontraron segundos completos de captura")
    counts = collections.Counter()
    for sample in windows.values():
        for direction, kind, rate, ampdu, value in sample["counts"]:
            counts[direction, kind, rate, ampdu] += value
    airtime = sum(sample["ack_ofdm_airtime_us"] for sample in windows.values())
    eligible = max(0, math.floor(end) - math.ceil(start))
    ack_rates = collections.Counter()
    upload_rates = collections.Counter()
    aggregates = collections.Counter()
    evidence = collections.Counter()
    aggregate_rates = collections.defaultdict(collections.Counter)
    for (direction, kind, rate, _), value in counts.items():
        if direction == "evidence" and kind in ("tx_ampdu_multi", "tx_ampdu_ba_match"):
            evidence[kind] += value
        if direction == "usb_tx" and kind == "tcp_ack":
            ack_rates[rate] += value
        if direction == "usb_tx" and kind == "sender_data":
            upload_rates[rate] += value
        if direction == "usb_tx" and kind in ("awdl_amsdu_2", "awdl_amsdu_3", "awdl_amsdu_4", "awdl_amsdu_5", "awdl_amsdu"):
            aggregates[kind] += value
            # A truncated capture may only establish the A-MSDU bit.
            # Keep these MPDUs separate from known TCP sender_data.
            aggregate_rates[kind][rate] += value
    return {
        "seconds_with_observations": len(windows),
        "eligible_seconds": eligible,
        # A BA and its group may straddle the interval boundary.
        # Missing radiotap references also prevent computing a success ratio.
        "usb_tx_ampdu_evidence": dict(evidence),
        "usb_tx_aggregates": dict(aggregates),
        "usb_tx_aggregates_by_rate": dict(aggregate_rates),
        "usb_upload_by_rate": dict(upload_rates),
        "usb_tcp_ack_by_rate": dict(ack_rates),
        "ack_ofdm_airtime_s": airtime / 1e6,
        "ack_ofdm_pct_of_eligible_interval": round(airtime / eligible / 10000, 2),
        "usb_tx_block_ack": sum(
            v for (d, k, _, _), v in counts.items() if (d, k) == ("usb_tx", "block_ack")
        ),
        "usb_rx_link_ack": sum(
            v for (d, k, _, _), v in counts.items() if (d, k) == ("usb_rx", "link_ack")
        ),
        "ampdu_marked_frames": sum(v for (*_, ampdu), v in counts.items() if ampdu),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "saved_at", help="Hora ISO 8601 del registro de guardado, con zona"
    )
    parser.add_argument("elapsed_ms", type=int)
    args = parser.parse_args()
    saved_at = datetime.fromisoformat(args.saved_at)
    if saved_at.utcoffset() is None or args.elapsed_ms <= 0:
        parser.error("Indica la zona horaria y una duración positiva")
    end = saved_at.timestamp()
    try:
        result = summarize(sys.stdin, end - args.elapsed_ms / 1000, end)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
