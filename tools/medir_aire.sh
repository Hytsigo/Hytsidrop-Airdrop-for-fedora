#!/usr/bin/env bash
# Run as root with an existing passive monitor on the same channel as the USB.
set -euo pipefail
monitor=${1:?Indica la interfaz de monitorización}
duration=${2:-120}
[[ $duration =~ ^[1-9][0-9]*$ ]]
address=$(cat /sys/class/net/mon0/address)
[[ $address =~ ^([[:xdigit:]]{2}:){5}[[:xdigit:]]{2}$ ]]
# Stream pcap only through the pipe. Only aggregate counters reach stdout.
script_dir=$(dirname -- "$(readlink -f -- "$0")")
result=0
timeout --foreground --signal=INT "$duration" tcpdump -i "$monitor" -U -s 8192 -w - \
    "wlan addr1 $address or wlan addr2 $address" |
    python3 -B "$script_dir/medir_aire.py" "$address" || result=$?
[[ $result == 0 || $result == 124 ]] || exit "$result"
