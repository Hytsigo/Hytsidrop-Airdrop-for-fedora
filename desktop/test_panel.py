"""Panel tests use fake systemd, radio, approval and tray backends."""
import unittest
from unittest.mock import patch

from progress import Meter

try:
    import hytsidrop as panel
except (ImportError, ValueError):
    panel = None


class ProgressTest(unittest.TestCase):
    def test_uses_decimal_units_and_growth_over_elapsed_time(self):
        meter = Meter(None)
        meter.total = 279_394_207
        self.assertNotIn("MB/s", meter.update(0, 83_300_000)[1])
        fraction, text = meter.update(10, 170_700_000)
        self.assertAlmostEqual(fraction, .611, places=3)
        self.assertIn("170,7 MB de 279,4 MB", text)
        self.assertIn("8,74 MB/s · ≈ 12 s", text)

    def test_unknown_total_and_stall(self):
        meter = Meter(None)
        meter.total = 0
        self.assertEqual(meter.update(0, 12_000), (None, "12,0 kB"))
        self.assertEqual(meter.update(3, 12_000), (None, "12,0 kB\n0,00 MB/s"))
        self.assertIn("1,20 GB", meter.update(4, 1_200_000_000)[1])

    def test_speed_is_not_capped_at_ten(self):
        meter = Meter(None)
        meter.total = 100_000_000
        meter.update(0, 0)
        self.assertIn("20,00 MB/s", meter.update(3, 60_000_000)[1])


