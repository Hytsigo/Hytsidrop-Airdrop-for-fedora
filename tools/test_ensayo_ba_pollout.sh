#!/usr/bin/env bash
# Offline: never run the real artifact, service or radio checks.
source "$(dirname -- "${BASH_SOURCE[0]}")/ensayo_ba.sh"

check_artifacts() {
    printf 'preflight: %s/%s/%s\n' "$rtw_probe" "$pollout_qos" "$ht40_mcs7"
    exit 0
}
getent() { [[ $* == 'passwd 1000' ]]; }

pin=$(printf '%064d' 0)
[[ $(main) == 'preflight: 0/0/0' ]]
[[ $(main check --rtw88-probe) == 'preflight: 1/0/0' ]]
[[ $(main check --rtw88-probe --pollout-qos) == 'preflight: 1/1/0' ]]
[[ $(main run 1000 "$pin" --pollout-qos --rtw88-probe) == 'preflight: 1/1/0' ]]
[[ $(main run 1000 "$pin" --ht40-mcs7 --rtw88-probe) == 'preflight: 1/0/1' ]]

reject() {
    local message=$1 output
    shift
    if output=$(main "$@" 2>&1); then die "Se aceptó $*"; fi
    [[ $output == *"$message"* ]]
}
reject 'requiere --rtw88-probe' check --pollout-qos
reject 'requiere --rtw88-probe' run 1000 "$pin" --pollout-qos
reject 'Opción repetida: --pollout-qos' check --rtw88-probe --pollout-qos --pollout-qos
reject 'requiere --rtw88-probe' check --ht40-mcs7
reject 'incompatible con --pollout-qos' check --rtw88-probe --ht40-mcs7 --pollout-qos
reject 'Opción repetida: --ht40-mcs7' check --rtw88-probe --ht40-mcs7 --ht40-mcs7
reject 'desconocido' check --rtw88-probe --typo

for variant in --usb-control --usb-release; do
    [[ $(main check --rtw88-probe --ht40-mcs7 "$variant") == 'preflight: 1/0/1' ]]
    reject 'requiere --ht40-mcs7' check --rtw88-probe "$variant"
    reject 'único modo USB' check --rtw88-probe --ht40-mcs7 "$variant" "$variant"
done
reject 'único modo USB' check --ht40-mcs7 --rtw88-probe --usb-control --usb-release
reject 'requiere --ht40-mcs7' check --rtw88-probe --ba-window
reject 'Opción repetida: --ba-window' check --ba-window --ba-window
[[ $(main check --ba-window --ht40-mcs7 --rtw88-probe --usb-release) == 'preflight: 1/0/1' ]]
for sgi in --sgi-control --sgi40; do
    reject 'SGI requiere' check --rtw88-probe --ht40-mcs7 "$sgi"
    for mode in --usb-release --usb-control; do
        [[ $(main check --ht40-mcs7 --rtw88-probe "$mode" "$sgi") == 'preflight: 1/0/1' ]]
    done
done
reject 'único modo SGI' check --sgi-control --sgi40
control=$(render_override 0)
[[ $(render_override 0 1) == "$control"$'\n'"Environment=$window_var=1" ]]
flag_env_ok 1 "$window_var=1" "$window_var"
if flag_env_ok 0 "$window_var=1" "$window_var"; then die 'Variable BA inesperada ignorada'; fi
variant=$(render_override 1)
[[ $control != *"$pollout_var"* ]]
[[ $variant == "$control"$'\n'"Environment=$pollout_var=1" ]]

baseline=$'HYTSIDROP_TX_POLLOUT_EXPERIMENT=1\nHYTSIDROP_TX_BA=1'
pollout_env_ok 0 "$baseline"
pollout_env_ok 1 "$baseline"$'\n'"$pollout_var=1"
for environment in "$baseline" "$pollout_var=0" "$pollout_var=10" "$pollout_var=1"$'\n'"$pollout_var=1"; do
    if pollout_env_ok 1 "$environment"; then die 'Se aceptó un entorno incorrecto para la variante'; fi
done
if pollout_env_ok 0 "$pollout_var=1"; then die 'La verificación de control/rollback aceptó la variable'; fi
printf '%s\n' 'OK: opciones, drop-in y entorno efectivo POLLOUT QoS'

