#!/usr/bin/env bash
# Requires an already active USB-fast session. Never cycles a service.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin LC_ALL=C
unit=hytsidrop@usb.service
session=/run/hytsidrop-usb-rapido
selector=/run/hytsidrop-upload-rate
fast=/usr/local/libexec/hytsidrop/usb-rapido
installed=$fast/filin
backup=$fast/filin.before-pair-metrics

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
prop() { systemctl show "$unit" -p "$1" --value; }
absent() { [[ ! -e $1 && ! -L $1 ]]; }

case ${1:-} in
    check|baseline|retain-on|retain-off|window-on|window-off|return24-on|return24-off|restore) [[ $# == 1 ]] || die 'Argumentos inesperados' ;;
    stage) [[ $# == 3 && $3 =~ ^[a-f0-9]{64}$ ]] || die 'stage BINARIO SHA256' ;;
    *) die 'Uso: check | stage BINARIO SHA256 | baseline | retain-on | retain-off | window-on | window-off | return24-on | return24-off | restore' ;;
esac
[[ $EUID == 0 ]] || die 'Requiere una terminal de operador root'

[[ $(prop ActiveState) == active ]] || die 'El servicio USB no está activo'
id=$(prop InvocationID)
[[ -n $id && -d $session && ! -L $session && -f $session/loaded &&
   $(< "$session/id") == "$id" && -f $selector && ! -L $selector &&
   $selector -ef $session/selector && -x $installed && ! -L $installed ]] ||
    die 'No es la sesión rápida activa'
[[ -f $fast/kernel && $(uname -r) == "$(< "$fast/kernel")" &&
   $(< /sys/class/net/mon0/mtu) == 3900 ]] || die 'El kernel o la MTU no corresponden al perfil'
[[ $(iw dev awdlibss0 info) == *'channel 149 (5745 MHz), width: 40 MHz, center1: 5755 MHz'* ]] ||
    die 'El perfil no está en 149/HT40+'

cgroup=$(prop ControlGroup)
[[ $cgroup == /* ]] || die 'No se encontró el cgroup del servicio USB'
pid=
while read -r p; do
    exe=$(readlink -- "/proc/$p/exe" 2>/dev/null) || continue
    if [[ $exe == "$installed" || $exe == "$installed (deleted)" ]]; then
        [[ -z $pid ]] || die 'Más de un filin en el servicio'
        pid=$p
    fi
done < "/sys/fs/cgroup$cgroup/cgroup.procs"
[[ -n $pid ]] || die 'El servicio no ejecuta el filin rápido'
for var in "HYTSIDROP_UPLOAD_SELECTOR=$selector" \
           "HYTSIDROP_USB_SINGLE_ACK=$session/single-ack" \
           "HYTSIDROP_USB_BURST=$session/burst" \
           "HYTSIDROP_USB_RETAIN_PAIR=$session/retain-pair" \
           "HYTSIDROP_USB_DATA_SOCKET=$session/data-socket"; do
    grep -zxFq -- "$var" "/proc/$pid/environ" || die 'Entorno de filin incompatible'
done

exec {fd}< "$selector"
flock -xn "$fd" || die 'Otra carga u operación posee el selector'
idle() {
    [[ $(prop InvocationID) == "$id" && $selector -ef /proc/$$/fd/$fd &&
       $(< "$selector") == auto:00000 && -e /proc/$pid/exe ]] || die 'Selector ocupado o cambió la sesión'
    local links status rest
    links=$(ss -Htan6 '( sport = :8770 or dport = :8770 or sport = :8771 or dport = :8771 or dev = awdl0 )') ||
        die 'No se pudo comprobar el estado TCP'
    while read -r status rest; do
        case $status in
            ''|LISTEN|TIME-WAIT|CLOSE) ;;
            *) die "AWDL no está en reposo ($status)" ;;
        esac
    done <<< "$links"
}
standard_flags() {
    [[ -f $session/single-ack && ! -L $session/single-ack ]] || die 'single-ack no está activo; usa baseline'
    absent "$session/burst" && absent "$session/data-socket" || die 'burst o data-socket activo'
}
idle

case $1 in
    return24-on|return24-off)
        grep -zxFq "HYTSIDROP_USB_RETURN_24=$session/return-24" "/proc/$pid/environ" || die 'Sesión sin selector de retorno'
        grep -aFq 'AWDL USB receiver TCP ACK OFDM24 request' "/proc/$pid/exe" || die 'Binario sin selector de retorno'
        if grep -zxFq 'HYTSIDROP_ACK_OFDM24=1' "/proc/$pid/environ"; then die 'OFDM24 fijo en el entorno'; fi
        idle
        ;;
    retain-off) ;;
    *) absent "$session/return-24" || die 'Retira return24 antes de cambiar el perfil' ;;
esac

case $1 in
    return24-on)
        standard_flags
        absent "$session/retain-pair" || die 'Retira retain-pair para aislar la prueba de recepción'
        absent "$session/return-24" || die 'return24 ya está activo'
        touch -- "$session/return-24"
        printf 'Solicitado OFDM24 para ACK TCP de recepción\n'
        ;;
    return24-off)
        rm -f -- "$session/return-24"
        printf 'Retorno TCP de referencia solicitado\n'
        ;;
    check)
        standard_flags
        absent "$session/retain-pair" || die 'retain-pair activo; no es el brazo de control'
        sha256sum -- "/proc/$pid/exe" "$installed"
        printf 'Control en reposo: single-ack sí, burst/data-socket/retain-pair no\n'
        ;;
    stage)
        standard_flags
        absent "$session/retain-pair" || die 'Desactiva retain-pair antes de preparar el control'
        absent "$backup" || die "Ya existe $backup; restaura primero"
        [[ -f $2 ]] || die 'No existe el binario'
        tmp=$(mktemp -- "$fast/.filin-pair.XXXXXX")
        trap 'rm -f -- "$tmp"' EXIT
        install -o root -g root -m 0755 -- "$2" "$tmp"
        digest=$(sha256sum -- "$tmp")
        [[ ${digest%% *} == "$3" ]] || die 'SHA-256 del binario no coincide'
        grep -aFq 'AWDL adaptive pair totals' "$tmp" || die 'No se encontró la instrumentación'
        if [[ $(getenforce) != Disabled ]]; then chcon --reference="$installed" -- "$tmp"; fi
        idle
        ln -T -- "$installed" "$backup"
        if ! mv -fT -- "$tmp" "$installed"; then
            rm -f -- "$backup"
            die 'Falló el reemplazo del binario'
        fi
        printf 'Binario preparado; filin en ejecución no cambió. Respaldo: %s\n' "$backup"
        ;;
    baseline)
        absent "$session/burst" && absent "$session/data-socket" && absent "$session/retain-pair" ||
            die 'Hay una variante activa; no se modifica automáticamente'
        absent "$session/single-ack" || [[ -f $session/single-ack && ! -L $session/single-ack ]] ||
            die 'Marca single-ack inesperada'
        touch -- "$session/single-ack"
        printf 'Control restaurado: single-ack sí, burst/data-socket/retain-pair no\n'
        ;;
    retain-on)
        standard_flags
        absent "$session/retain-pair" || die 'retain-pair ya está activo'
        touch -- "$session/retain-pair"
        printf 'retain-pair activo para el siguiente ensayo\n'
        ;;
    window-on|window-off)
        standard_flags
        marker=$session/retain-pair
        [[ -f $marker && ! -L $marker && $(stat -c %u "$marker") == 0 ]] ||
            die 'Activa retain-on antes de seleccionar la ventana'
        grep -aFq 'AWDL adaptive pair window' "/proc/$pid/exe" || die 'Binario sin ventana de pares'
        idle
        if [[ $1 == window-on ]]; then
            printf 'window\n' > "$marker"
            printf 'Retención por tiempo solicitada (2 ms)\n'
        else
            : > "$marker"
            printf 'Retención original solicitada (dos reintentos)\n'
        fi
        ;;
    retain-off)
        standard_flags
        rm -f -- "$session/retain-pair"
        printf 'retain-pair retirado\n'
        ;;
    restore)
        standard_flags
        absent "$session/retain-pair" || die 'Retira retain-pair antes de restaurar'
        [[ -f $backup && ! -L $backup ]] || die 'No hay respaldo válido'
        mv -fT -- "$backup" "$installed"
        printf 'Respaldo restaurado; filin en ejecución no cambió\n'
        ;;
esac
