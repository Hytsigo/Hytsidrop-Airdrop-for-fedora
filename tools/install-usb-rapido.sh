#!/usr/bin/bash
# Install separately from the standard application. Requires a trusted build.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
source tools/ensayo_usb_rates.sh
[[ $EUID == 0 && $# == 1 ]] || die 'Uso con privilegios: install-usb-rapido.sh módulo.ko'
fast=/usr/local/libexec/hytsidrop/usb-rapido
drop=/etc/systemd/system/hytsidrop@usb.service.d/50-usb-rapido.conf
absent "$fast" && absent "$drop" || die 'Ya existe una instalación'
[[ -x /usr/local/libexec/hytsidrop/start-radio && -d ${drop%/*} ]] || die 'Falta Hytsidrop'
[[ $(uname -r) == 7.3.4-100.fc43.x86_64 ]] || die 'Kernel incompatible'
policy
artifacts "$1" target/release/filin
stage=$(mktemp -d "${fast%/*}/.usb-rapido.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
install -m 0600 -- "$1" "$stage/rtw88_usb.ko"
install -m 0755 -- target/release/filin "$stage/filin"
install -m 0644 -- tools/usb-rapido "$stage/session"
install -m 0644 -- tools/ensayo_usb_rates.sh "$stage/"
uname -r > "$stage/kernel"
artifacts "$stage/rtw88_usb.ko" "$stage/filin"
mv -T -- "$stage" "$fast"
trap - EXIT
install -m 0644 -- tools/usb-rapido.conf "$drop"
if [[ $(getenforce) != Disabled ]]; then
    restorecon -R "$fast" "$drop"
    chcon --reference="$(modinfo -n rtw88_usb)" "$fast/rtw88_usb.ko"
    chcon --reference="$dst" "$fast/filin"
fi
systemctl daemon-reload
