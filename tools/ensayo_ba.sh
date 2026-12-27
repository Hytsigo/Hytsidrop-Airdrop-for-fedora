#!/usr/bin/env bash
# Ensayo local Fedora/RTL8821CE+CU. Entrada: systemd-run (ver doc) o check.
set -Eeuo pipefail
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME
umask 077

readonly trial=hytsidrop-ensayo-ba.service state=/run/hytsidrop-ensayo-ba
readonly usb=hytsidrop@usb.service radio=wlo1 params=/sys/module/mac80211/parameters
readonly conf=/run/systemd/system/$usb.d
readonly previous=$conf/99-ht-check.conf override=$conf/zz-ensayo-ba.conf
readonly previous_filin=/run/hytsidrop-ht-check filin_dst=/usr/local/libexec/hytsidrop/filin
readonly fast_dir=/usr/local/libexec/hytsidrop/usb-rapido fast_run=/run/hytsidrop-usb-rapido
readonly fast_conf=/etc/systemd/system/$usb.d/50-usb-rapido.conf selector=/run/hytsidrop-upload-rate
readonly resume=/run/hytsidrop-ba-restore-fast
readonly peers=http://127.0.0.1:9930/peers status=http://127.0.0.1:9931/status
readonly trace_root=/sys/kernel/tracing
readonly trace_dir=$trace_root/instances/hytsidrop-ensayo-ba
readonly -a ba_events=(awdl_tx_ba api_start_tx_ba_session api_stop_tx_ba_session drv_ampdu_action)
readonly -a stack=(rtw88_8821cu rtw88_8821ce rtw88_8821c rtw88_usb rtw88_pci rtw88_core mac80211)
readonly -a rtw_probe_stack=(rtw88_core rtw88_pci rtw88_usb rtw88_8821c rtw88_8821ce rtw88_8821cu)
readonly rtw_param=/sys/module/rtw88_core/parameters/awdl_ba_probe
readonly rtw_ht40_param=/sys/module/rtw88_core/parameters/awdl_ba_ht40_mcs7
readonly rx_urbs_param=/sys/module/rtw88_usb/parameters/awdl_rx_urbs
readonly rx_queues_param=$params/awdl_rx_ack_queues
readonly rtw_rx_param=/sys/module/rtw88_core/parameters/awdl_rx_ack_release
readonly rtw_sgi_param=/sys/module/rtw88_core/parameters/awdl_ba_sgi40
readonly rtw_release_param=/sys/module/rtw88_core/parameters/awdl_ba_usb_release
readonly rtw_diag_param=/sys/module/rtw88_core/parameters/awdl_ba_report_diag
readonly rtw_sgi_helper=ieee80211_awdl_ba_sgi40
readonly rtw_ba_helper=ieee80211_awdl_ba_txq_operational
readonly refill_var=HYTSIDROP_TX_BA_REFILL
readonly batch_var=HYTSIDROP_TX_BA_BATCH10
readonly rx_var=HYTSIDROP_RX_BATCH8
readonly rx_ack_buffer_var=HYTSIDROP_RX_ACK_BUFFER_EXPERIMENT
readonly start_var=HYTSIDROP_TX_BA_START
readonly window_var=HYTSIDROP_TX_BA_WINDOW
readonly pollout_var=HYTSIDROP_TX_POLLOUT_QOS_EXPERIMENT

