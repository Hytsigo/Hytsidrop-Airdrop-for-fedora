#!/usr/bin/bash
# Install a private copy; never run user-writable checkout files from systemd.
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
cd "$(dirname "$(realpath -e "$0")")/.."
root=/usr/local/libexec/hytsidrop
bundle=$root/usb-ba
unit=/etc/systemd/system/hytsidrop-par-usb.service
conf=/etc/systemd/system/hytsidrop@usb.service.d/60-usb-ba.conf
driver=target/diagnostico/rtw88-rx-start/rtw88/drivers/net/wireless/realtek/rtw88
[[ $EUID == 0 && ${SUDO_UID:-} =~ ^[1-9][0-9]*$ && $# -le 2 &&
   ${1:-} =~ ^[a-f0-9]{64}$ && ( -z ${2:-} || $2 =~ ^([0-9a-f]{2}:){5}[0-9a-f]{2}$ ) ]] ||
    { echo 'Uso: sudo bash tools/install-usb-ba.sh HUELLA_TLS [MAC_AWDL]' >&2; exit 2; }
[[ -x $root/start-radio && -d ${conf%/*} && $(uname -r) == 7.3.4-100.fc43.x86_64 ]] ||
    { echo 'Falta la instalación base o el kernel compatible' >&2; exit 1; }
[[ ! -e $bundle && ! -e $unit && ! -e $conf && ! -e $root/usb-ba-wake.py ]] ||
    { echo 'Ya existe una instalación del perfil USB bidireccional' >&2; exit 1; }
[[ ! -e /run/hytsidrop-ensayo-ba && ! -e /run/hytsidrop-usb-ba && ! -e /sys/class/net/awdl0 ]] ||
    { echo 'Desactiva la radio antes de instalar el perfil' >&2; exit 1; }
command -v tcpdump >/dev/null
getent passwd tcpdump >/dev/null

stage=$(mktemp -d "$root/.usb-ba.XXXXXXXX")
cleanup() {
    if [[ -d $stage ]]; then
        rm -rf -- "$stage"
    else
        # The rename succeeded but publication of the service failed.
        rm -f -- "$conf" "$unit" "$root/usb-ba-wake.py"
        rm -rf -- "$bundle"
        systemctl daemon-reload || :
    fi
}
trap cleanup EXIT
source tools/usb-ba-files.sh
install_ba_programs "$stage"
printf '%s\n' "$1" > "$stage/pin"
printf '%s\n' "${2:-}" > "$stage/peer"
printf '%s\n' "$SUDO_UID" > "$stage/uid"
uname -r > "$stage/kernel"
install -m 0600 target/diagnostico/mac80211-rx-ack-queues/mac80211/net/mac80211/mac80211.ko "$stage/"
install -m 0600 "$driver"/rtw88_{core,usb,pci,8821c,8821cu,8821ce}.ko "$stage/"
(
    source "$stage/ensayo_ba.sh"
    rx_urbs=12 rx_release=1 release_mode=release ht40_mcs7=1
    check_artifacts "$stage/mac80211.ko" "$stage/filin" 1
    check_rtw_probe "$stage"
    modinfo -F parmtype "$stage/rtw88_core.ko" | grep -Fx 'awdl_nonqos_no_ba:bool' >/dev/null
)
mv -T -- "$stage" "$bundle"
restorecon -RF "$bundle"
if [[ $(getenforce) != Disabled ]]; then
    for file in "$bundle"/*.ko; do
        name=${file##*/}
        chcon --reference="$(modinfo -n "${name%.ko}")" "$file"
    done
fi
publish_ba_profile "$root"
systemctl daemon-reload
trap - EXIT
