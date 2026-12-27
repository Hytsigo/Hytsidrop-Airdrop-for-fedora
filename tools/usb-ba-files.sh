# Shared by first-time provisioning and normal upgrades, from the repo root.
install_ba_programs() {
    local dest=$1
    install -m 0600 tools/usb-ba-session.sh "$dest/session"
    install -m 0600 tools/{ensayo_ba.sh,par_usb.py,par_ensayo_ba.py,ibss_sta.py,awdl_compacto.py,medir_aire.py,medir_estacion.py} "$dest/"
    install -m 0755 target/release/filin "$dest/"
}

publish_ba_profile() {
    local base=$1
    local unit=/etc/systemd/system/hytsidrop-par-usb.service
    local conf=/etc/systemd/system/hytsidrop@usb.service.d/60-usb-ba.conf
    install -m 0644 desktop/wake.py "$base/usb-ba-wake.py"
    install -m 0644 tools/hytsidrop-par-usb.service "$unit"
    install -m 0644 tools/60-usb-ba.conf "$conf"
    # Do not relabel the kernel modules on an application upgrade.
    restorecon "$conf" "$unit" "$base/usb-ba-wake.py" "$base/usb-ba"/{filin,session,*.py,*.sh}
}
