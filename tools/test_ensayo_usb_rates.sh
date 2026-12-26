#!/usr/bin/env bash
# Prueba offline: los únicos cambios se hacen en un directorio temporal.
set -Eeuo pipefail
source "$(dirname -- "$0")/ensayo_usb_rates.sh"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
conf=$tmp/conf
state=$tmp/state selector=$tmp/selector override=$conf/override previous=$conf/previous
dst=$tmp/installed
mkdir "$conf"
touch "$dst"
chmod +x "$dst"
base=$tmp/base net=$tmp/net modules=$tmp/modules param=$tmp/modules/rtw88_usb/awdl_rates
INVOCATION_ID=offline
driver=$tmp/driver
mkdir "$driver" "$tmp/fake-usb"
ln -s "$tmp/fake-usb" "$driver/1-1:1.0"
ln -s "$tmp/fake-usb" "$driver/1-2:1.0"
if ( single_device "$tmp/fake-usb" ) 2>/dev/null; then die 'No detectó el segundo adaptador'; fi
rm "$driver/1-2:1.0"
mkdir -p "$net"/{awdl0,mon0} "$modules"/{rtw88_8821ce,rtw88_pci,rtw88_core,rtw88_8821c,mac80211}
touch "$previous" "$base" "$tmp/stock"
printf '2304\n' > "$net/mon0/mtu"

ss() { printf '%s\n' "${connections:-}"; }
getenforce() { printf 'Enforcing\n'; }
chcon() { printf '%s\n' "$*" >> "$tmp/labels"; }
restorecon() { [[ $1 == "$selector" ]]; }
setfacl() { [[ $* == "-m u:1000:rw- $state/selector" ]]; }
modinfo() { [[ $1 == -n ]] && printf '%s\n' "$tmp/stock"; }
artifacts() { [[ -f $1 && -x $2 ]]; }
systemctl() {
    case $* in
        "show $usb -p ActiveState --value") printf '%s\n' "${mockactive:-active}" ;;
        "show $usb -p BindPaths --value") ;;
        "show $usb -p BindReadOnlyPaths --value")
            if [[ -f $override ]]; then
                grep -Fx "Environment=$var=$selector" "$override" >/dev/null || return 1
                sed -n 's/^BindReadOnlyPaths=\(.\+\)$/\1:rbind/p' "$override"
            else
                printf '%s' "${mockbind:-}"
            fi ;;
        "show $usb -p FragmentPath --value") printf '%s' "$tmp/fragment" ;;
        "start $usb"|"stop $usb"|daemon-reload) printf '%s\n' "$*" >> "$tmp/actions" ;;
        *) die "systemctl inesperado: $*" ;;
    esac
}
ready() { [[ $2 == "$tmp/fake-usb" ]] && bind_ok "$1"; }
ip() {
    [[ $* == 'link set dev mon0 mtu '* ]] || die "ip inesperado: $*"
    printf '%s\n' "$6" > "$net/mon0/mtu"
}
rmmod() {
    [[ $* == rtw88_usb || $* == rtw88_8821cu ]] || die "rmmod inesperado: $*"
    printf '%s\n' "$1" >> "$tmp/unloaded"
    rm -rf -- "$modules/$1"
}
insmod() {
    [[ $* == "$state/rtw88_usb.ko awdl_rates=1 awdl_release=$release" ]] || die "insmod inesperado: $*"
    [[ ${fail_insert:-0} == 0 ]] || return 42
    mkdir "$modules/rtw88_usb"
    echo "$release" > "${param%/*}/awdl_release"
    printf 'Y\n' > "$param"
}
modprobe() {
    [[ $* == rtw88_8821cu ]] || die "modprobe inesperado: $*"
    mkdir -p "$modules/rtw88_8821cu" "$modules/rtw88_usb/holders"
    touch "$modules"/{rtw88_8821cu,rtw88_usb}/taint "$modules/rtw88_usb/holders/rtw88_8821cu"
    printf '1\n' > "$modules/rtw88_usb/refcnt"
}
stage() { prepare "$0" "$tmp/stock" "$base" 1000 "$tmp/fake-usb"; }
modprobe rtw88_8821cu
chmod +x "$base"
mockbind="$base:$dst:rbind"
initial_binary
stage
[[ $(wc -l < "$tmp/labels") == 3 ]]
connections='ESTAB 0 0'
if idle; then die 'No detectó conexión activa'; fi
connections='UNKNOWN 0 0'
if idle; then die 'Estado TCP desconocido'; fi
connections='LISTEN 0 0'
activate
[[ $(< "$selector") == auto:00000 && $(< "$net/mon0/mtu") == 3900 && $(< "$param") == Y ]]
INVOCATION_ID=foreign restore
[[ -f $override ]]
restore
restore
[[ ! -e $state && ! -e $selector && ! -e $override && ! -e $param && $(< "$net/mon0/mtu") == 2304 ]]
[[ $(< "$tmp/unloaded") == $'rtw88_8821cu\nrtw88_usb\nrtw88_8821cu\nrtw88_usb' ]]

stage
set +e
( set -e; fail_insert=1; activate )
rc=$?
set -e
[[ $rc == 42 && ! -d $modules/rtw88_usb ]]
restore
check_modules

stage
release=Y
activate
[[ $(cat "${param%/*}/awdl_release") == Y ]]
rm -- "$override"
touch "$override"
set +e
( set -e; restore ) 2> "$tmp/error"
rc=$?
set -e
[[ $rc == 1 && -f $override && -d $state ]]
grep -F 'Archivo ajeno' "$tmp/error" >/dev/null
rm -- "$override"
restore
[[ ! -e $state && ! -e $param && ! -e $selector ]]
rm "$previous"
rmdir "$conf"
if ( initial_binary ) 2>/dev/null; then die 'Aceptó un bind huérfano'; fi
mockbind=''
initial_binary
[[ $base == "$dst" ]]
stage
[[ ! -e $state/original ]]
activate
base=$tmp/base
restore
[[ $base == "$dst" && ! -e $conf && ! -e $state && ! -e $param ]]
stage
activate
mockactive=inactive
wait_session 60
before=$(grep -c "^start " "$tmp/actions")
restore
[[ $(grep -c "^start " "$tmp/actions") == "$before" && ! -e $state && ! -e $param ]]
printf 'OK: perfil, rollback, fallos parciales y propiedad de rutas.\n'
