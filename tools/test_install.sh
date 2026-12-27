#!/usr/bin/env bash
# Exercise both installation routes with isolated destinations and no privileges.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
repo="$tmp/source tree"
mkdir -p "$repo"/{tools,desktop,assets} "$tmp"/{bin,run,etc/polkit-1/rules.d,etc/systemd/system}
cp Cargo.lock "$repo/"
cp assets/icon.svg "$repo/assets/"
cp desktop/{*.py,hytsidrop,hytsidrop.desktop,hytsidrop-ui.service} "$repo/desktop/"
cp tools/{start-radio,airdropd.sh,hytsidrop@.service} "$repo/tools/"
for script in install.sh tools/install-system.sh tools/install-user.sh; do
    sed -e "s|/usr/local/libexec/|$tmp/lib/|g;s|/etc/|$tmp/etc/|g;s|/run/|$tmp/run/|g" \
        -e 's/EUID != 0/1 != 0/g' "$script" > "$repo/$script"
done
chmod +x "$repo/install.sh"
sed -i "s|/etc/hytsidrop.conf|$tmp/etc/hytsidrop.conf|" "$repo/desktop/display_name.py"
export PATH="$tmp/bin:$PATH" HOME="$tmp/home" XDG_RUNTIME_DIR="$tmp/run" WAYLAND_DISPLAY=wayland-7
export LOG="$tmp/actions"
mkdir "$HOME"
cd "$tmp"
printf 'ID=fedora\nVERSION_ID=43\nPRETTY_NAME=Fedora\n' > etc/os-release
python3 -c 'import socket; socket.socket(socket.AF_UNIX).bind("run/wayland-7")'
echo 'exit 1' > "$repo/tools/adapter.sh"
cat > bin/systemctl <<'STUB'
#!/bin/bash
if [[ $* == *is-active* ]]; then [[ ${BUSY:-0} == 1 ]]; else exit 0; fi
STUB
cat > bin/rpm <<'STUB'
#!/bin/bash
[[ $3 != "${MISSING:-}" ]]
STUB
cat > bin/sudo <<'STUB'
#!/bin/bash
echo "$*" >> "$LOG"
case $1 in
    dnf) exit "${DNF_STATUS:-0}" ;;
    bash) shift; SUDO_USER=test SUDO_UID=1001 exec bash "$@" ;;
    *) exit 2 ;;
esac
STUB
cat > bin/cargo <<'STUB'
#!/bin/bash
set -eu
[[ $* == 'build --release --locked --target-dir target' ]]
echo cargo >> "$LOG"
if [[ ${BUILD_FAIL:-0} == 1 ]]; then exit 1; fi
mkdir -p target/release
touch target/release/{filin,luftlift}
STUB
chmod +x bin/*
for cmd in restorecon dnf iw nmcli gtk-launch; do ln -s /usr/bin/true "bin/$cmd"; done
run="$repo/install.sh"
reject() {
    if "$@" >output 2>&1; then echo "Unexpected success: $*" >&2; exit 1; fi
}
"$run" --help >/dev/null
"$run" --check >output
grep -q 'Sin adaptador' output
reject "$run" --unknown
reject "$run" --yes --name '  '
reject env BUSY=1 "$run" --yes
reject env WAYLAND_DISPLAY=wayland-3 "$run" --yes
reject env MISSING=iw "$run" --check
[[ ! -e $LOG && ! -e etc/hytsidrop.conf ]]
reject env MISSING=iw DNF_STATUS=1 "$run" --yes
[[ $(< "$LOG") == 'dnf install -y iw' ]]
: > "$LOG"
reject env BUILD_FAIL=1 "$run" --yes
[[ $(< "$LOG") == cargo && ! -e etc/hytsidrop.conf ]]
: > "$LOG"
MISSING=iw "$run" --yes --name 'Portátil de Ana' >output
[[ $(< "$LOG") == $'dnf install -y iw\ncargo\nbash tools/install-system.sh wayland-7' ]]
config=etc/hytsidrop.conf
pref=$HOME/.config/hytsidrop/receiver-name
grep -Fxq 'RECEIVER_USER=test' "$config"
grep -Fxq 'WAYLAND_DISPLAY=wayland-7' "$config"
grep -Fxq 'RECEIVER_NAME=Hytsidrop' "$config"
[[ $(< "$pref") == 'Portátil de Ana' && -x $HOME/.local/bin/hytsidrop ]]
[[ -f $HOME/.local/lib/hytsidrop/display_name.py && -x lib/hytsidrop/luftlift ]]
[[ -f etc/polkit-1/rules.d/49-hytsidrop.rules && -f etc/systemd/system/hytsidrop@.service ]]
# Manual update preserves extra settings, older names, user preferences and files.
echo 'FLAGS=7' >> "$config"
touch "$HOME/Descargas/Hytsidrop/keep"
sudo bash "$repo/tools/install-system.sh" wayland-2 Equipo
bash "$repo/tools/install-user.sh"
grep -Fxq 'WAYLAND_DISPLAY=wayland-2' "$config"
: > "$LOG"
MISSING=iw "$run" --yes --skip-deps >output
[[ $(< "$LOG") == $'cargo\nbash tools/install-system.sh wayland-7' ]]
grep -Fxq 'FLAGS=7' "$config"
grep -Fxq 'RECEIVER_NAME=Equipo' "$config"
grep -Fxq 'WAYLAND_DISPLAY=wayland-7' "$config"
[[ $(< "$pref") == 'Portátil de Ana' && -e $HOME/Descargas/Hytsidrop/keep ]]
# Use a temporary terminal to exercise the same prompts as a desktop user.
python3 - "$run" "$pref" <<'PYTHON'
import os
import pty
import subprocess
import sys
from pathlib import Path

def guided(answers):
    master, slave = pty.openpty()
    try:
        os.write(master, answers.encode())
        return subprocess.run([sys.argv[1]], stdin=slave, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=15, check=True, text=True).stdout
    finally:
        os.close(master)
        os.close(slave)

pref = Path(sys.argv[2])
Path(os.environ["LOG"]).write_text("")
assert "cancelada" in guided("n\n")
assert not Path(os.environ["LOG"]).read_text()
assert "Portátil de Ana" in guided("s\n\n")
assert pref.read_text().strip() == "Portátil de Ana"
assert "63 caracteres" in guided("s\n   \nEquipo de Zoé\n")
assert pref.read_text().strip() == "Equipo de Zoé"
PYTHON
sed -i 's/^RECEIVER_USER=.*/RECEIVER_USER=other/' "$config"
reject "$run" --yes --name 'Otra persona'
grep -Fxq 'RECEIVER_USER=other' "$config"
[[ $(< "$pref") == 'Equipo de Zoé' ]]
echo 'OK · Comprobación, instalación guiada, instalación manual, actualización y fallos sin tocar el sistema'
