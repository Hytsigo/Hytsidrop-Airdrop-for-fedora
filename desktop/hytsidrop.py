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

import display_name
import send
from approval import Approval
from gi.repository import Gio, GLib, Gtk, Pango
from progress import Meter

ROOT = Path("/usr/local/libexec/hytsidrop")
DOWNLOAD = Path.home() / "Descargas" / "Hytsidrop"
COMPAT = Path.home() / ".config/hytsidrop/compatible"
MODES = {"usb": "Externo · USB · RTL8821CU", "internal": "Interno · RTL8821CE"}
TRAY_ADAPTERS = {"usb": "USB externo", "internal": "Wi-Fi interno"}


def tray_action(label, icon, action):
    # Waybar renders the exported DBusMenu, not this GTK widget tree or its
    # CSS. ImageMenuItem is how the GTK exporter serializes action icons.
    item = Gtk.ImageMenuItem.new_with_label(label)
    item.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
    item.set_always_show_image(True)
    item.connect("activate", lambda *_: action())
    return item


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


def announced(state):
    return bool(state.get("mdns_announced") and state.get("receiver_name"))


def usb_profile_loaded():
    return any(Path(path).exists() for path in (
        "/sys/module/mac80211/parameters/awdl_rx_ack_queues",
        "/sys/module/rtw88_core/parameters/awdl_ba_probe",
        "/sys/module/rtw88_usb/parameters/awdl_rates",
        "/sys/module/rtw88_usb/parameters/awdl_rx_urbs",
    ))


def stop_radio(mode):
    # The blocking stop includes ExecStopPost (driver and network restoration).
    subprocess.run(["systemctl", "--no-ask-password", "stop", unit(mode)], check=True)
    if active() == mode:
        raise RuntimeError("La radio sigue activa. Vuelve a intentar apagarla.")
    if mode == "usb" and usb_profile_loaded():
        raise RuntimeError("AirDrop se detuvo, pero sigue cargado el controlador USB especial. Revisa el Wi-Fi.")


def start_radio(mode):
    subprocess.run(["systemctl", "--no-ask-password", "start", unit(mode)], check=True)
    # systemd can finish before the receiver has its address and mDNS record.
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            state = snapshot()
            if announced(state):
                return state["receiver_name"]
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.5)
    # Don't leave the performance profile loaded after an unsuccessful start.
    if Meter(DOWNLOAD).read() is not None:
        raise RuntimeError("Hay una recepción en curso. Apaga AirDrop cuando termine.")
    stop_radio(mode)
    raise RuntimeError("AirDrop no pudo anunciarse. Se desactivó la radio.")


def radio_channel():
    try:
        with urlopen("http://127.0.0.1:9930/status", timeout=0.2) as response:
            return json.load(response)["current_channel"]
    except (OSError, ValueError, TypeError, KeyError):
        return None


