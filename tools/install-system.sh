#!/bin/bash
# Run from the source root after cargo build --release --locked.
set -euo pipefail
cd -- "$(dirname -- "$(realpath -e -- "$0")")/.."
user=${SUDO_USER:?Install from your regular account using sudo}
[[ $user =~ ^[a-zA-Z_][a-zA-Z0-9_-]*$ && $user != root ]] ||
    { echo 'Ejecuta el instalador de sistema con sudo desde la cuenta de escritorio.' >&2; exit 1; }
display=${1:-wayland-0}
[[ $display =~ ^wayland-[0-9]+$ ]] ||
    { echo 'Se necesita una pantalla Wayland, por ejemplo wayland-0.' >&2; exit 1; }
receiver=${2:-Hytsidrop}
[[ $receiver =~ ^[a-zA-Z0-9_-]{1,63}$ ]] ||
    { echo 'Para nombres con espacios o tildes usa el panel o ./install.sh --name.' >&2; exit 1; }
dir=/usr/local/libexec/hytsidrop
config=/etc/hytsidrop.conf
if systemctl is-active --quiet hytsidrop@usb.service hytsidrop@internal.service; then
    echo 'Elige «Desactivar y salir» antes de actualizar Hytsidrop.' >&2
    exit 1
fi
if [[ -e $config ]] && ! grep -Fxq "RECEIVER_USER=$user" "$config"; then
    echo 'El receptor está configurado para otra cuenta. Revisa /etc/hytsidrop.conf.' >&2
    exit 1
fi
[[ -f target/release/filin && -f target/release/luftlift ]] ||
    { echo 'Ejecuta cargo build --release --locked --target-dir target antes de instalar.' >&2; exit 1; }
if [[ -d $dir/usb-ba ]]; then
    [[ ! -e /run/hytsidrop-usb-ba && $(< "$dir/usb-ba/uid") == "$SUDO_UID" ]] ||
        { echo 'Desactiva la USB y usa la cuenta que vinculó el iPhone' >&2; exit 1; }
fi
install -d "$dir"
install -m755 tools/{adapter.sh,start-radio,airdropd.sh} target/release/{filin,luftlift} "$dir/"
install -m644 tools/hytsidrop@.service /etc/systemd/system/
# Preserve local settings, including the original fallback name, across upgrades.
pending=$(mktemp "$config.XXXXXXXX")
trap 'rm -f -- "$pending"' EXIT
if [[ -e $config ]]; then
    awk -v display="$display" -v receiver="$receiver" -v replace="$#" '
        /^WAYLAND_DISPLAY=/ { $0 = "WAYLAND_DISPLAY=" display; screen = 1 }
        /^RECEIVER_NAME=/ { if (replace >= 2) $0 = "RECEIVER_NAME=" receiver; name = 1 }
        { print }
        END {
            if (!screen) print "WAYLAND_DISPLAY=" display
            if (!name) print "RECEIVER_NAME=" receiver
        }
    ' "$config" > "$pending"
    chmod --reference="$config" "$pending"
else
    printf 'RECEIVER_USER=%s\nWAYLAND_DISPLAY=%s\nRECEIVER_NAME=%s\n' "$user" "$display" "$receiver" > "$pending"
    chmod 644 "$pending"
fi
mv -fT -- "$pending" "$config"
trap - EXIT
for mode in usb internal; do
    other=internal
    [[ $mode == usb ]] || other=usb
    folder=/etc/systemd/system/hytsidrop@$mode.service.d
    install -d "$folder"
    printf '[Unit]\nConflicts=hytsidrop@%s.service\n' "$other" > "$folder/mode.conf"
done
# Keep the provisioned profile first on upgrades. The private modules and
# the local phone identity belong to the installation, never to the checkout.
if [[ -d $dir/usb-ba ]]; then
    source tools/usb-ba-files.sh
    install_ba_programs "$dir/usb-ba"
    publish_ba_profile "$dir"
fi
cat > /etc/polkit-1/rules.d/49-hytsidrop.rules <<RULE
polkit.addRule(function(action,subject) {
  if (subject.active && subject.local && subject.user == "$user" &&
      action.id == "org.freedesktop.systemd1.manage-units" &&
      ["hytsidrop@usb.service","hytsidrop@internal.service"].indexOf(action.lookup("unit")) >= 0 &&
      ["start","stop","restart"].indexOf(action.lookup("verb")) >= 0)
    return polkit.Result.YES;
});
RULE
restorecon "$dir" "$dir"/{adapter.sh,start-radio,airdropd.sh,filin,luftlift}
restorecon -R /etc/hytsidrop.conf /etc/systemd/system/hytsidrop@* /etc/polkit-1/rules.d/49-hytsidrop.rules
systemctl daemon-reload
