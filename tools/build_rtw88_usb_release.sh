#!/usr/bin/env bash
# Offline only. Never replace an existing experiment.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
d=target/diagnostico
base=$d/${1:-rtw88-usb-release}
[[ $base =~ ^target/diagnostico/rtw88-usb-release(-[a-zA-Z0-9_]+)?$ ]]
devel=$PWD/$d/fedora-7.3.4/devel/usr/src/kernels/7.3.4-100.fc43.x86_64
rel=drivers/net/wireless/realtek/rtw88
mac=$base/mac80211/net/mac80211
rtw=$base/rtw88/$rel
mkdir -- "$base"
mkdir -p -- "$mac/tests" "$rtw"
GLOBIGNORE='*.mod.c'
copy_src() {
    local src=$1 dest=$2
    cp -- "$src"/*.{c,h} "$src"/Makefile "$dest/"
}
copy_src "$d/ba-experiment/observe/net/mac80211" "$mac"
copy_src "$d/ba-experiment/observe/net/mac80211/tests" "$mac/tests"
copy_src "$d/ampdu-driver/linux-7.3.4/$rel" "$rtw"
git apply --whitespace=error --directory="$base/mac80211" patches/mac80211-awdl-ba-rtw88-ht40.patch
for patch in tx-probe ht40-mcs7 usb-release; do
    git apply --whitespace=error --directory="$base/rtw88" "patches/rtw88-awdl-ba-$patch.patch"
done
build() {
    make -s -C "$devel" M="$PWD/$1" -j"${JOBS:-8}" modules "${@:2}"
}
build "$mac"
extra=$PWD/$base/mac80211-awdl-private.symvers
awk -F '\t' '$2=="ieee80211_awdl_ba_txq_operational" {print; n++} END {exit n!=1}' "$mac/Module.symvers" > "$extra"
build "$rtw" KBUILD_EXTRA_SYMBOLS="$extra"
git apply --check -R --directory="$base/rtw88" patches/rtw88-awdl-ba-usb-release.patch
modinfo -p "$rtw/rtw88_core.ko"
