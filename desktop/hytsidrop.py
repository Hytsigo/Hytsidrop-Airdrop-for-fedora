"""GTK window and StatusNotifierItem for a manually started AirDrop session."""

import gi

gi.require_version("Gtk", "3.0")
try:
    gi.require_version("AppIndicator3", "0.1")
    from gi.repository import AppIndicator3 as Indicator
except (ValueError, ImportError):
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3 as Indicator
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from urllib.request import urlopen

import send
from approval import Approval
from gi.repository import Gio, GLib, Gtk
from progress import Meter

ROOT = Path("/usr/local/libexec/hytsidrop")
DOWNLOAD = Path.home() / "Descargas" / "Hytsidrop"
COMPAT = Path.home() / ".config/hytsidrop/compatible"
MODES = {"usb": "Externo · USB · RTL8821CU", "internal": "Interno · RTL8821CE"}


def adapter(mode):
    r = subprocess.run(
        [ROOT / "adapter.sh", mode], capture_output=True, text=True, check=False
    )
    return r.stdout.strip() if r.returncode == 0 else ""


def unit(mode):
    return f"hytsidrop@{mode}.service"


def notify(text):
    subprocess.Popen(
        [
            "notify-send",
            "-a",
            "Hytsidrop",
            "-i",
            "hytsidrop",
            "Hytsidrop",
            GLib.markup_escape_text(text),
        ]
    )


def active():
    states = subprocess.run(
        ["systemctl", "is-active", *(unit(m) for m in MODES)],
        text=True,
        capture_output=True,
        check=False,
    ).stdout.splitlines()
    return next(
        (m for m, s in zip(MODES, states) if s in ("active", "activating")), None
    )


def snapshot():
    with urlopen("http://127.0.0.1:9931/status", timeout=1) as r:
        return json.load(r)


def status():
    return snapshot()["receiver_name"]