def channel_label(channel):
    if type(channel) is int:
        if 1 <= channel <= 14:
            return f"2,4 GHz · {channel}"
        if 32 <= channel <= 177:
            return f"5 GHz · {channel}"
    return "AirDrop"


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
        self.ready = False
        self.radio_error = ""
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
        self.window.present()

    def build(self):
        w = self.window = Gtk.ApplicationWindow(application=self, title="Hytsidrop")
        w.set_icon_name("hytsidrop")
        Gtk.Settings.get_default().set_property(
            "gtk-application-prefer-dark-theme", True
        )
        bar = Gtk.HeaderBar(title="Hytsidrop", show_close_button=True)
        w.set_titlebar(bar)
        w.set_default_size(444, -1)
        w.set_resizable(False)
        w.set_name("hytsidrop")
        css = Gtk.CssProvider()
        css.load_from_data(b"""
        #hytsidrop { background: #171719; color: #f5f5f7; border-radius: 0 0 16px 16px; }
        #hytsidrop decoration { border-radius: 16px; box-shadow: none; }
        #hytsidrop headerbar { background: #1d1d20; color: #fafafa; border: none; border-bottom: 1px solid #303034; border-radius: 16px 16px 0 0; box-shadow: none; min-height: 46px; }
        #hytsidrop .title { font-weight: bold; }
        #hytsidrop .panel, #hytsidrop #incoming { background: #222226; border: 1px solid #343438; border-radius: 14px; }
        #hytsidrop #incoming { padding: 14px; }
        #hytsidrop.offer-dialog { background: #1c1c20; }
        #hytsidrop.offer-dialog headerbar { background: #1c1c20; border: none; min-height: 38px; }
        #hytsidrop #offer { padding: 6px 18px 18px; }
        #hytsidrop #offer-files { background: #2c2c31; border-radius: 10px; padding: 11px 13px; }
        #hytsidrop #offer-files image { color: #69adff; }
        #hytsidrop .heading { font-size: 16px; font-weight: bold; }
        #hytsidrop .detail { color: #b1b1ba; font-size: 12px; }
        #hytsidrop .badge { background: #29292e; border: 1px solid #414146; border-radius: 16px; padding: 3px 10px; color: #c4c4cc; font-size: 12px; font-weight: bold; }
        #hytsidrop .online { color: #4cde80; }
        #hytsidrop separator { background: #36363b; min-height: 1px; }
        #hytsidrop button:not(.titlebutton) { background: #37373c; color: #f5f5f7; border: 1px solid #48484f; border-radius: 9px; padding: 6px 13px; box-shadow: none; text-shadow: none; font-weight: bold; }
        #hytsidrop button:not(.titlebutton):hover { background: #46464d; }
        #hytsidrop button.suggested-action { background: #086bd8; border-color: #197eef; color: white; padding: 10px; }
        #hytsidrop button.suggested-action:hover { background: #0979f2; }
        #hytsidrop button.destructive-action { color: #ff9898; }
        #hytsidrop button:disabled:not(.segment) { background: #27272a; border-color: #343438; color: #92929d; }
        #hytsidrop .segments { background: #111113; border: 1px solid #2c2c30; border-radius: 12px; padding: 3px; }
        #hytsidrop button.segment { background: transparent; border-color: transparent; color: #aaaab3; }
        #hytsidrop button.segment:hover { background: #202024; }
        #hytsidrop button.segment:checked { background: #303035; border-color: #444449; color: #fff; }
        #hytsidrop switch { background: #47474e; border: 0; border-radius: 16px; padding: 3px; min-width: 42px; min-height: 22px; }
        #hytsidrop switch:checked { background: #27c85b; }
        #hytsidrop switch slider { background: #fff; border: none; border-radius: 50%; min-width: 22px; min-height: 22px; box-shadow: 0 1px 3px alpha(black,0.3); }
        #hytsidrop progressbar trough { background: #393940; min-height: 7px; border: 0; border-radius: 8px; }
        #hytsidrop progressbar progress { background: #3599ff; min-height: 7px; border: 0; border-radius: 8px; }
        """)
        Gtk.StyleContext.add_provider_for_screen(
            w.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        w.connect("delete-event", self.hide)

        def styled(widget, name):
            widget.get_style_context().add_class(name)
            return widget

        def label(text="", style=None):
            item = Gtk.Label(label=text, xalign=0)
            item.set_line_wrap(True)
            item.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            item.set_max_width_chars(42)
            return styled(item, style) if style else item

        def row(parent, title, detail, control, icon=None):
            line = Gtk.Box(spacing=12, margin=13)
            if icon:
                line.add(icon)
            captions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            captions.add(label(title, "heading" if icon else None))
            hint = label(detail, "detail")
            captions.add(hint)
            line.pack_start(captions, True, True, 0)
            control.set_valign(Gtk.Align.CENTER)
            control.get_accessible().set_name(title)
            line.pack_end(control, False, False, 0)
            parent.add(line)
            return hint

        self.badge = styled(Gtk.Label(label="Sin conexión", valign=Gtk.Align.CENTER), "badge")
        bar.pack_start(self.badge)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=13, margin=18)
        w.add(box)
        hero = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "panel")
        box.add(hero)
        self.power = Gtk.Switch()
        self.power_handler = self.power.connect("state-set", self.toggle_receiver)
        icon = Gtk.Image.new_from_icon_name("hytsidrop", Gtk.IconSize.DIALOG)
        icon.set_pixel_size(44)
        self.identity = row(hero, "AirDrop", "Comprobando el receptor…", self.power, icon)
        self.identity.set_ellipsize(Pango.EllipsizeMode.END)
        self.identity.set_lines(1)
        self.approval = Approval(self, box)
        self.state = label()
        self.state.set_xalign(0.5)
        self.state.set_justify(Gtk.Justification.CENTER)
        self.state.set_no_show_all(True)
        box.add(self.state)
        self.progress = Gtk.ProgressBar()
        self.progress.set_no_show_all(True)
        self.progress_text = label()
        self.progress_text.set_xalign(0.5)
        self.progress_text.set_justify(Gtk.Justification.CENTER)
        self.progress_text.set_no_show_all(True)
        box.add(self.progress_text)
        box.add(self.progress)

        adapters = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.add(adapters)
        segments = styled(Gtk.Box(homogeneous=True, spacing=3), "segments")
        adapters.add(segments)
        self.radios = {}
        for mode, title in [("usb", "USB externo"), ("internal", "Wi-Fi interno")]:
            button = Gtk.RadioButton.new_with_label_from_widget(self.radios.get("usb"), title)
            button.set_mode(False)
            button.set_tooltip_text(MODES[mode])
            button.connect("toggled", lambda b: self.selected() if b.get_active() else None)
            self.radios[mode] = button
            segments.add(styled(button, "segment"))
        self.note = label(style="detail")
        self.note.set_xalign(0.5)
        self.note.set_justify(Gtk.Justification.CENTER)
        adapters.add(self.note)

        settings = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "panel")
        box.add(settings)
        edit = Gtk.Button(label="Editar")
        edit.connect("clicked", self.edit_name)
        self.name_hint = row(settings, "Nombre en AirDrop", display_name.current(), edit)
        self.name_hint.set_ellipsize(Pango.EllipsizeMode.END)
        self.name_hint.set_lines(1)
        self.name_hint.set_tooltip_text(self.name_hint.get_text())
        settings.add(Gtk.Separator())
        folder = Gtk.Button(label="Abrir")
        folder.connect("clicked", lambda *_: self.folder())
        row(settings, "Guardar archivos en", "~/Descargas/Hytsidrop", folder)
        settings.add(Gtk.Separator())
        original = Gtk.Switch(active=not COMPAT.exists())
        original.connect("notify::active", lambda widget, _: self.change_format(widget))
        row(settings, "Preferir originales", "Conservar HEVC, HDR y HEIC", original)

        self.transfer = styled(Gtk.Button(label="Enviar archivo…"), "suggested-action")
        self.transfer.connect("clicked", lambda *_: self.choose_file())
        box.add(self.transfer)
        footer = Gtk.Box(spacing=8)
        box.add(footer)
        footer.add(label("Preguntar antes de recibir", "detail"))
        self.indicator = label(style="detail")
        footer.pack_end(self.indicator, False, False, 0)
        self.tray = Indicator.Indicator.new(
            "hytsidrop", "hytsidrop", Indicator.IndicatorCategory.APPLICATION_STATUS
        )
        self.tray.set_title("Hytsidrop")
        self.build_tray_menu()
        self.tray.set_status(Indicator.IndicatorStatus.ACTIVE)
        box.show_all()
        bar.show_all()
        threading.Thread(target=self.watch, daemon=True).start()

    def edit_name(self, _button):
        dialog = Gtk.Dialog(title="Nombre en AirDrop", transient_for=self.window, modal=True)
        dialog.set_name("hytsidrop")
        dialog.set_resizable(False)
        dialog.set_default_size(384, -1)
        dialog.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, "Guardar", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        save = dialog.get_widget_for_response(Gtk.ResponseType.OK)
        save.get_style_context().add_class("suggested-action")
        area = dialog.get_content_area()
        area.set_border_width(16)
        area.set_spacing(10)
        caption = Gtk.Label(label="Nombre que verán los demás dispositivos", xalign=0)
        area.add(caption)
        entry = Gtk.Entry(text=display_name.current(), activates_default=True)
        entry.get_accessible().set_name("Nombre en AirDrop")
        area.add(entry)
        hint = Gtk.Label(xalign=0, wrap=True, max_width_chars=42)
        hint.get_style_context().add_class("detail")
        area.add(hint)

        def changed(widget):
            try:
                name = display_name.validated(widget.get_text())
                hint.set_text(f"{len(name)} de 63 caracteres · Se permiten espacios y tildes.")
                save.set_sensitive(True)
            except ValueError as exc:
                hint.set_text(str(exc))
                save.set_sensitive(False)

        entry.connect("changed", changed)
        changed(entry)
        dialog.show_all()
        entry.grab_focus()
        entry.select_region(0, -1)
        while dialog.run() == Gtk.ResponseType.OK:
            try:
                name = display_name.save(entry.get_text())
            except (OSError, ValueError) as exc:
                hint.set_text(f"No se pudo guardar el nombre. {exc}")
                continue
            self.name_hint.set_text(name)
            self.name_hint.set_tooltip_text(name)
            if self.running:
                notify("Nombre guardado. Si ves el anterior, vuelve a abrir AirDrop en el otro dispositivo.")
            break
        dialog.destroy()

    def build_tray_menu(self):
        menu = Gtk.Menu()
        menu.append(tray_action("Abrir Hytsidrop", "hytsidrop", self.activate))
        self.tray_status = Gtk.MenuItem(label="Comprobando el receptor…")
        self.tray_status.set_sensitive(False)
        menu.append(self.tray_status)
        menu.append(Gtk.SeparatorMenuItem())
        self.tray_send = tray_action("Enviar archivo…", "document-send-symbolic", self.choose_file)
        menu.append(self.tray_send)
        menu.append(tray_action("Abrir descargas", "folder-download-symbolic", self.folder))
        if (ROOT / "airdropd.sh").exists() and "HYTSIDROP_RX_AGGREGATION" in (
            ROOT / "airdropd.sh"
        ).read_text():
            flag = COMPAT.with_name("block-ack")
            test = Gtk.CheckMenuItem.new_with_label("Block Ack experimental (USB)")
            profile = Path("/etc/systemd/system/hytsidrop@usb.service.d/60-usb-ba.conf")
            test.set_active(flag.exists() or (profile.is_file() and not flag.with_name("block-ack-off").exists()))
            test.connect("toggled", self.change_aggregation, flag)
            menu.append(Gtk.SeparatorMenuItem())
            menu.append(test)
        menu.append(Gtk.SeparatorMenuItem())
        self.tray_exit = tray_action("Desactivar y salir", "application-exit-symbolic", lambda: self.disable(True))
        menu.append(self.tray_exit)
        menu.show_all()
        self.menu = menu
        self.tray.set_menu(menu)

    def change_aggregation(self, button, flag):
        try:
            flag.parent.mkdir(parents=True, exist_ok=True)
            disabled = flag.with_name("block-ack-off")
            if button.get_active():
                flag.touch()
                disabled.unlink(missing_ok=True)
            else:
                disabled.touch()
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
        if reading is None or not self.running:
            self.progress.hide()
            self.progress_text.hide()
            return False
        fraction, label = reading
        self.progress_text.set_text("Recibiendo · " + label)
        self.progress_text.show()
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

    def mode(self):
        return "internal" if self.radios["internal"].get_active() else "usb"

    def message(self, text):
        self.state.set_text(text)
        self.state.set_visible(bool(text))

    def toggle_receiver(self, switch, requested):
        # Keep the physical switch aligned with systemd even after a cancelled
        # Wi-Fi warning or a refused stop while an upload is still in flight.
        if not self.busy and requested != bool(self.running):
            if requested:
                self.enable()
            else:
                self.disable()
        self.selected()
        return True

    def selected(self, *_):
        mode = self.mode()
        available = bool(self.running) or bool(adapter(mode))
        if mode == "usb":
            if not available:
                text = "Conecta el adaptador USB RTL8821CU."
            elif self.running and usb_profile_loaded():
                text = "Perfil USB activo · Apaga AirDrop al terminar para restaurar los controladores de Fedora."
            elif not self.running and (ROOT / "usb-ba").is_dir():
                text = "El perfil rápido puede interrumpir el Wi-Fi unos segundos al encender y apagar AirDrop."
            else:
                text = "RTL8821CU · USB dedicada a AirDrop."
        elif not available:
            text = "Wi-Fi interno no disponible."
        elif self.running:
            text = "RTL8821CE · Wi-Fi interno dedicado a AirDrop."
        else:
            text = "RTL8821CE · Al activarlo se desconectará el Wi-Fi interno."
        self.note.set_text(text)
        with self.power.handler_block(self.power_handler):
            self.power.set_active(bool(self.running))
            self.power.set_state(bool(self.running))
        self.power.set_sensitive(available and not self.busy)
        self.power.set_tooltip_text("Apagar AirDrop" if self.running else "Encender AirDrop")
        for name, button in self.radios.items():
            button.set_sensitive(not self.busy and (not self.running or name == self.running))
            button.set_tooltip_text("Desactiva la recepción para cambiar de adaptador."
                                    if self.running and name != self.running else MODES[name])
        self.transfer.set_sensitive(bool(self.running) and self.ready and not self.busy)
        self.tray_send.set_sensitive(self.transfer.get_sensitive())
        self.tray_exit.set_sensitive(not self.busy)

    def show_receiver(self, name=None, channel=None):
        self.ready = bool(name and self.running)
        if self.ready:
            detail = f"Visible como {name}"
            status = "Activo"
        elif self.running:
            detail, status = "Iniciando la radio…", "Iniciando"
        else:
            detail, status = "Enciende para enviar y recibir", "Inactivo"
        self.identity.set_text(detail)
        self.identity.set_tooltip_text(detail)
        self.indicator.set_text("●  " + status)
        style = self.indicator.get_style_context()
        (style.add_class if self.ready else style.remove_class)("online")
        self.badge.set_text(channel_label(channel) if self.ready else status)
        if self.ready:
            # Keep the tray compact for long or multiline receiver names. The
            # full name is still available from the panel.
            tray_name = " ".join(name.split())
            if len(tray_name) > 24:
                tray_name = tray_name[:23] + "…"
            tray_detail = TRAY_ADAPTERS[self.running]
            if tray_name:
                tray_detail += f" · {tray_name}"
        elif self.running:
            tray_detail = "Preparando la recepción…"
        else:
            tray_detail = "Recepción desactivada"
        self.tray_status.set_label(tray_detail)

    def refresh(self):
        if not self.busy:
            old = self.running
            self.running = active()
            if self.running:
                self.radios[self.running].set_active(True)
            else:
                self.approval.clear_background()
                self.display_progress(None)
            if old and not self.running:
                self.radios["usb"].set_active(True)
                notify(
                    "Recepción detenida. No se cambiará de adaptador automáticamente."
                )
            if self.running:
                try:
                    state = snapshot()
                    self.show_receiver(state["receiver_name"] if announced(state) else None, radio_channel())
                    label = ""
                    contact = (state["discover_count"], state["ask_count"])
                    if contact != self.last_contact:
                        old_contact, self.last_contact = self.last_contact, contact
                        self.discovery_until = 0
                        if old_contact and contact[0] > old_contact[0] and contact[1] == old_contact[1]:
                            self.discovery_until = time.monotonic() + 240
                            self.approval.last_result = ""
                    if self.send_error and not self.approval.pending:
                        label = self.send_error
                    elif (time.monotonic() < self.discovery_until and
                            not self.approval.pending and not self.progress.get_visible()):
                        label = "AirDrop detectó el PC. Esperando la solicitud…"
                    elif self.approval.last_result and not self.approval.pending:
                        label = self.approval.last_result
                except (OSError, ValueError, KeyError):
                    self.show_receiver()
                    label = ""
            else:
                self.show_receiver()
                label = ""
                self.last_contact = None
                self.discovery_until = 0
            self.message(self.radio_error or label)
            self.selected()
        return True

    def radio_tick(self, label, started):
        elapsed = int(time.monotonic() - started)
        clock = f"{elapsed // 60:02d}:{elapsed % 60:02d}"
        self.badge.set_text(clock)
        self.identity.set_text(label)
        self.identity.set_tooltip_text(label)
        self.tray_status.set_label(f"{label} · {clock}")
        self.indicator.get_style_context().remove_class("online")
        self.indicator.set_text("●  En curso")
        return True

    def task(self, label, work, done, *, sending=False, radio=False):
        if self.busy:
            return
        self.busy = True
        self.send_error = ""
        timer = None
        if radio:
            self.radio_error = ""
            self.message("")
            started = time.monotonic()
            self.radio_tick(label, started)
            timer = GLib.timeout_add(1000, self.radio_tick, label, started)
        else:
            self.message(label)
        self.selected()

        def finish(result, error):
            if timer is not None:
                GLib.source_remove(timer)
                if error:
                    self.radio_error = str(error)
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
        mode = self.mode()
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

        def done(name):
            if self.window.get_visible():
                notify(f"{name} disponible · {MODES[mode]}")
            else:
                self.approval.background()

        self.task("Preparando AirDrop…", lambda: start_radio(mode), done, radio=True)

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

        mode = self.running

        def done(_):
            self.radios["usb"].set_active(True)
            notify("AirDrop desactivado")
            if exit_app:
                self.quit()

        if not mode:
            done(None)
            return
        self.task("Restaurando el Wi-Fi…", lambda: stop_radio(mode), done, radio=True)

    def folder(self):
        subprocess.Popen(["xdg-open", DOWNLOAD])

    def choose_file(self):
        if self.busy:
            return
        if not self.ready:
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
                    self.message(text)
                return False

            def check_progress():
                if self.send_watch is not token:
                    return False
                if last[0] is not None:
                    elapsed = int(time.monotonic() - last[0])
                    if elapsed >= 3:
                        self.message(f"{last[1]}\nSin avance registrado durante {elapsed} s")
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
