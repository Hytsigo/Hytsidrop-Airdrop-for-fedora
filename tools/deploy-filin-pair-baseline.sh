#!/usr/bin/bash
# From the reviewed checkout, in the operator's authorized root session:
# /usr/bin/bash tools/deploy-filin-pair-baseline.sh [deploy|restore|deploy-window|restore-window|deploy-start|restore-start]
set -euo pipefail
export PATH=/usr/sbin:/usr/bin LC_ALL=C
umask 077

unit=hytsidrop@usb.service
fast=/usr/local/libexec/hytsidrop/usb-rapido
installed=$fast/filin
backup=$fast/filin.before-pair-loss
session=/run/hytsidrop-usb-rapido
selector=/run/hytsidrop-upload-rate
expected=47d9ba1df8f8455d60eb655f3aa38ae643837623d0ddcb430fa3c3480d7343bf
base=af6026355b75ae1eada37f784271ec19321ab5704a41bf4be623aa22cae1ff71
table=hytsidrop_pair_maintenance
approval=/run/user/1000/hytsidrop-approval.sock

note() { printf '%s\n' "$*" >&2; }
die() { note "ERROR: $*"; exit 1; }
absent() { [[ ! -e $1 && ! -L $1 ]]; }
prop() { systemctl show "$unit" -p "$1" --value; }
digest() { local value; value=$(sha256sum -- "$1") && printf '%s\n' "${value%% *}"; }
trusted() {
    local mode
    [[ ! -L $1 && $(stat -c %u -- "$1") == 0 ]] || return 1
    mode=$(stat -c %a -- "$1") && (( (8#$mode & 022) == 0 ))
}
network_idle() {
    local links ask
    links=$(ss -Htan '( sport = :8770 or dport = :8770 or sport = :8771 or dport = :8771 or dev = awdl0 )') || return 1
    awk 'NF && ($1 !~ /^(LISTEN|TIME-WAIT|CLOSE)$/ || $2 != 0 || ($1 != "LISTEN" && $3 != 0)) {exit 1}' <<< "$links" || return 1
    ask=$(ss -Hxa) || return 1
    awk -v path="$approval" '($5 == path || $7 == path) && ($2 != "LISTEN" || $3 != 0) {exit 1}' <<< "$ask"
}
variants_off() {
    absent "$session/burst" && absent "$session/retain-pair" && absent "$session/data-socket" && absent "$session/return-24"
}
starting_flags() {
    if [[ ! $window ]]; then variants_off; return; fi
    local marker=$session/retain-pair
    absent "$session/burst" && absent "$session/data-socket" && absent "$session/return-24" &&
        [[ -f $marker && ! -L $marker ]] && trusted "$marker" || return 1
    if [[ ! -s $marker ]]; then return 0; fi
    [[ $action == restore || $startup ]] && cmp -s "$marker" <(printf 'window\n')
}
profile() {
    local cg p exe var card
    [[ $(prop ActiveState) == active && $(prop SubState) == running && -z $(prop Job) ]] || return 1
    invocation=$(prop InvocationID) || return 1
    [[ $invocation =~ ^[[:xdigit:]]{32}$ && -d $session && ! -L $session && -f $session/loaded &&
       $(< "$session/id") == "$invocation" && -f $selector && ! -L $selector &&
       $selector -ef $session/selector ]] || return 1
    card=$(< "$session/card")
    [[ $card == /sys/bus/usb/drivers/rtw88_8821cu/*:* && -L $card && /sys/class/net/mon0/device -ef $card &&
       /sys/class/net/awdlibss0/device -ef $card && ! /sys/class/net/wlo1/device -ef $card ]] || return 1
    [[ $(uname -r) == "$(< "$fast/kernel")" && $(< /sys/class/net/mon0/mtu) == 3900 &&
       $(< /sys/module/rtw88_usb/parameters/awdl_rates) == Y &&
       $(< /sys/module/rtw88_usb/parameters/awdl_release) == Y &&
       $(iw dev awdlibss0 info) == *'channel 149 (5745 MHz), width: 40 MHz, center1: 5755 MHz'* ]] || return 1
    cg=$(prop ControlGroup) && [[ $cg == /* ]] || return 1
    pid=
    while read -r p; do
        exe=$(readlink -- "/proc/$p/exe" 2>/dev/null) || continue
        if [[ $exe == "$installed" ]]; then
            [[ -z $pid ]] || return 1
            pid=$p
        fi
    done < "/sys/fs/cgroup$cg/cgroup.procs" || return 1
    [[ -n $pid && /proc/$pid/exe -ef $installed ]] || return 1
    for var in "HYTSIDROP_UPLOAD_SELECTOR=$selector" "HYTSIDROP_USB_SINGLE_ACK=$session/single-ack" \
               "HYTSIDROP_USB_BURST=$session/burst" "HYTSIDROP_USB_RETAIN_PAIR=$session/retain-pair" \
               "HYTSIDROP_USB_DATA_SOCKET=$session/data-socket"; do
        grep -zxFq -- "$var" "/proc/$pid/environ" || return 1
    done
}
lock_selector() {
    if [[ ${lock:-} ]] && [[ $selector -ef /proc/$$/fd/$lock ]]; then return 0; fi
    if [[ ${lock:-} ]]; then exec {lock}<&-; lock=; fi
    [[ -f $selector && ! -L $selector ]] && exec {lock}< "$selector" || return 1
    if flock -xn "$lock"; then return 0; fi
    exec {lock}<&-
    lock=
    return 1
}
idle() {
    [[ $(prop InvocationID) == "$invocation" && -z $(prop Job) &&
       $selector -ef /proc/$$/fd/$lock && $(< "$selector") == auto:00000 ]] && network_idle
}
wifi_stamp() {
    local route link
    route=$(ip -4 route show default) && link=$(iw dev wlo1 link) || return 1
    [[ $route == *' dev wlo1 '* && $link == 'Connected to '* ]] || return 1
    printf '%s\n' "$(< /sys/class/net/wlo1/ifindex)" "$route" "${link%%$'\n'*}"
}
verify_baseline() {
    local wanted=$1 prior=$2 logs sockets i
    profile && [[ $invocation != "$prior" ]] && lock_selector && idle && variants_off || return 1
    [[ $(digest "$installed") == "$wanted" && $(digest "/proc/$pid/exe") == "$wanted" &&
       $(wifi_stamp) == "$wifi_before" ]] || return 1
    sockets=$(ss -Hltn '( sport = :8771 and dev = awdl0 )') && [[ -n $sockets ]] || return 1
    absent "$session/single-ack" || [[ -f $session/single-ack && ! -L $session/single-ack ]] || return 1
    touch -- "$session/single-ack" || return 1
    for ((i=0; i<30; i++)); do
        logs=$(journalctl -q --no-pager -u "$unit" "_SYSTEMD_INVOCATION_ID=$invocation" "_PID=$pid" \
            --grep='AWDL adaptive HT40 single-frame ACK' -o cat) || logs=
        if [[ ${logs##*$'\n'} == *'single-frame ACK '*true* ]]; then
            idle && variants_off && [[ -f $session/single-ack && ! -L $session/single-ack ]] || return 1
            if [[ $window ]]; then
                if [[ $startup && $wanted == "$expected" ]]; then
                    journalctl -q --no-pager -u "$unit" "_SYSTEMD_INVOCATION_ID=$invocation" "_PID=$pid" \
                        --grep='AWDL upload selector watch active' -o cat | grep -F 'watch active' >/dev/null || {
                            sleep .2
                            continue
                        }
                fi
                if [[ ( $wanted == "$expected" || $startup ) && $use_window ]]; then
                    printf 'window\n' > "$session/retain-pair" || return 1
                    match='AWDL adaptive pair window'
                else
                    touch -- "$session/retain-pair" || return 1
                    match='AWDL adaptive HT40 retain pair'
                fi
                for ((i=0; i<30; i++)); do
                    logs=$(journalctl -q --no-pager -u "$unit" "_SYSTEMD_INVOCATION_ID=$invocation" "_PID=$pid" \
                        --grep="$match" -o cat) || logs=
                    if [[ ${logs##*$'\n'} == *"$match "*true* ]]; then
                        idle && [[ $(wifi_stamp) == "$wifi_before" ]]
                        return
                    fi
                    sleep .2
                done
                return 1
            fi
            return
        fi
        sleep .2
    done
    return 1
}

action=${1:-deploy}
[[ $# -le 1 && $action =~ ^(deploy|restore)(-window|-start)?$ ]] || die 'Uso: deploy | restore | deploy-window | restore-window | deploy-start | restore-start'
window= use_window= startup=
if [[ $action == *-start ]]; then
    startup=1
    action=${action%-start}-window
fi
if [[ $action == *-window ]]; then
    window=1
    action=${action%-window}
    base=$expected
    expected=31386f0b2161847b667bd99a54d880f8f480d5431902fb8587a862438174a9be
    backup=$fast/filin.before-pair-window
    if [[ $startup ]]; then
        base=$expected
        expected=6631c3e74415e5d02ed640c60e9c96ccf5c7776b5c20aa74be30fae855ca99d5
        backup=$fast/filin.before-selector-watch
    fi
fi
[[ $EUID == 0 ]] || die 'Ejecutar desde una sesión de operador root autorizada'
[[ -d $fast && -x $installed ]] && trusted "$fast" && trusted "$installed" || die 'Instalación no confiable'
profile && lock_selector && idle && starting_flags || die 'USB rápida no verificada o hay actividad'
if [[ $window && ( -s $session/retain-pair || ( ! $startup && $action == deploy ) ) ]]; then use_window=1; fi
[[ -f $session/single-ack && ! -L $session/single-ack ]] || die 'El perfil actual no tiene single-ack'
for conflict in /run/hytsidrop-usb-rates /run/hytsidrop-ensayo-ba /etc/hytsidrop-usb-rapido.disabled; do
    absent "$conflict" || die "Perfil incompatible: $conflict"
done
wifi_before=$(wifi_stamp) || die 'No se pudo confirmar la ruta interna por wlo1'
initial=$invocation
original=$(digest "$installed")
if [[ $action == deploy ]]; then
    [[ $original == "$base" ]] || die 'Se requiere la versión base correspondiente'
    absent "$backup" && [[ $original != "$expected" ]] || die 'Ya existe un respaldo o está instalado el artefacto'
    source_file=$(dirname -- "${BASH_SOURCE[0]}")/../target/release/filin
    [[ -f $source_file && $(digest "$source_file") == "$expected" ]] || die 'Artefacto ausente o SHA-256 incorrecto'
    undo=$backup
    wanted=$expected
else
    [[ $original == "$expected" && -f $backup ]] && trusted "$backup" || die 'No hay un respaldo aplicable'
    source_file=$backup
    wanted=$(digest "$backup")
    [[ ! $window || $wanted == "$base" ]] || die 'La copia de referencia no coincide'
    [[ $wanted != "$original" ]] || die 'El respaldo coincide con el binario instalado'
    undo=$fast/.filin-metrics-undo
    absent "$undo" || die "Ya existe $undo; revisar la operación anterior"
fi

tmp= gate= undo_owned= restart= done_ok=
cleanup() {
    local rc=$? prior restored=
    trap - EXIT
    trap '' HUP INT TERM
    if [[ ! $done_ok && $undo_owned ]]; then
        if [[ $undo -ef $installed ]]; then
            restored=1
        elif mv -fT -- "$undo" "$installed"; then
            if [[ ! $restart ]]; then
                restored=1
            elif network_idle && [[ -z $(prop Job) ]] &&
                 { absent "$selector" || { lock_selector && [[ $(< "$selector") == auto:00000 ]]; }; } &&
                 network_idle; then
                prior=$(prop InvocationID)
                if systemctl restart "$unit" && verify_baseline "$original" "$prior"; then restored=1; fi
            fi
        fi
        if [[ $restored ]]; then
            if [[ -e $undo ]]; then rm -f -- "$undo" || rc=1; fi
            note 'Se restauró el binario anterior.'
        else
            note "Rollback incompleto: verificar $installed, $undo y la unidad $unit antes de otro reinicio."
        fi
    fi
    if [[ $tmp ]]; then rm -f -- "$tmp" || rc=1; fi
    if [[ $gate ]]; then
        nft delete table inet "$table" || { note 'No se pudo borrar la tabla temporal; su bloqueo caduca.'; rc=1; }
    fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# The transaction blocks only new TCP handshakes on AWDL, not existing TCP or
# wlo1. The set element expires even if the operator process is killed.
idle || die 'Hay actividad; no se toca la instalación'
nft -f - <<EOF
create table inet $table
add set inet $table awdl_pause { type ifname; flags timeout; elements = { "awdl0" timeout 5m }; }
add chain inet $table rx { type filter hook input priority -150; policy accept; }
add chain inet $table tx { type filter hook output priority -150; policy accept; }
add rule inet $table rx iifname @awdl_pause tcp flags & (syn | ack) == syn drop
add rule inet $table tx oifname @awdl_pause tcp flags & (syn | ack) == syn drop
EOF
gate=1
sleep 1
idle || die 'Hay actividad; no se toca la instalación'
tmp=$(mktemp -- "$fast/.filin-pair.XXXXXX")
cp --preserve=mode,ownership -- "$installed" "$tmp"
dd if="$source_file" of="$tmp" status=none
[[ $(digest "$tmp") == "$wanted" ]] || die 'El binario copiado no coincide con el SHA-256'
if [[ $action == deploy ]]; then grep -aFq 'AWDL adaptive pair totals' "$tmp" || die 'Falta la instrumentación'; fi
if [[ $(getenforce) != Disabled ]]; then chcon --reference="$installed" -- "$tmp"; fi
idle && starting_flags && [[ $(wifi_stamp) == "$wifi_before" ]] || die 'Cambió el estado antes de instalar'
ln -T -- "$installed" "$undo"
undo_owned=1
mv -fT -- "$tmp" "$installed"
tmp=
idle && starting_flags && [[ $(wifi_stamp) == "$wifi_before" ]] || die 'Cambió el estado antes del reinicio'
restart=1
systemctl restart "$unit"
verify_baseline "$wanted" "$initial" || die 'La nueva sesión no pasó la verificación'
done_ok=1
if [[ $action == restore ]]; then rm -- "$backup" "$undo"; fi
printf 'USB: filin PID=%s SHA-256=%s; single-ack sí, burst/data-socket no.\n' "$pid" "$wanted"
if [[ $window ]]; then printf 'retain-pair activo, modo verificado: %s\n' "$match"; fi
