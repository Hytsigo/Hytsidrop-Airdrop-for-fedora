"""Collect closed radio windows once, including empty periods and statistics errors."""

import json
import time
import urllib.request
from pathlib import Path


def main():
    index = None
    last = -1
    while True:
        try:
            current = int(Path("/sys/class/net/awdl0/ifindex").read_text())
            if current != index:
                index, last = current, -1
            url = "http://127.0.0.1:9930/rx-metrics?n=1200"
            if last >= 0:
                url += f"&after_ms={last}"
            with urllib.request.urlopen(url, timeout=2) as response:
                windows = json.load(response)["windows"]
            for w in windows:
                if w["start_ms"] > last:
                    last = w["start_ms"]
                    w["ifindex"] = index
                    print(json.dumps(w, separators=(",", ":")), flush=True)
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(1)


if __name__ == "__main__":
    main()
