#!/usr/bin/env bash
# Build just the USB transport. Never install or replace a distribution module.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
[[ $# == 0 || ( $# == 1 && $1 == --vht80 ) ]] || exit 2
release=7.3.4-100.fc43.x86_64
[[ $(uname -r) == "$release" ]]
d=target/diagnostico
rel=drivers/net/wireless/realtek/rtw88
src=$d/ampdu-driver/linux-7.3.4/$rel
devel=$PWD/$d/fedora-7.3.4/devel/usr/src/kernels/$release
cmp "/boot/config-$release" "$devel/.config"
out=$(mktemp -d "$d/usb-rates.XXXXXXXX")
mkdir -p "$out/$rel"
dir=$out/$rel
cp "$src"/*.h "$src/usb.c" "$dir/"
printf 'obj-m := rtw88_usb.o\nrtw88_usb-y := usb.o\n' > "$dir/Makefile"
ko=$dir/rtw88_usb.ko
build() {
    make -s -C "$devel" M="$PWD/$dir" -j4 modules >&2
    [[ $(modinfo -F vermagic "$ko") == "$(modinfo -F vermagic rtw88_usb)" ]]
    [[ $(modinfo -F depends "$ko") == "$(modinfo -F depends rtw88_usb)" ]]
}
build
xz -dc -- "$(modinfo -n rtw88_usb)" > "$out/fedora.ko"
mv "$ko" "$out/control.ko"
for name in fedora control; do
    objcopy -O binary --only-section=.text "$out/$name.ko" "$out/$name.text"
    test -s "$out/$name.text"
done
cmp "$out/fedora.text" "$out/control.text"
git apply --whitespace=error --directory="$out" patches/rtw88-usb-awdl-rates.patch
if [[ ${1:-} == --vht80 ]]; then
    git apply --whitespace=error --directory="$out" patches/rtw88-usb-awdl-vht80.patch
fi
build
modinfo -p "$ko" | grep -q '^awdl_rates:'
echo "$PWD/$ko"
