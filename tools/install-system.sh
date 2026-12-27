#!/bin/bash
# Run from the source root after cargo build --release --locked.
set -euo pipefail
user=${SUDO_USER:?Install from your regular account using sudo}
[[ $user =~ ^[a-zA-Z_][a-zA-Z0-9_-]*$ && $user != root ]]
display=${1:-wayland-0}
[[ $display =~ ^wayland-[0-9]+$ ]]
receiver=${2:-Hytsidrop}
[[ $receiver =~ ^[a-zA-Z0-9_-]{1,63}$ ]]
dir=/usr/local/libexec/hytsidrop
if [[ -d $dir/usb-ba ]]; then
    [[ ! -e /run/hytsidrop-usb-ba && $(< "$dir/usb-ba/uid") == "$SUDO_UID" ]] ||
        { echo 'Desactiva la USB y usa la cuenta que vinculó el iPhone' >&2; exit 1; }
fi
install -d "$dir"
install -m755 tools/{adapter.sh,start-radio,airdropd.sh} target/release/{filin,luftlift} "$dir/"
install -m644 tools/hytsidrop@.service /etc/systemd/system/
printf 'RECEIVER_USER=%s\nWAYLAND_DISPLAY=%s\nRECEIVER_NAME=%s\n' "$user" "$display" "$receiver" > /etc/hytsidrop.conf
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