log() { printf '%s\n' "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }
trap 'log "ERROR: fallo en la línea $LINENO; consultar el journal" >&2' ERR
prop() { systemctl show "$1" -p "$2" --value; }
http() { curl -fsS --noproxy '*' --max-time 2 "$1"; }
nm_profile() { nmcli -g GENERAL.CON-UUID device show "$radio"; }
route_ok() { [[ $(ip -4 route get 1.1.1.1) == *" dev $radio "* ]]; }
driver() { realpath -e "/sys/class/net/$1/device/driver/module"; }
usb_path() { realpath -e /sys/class/net/mon0/phy80211/device; }
usb_ht40_ok() {
    local info
    info=$(iw dev awdlibss0 info) &&
        [[ $info == *'channel 149 (5745 MHz), width: 40 MHz, center1: 5755 MHz'* ]]
}
ready() {
    systemctl is-active --quiet "$usb" && http "$status" >/dev/null &&
        http "$peers" >/dev/null && [[ $(driver "$radio") == /sys/module/rtw88_8821ce ]] &&
        [[ $(driver mon0) == /sys/module/rtw88_8821cu ]]
}

filin_pid() {
    local listener
    listener=$(ss -Htlpn 'sport = :9930') || return 1
    [[ $listener =~ \"filin\",pid=([0-9]+), ]] || return 1
    printf '%s\n' "${BASH_REMATCH[1]}"
}

flag_env_ok() {
    local expected=$1 environment=$2 flag=$3 found=0 line
    while IFS= read -r line; do
        [[ $line == "$flag="* ]] || continue
        [[ $expected == 1 && $found == 0 && $line == "$flag=1" ]] || return 1
        found=1
    done <<< "$environment"
    [[ $found == "$expected" ]]
}

pollout_env_ok() { flag_env_ok "$1" "$2" "$pollout_var"; }
stock_pollout_env_ok() {
    local pid environment
    pid=$(filin_pid) && environment=$(tr '\0' '\n' < "/proc/$pid/environ") &&
        flag_env_ok 0 "$environment" "$rx_var" && flag_env_ok 0 "$environment" "$rx_ack_buffer_var" &&
        pollout_env_ok 0 "$environment" && flag_env_ok 0 "$environment" "$window_var" &&
        flag_env_ok 0 "$environment" "$refill_var" && flag_env_ok 0 "$environment" "$batch_var"
}

render_override() {
    printf '[Service]\nEnvironment=HYTSIDROP_TX_BA=1\nBindReadOnlyPaths=\nBindReadOnlyPaths=%s/filin:%s\n' "$state" "$filin_dst"
    if (( ${3:-0} )); then
        printf 'ExecStart=\nExecStart=/usr/local/libexec/hytsidrop/start-radio usb\nExecStartPost=\nExecStopPost=\n'
    fi
    if (( ${4:-0} )); then printf 'Environment=%s=1\n' "$refill_var"; fi
    if (( ${5:-0} )); then printf 'Environment=%s=1\n' "$batch_var"; fi
    if (( ${7:-0} )); then printf 'Environment=%s=1\n' "$rx_var"; fi
    if (( ${6:-0} )); then printf 'Environment=%s=1\n' "$start_var"; fi
    if (( ${8:-0} )); then printf 'Environment=%s=1\n' "$rx_ack_buffer_var"; fi
    if (( ${2:-0} )); then printf 'Environment=%s=1\n' "$window_var"; fi
    if (( $1 )); then printf 'Environment=%s=1\n' "$pollout_var"; fi
}

# Include inbound and outbound (any dynamic port on the AWDL link), also
# half-closed sessions that may still transfer. A failed observation is not idle.
idle() {
    local links
    links=$(ss -Htan6 '( sport = :8771 or dport = :8771 or dev = awdl0 )') || return 2
    ! grep -Eq '^(ESTAB|SYN-SENT|SYN-RECV|FIN-WAIT-1|FIN-WAIT-2|CLOSE-WAIT|LAST-ACK|CLOSING)[[:space:]]' <<< "$links"
}

holders() {
    local entry
    for entry in /sys/module/"$1"/holders/*; do
        [[ ! -L $entry ]] || printf '%s ' "${entry##*/}"
    done
}

check_stack() {
    local m
    for m in "${stack[@]}"; do [[ -d /sys/module/$m ]] || die "Falta $m"; done
    [[ $(holders mac80211) == 'rtw88_core rtw88_pci rtw88_usb ' &&
       $(holders rtw88_core) == 'rtw88_8821c rtw88_pci rtw88_usb ' &&
       $(holders rtw88_8821c) == 'rtw88_8821ce rtw88_8821cu ' &&
       $(holders rtw88_pci) == 'rtw88_8821ce ' && $(holders rtw88_usb) == 'rtw88_8821cu ' &&
       -z $(holders rtw88_8821ce) && -z $(holders rtw88_8821cu) ]] || die 'Dependencias en uso distintas de las previstas'
}

check_artifacts() {
    local ko=$1 binary=$2 probe=${3:-0} stock vermagic config sb exports stock_exports
    stock=$(modinfo -n mac80211)
    vermagic=$(modinfo -F vermagic "$ko")
    [[ -f $stock && $(modinfo -F name "$ko") == mac80211 &&
        $vermagic == "$(uname -r) "* && $vermagic == "$(modinfo -F vermagic "$stock")" &&
        $(modinfo -F depends "$ko") == "$(modinfo -F depends "$stock")" ]] || die 'Módulo incompatible con Fedora en ejecución'
    config=/boot/config-$(uname -r)
    grep -qx 'CONFIG_MAC80211_DEBUGFS=y' "$config" &&
        grep -qx '# CONFIG_MODVERSIONS is not set' "$config" &&
        grep -qx '# CONFIG_MODULE_SIG_FORCE is not set' "$config" || die 'Configuración del kernel distinta de la validada'
    if [[ ${rx_urbs:-} ]]; then
        modinfo -F parmtype "$ko" | grep -Fx 'awdl_rx_ack_queues:bool' >/dev/null ||
            die 'Falta la sonda de colas de mac80211'
    fi
    stock_exports=$(modprobe --show-exports "$stock" | sort)
    exports=$(modprobe --show-exports "$ko" | sort)
    if ((probe)); then
        [[ $exports == *$'\t'"$rtw_ba_helper"$'\n'* || $exports == *$'\t'"$rtw_ba_helper" ]] ||
            die 'Falta el enlace de estación BA para rtw88'
        exports=$(grep -vE "[[:space:]]${rtw_ba_helper}$" <<< "$exports")
        if [[ ${sgi_mode:-} ]]; then
            grep -E "[[:space:]]${rtw_sgi_helper}$" <<< "$exports" >/dev/null ||
                die 'Falta la comprobación de SGI40 por estación'
            exports=$(grep -vE "[[:space:]]${rtw_sgi_helper}$" <<< "$exports")
        fi
    fi
    [[ -n $exports && $exports == "$stock_exports" ]] || die 'ABI de exportaciones distinta'
    modinfo -F parm "$ko" | grep -E '^ibss_(sta_register|tx_ba):' | {
        local count; count=$(wc -l); [[ $count == 2 ]];
    } || die 'Faltan parámetros experimentales'
    [[ $(< /proc/sys/kernel/modules_disabled) == 0 && $(< /sys/module/module/parameters/sig_enforce) == N ]] ||
        die 'Carga de módulos deshabilitada o firma obligatoria'
    sb=$(mokutil --sb-state)
    [[ $sb == 'SecureBoot disabled'* ]] || die 'No se confirmó Secure Boot desactivado'
    if [[ -r /sys/kernel/security/lockdown ]]; then
        [[ $(< /sys/kernel/security/lockdown) == *'[none]'* ]] || die 'Lockdown activo'
    fi
    [[ -x $binary ]] && strings "$binary" | grep -F 'HYTSIDROP_TX_BA' >/dev/null || die 'filin sin soporte TX BA'
    mountpoint -q /sys/kernel/debug || die 'debugfs no está montado'
    findmnt -n -t tracefs --mountpoint "$trace_root" >/dev/null || die 'tracefs no está montado en /sys/kernel/tracing'
    nm --defined-only "$ko" | grep -F ' __tracepoint_awdl_tx_ba' >/dev/null || die 'Módulo sin traza AWDL TX BA'
}

check_rtw_probe() {
    local dir=$1 m ko stock exports original depends stock_depends core_init
    for m in "${rtw_probe_stack[@]}"; do
        ko=$dir/$m.ko
        stock=$(modinfo -n "$m") || return 1
        [[ -f $ko && $(modinfo -F name "$ko") == "$m" &&
           $(modinfo -F vermagic "$ko") == "$(uname -r) "* &&
           $(modinfo -F vermagic "$ko") == "$(modinfo -F vermagic "$stock")" ]] || return 1
        if [[ $m == rtw88_usb && ${rx_urbs:-} ]]; then
            modinfo -F parmtype "$ko" | grep -Fx 'awdl_rx_urbs:uint' >/dev/null || return 1
        fi
        # MODPOST can list mac80211 twice (Fedora symbols and the private export).
        depends=$(modinfo -F depends "$ko" | tr ',' '\n' | sort -u) || return 1
        stock_depends=$(modinfo -F depends "$stock" | tr ',' '\n' | sort -u) || return 1
        [[ $depends == "$stock_depends" ]] || return 1
        # The two device leaf modules have no exports (kmod rejects the query).
        if [[ $m == rtw88_8821ce || $m == rtw88_8821cu ]]; then continue; fi
        exports=$(modprobe --show-exports "$ko" | sort) || return 1
        original=$(modprobe --show-exports "$stock" | sort) || return 1
        if [[ $m == rtw88_core ]]; then
            if [[ ${release_mode:-} ]]; then
                core_init=rtw_core_init_awdl_ba_usb_release
                if [[ ${sgi_mode:-} ]]; then
                    core_init=rtw_core_init_awdl_ba_usb_release_sgi40
                    nm -u "$ko" | grep -E "[[:space:]]U ${rtw_sgi_helper}$" >/dev/null || return 1
                    modinfo -F parm "$ko" | grep -E '^awdl_ba_sgi40:' >/dev/null || return 1
                fi
                if [[ ${rx_release:-} ]]; then
                    core_init=rtw_core_init_awdl_rx_ack
                    modinfo -F parm "$ko" | grep -E '^awdl_rx_ack_release:' >/dev/null || return 1
                    if [[ ${rx_urbs:-} ]]; then
                        modinfo -F parmtype "$ko" | grep -Fx 'awdl_rx_ack_no_ba:bool' >/dev/null || return 1
                    fi
                fi
                modinfo -F parm "$ko" | grep -E '^awdl_ba_usb_release:' >/dev/null || return 1
                modinfo -F parm "$ko" | grep -E '^awdl_ba_report_diag:' >/dev/null || return 1
            elif [[ $exports == *$'\trtw_core_init_awdl_ba_ht40_sn'* ]]; then
                core_init=rtw_core_init_awdl_ba_ht40_sn
                modinfo -F parm "$ko" | grep -E '^awdl_ba_report_diag:' >/dev/null || return 1
            else
                core_init=rtw_core_init_awdl_ba_ht40
                [[ $exports == *$'\trtw_core_init_awdl_ba_ht40'* ]] || return 1
            fi
            exports=${exports/"$core_init"/rtw_core_init}
            modinfo -F parm "$ko" | grep -E '^awdl_ba_probe:' >/dev/null || return 1
            modinfo -F parm "$ko" | grep -E '^awdl_ba_ht40_mcs7:' >/dev/null || return 1
            nm -u "$ko" | grep -E "[[:space:]]U ${rtw_ba_helper}$" >/dev/null || return 1
        elif [[ $m == rtw88_pci || $m == rtw88_usb ]]; then
            nm -u "$ko" | grep -E "[[:space:]]U ${core_init}$" >/dev/null || return 1
        fi
        [[ $exports == "$original" ]] || return 1
    done
}

wait_ready() {
    local i
    for ((i=0;i<45;i++)); do ready && return; sleep 1; done
    return 1
}

restore_wifi() {
    local uuid=$1 i
    for ((i=0;i<15;i++)); do
        if [[ $(nm_profile 2>/dev/null) == "$uuid" ]] && route_ok; then return 0; fi
        sleep 1
    done
    nmcli --wait 35 connection up uuid "$uuid" ifname "$radio" >/dev/null &&
        [[ $(nm_profile) == "$uuid" ]] && route_ok
}

unload_stack() {
    local m
    for m in "${stack[@]}"; do
        if module_present "$m"; then rmmod "$m" || return 1; fi
    done
}

module_present() { [[ -d /sys/module/$1 ]]; }

load_radios() {
    modprobe rtw88_8821ce && modprobe rtw88_8821cu
}

load_rtw_probe() {
    local dir=$1 ht40=${2:-0} m release=0
    local -a core_options=(awdl_ba_probe=1 "awdl_ba_ht40_mcs7=$ht40")
    case ${3:-} in
        '') ;;
        control|release)
            [[ $ht40 == 1 ]] || return 1
            if [[ $3 == release ]]; then release=1; fi
            core_options+=(awdl_ba_report_diag=1 "awdl_ba_usb_release=$release")
            ;;
        *) return 1 ;;
    esac
    case ${4:-} in
        '') ;;
        0|1) [[ -n ${3:-} ]] || return 1; core_options+=("awdl_ba_sgi40=$4") ;;
        *) return 1 ;;
    esac
    case ${5:-} in
        '') ;;
        0|1) [[ ${3:-} == release && -z ${4:-} ]] || return 1
             core_options+=("awdl_rx_ack_release=$5") ;;
        *) return 1 ;;
    esac
    case ${6:-} in
        '') ;;
        4|12) [[ ${5:-} == 1 && ${7:-0} =~ ^[01]$ ]] || return 1
              core_options+=("awdl_rx_ack_no_ba=${7:-0}") ;;
        *) return 1 ;;
    esac
    [[ ${6:-} || ${7:-0} == 0 ]] || return 1
    if [[ ${8:-0} != 0 ]]; then
        [[ $8 == 1 && ${7:-0} == 1 ]] || return 1
        core_options+=(awdl_nonqos_no_ba=1)
    fi
    insmod "$dir/rtw88_core.ko" "${core_options[@]}" || return 1
    for m in "${rtw_probe_stack[@]:1}"; do
        if [[ $m == rtw88_usb && ${6:-} ]]; then
            insmod "$dir/$m.ko" "awdl_rx_urbs=$6" || return 1
        else
            insmod "$dir/$m.ko" || return 1
        fi
    done
}

