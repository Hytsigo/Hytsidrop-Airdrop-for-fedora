#!/usr/bin/env bash
# Run as root in a local maintenance window. Stock modules stay on disk.
set -euo pipefail
module=$(readlink -e -- "${1:?Ruta al módulo experimental}")
receiver=$(readlink -e -- "${2:?Ruta a filin experimental}")
duration=${3:-420}
[[ "$duration" =~ ^[1-9][0-9]*$ ]]
selector=/run/hytsidrop-upload-rate
selector_created=0
case ${4:-ack} in
    ack) experiment=HYTSIDROP_ACK_OFDM24=1 ;;
    upload) experiment=HYTSIDROP_UPLOAD_OFDM24=1 ;;
    rates)
        [[ ${5:-} =~ ^[1-9][0-9]*$ ]]
        experiment=HYTSIDROP_UPLOAD_SELECTOR=$selector
        case ${6:-pairs} in
            pairs) ;;
            large) experiment+=" HYTSIDROP_LARGE_AMSDU=1" ;;
            *) exit 2 ;;
        esac
        ;;
    *) exit 2 ;;
esac
radio_busy() {
    ss -Htn6 state established | grep -F '%awdl0:' >/dev/null
}
unit=hytsidrop@usb.service
dropin=/run/systemd/system/$unit.d/98-ofdm24-test.conf
temporary=$(mktemp -d /run/hytsidrop-ofdm24.XXXXXXXX)
modprobe_was_needed=0
runtime_config=0
was_active=0
monitor_created=0

restore() {
    local status=$?
    trap - EXIT
    set +e
    if ((monitor_created)); then
        iw dev hytmonrate del || status=1
    fi
    if ((runtime_config)); then
        systemctl stop "$unit" || status=1
        rm -- "$dropin" || status=1
        systemctl daemon-reload || status=1
    fi
    if ((modprobe_was_needed)); then
        if [[ -e /sys/module/rtw88_core ]]; then
            modprobe -r rtw88_8821cu rtw88_8821ce || status=1
            if [[ -e /sys/module/rtw88_core ]]; then
                modprobe -r rtw88_core || status=1
            fi
        fi
        modprobe rtw88_8821ce || status=1
        modprobe rtw88_8821cu || status=1
    fi
    if ((was_active)); then
        systemctl start "$unit" || status=1
    fi
    if ((selector_created)); then rm -f -- "$selector"; fi
    rm -rf -- "$temporary"
    exit "$status"
}

trap restore EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
[[ "$EUID" == 0 && ! -e "$dropin" ]]
if radio_busy; then echo 'AWDL en uso' >&2; exit 1; fi
[[ $(modinfo -F name "$module") == rtw88_core ]]
[[ $(modinfo -F vermagic "$module") == "$(modinfo -F vermagic rtw88_core)" ]]
[[ -e /sys/module/rtw88_8821ce && -e /sys/module/rtw88_8821cu ]]
install -m 0600 -- "$module" "$temporary/rtw88_core.ko"
install -m 0755 -- "$receiver" "$temporary/filin"
if [[ $(getenforce) != Disabled ]]; then
    chcon --reference="$(modinfo -n rtw88_core)" -- "$temporary/rtw88_core.ko"
    chcon --reference=/usr/local/libexec/hytsidrop/filin -- "$temporary/filin"
fi

if [[ ${4:-} == rates ]]; then
    (set -o noclobber; umask 077; printf '54\n' > "$selector")
    selector_created=1
    setfacl -m "u:$5:rw" "$selector"
fi
if systemctl is-active --quiet "$unit"; then
    was_active=1
    systemctl stop "$unit"
fi
modprobe_was_needed=1
modprobe -r rtw88_8821cu rtw88_8821ce
if [[ -e /sys/module/rtw88_core ]]; then
    modprobe -r rtw88_core
fi
modprobe mac80211
insmod "$temporary/rtw88_core.ko"
modprobe rtw88_8821ce
modprobe rtw88_8821cu

install -d -- "$(dirname -- "$dropin")"
( set -o noclobber
  printf '[Service]\nEnvironment=%s\nBindReadOnlyPaths=%s/filin:/usr/local/libexec/hytsidrop/filin\n' "$experiment" "$temporary" > "$dropin"
)
runtime_config=1
systemctl daemon-reload
systemctl start "$unit"
for attempt in {1..30}; do
    if curl -fsS --max-time 1 http://127.0.0.1:9931/status >/dev/null &&
        iw dev wlo1 info | grep -F 'channel 149 (5745 MHz)' >/dev/null &&
        ip route get 1.1.1.1 | grep -F ' dev wlo1 ' >/dev/null; then
        break
    fi
    sleep 1
done
iw dev wlo1 info | grep -F 'channel 149 (5745 MHz)' >/dev/null
iw dev awdlibss0 info | grep -F 'channel 149 (5745 MHz)' >/dev/null
curl -fsS --max-time 1 http://127.0.0.1:9931/status >/dev/null
ip route get 1.1.1.1 | grep -F ' dev wlo1 ' >/dev/null
listen_phy=$(basename -- "$(readlink -e /sys/class/net/wlo1/phy80211)")
iw phy "$listen_phy" interface add hytmonrate type monitor flags control otherbss
monitor_created=1
ip link set hytmonrate up
if ((selector_created)); then
    iw dev awdlibss0 info | grep -F 'width: 40 MHz, center1: 5755 MHz' >/dev/null
    if [[ ${6:-pairs} == large ]] && ip link set dev mon0 mtu 7440; then
        echo 'MTU para agregados grandes disponible'
    else
        ip link set dev mon0 mtu 3900 || echo "A-MSDU no disponible con esta MTU" >&2
    fi
fi
echo "Hytsidrop listo para el ensayo ${4:-ack}"
script_dir=$(dirname -- "$(readlink -f -- "$0")")
bash "$script_dir/medir_aire.sh" hytmonrate "$duration" &
wait "$!"
# Let a transfer already in progress finish before restoring the driver.
while radio_busy; do
    sleep 2
done
