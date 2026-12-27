"""Name persistence without modifying the logged-in user's settings."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import display_name as names


class NameTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.enterContext(patch.object(names, "SYSTEM_FILE", base / "config"))
        self.enterContext(patch.object(names, "NAME_FILE", base / "user" / "receiver-name"))

    def test_defaults_override_and_restore(self):
        self.assertEqual(names.current(), "Hytsidrop")
        names.SYSTEM_FILE.write_text("RECEIVER_USER=test\nRECEIVER_NAME=Fedora\n")
        self.assertEqual(names.current(), "Fedora")
        self.assertEqual(names.save("  PC de María  "), "PC de María")
        self.assertEqual(names.current(), "PC de María")
        self.assertEqual(names.NAME_FILE.stat().st_mode & 0o777, 0o600)
        names.save("ñ" * 63)
        self.assertEqual(names.current(), "ñ" * 63)
        names.NAME_FILE.unlink()
        self.assertEqual(names.current(), "Fedora")

    def test_invalid_inputs_do_not_replace_the_last_valid_name(self):
        names.save("Laptop")
        for text in ("", "    ", "x" * 64, "a\nb", "a\tb", "a\u202eb", "\x00"):
            with self.assertRaises(ValueError):
                names.save(text)
        self.assertEqual(names.current(), "Laptop")
        with patch.object(names.os, "replace", side_effect=OSError):
            with self.assertRaises(OSError):
                names.save("Otro")
        self.assertEqual(names.current(), "Laptop")
        self.assertEqual(list(names.NAME_FILE.parent.iterdir()), [names.NAME_FILE])

    def test_invalid_file_and_symlink_fall_back(self):
        names.save("Equipo")
        names.NAME_FILE.write_bytes(b"\xff")
        self.assertEqual(names.current(), "Hytsidrop")
        names.NAME_FILE.unlink()
        other = names.NAME_FILE.parent / "other"
        other.write_text("Private")
        names.NAME_FILE.symlink_to(other)
        self.assertEqual(names.current(), "Hytsidrop")
        names.save("Laptop")
        self.assertEqual(other.read_text(), "Private")