reject 'requiere --usb-control o --usb-release' check --from-fast
reject 'requiere --usb-release' check --ba-refill --rtw88-probe --ht40-mcs7 --usb-control
reject 'Opción repetida: --from-fast' check --from-fast --from-fast
reject 'Opción repetida: --ba-refill' check --ba-refill --ba-refill
[[ $(main check --from-fast --rtw88-probe --ht40-mcs7 --usb-release --ba-refill) == 'preflight: 1/0/1' ]]
fast=$(render_override 0 0 1 0)
[[ $fast == *$'ExecStart=\nExecStart=/usr/local/libexec/hytsidrop/start-radio usb\nExecStartPost=\nExecStopPost=' ]]
[[ $control != *ExecStart* && $fast != *"$refill_var"* ]]
[[ $(render_override 0 0 1 1) == "$fast"$'\n'"Environment=$refill_var=1" ]]
echo 'OK: aislamiento de la USB rápida y temporizador BA opcional'
[[ $(main check --rx-batch8 --manual) == 'preflight: 0/0/0' ]]
reject 'Opción repetida: --rx-batch8' check --rx-batch8 --rx-batch8
[[ $control != *"$rx_var"* ]]
[[ $(render_override 0 0 0 0 0 0 1) == "$control"$'\n'"Environment=$rx_var=1" ]]
echo 'OK: selección independiente de lotes de recepción'
reject 'requiere --manual' check --rx-ack-buffer
reject 'Opción repetida: --rx-ack-buffer' check --manual --rx-ack-buffer --rx-ack-buffer
[[ $(main check --manual --rx-ack-buffer) == 'preflight: 0/0/0' ]]
[[ $(main run 1000 "$pin" --rx-batch8 --rx-ack-buffer --manual) == 'preflight: 0/0/0' ]]
[[ $control != *"$rx_ack_buffer_var"* ]]
[[ $(render_override 0 0 0 0 0 0 1 1) == "$control"$'\n'"Environment=$rx_var=1"$'\n'"Environment=$rx_ack_buffer_var=1" ]]
flag_env_ok 1 "$rx_ack_buffer_var=1" "$rx_ack_buffer_var"
if flag_env_ok 0 "$rx_ack_buffer_var=1" "$rx_ack_buffer_var"; then die 'La verificación de rollback aceptó la variante de retorno'; fi
echo 'OK: búfer del retorno optativo, independiente de RX batch8'

rx_base=(--rtw88-probe --ht40-mcs7 --usb-release)
for opt in --rx-ack-control --rx-ack-release; do
    reject 'requiere --manual' check "${rx_base[@]}" "$opt"
    reject 'requiere --usb-release' check --manual "$opt"
    reject 'requiere --usb-release' check --manual --rtw88-probe --ht40-mcs7 --usb-control "$opt"
    reject 'incompatible con SGI' check --manual "${rx_base[@]}" --sgi-control "$opt"
    reject 'único modo de liberación' check --manual "${rx_base[@]}" "$opt" "$opt"
done
reject 'único modo de liberación' check --rx-ack-control --rx-ack-release
check_artifacts() {
    [[ $1 == */target/diagnostico/rtw88-usb-release/mac80211/net/mac80211/mac80211.ko &&
       $rtw_dir == */target/diagnostico/rtw88-rx-ack/rtw88/drivers/net/wireless/realtek/rtw88 ]] || die 'Árbol inesperado'
    printf '%s-%s\n' "$rx_release" "$expected_rx_release"
    exit 0
}
rx_flags=("${rx_base[@]}" --from-fast --ba-batch10 --ba-window --ba-start --rx-batch8 --rx-ack-buffer --manual)
[[ $(main check "${rx_flags[@]}" --rx-ack-control) == 0-N ]]
[[ $(main run 1000 "$pin" "${rx_flags[@]}" --rx-ack-release) == 1-Y ]]
echo 'OK: control y variante de liberación de ACK comparten módulos'

reject 'requiere --rx-ack-release' check --rx-urbs=4
reject 'requiere --rx-ack-release' check "${rx_flags[@]}" --rx-ack-control --rx-urbs=12
reject 'única profundidad' check --rx-urbs=4 --rx-urbs=12
reject 'desconocido' check --rx-urbs=24
reject 'requiere --rx-urbs' check --rx-ack-no-ba
reject 'repetida' check --rx-ack-no-ba --rx-ack-no-ba
check_artifacts() {
    [[ $1 == */mac80211-rx-ack-queues/mac80211/net/mac80211/mac80211.ko &&
       $rtw_dir == */rtw88-rx-ack-no-ba/rtw88/drivers/net/wireless/realtek/rtw88 ]] || die 'Árbol de colas RX inesperado'
    printf '%s-%s-%s\n' "$rx_urbs" "$rx_release" "$expected_no_ba"
    exit 0
}
for depth in 4 12; do
    [[ $(main check "${rx_flags[@]}" --rx-ack-release --rx-urbs="$depth") == "$depth-1-N" ]]
    [[ $(main run 1000 "$pin" "${rx_flags[@]}" --rx-ack-release --rx-urbs="$depth" --rx-ack-no-ba) == "$depth-1-Y" ]]
done
echo 'OK: colas ACK con 4 o 12 lecturas USB'
