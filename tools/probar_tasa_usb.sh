#!/usr/bin/env bash
# Temporary 24 Mb/s diagnostic for the dedicated RTL8821CU.
set -euo pipefail
script_dir=$(dirname -- "$(readlink -f -- "$0")")
usb_phy=$(basename -- "$(readlink -e /sys/class/net/mon0/phy80211)")
listen_phy=$(basename -- "$(readlink -e /sys/class/net/wlo1/phy80211)")
[[ "$usb_phy" != "$listen_phy" ]]
[[ $(basename -- "$(readlink -e "/sys/class/ieee80211/$usb_phy/device/driver")") == rtw88_8821cu ]]
[[ $(ip route get 1.1.1.1) == *' dev wlo1 '* ]]
[[ -z $(ss -Htn 'sport = :8771') ]]
iw dev awdlibss0 info | grep -F 'channel 149 (5745 MHz)' >/dev/null
iw dev wlo1 info | grep -F 'channel 149 (5745 MHz)' >/dev/null

shopt -s nullglob
controls=(/sys/kernel/debug/ieee80211/"$usb_phy"/*/fix_rate)
[[ ${#controls[@]} == 1 ]] || { echo "No se encontró un único fix_rate para la USB" >&2; exit 1; }
control=${controls[0]}
before=$(cat -- "$control")
[[ "$before" =~ ([0-9]+)$ ]]
saved_rate=${BASH_REMATCH[1]}
monitor=hytmonrate
restore_needed=0
iw phy "$listen_phy" interface add "$monitor" type monitor flags control otherbss
cleanup() {
    if ((restore_needed)); then
        if printf '%s\n' "$saved_rate" > "$control"; then
            printf 'Tasa restaurada: %s\n' "$(cat -- "$control")"
        else
            printf 'Falló la restauración de la tasa USB\n' >&2
        fi
    fi
    iw dev "$monitor" del
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
ip link set "$monitor" up
restore_needed=1
# DESC_RATE24M = 8 in rtw88.
printf '8\n' > "$control"
[[ $(cat -- "$control") == 'Data frames fixed at desc rate 8' ]]
printf 'Tasa temporal: %s\n' "$(cat -- "$control")"
bash "$script_dir/medir_aire.sh" "$monitor" 420 &
wait "$!"
