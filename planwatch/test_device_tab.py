"""Tests of the tab of the devices, with the hidden window and made-up devices. Run them with
`python -m unittest planwatch.test_device_tab` in the top folder of the repository."""

import tkinter as tk

from planwatch.demo import DEVICES
from planwatch.device_tab import COLUMNS, get_sort_key
from planwatch.devices import NEW, TRUSTED, UNTRUSTED
from planwatch.fakes import CAMERA, FOUND, NEW_ONE, WindowTest
from planwatch.theme import THEMES


class TestDeviceTab(WindowTest):
    def test_new_devices_are_red_until_you_trust_them(self):
        self.scan(FOUND)

        def get_color(table, row):
            tag = table.item(row, "tags")
            return table.tag_configure(tag[0], "foreground") if tag and tag[0] else ""

        red = THEMES[self.app.theme]["bad"]
        for trust, color in ((NEW, red), (UNTRUSTED, red), (TRUSTED, "")):
            self.registry.set_trust([NEW_ONE], trust)
            self.app.choose_filter("history")
            with self.subTest(trust):
                self.assertEqual(str(get_color(self.app.device_tab.table, NEW_ONE)), color)
                line = next(row for row in self.app.history_tab.table.get_children() if self.app.history_tab.table.set(row, "what") == "new device")
                self.assertEqual(str(get_color(self.app.history_tab.table, line)), color)
        # A chosen row keeps its color.
        self.assertEqual(self.app.style.map("Treeview", "foreground"), [])

    def test_long_texts_end_with_dots(self):
        self.scan(FOUND)
        whole = self.registry.describe(self.registry.devices[NEW_ONE])["maker"]
        for width, cut in ((400, False), (60, True)):
            self.app.device_tab.table.column("maker", width=width)
            self.app.device_tab.table.cut_again()
            self.tick()
            shown = self.app.device_tab.table.set(NEW_ONE, "maker")
            with self.subTest(width):
                self.assertEqual(shown != whole, cut)
                self.assertEqual(shown.endswith("\u2026"), cut)
                self.assertTrue(whole.startswith(shown.rstrip("\u2026")))
                self.assertLess(self.app.fonts["label"].measure(shown), width)
        # Only the table cuts them.
        copied = []
        self.app.copy = copied.append
        self.app.copy_list()
        self.assertIn(whole, copied[0])

    def test_new_devices_are_at_the_top(self):
        self.scan(FOUND)
        self.assertEqual(self.get_rows()[0], NEW_ONE)
        self.app.device_tab.table.sort_by("ip")
        self.assertEqual(list(self.get_rows()), [mac for _, mac, *_ in DEVICES])
        self.app.device_tab.table.sort_by("ip")
        self.assertEqual(list(self.get_rows()), [mac for _, mac, *_ in reversed(DEVICES)])

    def test_every_column_sorts(self):
        self.registry.devices[CAMERA].ips = []
        for column in COLUMNS:
            self.app.device_tab.table.sort_by(column)
            self.assertEqual(len(self.get_rows()), 11)

    def test_devices_with_nothing_in_a_column_come_last(self):
        without = {mac for mac in self.registry.devices if not self.registry.describe(self.registry.devices[mac])["model"]}
        self.assertTrue(without)
        for _ in range(2):
            self.app.device_tab.table.sort_by("model")
            self.assertEqual(set(self.get_rows()[-len(without):]), without)

    def test_the_latest_comes_first(self):
        def get_key(last):
            return get_sort_key("last", {**dict.fromkeys(COLUMNS, ""), "trust": "New", "last": last})

        order = ["now", "2027-01-01 12:00", "2026-12-31 23:00", "2026-02-01 08:00"]
        self.assertEqual(sorted(reversed(order), key=get_key), order)

    def test_the_search_looks_everywhere(self):
        for text, count in (("camera", 1), ("192.168.1.5", 2), ("raspberry 31", 1), ("espressif", 1), ("d8:3a:dd", 1), ("nothing", 0)):
            self.app.query.set(text)
            with self.subTest(text):
                self.assertEqual(len(self.get_rows()), count)

    def test_the_columns_share_the_width(self):
        event = tk.Event()
        for width in (1000, 1300, 2400):
            event.width = self.app.scale(width)
            self.app.device_tab.table.fit_columns(event)
            total = sum(self.app.device_tab.table.column(name, "width") for name in COLUMNS)
            self.assertAlmostEqual(total, event.width, delta=self.app.scale(20))

    def test_copies(self):
        # The clipboard stays as it is.
        copied = []
        self.app.copy = copied.append
        self.app.device_tab.choose([CAMERA, NEW_ONE])
        self.app.device_tab.copy_details()
        text = copied[-1]
        self.assertIn("MAC address: " + CAMERA, text)
        self.assertIn("MAC address: " + NEW_ONE, text)
        self.app.copy_list()
        rows = [line.split("\t") for line in copied[-1].split("\n")]
        self.assertEqual((len(rows), {len(row) for row in rows}), (12, {len(COLUMNS) - 1}))
        self.app.filter_buttons["history"].invoke()
        self.app.copy_list()
        rows = [line.split("\t") for line in copied[-1].split("\n")]
        self.assertEqual((len(rows), {len(row) for row in rows}, rows[1][1]), (4, {3}, "risky port opened"))
