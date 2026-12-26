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
        # Avoid the user's session bus name and do not call do_activate.
        cls.app.set_flags(panel.Gio.ApplicationFlags.NON_UNIQUE)
        cls.app.register()
        cls.app.build()
        cls.addClassCleanup(cls.app.window.destroy)
        cls.app.approval.pending = None
        cls.app.approval.last_result = ""

    def setUp(self):
        self.active.return_value = "usb"
        self.adapter.return_value = "wltest"
        self.snapshot.return_value = dict(receiver_name="Fedora", discover_count=0, ask_count=0)
        self.radio_channel.return_value = 149
        self.app.busy = False
        self.app.refresh()

    def test_live_channel_and_missing_status(self):
        self.assertEqual(self.app.badge.get_text(), "5 GHz · 149")
        self.assertEqual(panel.channel_label(6), "2,4 GHz · 6")
        self.assertEqual(panel.channel_label(None), "AirDrop")
        self.assertFalse(self.app.radios["internal"].get_sensitive())
        self.assertTrue(self.app.power.get_active())
        self.assertTrue(self.app.transfer.get_sensitive())
        self.assertIn("Fedora", self.app.tray_status.get_label())
        self.radio_channel.return_value = 0
        self.app.refresh()
        self.assertEqual(self.app.badge.get_text(), "AirDrop")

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
