#!/usr/bin/env bash
# Fedora, RTL8821CU. Ejecutar como root con artefactos de confianza:
# systemd-run --unit=hytsidrop-usb-rates --collect -p TimeoutStopSec=infinity \
#   -p 'ExecStopPost=/usr/bin/bash /run/hytsidrop-usb-rates/rollback.sh restore-auto' \
#   /usr/bin/bash "$PWD/tools/ensayo_usb_rates.sh" run "$ko" "$UID" 600
set -Eeuo pipefail
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset MODPROBE_OPTIONS
umask 077

trial=hytsidrop-usb-rates.service
usb=hytsidrop@usb.service
state=/run/hytsidrop-usb-rates
selector=/run/hytsidrop-upload-rate
var=HYTSIDROP_UPLOAD_SELECTOR
conf=/run/systemd/system/$usb.d
previous=$conf/99-ht-check.conf
override=$conf/zz-usb-rates.conf
base=/run/hytsidrop-ht-check
dst=/usr/local/libexec/hytsidrop/filin
modules=/sys/module
net=/sys/class/net
driver=/sys/bus/usb/drivers/rtw88_8821cu
param=$modules/rtw88_usb/parameters/awdl_rates
release=N

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
prop() { systemctl show "$1" -p "$2" --value; }
absent() { [[ ! -e $1 && ! -L $1 ]]; }
idle() {
    local links status rest
    [[ -e $net/awdl0 ]] || return 0
    links=$(ss -Htan6 '( sport = :8771 or dport = :8771 or dev = awdl0 )') || return 1
    while read -r status rest; do
        case $status in
            ''|LISTEN|TIME-WAIT|CLOSE) ;;
            *) return 1 ;;
        esac
    done <<< "$links"
}

single_device() {
    local -a devices=("$driver"/*:*)
    [[ ${#devices[@]} == 1 && ${devices[0]} -ef $1 ]] || die 'Se requiere una única RTL8821CU y la misma USB del inicio'
}

check_modules() {
    local m
    local -a holders=("$modules"/rtw88_usb/holders/*)
    for m in rtw88_8821ce rtw88_pci rtw88_core rtw88_8821c mac80211 rtw88_usb rtw88_8821cu; do
        [[ -d $modules/$m ]] || die "Falta $m"
    done
    [[ ${#holders[@]} == 1 && ${holders[0]} == */rtw88_8821cu &&
       $(< "$modules/rtw88_usb/refcnt") == 1 &&
       ! -e $param ]] || die 'Dependencias USB o parámetros inesperados'
    for m in rtw88_usb rtw88_8821cu; do
        [[ -f $(modinfo -n "$m") && -r $modules/$m/taint && -z $(< "$modules/$m/taint") ]] || die "No se confirmó $m stock"
    done
}

artifacts() {
    local ko=$1 binary=$2 stock magic deps exports
    stock=$(modinfo -n rtw88_usb)
    magic=$(modinfo -F vermagic "$stock")
    deps=$(modinfo -F depends "$stock" | tr ',' '\n' | sort -u)
    exports=$(modprobe --show-exports "$stock" | sort)
    [[ -f $ko && $(modinfo -F name "$ko") == rtw88_usb && $magic == "$(uname -r) "* &&
       $(modinfo -F vermagic "$ko") == "$magic" && -n $deps && -n $exports &&
       $(modinfo -F depends "$ko" | tr ',' '\n' | sort -u) == "$deps" &&
       $(modprobe --show-exports "$ko" | sort) == "$exports" ]] || die 'ABI USB incompatible'
    modinfo -F parm "$ko" | grep -E '^awdl_rates:.*\(bool\)$' >/dev/null || die 'Falta awdl_rates:bool'
    modinfo -F parmtype "$ko" | grep -Fx 'awdl_release:bool' >/dev/null || die 'Falta awdl_release:bool'
    [[ -f $binary && -x $binary ]] && strings "$binary" | grep -F "$var" >/dev/null || die "filin sin $var"
}

policy() {
    [[ $(< /proc/sys/kernel/modules_disabled) == 0 && $(< "$modules/module/parameters/sig_enforce") == N &&
       $(mokutil --sb-state) == 'SecureBoot disabled'* ]] || die 'Carga de módulos locales no confirmada'
    if [[ -e /sys/kernel/security/lockdown ]]; then
        [[ $(< /sys/kernel/security/lockdown) == *'[none]'* ]] || die 'Lockdown activo'
    fi
    case $(getenforce) in
        Disabled) ;;
        Enforcing|Permissive) command -v chcon >/dev/null && command -v restorecon >/dev/null || die 'Faltan herramientas SELinux' ;;
        *) die 'Estado SELinux desconocido' ;;
    esac
    command -v setfacl >/dev/null || die 'Falta setfacl'
}

bind_ok() {
    local binds ro expected="$1:$dst:rbind"
    if [[ $1 == "$dst" ]]; then expected=''; fi
    binds=$(prop "$usb" BindPaths) && ro=$(prop "$usb" BindReadOnlyPaths) &&
        [[ -z $binds && $ro == "$expected" ]]
}

