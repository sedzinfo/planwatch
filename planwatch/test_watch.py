"""Tests of the watch over the network and its checks, with the hidden window and made-up devices. Run them with
`python -m unittest planwatch.test_watch` in the top folder of the repository."""

import time

from planwatch.demo import ANSWERS, CONNECTION, DEVICES, LATE, MAPPINGS, SERVERS, TOUCHED, make_registry, ping_demo
from planwatch.devices import AWAY, TRUSTED, UNTRUSTED
from planwatch.fakes import CAMERA, FOUND, LATER, NEW_ONE, PI, ROUTER, WindowTest
from planwatch.watch import CHECKS, INTERVALS, TRIES


class TestWatch(WindowTest):
    ############################################################################
    # The scans

    def test_the_first_scan_is_quick_and_the_second_is_thorough(self):
        self.assertEqual(self.worker.jobs, [("scan", "look", (1,))])
        for rounds in (3, 1, 1):
            self.worker.jobs.clear()
            self.worker.results.append(("scan", (CONNECTION, FOUND), None))
            self.app.tick()
            self.worker.jobs.clear()
            # The second follows a second after the first, and the others after the interval.
            pause = self.app.watch.next_scan - time.monotonic()
            self.assertAlmostEqual(pause, 1 if rounds == 3 else 60, delta=0.5)
            self.app.watch.scan_now()
            self.app.tick()
            self.assertIn(("scan", "look", (rounds,)), self.worker.jobs)

    def test_the_intervals(self):
        self.scan(FOUND)
        del self.app.watch.plan_scan
        menu = self.app.interval_button.nametowidget(self.app.interval_button.cget("menu"))
        for number, (seconds, name) in enumerate(INTERVALS):
            menu.invoke(number)
            with self.subTest(name):
                self.assertEqual((self.app.watch.every, self.registry.settings["every"]), (seconds, seconds))
                self.assertEqual(self.get_text(self.app.interval_button), f"Look {name}")
                self.assertAlmostEqual(self.app.watch.next_scan - self.app.watch.last_end, seconds or float("inf"), delta=0.1)
                self.assertEqual("the next at" in self.get_text(self.app.status), seconds >= 300)
        # Only when I ask: nothing starts by itself, but the button still works.
        self.app.tick()
        self.assertEqual(self.worker.jobs, [])
        self.app.scan_button.invoke()
        self.app.tick()
        # A scan that comes seldom is a thorough one.
        self.assertEqual(self.worker.jobs, [("scan", "look", (3,))])

    def test_the_interval_is_kept(self):
        registry = make_registry()
        for value, every in ((1800, 1800), (0, 0), (7, 60), (None, 60)):
            registry.settings["every"] = value
            self.start(registry)
            self.assertEqual(self.app.watch.every, every)

    def test_a_scan_that_fails_is_said_and_the_next_one_comes(self):
        self.worker.jobs.clear()
        self.worker.results.append(("scan", None, OSError("no adapter")))
        self.tick()
        self.assertIn("no adapter", self.get_text(self.app.status))
        self.scan(FOUND)
        self.assertIn("11 of 11 devices online on 192.168.1.0/24", self.get_text(self.app.status))

    def test_without_a_network(self):
        self.scan(None, answer=False)
        self.assertIn("No network to watch", self.get_text(self.app.status))
        self.app.device_tab.choose([CAMERA])
        self.app.details.buttons["Check now"].invoke()
        self.assertEqual(self.worker.jobs, [])

    def test_the_network_of_somebody_else(self):
        self.scan(FOUND)
        others = {CONNECTION.mac: ["192.168.1.10"], "00:00:5e:00:53:01": ["192.168.1.1"], "00:00:5e:00:53:02": ["192.168.1.2"]}
        self.scan(others, answer=False)
        self.assertIn("is not watched", self.get_text(self.app.status))
        self.assertEqual(self.get_text(self.app.banner_button), "Watch this network too")
        self.assertEqual(len(self.registry.devices), len(DEVICES))
        self.app.banner_button.invoke()
        self.scan(others)
        self.assertEqual(len(self.registry.devices), len(DEVICES) + 2)

    def test_devices_are_asked_what_they_are_once_and_silent_ones_a_few_times(self):
        silent = "00:00:5e:00:53:44"
        found = {**FOUND, silent: ["192.168.1.68"]}
        self.scan(found, answer=False)
        self.assertEqual(set(self.identify()), set(found))
        for _ in range(TRIES - 1):
            self.scan(found, answer=False)
            self.assertEqual(self.identify(), [silent])
        self.scan(found, answer=False)
        self.assertEqual(self.identify(), [])
        # Its address moves to another network card and back again: one question for each, and no more.
        for ips, asked in ((["192.168.1.69"], [silent]), (["192.168.1.68"], []), (["192.168.1.69"], [])):
            self.app.watch.asked[silent] = (TRIES, *self.app.watch.asked[silent][1:])
            self.scan({**FOUND, silent: ips}, answer=False)
            self.assertEqual(self.identify(), asked)

    def test_the_ports_are_checked_only_when_the_user_wants_it(self):
        for checked in ([], list(FOUND)):
            self.app.settings_bar.switches["ports"].turn()
            self.app.watch.asked.clear()
            self.scan(FOUND, answer=False)
            self.assertEqual([arguments[2] for _, _, arguments in self.worker.jobs], [checked])
            self.identify()
        # The button is a wish to check them.
        self.app.settings_bar.switches["ports"].turn()
        self.app.device_tab.choose([CAMERA])
        self.app.details.buttons["Check now"].invoke()
        self.assertEqual(self.worker.jobs[-1][2], (CONNECTION, {CAMERA: ["192.168.1.52"]}, [CAMERA]))

    def test_devices_without_a_name_are_asked_for_it_now_and_then(self):
        silent = "00:00:5e:00:53:44"
        found = {**FOUND, silent: ["192.168.1.68"]}
        for _ in range(TRIES):
            self.scan(found)

        def get_asked():
            self.scan(found, answer=False)
            asked = [arguments[1:] for _, _, arguments in self.worker.jobs]
            self.identify()
            return asked

        self.assertEqual(get_asked(), [])
        # Without a look at its ports: after a few minutes, and when it comes back.
        question = [({silent: ["192.168.1.68"]}, [])]
        self.app.watch.next_names = 0
        self.assertEqual([get_asked(), get_asked()], [question, []])
        self.registry.online.discard(silent)
        self.assertEqual([get_asked(), get_asked()], [question, []])
        # Android says what it is, but that is no name. A device outside the range can't answer.
        for facts, asked in (({"system": "Android"}, question), ({"outside": True}, []), ({"outside": False, "names": {"DHCP": "Phone"}}, [])):
            self.registry.add_facts(silent, facts)
            self.registry.online.discard(silent)
            with self.subTest(facts):
                self.assertEqual(get_asked(), asked)

    def test_what_a_device_says_when_it_joins(self):
        said = {"names": {"DHCP": "Annas-S24"}, "system": "Android 15"}
        self.scan(FOUND)
        self.assertEqual(self.listener.own, CONNECTION.ip)
        # It joins before a scan finds it, and the warning has its name.
        phone = "7e:52:c4:9d:08:37"
        self.listener.said = {phone: said}
        self.tick()
        self.assertNotIn(phone, self.registry.devices)
        self.scan({**FOUND, phone: ["192.168.1.64"]})
        self.assertEqual(self.get_notice()[:4], ["New device on your network", "Annas-S24", "Make and model: Android 15", "Type: Phone or tablet"])
        # One that is known gets it at once.
        self.listener.said = {NEW_ONE: said}
        self.tick()
        self.assertEqual(self.registry.devices[NEW_ONE].facts["names"], {"DNS": "ESP_3B77E1", "DHCP": "Annas-S24"})
        self.assertIn("Android 15", self.app.device_tab.table.set(NEW_ONE, "model"))
        # Devices that no scan finds are not kept without end.
        self.listener.said = {f"02:00:00:00:{number // 256:02x}:{number % 256:02x}": said for number in range(300)}
        self.tick()
        self.assertEqual((len(self.app.watch.heard), list(self.app.watch.heard)[-1]), (100, "02:00:00:00:01:2b"))

    def test_it_listens_only_on_your_own_network(self):
        self.scan(FOUND)
        for found in (None, {CONNECTION.mac: ["192.168.1.10"], "00:00:5e:00:53:01": ["192.168.1.1"], "00:00:5e:00:53:02": ["192.168.1.2"]}):
            self.scan(found, answer=False)
            self.assertEqual((self.listener.own, self.trap.own), ("", ""))
            self.scan(FOUND)
            self.assertEqual((self.listener.own, self.trap.own), (CONNECTION.ip, CONNECTION.ip))

    def test_a_device_that_comes_back_is_asked_again(self):
        """It can be another one by then, which copied its MAC address."""
        self.scan(FOUND)
        for away, asked in ((AWAY - 60, []), (AWAY, [PI])):
            self.registry.seen[PI] -= away
            self.registry.online.discard(PI)
            self.scan(FOUND, answer=False)
            jobs = [arguments for _, _, arguments in self.worker.jobs]
            with self.subTest(away):
                self.assertEqual([checked for _, _, checked in jobs], [asked] if asked else [])
            self.worker.jobs.clear()

    def test_the_pings(self):
        self.app.watch.ping = ping_demo
        # An address outside the range of the network leads somewhere else, and this computer needs no ping.
        found = {**FOUND, ROUTER: ["192.168.1.1", "10.0.0.138"], CAMERA: ["192.168.1.52", "192.168.1.57", "192.168.1.12"]}
        self.scan(found, answer=False)
        # They come before the questions to the devices.
        self.assertEqual([name for name, _, _ in self.worker.jobs], ["pings", "facts"])
        job = self.worker.jobs.pop(0)
        addresses = [ip for ips in found.values() for ip in ips if ip not in ("10.0.0.138", CONNECTION.ip)]
        self.assertEqual(job[1:], (ping_demo, (addresses,)))
        self.worker.results.append(("pings", ping_demo(*job[2]), None))
        self.tick()
        # Of a device with several addresses, the one that answers first counts.
        shown = {mac: self.app.device_tab.table.set(mac, "ping") for mac in (ROUTER, PI, CAMERA, DEVICES[3][1], CONNECTION.mac)}
        self.assertEqual(shown, {ROUTER: "<1 ms", PI: "2 ms", CAMERA: "4 ms", DEVICES[3][1]: "", CONNECTION.mac: ""})
        self.app.device_tab.choose([PI])
        self.assertIn("Ping\t2 ms\n", self.app.details.texts[0].get("1.0", "end"))
        # Those that do not answer are at the end, also when the slowest come first.
        for order in (1, -1):
            self.app.device_tab.table.sort_by("ping")
            texts = [self.app.device_tab.table.set(mac, "ping") for mac in self.get_rows()]
            numbers = [0 if text == "<1 ms" else int(text.split()[0]) for text in texts if text]
            with self.subTest(order):
                self.assertEqual(numbers, sorted(numbers, reverse=order < 0))
                self.assertEqual(texts[len(numbers):], [""] * 2)
        # The next pings take the place of these, and when they fail, these stay.
        self.worker.results.append(("pings", None, OSError("no adapter")))
        self.tick()
        self.assertEqual(self.app.device_tab.table.set(PI, "ping"), "2 ms")
        self.worker.results.append(("pings", {"192.168.1.1": 1}, None))
        self.tick()
        self.assertEqual([self.app.device_tab.table.set(mac, "ping") for mac in (ROUTER, PI)], ["1 ms", ""])

    def test_no_pings_on_the_network_of_somebody_else(self):
        self.app.watch.ping = ping_demo
        others = {CONNECTION.mac: ["192.168.1.10"], "00:00:5e:00:53:01": ["192.168.1.1"], "00:00:5e:00:53:02": ["192.168.1.2"]}
        for found in (others, None):
            self.scan(found, answer=False)
            self.assertEqual(self.worker.jobs, [])

    def test_a_silent_device_that_comes_back_gets_all_its_tries_again(self):
        silent = "00:00:5e:00:53:44"
        found = {**FOUND, silent: ["192.168.1.68"]}
        for _ in range(TRIES):
            self.scan(found)
        self.registry.seen[silent] -= AWAY
        self.registry.online.discard(silent)
        for asked in (*[[silent]] * TRIES, []):
            self.scan(found, answer=False)
            self.assertEqual(self.identify(), asked)

    ############################################################################
    # The checks beside the scans

    def test_when_the_checks_run(self):
        self.app.watch.checks, self.app.watch.next_checks = {name: name for name in CHECKS}, dict.fromkeys(CHECKS, 0)
        self.tick()
        self.assertEqual(self.get_jobs(), [])
        self.app.watch.scanning = False
        self.scan(FOUND, answer=False)
        self.assertEqual(self.worker.jobs[-1], ("addresses", "addresses", (CONNECTION,)))
        self.assertEqual(self.get_jobs(), ["facts", "mappings", "addresses"])
        # Each waits for its time.
        for name, seconds in CHECKS.items():
            self.assertAlmostEqual(self.app.watch.next_checks[name] - time.monotonic(), seconds, delta=2)
            self.app.watch.next_checks[name] = 0
            self.tick()
            self.assertEqual(self.get_jobs(), [name])
        # Not when it is turned off, without a network, or on that of somebody else.
        self.registry.settings["addresses"] = False
        for connection, home, jobs in ((CONNECTION, True, ["mappings"]), (None, True, []), (CONNECTION, False, [])):
            self.app.watch.connection, self.app.watch.home, self.app.watch.next_checks = connection, home, dict.fromkeys(CHECKS, 0)
            self.tick()
            self.assertEqual(self.get_jobs(), jobs)

    def test_what_the_checks_find(self):
        self.scan(FOUND)
        self.answer_check("mappings", MAPPINGS)
        # The user found this one to be all right before.
        self.assertIsNone(self.get_notice())
        self.answer_check("addresses", (SERVERS, ANSWERS))
        self.app.device_tab.choose([ROUTER])
        notes = self.app.details.texts[1].get("1.0", "end")
        for text in ("no other device did", "gave the right addresses of 5 well-known sites"):
            self.assertIn(text, notes)
        self.answer_check("mappings", [{**MAPPINGS[0], "ip": "192.168.1.31", "port": "22"}])
        self.assertEqual(self.get_notice()[:2], ["A warning about a device that you trust", "raspberrypi"])
        self.app.notices.notice.buttons["Trust"].invoke()
        self.answer_check("addresses", (SERVERS, [ANSWERS[-1]._replace(right="192.0.2.10")]))
        self.assertEqual(self.get_notice()[1], "Archer AX55")
        # Without the internet, or after a move to another network, there is nothing to say.
        events = list(self.registry.history)
        self.answer_check("addresses", None, OSError("gone"))
        for self.app.watch.connection, self.app.watch.home in ((None, True), (CONNECTION, False)):
            self.answer_check("mappings", [{**MAPPINGS[0], "ip": "192.168.1.52"}])
        self.assertEqual(self.registry.history, events)

    def test_who_touches_a_trap(self):
        self.scan(FOUND)
        self.registry.set_trust(list(self.registry.devices), TRUSTED)
        self.app.refresh()
        self.assertFalse(self.tray.state[1])
        self.trap.said = dict(TOUCHED)
        self.tick()
        texts = self.get_notice()
        self.assertEqual(texts[:3], ["A warning about a device that you trust", "raspberrypi", "IP address: 192.168.1.31"])
        self.assertIn("It connected to ports 23 (Telnet) and 2323 (Telnet) of this computer", texts[3])
        self.assertIn("press Trust", texts[4])
        # It is red everywhere, and the line at the top says what to do.
        self.assertEqual(self.app.device_tab.table.item(PI, "tags"), (UNTRUSTED,))
        self.assertIn("\u26a0 touched", self.app.device_tab.table.set(PI, "security"))
        self.assertTrue(self.tray.state[1])
        self.assertIn("There is a warning about raspberrypi.", self.get_text(self.app.banner_text))
        self.app.notices.notice.buttons["Show"].invoke()
        self.assertEqual((self.app.device_tab.table.selection(), self.app.notices.notice), ((PI,), None))
        self.app.device_tab.choose([CAMERA])
        self.app.banner_button.invoke()
        self.app.details.buttons["Trust"].invoke()
        self.assertEqual(self.registry.devices[PI].alarms, {})
        self.assertNotIn(UNTRUSTED, self.app.device_tab.table.item(PI, "tags"))
        self.assertEqual(self.app.banner.winfo_manager(), "")
        # That was the answer, so it does not come again.
        self.trap.said = dict(TOUCHED)
        self.tick()
        self.assertIsNone(self.get_notice())

    def test_a_device_that_touches_a_trap_before_a_scan_finds_it(self):
        self.scan(FOUND)
        ip = LATER[LATE[1]][0]
        for port in (21, 23):
            self.trap.said = {ip: [port]}
            self.tick()
        # The next scan starts at once, and tells who it is.
        self.assertEqual((self.app.watch.touched, self.app.watch.scanning, self.get_notice()), ({ip: [21, 23]}, True, None))
        self.scan(LATER)
        texts = self.get_notice()
        self.assertEqual((texts[0], self.app.watch.touched), ("New device on your network", {}))
        self.assertIn("It connected to ports 21 (FTP) and 23 (Telnet)", " ".join(texts))
        # What happens on the network of somebody else, or without one, is no matter.
        self.app.watch.touched = {"192.168.1.99": [23]}
        self.scan(None, answer=False)
        self.trap.said = {"192.168.1.99": [23]}
        self.tick()
        self.assertEqual((self.app.watch.touched, list(self.registry.devices[CONNECTION.mac].alarms)), ({}, []))