experimental_stack_loaded() {
    [[ -e $params/ibss_sta_register || -e $params/ibss_tx_ba ||
       -e $rtw_param || -e $rtw_ht40_param || -e $rtw_release_param ||
       -e $rtw_diag_param || -e $rtw_sgi_param || -e $rtw_rx_param ||
       -e $rx_urbs_param || -e $rx_queues_param ]]
}

restore_ba_stack() {
    if experimental_stack_loaded; then unload_stack || return 1; fi
    modprobe mac80211 && load_radios
}

snapshot_rtw_probe() {
    local phy peer rate snapshot
    [[ -f $state/rtw-probe-phy ]] || return 0
    phy=$(< "$state/rtw-probe-phy")
    [[ $phy =~ ^phy[0-9]+$ ]] || return 1
    snapshot=$(< "/sys/kernel/debug/ieee80211/$phy/rtw88_awdl_ba_tx") || return 1
    printf 'BA rtw88 (%s):\n%s\n' "$phy" "$snapshot"
    if [[ -f $state/trace-peer ]]; then
        peer=$(< "$state/trace-peer")
        if rate=$(iw dev awdlibss0 station get "$peer" | grep -E '^[[:space:]]*tx bitrate:'); then
            log "BA rtw88: última muestra RA: $rate"
        fi
    fi
}

start_ba_trace() {
    local phy=$1 event dir filter
    [[ $phy =~ ^phy[0-9]+$ ]] || die 'Nombre de PHY inesperado'
    mkdir -- "$trace_dir"
    touch "$state/trace-owned"
    printf '0\n' > "$trace_dir/tracing_on"
    printf 'mono\n' > "$trace_dir/trace_clock"
    printf '32\n' > "$trace_dir/buffer_size_kb"
    for event in "${ba_events[@]}"; do
        dir=$trace_dir/events/mac80211/$event
        filter='tid == 3'
        # TID 0 API calls can be per packet; retain actual driver transitions.
        if [[ ${rx_urbs:-} && $event == drv_ampdu_action ]]; then
            filter='(tid == 0 || tid == 3)'
        fi
        if [[ $event == awdl_tx_ba || $event == drv_ampdu_action ]]; then
            filter+=" && wiphy_name == \"$phy\""
        fi
        printf '%s\n' "$filter" > "$dir/filter"
        printf '1\n' > "$dir/enable"
    done
    printf '1\n' > "$trace_dir/tracing_on"
}

