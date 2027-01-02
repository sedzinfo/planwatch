"""Tests of the details of a device or a Wi-Fi network, with the hidden window and made-up devices. Run them with
`python -m unittest planwatch.test_details` in the top folder of the repository."""

import tkinter as tk

from planwatch.demo import DEVICES, MAPPINGS
from planwatch.devices import UNTRUSTED
from planwatch.fakes import CAMERA, FOUND, NEW_ONE, PI, WindowTest


class TestDetails(WindowTest):
    def test_what_is_known_about_a_device(self):
        self.scan(FOUND)
        self.answer_check("mappings", MAPPINGS)
        self.registry.devices[CAMERA].earlier = ["192.168.1.53"]
        self.app.device_tab.choose([CAMERA])
        facts, notes = (text.get("1.0", "end") for text in self.app.details.texts)
        for text in ("192.168.1.52 (before: 192.168.1.53)", CAMERA, "Hikvision", "DS-2CD2043", "IP camera (UPnP)"):
            self.assertIn(text, facts)
        self.assertIn("Port 23, Telnet", notes)
        self.assertIn("not trusted", self.get_text(self.app.details.chosen_state))
        self.app.device_tab.choose([DEVICES[6][1]])
        self.assertIn("the router sends TCP port 5001", self.app.details.texts[1].get("1.0", "end"))
        self.assertEqual(self.registry.mappings, MAPPINGS)
        self.app.device_tab.choose([PI])
        self.assertIn("SSH key\tssh-ed25519 SHA256:", self.app.details.texts[0].get("1.0", "end"))

    def test_a_text_that_is_read_does_not_jump(self):
        self.scan(FOUND)
        self.app.device_tab.choose([DEVICES[6][1]])
        notes = self.app.details.texts[1]
        notes.mark_set("insert", "3.0")
        self.app.filter_buttons["history"].invoke()
        rows = self.app.history_tab.table.get_children()
        self.app.refresh()
        self.assertEqual(notes.index("insert"), "3.0")
        self.assertEqual(self.app.history_tab.table.get_children(), rows)
        # Something that happened is in both at once.
        self.app.device_tab.set_trust(UNTRUSTED)
        self.assertEqual(len(self.app.history_tab.table.get_children()), len(rows) + 1)
        self.assertIn("To keep it out", notes.get("1.0", "end"))

    def test_a_name_belongs_to_the_device_for_which_it_was_typed(self):
        self.app.device_tab.choose([CAMERA])
        self.app.details.label.insert(0, "Garage")
        # Another device is chosen before Enter.
        self.app.device_tab.choose([NEW_ONE])
        self.assertEqual(self.app.details.label.get(), "")
        self.app.device_tab.choose([CAMERA])
        self.assertEqual(self.app.details.label.get(), "Garage")
        self.assertEqual([self.registry.devices[mac].label for mac in (CAMERA, NEW_ONE)], ["Garage", ""])

    def test_without_a_choice_there_is_nothing_to_do(self):
        self.app.device_tab.choose([])
        for name, button in self.app.details.buttons.items():
            self.assertTrue(button.instate(["disabled"]), name)
        self.assertEqual(self.get_text(self.app.details.chosen_name), "No device chosen")

    def test_each_tab_has_its_tools(self):
        self.scan(FOUND)
        self.app.device_tab.choose([CAMERA])
        self.app.details.label.insert(0, "Garage")
        left = self.app.details.device_tools.master
        self.app.root.update_idletasks()
        size = left.winfo_reqwidth(), left.winfo_reqheight()
        for name, wifi in (("wifi", True), ("wifi", True), ("history", False), ("wifi", True), ("all", False)):
            self.app.choose_filter(name)
            self.app.root.update_idletasks()
            with self.subTest(name):
                self.assertEqual((bool(self.app.details.wifi_tools.winfo_manager()), bool(self.app.details.device_tools.winfo_manager())), (wifi, not wifi))
                least = self.app.details.card.columnconfigure(0)["minsize"], self.app.details.card.rowconfigure(0)["minsize"]
                self.assertEqual(least, (size[0] + self.app.scale(18), size[1]))
        # What was typed before the tab changed is not lost.
        self.assertEqual(self.registry.devices[CAMERA].label, "Garage")

    def test_a_low_window_leaves_room_for_the_table(self):
        event = tk.Event()
        event.widget = self.app.root
        for height, low in ((540, True), (541, True), (800, False), (540, True)):
            event.height = self.app.scale(height)
            self.app.details.fit_height(event)
            with self.subTest(height):
                self.assertEqual([widget.winfo_manager() for widget in (self.app.details.chosen_state, self.app.details.more_buttons)],
                                 ["", ""] if low else ["pack", "pack"])