class App(Gtk.Application):
    def __init__(self):
        super().__init__(
            application_id="io.github.hytsidrop.Desktop",
            flags=Gio.ApplicationFlags.FLAGS_NONE,
        )
        self.window = None
        self.busy = False
        self.send_error = ""
        self.running = None
        self.first_open = True
        self.last_contact = None
        self.discovery_until = 0

    def do_activate(self):
        if self.window is None:
            self.build()
            self.refresh()
            GLib.timeout_add_seconds(3, self.refresh)
            if os.environ.get("HYTSIDROP_BACKGROUND") == "1":
                return
        self.approval.clear_background()
        self.approval.hide_dialog()
        self.combo.set_active_id("usb")
        self.window.present()
        if self.first_open:
            self.first_open = False
            if not self.running and not self.busy and adapter("usb"):
                self.enable()

    def build(self):
        w = self.window = Gtk.ApplicationWindow(application=self, title="Hytsidrop")
        w.set_icon_name("hytsidrop")
        Gtk.Settings.get_default().set_property(
            "gtk-application-prefer-dark-theme", True
        )
        bar = Gtk.HeaderBar(title="Hytsidrop", show_close_button=True)
        w.set_titlebar(bar)
        w.set_default_size(460, 360)
        w.set_name("hytsidrop")
        css = Gtk.CssProvider()
        css.load_from_data(b"""
        #hytsidrop { background: #000000; color: #ffffff; border-radius: 0 0 20px 20px; }
        #hytsidrop decoration { border-radius: 20px; box-shadow: none; }
        #hytsidrop headerbar { background: #000000; border-radius: 20px 20px 0 0; border: none; box-shadow: none; color: #ffffff; }
        #hytsidrop button { background: #151515; border: 1px solid #333333; color: #ffffff; border-radius: 12px; padding: 9px 13px; box-shadow: none; text-shadow: none; }
        #hytsidrop button:hover { background: #292929; }
        #hytsidrop button.suggested-action { background: #94bcff; color: #0b1d38; font-weight: bold; }
        #hytsidrop button.destructive-action { background: #502637; color: #ffdbe4; }
        #hytsidrop button:disabled { background: #0c0c0c; color: #858ea3; }
        #hytsidrop progressbar, #hytsidrop progressbar text { color: #ffffff; font-weight: bold; }
        #hytsidrop progressbar trough { background: #262626; min-height: 7px; border-radius: 8px; }
        #hytsidrop progressbar progress { background: #94bcff; min-height: 7px; border-radius: 8px; }
        #hytsidrop #incoming { background: #111111; border-radius: 16px; padding: 16px; }
        """)
        Gtk.StyleContext.add_provider_for_screen(
            w.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        w.connect("delete-event", self.hide)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=24)
        w.add(box)
        self.approval = Approval(self, box)
        self.progress = Gtk.ProgressBar(show_text=True)
        self.progress.set_no_show_all(True)
        box.add(self.progress)
        threading.Thread(target=self.watch, daemon=True).start()
        self.state = Gtk.Label(label="Comprobando el receptor…")
        box.add(self.state)
        self.combo = Gtk.ComboBoxText()
        for m, label in MODES.items():
            self.combo.append(m, label)
        self.combo.connect("changed", self.selected)
        box.add(self.combo)
        original = Gtk.CheckButton(label="Preferir originales · HEVC, HDR y HEIC")
        original.set_active(not COMPAT.exists())
        original.connect("toggled", self.change_format)
        box.add(original)
        self.note = Gtk.Label()
        self.note.set_line_wrap(True)
        self.note.set_max_width_chars(48)
        box.add(self.note)
        row = Gtk.Box(spacing=8, homogeneous=True)
        box.add(row)

        def button(label, fn, parent):
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda *_: fn())
            parent.add(b)
            return b

        self.start = button("Activar", self.enable, row)
        self.start.get_style_context().add_class("suggested-action")
        self.stop = button("Desactivar", self.disable, row)
        self.transfer = button("Enviar un archivo…", self.choose_file, box)
        button("Abrir Descargas / Hytsidrop", self.folder, box)
        self.tray = Indicator.Indicator.new(
            "hytsidrop", "hytsidrop", Indicator.IndicatorCategory.APPLICATION_STATUS
        )
        self.tray.set_title("Hytsidrop")
        menu = Gtk.Menu()
        for label, fn in [
            ("Hytsidrop", self.activate),
            ("Enviar archivo…", self.choose_file),
            ("Abrir carpeta", self.folder),
            ("Desactivar y salir", lambda: self.disable(True)),
        ]:
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda _, action=fn: action())
            menu.append(item)
        if (ROOT / "airdropd.sh").exists() and "HYTSIDROP_RX_AGGREGATION" in (
            ROOT / "airdropd.sh"
        ).read_text():
            flag = COMPAT.with_name("block-ack")
            test = Gtk.CheckMenuItem.new_with_label("USB · Block Ack experimental")
            test.set_active(flag.exists())
            test.connect("toggled", self.change_aggregation, flag)
            menu.insert(test, 3)
        menu.show_all()
        self.menu = menu
        self.tray.set_menu(menu)
        self.tray.set_status(Indicator.IndicatorStatus.ACTIVE)
        box.show_all()
        bar.show_all()

    def change_aggregation(self, button, flag):
        try:
            flag.parent.mkdir(parents=True, exist_ok=True)
            if button.get_active():
                flag.touch()
            else:
                flag.unlink(missing_ok=True)
            notify(
                "El ajuste se aplicará al volver a activar el USB. Espera a que termine el envío actual."
            )
        except OSError as exc:
            notify(str(exc))

    def change_format(self, button):
        try:
            COMPAT.parent.mkdir(parents=True, exist_ok=True)
            if button.get_active():
                COMPAT.unlink(missing_ok=True)
            else:
                COMPAT.touch()
            notify("Vuelve a abrir AirDrop en el iPhone para aplicar el formato.")
        except OSError as exc:
            notify(str(exc))

    def watch(self):
        meter = Meter(DOWNLOAD)
        while True:
            if self.running:
                GLib.idle_add(self.display_progress, meter.read())
            time.sleep(0.6 if self.running else 1)

    def display_progress(self, reading):
        if reading is None:
            self.progress.hide()
            return False
        fraction, label = reading
        self.progress.set_text(label)
        if fraction is None:
            self.progress.pulse()
        else:
            self.progress.set_fraction(fraction)
        self.progress.show()
        return False

    def hide(self, *_):
        if self.running or self.busy or self.approval.pending:
            self.window.hide()
            self.approval.show_dialog()
            self.approval.background()
        else:
            self.quit()
        return True

    def selected(self, *_):
        mode = self.combo.get_active_id()
        if not mode:
            return
        iface = adapter(mode)
        if not iface:
            text = (
                "Conecta el adaptador USB. La tarjeta interna seguirá disponible para Internet."
                if mode == "usb"
                else "Adaptador interno no disponible."
            )
        elif mode == "usb":
            text = f"{iface}  ·  La tarjeta interna queda libre para Internet."
        else:
            text = f"{iface}  ·  Al activarlo perderás la conexión Wi-Fi interna."
        self.note.set_text(text)
        self.start.set_sensitive(bool(iface) and not self.busy and self.running != mode)
        self.stop.set_sensitive(bool(self.running) and not self.busy)
        self.transfer.set_sensitive(bool(self.running) and not self.busy)
        self.combo.set_sensitive(not self.busy)

    def refresh(self):
        if not self.busy:
            old = self.running
            self.running = active()
            if not self.running:
                self.approval.clear_background()
                self.progress.hide()
            if old and not self.running:
                self.combo.set_active_id("usb")
                notify(
                    "Recepción detenida. No se cambiará de adaptador automáticamente."
                )
            if self.running:
                try:
                    state = snapshot()
                    label = f"{state['receiver_name']} · {MODES[self.running].split(' · ')[0]} activo"
                    contact = (state["discover_count"], state["ask_count"])
                    if contact != self.last_contact:
                        old_contact, self.last_contact = self.last_contact, contact
                        self.discovery_until = 0
                        if old_contact and contact[0] > old_contact[0] and contact[1] == old_contact[1]:
                            self.discovery_until = time.monotonic() + 240
                            self.approval.last_result = ""
                    if self.send_error and not self.approval.pending:
                        label += "\n" + self.send_error
                    elif (time.monotonic() < self.discovery_until and
                            not self.approval.pending and not self.progress.get_visible()):
                        label += "\nAirDrop detectó el PC. Esperando la solicitud…"
                    elif self.approval.last_result and not self.approval.pending:
                        label += "\n" + self.approval.last_result
                except (OSError, ValueError, KeyError):
                    label = "Iniciando la radio…"
            else:
                label = "Recepción desactivada"
                self.last_contact = None
                self.discovery_until = 0
            self.state.set_text(label)
            self.selected()
        return True

    def task(self, label, work, done, *, sending=False):
        if self.busy:
            return
        self.busy = True
        self.send_error = ""
        self.state.set_text(label)
        self.selected()

        def finish(result, error):
            self.busy = False
            if sending:
                self.send_watch = None
                if error:
                    self.send_error = str(error)
            self.running = active()
            self.refresh()
            if error:
                notify(str(error))
            else:
                done(result)
            return False

        def run():
            try:
                GLib.idle_add(finish, work(), None)
            except Exception as e:  # noqa: BLE001 - report worker failures to GTK
                GLib.idle_add(finish, None, e)

        threading.Thread(target=run, daemon=True).start()

    def enable(self):
        mode = self.combo.get_active_id()
        if not adapter(mode):
            return
        if mode == "internal":
            dialog = Gtk.MessageDialog(
                transient_for=self.window,
                modal=True,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.OK_CANCEL,
                text="¿Usar el adaptador interno?",
            )
            dialog.format_secondary_text(
                "Se desconectará el Wi-Fi interno. La compatibilidad con esta tarjeta es experimental."
            )
            dialog.set_default_response(Gtk.ResponseType.CANCEL)
            yes = dialog.run() == Gtk.ResponseType.OK
            dialog.destroy()
            if not yes:
                return

        def start():
            import time

            subprocess.run(
                ["systemctl", "--no-ask-password", "start", unit(mode)], check=True
            )
            for _ in range(40):
                try:
                    return status()
                except (OSError, ValueError, KeyError):
                    time.sleep(0.5)
            raise RuntimeError("No se inició el receptor. Comprueba el adaptador.")

        def done(name):
            if self.window.get_visible():
                notify(f"{name} disponible · {MODES[mode]}")
            else:
                self.approval.background()

        self.task("Activando el receptor…", start, done)

    def disable(self, exit_app=False):
        if self.busy:
            return

        if self.progress.get_visible() or Meter(DOWNLOAD).read() is not None:
            notify(
                "La recepción sigue en curso. Desactiva desde la bandeja al terminar."
            )
            return
        self.approval.cancel_all()
        self.approval.clear_background()

        def stop():
            if self.running:
                subprocess.run(
                    ["systemctl", "--no-ask-password", "stop", unit(self.running)],
                    check=True,
                )

        def done(_):
            self.combo.set_active_id("usb")
            notify("Recepción desactivada")
            if exit_app:
                self.quit()

        self.task("Devolviendo la tarjeta al sistema…", stop, done)

    def folder(self):
        subprocess.Popen(["xdg-open", DOWNLOAD])

    def choose_file(self):
        if self.busy:
            return
        if not self.running:
            self.activate()
            return
        self.window.present()
        dialog = Gtk.FileChooserNative.new(
            "Enviar con Hytsidrop",
            self.window,
            Gtk.FileChooserAction.OPEN,
            "Elegir",
            "Cancelar",
        )
        ok = dialog.run() == Gtk.ResponseType.ACCEPT
        filename = dialog.get_filename()
        dialog.destroy()
        if not ok or not filename:
            return
        path = Path(filename)
        if not path.is_file() or path.stat().st_size >= 32 << 30:
            notify("Elige un archivo de menos de 32 GiB.")
            return

        def pick(peers):
            if not peers:
                notify(
                    "No se encontraron receptores. Activa Todos durante 10 minutos en el iPhone."
                )
                return
            dlg = Gtk.Dialog(
                title="Destinatario", transient_for=self.window, modal=True
            )
            dlg.add_buttons(
                "Cancelar", Gtk.ResponseType.CANCEL, "Enviar", Gtk.ResponseType.OK
            )
            dlg.set_default_response(Gtk.ResponseType.CANCEL)
            choices = Gtk.ComboBoxText()
            for peer in peers:
                choices.append_text(peer[2])
            choices.set_active(0)
            area = dlg.get_content_area()
            area.set_border_width(18)
            area.add(Gtk.Label(label=path.name))
            area.add(choices)
            dlg.show_all()
            ok = dlg.run() == Gtk.ResponseType.OK
            idx = choices.get_active()
            dlg.destroy()
            if not ok or idx < 0:
                return
            peer = peers[idx]
            if sum(p[2] == peer[2] for p in peers) > 1:
                notify(
                    "Hay dos destinatarios con el mismo nombre. Desactiva uno y vuelve a buscar."
                )
                return
            token = object()
            self.send_watch = token
            last = [None, ""]

            def update(text):
                if self.send_watch is token:
                    last[:] = [time.monotonic(), text]
                    self.state.set_text(text)
                return False

            def check_progress():
                if self.send_watch is not token:
                    return False
                if last[0] is not None:
                    elapsed = int(time.monotonic() - last[0])
                    if elapsed >= 3:
                        self.state.set_text(f"{last[1]}\nSin avance registrado durante {elapsed} s")
                return True

            GLib.timeout_add_seconds(1, check_progress)
            self.task(
                "Esperando aceptación en el iPhone…",
                lambda: send.send(peer, path, status(),
                                  lambda label: GLib.idle_add(update, label)),
                lambda _: notify(f"Enviado a {peer[2]} · {path.name}"),
                sending=True,
            )

        self.task("Buscando · Activa Todos durante 10 minutos", send.find, pick)


if __name__ == "__main__":
    DOWNLOAD.mkdir(parents=True, exist_ok=True)
    GLib.set_application_name("Hytsidrop")
    App().run()
