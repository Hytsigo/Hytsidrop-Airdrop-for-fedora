#!/usr/bin/bash
# One short local A/B with an independent observer. No phone or IP payload.
set -Eeuo pipefail
dir=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
source "$dir/ensayo_usb_rates.sh"
state=/run/hytsidrop-vht80
trial=hytsidrop-vht80.service
fast=/run/hytsidrop-usb-rapido
bin=/usr/local/libexec/hytsidrop/usb-rapido/filin
trap 'echo "Error en línea $LINENO" >&2' ERR

wifi_ok() {
    [[ $(ip -4 route show default) == *" dev wlo1 "* &&
       $(iw dev wlo1 info) == *'channel 149 (5745 MHz), width: 80 MHz, center1: 5775 MHz'* ]]
}
wait_card() {
    udevadm settle --timeout=5 || return 1
    for ((k=0;k<80;k++)); do
        nic=$(/usr/local/libexec/hytsidrop/adapter.sh usb) && [[ -e $net/$nic/device ]] && return 0
        sleep .2
    done
    return 1
}
restore_lab() {
    [[ -f $state/stopping ]] || return 0
    if [[ -d /sys/class/net/hytvhtobs && /sys/class/net/hytvhtobs/phy80211 -ef /sys/class/net/wlo1/phy80211 &&
          $(iw dev hytvhtobs info) == *'type monitor'* ]]; then
        iw dev hytvhtobs del
    fi
    if ! systemctl is-active --quiet "$usb"; then
        if [[ -e $modules/rtw88_usb/parameters/awdl_vht80 ]]; then
            if [[ -d $modules/rtw88_8821cu ]]; then single_device "$(< "$state/device")"; fi
            for nic in awdlibss0 mon0; do
                if [[ -e $net/$nic && $net/$nic/device -ef $(< "$state/device") ]]; then
                    iw dev "$nic" del
                fi
            done
            unload_usb
        fi
        modprobe rtw88_8821cu
        wait_card
        systemctl start "$usb"
    fi
    [[ -f $fast/loaded && $selector -ef $fast/selector && $(< "$param") == Y &&
       $(< "$net/mon0/mtu") == 3900 && $(< "$selector") == auto:00000 &&
       $(iw dev awdlibss0 info) == *'width: 40 MHz, center1: 5755 MHz'* &&
       ! -e $modules/rtw88_usb/parameters/awdl_vht80 ]]
    exec 7<"$selector"
    flock -xn 7
    idle && wifi_ok || die 'Comprobar estado de la radio'
    touch "$fast/single-ack"
    printf 'window\n' > "$fast/retain-pair"
    for ((k=0;k<30;k++)); do
        if journalctl -q -u "$usb" "_SYSTEMD_INVOCATION_ID=$(prop "$usb" InvocationID)" -o cat \
            --grep='AWDL adaptive pair window .*true' --no-pager | grep -q true; then
            echo 'Restaurado HT40 con ventana de pares y ruta por wlo1'
            rm -- "$state/stopping"
            return 0
        fi
        sleep .2
    done
    die 'No se confirmó la ventana de pares'
}
if [[ $1 == restore ]]; then
    [[ -f $state/id && -n ${INVOCATION_ID:-} && $(< "$state/id") == "$INVOCATION_ID" ]] || exit 0
    restore_lab
    if [[ -f $state/gated ]]; then nft delete table inet hyt_vht80; fi
    rm -- "$state"/*
    rmdir "$state"
    exit
fi
[[ $EUID == 0 && $# == 2 && $1 =~ ^(check|run)$ && ! -e $state && ! -e /run/hytsidrop-ensayo-ba && ! -e /run/hytsidrop-ba-restore-fast &&
   ! -e /run/hytsidrop-usb-rates && ! -e $net/hytvhtobs && -e $fast/loaded &&
   -f $fast/single-ack && ! -e $fast/data-socket && ! -e $fast/burst && ! -e $fast/return-24 &&
   $(< "$fast/retain-pair") == window && $(< "$param") == Y && $selector -ef $fast/selector &&
   $(prop "$usb" InvocationID) == "$(< "$fast/id")" && $(< "$net/mon0/mtu") == 3900 ]]
device=$(< "$fast/card")
single_device "$device"
[[ $net/mon0/device -ef $device && $net/awdlibss0/device -ef $device && ! $net/wlo1/device -ef $device ]]
wifi_ok
policy
artifacts "$2" "$bin"
modinfo -F parmtype "$2" | grep -Fx 'awdl_vht80:bool' >/dev/null
exec 8<"$selector"
flock -xn 8
[[ $(< "$selector") == auto:00000 ]]
idle
echo 'Preflight VHT80 OK'
[[ $1 == run ]] || exit 0
[[ -n ${INVOCATION_ID:-} && $(prop "$trial" MainPID) == "$$" &&
   $(prop "$trial" ExecStopPost) == *"$state/ensayo_vht80.sh restore"* ]]
mkdir -m 0700 "$state"
printf '%s\n' "$INVOCATION_ID" > "$state/id"
printf '%s\n' "$device" > "$state/device"
for script in ensayo_usb_rates.sh ensayo_vht80.sh probar_vht80.py observar_awdl_wlo1.py medir_aire.py medir_ba.py; do
    install -m 0600 "$dir/$script" "$state/$script"
done
install -m 0600 "$2" "$state/rtw88_usb.ko"
chcon --reference="$(modinfo -n rtw88_usb)" "$state/rtw88_usb.ko"
artifacts "$state/rtw88_usb.ko" "$bin"
nft -f - <<EOF
create table inet hyt_vht80
add set inet hyt_vht80 guard { type ifname; flags timeout; elements = { "awdl0" timeout 3m }; }
add chain inet hyt_vht80 in_guard { type filter hook input priority -150; policy accept; }
add chain inet hyt_vht80 out_guard { type filter hook output priority -150; policy accept; }
add rule inet hyt_vht80 in_guard iifname @guard tcp flags & (syn | ack) == syn drop
add rule inet hyt_vht80 out_guard oifname @guard tcp flags & (syn | ack) == syn drop
EOF
touch "$state/gated"
sleep 1
idle
[[ $selector -ef /proc/$$/fd/8 && $(< "$selector") == auto:00000 && ! -e $net/hytvhtobs ]]
touch "$state/stopping"
systemctl stop "$usb"
wait_card
check_modules
single_device "$device"
[[ $net/$nic/device -ef $device && $(< "$net/$nic/operstate") != up && -z $(ip -o addr show dev "$nic") ]]
wifi_ok
unload_usb
insmod "$state/rtw88_usb.ko" awdl_rates=1 awdl_release=1 awdl_vht80=1
modprobe rtw88_8821cu
wait_card
single_device "$device"
[[ $net/$nic/device -ef $device && $(< "$net/$nic/operstate") != up && -z $(ip -o addr show dev "$nic") ]]
phy=$(basename "$(realpath "$net/$nic/phy80211")")
mac=$(< "$net/$nic/address")
ip link set "$nic" down
iw phy "$phy" interface add mon0 type monitor
ip link set mon0 address "$mac" mtu 3900
ip link set mon0 up
iw phy "$phy" interface add awdlibss0 type ibss
ip link set awdlibss0 address "$mac"
sysctl -qw net.ipv6.conf.awdlibss0.disable_ipv6=1
ip link set awdlibss0 up
failed=0
for width in 40 80 80 40; do
    wifi_ok
    mode=HT40+
    if [[ $width == 80 ]]; then mode=80MHz; fi
    echo "Ensayo $mode"
    iw dev awdlibss0 ibss join hyt-local 5745 "$mode" fixed-freq 02:25:00:ff:94:73 beacon-interval 10000
    sleep 2
    iw dev awdlibss0 info | grep 'channel 149'
    if ! python3 -IB "$state/probar_vht80.py" "$width"; then
        echo "Sin serie completa para $width"
        failed=1
    fi
    cat /sys/module/rtw88_usb/parameters/awdl_stats
    iw dev awdlibss0 ibss leave
done
exit "$failed"
