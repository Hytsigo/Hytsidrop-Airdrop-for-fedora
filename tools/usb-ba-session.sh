#!/usr/bin/bash
# Installed alongside a private copy of the tested stack. Never replace Fedora's modules.
set -euo pipefail
root=/usr/local/libexec/hytsidrop
bundle=$root/usb-ba
run=/run/hytsidrop-usb-ba
mask=$(umask)
source "$bundle/ensayo_ba.sh"
rx_urbs=12 rx_release=1 release_mode=release ht40_mcs7=1

available() {
    local nic
    local -a cards=(/sys/bus/usb/drivers/rtw88_8821cu/*:*)
    [[ ${#cards[@]} == 1 && -L ${cards[0]} ]] || return 1
    nic=$("$root/adapter.sh" usb) || return 1
    [[ /sys/class/net/$nic/device -ef ${cards[0]} &&
       $(< "/sys/class/net/$nic/operstate") != up &&
       ! -e /sys/class/net/mon0 && ! -e /sys/class/net/awdl0 &&
       ! -e /sys/class/net/awdlibss0 ]] || return 1
    local addresses
    addresses=$(ip -o addr show dev "$nic") && [[ -z $addresses ]]
}

eligible_ba() {
    [[ -n ${INVOCATION_ID:-} && ! -e $run && ! -e $state && ! -e $resume &&
       ! -e $fast_run && ! -e $selector && ! -e /etc/hytsidrop-usb-ba.disabled &&
       ! -e /etc/hytsidrop-usb-rapido.disabled && ! -e /run/hytsidrop-vht80 &&
       $(uname -r) == "$(< "$bundle/kernel")" && $(< "$bundle/pin") =~ ^[a-f0-9]{64}$ &&
       $uuid =~ ^[0-9a-f-]{36}$ ]] || return 1
    ! experimental_stack_loaded && route_ok && available &&
        (check_stack; check_artifacts "$bundle/mac80211.ko" "$bundle/filin" 1
         check_rtw_probe "$bundle" &&
         modinfo -F parmtype "$bundle/rtw88_core.ko" | grep -Fx 'awdl_nonqos_no_ba:bool' >/dev/null)
}

owned() {
    [[ -n ${INVOCATION_ID:-} && -f $run/id && $(< "$run/id") == "$INVOCATION_ID" ]]
}

recover() {
    owned || return 0
    restore_ba_stack || return 1
    restore_wifi "$(< "$run/profile")" || return 1
    rm -f "$run"/{id,profile,active}
    rmdir "$run"
}

activate() {
    unload_stack || return 1
    insmod "$bundle/mac80211.ko" ibss_sta_register=1 awdl_rx_ack_queues=1 || return 1
    load_rtw_probe "$bundle" 1 release "" 1 12 1 1 || return 1
    [[ $(< "$params/ibss_sta_register") == Y && -z $(< "$params/ibss_tx_ba") &&
       $(< "$rtw_ht40_param") == Y && $(< "$rtw_release_param") == Y &&
       $(< "$rtw_rx_param") == Y && $(< "$rx_queues_param") == Y &&
       $(< "$rx_urbs_param") == 12 && $(< /sys/module/rtw88_core/parameters/awdl_rx_ack_no_ba) == Y &&
       $(< /sys/module/rtw88_core/parameters/awdl_nonqos_no_ba) == Y ]] ||
        return 1
    restore_wifi "$uuid" || return 1
    local i
    for ((i=0;i<30;i++)); do
        if available; then return 0; fi
        sleep .2
    done
    return 1
}

case ${1:-} in
    start)
        uuid=$(nm_profile 2>/dev/null) || uuid=
        if eligible_ba; then
            mkdir -m 0700 "$run"
            printf '%s\n' "$uuid" > "$run/profile"
            printf '%s\n' "$INVOCATION_ID" > "$run/id"
            if activate; then
                touch "$run/active"
                export BIN_DIR="$bundle" HYTSIDROP_TX_BA=1 HYTSIDROP_TX_BA_BATCH10=1
                export HYTSIDROP_TX_BA_START=1 HYTSIDROP_TX_BA_WINDOW=1
                export HYTSIDROP_RX_BATCH8=1 HYTSIDROP_RX_ACK_BUFFER_EXPERIMENT=1
                # Keep the measured USB settings even without the older drop-in.
                export HYTSIDROP_TAP_GRO=1 HYTSIDROP_TX_POLLOUT_EXPERIMENT=1
                export HYTSIDROP_TX_SNDBUF_EXPERIMENT=short
                log 'USB BA: perfil bidireccional activo; esperando al iPhone verificado'
                umask "$mask"
                exec "$root/start-radio" usb
            fi
            recover
        fi
        log 'USB BA: se usará el perfil anterior'
        ;;
    ready)
        for ((i=0;i<400;i++)); do
            if [[ -e $run/active || -e /sys/class/net/awdl0 ]]; then break; fi
            sleep .2
        done
        if owned; then
            for ((i=0;i<180;i++)); do
                if [[ -e /sys/class/net/awdl0 ]] && usb_ht40_ok; then exit 0; fi
                sleep .2
            done
            die 'USB BA: no se confirmó awdl0 en HT40+'
        fi ;;
    stop)
        if owned; then
            if [[ $(systemctl is-system-running 2>/dev/null || :) == stopping ]]; then exit 0; fi
            recover
            exit 0
        fi ;;
    *) exit 2 ;;
esac
umask "$mask"
if [[ -f $fast_conf && -f $fast_dir/session ]]; then
    exec /usr/bin/bash "$fast_dir/session" "$1"
fi
# A fresh installation does not need the previous experimental transport.
if [[ $1 == start ]]; then exec "$root/start-radio" usb; fi