stop_ba_trace() {
    local peer rc=0 stats event
    [[ -f $state/trace-owned && -d $trace_dir ]] || return 0
    printf '0\n' > "$trace_dir/tracing_on" || return 1
    if [[ -f $state/trace-peer ]]; then
        peer=$(< "$state/trace-peer")
        log 'BA kernel: instantánea de agregación (traza monotónica; ausencia no prueba ausencia por aire)'
        grep -F -- " sta:$peer " "$trace_dir/trace" || rc=$?
        case $rc in
            1) log 'BA kernel: sin eventos para el par';;
            0) :;;
            *) log 'BA kernel: no se pudo leer la traza' >&2;;
        esac
        for stats in "$trace_dir"/per_cpu/cpu*/stats; do
            [[ -r $stats ]] || continue
            if grep -Eq '^(overrun|commit overrun|dropped events):[[:space:]]*[1-9]' "$stats"; then
                log 'BA kernel: el buffer perdió eventos; la traza es parcial' >&2
                break
            fi
        done
    fi
    for event in "${ba_events[@]}"; do
        if [[ -e $trace_dir/events/mac80211/$event/enable ]]; then
            printf '0\n' > "$trace_dir/events/mac80211/$event/enable" || return 1
        fi
    done
    rmdir -- "$trace_dir" || log "BA kernel: instancia desactivada pero no eliminada: $trace_dir" >&2
}

# USB rápida owns its own transport and drops all /run markers on stop.
# Never load its driver on top of the BA stack. Restore only after the
# temporary unit override and the experimental modules have gone away.
fast_unit() {
    [[ -f $fast_conf && ! -L $fast_conf && ! -e $previous && ! -L $previous &&
        -z $(prop "$usb" BindPaths) && -z $(prop "$usb" BindReadOnlyPaths) &&
        $(prop "$usb" ExecStart) == *"$fast_dir/session start ;"* &&
        $(prop "$usb" ExecStartPost) == *"$fast_dir/session ready ;"* &&
        $(prop "$usb" ExecStopPost) == *"$fast_dir/session stop ;"* ]]
}

fast_session() {
    local pid
    fast_unit && usb_ht40_ok && pid=$(filin_pid) &&
        [[ -f $fast_run/loaded && $(< "$fast_run/id") == "$(prop "$usb" InvocationID)" &&
           -e /proc/$pid/exe && /proc/$pid/exe -ef $fast_dir/filin &&
           $(< /sys/class/net/mon0/mtu) == 3900 && $selector -ef $fast_run/selector &&
           $(< "$selector") == auto:00000 &&
           $(< /sys/module/rtw88_usb/parameters/awdl_rates) == Y &&
           $(< /sys/module/rtw88_usb/parameters/awdl_release) == Y &&
           ! -e /sys/module/rtw88_usb/parameters/awdl_vht80 &&
           ! -e $fast_run/burst && ! -e $fast_run/data-socket && ! -e $fast_run/return-24 ]]
}

fast_reference() {
    fast_session && [[ -f $fast_run/single-ack && ! -L $fast_run/single-ack &&
        -f $fast_run/retain-pair && ! -L $fast_run/retain-pair ]] &&
        cmp -s "$fast_run/retain-pair" <(printf 'window\n')
}

finish_fast() {
    local logs i
    [[ -d $resume && ! -L $resume && -f $resume/fast.conf && ! -e $state &&
       ! -e $override ]] && ! experimental_stack_loaded || die 'Sigue presente el estado BA'
    fast_unit && cmp -s "$resume/fast.conf" "$fast_conf" &&
        sha256sum --status -c "$resume/digest" || die 'Cambió la instalación rápida'
    restore_wifi "$(< "$resume/profile")" || die 'wlo1 no recuperó su ruta'
    systemctl start "$usb"
    wait_ready && fast_session && stock_pollout_env_ok || die 'No se recuperó la USB rápida'
    exec 7<"$selector"
    flock -xn 7 && idle && fast_session || die 'El selector rápido está en uso'
    touch "$fast_run/single-ack"
    printf 'window\n' > "$fast_run/retain-pair"
    for ((i=0;i<30;i++)); do
        logs=$(journalctl -q -u "$usb" "_SYSTEMD_INVOCATION_ID=$(prop "$usb" InvocationID)" -o cat --no-pager \
            --grep='AWDL adaptive (pair window|HT40 single-frame ACK|HT40 retain pair)') || logs=
        if [[ $logs == *"pair window "*true* && $logs == *"single-frame ACK "*true* &&
            $logs == *"HT40 retain pair "*true* ]] && fast_reference && route_ok; then
            rm -rf -- "$resume"
            log 'Restauración terminada; USB rápida, ventana de pares y ruta normal verificadas.'
            return
        fi
        sleep .2
    done
    die 'No se confirmaron los marcadores de la USB rápida'
}

restore() {
    local failed=0
    [[ $EUID == 0 ]] || die 'La restauración requiere root'
    if [[ -d $resume && ! -e $state ]]; then
        exec 9<"$resume"
        flock -x 9
        finish_fast
        return
    fi
    [[ -d $state ]] || return 0
    exec 9<"$state"
    flock -x 9
    [[ -d $state ]] || return 0
    if [[ -e $state/stopping ]]; then
        log 'Restauración local: esperando que no haya transferencias AWDL…'
        until [[ ! -e /sys/class/net/awdl0 ]] || idle; do sleep 2; done
        if [[ -f $state/trace-peer ]]; then
            http 'http://127.0.0.1:9930/rx-metrics?n=1' | python3 -I -c '
import json, sys
window = json.load(sys.stdin)["windows"][-1]
print("BA filin:", json.dumps({"runtime_ms": window["start_ms"], **window["ba_qos_total"]}))
' || log 'BA filin: métricas no disponibles' >&2
        fi
        snapshot_rtw_probe || log 'BA rtw88: instantánea de contadores no disponible' >&2
        systemctl stop "$usb" || die 'No se pudo detener USB; se conserva el estado para reintentar'
        stop_ba_trace || die 'No se pudo cerrar la instancia de traza; reintentar restauración local'
        if [[ -e $override || -L $override ]]; then
            if [[ $override -ef $state/override.conf ]]; then rm -- "$override" || failed=1
            else log "Drop-in ajeno detectado: $override" >&2; failed=1; fi
        fi
        systemctl daemon-reload || failed=1
        if [[ -e $state/swapping ]]; then
            restore_ba_stack || die 'No se pudo restaurar la pila instalada; reintentar localmente'
        fi
        if [[ -f $state/fast.conf ]]; then
            ((failed == 0)) && fast_unit && ! experimental_stack_loaded ||
                die 'No se salió de la pila BA; se conserva el estado'
            if [[ -f $state/created-conf ]]; then rmdir "$conf" || log 'Directorio ocupado, se conserva'; fi
            # The installed USB loader rejects a live BA state directory.
            # Keep the recovery files until every live check passes.
            mv -T -- "$state" "$resume"
            finish_fast
            return
        fi
        systemctl start "$usb" || failed=1
        restore_wifi "$(< "$state/profile")" || failed=1
        wait_ready || failed=1
        cmp -s "$previous" "$state/99-original" || failed=1
        [[ $(prop "$usb" BindReadOnlyPaths) == "$previous_filin:$filin_dst:rbind" ]] &&
            ! experimental_stack_loaded || failed=1
        stock_pollout_env_ok || { log "No se confirmó la ausencia de $pollout_var tras restaurar" >&2; failed=1; }
    fi
    ((failed == 0)) || die "Restauración incompleta; se retiene $state para reintentar"
    rm -rf -- "$state"
    log 'Restauración terminada; sin cambios persistentes.'
}

