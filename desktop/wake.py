"""Short BLE wake and AirDrop receiver search. Never initiates a transfer."""

import os
import signal
import sys
from pathlib import Path

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

ADV = "org.bluez.LEAdvertisement1"
ADAPTER = "org.bluez.Adapter1"
MANAGER = "org.bluez.LEAdvertisingManager1"
PATH = "/org/hytsidrop/discovery"
LIFETIME = 165 if sys.argv[1:] == ["--ba-registration"] else 45


class Wake(dbus.service.Object):
    def __init__(self, bus, stop):
        super().__init__(bus, PATH)
        self.stop = stop
        # Random session tag and empty contact slots for Everyone mode.
        self.payload = (
            bytes.fromhex("051240") + os.urandom(3) + bytes(4) + b"\x03" + bytes(9)
        )

    @dbus.service.method(
        "org.freedesktop.DBus.Properties", in_signature="s", out_signature="a{sv}"
    )
    def GetAll(self, interface):
        if interface != ADV:
            return {}
        return {
            "Type": dbus.String("peripheral"),
            "ManufacturerData": dbus.Dictionary(
                {dbus.UInt16(76): dbus.ByteArray(self.payload)}, signature="qv"
            ),
            "Timeout": dbus.UInt16(LIFETIME + 15),
        }

    @dbus.service.method(ADV)
    def Release(self):
        self.stop()


def advertising_manager(bus):
    objects = dbus.Interface(
        bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager"
    ).GetManagedObjects(timeout=3)
    for path, interfaces in sorted(objects.items()):
        if MANAGER in interfaces and interfaces.get(ADAPTER, {}).get("Powered"):
            return dbus.Interface(bus.get_object("org.bluez", path), MANAGER)
    raise RuntimeError("Activa un adaptador Bluetooth compatible con anuncios BLE.")


def main():
    if not Path("/sys/class/net/awdl0").exists():
        raise RuntimeError("Activa el receptor de Hytsidrop primero.")
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    manager = advertising_manager(bus)
    loop = GLib.MainLoop()
    wake = Wake(bus, loop.quit)
    failed = False

    def ready():
        print("ready", flush=True)

    def fail(err):
        nonlocal failed
        failed = True
        print(f"error No se pudo anunciar AirDrop por Bluetooth: {err}", flush=True)
        loop.quit()

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, loop.quit)
    GLib.timeout_add_seconds(LIFETIME, loop.quit)
    try:
        manager.RegisterAdvertisement(
            PATH,
            dbus.Dictionary({}, signature="sv"),
            reply_handler=ready,
            error_handler=fail,
            timeout=6,
        )
        loop.run()
    finally:
        try:
            manager.UnregisterAdvertisement(PATH, timeout=2)
        except dbus.DBusException:
            pass
        wake.remove_from_connection()
    return int(failed)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (dbus.DBusException, RuntimeError) as err:
        print(f"error {err}", flush=True)
        raise SystemExit(1)
