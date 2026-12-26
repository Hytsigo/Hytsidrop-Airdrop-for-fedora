#!/usr/bin/env bash
# Synthetic traffic on a private veth pair only. The namespace dies on exit.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
case ${1:-} in
    ""|--stack|--pairs|--rx) ;;
    --window) export HYT_PAIR_WINDOW=1; set -- --pairs ;;
    --window-slow) export HYT_PAIR_WINDOW=1 HYT_PAIR_32=1; set -- --pairs ;;
    --window-rx) export HYT_PAIR_WINDOW=1 HYT_PAIR_32=1 HYT_PAIR_RX=1; set -- --pairs ;;
    --slow) export HYT_SLOW=1; set -- --stack ;;
    *) echo 'Uso: bench_filin_queue.sh [--rx|--stack|--slow|--pairs|--window|--window-slow|--window-rx]' >&2; exit 2 ;;
esac
testbin=$(cargo test -p filin-rs --release --offline --lib --no-run --message-format=json |
    python3 -c 'import json,sys
paths = [msg["executable"] for line in sys.stdin if (msg:=json.loads(line)).get("executable")]
assert len(paths) == 1
print(paths[0])')
unshare --user --map-root-user --net --mount --fork bash -ec '
    mount -t sysfs sysfs /sys
    [[ $(ls /sys/class/net) == lo ]]
    ip link add hytbench0 address 02:00:00:00:00:01 type veth peer name hytbench1 address 02:00:00:00:00:02
    for name in hytbench0 hytbench1; do
        ip link set "$name" addrgenmode none
        ip link set "$name" mtu 1600 up
    done
    if [[ ${2:-} == --rx ]]; then
        HYTSIDROP_VETH_ONLY=1 "$1" --ignored --exact runtime::queue_bench::isolated_rx_bursts --nocapture
        exit
    fi
    rate=120
    if [[ ${HYT_PAIR_32:-} == 1 ]]; then rate=32; fi
    if [[ ${HYT_SLOW:-} == 1 ]]; then rate=3; fi
    if [[ ${2:-} == --pairs ]]; then
        for name in hytbench0 hytbench1; do ip link set dev "$name" mtu 3900; done
    fi
    tc qdisc replace dev hytbench0 root tbf rate "${rate}mbit" burst 5000 limit 1024000
    export HYTSIDROP_VETH_ONLY=1
    if [[ ${2:-} == --stack ]]; then
        python3 -IB tools/bench_awdl_stack.py "$1"
    elif [[ ${2:-} == --pairs ]]; then
        "$1" --ignored --exact runtime::queue_bench::isolated_pairs --nocapture
    else
        "$1" --ignored --exact runtime::queue_bench::isolated_ba_queue --nocapture
    fi
    tc -s qdisc show dev hytbench0
' bash "$testbin" "$@"