initial_binary() {
    if absent "$previous"; then
        base=$dst
    elif [[ ! -f $previous || -L $previous ]]; then
        die 'Drop-in de inicio no reconocido'
    fi
    [[ -x $base && -x $dst ]] && bind_ok "$base" || die 'Montaje de filin inesperado'
}

ready() {
    local binary=$1 device=$2 listeners pid env info
    systemctl is-active --quiet "$usb" && bind_ok "$binary" || return 1
    [[ -e $net/awdl0 && $net/wlo1/device/driver/module -ef $modules/rtw88_8821ce &&
       $net/mon0/device/driver/module -ef $modules/rtw88_8821cu &&
       $net/mon0/phy80211 -ef $net/awdlibss0/phy80211 &&
       $(realpath -e "$net/mon0/phy80211/device") == "$device" ]] || return 1
    info=$(iw dev awdlibss0 info) && [[ $info == *'channel 149 (5745 MHz), width: 40 MHz, center1: 5755 MHz'* ]] || return 1
    listeners=$(ss -Htlpn 'sport = :9930') && [[ $listeners =~ \"filin\",pid=([0-9]+), ]] || return 1
    pid=${BASH_REMATCH[1]}
    [[ /proc/$pid/exe -ef $binary && -n $(ss -Htlpn 'sport = :9931') ]] || return 1
    env=$(tr '\0' '\n' < "/proc/$pid/environ") || return 1
    if [[ $binary == "$base" ]]; then
        [[ $env != *"$var="* && ! -e $param ]]
    else
        [[ $(< "$param") == Y ]] && grep -Fx "$var=$selector" <<< "$env" >/dev/null
    fi
}

start_usb() {
    local binary=$1 mtu=$2 device i
    device=$(< "$state/device")
    [[ $mtu =~ ^[1-9][0-9]*$ ]] && bind_ok "$binary" || die 'MTU o bind inesperado'
    systemctl start "$usb"
    for ((i=0;i<45;i++)); do
        if ready "$binary" "$device"; then
            if [[ $(< "$net/mon0/mtu") != "$mtu" ]]; then ip link set dev mon0 mtu "$mtu"; fi
            [[ $(< "$net/mon0/mtu") == "$mtu" ]] || die 'MTU incorrecta'
            return 0
        fi
        sleep 1
    done
    die "No se confirmó USB 149/HT40+ con $binary"
}

unload_usb() {
    local m
    for m in rtw88_8821cu rtw88_usb; do
        if [[ -d $modules/$m ]]; then rmmod "$m"; fi
    done
}

remove_owned() {
    absent "$1" && return 0
    [[ ! -L $1 && $1 -ef $2 ]] || die "Archivo ajeno: $1; se conserva $state"
    rm -- "$1"
}

# ExecStopPost también cubre SIGKILL y errores a mitad del intercambio.
restore() {
    local restart=1
    [[ -d $state && ! -L $state ]] || return 0
    exec 9<"$state"
    flock -x 9
    [[ -f $state/invocation && -n ${INVOCATION_ID:-} && $(< "$state/invocation") == "$INVOCATION_ID" ]] || return 0
    if [[ -e $state/stopping ]]; then
        # Only restart on timeout or activation failure, never undo a manual
        # "Desactivar y salir" after the trial has become ready.
        if [[ -e $state/ready ]]; then
            case $(prop "$usb" ActiveState) in
                inactive|deactivating) restart=0 ;;
            esac
        fi
        until idle; do sleep 2; done
        systemctl stop "$usb"
        remove_owned "$override" "$state/override.conf"
        if [[ -e $state/created-conf ]]; then rmdir --ignore-fail-on-non-empty "$conf" || true; fi
        remove_owned "$selector" "$state/selector"
        systemctl daemon-reload
        if [[ -e $state/swapping ]]; then
            if [[ -e $state/inserting ]]; then
                if [[ -r ${param%/*}/awdl_stats ]]; then
                    printf 'Contadores del módulo USB antes de retirarlo %s\n' "$(cat "${param%/*}/awdl_stats")"
                fi
                unload_usb
                rm -- "$state/inserting"
            fi
            modprobe rtw88_8821cu
            check_modules
            rm -- "$state/swapping"
        fi
        if [[ -e $state/original ]]; then
            cmp -s "$previous" "$state/original" || die 'Cambió el drop-in inicial'
        else
            absent "$previous" || die 'Apareció un drop-in ajeno durante el ensayo'
            base=$dst
        fi
        if ((restart)); then start_usb "$base" "$(< "$state/mtu")"; fi
    fi
    rm -rf -- "$state"
    printf 'Restauración USB terminada.\n'
}

prepare() {
    local script=$1 ko=$2 binary=$3 uid=$4 device=$5
    mkdir -m 0700 -- "$state"
    printf '%s\n' "$INVOCATION_ID" > "$state/invocation"
    install -m 0600 -- "$script" "$state/rollback.sh"
    if [[ $base != "$dst" ]]; then
        install -m 0600 -- "$previous" "$state/original"
    fi
    install -m 0600 -- "$ko" "$state/rtw88_usb.ko"
    install -m 0755 -- "$binary" "$state/filin"
    printf '%s\n' "$device" > "$state/device"
    local mtu
    mtu=$(< "$net/mon0/mtu")
    [[ $mtu =~ ^[1-9][0-9]*$ ]] || die 'MTU inicial desconocida'
    printf '%s\n' "$mtu" > "$state/mtu"
    printf 'auto:00000\n' > "$state/selector"
    setfacl -m "u:$uid:rw-" "$state/selector"
    printf '[Service]\nEnvironment=%s=%s\nBindReadOnlyPaths=\nBindReadOnlyPaths=%s/filin:%s\n' \
        "$var" "$selector" "$state" "$dst" > "$state/override.conf"
    if [[ $(getenforce) != Disabled ]]; then
        chcon --reference="$(modinfo -n rtw88_usb)" -- "$state/rtw88_usb.ko"
        chcon --reference="$base" -- "$state/filin"
        if [[ $base == "$dst" ]]; then
            chcon --reference="$(prop "$usb" FragmentPath)" -- "$state/override.conf"
        else
            chcon --reference="$previous" -- "$state/override.conf"
        fi
    fi
    artifacts "$state/rtw88_usb.ko" "$state/filin"
}

activate() {
    idle || die 'Transferencia activa o sockets inaccesibles'
    touch "$state/stopping"
    systemctl stop "$usb"
    check_modules
    single_device "$(< "$state/device")"
    touch "$state/swapping"
    unload_usb
    touch "$state/inserting"
    insmod "$state/rtw88_usb.ko" awdl_rates=1 "awdl_release=$release"
    [[ $(< "${param%/*}/awdl_release") == "$release" ]] || die "awdl_release inesperado"
    [[ $(< "$param") == Y ]] || die 'awdl_rates no activado'
    modprobe rtw88_8821cu
    if absent "$conf"; then
        mkdir -m 0755 -- "$conf"
        touch "$state/created-conf"
    fi
    ln -T -- "$state/selector" "$selector"
    if [[ $(getenforce) != Disabled ]]; then restorecon "$selector"; fi
    ln -T -- "$state/override.conf" "$override"
    systemctl daemon-reload
    start_usb "$state/filin" 3900
    touch "$state/ready"
}

wait_session() {
    local deadline=$((SECONDS + $1)) remaining
    while ((SECONDS < deadline)); do
        case $(prop "$usb" ActiveState) in
            inactive|deactivating|failed) return 0 ;;
        esac
        remaining=$((deadline - SECONDS))
        if ((remaining > 0)); then sleep "$((remaining > 3 ? 3 : remaining))"; fi
    done
}

main() {
    local mode=${1:-} uid=${3:-} duration=${4-600} script ko binary device
    [[ $EUID == 0 ]] || die 'Se requiere root'
    if [[ $mode == restore-auto && $# == 1 ]]; then restore; return; fi
    if [[ $# == 5 && $5 == --release ]]; then
        release=Y
        set -- "$1" "$2" "$3" "$4"
    fi
    [[ ( $mode == check || $mode == run ) && $# -ge 3 && $# -le 4 &&
       $uid =~ ^[1-9][0-9]{0,9}$ && $duration =~ ^[1-9][0-9]{0,4}$ && $duration -le 86400 ]] &&
        getent passwd "$uid" >/dev/null || die 'Uso: check|run RUTA_MODULO UID [segundos: 1..86400 [--release]]'
    script=$(realpath -e -- "$0")
    binary=${script%/tools/*}/target/release/filin
    ko=$(realpath -e -- "$2")
    absent "$state" && absent "$override" && absent "$selector" && absent /run/hytsidrop-ensayo-ba ||
        die 'Estado inicial o rutas en conflicto'
    initial_binary
    systemctl is-active --quiet "$usb" || die 'Hytsidrop USB no está activo'
    policy
    check_modules
    artifacts "$ko" "$binary"
    device=$(realpath -e "$net/mon0/phy80211/device")
    single_device "$device"
    ready "$base" "$device" && idle || die 'USB no listo, canal incorrecto o transferencia activa'
    printf 'Preflight USB OK.\n'
    [[ $mode == run ]] || return 0
    [[ -n ${INVOCATION_ID:-} && $(prop "$trial" InvocationID) == "$INVOCATION_ID" &&
       $(prop "$trial" MainPID) == "$$" && $(prop "$trial" TimeoutStopUSec) == infinity &&
       $(prop "$trial" ExecStopPost) == *"/usr/bin/bash $state/rollback.sh restore-auto"* ]] || die 'Usa el systemd-run documentado'
    prepare "$script" "$ko" "$binary" "$uid" "$device"
    activate
    printf 'USB listo: 149/HT40+, mon0 MTU 3900, selector %s, %s s.\n' "$selector" "$duration"
    printf 'Retirada USB: %s.\n' "$release"
    wait_session "$duration"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then main "$@"; exit 0; fi
