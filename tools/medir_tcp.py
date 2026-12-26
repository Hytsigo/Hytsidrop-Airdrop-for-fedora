"""Sample anonymous Hytsidrop receive counters. No payload or peer logging."""

import json
import os
import re
import subprocess
import time
from pathlib import Path

NET = Path("/sys/class/net/awdl0/statistics")
KEYS = (
    "bytes_received",
    "data_segs_in",
    "segs_out",
    "rcv_ooopack",
    "rcv_space",
    "rcvmss",
)


GAUGES = ("rcv_space", "rcvmss", "recv_q", "rmem_alloc", "rcv_buf")
ACTIVE_BYTES = 65536


def interrupt_counters(proc):
    """Per-CPU totals. xHCI controllers can serve several USB devices."""
    data = {}
    for source in ("interrupts", "softirqs"):
        try:
            header, *rows = (proc / source).read_text().splitlines()
        except (OSError, ValueError):
            continue
        cpus = header.split()
        for row in rows:
            key, _, rest = row.partition(":")
            if source == "interrupts":
                if "xhci" not in rest.lower() or not key.strip().isdigit():
                    continue
                name = "xhci_irq_" + key.strip()
            elif key.strip() in ("NET_RX", "NET_TX", "TASKLET"):
                name = "softirq_" + key.strip().lower()
            else:
                continue
            values = rest.split()[: len(cpus)]
            if len(values) == len(cpus) and all(v.isdigit() for v in values):
                data[name] = dict(zip(cpus, map(int, values)))
    return data


def host_counters(
    proc=Path("/proc"),
    group=Path(
        "/sys/fs/cgroup/system.slice/system-hytsidrop.slice/hytsidrop@usb.service"
    ),
):
    data = interrupt_counters(proc)
    try:
        for line in (proc / "meminfo").read_text().splitlines():
            if line.startswith(("Dirty:", "Writeback:")):
                key, value, *_ = line.split()
                data[key[:-1].lower() + "_kib"] = int(value)
    except (OSError, ValueError):
        pass
    for resource in ("io", "cpu", "irq"):
        try:
            pressure = (proc / "pressure" / resource).read_text()
        except OSError:
            continue
        for kind, value in re.findall(
            r"^(some|full) .*total=(\d+)", pressure, re.MULTILINE
        ):
            data[f"{resource}_{kind}_us"] = int(value)
    for filename, keys in (
        ("memory.stat", {"anon", "file", "file_dirty", "file_writeback", "pgscan_direct"}),
        ("memory.events", {"high", "max", "oom", "oom_kill"}),
    ):
        try:
            for line in (group / filename).read_text().splitlines():
                key, value = line.split()
                if key in keys:
                    data["service_memory_" + key] = int(value)
        except (OSError, ValueError):
            pass
    try:
        for key, value in re.findall(
            r"^(nr_throttled|throttled_usec) (\d+)",
            (group / "cpu.stat").read_text(),
            re.MULTILINE,
        ):
            data["service_" + key] = int(value)
    except OSError:
        pass
    try:
        pids = (group / "cgroup.procs").read_text().split()
    except OSError:
        return data
    for pid in pids:
        try:
            path = proc / pid
            name = (path / "comm").read_text().strip()
            if name in ("filin", "luftlift"):
                fields = (path / "stat").read_text().rsplit(")", 1)[1].split()
                data[name + "_cpu_ms"] = (
                    (int(fields[11]) + int(fields[12]))
                    * 1000
                    // os.sysconf("SC_CLK_TCK")
                )
        except (OSError, IndexError, ValueError):
            continue
    return data


def parse_ss(text):
    # Skip ambiguous samples rather than adding unrelated or simultaneous sessions.
    rows = [row for row in text.splitlines() if re.search(r"%awdl0\]?:", row)]
    if len(rows) != 1:
        return {}
    row = rows[0]
    values = {k: int(v) for k, v in re.findall(r"\b(\w+):(\d+)", row) if k in KEYS}
    if queues := re.match(r"\s*(\d+)\s+\d+\s+", row):
        values["recv_q"] = int(queues[1])
    if sk := re.search(r"skmem:\(r(\d+),rb(\d+)", row):
        values.update(rmem_alloc=int(sk[1]), rcv_buf=int(sk[2]))
    if "data_segs_in" in values:
        values.setdefault("rcv_ooopack", 0)
    return values


def socket_info():
    try:
        output = subprocess.run(
            ["ss", "-HtinmO", "state", "established", "( sport = :8771 )"],
            check=True,
            capture_output=True,
            text=True,
            timeout=1,
        ).stdout
        return parse_ss(output)
    except (OSError, subprocess.SubprocessError):
        return {}


def rx_bytes():
    return int((NET / "rx_bytes").read_text())


def delta(first, last):
    return {
        k: last[k] - first[k]
        for k in first.keys() & last.keys()
        if last[k] >= first[k] and k not in GAUGES
    }


def measure():
    previous = None
    before = {}
    count = 0
    started = last = time.monotonic()
    idle = 0
    while True:
        time.sleep(0.1 if count else 0.5)
        try:
            current = rx_bytes()
        except (OSError, ValueError):
            if count:
                print("TCP fin", flush=True)
            previous = None
            count = idle = 0
            continue
        now = time.monotonic()
        if not count:
            if previous is not None and current - previous >= ACTIVE_BYTES:
                before = socket_info()
                if before:
                    print("TCP inicio", flush=True)
                    started = last = now
                    count = 1
                    idle = 0
                    bins = []
            previous = current
            continue
        size = current - previous
        if size < 0:
            print("TCP fin", flush=True)
            count = 0
            previous = current
            continue
        bins.append((size, now - last))
        previous = current
        last = now
        if len(bins) < 10:
            continue
        after = socket_info()
        reset = after.get("bytes_received", 0) < before.get("bytes_received", 0)
        diff = {} if reset else delta(before, after)
        secs = sum(t for _, t in bins)
        total = sum(b for b, _ in bins)
        record = {
            "s": round(now - started, 2),
            "tap_MB_s": round(total / secs / 1e6, 3),
            "socket_observed": bool(after),
            "tcp_delta_valid": bool(before and after and not reset),
            "bins_B": [b for b, _ in bins],
            "bins_ms": [round(t * 1000) for _, t in bins],
            "tcp_delta": diff,
            **{key: after.get(key) for key in GAUGES},
            "host": host_counters(),
            "monotonic_ms": int(now * 1000),
        }
        print(json.dumps(record, separators=(",", ":")), flush=True)
        # ss may miss a sample or see multiple sockets while the TAP is busy.
        idle = 0 if after or total >= ACTIVE_BYTES else idle + 1
        before = after
        bins = []
        if idle >= 2:
            count = 0
            print("TCP fin", flush=True)


if __name__ == "__main__":
    measure()
