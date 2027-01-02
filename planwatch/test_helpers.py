"""Tests of the small parts: the texts and files, the thread for the work, the icon, and the start after a login. Run
them with `python -m unittest planwatch.test_helpers` in the top folder of the repository."""

import os
import struct
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

from planwatch import autostart
from planwatch.helpers import WINDOWS, clean_text, format_length, format_mac, join_words, take_lock, write_file
from planwatch.icon import ALERT, CALM, SIZES, draw_icon, make_ico, make_png
from planwatch.tray import NIN_BALLOONUSERCLICK, WM_APP, WM_LBUTTONUP, Tray
from planwatch.worker import Worker


class TestTexts(unittest.TestCase):
    def test_texts_of_devices_are_clean_and_short(self):
        self.assertEqual(clean_text("  TV\r\n\x1b[31m\u202e in\tthe room "), "TV [31m in the room")
        self.assertEqual(clean_text("Τηλεόραση"), "Τηλεόραση")
        self.assertEqual(len(clean_text("x" * 1000)), 60)

    def test_lists_of_words(self):
        for words, text in (("a", "a"), ("ab", "a and b"), ("abc", "a, b and c")):
            self.assertEqual(join_words(iter(words)), text)

    def test_formats(self):
        self.assertEqual(format_mac("D8-3A-DD-00-00-01"), "d8:3a:dd:00:00:01")
        for seconds, text in ((5, "less than a minute"), (60, "1 min"), (3599, "59 min"), (3600, "1 hour"), (90000, "1 day"), (200000, "2 days")):
            self.assertEqual(format_length(seconds), text)


class TestFiles(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.folder = Path(place.name)

    def test_a_file_is_written_as_a_whole(self):
        file = self.folder / "new" / "a.txt"
        write_file(file, "one")
        write_file(file, "δύο")
        self.assertEqual(file.read_text(encoding="utf-8"), "δύο")
        self.assertEqual([path.name for path in file.parent.iterdir()], ["a.txt"])

    def test_the_app_runs_once(self):
        first = take_lock(self.folder)
        self.assertIsNone(take_lock(self.folder))
        first.close()
        second = take_lock(self.folder)
        self.assertIsNotNone(second)
        second.close()


class TestWorker(unittest.TestCase):
    def test_jobs_and_errors_come_back_in_order(self):
        worker = Worker()
        worker.start()
        worker.add("good", max, 1, 2)
        worker.add("bad", int, "x")
        results = []
        while len(results) < 2:
            results += worker.take()
            time.sleep(0.01)
        self.assertEqual(results[0], ("good", 2, None))
        self.assertIsInstance(results[1][2], ValueError)
        # One that has nothing to do with the others does not wait for them.
        worker.add("wait", worker.wait, 60)
        worker.add_apart("apart", max, 3, 4)
        worker.add_apart("apart", int, "x")
        results = []
        while len(results) < 2:
            results += worker.take()
            time.sleep(0.01)
        self.assertEqual({name for name, _, _ in results}, {"apart"})
        self.assertEqual(sorted(str(result or type(error).__name__) for _, result, error in results), ["4", "ValueError"])
        # A job that waits ends at once when the app closes.
        worker.add("wait", worker.wait, 60)
        worker.stop()
        worker.join(5)
        self.assertFalse(worker.is_alive())


class TestIcon(unittest.TestCase):
    def test_the_picture_has_every_pixel(self):
        data = make_png(32)
        self.assertEqual(struct.unpack(">2I", data[16:24]), (32, 32))
        size = struct.unpack(">I", data[33:37])[0]
        self.assertEqual(len(zlib.decompress(data[41:41 + size])), 32 * (1 + 4 * 32))

    def test_the_dot_tells_whether_a_device_needs_you(self):
        middle = 32 * 23 + 16
        self.assertEqual(draw_icon(32)[middle], (*CALM, 255))
        self.assertEqual(draw_icon(32, alert=True)[middle], (*ALERT, 255))
        # The corners are empty.
        self.assertEqual(draw_icon(32)[0][3], 0)

    def test_the_file_has_all_sizes(self):
        data = make_ico()
        self.assertEqual(struct.unpack("<3H", data[:6]), (0, 1, len(SIZES)))
        end = 6 + 16 * len(SIZES)
        for number, size in enumerate(SIZES):
            width, _, _, _, _, depth, length, at = struct.unpack("<4B2H2I", data[6 + 16 * number:22 + 16 * number])
            self.assertEqual((width, depth, at), (size % 256, 32, end))
            end += length
        self.assertEqual(end, len(data))


@unittest.skipUnless(WINDOWS, "the icon beside the clock is for Windows")
class TestTray(unittest.TestCase):
    def test_the_icon_passes_on_clicks_and_goes_away(self):
        tray = Tray("test")
        # Without a taskbar too, the icon waits for one until it is closed.
        self.addCleanup(tray.close)
        if not tray.open():
            self.skipTest("no taskbar")
        tray.set_state("x" * 500, True)
        for click in (WM_LBUTTONUP, NIN_BALLOONUSERCLICK, 0x200):
            tray.user32.PostMessageW(tray.hwnd, WM_APP, 1, click)
        end = time.monotonic() + 5
        taken = []
        while len(taken) < 2 and time.monotonic() < end:
            taken += tray.take()
            time.sleep(0.01)
        self.assertEqual(taken, ["open", "open"])
        tray.close()
        self.assertFalse(tray.is_alive())
        self.assertFalse(tray.shown)
        # Closing it twice does no harm.
        tray.close()

    def test_two_icons_at_once(self):
        trays = [Tray("one"), Tray("two")]
        for tray in trays:
            tray.open()
        for tray in trays:
            tray.close()
        self.assertFalse(any(thread.name == "planwatch tray" for thread in threading.enumerate()))


class TestAutostart(unittest.TestCase):
    """The start after a login, with a key and a file that only these tests use, and each run of them has its own."""

    KEY = rf"Software\planwatch-test-{os.getpid()}"

    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        for name, value in (("RUN_KEY", self.KEY), ("DESKTOP_FILE", Path(place.name) / "a" / "planwatch.desktop")):
            patcher = mock.patch.object(autostart, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        if WINDOWS:
            self.addCleanup(self.delete_key)

    def delete_key(self):
        import winreg

        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, self.KEY)
        except FileNotFoundError:
            pass

    def test_on_and_off(self):
        self.assertEqual(autostart.read_autostart(), "")
        autostart.refresh_autostart()
        self.assertEqual(autostart.read_autostart(), "")
        autostart.write_autostart(True)
        self.assertIn("--hidden", autostart.read_autostart())
        autostart.write_autostart(False)
        autostart.write_autostart(False)
        self.assertEqual(autostart.read_autostart(), "")

    def test_an_exe_that_moved_starts_from_its_new_place(self):
        for place in ("C:/old/LanWatch.exe", "C:/new place/LanWatch.exe"):
            with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", place):
                if place.startswith("C:/old"):
                    autostart.write_autostart(True)
                autostart.refresh_autostart()
        self.assertIn('"C:/new place/LanWatch.exe"', autostart.read_autostart())
        self.assertNotIn("old", autostart.read_autostart())

    def test_python_starts_this_package_by_its_path(self):
        command = autostart.get_command()
        self.assertTrue(Path(command[0]).exists())
        self.assertTrue(Path(command[1]).samefile(Path(autostart.__file__).with_name("__main__.py")))


if __name__ == "__main__":
    unittest.main()
