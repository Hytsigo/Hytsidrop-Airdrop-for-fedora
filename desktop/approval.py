"""Present each incoming AirDrop offer once in GTK and in notifications."""

import json
import socket
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from gi.repository import Gio, GLib, Gtk, Pango

BUS = "org.freedesktop.Notifications"
OBJECT = "/org/freedesktop/Notifications"


def clean(s):
    return "".join(c for c in s if c.isprintable())


@dataclass(frozen=True)
class Offer:
    sender: str
    names: tuple[str, ...]
    count: int
    size: int

    @classmethod
    def parse(cls, data):
        count, size = int(data["count"]), int(data["bytes"])
        if count < 1 or size < 0 or not isinstance(data["names"], list):
            raise ValueError("Solicitud incompleta")
        names = tuple(clean(name) for name in data["names"][:min(4, count)])
        return cls(clean(data["sender"]) or "Dispositivo cercano", names, count, size)

    @property
    def size_text(self):
        if not self.size:
            return ""
        for unit, scale in (("GB", 10**9), ("MB", 10**6), ("kB", 1000)):
            if self.size >= scale:
                size = f"{self.size / scale:.2f}".replace(".", ",")
                return f"{size} {unit}"
        return f"{self.size} B"

    @property
    def summary(self):
        count = "1 archivo" if self.count == 1 else f"{self.count} archivos"
        return f"{count} · {self.size_text}" if self.size else count

    def notification(self):
        def short(value, limit):
            if len(value) > limit:
                value = value[:limit - 8] + "…" + value[-7:]
            return GLib.markup_escape_text(value)

        sender = short(self.sender, 32)
        file = short(self.names[0], 32) if self.count == 1 and self.names else ""
        detail = f"{file} · {self.size_text}" if file and self.size else file or self.summary
        return f"{sender}\n{detail}\n<small>Clic para aceptar · Clic derecho para rechazar</small>"


def offer_card(offer, respond, *, popup=False):
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    card.set_name("offer" if popup else "incoming")
    head = Gtk.Box(spacing=12)
    if popup:
        icon = Gtk.Image.new_from_icon_name("hytsidrop", Gtk.IconSize.DIALOG)
        icon.set_pixel_size(44)
        head.add(icon)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
    sender = Gtk.Label(label=offer.sender, xalign=0)
    sender.set_max_width_chars(28)
    sender.set_ellipsize(Pango.EllipsizeMode.END)
    sender.set_tooltip_text(offer.sender)
    sender.get_style_context().add_class("heading")
    text.add(sender)
    description = Gtk.Label(label="Quiere enviarte " + offer.summary, xalign=0)
    description.get_style_context().add_class("detail")
    text.add(description)
    head.pack_start(text, True, True, 0)
    card.add(head)

    if offer.names:
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        listing.set_name("offer-files")
        for name in offer.names:
            line = Gtk.Box(spacing=9)
            content_type, _ = Gio.content_type_guess(name, None)
            image = Gtk.Image.new_from_gicon(Gio.content_type_get_symbolic_icon(content_type),
                                            Gtk.IconSize.MENU)
            line.add(image)
            label = Gtk.Label(label=name, xalign=0)
            label.set_max_width_chars(34)
            label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            label.set_tooltip_text(name)
            line.pack_start(label, True, True, 0)
            listing.add(line)
        more = offer.count - len(offer.names)
        if more:
            extra = Gtk.Label(label=f"Y {more} más", xalign=0)
            extra.get_style_context().add_class("detail")
            listing.add(extra)
        card.add(listing)

    row = Gtk.Box(spacing=10, homogeneous=True)
    for title, yes in [("Rechazar", False), ("Aceptar", True)]:
        button = Gtk.Button(label=title)
        if yes:
            button.get_style_context().add_class("suggested-action")
        else:
            reject = button
            reject.set_can_default(True)
        button.connect("clicked", lambda _, answer=yes: respond(answer))
        row.add(button)
    card.add(row)
    return card, reject


class Approval:
    def __init__(self, app, box):
        self.app = app
        self.queue = deque()
        self.pending = None
        self.dialog = None
        self.last_result = ""
        self.notice = None
        self.background_id = None
        self.offer = None
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.card.set_no_show_all(True)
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
                offer = Offer.parse(data)
                GLib.idle_add(self.enqueue, conn, offer, time.monotonic() + 59,
                              priority=GLib.PRIORITY_HIGH)
            except (OSError, ValueError, KeyError, TypeError):
                conn.close()

    def enqueue(self, conn, offer, deadline):
        if len(self.queue) >= 16:
            conn.close()
            return False
        self.queue.append((conn, offer, deadline))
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
            conn, offer, deadline = self.queue.popleft()
            conn.setblocking(False)
            if time.monotonic() >= deadline or self.disconnected(conn):
                conn.close()
                continue
            self.show(conn, offer, deadline)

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
        dialog.set_default_size(390, -1)
        dialog.get_style_context().add_class("offer-dialog")
        dialog.set_titlebar(Gtk.HeaderBar(title="AirDrop", show_close_button=True))
        card, reject = offer_card(self.offer, lambda yes: dialog.response(
            Gtk.ResponseType.ACCEPT if yes else Gtk.ResponseType.REJECT), popup=True)
        dialog.get_content_area().add(card)
        dialog.set_default(reject)
        dialog.connect("response", lambda _, response:
                       self.resolve(conn, response == Gtk.ResponseType.ACCEPT))
        dialog.show_all()

    def hide_dialog(self):
        if self.dialog is not None:
            dialog, self.dialog = self.dialog, None
            dialog.destroy()

    def show(self, conn, offer, deadline):
        self.clear_background()
        self.pending = conn
        self.last_result = ""
        self.offer = offer
        card, _ = offer_card(offer, lambda yes: self.resolve(conn, yes))
        self.card.add(card)
        card.show_all()
        self.card.show()
        self.show_dialog()
        self.timer = GLib.timeout_add(250, self.check_pending, conn, deadline)
        icon = Gtk.IconTheme.get_default().lookup_icon("hytsidrop", 48, 0)
        args = GLib.Variant(
            "(susssasa{sv}i)",
            (
                "Hytsidrop",
                0,
                (icon.get_filename() if icon else None) or "hytsidrop",
                "AirDrop",
                offer.notification(),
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
        self.offer = None
        for child in self.card.get_children():
            child.destroy()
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
