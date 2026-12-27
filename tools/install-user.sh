#!/bin/bash
set -eu
cd -- "$(dirname -- "$(realpath -e -- "$0")")/.."
((EUID != 0)) || { echo 'Instala el panel desde tu cuenta, sin sudo.' >&2; exit 1; }
if systemctl --user is-active --quiet hytsidrop-ui.service; then
    echo 'Elige «Desactivar y salir» antes de actualizar el panel.' >&2
    exit 1
fi
dir="$HOME/.local/lib/hytsidrop"
apps="$HOME/.local/share/applications"
mkdir -p "$dir" "$apps" "$HOME/.local/bin" "$HOME/Descargas/Hytsidrop"
install -m644 desktop/{send,wake,approval,progress,display_name,hytsidrop}.py "$dir/"
install -Dm644 assets/icon.svg "$HOME/.local/share/icons/hicolor/scalable/apps/hytsidrop.svg"
install -m755 desktop/hytsidrop "$HOME/.local/bin/hytsidrop"
install -Dm644 desktop/hytsidrop-ui.service "$HOME/.config/systemd/user/hytsidrop-ui.service"
systemctl --user daemon-reload
sed "s|^Exec=.*|Exec=\"$HOME/.local/bin/hytsidrop\"|" desktop/hytsidrop.desktop > "$apps/hytsidrop.desktop"
desktop-file-validate "$apps/hytsidrop.desktop"
update-desktop-database "$apps"
