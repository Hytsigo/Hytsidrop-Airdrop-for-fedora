#!/usr/bin/bash
# Exercise the last rollback phase in a private directory. No kmod, radio or systemd.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
test_script=$(dirname -- "$0")/ensayo_ba.sh
sed -e "s|/run/|$tmp/run/|g" -e "s|/etc/systemd/|$tmp/etc/systemd/|g" \
    -e "s|/sys/module/|$tmp/sys/module/|g" -e "s|/usr/local/libexec/|$tmp/lib/|g" \
    "$test_script" > "$tmp/mock.sh"
source "$tmp/mock.sh"
[[ $(render_override 0 0 1 0 1) == *'Environment=HYTSIDROP_TX_BA_BATCH10=1'* ]]
[[ $(render_override 0 0 1 0) != *'HYTSIDROP_TX_BA_BATCH10'* ]]
[[ $resume == "$tmp/"* && $selector == "$tmp/"* && $fast_run == "$tmp/"* &&
    $fast_conf == "$tmp/"* && $params == "$tmp/"* && $fast_dir == "$tmp/"* ]]
mkdir -p "$resume" "$fast_run" "$fast_dir" "$(dirname "$fast_conf")" "$params"
printf 'profile\n' > "$resume/profile"
printf 'auto:00000\n' > "$selector"
touch "$fast_conf" "$resume/fast.conf" "$fast_dir/filin"
sha256sum "$fast_dir/filin" > "$resume/digest"
prop() {
    case "$2" in
        BindPaths|BindReadOnlyPaths) echo '' ;;
        ExecStart) echo "$fast_dir/session start ;" ;;
        ExecStartPost) echo "$fast_dir/session ready ;" ;;
        ExecStopPost) echo "$fast_dir/session stop ;" ;;
        InvocationID) echo 'test' ;;
        *) return 1 ;;
    esac
}
systemctl() { [[ $* == "start $usb" ]] && touch "$tmp/start"; }
restore_wifi() { [[ $1 == profile ]]; }
wait_ready() { [[ -f $tmp/start ]]; }
stock_pollout_env_ok() { return 0; }
fast_session() { [[ $selector -ef $tmp/run/hytsidrop-upload-rate && $(< "$selector") == auto:00000 ]]; }
route_ok() { return 0; }
idle() { return 0; }
journalctl() { echo 'pair window true HT40 single-frame ACK true HT40 retain pair true'; }

for guard in "$params/ibss_sta_register" "$params/ibss_tx_ba" "$rtw_param" "$rtw_release_param" "$rtw_rx_param" "$rx_urbs_param" "$rx_queues_param" "$override"; do
    mkdir -p "$(dirname "$guard")"
    touch "$guard"
    if (finish_fast) 2>/dev/null; then die "Se permitió arrancar con $guard"; fi
    [[ -d $resume && ! -e $tmp/start ]]
    rm -- "$guard"
done
printf x > "$fast_dir/filin"
if (finish_fast) 2>/dev/null; then die 'Se aceptó un binario alterado'; fi
[[ -d $resume && ! -e $tmp/start ]]
: > "$fast_dir/filin"
finish_fast
[[ ! -e $resume && -f $fast_run/single-ack && $(< "$fast_run/retain-pair") == window ]]
echo 'OK: salida BA, validación del binario y recuperación del perfil rápido'
