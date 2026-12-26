#!/usr/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp"/{usb-rapido,modules/rtw88_usb/parameters,driver,net/wlusb,card/net/wlusb}
ln -s "$tmp/card" "$tmp/driver/1-1:1.0"
ln -s "$tmp/card" "$tmp/net/wlusb/device"
echo down > "$tmp/net/wlusb/operstate"
echo -e '#!/bin/bash\necho wlusb' > "$tmp/adapter.sh"
chmod +x "$tmp/adapter.sh"
cp tools/ensayo_usb_rates.sh "$tmp/usb-rapido/"
sed -e "s|^root=.*|root=$tmp|" -e '/^case ${1:-} in/,$d' tools/usb-rapido > "$tmp/session"
source "$tmp/session"
session=$tmp/live net=$tmp/net driver=$tmp/driver selector=$tmp/selector
state=$tmp/state previous=$tmp/previous
modules=$tmp/modules param=$tmp/modules/rtw88_usb/parameters/awdl_rates
INVOCATION_ID=test RECEIVER_USER=operator
uname -r > "$fast/kernel"
touch "$fast/filin" "$ko"
chmod +x "$fast/filin"
ip() {
    case "$*" in
        '-o addr show dev wlusb') return 0 ;;
        '-4 route show default') echo 'default via local dev wlo1 proto dhcp' ;;
        'link set dev mon0 mtu 3900') echo 3900 > "$net/mon0/mtu" ;;
        *) exit 9 ;;
    esac
}
iw() { echo 'channel 149 (5745 MHz), width: 40 MHz, center1: 5755 MHz'; }
id() { echo 1000; }
setfacl() { :; }
getenforce() { echo Disabled; }
policy() { :; }
check_modules() { :; }
artifacts() { :; }
rmmod() { [[ $1 == rtw88_8821cu || $1 == rtw88_usb ]] || exit 8; rm -rf -- "$modules/$1"; }
insmod() {
    [[ ${fail:-0} == 0 ]] || return 1
    mkdir -p "${param%/*}"
    echo Y > "$param"
    echo Y > "${param%/*}/awdl_release"
}
modprobe() { mkdir -p "$modules/rtw88_8821cu" "$modules/rtw88_usb"; }
eligible
echo up > "$net/wlusb/operstate"
if eligible; then exit 2; fi
echo down > "$net/wlusb/operstate"
echo incompatible > "$fast/kernel"
if eligible; then exit 3; fi
uname -r > "$fast/kernel"
fail=1
if load_profile; then exit 4; fi
cleanup
[[ -d $modules/rtw88_usb && ! -e $selector && ! -e $session ]]
fail=0
load_profile
mkdir -p "$net"/{awdl0,mon0,awdlibss0}
for nic in mon0 awdlibss0; do ln -s "$tmp/card" "$net/$nic/device"; done
publish
touch "$session"/{single-ack,retain-pair,data-socket,burst,return-24}
[[ $(< "$selector") == auto:00000 && $(< "$net/mon0/mtu") == 3900 ]]
INVOCATION_ID=other cleanup
[[ -f $selector ]]
rm -rf "$net"/{awdl0,mon0,awdlibss0}
cleanup
[[ ! -e $session && ! -e $selector && ! -e $param ]]
printf '#!/bin/bash\numask\n' > "$original"
chmod +x "$original"
echo up > "$net/wlusb/operstate"
[[ $(start_fast) == "$original_mask" ]]
echo 'OK · límites del perfil, restauración y montaje del selector'