@unittest.skipUnless(panel and panel.Gtk.init_check()[0], "needs GTK 3 and a display")
class PanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("Approval", "Indicator", "active", "adapter", "snapshot",
                     "radio_channel", "notify"):
            setattr(cls, name, cls.enterClassContext(patch.object(panel, name)))
        cls.enterClassContext(patch.object(panel.App, "watch", return_value=None))
        cls.app = panel.App()
        # Avoid the user's session bus name.
        cls.app.set_flags(panel.Gio.ApplicationFlags.NON_UNIQUE)
        cls.app.register()
        cls.app.build()
        cls.addClassCleanup(cls.app.window.destroy)
        cls.app.approval.pending = None
        cls.app.approval.last_result = ""

    def setUp(self):
        self.active.return_value = "usb"
        self.adapter.return_value = "wltest"
        self.snapshot.return_value = dict(receiver_name="Fedora", mdns_announced=True,
                                          discover_count=0, ask_count=0)
        self.radio_channel.return_value = 149
        self.app.busy = False
        self.app.radio_error = ""
        self.app.refresh()

    def test_opening_and_reopening_never_starts_the_radio(self):
        self.active.return_value = None
        self.app.refresh()
        with patch.object(self.app.window, "present"), patch.object(self.app, "enable") as enable:
            self.app.do_activate()
            self.app.do_activate()
            self.app.refresh()
            enable.assert_not_called()
            self.assertFalse(self.app.power.get_active())
            self.assertFalse(self.app.tray_send.get_sensitive())
            self.app.power.set_active(True)
            enable.assert_called_once_with()

    def test_receiver_waits_for_announcement(self):
        self.snapshot.return_value["mdns_announced"] = False
        self.app.refresh()
        self.assertFalse(self.app.transfer.get_sensitive())
        self.assertFalse(self.app.tray_send.get_sensitive())
        self.assertTrue(self.app.power.get_sensitive())
        self.snapshot.return_value["mdns_announced"] = True
        self.app.refresh()
        self.assertTrue(self.app.transfer.get_sensitive())

    def test_switch_timer_and_controls_during_start_and_stop(self):
        self.active.return_value = None
        self.app.refresh()
        for requested, target in [(True, "usb"), (False, None)]:
            with patch.object(panel, "start_radio", return_value="Fedora") as start, \
                 patch.object(panel, "stop_radio") as stop, \
                 patch.object(panel.Meter, "read", return_value=None), \
                 patch.object(panel.threading, "Thread") as thread, \
                 patch.object(panel.GLib, "timeout_add", return_value=55) as timer, \
                 patch.object(panel.GLib, "source_remove") as remove, \
                 patch.object(panel.GLib, "idle_add", side_effect=lambda f, *a: f(*a)):
                self.app.power.set_active(requested)
                self.assertTrue(self.app.busy)
                self.assertFalse(self.app.power.get_sensitive())
                self.assertFalse(self.app.transfer.get_sensitive())
                self.assertEqual(self.app.badge.get_text(), "00:00")
                interval, tick, label, started = timer.call_args.args
                self.assertEqual(interval, 1000)
                with patch.object(panel.time, "monotonic", return_value=started + 65.1):
                    self.assertTrue(tick(label, started))
                self.assertEqual(self.app.badge.get_text(), "01:05")
                self.assertIn("01:05", self.app.tray_status.get_label())
                self.active.return_value = target
                thread.call_args.kwargs["target"]()
                remove.assert_called_once_with(55)
                (start if requested else stop).assert_called_once_with("usb")
                self.assertFalse(self.app.busy)
                self.assertEqual(self.app.power.get_active(), requested)
                self.assertEqual(self.app.transfer.get_sensitive(), requested)
                self.assertNotIn("01:05", self.app.tray_status.get_label())

    def test_live_channel_and_missing_status(self):
        self.assertEqual(self.app.badge.get_text(), "5 GHz · 149")
        self.assertEqual(panel.channel_label(6), "2,4 GHz · 6")
        self.assertEqual(panel.channel_label(None), "AirDrop")
        self.assertFalse(self.app.radios["internal"].get_sensitive())
        self.assertTrue(self.app.power.get_active())
        self.assertTrue(self.app.transfer.get_sensitive())
        self.assertIn("Fedora", self.app.tray_status.get_label())
        self.assertFalse(self.app.tray_status.get_sensitive())
        self.radio_channel.return_value = 0
        self.app.refresh()
        self.assertEqual(self.app.badge.get_text(), "AirDrop")

    def test_edit_receiver_name_and_cancel(self):
        from gi.repository import Gtk
        original = self.app.name_hint.get_text()
        self.addCleanup(self.app.name_hint.set_text, original)
        def edit(dialog):
            entry = next(w for w in dialog.get_content_area() if isinstance(w, Gtk.Entry))
            self.assertEqual(entry.get_text(), "Equipo")
            entry.set_text("  ")
            self.assertFalse(dialog.get_widget_for_response(Gtk.ResponseType.OK).get_sensitive())
            entry.set_text("Portátil de José")
            self.assertTrue(dialog.get_widget_for_response(Gtk.ResponseType.OK).get_sensitive())
            return Gtk.ResponseType.OK
        with patch.object(panel.display_name, "current", return_value="Equipo"), \
             patch.object(panel.display_name, "save", side_effect=lambda s: s) as save:
            with patch.object(Gtk.Dialog, "run", return_value=Gtk.ResponseType.CANCEL):
                self.app.edit_name(None)
            save.assert_not_called()
            with patch.object(Gtk.Dialog, "run", edit):
                self.app.edit_name(None)
            save.assert_called_once_with("Portátil de José")
        self.assertEqual(self.app.name_hint.get_text(), "Portátil de José")
        self.snapshot.return_value["receiver_name"] = "Portátil de José"
        self.app.refresh()
        self.assertEqual(self.app.identity.get_text(), "Visible como Portátil de José")
        self.assertIn("Portátil de José", self.app.tray_status.get_label())

    def test_unplug_and_switch_adapter(self):
        self.active.return_value = None
        self.adapter.return_value = ""
        self.app.refresh()
        self.assertFalse(self.app.transfer.get_sensitive())
        self.assertFalse(self.app.power.get_active())
        self.assertFalse(self.app.power.get_sensitive())
        self.assertFalse(self.app.tray_send.get_sensitive())
        self.adapter.return_value = "wlan"
        self.app.radios["internal"].set_active(True)
        self.assertIn("desconectará", self.app.note.get_text())
        with patch.object(self.app, "enable") as enable:
            self.app.power.set_active(True)
            enable.assert_called_once_with()
            self.assertFalse(self.app.power.get_active())

    def test_transfer_keeps_receiver_on(self):
        self.app.display_progress((.3, "30 %"))
        self.app.power.set_active(False)
        self.assertTrue(self.app.power.get_active())
        self.assertTrue(self.app.progress_text.get_visible())
        self.assertIn("30 %", self.app.progress_text.get_text())
        self.app.display_progress(None)
        self.assertFalse(self.app.progress_text.get_visible())
        with patch.object(self.app, "disable") as stop:
            self.app.power.set_active(False)
            stop.assert_called_once_with()

    def test_internal_active_on_open(self):
        self.active.return_value = "internal"
        self.app.refresh()
        self.assertEqual(self.app.mode(), "internal")
        self.assertFalse(self.app.radios["usb"].get_sensitive())

    def test_tray_reads_panel_state_and_does_not_enable_actions_while_busy(self):
        name = "Equipo\n" + "A" * 40
        self.app.show_receiver(name)
        self.assertEqual(self.app.identity.get_text(), f"Visible como {name}")
        self.assertEqual(self.app.tray_status.get_label(), "USB externo · Equipo " + "A" * 16 + "…")
        self.app.busy = True
        self.app.selected()
        self.assertFalse(self.app.tray_send.get_sensitive())
        self.assertFalse(self.app.tray_exit.get_sensitive())
        self.app.busy = False
        self.app.refresh()
        self.assertTrue(self.app.tray_send.get_sensitive())
        self.assertTrue(self.app.tray_exit.get_sensitive())


