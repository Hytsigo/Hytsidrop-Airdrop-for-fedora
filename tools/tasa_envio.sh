#!/usr/bin/env bash
# Only the user granted access for this temporary test can switch profiles.
set -euo pipefail
selector=/run/hytsidrop-upload-rate
[[ -f $selector && -w $selector ]] || { echo 'Ensayo de tasas inactivo' >&2; exit 1; }
case ${1:-} in
    '') cat "$selector"; exit ;;
    auto|24|54|ht40|amsdu|pair4|amsdu3|default) ;;
    *) echo 'Uso: tasa_envio.sh [auto|24|54|ht40|amsdu|pair4|amsdu3|default]' >&2; exit 2 ;;
esac
connections=$(ss -Htn6 state established)
[[ $connections != *%awdl0:* ]] || { echo 'Hay una conexión AWDL activa' >&2; exit 1; }
if [[ $1 == amsdu3 ]]; then
    [[ $(cat /sys/class/net/mon0/mtu) -ge 3900 ]] || exit 1
elif [[ $1 == auto || $1 == amsdu || $1 == pair4 ]]; then
    [[ $(cat /sys/class/net/mon0/mtu) -ge 3000 ]] || { echo "MTU de mon0 insuficiente" >&2; exit 1; }
fi
if [[ $1 == auto || $1 == ht40 || $1 == pair4 || $1 == amsdu || $1 == amsdu3 ]]; then
    iw dev awdlibss0 info | grep -F 'channel 149 (5745 MHz), width: 40 MHz, center1: 5755 MHz' >/dev/null
fi
mode=$1
if [[ $mode == auto ]]; then mode=auto:00000; fi
exec 9<>"$selector"
flock -n 9 || { echo "Envío adaptativo activo" >&2; exit 1; }
printf '%s\n' "$mode" > "$selector"
echo "Perfil solicitado: $1"
