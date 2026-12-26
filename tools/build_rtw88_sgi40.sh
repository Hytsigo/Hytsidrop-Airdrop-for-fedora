#!/usr/bin/env bash
# Offline Fedora build from a fresh copy of the usb-release sources.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
d=target/diagnostico
src=$d/rtw88-usb-release
base=$src-sgi40${1:+-$1}
[[ $base =~ ^target/diagnostico/rtw88-usb-release-sgi40(-[a-zA-Z0-9_]+)?$ ]]
devel=$PWD/$d/fedora-7.3.4/devel/usr/src/kernels/7.3.4-100.fc43.x86_64
mac=mac80211/net/mac80211
rtw=rtw88/drivers/net/wireless/realtek/rtw88
mkdir -- "$base"
GLOBIGNORE='*.mod.c'
for sub in "$mac" "$mac/tests" "$rtw"; do
    mkdir -p -- "$base/$sub"
    cp -- "$src/$sub"/*.{c,h} "$src/$sub/Makefile" "$base/$sub/"
done
git apply --check -R --directory="$base/rtw88" patches/rtw88-awdl-ba-usb-release.patch
for mod in mac80211 rtw88; do
    git apply --whitespace=error --directory="$base/$mod" "patches/$mod-awdl-ba-sgi40.patch"
done
build() {
    make -s -C "$devel" M="$PWD/$base/$1" -j"${JOBS:-8}" modules "${@:2}"
}
build "$mac"
extra=$PWD/$base/mac80211-awdl-private.symvers
awk -F '\t' '$2=="ieee80211_awdl_ba_txq_operational" || $2=="ieee80211_awdl_ba_sgi40" {print; n++} END {exit n!=2}' "$base/$mac/Module.symvers" > "$extra"
build "$rtw" KBUILD_EXTRA_SYMBOLS="$extra"
modinfo -p "$base/$rtw/rtw88_core.ko"
