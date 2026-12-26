"""Present each incoming AirDrop offer once in GTK and in notifications."""

import json
import socket
import threading
import time
from collections import deque
from pathlib import Path

from gi.repository import Gio, GLib, Gtk

BUS = "org.freedesktop.Notifications"
OBJECT = "/org/freedesktop/Notifications"


def clean(s):
    return "".join(c for c in s if c.isprintable())


def offer_details(label):
    # Even a long, multi-file offer must leave both decision buttons visible.
    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.set_max_content_height(124)
    scroll.set_propagate_natural_height(True)
    label.set_line_wrap(True)
    label.set_line_wrap_mode(2)
    label.set_max_width_chars(42)
    label.set_justify(Gtk.Justification.CENTER)
    scroll.add(label)
    return scroll


class Approval:
    def __init__(self, app, box):
        self.app = app
        self.queue = deque()
        self.pending = None
        self.dialog = None
        self.last_result = ""
        self.notice = None
        self.background_id = None
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.card.set_name("incoming")
        self.label = Gtk.Label()
        self.card.add(offer_details(self.label))
        row = Gtk.Box(spacing=10, homogeneous=True)
        for title, yes in [("Rechazar", False), ("Aceptar", True)]:
            b = Gtk.Button(label=title)
            b.get_style_context().add_class(
                "suggested-action" if yes else "destructive-action"
            )
            b.connect(
                "clicked", lambda _, answer=yes: self.resolve(self.pending, answer)
            )
            row.add(b)
        self.card.add(row)
        self.card.show_all()
        self.card.set_no_show_all(True)
        self.card.hide()
        box.add(self.card)
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.bus.signal_subscribe(
            BUS,
            BUS,
            "ActionInvoked",
            OBJECT,
            None,
            Gio.DBusSignalFlags.NONE,
            self.action,
        )
        path = Path(GLib.get_user_runtime_dir()) / "hytsidrop-approval.sock"
        path.unlink(missing_ok=True)
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(path))
        path.chmod(0o600)
        self.listener.listen(16)
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        while True:
            conn, _ = self.listener.accept()
            try:
                conn.settimeout(2)
                with conn.makefile("rb") as f:
                    data = json.loads(f.readline(16384))
                sender = clean(data["sender"])
                names = [clean(n) for n in data["names"]]
                size = data["bytes"] / 1000000
                count = int(data["count"])
                text = f"{sender} · " + ("1 archivo" if count == 1 else f"Lote de {count} archivos")
                if count > len(names):
                    names.append(f"y {count - len(names)} más")
                if size:
                    text += f" · {size:.2f} MB"
                GLib.idle_add(self.enqueue, conn, text, names, time.monotonic() + 59,
                              priority=GLib.PRIORITY_HIGH)
            except (OSError, ValueError, KeyError, TypeError):
                conn.close()

    def enqueue(self, conn, text, names, deadline):
        if len(self.queue) >= 16:
            conn.close()
            return False
        self.queue.append((conn, text, names, deadline))
        self.show_next()
        return False

    @staticmethod
    def disconnected(conn):
        try:
            return not conn.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
        except BlockingIOError:
            return False
        except OSError:
            return True

    def show_next(self):
        while self.queue and self.pending is None:
            conn, text, names, deadline = self.queue.popleft()
            conn.setblocking(False)
            if time.monotonic() >= deadline or self.disconnected(conn):
                conn.close()
                continue
            self.show(conn, text, names, deadline)

    def cancel_all(self):
        while self.queue:
            self.queue.popleft()[0].close()
        if self.pending:
            self.resolve(self.pending, False)

    def check_pending(self, conn, deadline):
        if conn is not self.pending:
            return False
        if self.disconnected(conn):
            return self.resolve(conn, False, "El emisor cerró la solicitud antes de la aceptación.")
        if time.monotonic() >= deadline:
            return self.resolve(conn, False, "La solicitud de AirDrop venció.")
        return True

    def show_dialog(self):
        # Only a parsed /Ask may create a prompt. Discovery never opens a window.
        conn = self.pending
        if conn is None or self.dialog is not None or self.app.window.get_visible():
            return
        dialog = Gtk.Dialog(title="Solicitud de AirDrop", transient_for=self.app.window)
        self.dialog = dialog
        dialog.set_name("hytsidrop")
        dialog.set_resizable(False)
        dialog.set_focus_on_map(False)
        dialog.add_button("Rechazar", Gtk.ResponseType.REJECT)
        button = dialog.add_button("Aceptar", Gtk.ResponseType.ACCEPT)
        button.get_style_context().add_class("suggested-action")
        dialog.set_default_response(Gtk.ResponseType.REJECT)
        label = Gtk.Label(label=self.label.get_text(), margin=18)
        dialog.get_content_area().add(offer_details(label))
        dialog.connect("response", lambda _, response:
                       self.resolve(conn, response == Gtk.ResponseType.ACCEPT))
        dialog.show_all()

    def hide_dialog(self):
        if self.dialog is not None:
            dialog, self.dialog = self.dialog, None
            dialog.destroy()

    def show(self, conn, text, names, deadline):
        self.clear_background()
        self.pending = conn
        self.last_result = ""
        self.label.set_text("Solicitud de AirDrop\n" + text + "\n" +
                            "\n".join(n if len(n) <= 52 else n[:48] + "…" for n in names))
        self.card.show()
        self.show_dialog()
        self.timer = GLib.timeout_add(250, self.check_pending, conn, deadline)
        body = (
            GLib.markup_escape_text(text + "\n" + "".join(names[:1])[:36])
            + "\nClic izquierdo · Aceptar\nClic derecho · Rechazar"
        )
        args = GLib.Variant(
            "(susssasa{sv}i)",
            (
                "Hytsidrop",
                0,
                "hytsidrop",
                "Solicitud de AirDrop",
                body,
                ["accept", "Aceptar", "reject", "Rechazar"],
                {"category": GLib.Variant("s", "hytsidrop.incoming"),
                 "urgency": GLib.Variant("y", 2)},
                60000,
            ),
        )
        try:
            self.notice = self.bus.call_sync(
                BUS,
                OBJECT,
                BUS,
                "Notify",
                args,
                None,
                Gio.DBusCallFlags.NONE,
                1500,
                None,
            ).unpack()[0]
        except GLib.Error as exc:
            print(f"No se pudo mostrar la notificación de AirDrop: {exc}", flush=True)
            self.notice = None
        return False

    def clear_background(self):
        if self.background_id is not None:
            self.bus.call(
                BUS,
                OBJECT,
                BUS,
                "CloseNotification",
                GLib.Variant("(u)", (self.background_id,)),
                None,
                Gio.DBusCallFlags.NONE,
                1000,
                None,
                None,
            )
            self.background_id = None

    def background(self):
        if self.pending or not self.app.running:
            return
        self.clear_background()
        args = GLib.Variant(
            "(susssasa{sv}i)",
            (
                "Hytsidrop",
                0,
                "hytsidrop",
                "Hytsidrop sigue activo",
                "Clic derecho · Desactivar y salir\nTambién disponible en la bandeja",
                ["stop", "Desactivar y salir"],
                {"category": GLib.Variant("s", "hytsidrop.background")},
                8000,
            ),
        )
        try:
            self.background_id = self.bus.call_sync(
                BUS,
                OBJECT,
                BUS,
                "Notify",
                args,
                None,
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            ).unpack()[0]
        except GLib.Error:
            self.background_id = None

    def action(self, bus, sender, path, interface, signal, params):
        ident, key = params.unpack()
        if ident == self.background_id and key == "stop":
            self.clear_background()
            self.app.disable(True)
        elif ident == self.notice and key in ("accept", "reject"):
            self.resolve(self.pending, key == "accept")

    def resolve(self, conn, yes, reason=""):
        if conn is None or conn is not self.pending:
            return False
        self.pending = None
        self.hide_dialog()
        GLib.source_remove(self.timer)
        self.card.hide()
        if self.notice is not None:
            self.bus.call(
                BUS,
                OBJECT,
                BUS,
                "CloseNotification",
                GLib.Variant("(u)", (self.notice,)),
                None,
                Gio.DBusCallFlags.NONE,
                1000,
                None,
                None,
            )
            self.notice = None
        try:
            conn.sendall(b"Y" if yes else b"N")
        except OSError:
            reason = reason or "La conexión se cerró antes de recibir tu respuesta."
        conn.close()
        self.last_result = reason
        print(reason or ("Solicitud aceptada" if yes else "Solicitud rechazada"), flush=True)
        self.show_next()
        return False
