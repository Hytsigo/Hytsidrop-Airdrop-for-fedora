#!/usr/bin/bash
# Exercise provisioning, upgrades and USB dispatch without touching the host.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp"/{tools,desktop,target/release,etc/systemd/system,etc/polkit-1/rules.d,run,bin}
cp tools/{*.py,*.service,60-usb-ba.conf,start-radio,adapter.sh,airdropd.sh} "$tmp/tools/"
cp desktop/wake.py "$tmp/desktop/"
for f in install-system.sh install-usb-ba.sh usb-ba-files.sh usb-ba-session.sh; do
    sed -e "s|/usr/local/libexec/|$tmp/lib/|g;s|/etc/|$tmp/etc/|g;s|/run/|$tmp/run/|g;s|/sys/|$tmp/sys/|g" \
        -e 's/\$EUID == 0/1 == 1/' -e '/^export PATH=/d' "tools/$f" > "$tmp/tools/$f"
done
cd "$tmp"
export PATH="$tmp/bin:$PATH" SUDO_USER=test SUDO_UID=1001 INVOCATION_ID=test
for cmd in restorecon tcpdump getent; do ln -s /usr/bin/true "bin/$cmd"; done
printf '#!/bin/bash\n[[ $1 != is-active ]]\n' > bin/systemctl
chmod +x bin/systemctl
printf '#!/bin/bash\necho 7.3.4-100.fc43.x86_64\n' > bin/uname
printf '#!/bin/bash\necho Disabled\n' > bin/getenforce
printf '#!/bin/bash\necho awdl_nonqos_no_ba:bool\n' > bin/modinfo
chmod +x bin/{uname,getenforce,modinfo}
touch target/release/{filin,luftlift}
base=$tmp/lib/hytsidrop
profile=$base/usb-ba
drop=$tmp/etc/systemd/system/hytsidrop@usb.service.d/60-usb-ba.conf
mac=target/diagnostico/mac80211-rx-ack-queues/mac80211/net/mac80211
driver=target/diagnostico/rtw88-rx-start/rtw88/drivers/net/wireless/realtek/rtw88
mkdir -p "$mac" "$driver"
touch "$mac/mac80211.ko" "$driver"/rtw88_{core,usb,pci,8821c,8821cu,8821ce}.ko
cat >tools/ensayo_ba.sh <<'STUB'
check_artifacts() { [[ -f "$1" && -x "$2" ]]; }
check_rtw_probe() { [[ ! -f reject ]]; }
fast_dir=$root/usb-rapido fast_conf=$root/fast.conf
state=$root/trial resume=$root/resume fast_run=$root/live selector=$root/selector
nm_profile() { printf '%036d\n' 1; }
experimental_stack_loaded() { return 1; }
route_ok() { return 0; }
check_stack() { :; }
log() { :; }
STUB
bash tools/install-system.sh
[[ ! -e $profile && ! -e $drop ]]
pin=$(printf '%064d' 1)
touch reject
if bash tools/install-usb-ba.sh "$pin"; then exit 1; fi
[[ ! -e $profile && ! -e $drop && ! -e $base/usb-ba-wake.py ]]
rm reject
bash tools/install-usb-ba.sh "$pin"
[[ -e $drop && -e $profile/par_usb.py && $(< "$profile/pin") == "$pin" ]]
printf 'update\n' >target/release/filin
bash tools/install-system.sh
[[ $(< "$profile/filin") == update && $(< "$profile/pin") == "$pin" ]]
cmp tools/60-usb-ba.conf "$drop"
cat >"$base/start-radio" <<'STUB'
#!/bin/bash
set -eu
[[ $1 == usb ]]
if [[ -z ${HYTSIDROP_TX_BA:-} ]]; then echo stock; exit 0; fi
[[ $HYTSIDROP_TX_BA == 1 && $HYTSIDROP_TX_BA_BATCH10 == 1 &&
   $HYTSIDROP_TX_BA_START == 1 && $HYTSIDROP_TX_BA_WINDOW == 1 &&
   $HYTSIDROP_RX_BATCH8 == 1 && $HYTSIDROP_RX_ACK_BUFFER_EXPERIMENT == 1 &&
   $HYTSIDROP_TAP_GRO == 1 && $HYTSIDROP_TX_POLLOUT_EXPERIMENT == 1 &&
   $HYTSIDROP_TX_SNDBUF_EXPERIMENT == short && -z ${HYTSIDROP_RX_RETURN_SOCKET_EXPERIMENT:-} ]]
echo bidirectional
STUB
sed -i '/^case .* in$/i available() { return 0; }\nactivate() { return 0; }' "$profile/session"
touch etc/hytsidrop-usb-ba.disabled
[[ $(bash "$profile/session" start) == stock ]]
rm etc/hytsidrop-usb-ba.disabled
mkdir "$base/usb-rapido"
echo 'echo legacy' >"$base/usb-rapido/session"
touch "$base/fast.conf"
echo unknown >"$profile/kernel"
[[ $(bash "$profile/session" start) == legacy ]]
uname -r >"$profile/kernel"
[[ $(bash "$profile/session" start) == bidirectional && -f run/hytsidrop-usb-ba/active ]]
if bash tools/install-system.sh 2>/dev/null; then exit 1; fi
echo 'OK: instalación limpia, fallo recuperable, actualización y prioridad USB bidireccional'
