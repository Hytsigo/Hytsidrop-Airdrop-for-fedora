#!/usr/bin/env bash
# Exercise the module swap/recovery functions offline. Never call kmod or systemd.
source "$(dirname -- "${BASH_SOURCE[0]}")/ensayo_ba.sh"

declare -A loaded=()
declare -a unloaded=()
attempt=0 fail_at=0 blocked='' expected_ht40=0 active_ht40=''

module_present() { [[ -v loaded[$1] ]]; }
experimental_stack_loaded() {
    [[ ${loaded[mac80211]:-} == probe || ${loaded[rtw88_core]:-} == probe ]]
}
insmod() {
    local m=${1##*/}
    m=${m%.ko}
    ((++attempt != fail_at)) || return 1
    if [[ $m == rtw88_core ]]; then
        if [[ ${expected_mode:-} ]]; then
            if [[ $expected_sgi ]]; then
                [[ $# == 6 && $6 == "awdl_ba_sgi40=$expected_sgi" ]] || return 1
            elif [[ $expected_rx ]]; then
                [[ $6 == "awdl_rx_ack_release=$expected_rx" ]] || return 1
                if [[ $expected_urbs ]]; then
                    [[ $# == $((7+early)) && $7 == "awdl_rx_ack_no_ba=$expected_no_ba" ]] || return 1
                    [[ $early == 0 || $8 == awdl_nonqos_no_ba=1 ]] || return 1
                else
                    [[ $# == 6 ]] || return 1
                fi
            else
                [[ $# == 5 ]] || return 1
            fi
            [[ $4 == awdl_ba_report_diag=1 && $5 == "awdl_ba_usb_release=$expected_release" ]] || return 1
        else
            [[ $# == 3 ]] || return 1
        fi
        [[ $2 == awdl_ba_probe=1 && $3 == "awdl_ba_ht40_mcs7=$expected_ht40" ]] || return 1
        active_ht40=${3#*=}
    elif [[ $m == rtw88_usb && ${expected_urbs:-} ]]; then
        [[ $# == 2 && $2 == "awdl_rx_urbs=$expected_urbs" ]] || return 1
    else
        [[ $# == 1 ]] || return 1
    fi
    loaded[$m]=probe
}
rmmod() {
    [[ $1 != "$blocked" ]] || return 1
    unloaded+=("$1")
    if [[ $1 == rtw88_core ]]; then active_ht40=''; fi
    unset 'loaded[$1]'
}
modprobe() {
    ! experimental_stack_loaded || return 1
    case $1 in
        mac80211) loaded[mac80211]=stock ;;
        rtw88_8821ce|rtw88_8821cu)
            [[ ${loaded[mac80211]:-} == stock ]] || return 1
            loaded[rtw88_core]=stock loaded[rtw88_8821c]=stock
            loaded[rtw88_pci]=stock loaded[rtw88_usb]=stock
            loaded[$1]=stock ;;
        *) return 1 ;;
    esac
}

assert_stock() {
    local m
    for m in "${stack[@]}"; do [[ ${loaded[$m]:-} == stock ]] || return 1; done
    [[ -z $active_ht40 ]]
}

for profile in 0 1 control release control0 control1 release0 release1 ack0 ack1 usb4 usb12 skip12 early12; do
    expected_no_ba=0 early=0
    expected_sgi="" expected_rx="" expected_urbs=""
    expected_mode='' expected_release=0 expected_ht40=1
    case "$profile" in
        0|1) expected_ht40=$profile ;;
        control?|release?) expected_mode=${profile%?} expected_sgi=${profile: -1}
            if [[ $expected_mode == release ]]; then expected_release=1; fi ;;
        usb4|usb12) expected_mode=release expected_release=1 expected_rx=1 expected_urbs=${profile#usb} ;;
        skip12) expected_mode=release expected_release=1 expected_rx=1 expected_urbs=12 expected_no_ba=1 ;;
        early12) expected_mode=release expected_release=1 expected_rx=1 expected_urbs=12 expected_no_ba=1 early=1 ;;
        ack?) expected_mode=release expected_release=1 expected_rx=${profile: -1} ;;
        control) expected_mode=control ;;
        release) expected_mode=release expected_release=1 ;;
    esac
    for ((i=1; i<=${#rtw_probe_stack[@]}+1; i++)); do
        loaded=([mac80211]=probe) unloaded=() attempt=0 fail_at=$i expected=()
        if load_rtw_probe /mock "$expected_ht40" "$expected_mode" "$expected_sgi" "$expected_rx" "$expected_urbs" "$expected_no_ba" "$early"; then
            [[ $i == $((${#rtw_probe_stack[@]}+1)) && $active_ht40 == "$expected_ht40" ]]
        else
            [[ $i -le ${#rtw_probe_stack[@]} && $attempt == "$i" ]]
        fi
        for m in "${stack[@]}"; do if module_present "$m"; then expected+=("$m"); fi; done
        restore_ba_stack
        [[ ${unloaded[*]} == "${expected[*]}" ]]
        assert_stock
    done
done

attempt=0
reject_load() {
    if load_rtw_probe /mock 1 "$@"; then die 'Se aceptó un perfil de ACK inválido'; fi
    [[ $attempt == 0 ]]
}
reject_load control "" 1
reject_load release 1 0
reject_load release 0 1
reject_load release "" 2

reject_load release "" 1 0
reject_load release "" 0 4
reject_load release "" "" 12
reject_load release "" 1 16
reject_load release "" 1 "" 1
reject_load release "" 1 12 2
reject_load release "" 1 12 0 1
reject_load release "" 1 12 1 2

expected_mode='' expected_urbs=''
# If an unload fails midway, keep the experimental stack and allow retry.
loaded=([mac80211]=probe) attempt=0 fail_at=0 blocked=rtw88_usb
load_rtw_probe /mock 1
if restore_ba_stack; then die 'El rollback aceptó una descarga fallida'; fi
[[ ${loaded[rtw88_core]} == probe && ${loaded[mac80211]} == probe ]]
blocked=''
restore_ba_stack
assert_stock

# Baseline, or retry after the modules already reverted: no unload.
unloaded=()
restore_ba_stack
[[ ${#unloaded[@]} == 0 ]]
assert_stock
printf '%s\n' 'OK: rollback simulado (carga completa, fallo en cada módulo, reintento y referencia)'
