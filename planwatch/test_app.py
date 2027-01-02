"""Tests of the window as a whole, with the hidden window and made-up devices. Run them with
`python -m unittest planwatch.test_app` in the top folder of the repository."""

import unittest
from unittest import mock

from planwatch import app as app_module
from planwatch.demo import DemoMakers, run_smoke_test
from planwatch.devices import NEW, TRUSTED, UNTRUSTED, Registry
from planwatch.fakes import CAMERA, FOUND, LATER, NEW_ONE, WindowTest, can_open_window
from planwatch.helpers import TITLE


class TestApp(WindowTest):
    def test_filters_and_counts(self):
        self.scan(FOUND)
        for name, count in (("all", 11), (NEW, 1), (UNTRUSTED, 1), (TRUSTED, 9), ("online", 11)):
            self.app.filter_buttons[name].invoke()
            with self.subTest(name):
                self.assertEqual(len(self.get_rows()), count)
                self.assertTrue(self.get_text(self.app.filter_buttons[name]).endswith(f" {count}"))

    def test_trust_from_the_line_at_the_top(self):
        self.scan(FOUND)
        self.assertIn("1 device is new", self.get_text(self.app.banner_text))
        self.app.banner_button.invoke()
        self.assertEqual(self.app.device_tab.table.selection(), (NEW_ONE,))
        self.scan(LATER)
        self.assertEqual(self.get_text(self.app.banner_button), "Trust all")
        self.app.banner_button.invoke()
        self.assertEqual(self.app.banner.winfo_manager(), "")
        self.assertIsNone(self.app.notices.notice)
        # A device that is not trusted stays so.
        self.assertEqual(self.registry.devices[CAMERA].trust, UNTRUSTED)

    def test_the_icon_says_who_is_there(self):
        self.scan(FOUND)
        self.assertEqual(self.tray.state, (f"{TITLE}: 11 online, 1 new", True))
        self.registry.set_trust(list(FOUND), TRUSTED)
        self.app.refresh()
        self.assertEqual(self.tray.state, (f"{TITLE}: 11 online", False))
        self.assertEqual(self.app.root.title(), TITLE)

    def test_the_icon_opens_looks_and_quits(self):
        self.scan(FOUND)
        self.tray.wishes = ["look"]
        self.app.tick()
        self.app.tick()
        self.assertTrue(self.app.watch.scanning)
        self.tray.wishes = ["open", "quit"]
        self.app.tick()
        self.assertTrue(self.worker.stopped)
        self.assertEqual(self.registry.history[-1].what, "stopped")

    def test_the_window_closes_to_the_icon_and_says_so_once(self):
        with mock.patch.object(app_module, "WINDOWS", True):
            self.app.close_window()
            self.app.close_window()
        self.assertEqual(self.tray.messages, ["LAN Watch keeps watching"])
        with mock.patch.object(app_module, "WINDOWS", False):
            self.app.close_window()
        self.assertTrue(self.worker.stopped)

    def test_a_second_start_shows_the_window_of_the_first(self):
        self.start(Registry(self.folder, DemoMakers()))
        with mock.patch.object(app_module, "get_folder", lambda: self.folder), \
                mock.patch.object(app_module, "enable_dpi_awareness"), \
                mock.patch.object(app_module, "take_lock", lambda folder: None), \
                mock.patch.object(app_module.sys, "argv", ["planwatch"]):
            app_module.main()
        self.assertTrue((self.folder / "show").exists())
        with mock.patch.object(self.app, "show") as show:
            self.app.tick()
        self.assertEqual(show.call_count, 1)
        self.assertFalse((self.folder / "show").exists())

    def test_an_error_is_written_to_the_history(self):
        try:
            raise ValueError("unexpected")
        except ValueError as error:
            self.app.report_error(type(error), error, error.__traceback__)
        self.assertIn("ValueError: unexpected", self.registry.history[-1].text)


@unittest.skipUnless(can_open_window(), "no screen")
class TestSmoke(unittest.TestCase):
    def test_every_part_works_once(self):
        self.assertEqual(run_smoke_test(quiet=True), 0)