@unittest.skipUnless(panel, "needs GTK 3 bindings")
class RadioTest(unittest.TestCase):
    def test_start_waits_for_mdns_after_systemd(self):
        waiting = dict(mdns_announced=False, receiver_name="Fedora")
        with patch.object(panel.subprocess, "run") as run, \
             patch.object(panel.time, "sleep") as sleep, \
             patch.object(panel, "snapshot", side_effect=[
                 OSError(), waiting, dict(waiting, mdns_announced=True)]):
            self.assertEqual(panel.start_radio("usb"), "Fedora")
            self.assertEqual(sleep.call_count, 2)
            run.assert_called_once_with(
                ["systemctl", "--no-ask-password", "start", "hytsidrop@usb.service"], check=True)

    def test_failed_start_unwinds_the_requested_profile(self):
        for reading in (None, (.3, "30 %")):
            with patch.object(panel.subprocess, "run"), \
                 patch.object(panel, "stop_radio") as stop, \
                 patch.object(panel.time, "monotonic", side_effect=[10, 31]), \
                 patch.object(panel.Meter, "read", return_value=reading):
                with self.assertRaises(RuntimeError):
                    panel.start_radio("usb")
                if reading:
                    stop.assert_not_called()
                else:
                    stop.assert_called_once_with("usb")

    def test_stop_reports_residual_driver(self):
        with patch.object(panel.subprocess, "run") as run, \
             patch.object(panel, "active", return_value=None), \
             patch.object(panel, "usb_profile_loaded", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "controlador USB"):
                panel.stop_radio("usb")
            run.assert_called_once_with(
                ["systemctl", "--no-ask-password", "stop", "hytsidrop@usb.service"], check=True)


@unittest.skipUnless(panel, "needs GTK 3 bindings")
class OfferTest(unittest.TestCase):
    def test_single_escapes_markup_and_preserves_extension(self):
        from approval import Offer
        offer = Offer.parse(dict(sender="iPhone <1>\n", names=["A & B.mov"],
                                 count=1, bytes=279394207))
        self.assertEqual(offer.summary, "1 archivo · 279,39 MB")
        lines = offer.notification().splitlines()
        self.assertEqual(lines[0], "iPhone &lt;1&gt;")
        self.assertEqual(lines[1], "A &amp; B.mov · 279,39 MB")
        self.assertEqual(len(lines), 3)
        long = Offer.parse(dict(sender="", names=["X" * 120 + ".mov"], count=1, bytes=0))
        self.assertTrue(long.notification().splitlines()[1].endswith(".mov"))
        self.assertEqual(long.summary, "1 archivo")

    def test_multiple_counts_unlisted_files_and_unknown_size(self):
        from approval import Offer
        offer = Offer.parse(dict(sender="Otro", names=["a", "b", "c", "d"], count=12, bytes=0))
        self.assertEqual(offer.summary, "12 archivos")
        self.assertEqual(offer.notification().splitlines()[1], "12 archivos")
        self.assertEqual(offer.count - len(offer.names), 8)

    def test_invalid_request(self):
        from approval import Offer
        for count, size in [(0, 1), (1, -1)]:
            with self.assertRaises(ValueError):
                Offer.parse(dict(sender="test", names=[], count=count, bytes=size))

    @unittest.skipUnless(panel and panel.Gtk.init_check()[0], "needs GTK display")
    def test_offer_buttons_make_explicit_decisions(self):
        from approval import Offer, offer_card
        for popup in [False, True]:
            answers = []
            card, reject = offer_card(Offer("iPhone", ("Un vídeo.mov",), 1, 1200),
                                      answers.append, popup=popup)
            reject.clicked()
            card.get_children()[-1].get_children()[1].clicked()
            self.assertEqual(answers, [False, True])
            card.destroy()
