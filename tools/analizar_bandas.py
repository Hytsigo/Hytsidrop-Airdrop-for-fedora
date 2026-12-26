"""Resume capturas locales de colas y radio. No identifica los teléfonos."""

import argparse
import json
from collections import Counter
from itertools import groupby, pairwise
from pathlib import Path
from statistics import median


def rows(path):
    with path.open() as source:
        for line in source:
            if line.strip():
                yield json.loads(line)


def sessions(radio):
    batch = []
    for row in radio:
        if batch and (
            row["start_ms"] < batch[-1]["start_ms"]
            or row.get("ifindex") != batch[-1].get("ifindex")
        ):
            yield batch
            batch = []
        batch.append(row)
    if batch:
        yield batch


def summarize(samples, radio, channel, *, lower=0, upper=None):
    low = max(lower, samples[0]["radio_ms"] - 1100)
    high = samples[-1]["radio_ms"] + 1100
    if upper is not None:
        high = min(high, upper)
    windows = [w for w in radio if low <= w["start_ms"] <= high]
    if not windows:
        raise ValueError("No se encontraron ventanas de radio para el parcial")
    # Count each sequence at most once per sample. Several peers can coexist.
    sequences = Counter()
    for row in samples:
        sequences.update(
            {tuple(s) for s in row.get("active_sequences", []) if channel in s}
        )
    gaps = [
        w["rx_gaps"]["max_us"] / 1000
        for w in windows
        if 65000 < w["rx_gaps"]["max_us"] <= 250000
    ]
    rates = []
    elapsed_ms = size_bytes = 0
    drops = 0
    for left, right in pairwise(samples):
        diff = right["awdl0"]["tx_dropped"] - left["awdl0"]["tx_dropped"]
        drops = drops + diff if drops is not None and diff >= 0 else None
        dt = right["monotonic_ms"] - left["monotonic_ms"]
        size = right["partial_bytes"] - left["partial_bytes"]
        if 0 < dt <= 2000 and size >= 0:
            rates.append(size / dt / 1000)
            elapsed_ms += dt
            size_bytes += size
    # A maximum per window (legacy captures) cannot recover time per bin.
    sums = [w["rx_gaps"].get("bin_sum_us") for w in windows]
    exact = all(s is not None and len(s) == 6 for s in sums)
    counts = [w.get("monitor", {}).get("af_packet_drops") for w in windows]
    measured = [n for n in counts if n is not None]
    return {
        "ifindex": samples[0]["awdl0"]["index"],
        "radio_ms": [low, high],
        "samples": len(samples),
        "sequences": [(list(seq), count) for seq, count in sequences.most_common(3)],
        "gro_ns": samples[0]["gro_ns"],
        "socket_limit": samples[0].get("socket_limit"),
        "partial_median_MB_s": round(median(rates), 3) if rates else None,
        "partial_weighted_MB_s": round(size_bytes / elapsed_ms / 1000, 3)
        if elapsed_ms
        else None,
        "partial_observed_ms": elapsed_ms,
        "gap_bin_sum_us": [sum(b) for b in zip(*sums)] if exact else None,
        "radio_windows": len(windows),
        "af_packet_samples": len(measured),
        "af_packet_drops_observed": sum(measured) if measured else None,
        "gaps_65_250_ms": len(gaps),
        "gap_sum_s": round(sum(gaps) / 1000, 4),
        "gap_median_ms": round(median(gaps), 2) if gaps else None,
        "gap_families": [
            sum(lo <= x < hi for x in gaps)
            for lo, hi in [(65, 90), (120, 160), (185, 230)]
        ],
        "tx_drops": drops if len(samples) > 1 else None,
        "tcp_observed": sum(w["rx_tcp_payload_bytes"] for w in windows),
        "acks": sum(w["return_bare_acks"] for w in windows),
        "frames": sum(w["rx_payload_mpdus"] for w in windows),
        "retry": sum(w["retry_set"]["frames"] for w in windows),
    }


def transfers(batch):
    current = []
    for sample in batch:
        size = sample.get("partial_bytes")
        if current and (size is None or size < current[-1]["partial_bytes"]):
            yield current
            current = []
        if size is not None and "radio_ms" in sample:
            current.append(sample)
    if current:
        yield current


def summaries(batch, windows, channel):
    # Split overlapping padding at the midpoint between adjacent transfers.
    groups = list(transfers(batch))
    lower = 0
    for i, group in enumerate(groups):
        upper = None
        if i + 1 < len(groups):
            upper = (group[-1]["radio_ms"] + groups[i + 1][0]["radio_ms"]) // 2
        yield summarize(group, windows, channel, lower=lower, upper=upper)
        if upper is not None:
            lower = upper + 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--channel", type=int, default=149)
    args = parser.parse_args()
    queues = rows(args.directory / "colas.jsonl")
    runs = [list(g) for _, g in groupby(queues, lambda x: x["awdl0"]["index"])]
    radio = list(sessions(rows(args.directory / "radio.jsonl")))
    if len(runs) != len(radio):
        parser.error(
            "Reinicios de radio y TAP no alineados. Separar las sesiones antes de comparar."
        )
    for batch, windows in zip(runs, radio):
        if (
            "ifindex" in windows[0]
            and windows[0]["ifindex"] != batch[0]["awdl0"]["index"]
        ):
            parser.error(
                "Las muestras de radio y colas pertenecen a interfaces distintas."
            )
        for result in summaries(batch, windows, args.channel):
            print(json.dumps(result))


if __name__ == "__main__":
    main()
