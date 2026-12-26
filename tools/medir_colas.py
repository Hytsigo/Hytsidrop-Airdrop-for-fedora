"""Sample only aggregate counters for the three Hytsidrop interfaces."""

import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

NET = Path("/sys/class/net")
DEVICES = ("awdl0", "mon0", "awdlibss0")


def run(*args):
    return subprocess.check_output(
        args, text=True, timeout=1, stderr=subprocess.DEVNULL
    )


def partial_size(directory):
    # Ignore ambiguous samples and the rename at the end of an upload.
    try:
        files = list(directory.glob(".hytsidrop-*.part"))
        if len(files) == 1:
            return files[0].lstat().st_size
    except OSError:
        pass
    return None


def sample():
    data = {"time_ms": time.time_ns() // 1_000_000}
    data["monotonic_ms"] = time.monotonic_ns() // 1_000_000
    if directory := os.getenv("HYTSIDROP_MEASURE_DIR"):
        data["partial_bytes"] = partial_size(Path(directory))
    data["gro_ns"] = int((NET / "awdl0/gro_flush_timeout").read_text())
    for dev in DEVICES:
        base = NET / dev
        values = {"index": int((base / "ifindex").read_text())}
        for direction in ("rx", "tx"):
            for field in ("bytes", "packets", "dropped", "errors"):
                key = f"{direction}_{field}"
                values[key] = int((base / "statistics" / key).read_text())
        for q in json.loads(run("tc", "-j", "-s", "qdisc", "show", "dev", dev)):
            if q.get("root"):
                for field in ("drops", "requeues", "overlimits", "backlog", "qlen"):
                    values["q_" + field] = q.get(field)
        data[dev] = values
    rows = [
        r for r in run("ss", "-0", "-a", "-m", "-n", "-O").splitlines() if ":mon0 " in r
    ]
    if len(rows) == 1:
        match = re.search(r",t(\d+),tb(\d+),", rows[0])
        if match:
            data["socket_tx"], data["socket_limit"] = map(int, match.groups())
    with urllib.request.urlopen(
        "http://127.0.0.1:9930/rx-metrics?n=1", timeout=1
    ) as response:
        windows = json.load(response)["windows"]
        if windows:
            data["radio_ms"] = windows[-1]["start_ms"]
    try:
        with urllib.request.urlopen("http://127.0.0.1:9930/peers", timeout=1) as response:
            peers = json.load(response)
        data["active_sequences"] = [
            p["decoded_chanseq"] for p in peers if p["last_seen_ms_ago"] < 1000
        ]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return data


def main():
    while True:
        try:
            print(json.dumps(sample(), separators=(",", ":")), flush=True)
        except (OSError, ValueError, subprocess.SubprocessError, KeyError):
            pass
        time.sleep(1)


if __name__ == "__main__":
    main()
