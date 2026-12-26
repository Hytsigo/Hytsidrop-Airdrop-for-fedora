"""Read local staging sizes without opening or modifying incoming files."""

import re
import subprocess
import time
from collections import deque
from pathlib import Path


def total_bytes(pid):
    # Some iOS apps send zero in Ask but report the total in Upload.
    try:
        result = subprocess.run(
            [
                "journalctl",
                "-b",
                f"_PID={pid}",
                "-g",
                "HTTP request headers received.*/Upload",
                "-n",
                "1",
                "-o",
                "cat",
                "--no-pager",
            ],
            capture_output=True,
            timeout=2,
            check=False,
        )
        match = re.search(rb'"totalbytes":\s*"(\d{1,20})"', result.stdout)
        return int(match[1]) if match else 0
    except (OSError, subprocess.TimeoutExpired):
        return 0


class Meter:
    def __init__(self, folder):
        self.folder = folder
        self.key = None
        self.samples = deque()

    def read(self):
        # A live open descriptor distinguishes the current transfer from leftovers.
        for path in self.folder.glob(".hytsidrop-*-*.part"):
            match = re.fullmatch(r"\.hytsidrop-(\d+)-\d+\.part", path.name)
            if not match:
                continue
            pid = match[1]
            try:
                proc = Path("/proc") / pid
                if (proc / "comm").read_text().strip() != "luftlift":
                    continue
                if not any(fd.readlink() == path for fd in (proc / "fd").iterdir()):
                    continue
                files = list(self.folder.glob(f".hytsidrop-{pid}-*.part"))
                first = min(files, key=lambda f: int(f.stem.split("-")[-1]))
                key = (pid, first.stat().st_ino)
                size = sum(f.stat().st_size for f in files)
                if self.key != key:
                    self.key = key
                    self.total = total_bytes(pid)
                    self.samples.clear()
                fraction, label = self.update(time.monotonic(), size)
                if len(files) > 1:
                    label = f"Lote · Archivo {len(files)} · {label}"
                return fraction, label
            except (OSError, ValueError):
                continue
        self.key = None
        return None

    def update(self, now, size):
        self.samples.append((now, size))
        while len(self.samples) > 1 and now - self.samples[0][0] > 20:
            self.samples.popleft()
        start, initial = self.samples[0]
        speed = max(0, size - initial) / (now - start) if now - start >= 2 else None
        def amount(value):
            if value >= 1_000_000_000:
                return f"{value / 1e9:.2f} GB"
            if value >= 1_000_000:
                return f"{value / 1e6:.1f} MB"
            return f"{value / 1000:.1f} kB"

        label = amount(size)
        fraction = None
        if self.total >= size and self.total:
            fraction = size / self.total
            label = f"{fraction:.1%} · {label} de {amount(self.total)}"
        if speed is not None:
            label += f"\n{speed / 1e6:.2f} MB/s"
            if speed and fraction is not None:
                seconds = round((self.total - size) / speed)
                if seconds > 0:
                    eta = f"{seconds // 60} min {seconds % 60:02d} s" if seconds >= 60 else f"{seconds} s"
                    label += f" · ≈ {eta}"
        return fraction, label.replace(".", ",")
