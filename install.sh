#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
cd -- "$(dirname -- "$(realpath -e -- "$0")")"

usage() {
    cat <<'HELP'
Instala o actualiza Hytsidrop desde tu sesión gráfica de Fedora.

  ./install.sh                       Instalación guiada
  ./install.sh --check               Solo comprobar el equipo, sin sudo
  ./install.sh --name "PC de Sofía"  Elegir el nombre visible en AirDrop
  ./install.sh --yes                 Aceptar la instalación y los paquetes de DNF
  ./install.sh --skip-deps           Usar las dependencias ya instaladas
  ./install.sh --help                Mostrar esta ayuda

Sin un nombre nuevo se conserva el actual. Puedes combinar --name, --yes
y --skip-deps. El instalador deja la radio apagada y conserva tus descargas.
HELP
}
fail() { printf 'Error. %s\n' "$*" >&2; exit 1; }
check=0 yes=0 skip=0 set_name=0
while (($#)); do
    case $1 in
        -h|--help) usage; exit 0 ;;
        --check) check=1 ;;
        -y|--yes) yes=1 ;;
        --skip-deps) skip=1 ;;
        --name)
            (($# > 1)) || fail 'Falta el nombre después de --name.'
            name=$2; set_name=1; shift ;;
        *) usage >&2; exit 2 ;;
    esac
    shift
done
if ((check && (yes || skip || set_name))); then fail 'Usa --check por separado.'; fi
((EUID != 0)) || fail 'Ejecuta ./install.sh sin sudo. Se pedirá solo cuando haga falta.'
[[ -f Cargo.lock && -f tools/install-system.sh && -f desktop/display_name.py ]] ||
    fail 'Faltan archivos. Descarga el repositorio completo.'

# Keep in sync with the standalone commands in README.md.
packages=(git rust cargo gcc make systemd polkit NetworkManager iw iproute bluez
          util-linux policycoreutils procps-ng gawk python3 python3-gobject python3-dbus
          gtk3 libappindicator-gtk3 zenity libnotify xdg-utils desktop-file-utils)
missing=()
blocked=0
problem() { printf 'Pendiente · %s\n' "$*" >&2; blocked=1; }

printf 'Hytsidrop · Comprobación del equipo\n'
# shellcheck source=/etc/os-release
source /etc/os-release
[[ $ID == fedora ]] || fail 'Este instalador está preparado para Fedora.'
kernel=$(uname -r)
printf '%s · Kernel %s\n' "$PRETTY_NAME" "$kernel"
[[ $VERSION_ID == 43 ]] || echo 'La versión probada es Fedora 43.'
if [[ ! ${WAYLAND_DISPLAY:-} =~ ^wayland-[0-9]+$ ||
      ! -S ${XDG_RUNTIME_DIR:-}/${WAYLAND_DISPLAY:-} ]]; then
    problem 'Abre una terminal en tu sesión gráfica Wayland.'
fi
command -v sudo >/dev/null || problem 'Hace falta sudo para instalar el servicio.'
systemctl --user show-environment >/dev/null 2>&1 ||
    problem 'No se puede acceder a systemd de usuario. Abre una terminal local.'
if systemctl --user is-active --quiet hytsidrop-ui.service ||
   systemctl is-active --quiet hytsidrop@usb.service hytsidrop@internal.service ||
   [[ -e /run/hytsidrop-usb-ba ]]; then
    problem 'Termina las transferencias y elige «Desactivar y salir» en Hytsidrop.'
fi

found=0
for mode in usb internal; do
    if iface=$(bash tools/adapter.sh "$mode"); then
        found=1
        if [[ $mode == usb ]]; then
            printf 'USB RTL8821CU · %s\n' "$iface"
        else
            printf 'Interna RTL8821CE · %s · Al usarla se desconecta de su red Wi-Fi.\n' "$iface"
        fi
        if command -v iw >/dev/null; then
            phy=$(basename "$(readlink -f "/sys/class/net/$iface/phy80211")")
            modes=$(iw phy "$phy" info 2>/dev/null || :)
            for feature in IBSS monitor; do
                grep -Eq "^[[:space:]]*[*] $feature$" <<< "$modes" ||
                    printf 'Aviso · No se pudo confirmar el modo %s en %s.\n' "$feature" "$iface"
            done
        fi
    fi
done
((found)) || echo 'Aviso · Sin adaptador reconocido. Puedes instalar ahora y conectar una RTL8821CU después.'
if [[ -d /usr/local/libexec/hytsidrop/usb-ba ]]; then
    echo 'Se conservarán el perfil USB bidireccional y la vinculación local.'
else
    echo 'Instalación base con los controladores de Fedora. El perfil USB avanzado es opcional.'
fi
if [[ $kernel != 7.3.4-100.fc43.x86_64 ]]; then
    echo 'El perfil USB avanzado se probó con otro kernel. Consulta docs/usb-bidireccional.md.'
fi
if ((!skip)); then
    for pkg in "${packages[@]}"; do
        rpm -q --quiet "$pkg" || missing+=("$pkg")
    done
    if ((${#missing[@]})); then
        printf 'Paquetes por instalar · %s\n' "${missing[*]}"
        command -v dnf >/dev/null || problem 'Hace falta DNF para instalar los paquetes.'
        [[ ! -e /run/ostree-booted ]] ||
            problem 'En Fedora Atomic, prepara las dependencias en el anfitrión y usa --skip-deps.'
    else
        echo 'Dependencias de Fedora instaladas.'
    fi
fi
if ((check)); then
    ((blocked == 0 && ${#missing[@]} == 0)) || exit 1
    echo 'Equipo listo para ejecutar ./install.sh'
    exit 0
fi
((blocked == 0)) || exit 1
if ((!yes)); then
    [[ -t 0 ]] || fail 'Usa una terminal o especifica --yes.'
    echo 'Se compilará el programa y se instalarán el servicio, la regla de polkit y el panel.'
    read -r -p '¿Continuar? [s/N] ' answer
    case $answer in s|S|si|sí|Si|Sí) ;; *) echo 'Instalación cancelada.'; exit 0 ;; esac
fi
if ((${#missing[@]})); then
    options=()
    if ((yes)); then options+=(-y); fi
    sudo dnf install "${options[@]}" "${missing[@]}" || fail 'DNF no completó la instalación.'
fi
for cmd in cargo rustc gcc desktop-file-validate update-desktop-database gtk-launch iw nmcli; do
    command -v "$cmd" >/dev/null || fail "Falta $cmd. Revisa las dependencias del README."
done
/usr/bin/python3 -IB -c '
import dbus, gi
gi.require_version("Gtk", "3.0")
try:
    gi.require_version("AppIndicator3", "0.1")
except ValueError:
    gi.require_version("AyatanaAppIndicator3", "0.1")
' || fail 'Comprueba Python, GTK 3, D-Bus y AppIndicator.'
if ((set_name)); then
    /usr/bin/python3 -IB desktop/display_name.py --check "$name"
elif ((!yes)); then
    current=$(/usr/bin/python3 -IB desktop/display_name.py --current)
    while true; do
        IFS= read -r -p "Nombre en AirDrop [$current] · " name
        [[ -n $name ]] || break
        if /usr/bin/python3 -IB desktop/display_name.py --check "$name"; then
            set_name=1
            break
        fi
    done
fi
echo '1/3 · Compilando Hytsidrop. La primera compilación puede tardar varios minutos.'
cargo build --release --locked --target-dir target ||
    fail 'Falló la compilación. Revisa los mensajes de Cargo. El servicio sigue sin cambios.'
echo '2/3 · Instalando el servicio y los permisos de la cuenta local.'
sudo bash tools/install-system.sh "$WAYLAND_DISPLAY"
echo '3/3 · Instalando el panel de escritorio.'
bash tools/install-user.sh
if ((set_name)); then
    /usr/bin/python3 -IB desktop/display_name.py --save "$name"
fi
echo 'Hytsidrop instalado. Ábrelo desde Aplicaciones o ejecuta gtk-launch hytsidrop.'
echo 'Selecciona el adaptador y enciende el interruptor AirDrop cuando quieras transferir archivos.'