register_live() {
    local uid=$1 pin=$2 ht40=${3:-0} peer local_mac phy_path phy bpf report
    local -a pipeline ht_args=()
    if ((ht40)); then ht_args=(--require-ht40-mcs7); fi
    local_mac=$(< /sys/class/net/mon0/address)
    phy_path=$(realpath -e /sys/class/net/mon0/phy80211)
    phy=${phy_path##*/}
    [[ $(realpath -e /sys/class/net/awdlibss0/phy80211) == "$phy_path" &&
        $(< /sys/class/net/awdlibss0/address) == "$local_mac" ]] || die 'IBSS y monitor no comparten identidad'
    [[ -w /sys/kernel/debug/ieee80211/$phy/netdev:awdlibss0/ibss_sta_register ]] || die 'Registro experimental inaccesible'
    python3 -I "$state/par_ensayo_ba.py" escuchar "$INVOCATION_ID" "$uid" "$pin" "$local_mac" > "$state/seleccion.json" ||
        die 'No se verificó el iPhone antes de cerrar la ventana de selección'
    peer=$(python3 -I -c 'import json,sys; print(json.load(sys.stdin)["mac"])' < "$state/seleccion.json")
    printf '%s\n' "$peer" > "$state/trace-peer"
    bpf="wlan addr2 $peer and wlan addr3 00:25:00:ff:94:73 and (wlan[0] = 0xd0 or wlan[0] = 0x88)"
    log 'Par TLS verificado. Mantén abierto el descubrimiento AirDrop; espera ALTA OK antes de enviar.'
    # tcpdump puede salir por SIGPIPE tras el alta (o por timeout si queda ocioso).
    # El JSON confirmado y el código del consumidor son obligatorios.
    if timeout --kill-after=3s --signal=INT 90s tcpdump -Z root -i mon0 -y IEEE802_11_RADIO -U -s 8192 -w - "$bpf" |
        python3 -E -s -B "$state/awdl_compacto.py" --modelo 14 --peer "$peer" --minimo-kernel --apply --vincular \
            --seleccion-ba "$state/seleccion.json" "${ht_args[@]}" > "$state/alta.json"; then
        pipeline=("${PIPESTATUS[@]}")
    else
        pipeline=("${PIPESTATUS[@]}")
    fi
    report=$(< "$state/alta.json")
    log "$report"
    [[ ${pipeline[1]} == 0 && ${pipeline[0]} =~ ^(0|124|141)$ ]] || die 'Falló la captura o el registro'
    python3 -I -c '
import json, sys
report = json.load(sys.stdin)
if report.get("alta") is not True:
    pending = report.get("revalidacion_pendiente")
    sys.exit(f"Alta BA sin revalidación y evidencia simultáneas: {pending}. "
             "Si el endpoint dejó de escuchar, reinicia el ensayo y vuelve a verificar."
             if pending else "Sin evidencia simultánea reciente de MIF, QoS y ADDBA entrantes")
' <<< "$report" || die 'Alta BA no confirmada'
    [[ $(< "$params/ibss_tx_ba") == "$phy/awdlibss0/$peer/3/00:25:00:ff:94:73" ]] || die 'Vinculación incorrecta'
    iw dev awdlibss0 station get "$peer" >/dev/null || die 'La estación no se ve en awdlibss0'
    if ((ht40)); then usb_ht40_ok || die 'La USB dejó de estar en 149/HT40+ antes del alta'; fi
    local -a video_args=()
    if [[ -n ${4:-} ]]; then video_args=(--video-sha256 "$4"); fi
    if (( ${5:-0} )); then video_args=(--manual); fi
    if [[ ${6:-} ]]; then
        [[ -w /sys/kernel/debug/ieee80211/$phy/rtw88_awdl_rx_ack_flow &&
           $(< "$rtw_rx_param") == "$expected_rx_release" ]] || die 'Sonda de ACK no disponible'
        video_args+=(--rx-probe-phy "$phy")
        if [[ ${7:-} ]]; then
            [[ -w /sys/kernel/debug/ieee80211/$phy/mac80211_awdl_rx_ack_flow &&
               $(< "$rx_queues_param") == Y && $(< "$rx_urbs_param") == "$7" ]] ||
                die 'La configuración de las colas RX cambió durante el alta'
            video_args+=(--rx-urbs "$7")
        fi
    fi
    python3 -I "$state/par_ensayo_ba.py" servir-alta "$INVOCATION_ID" "$uid" "$state/seleccion.json" "${video_args[@]}"
}

main() {
    local mode=${1:-check} script repo ko binary uuid path pid file environment args uid pin
    local rx_release="" expected_rx_release=N rx_urbs="" rx_no_ba=0 expected_no_ba=N
    local sgi_mode="" expected_sgi=N from_fast=0 label_conf=$previous label_bin=$previous_filin
    local ba_batch=0 ba_refill=0 ba_window=0 release_mode="" expected_release=N rtw_probe=0 pollout_qos=0 ht40_mcs7=0 rtw_dir rtw_base expect_ht40=N m
    if [[ $mode == restore-auto ]]; then
        [[ -n ${INVOCATION_ID:-} && -f $state/invocation && $(< "$state/invocation") == "$INVOCATION_ID" ]] || return 0
        restore
        return
    fi
    if [[ $mode == restore ]]; then restore; return; fi
    [[ $mode == check || $mode == run ]] || die 'Uso: ensayo_ba.sh {check | run UID PIN_SHA256} [--from-fast] [--rx-batch8] [--rx-ack-buffer] [--rx-ack-control | --rx-ack-release [--rx-urbs=4|--rx-urbs=12 [--rx-ack-no-ba]]] [--rtw88-probe [--pollout-qos | --ht40-mcs7 [(--usb-control | --usb-release) [--sgi-control | --sgi40]] [--ba-window] [--ba-refill] [--ba-batch10]]] | restore'
    local video_sha='' manual=0 ba_start=0 rx_batch=0 rx_ack_buffer=0
    if (( $# )); then shift; fi
    if [[ $mode == run ]]; then
        uid=${1:-} pin=${2:-}
        [[ $uid =~ ^[1-9][0-9]{0,9}$ && $pin =~ ^[0-9a-f]{64}$ ]] &&
            getent passwd "$uid" >/dev/null || die 'Indica el UID local no root y el pin TLS previo'
        shift 2
    fi
    while (( $# )); do
        case $1 in
            --from-fast) (( ! from_fast )) || die 'Opción repetida: --from-fast'; from_fast=1 ;;
            --rtw88-probe) (( ! rtw_probe )) || die 'Opción repetida: --rtw88-probe'; rtw_probe=1 ;;
            --pollout-qos) (( ! pollout_qos )) || die 'Opción repetida: --pollout-qos'; pollout_qos=1 ;;
            --ba-refill) (( ! ba_refill )) || die 'Opción repetida: --ba-refill'; ba_refill=1 ;;
            --ba-batch10) (( ! ba_batch )) || die 'Opción repetida: --ba-batch10'; ba_batch=1 ;;
            --ba-start) (( ! ba_start )) || die 'Opción repetida: --ba-start'; ba_start=1 ;;
            --rx-batch8) (( ! rx_batch )) || die 'Opción repetida: --rx-batch8'; rx_batch=1 ;;
            --rx-ack-buffer) (( ! rx_ack_buffer )) || die 'Opción repetida: --rx-ack-buffer'; rx_ack_buffer=1 ;;
            --rx-ack-no-ba)
                ((rx_no_ba == 0)) || die 'Opción --rx-ack-no-ba repetida'
                rx_no_ba=1 expected_no_ba=Y ;;
            --rx-urbs=4|--rx-urbs=12)
                [[ -z $rx_urbs ]] || die 'Selecciona una única profundidad USB RX'
                rx_urbs=${1#*=} ;;
            --rx-ack-control|--rx-ack-release)
                [[ -z $rx_release ]] || die 'Selecciona un único modo de liberación de ACK'
                if [[ $1 == --rx-ack-release ]]; then rx_release=1 expected_rx_release=Y; else rx_release=0; fi ;;
            --manual) (( ! manual )) || die 'Opción repetida: --manual'; manual=1 ;;
            --video-sha256=*)
                [[ -z $video_sha && ${1#*=} =~ ^[0-9a-f]{64}$ ]] || die 'SHA-256 de vídeo inválido o repetido'
                video_sha=${1#*=} ;;
            --ba-window) (( ! ba_window )) || die 'Opción repetida: --ba-window'; ba_window=1 ;;
            --sgi40|--sgi-control)
                [[ -z $sgi_mode ]] || die 'Selecciona un único modo SGI'
                if [[ $1 == --sgi40 ]]; then sgi_mode=1 expected_sgi=Y; else sgi_mode=0; fi ;;
            --usb-control|--usb-release)
                [[ -z $release_mode ]] || die 'Selecciona un único modo USB'
                release_mode=${1#--usb-} ;;
            --ht40-mcs7) (( ! ht40_mcs7 )) || die 'Opción repetida: --ht40-mcs7'; ht40_mcs7=1 ;;
            *) die "Argumento de $mode desconocido: $1" ;;
        esac
        shift
    done
    (( ! pollout_qos || rtw_probe )) || die '--pollout-qos requiere --rtw88-probe'
    (( ! rx_ack_buffer || manual )) || die '--rx-ack-buffer requiere --manual (recepción iPhone → PC)'
    (( ! ht40_mcs7 || rtw_probe )) || die '--ht40-mcs7 requiere --rtw88-probe'
    (( ! ht40_mcs7 || ! pollout_qos )) || die '--ht40-mcs7 es incompatible con --pollout-qos'
    (( ! ba_window || ht40_mcs7 )) || die '--ba-window requiere --ht40-mcs7'
    [[ -z $release_mode || $ht40_mcs7 == 1 ]] || die 'La variante USB requiere --ht40-mcs7'
    [[ -z $sgi_mode || -n $release_mode ]] || die 'SGI requiere --usb-control o --usb-release'
    if [[ $rx_release ]]; then
        (( manual )) || die 'La liberación de ACK requiere --manual'
        [[ $release_mode == release ]] || die 'La liberación de ACK requiere --usb-release'
        [[ -z $sgi_mode ]] || die 'La liberación de ACK es incompatible con SGI'
    fi
    [[ -z $rx_urbs || $rx_release == 1 ]] || die '--rx-urbs requiere --rx-ack-release'
    [[ $rx_no_ba == 0 || $rx_urbs ]] || die '--rx-ack-no-ba requiere --rx-urbs'
    [[ $ba_refill == 0 || $release_mode == release ]] || die '--ba-refill requiere --usb-release'
    [[ $ba_batch == 0 || $release_mode == release ]] || die '--ba-batch10 requiere --usb-release'
    (( ! ba_start || ba_batch )) || die '--ba-start requiere --ba-batch10'
    [[ $manual == 0 || -z $video_sha ]] || die '--manual no usa --video-sha256'
    [[ $from_fast == 0 || -n $release_mode ]] || die '--from-fast requiere --usb-control o --usb-release'
    script=$(realpath -e -- "$0")
    repo=$(dirname -- "$(dirname -- "$script")")
    ko=$repo/target/diagnostico/ba-experiment/observe/net/mac80211/mac80211.ko
    binary=$repo/target/release/filin
    if ((rtw_probe)); then
        rtw_base=$repo/target/diagnostico/rtw88-ba-ht40
        if [[ $release_mode ]]; then rtw_base=$repo/target/diagnostico/rtw88-usb-release; fi
        if [[ $sgi_mode ]]; then rtw_base=$repo/target/diagnostico/rtw88-usb-release-sgi40; fi
        ko=$rtw_base/mac80211/net/mac80211/mac80211.ko
        # La variante de recepción reutiliza mac80211 del perfil USB.
        if [[ $rx_release ]]; then rtw_base=$repo/target/diagnostico/rtw88-rx-ack; fi
        if [[ $rx_urbs ]]; then
            ko=$repo/target/diagnostico/mac80211-rx-ack-queues/mac80211/net/mac80211/mac80211.ko
            rtw_base=$repo/target/diagnostico/rtw88-rx-ack-no-ba
        fi
        rtw_dir=$rtw_base/rtw88/drivers/net/wireless/realtek/rtw88
    fi
    check_artifacts "$ko" "$binary" "$rtw_probe"
    check_stack
    if ((rtw_probe)); then
        check_rtw_probe "$rtw_dir" || die 'Juego rtw88 experimental incompleto o incompatible'
    fi
    if ((pollout_qos)); then
        strings "$binary" | grep -F "$pollout_var" >/dev/null || die 'filin sin soporte POLLOUT QoS'
    fi
    if ((ba_window)); then
        strings "$binary" | grep -F "$window_var" >/dev/null || die 'filin sin soporte para --ba-window'
    fi
    environment=$(prop "$usb" Environment) || die 'No se pudo leer el entorno base de USB'
    [[ $environment != *"$rx_var="* ]] || die "$rx_var ya está en USB"
    if ((rx_batch)); then grep -aFq "$rx_var" "$binary" || die 'filin sin lecturas RX en lote'; fi
    [[ $environment != *"$rx_ack_buffer_var="* ]] || die "$rx_ack_buffer_var ya está en USB"
    if ((rx_ack_buffer)); then grep -aFq "$rx_ack_buffer_var" "$binary" || die 'filin sin variante de búfer de retorno'; fi
    [[ $environment != *"$start_var="* ]] || die "$start_var ya está en USB"
    if ((ba_start)); then grep -aFq "$start_var" "$binary" || die 'filin sin arranque BA'; fi
    if ((ba_batch)); then
        grep -aFq "$batch_var" "$binary" || die 'filin sin lotes BA'
    fi
    [[ $environment != *"$batch_var="* ]] || die "$batch_var ya está en USB"
    if ((ba_refill)); then
        grep -aFq "$refill_var" "$binary" || die 'filin sin temporizador BA'
    fi
    [[ $environment != *"$refill_var="* ]] || die "$refill_var ya está en USB"
    [[ $environment != *"$window_var="* ]] || die "$window_var ya está en el entorno base de USB"
    [[ $environment != *"$pollout_var="* ]] || die "$pollout_var ya está en el entorno base de USB"
    if ((from_fast)); then
        [[ $EUID == 0 ]] && fast_reference || die 'Se requiere USB rápida en reposo con ventana de pares y permisos de operador'
        label_conf=$fast_conf
        label_bin=$fast_dir/filin
    else
        [[ -f $previous && -x $previous_filin && $(prop "$usb" BindReadOnlyPaths) == "$previous_filin:$filin_dst:rbind" ]] ||
            die 'Se requiere el perfil histórico o --from-fast'
    fi
    [[ ! -e $resume && ! -e /run/hytsidrop-vht80 && ! -e $state && ! -e $trace_dir &&
       ! -e $override && ! -L $override && -x $filin_dst && -z $(prop "$usb" BindPaths) ]] &&
        ! experimental_stack_loaded ||
        die 'El estado del módulo o los drop-ins difieren del inicial'
    ready || die 'USB o sus procesos locales no están listos'
    if ((ht40_mcs7)); then usb_ht40_ok || die 'La USB no está en 149/HT40+'; fi
    uuid=$(nm_profile)
    [[ $uuid =~ ^[a-f0-9-]{36}$ ]] && route_ok || die 'wlo1 no tiene su perfil activo y ruta normal'
    path=$(usb_path)
    idle || die 'Transferencia AWDL activa o estado de sockets inaccesible'
    log "Preflight OK: Fedora $(uname -r), RTL8821CE/CU, USB activo y ruta por wlo1."
    [[ $mode == run ]] || return 0

    [[ $EUID == 0 && -n ${INVOCATION_ID:-} && $(prop "$trial" InvocationID) == "$INVOCATION_ID" &&
        $(prop "$trial" MainPID) == "$$" &&
        $(prop "$trial" ExecStopPost) == *"$state/rollback.sh restore-auto"* ]] || die 'Usa el systemd-run documentado'
    stock_pollout_env_ok || die "No se confirmó la ausencia de $pollout_var en el filin inicial"
    mkdir -m 0700 -- "$state"
    printf '%s\n' "$INVOCATION_ID" > "$state/invocation"
    install -m 0600 -- "$script" "$state/rollback.sh"
    if ((from_fast)); then
        install -m 0600 -- "$fast_conf" "$state/fast.conf"
        sha256sum "$fast_dir/filin" "$fast_dir/session" "$fast_dir/rtw88_usb.ko" > "$state/digest"
    else
        install -m 0600 -- "$previous" "$state/99-original"
    fi
    install -m 0600 -- "$ko" "$state/mac80211.ko"
    if ((rtw_probe)); then
        install -d -m 0700 -- "$state/rtw88"
        for m in "${rtw_probe_stack[@]}"; do
            install -m 0600 -- "$rtw_dir/$m.ko" "$state/rtw88/$m.ko"
            if [[ $(getenforce) != Disabled ]]; then
                chcon --reference="$(modinfo -n "$m")" -- "$state/rtw88/$m.ko"
            fi
        done
        check_rtw_probe "$state/rtw88" || die 'La copia del juego rtw88 no pasó la verificación'
    fi
    install -m 0755 -- "$binary" "$state/filin"
    for file in awdl_compacto.py ibss_sta.py medir_aire.py medir_estacion.py par_ensayo_ba.py; do
        install -m 0600 -- "$repo/tools/$file" "$state/$file"
    done
    printf '%s\n' "$uuid" > "$state/profile"
    render_override "$pollout_qos" "$ba_window" "$from_fast" "$ba_refill" "$ba_batch" "$ba_start" "$rx_batch" "$rx_ack_buffer" > "$state/override.conf"
    if [[ $(getenforce) != Disabled ]]; then
        chcon --reference="$(modinfo -n mac80211)" -- "$state/mac80211.ko"
        chcon --reference="$label_bin" -- "$state/filin"
        chcon --reference="$label_conf" -- "$state/override.conf"
    fi
    check_artifacts "$state/mac80211.ko" "$state/filin" "$rtw_probe"
    if ((pollout_qos)); then
        strings "$state/filin" | grep -F "$pollout_var" >/dev/null || die 'La copia de filin no tiene soporte POLLOUT QoS'
    fi
    # Probe the live interface and compile BPF before breaking either radio.
    tcpdump -i mon0 -y IEEE802_11_RADIO -ddd 'wlan addr2 02:11:22:33:44:55 and wlan addr3 00:25:00:ff:94:73 and (wlan[0] = 0xd0 or wlan[0] = 0x88)' >/dev/null
    if ((from_fast)); then
        exec 8<"$selector"
        flock -xn 8 && fast_reference || die 'USB rápida ocupada o modificada'
    fi
    idle || die 'Se inició una transferencia antes del corte'
    touch "$state/stopping"
    systemctl stop "$usb"
    touch "$state/swapping"
    unload_stack
    local -a mac_options=(ibss_sta_register=1)
    if [[ $rx_urbs ]]; then mac_options+=(awdl_rx_ack_queues=1); fi
    insmod "$state/mac80211.ko" "${mac_options[@]}"
    [[ -e $params/ibss_tx_ba && $(< "$params/ibss_sta_register") == Y && -z $(< "$params/ibss_tx_ba") ]] ||
        die 'El módulo experimental no arrancó con parámetros esperados'
    if ((rtw_probe)); then
        load_rtw_probe "$state/rtw88" "$ht40_mcs7" "$release_mode" "$sgi_mode" "$rx_release" "$rx_urbs" "$rx_no_ba" || die 'No se pudo cargar el juego rtw88 experimental'
        if [[ $rx_urbs ]]; then
            [[ -r $rx_queues_param && $(< "$rx_queues_param") == Y &&
               -r $rx_urbs_param && $(< "$rx_urbs_param") == "$rx_urbs" ]] ||
                die 'Modo de colas RX inesperado'
            [[ $(< /sys/module/rtw88_core/parameters/awdl_rx_ack_no_ba) == "$expected_no_ba" ]] ||
                die 'Modo BA de ACK de retorno inesperado'
            log "BA RX: awdl_rx_urbs=$rx_urbs awdl_rx_ack_queues=Y awdl_rx_ack_no_ba=$expected_no_ba"
        fi
        [[ -r $rtw_param && $(< "$rtw_param") == Y ]] || die 'Sonda rtw88 no activada'
        if ((ht40_mcs7)); then expect_ht40=Y; fi
        [[ -r $rtw_ht40_param && $(< "$rtw_ht40_param") == "$expect_ht40" ]] || die 'Modo HT40 MCS7 inesperado'
        if [[ $release_mode ]]; then
            if [[ $release_mode == release ]]; then expected_release=Y; fi
            [[ -r $rtw_release_param && $(< "$rtw_release_param") == "$expected_release" &&
               -r $rtw_diag_param && $(< "$rtw_diag_param") == Y ]] || die 'Modo USB o diagnóstico inesperado'
            log "BA rtw88: awdl_ba_usb_release=$expected_release awdl_ba_report_diag=Y"
        fi
        if [[ $sgi_mode ]]; then
            [[ -r $rtw_sgi_param && $(< "$rtw_sgi_param") == "$expected_sgi" ]] || die 'Modo SGI40 inesperado'
            log "BA rtw88: awdl_ba_sgi40=$expected_sgi"
        fi
        if [[ $rx_release ]]; then
            [[ -r $rtw_rx_param && $(< "$rtw_rx_param") == "$expected_rx_release" ]] || die 'Modo de ACK de retorno inesperado'
            log "BA rtw88: awdl_rx_ack_release=$expected_rx_release"
        fi
        log "BA rtw88: awdl_ba_ht40_mcs7=$expect_ht40"
    else
        load_radios
    fi
    if ((from_fast)) && [[ ! -d $conf ]]; then
        mkdir -m 0755 "$conf"
        touch "$state/created-conf"
    fi
    ln -- "$state/override.conf" "$override"
    systemctl daemon-reload
    [[ $(prop "$usb" BindReadOnlyPaths) == "$state/filin:$filin_dst:rbind" ]] || die 'El bind temporal no es efectivo'
    systemctl start "$usb"
    restore_wifi "$uuid" || die 'wlo1 no recuperó la ruta original'
    wait_ready || die 'No volvió el servicio USB'
    [[ $(usb_path) == "$path" && $(iw dev awdlibss0 info) == *'channel 149 (5745 MHz)'* ]] || die 'La USB o el canal cambió'
    if ((ht40_mcs7)); then usb_ht40_ok || die 'La USB no volvió en 149/HT40+'; fi
    if ((from_fast)); then
        [[ ! -e $fast_run && ! -e $selector && ! -e /sys/module/rtw88_usb/parameters/awdl_rates ]] ||
            die 'La sesión rápida sigue activa durante BA'
    fi
    pid=$(filin_pid) || die 'No se pudo identificar el filin en ejecución'
    environment=$(tr '\0' '\n' < "/proc/$pid/environ")
    args=$(tr '\0' '\n' < "/proc/$pid/cmdline")
    cmp -s "$state/filin" "/proc/$pid/exe" &&
        grep -Fx 'HYTSIDROP_TX_BA=1' <<< "$environment" >/dev/null &&
        grep -Fx 'AIRDROP_HT_PROFILE=rtl8821' <<< "$environment" >/dev/null &&
        ! grep -E '^HYTSIDROP_VHT80_AP=' <<< "$environment" >/dev/null &&
        ! grep -E '^--tx-retransmits([=]|$)' <<< "$args" >/dev/null &&
        grep -Fx -- '-F' <<< "$args" >/dev/null || die 'El binario o el perfil de filin no coincide con el ensayo'
    flag_env_ok "$ba_refill" "$environment" "$refill_var" || die 'Temporizador BA inesperado'
    flag_env_ok "$ba_batch" "$environment" "$batch_var" || die 'Configuración de lotes BA inesperada'
    flag_env_ok "$rx_batch" "$environment" "$rx_var" || die 'Configuración de recepción inesperada'
    if ((rx_batch)); then log "BA filin: $rx_var=1 verificado"; fi
    flag_env_ok "$rx_ack_buffer" "$environment" "$rx_ack_buffer_var" || die 'Configuración del búfer de retorno inesperada'
    if ((rx_ack_buffer)); then log "BA filin: $rx_ack_buffer_var=1 verificado; consultar effective_bytes en monitor AF_PACKET SO_SNDBUF"; fi
    flag_env_ok "$ba_start" "$environment" "$start_var" || die 'Configuración de arranque BA inesperada'
    if ((ba_refill)); then log "BA filin: $refill_var=1 verificado"; fi
    flag_env_ok "$ba_window" "$environment" "$window_var" || die "El valor de $window_var difiere del solicitado"
    if ((ba_window)); then log "BA filin: $window_var=1 verificado"; fi
    pollout_env_ok "$pollout_qos" "$environment" || die "El valor efectivo de $pollout_var no coincide con el ensayo"
    if ((pollout_qos)); then log "BA filin: $pollout_var=1 verificado"; fi
    path=$(realpath -e /sys/class/net/mon0/phy80211)
    if ((rtw_probe)); then
        [[ -r /sys/kernel/debug/ieee80211/${path##*/}/rtw88_awdl_ba_tx ]] || die 'Contadores rtw88 inaccesibles'
        printf '%s\n' "${path##*/}" > "$state/rtw-probe-phy"
        snapshot_rtw_probe
    fi
    start_ba_trace "${path##*/}"
    register_live "$uid" "$pin" "$ht40_mcs7" "$video_sha" "$manual" "$rx_release" "$rx_urbs"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then main "$@"; fi
