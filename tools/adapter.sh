#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
set -eu
case "${1:-}" in
  usb) driver=rtw88_8821cu; bus=usb ;;
  internal) driver=rtw88_8821ce; bus=pci ;;
  *) exit 2 ;;
esac
for path in /sys/class/net/*; do
  name=${path##*/}
  [[ $name == wl* && -e $path/phy80211 ]] || continue
  [[ $(basename "$(readlink -f "$path/device/driver")") == "$driver" ]] || continue
  [[ $(basename "$(readlink -f "$path/device/subsystem")") == "$bus" ]] || continue
  echo "$name"
  exit 0
done
exit 1
