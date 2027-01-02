"""Tests of the tab of the Wi-Fi networks, with the hidden window and made-up devices. Run them with
`python -m unittest planwatch.test_wifi_tab` in the top folder of the repository."""

import time
from unittest import mock

from planwatch.alarms import SEEN
from planwatch.demo import ACCESS_POINTS, ADAPTERS, CONNECTION, DEVICES, IMITATION, look_wifi_demo, make_registry
from planwatch.devices import UNTRUSTED
from planwatch.fakes import FOUND, NOTHING, WindowTest
from planwatch.wifi import NOT_ALLOWED, TURNED_OFF, Look
from planwatch.wifi_tab import WATCH


class TestWifiTab(WindowTest):
    ############################################################################
    # The looks

    def test_wifi_networks_are_looked_for_while_the_tab_shows(self):
        self.scan(FOUND)
        self.assertNotIn("wifi", [name for name, _, _ in self.worker.jobs])
        # What the system knows comes first, and a fresh look follows at once. Then the next one waits for the interval.
        self.app.choose_filter("wifi")
        self.assertIn("Looking for the Wi-Fi networks", self.get_text(self.app.status))
        self.assertEqual(self.open_wifi(look_wifi_demo(False), look_wifi_demo(True)), [(False, "all"), (True, "all")])
        self.assertEqual(self.worker.jobs, [])
        self.assertAlmostEqual(self.app.wifi_tab.next_look - time.monotonic(), 60, delta=2)
        self.assertIn(f"9 Wi-Fi networks in reach, from {len(ACCESS_POINTS)} access points", self.get_text(self.app.status))
        # Look now is for the tab that shows.
        self.app.scan_button.invoke()
        self.tick()
        self.assertTrue(self.app.scan_button.instate(["disabled"]))
        self.assertEqual(self.answer_wifi(look_wifi_demo(True)), (True, "all"))
        # A tab that opens again soon still has its networks.
        self.app.choose_filter("all")
        self.app.choose_filter("wifi")
        self.tick()
        self.assertEqual(self.worker.jobs, [])
        self.app.choose_filter("all")
        self.app.wifi_tab.look_now()
        self.tick()
        self.assertEqual(self.worker.jobs, [])
        self.assertIn("devices online", self.get_text(self.app.status))

    def test_imitations_are_looked_for_all_the_time(self):
        self.open_wifi(look_wifi_demo(False), look_wifi_demo(True))
        self.app.choose_filter("all")
        tab = self.app.wifi_tab
        for last, connection, home, on, jobs in (
                (WATCH - 60, CONNECTION, True, True, []), (WATCH, None, True, True, []), (WATCH, CONNECTION, False, True, []),
                (WATCH, CONNECTION, True, False, []), (WATCH, CONNECTION, True, True, ["wifi"])):
            tab.last_end = time.monotonic() - last
            self.app.watch.connection, self.app.watch.home, self.registry.settings["wifi"] = connection, home, on
            self.tick()
            with self.subTest(last=last, connection=connection, home=home, on=on):
                self.assertEqual(self.get_jobs(), jobs)
        # After a start it looks soon, also when the computer runs for a minute only. Without your Wi-Fi in the list it does not
        # look at all: Windows asks about the location when the tab opens.
        for known in (self.registry.wifi, {}):
            registry = make_registry()
            registry.wifi = known
            with mock.patch.object(time, "monotonic", lambda: 60):
                self.start(registry)
                self.scan(FOUND, answer=False)
                jobs = [arguments for name, _, arguments in self.worker.jobs if name == "wifi"]
                self.assertEqual(jobs, [(False, "all")] if known else [])
                # What the system knows comes first here too, and a fresh look follows at once.
                if known:
                    self.answer_wifi(look_wifi_demo(False))
                    self.assertEqual(self.answer_wifi(look_wifi_demo(True)), (True, "all"))
                    self.tick()
                    self.assertNotIn("wifi", self.get_jobs())

    def test_the_wifi_of_somebody_else_is_not_yours(self):
        """Neither on a network that is not watched nor with the check turned off."""
        self.scan(FOUND)
        for self.app.watch.connection, self.app.watch.home, self.registry.settings["wifi"] in (
                (None, True, True), (CONNECTION, False, True), (CONNECTION, True, False), (CONNECTION, True, True)):
            self.assertEqual(self.registry.wifi, {})
            self.app.wifi_tab.look_now()
            self.open_wifi(look_wifi_demo(True))
        self.assertEqual(list(self.registry.wifi), ["Anna Home"])

    def test_what_the_system_knew_before_does_not_count(self):
        """An access point of yours can be missing there, and would seem to be new at the next look."""
        router, found = ACCESS_POINTS[0][1], look_wifi_demo(True)
        repeater = router._replace(mac="9c:c9:eb:00:00:01")
        self.open_wifi(found._replace(points={router.mac: router}))
        self.assertEqual(self.registry.wifi, {})
        self.open_wifi(found._replace(points={router.mac: router, repeater.mac: repeater}))
        self.assertIsNone(self.app.notices.wifi_notice)
        self.assertEqual(self.registry.wifi, {"Anna Home": {router.mac: SEEN, repeater.mac: SEEN}})

    def test_what_can_be_yours(self):
        self.open_wifi(look_wifi_demo(False), look_wifi_demo(True))
        tab = self.app.wifi_tab
        repeater = ACCESS_POINTS[0][1]._replace(mac="9c:c9:eb:00:00:01")
        tab.points[repeater.mac] = repeater
        self.registry.wifi["Anna Home"][repeater.mac] = SEEN
        self.app.refresh()
        for mac, can in ((ACCESS_POINTS[0][1].mac, False), (repeater.mac, True), (ACCESS_POINTS[4][1].mac, False), (IMITATION, True)):
            tab.choose(mac)
            with self.subTest(mac):
                self.assertEqual(tab.can_accept(), can)
        tab.choose(ACCESS_POINTS[4][1].mac)
        tab.accept_chosen()
        self.assertNotIn("FRITZ!Box 7590 KL", self.registry.wifi)
        # A repeater that was there from the start has a hint until you say that it is yours.
        tab.choose(repeater.mac)
        self.assertIn("If it is not a repeater", self.app.details.texts[1].get("1.0", "end"))
        tab.accept_chosen()
        self.assertNotIn("If it is not a repeater", self.app.details.texts[1].get("1.0", "end"))

    def test_the_interval_holds_for_wifi_too(self):
        self.open_wifi(NOTHING, look_wifi_demo(True))
        for seconds, text in ((600, "the next at"), (0, "Last look at")):
            self.app.interval.set(seconds)
            self.app.set_interval()
            self.assertIn(text, self.get_text(self.app.status))
        self.assertEqual(self.app.wifi_tab.next_look, float("inf"))
        # A look that is due starts in a moment, so there is no time for the next one yet.
        self.app.watch.every = 600
        self.app.wifi_tab.look_now()
        self.app.show_state()
        self.assertTrue(self.get_text(self.app.status).endswith(", looking now"))
        self.app.wifi_tab.last_end -= 11
        self.assertEqual(self.open_wifi(NOTHING), [(True, "all")])

    def test_the_choice_of_the_wifi_adapter(self):
        tab, menu = self.app.wifi_tab, self.app.wifi_tab.adapter_menu
        # A single adapter leaves no choice. One that is plugged in later shows up at the next look.
        self.open_wifi(NOTHING, look_wifi_demo(True)._replace(adapters={"inside": ADAPTERS["inside"]}))
        self.assertEqual(tab.adapter_button.winfo_manager(), "")
        self.app.scan_button.invoke()
        self.tick()
        self.assertEqual(self.answer_wifi(look_wifi_demo(True)), (True, "all"))
        self.assertEqual((tab.adapter_button.winfo_manager(), self.get_text(tab.adapter_button)), ("pack", "All adapters"))
        self.assertEqual([menu.entrycget(place, "label") for place in range(menu.index("end") + 1)], ["All adapters", *sorted(ADAPTERS.values())])
        for name, manager in (("all", ""), ("wifi", "pack")):
            self.app.choose_filter(name)
            self.assertEqual(tab.adapter_button.winfo_manager(), manager)
        # What the chosen one knows already comes first again.
        menu.invoke(ADAPTERS["usb"])
        self.assertEqual((self.registry.settings["adapter"], self.get_text(tab.adapter_button)), ("usb", ADAPTERS["usb"]))
        self.tick()
        self.assertEqual([self.answer_wifi(look_wifi_demo(fresh, "usb")) for fresh in (False, True)], [(False, "usb"), (True, "usb")])
        self.assertEqual({tab.table.set(row, "band") for row in tab.table.get_children()}, {"2.4 GHz"})
        # A look that ends after the choice was for the one before, so it does not count.
        self.app.scan_button.invoke()
        self.tick()
        menu.invoke("All adapters")
        before = tab.points
        self.assertEqual(self.answer_wifi(NOTHING), (True, "usb"))
        self.assertEqual(tab.points, before)
        self.assertEqual(self.answer_wifi(look_wifi_demo(False)), (False, "all"))
        self.assertEqual(len(tab.points), len(ACCESS_POINTS))

    def test_a_wifi_adapter_that_is_not_plugged_in(self):
        registry = make_registry()
        registry.settings["adapter"] = "usb"
        self.start(registry)
        tab = self.app.wifi_tab
        others = look_wifi_demo(True)._replace(adapters={"inside": ADAPTERS["inside"], "other": "Other"})
        self.assertEqual(self.open_wifi(others, others), [(False, "usb"), (True, "usb")])
        self.assertEqual((self.get_text(tab.adapter_button), tab.adapter.get()), ("All adapters", "all"))
        # It is still the chosen one when it is back.
        self.app.scan_button.invoke()
        self.tick()
        self.answer_wifi(look_wifi_demo(True, "usb"))
        self.assertEqual((self.get_text(tab.adapter_button), tab.adapter.get()), (ADAPTERS["usb"], "usb"))

    ############################################################################
    # What shows

    def test_the_table_of_wifi_networks(self):
        self.open_wifi(NOTHING, look_wifi_demo(True))
        table = self.app.wifi_tab.table
        # On a small screen, such as the one of the workflow, the columns are narrow and cut long texts.
        for column in table.columns:
            table.column(column, width=400)
        table.cut_again()
        self.app.root.update_idletasks()
        self.tick()
        rows = table.get_children()
        self.assertEqual([table.set(row, "signal") for row in rows[:3]], ["96%", "86%", "79%"])
        self.assertEqual({table.set(row, "state") for row in rows[:3]}, {"yours"})
        # The card of the printer made up its address, but the printer itself is on the network.
        self.assertEqual(table.set(rows[2], "maker"), "Hewlett Packard")
        self.assertEqual((table.set(rows[-1], "name"), table.set(rows[-1], "maker")), ("(hidden)", "private address"))
        red = {table.set(row, "name"): table.set(row, "security") for row in rows if table.item(row, "tags") == (UNTRUSTED,)}
        self.assertEqual(red, {"Anna Home": "\u26a0 imitation?", "Corner Cafe": "\u26a0 no password", "grandpa": "\u26a0 WEP"})
        self.app.query.set("cafe wpa2")
        self.assertEqual([table.set(row, "name") for row in table.get_children()], ["Corner Cafe staff"])
        self.app.query.set("")
        for column in table.columns:
            for backward in (False, True):
                table.sort_by(column)
                self.assertEqual((table.sorting, len(table.get_children())), ((column, backward), len(ACCESS_POINTS)))
        table.sorting = ("signal", True)
        table.sort_by("channel")
        channels = [(table.set(row, "band"), int(table.set(row, "channel"))) for row in table.get_children()]
        self.assertEqual(channels, sorted(channels))

    def test_the_chosen_wifi_network(self):
        copied = []
        self.app.copy = copied.append
        self.open_wifi(NOTHING, look_wifi_demo(True))
        self.assertEqual(self.get_text(self.app.details.chosen_name), "No network chosen")
        self.assertTrue(self.app.details.wifi_copy.instate(["disabled"]))
        for mac, facts, note in (
            (ACCESS_POINTS[0][1].mac, ("Belongs to\tArcher AX55, 192.168.1.1", "Channel\t6 (2.4 GHz), shared with 1 other",
                                       "Devices on it\t4, and the channel is 31% busy"), "WPA3 is the best"),
            (IMITATION, ("Signal\t71%, -64 dBm", "Security\tno password"), "It can be an imitation"),
            (ACCESS_POINTS[5][1].mac, ("Channel\t100 (5 GHz), not shared",), "WPA3 is the best"),
        ):
            self.app.wifi_tab.table.selection_set(mac)
            self.app.details.show_details()
            with self.subTest(mac):
                shown = [text.get("1.0", "end") for text in self.app.details.texts]
                for fact in facts:
                    self.assertIn(fact, shown[0])
                self.assertIn(note, shown[1])
        self.assertEqual(self.get_text(self.app.details.chosen_state), "WPA2 and WPA3, 42%")
        self.app.details.wifi_copy.invoke()
        self.assertIn("Manufacturer: AVM GmbH", copied[-1])
        self.app.wifi_tab.copy_mac()
        self.assertEqual(copied[-1], ACCESS_POINTS[5][1].mac)
        self.app.copy_list()
        lines = copied[-1].splitlines()
        self.assertEqual((len(lines), lines[0].split("\t")[:3]), (1 + len(ACCESS_POINTS), ["Name", "Known", "Security"]))
        # A network that is gone is not chosen any more.
        self.app.scan_button.invoke()
        self.tick()
        self.answer_wifi(NOTHING)
        self.assertEqual(self.get_text(self.app.details.chosen_name), "No network chosen")
        self.assertEqual(self.get_text(self.app.wifi_tab.message_text), "No Wi-Fi network is in reach.")

    def test_the_buttons_for_the_table_and_the_graph(self):
        tab = self.app.wifi_tab
        self.assertEqual(tab.view_tools.winfo_manager(), "")
        self.show_graph()
        for name, shown in (("wifi", tab.graph), ("all", self.app.device_tab.table), ("history", self.app.history_tab.table), ("wifi", tab.graph)):
            self.app.choose_filter(name)
            places = (self.app.device_tab.table, self.app.history_tab.table, tab.table, tab.graph)
            with self.subTest(name):
                self.assertEqual([place for place in places if place.winfo_manager()], [shown])
                self.assertEqual([table for table, bar in self.app.bars.items() if bar.winfo_manager()], [shown] if shown in self.app.bars else [])
                self.assertEqual(tab.view_tools.winfo_manager(), "pack" if name == "wifi" else "")
        # What is chosen in one of them is chosen in the other too.
        tab.table.selection_set(IMITATION)
        tab.view_buttons["table"].invoke()
        self.assertEqual((tab.table.winfo_manager(), tab.graph.winfo_manager(), tab.get_chosen().mac), ("grid", "", IMITATION))

    def test_the_view_is_kept(self):
        self.app.wifi_tab.view_buttons["graph"].invoke()
        registry = make_registry()
        for value, view in ((self.registry.settings["view"], "graph"), ("table", "table"), ("other", "table"), (None, "table")):
            registry.settings["view"] = value
            self.start(registry)
            with self.subTest(value):
                self.assertEqual((self.app.wifi_tab.view, self.app.wifi_tab.get_card()[1]), (view, f"Choose one in the {view}"))

    def test_the_model_from_the_announcement_of_an_access_point(self):
        self.scan(FOUND)
        router = self.registry.devices[DEVICES[0][1]]
        router.facts.update(make="", model="", names={})
        self.assertEqual(self.registry.describe(router)["name"], "(no name)")
        self.open_wifi(look_wifi_demo(True))
        self.assertEqual(self.registry.describe(router)["name"], "TP-Link Archer AX55")
        # What it says itself is better.
        router.facts.update(make="Acme", model="R200")
        self.app.refresh()
        self.assertEqual(self.registry.describe(router)["model"], "Acme R200")

    def test_when_wifi_networks_can_not_show(self):
        for result, text, button in ((Look({}, {}, TURNED_OFF), "turned off", False), (ValueError("odd"), "can't be shown: odd", False),
                                     (Look({}, {}, NOT_ALLOWED), "may use the location", True)):
            self.start(make_registry())
            self.open_wifi(result)
            tab = self.app.wifi_tab
            with self.subTest(text):
                self.assertIn(text, self.get_text(tab.message_text))
                self.assertEqual((tab.message.winfo_manager(), bool(tab.message_button.winfo_manager())), ("place", button))
                # It tries again soon, as the user can change what is wrong.
                self.assertAlmostEqual(tab.next_look - time.monotonic(), 5, delta=2)
                self.assertEqual(self.get_text(self.app.status), "No Wi-Fi networks to show")
        with mock.patch("planwatch.wifi_tab.os.startfile", create=True) as opened:
            tab.open_settings()
        opened.assert_called_once_with("ms-settings:privacy-location")
        # It is in the place of the graph as well.
        for view, place in (("graph", tab.graph), ("table", tab.table)):
            tab.view_buttons[view].invoke()
            self.assertEqual(str(tab.message.place_info()["in"]), str(place))
        tab.look_now()
        self.assertEqual(self.open_wifi(look_wifi_demo(True)), [(True, "all")])
        self.assertEqual(tab.message.winfo_manager(), "")
