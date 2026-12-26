#!/usr/bin/env bash
# A single transient unit owns all three readers and their lifetime.
set -euo pipefail
tools=$(cd -- "$(dirname -- "$0")" && pwd)
if [[ ${1:-} == --run ]]; then
    cd -- "$2"
    for name in tcp radio colas; do
        python3 -B "$tools/medir_$name.py" > "$name.jsonl" &
    done
    # systemd cleans up the remaining readers if any child exits.
    wait -n
    exit 1
fi
umask 077
out="$tools/../target/diagnostico"
mkdir -p -- "$out"
dir=$(mktemp -d "$out/serie-XXXXXXXX")
systemd-run --user --collect --unit=hytsidrop-medicion --property=RuntimeMaxSec=2h \
    --property=UMask=0077 --setenv="HYTSIDROP_MEASURE_DIR=${1:-$HOME/Descargas/Hytsidrop}" \
    /usr/bin/bash "$tools/medir_serie.sh" --run "$dir"
printf '%s\n' "$dir"
