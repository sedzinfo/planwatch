"""Tests of the window, which stays hidden, with made-up devices. Run them with
`python -m unittest planwatch.test_app` in the top folder of the repository."""

import csv
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from planwatch import app as app_module
from planwatch.alarms import MINE, SEEN, STRANGE
from planwatch.app import CHECKS, CHOICES, COLUMNS, INTERVALS, TITLE, TRIES, App, get_sort_key
from planwatch.demo import (
    ACCESS_POINTS, ADAPTERS, ANSWERS, CONNECTION, DEVICES, IMITATION, LATE, MAPPINGS, SERVERS, TOUCHED, DemoMakers,
    identify_demo, look_wifi_demo, make_registry, ping_demo, run_smoke_test,
)
from planwatch.devices import AWAY, LOG, NEW, TRUSTED, UNTRUSTED, Registry
from planwatch.trap import TRAPS
from planwatch.wifi import NOT_ALLOWED, TURNED_OFF, Look, get_band
from planwatch.wifi_tab import WATCH

ROUTER, PI, CAMERA, NEW_ONE = (DEVICES[number][1] for number in (0, 7, 9, 10))
FOUND = {mac: [f"192.168.1.{number}"] for number, mac, *_ in DEVICES}
LATER = {**FOUND, LATE[1]: [f"192.168.1.{LATE[0]}"]}
# A look for Wi-Fi networks that finds none.
NOTHING = Look({}, {})


class FakeWorker:
    """Keeps the jobs, and gives their results when a test says so."""

    def __init__(self):
        self.jobs, self.results = [], []
        self.stopped = False

    def add(self, name, function, *arguments):
        self.jobs.append((name, function, arguments))

    add_apart = add

    def take(self):
        results, self.results = self.results, []
        return results

    def stop(self):
        self.stopped = True


class FakeTray:
    """An icon beside the clock that is only a list of wishes."""

    shown = True

    def __init__(self):
        self.wishes, self.state, self.messages = [], None, []

    def take(self):
        wishes, self.wishes = self.wishes, []
        return wishes

    def set_state(self, tip, alert):
        self.state = tip, alert

    def show_message(self, title, text):
        self.messages.append(title)

    def close(self):
        self.shown = False


class FakeListener:
    """Devices that join only in a test."""

    def __init__(self):
        self.own, self.said = None, {}

    def open(self, own):
        self.own = own

    def take(self):
        said, self.said = self.said, {}
        return said


class FakeTrap(FakeListener):
    """Trap ports that somebody touches only in a test."""

    def get_ports(self):
        return TRAPS if self.own else []


def can_open_window():
    """Returns whether a window can open: not on a Linux computer without a screen, as in some workflows."""
    try:
        tk.Tk().destroy()
        return True
    except tk.TclError:
        return False


@unittest.skipUnless(can_open_window(), "no screen")
class TestApp(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.folder = Path(place.name)
        self.start(make_registry())

    def start(self, registry):
        """Opens the app, without a window that shows, and with a clock that stands still between the scans."""
        self.worker, self.tray, self.listener, self.trap = FakeWorker(), FakeTray(), FakeListener(), FakeTrap()
        self.app = App(tk.Tk(), registry, self.worker, "look", identify_demo, "look_wifi", self.tray, self.listener, self.trap, quiet=True)
        self.registry = registry
        self.addCleanup(self.close, self.app)

    def close(self, app):
        try:
            app.root.destroy()
        except tk.TclError:
            pass

    def tick(self):
        """Lets the app do what is due, and then waits for the next call."""
        self.app.tick()
        self.app.root.update_idletasks()

    def scan(self, found, answer=True):
        """Ends the scan that runs, with these devices, and then tells what they are."""
        if not self.app.scanning:
            self.app.scan_now()
            self.tick()
        self.assertEqual(self.worker.jobs.pop()[0], "scan")
        self.worker.results.append(("scan", found and (CONNECTION, found), None))
        self.app.next_scan = float("inf")
        self.app.plan_scan = lambda: None
        self.tick()
        self.app.next_scan = float("inf")
        if answer:
            self.identify()

    def identify(self):
        """Does the job that finds out what devices are. Returns their MAC addresses."""
        asked = []
        for name, function, arguments in self.worker.jobs:
            self.assertEqual(name, "facts")
            self.worker.results.append((name, function(*arguments), None))
            asked += arguments[1]
        self.worker.jobs.clear()
        self.tick()
        return asked

    def get_rows(self):
        return self.app.table.get_children()

    def get_text(self, widget):
        return widget.cget("text")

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
            pause = self.app.next_scan - time.monotonic()
            self.assertAlmostEqual(pause, 1 if rounds == 3 else 60, delta=0.5)
            self.app.scan_now()
            self.app.tick()
            self.assertIn(("scan", "look", (rounds,)), self.worker.jobs)

    def test_the_intervals(self):
        self.scan(FOUND)
        del self.app.plan_scan
        menu = self.app.interval_button.nametowidget(self.app.interval_button.cget("menu"))
        for number, (seconds, name) in enumerate(INTERVALS):
            menu.invoke(number)
            with self.subTest(name):
                self.assertEqual((self.app.every, self.registry.settings["every"]), (seconds, seconds))
                self.assertEqual(self.get_text(self.app.interval_button), f"Look {name}")
                self.assertAlmostEqual(self.app.next_scan - self.app.last_end, seconds or float("inf"), delta=0.1)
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
            self.assertEqual(self.app.every, every)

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
        self.app.choose([CAMERA])
        self.app.buttons["Check now"].invoke()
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
            self.app.asked[silent] = (TRIES, *self.app.asked[silent][1:])
            self.scan({**FOUND, silent: ips}, answer=False)
            self.assertEqual(self.identify(), asked)

    def test_the_ports_are_checked_only_when_the_user_wants_it(self):
        for checked in ([], list(FOUND)):
            self.app.switches["ports"].turn()
            self.app.asked.clear()
            self.scan(FOUND, answer=False)
            self.assertEqual([arguments[2] for _, _, arguments in self.worker.jobs], [checked])
            self.identify()
        # The button is a wish to check them.
        self.app.switches["ports"].turn()
        self.app.choose([CAMERA])
        self.app.buttons["Check now"].invoke()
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
        self.app.next_names = 0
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
        self.assertIn("Android 15", self.app.table.set(NEW_ONE, "model"))
        # Devices that no scan finds are not kept without end.
        self.listener.said = {f"02:00:00:00:{number // 256:02x}:{number % 256:02x}": said for number in range(300)}
        self.tick()
        self.assertEqual((len(self.app.heard), list(self.app.heard)[-1]), (100, "02:00:00:00:01:2b"))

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

    ############################################################################
    # The checks beside the scans

    def get_jobs(self):
        """Returns the names of the jobs that started since the last time, without the scans."""
        jobs, self.worker.jobs = [name for name, _, _ in self.worker.jobs if name != "scan"], []
        return jobs

    def test_when_the_checks_run(self):
        self.app.checks, self.app.next_checks = {name: name for name in CHECKS}, dict.fromkeys(CHECKS, 0)
        self.tick()
        self.assertEqual(self.get_jobs(), [])
        self.app.scanning = False
        self.scan(FOUND, answer=False)
        self.assertEqual(self.worker.jobs[-1], ("addresses", "addresses", (CONNECTION,)))
        self.assertEqual(self.get_jobs(), ["facts", "mappings", "addresses"])
        # Each waits for its time.
        for name, seconds in CHECKS.items():
            self.assertAlmostEqual(self.app.next_checks[name] - time.monotonic(), seconds, delta=2)
            self.app.next_checks[name] = 0
            self.tick()
            self.assertEqual(self.get_jobs(), [name])
        # Not when it is turned off, without a network, or on that of somebody else.
        self.registry.settings["addresses"] = False
        for connection, home, jobs in ((CONNECTION, True, ["mappings"]), (None, True, []), (CONNECTION, False, [])):
            self.app.connection, self.app.home, self.app.next_checks = connection, home, dict.fromkeys(CHECKS, 0)
            self.tick()
            self.assertEqual(self.get_jobs(), jobs)

    def answer_check(self, name, result, error=None):
        self.worker.results.append((name, result, error))
        self.tick()

    def test_what_the_checks_find(self):
        self.scan(FOUND)
        self.answer_check("mappings", MAPPINGS)
        # The user found this one to be all right before.
        self.assertIsNone(self.get_notice())
        self.answer_check("addresses", (SERVERS, ANSWERS))
        self.app.choose([ROUTER])
        notes = self.app.texts[1].get("1.0", "end")
        for text in ("no other device did", "gave the right addresses of 5 well-known sites"):
            self.assertIn(text, notes)
        self.answer_check("mappings", [{**MAPPINGS[0], "ip": "192.168.1.31", "port": "22"}])
        self.assertEqual(self.get_notice()[:2], ["A warning about a device that you trust", "raspberrypi"])
        self.app.notice.buttons["Trust"].invoke()
        self.answer_check("addresses", (SERVERS, [ANSWERS[-1]._replace(right="192.0.2.10")]))
        self.assertEqual(self.get_notice()[1], "Archer AX55")
        # Without the internet, or after a move to another network, there is nothing to say.
        events = list(self.registry.history)
        self.answer_check("addresses", None, OSError("gone"))
        for self.app.connection, self.app.home in ((None, True), (CONNECTION, False)):
            self.answer_check("mappings", [{**MAPPINGS[0], "ip": "192.168.1.52"}])
        self.assertEqual(self.registry.history, events)

    def test_the_menu_of_the_checks(self):
        self.app.checks, self.app.next_checks = {name: name for name in CHECKS}, dict.fromkeys(CHECKS, 0)
        self.scan(FOUND, answer=False)
        self.registry.remarks["x"] = {"servers": "old"}
        menu = self.app.choices_button.nametowidget(self.app.choices_button.cget("menu"))
        labels = [menu.entrycget(number, "label") for number in range(menu.index("end") + 1)]
        self.assertEqual(labels, [text for _, text in CHOICES])
        for on in (False, True):
            for number, (name, _) in enumerate(CHOICES):
                menu.invoke(number)
                with self.subTest(name, on=on):
                    self.assertEqual((self.registry.settings[name], self.app.is_on(name)), (on, on))
            # What the checks found before is forgotten, and only the trap ports tell right away that they are there.
            remarks = [text for texts in self.registry.remarks.values() for text in texts.values() if text]
            self.assertEqual((self.trap.own, len(remarks)), (CONNECTION.ip, 1) if on else ("", 0))
            self.assertEqual(set(self.app.next_checks.values()), {0})
            self.app.next_checks = dict.fromkeys(CHECKS, 5)
        # What was chosen is kept.
        registry = make_registry()
        registry.settings["wifi"] = False
        self.start(registry)
        self.assertEqual([self.app.choices[name].get() for name, _ in CHOICES], [True, False, True])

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
        self.assertEqual(self.app.table.item(PI, "tags"), (UNTRUSTED,))
        self.assertIn("\u26a0 touched", self.app.table.set(PI, "security"))
        self.assertTrue(self.tray.state[1])
        self.assertIn("There is a warning about raspberrypi.", self.get_text(self.app.banner_text))
        self.app.notice.buttons["Show"].invoke()
        self.assertEqual((self.app.table.selection(), self.app.notice), ((PI,), None))
        self.app.choose([CAMERA])
        self.app.banner_button.invoke()
        self.app.buttons["Trust"].invoke()
        self.assertEqual(self.registry.devices[PI].alarms, {})
        self.assertNotIn(UNTRUSTED, self.app.table.item(PI, "tags"))
        self.assertEqual(self.app.banner.winfo_manager(), "")
        # That was the answer, so it does not come again.
        self.trap.said = dict(TOUCHED)
        self.tick()
        self.assertIsNone(self.get_notice())

    def test_something_new_about_a_device_in_the_warning(self):
        self.scan(FOUND)
        self.trap.said = dict(TOUCHED)
        self.tick()
        self.registry.alarm(self.registry.devices[PI], "device changed", "changed: kali", "It says that it is kali now")
        self.tick()
        self.assertIn("It says that it is kali now.", self.get_notice()[4])
        self.app.notice.buttons["Don't trust"].invoke()
        pi = self.registry.devices[PI]
        self.assertEqual((pi.trust, len(pi.alarms), self.app.notice), (UNTRUSTED, 2, None))

    def test_a_warning_about_this_computer(self):
        self.scan(FOUND)
        self.trap.said = {"203.0.113.5": [5555]}
        self.tick()
        self.assertEqual(self.get_notice()[:2], ["A warning about this computer", "DESKTOP-ANNA"])
        self.assertEqual(list(self.app.notice.buttons), ["Show", "Trust"])
        # A second device shares the window, with a few words about each.
        self.trap.said = {"192.168.1.52": [23]}
        self.tick()
        texts = self.get_notice()
        self.assertEqual(texts[0], "2 devices on your network to look at")
        self.assertEqual(texts[1:], ["192.168.1.10   DESKTOP-ANNA   \u26a0 reached from outside",
                                     "192.168.1.52   IP camera   \u26a0 touched a trap, Telnet"])

    def test_a_device_that_touches_a_trap_before_a_scan_finds_it(self):
        self.scan(FOUND)
        ip = LATER[LATE[1]][0]
        for port in (21, 23):
            self.trap.said = {ip: [port]}
            self.tick()
        # The next scan starts at once, and tells who it is.
        self.assertEqual((self.app.touched, self.app.scanning, self.get_notice()), ({ip: [21, 23]}, True, None))
        self.scan(LATER)
        texts = self.get_notice()
        self.assertEqual((texts[0], self.app.touched), ("New device on your network", {}))
        self.assertIn("It connected to ports 21 (FTP) and 23 (Telnet)", " ".join(texts))
        # What happens on the network of somebody else, or without one, is no matter.
        self.app.touched = {"192.168.1.99": [23]}
        self.scan(None, answer=False)
        self.trap.said = {"192.168.1.99": [23]}
        self.tick()
        self.assertEqual((self.app.touched, list(self.registry.devices[CONNECTION.mac].alarms)), ({}, []))

    ############################################################################
    # The warnings

    def get_notice(self):
        """Returns the texts in the warning, or None without one."""
        if not self.app.notice:
            return None
        labels = [child for frame in self.app.notice.winfo_children() for child in frame.winfo_children()]
        return [label.cget("text") for label in labels if isinstance(label, tk.Label)]

    def test_the_warning_waits_until_it_is_known_what_the_device_is(self):
        self.scan(FOUND)
        self.registry.set_trust([NEW_ONE, CAMERA], TRUSTED)
        self.scan(LATER, answer=False)
        self.assertIsNone(self.get_notice())
        self.identify()
        texts = self.get_notice()
        self.assertEqual(texts[:2], ["New device on your network", "Galaxy-S24"])
        self.assertIn("IP address: 192.168.1.63", texts)
        self.app.notice.buttons["Trust"].invoke()
        self.assertIsNone(self.app.notice)
        self.assertEqual(self.registry.devices[LATE[1]].trust, TRUSTED)

    def test_a_warning_comes_also_when_the_questions_fail(self):
        self.scan(FOUND)
        self.scan(LATER, answer=False)
        self.worker.results.append(("facts", None, OSError("gone")))
        self.tick()
        self.assertEqual(self.get_notice()[:2], ["New device on your network", "(no name)"])
        self.assertIn("could not find out", self.registry.history[-1].text)

    def test_a_device_that_you_do_not_trust_says_so(self):
        self.scan(FOUND)
        self.scan(LATER)
        self.app.notice.buttons["Don't trust"].invoke()
        self.assertEqual(self.registry.devices[LATE[1]].trust, UNTRUSTED)
        # Away for a while, and back.
        self.registry.seen[LATE[1]] -= AWAY
        self.registry.online.discard(LATE[1])
        self.scan(LATER)
        self.assertEqual(self.get_notice()[0], "A device that you do not trust is on your network")
        self.app.notice.buttons["Show"].invoke()
        self.assertIsNone(self.app.notice)
        self.assertEqual(self.app.table.selection(), (LATE[1],))

    def test_one_window_for_many_devices(self):
        self.scan(FOUND)
        many = {f"00:00:5e:00:53:{number:02x}": [f"192.168.1.{100 + number}"] for number in range(8)}
        self.scan({**LATER, **many})
        texts = self.get_notice()
        self.assertEqual(texts[0], "9 devices on your network that you do not trust")
        self.assertEqual((len(texts), texts[-1]), (8, "and 3 more"))
        # A decision in the table takes the device out of the window.
        self.app.choose(list(many))
        self.app.set_trust(TRUSTED)
        self.assertEqual(self.get_notice()[:2], ["New device on your network", "Galaxy-S24"])
        self.app.choose([LATE[1]])
        self.app.forget_chosen()
        self.app.show_notice()
        self.assertIsNone(self.app.notice)

    def test_another_router(self):
        self.scan(FOUND)
        router = DEVICES[0][1]
        found = {mac: ips for mac, ips in FOUND.items() if mac != router}
        self.scan({**found, "00:00:5e:00:53:01": ["192.168.1.1"]})
        labels = [child.cget("text") for child in self.app.router_notice.winfo_children()[0].winfo_children() if isinstance(child, tk.Label)]
        self.assertEqual(labels[0], "Your router has another MAC address")
        self.assertIn(f"192.168.1.1 was {router} before, and now it is 00:00:5e:00:53:01.", labels[1])
        self.app.router_notice.buttons["Close"].invoke()
        self.assertIsNone(self.app.router_notice)
        self.assertEqual(self.registry.routers, [router])

    def test_another_router_that_is_yours(self):
        # With a folder, as only then the list is kept.
        self.registry.folder = self.folder
        self.scan(FOUND)
        found = {mac: ips for mac, ips in FOUND.items() if mac != ROUTER}
        self.scan({**found, "00:00:5e:00:53:01": ["192.168.1.1"]})
        self.app.router_notice.buttons["It's mine"].invoke()
        self.assertIsNone(self.app.router_notice)
        self.assertEqual(Registry(self.folder, DemoMakers()).routers, [ROUTER, "00:00:5e:00:53:01"])

    def test_a_device_that_poses_as_the_router(self):
        self.scan(FOUND)
        router = DEVICES[0][1]
        self.registry.devices[CAMERA].last += 1
        found = {mac: ips for mac, ips in FOUND.items() if mac != router}
        self.scan({**found, CAMERA: ["192.168.1.1", "192.168.1.52"]})
        labels = [child.cget("text") for child in self.app.router_notice.winfo_children()[0].winfo_children() if isinstance(child, tk.Label)]
        self.assertIn("which was IP camera until now", labels[1])

    def test_two_windows_do_not_hide_each_other(self):
        self.scan(FOUND)
        self.scan(LATER)
        self.open_wifi(look_wifi_demo(False), look_wifi_demo(True))
        first, second = self.app.notice, self.app.wifi_notice
        self.assertLess(second.top + second.winfo_reqheight(), first.top)
        # The first has its place again, also when it is made anew.
        self.app.show_notice()
        self.assertLessEqual(self.app.notice.top, second.top)

    def test_the_icon_says_who_is_there(self):
        self.scan(FOUND)
        self.assertEqual(self.tray.state, (f"{TITLE}: 11 online, 1 new", True))
        self.registry.set_trust(list(FOUND), TRUSTED)
        self.app.refresh()
        self.assertEqual(self.tray.state, (f"{TITLE}: 11 online", False))
        self.assertEqual(self.app.root.title(), TITLE)

    ############################################################################
    # The table

    def test_filters_and_counts(self):
        self.scan(FOUND)
        for name, count in (("all", 11), (NEW, 1), (UNTRUSTED, 1), (TRUSTED, 9), ("online", 11)):
            self.app.filter_buttons[name].invoke()
            with self.subTest(name):
                self.assertEqual(len(self.get_rows()), count)
                self.assertTrue(self.get_text(self.app.filter_buttons[name]).endswith(f" {count}"))

    def test_new_devices_are_red_until_you_trust_them(self):
        self.scan(FOUND)

        def get_color(table, row):
            tag = table.item(row, "tags")
            return table.tag_configure(tag[0], "foreground") if tag and tag[0] else ""

        red = app_module.THEMES[self.app.theme]["bad"]
        for trust, color in ((NEW, red), (UNTRUSTED, red), (TRUSTED, "")):
            self.registry.set_trust([NEW_ONE], trust)
            self.app.choose_filter("history")
            with self.subTest(trust):
                self.assertEqual(str(get_color(self.app.table, NEW_ONE)), color)
                line = next(row for row in self.app.history.get_children() if self.app.history.set(row, "what") == "new device")
                self.assertEqual(str(get_color(self.app.history, line)), color)
        # A chosen row keeps its color.
        self.assertEqual(self.app.style.map("Treeview", "foreground"), [])

    def test_long_texts_end_with_dots(self):
        self.scan(FOUND)
        whole = self.registry.describe(self.registry.devices[NEW_ONE])["maker"]
        for width, cut in ((400, False), (60, True)):
            self.app.table.column("maker", width=width)
            self.app.table.cut_again()
            self.tick()
            shown = self.app.table.set(NEW_ONE, "maker")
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

    def answer_wifi(self, result):
        """Gives the look for Wi-Fi networks that is at work its result, or an error. Returns what it was asked."""
        name, look, arguments = self.worker.jobs.pop()
        self.assertEqual((name, look), ("wifi", "look_wifi"))
        self.worker.results.append((name, None, result) if isinstance(result, Exception) else (name, result, None))
        self.tick()
        return arguments

    def open_wifi(self, *results):
        """Opens the Wi-Fi tab, and gives its looks these results. Returns what each was asked."""
        if not self.registry.online:
            self.scan(FOUND)
        self.app.choose_filter("wifi")
        self.tick()
        return [self.answer_wifi(result) for result in results]

    def test_wifi_networks_are_looked_for_while_the_tab_shows(self):
        self.scan(FOUND)
        self.assertNotIn("wifi", [name for name, _, _ in self.worker.jobs])
        # What the system knows comes first, and a fresh look follows at once. Then the next one waits for the interval.
        self.app.choose_filter("wifi")
        self.assertIn("Looking for the Wi-Fi networks", self.get_text(self.app.status))
        self.assertEqual(self.open_wifi(look_wifi_demo(False), look_wifi_demo(True)), [(False, "all"), (True, "all")])
        self.assertEqual(self.worker.jobs, [])
        self.assertAlmostEqual(self.app.wifi.next_look - time.monotonic(), 60, delta=2)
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
        self.app.wifi.look_now()
        self.tick()
        self.assertEqual(self.worker.jobs, [])
        self.assertIn("devices online", self.get_text(self.app.status))

    def test_imitations_are_looked_for_all_the_time(self):
        self.open_wifi(look_wifi_demo(False), look_wifi_demo(True))
        self.app.choose_filter("all")
        tab = self.app.wifi
        for last, connection, home, on, jobs in (
                (WATCH - 60, CONNECTION, True, True, []), (WATCH, None, True, True, []), (WATCH, CONNECTION, False, True, []),
                (WATCH, CONNECTION, True, False, []), (WATCH, CONNECTION, True, True, ["wifi"])):
            tab.last_end = time.monotonic() - last
            self.app.connection, self.app.home, self.registry.settings["wifi"] = connection, home, on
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
        for self.app.connection, self.app.home, self.registry.settings["wifi"] in (
                (None, True, True), (CONNECTION, False, True), (CONNECTION, True, False), (CONNECTION, True, True)):
            self.assertEqual(self.registry.wifi, {})
            self.app.wifi.look_now()
            self.open_wifi(look_wifi_demo(True))
        self.assertEqual(list(self.registry.wifi), ["Anna Home"])

    def test_what_the_system_knew_before_does_not_count(self):
        """An access point of yours can be missing there, and would seem to be new at the next look."""
        router, found = ACCESS_POINTS[0][1], look_wifi_demo(True)
        repeater = router._replace(mac="9c:c9:eb:00:00:01")
        self.open_wifi(found._replace(points={router.mac: router}))
        self.assertEqual(self.registry.wifi, {})
        self.open_wifi(found._replace(points={router.mac: router, repeater.mac: repeater}))
        self.assertIsNone(self.app.wifi_notice)
        self.assertEqual(self.registry.wifi, {"Anna Home": {router.mac: SEEN, repeater.mac: SEEN}})

    def get_wifi_notice(self):
        """Returns the texts in the warning about access points, or None without one."""
        if not self.app.wifi_notice:
            return None
        return [child.cget("text") for child in self.app.wifi_notice.winfo_children()[0].winfo_children() if isinstance(child, tk.Label)]

    def test_an_imitation_of_your_wifi(self):
        self.open_wifi(look_wifi_demo(False), look_wifi_demo(True))
        texts = self.get_wifi_notice()
        self.assertEqual(texts[:3], ["Is this access point yours?", "Anna Home",
                                     f"{IMITATION}, Espressif Inc., no password, signal 71%"])
        self.assertEqual({mac: state for mac, state in self.registry.wifi["Anna Home"].items()},
                         {ACCESS_POINTS[0][1].mac: SEEN, ACCESS_POINTS[1][1].mac: SEEN, IMITATION: STRANGE})
        self.app.choose_filter("all")
        self.app.query.set("camera")
        self.app.wifi_notice.buttons["Show"].invoke()
        self.assertEqual((self.app.wifi_notice, self.app.filter, self.app.wifi.get_chosen().mac), (None, "wifi", IMITATION))
        # It is told once, but stays red. The answer is in the card too.
        self.app.wifi.look_now()
        self.open_wifi(look_wifi_demo(True))
        self.assertIsNone(self.app.wifi_notice)
        self.assertEqual(self.app.wifi.table.item(IMITATION, "tags"), (UNTRUSTED,))
        self.assertTrue(self.app.wifi_mine.instate(["!disabled"]))
        self.app.wifi_mine.invoke()
        self.assertEqual((self.registry.wifi["Anna Home"][IMITATION], self.app.wifi.table.set(IMITATION, "state")), (MINE, "yours"))
        self.assertIn("is an access point of yours", self.registry.history[-1].text)
        self.assertTrue(self.app.wifi_mine.instate(["disabled"]))

    def test_new_access_points_with_the_name_of_your_wifi(self):
        self.open_wifi(look_wifi_demo(False), look_wifi_demo(True))
        self.app.wifi_notice.buttons["It's mine"].invoke()
        self.assertEqual((self.app.wifi_notice, self.registry.wifi["Anna Home"][IMITATION]), (None, MINE))
        point = ACCESS_POINTS[0][1]
        more = {mac: point._replace(mac=mac) for mac in (f"9c:c9:eb:00:00:0{number}" for number in range(8))}
        found = look_wifi_demo(True)
        self.app.wifi.look_now()
        self.open_wifi(found._replace(points={**found.points, **more}))
        texts = self.get_wifi_notice()
        self.assertEqual((texts[0], len(texts)), ("Are these access points yours?", 2 + 2 * 6))
        self.app.wifi.choose("9c:c9:eb:00:00:01")
        self.assertIn("press It's mine", self.app.texts[1].get("1.0", "end"))
        # Closed without an answer, they stay strange.
        self.app.wifi_notice.destroy()
        self.app.warn_wifi()
        self.app.wifi_notice.buttons["They are mine"].invoke()
        self.assertEqual(set(self.registry.wifi["Anna Home"].values()), {SEEN, MINE})

    def test_what_can_be_yours(self):
        self.open_wifi(look_wifi_demo(False), look_wifi_demo(True))
        tab = self.app.wifi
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
        self.assertIn("If it is not a repeater", self.app.texts[1].get("1.0", "end"))
        tab.accept_chosen()
        self.assertNotIn("If it is not a repeater", self.app.texts[1].get("1.0", "end"))

    def test_the_interval_holds_for_wifi_too(self):
        self.open_wifi(NOTHING, look_wifi_demo(True))
        for seconds, text in ((600, "the next at"), (0, "Last look at")):
            self.app.interval.set(seconds)
            self.app.set_interval()
            self.assertIn(text, self.get_text(self.app.status))
        self.assertEqual(self.app.wifi.next_look, float("inf"))
        # A look that is due starts in a moment, so there is no time for the next one yet.
        self.app.every = 600
        self.app.wifi.look_now()
        self.app.show_state()
        self.assertTrue(self.get_text(self.app.status).endswith(", looking now"))
        self.app.wifi.last_end -= 11
        self.assertEqual(self.open_wifi(NOTHING), [(True, "all")])

    def test_the_choice_of_the_wifi_adapter(self):
        tab, menu = self.app.wifi, self.app.wifi.adapter_menu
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
        tab = self.app.wifi
        others = look_wifi_demo(True)._replace(adapters={"inside": ADAPTERS["inside"], "other": "Other"})
        self.assertEqual(self.open_wifi(others, others), [(False, "usb"), (True, "usb")])
        self.assertEqual((self.get_text(tab.adapter_button), tab.adapter.get()), ("All adapters", "all"))
        # It is still the chosen one when it is back.
        self.app.scan_button.invoke()
        self.tick()
        self.answer_wifi(look_wifi_demo(True, "usb"))
        self.assertEqual((self.get_text(tab.adapter_button), tab.adapter.get()), (ADAPTERS["usb"], "usb"))

    def test_the_table_of_wifi_networks(self):
        self.open_wifi(NOTHING, look_wifi_demo(True))
        table = self.app.wifi.table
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
        self.assertEqual(self.get_text(self.app.chosen_name), "No network chosen")
        self.assertTrue(self.app.wifi_copy.instate(["disabled"]))
        for mac, facts, note in (
            (ACCESS_POINTS[0][1].mac, ("Belongs to\tArcher AX55, 192.168.1.1", "Channel\t6 (2.4 GHz), shared with 1 other",
                                       "Devices on it\t4, and the channel is 31% busy"), "WPA3 is the best"),
            (IMITATION, ("Signal\t71%, -64 dBm", "Security\tno password"), "It can be an imitation"),
            (ACCESS_POINTS[5][1].mac, ("Channel\t100 (5 GHz), not shared",), "WPA3 is the best"),
        ):
            self.app.wifi.table.selection_set(mac)
            self.app.show_details()
            with self.subTest(mac):
                shown = [text.get("1.0", "end") for text in self.app.texts]
                for fact in facts:
                    self.assertIn(fact, shown[0])
                self.assertIn(note, shown[1])
        self.assertEqual(self.get_text(self.app.chosen_state), "WPA2 and WPA3, 42%")
        self.app.wifi_copy.invoke()
        self.assertIn("Manufacturer: AVM GmbH", copied[-1])
        self.app.wifi.copy_mac()
        self.assertEqual(copied[-1], ACCESS_POINTS[5][1].mac)
        self.app.copy_list()
        lines = copied[-1].splitlines()
        self.assertEqual((len(lines), lines[0].split("\t")[:3]), (1 + len(ACCESS_POINTS), ["Name", "Known", "Security"]))
        # A network that is gone is not chosen any more.
        self.app.scan_button.invoke()
        self.tick()
        self.answer_wifi(NOTHING)
        self.assertEqual(self.get_text(self.app.chosen_name), "No network chosen")
        self.assertEqual(self.get_text(self.app.wifi.message_text), "No Wi-Fi network is in reach.")

    def show_graph(self, width=1300, height=400):
        """Opens the graph of the Wi-Fi networks, as large as in a window that shows. Returns it."""
        if not self.app.wifi.points:
            self.open_wifi(NOTHING, look_wifi_demo(True))
        self.app.wifi.view_buttons["graph"].invoke()
        graph = self.app.wifi.graph
        # It takes in events once it has a window of its own, which Tk makes when the window shows or something asks for it.
        graph.winfo_id()
        self.app.root.update_idletasks()
        graph.event_generate("<Configure>", width=self.app.scale(width), height=self.app.scale(height))
        return graph

    def get_top(self, point):
        """Returns the place of the top of an arch in the graph."""
        arch = self.app.wifi.graph.arches[point.mac]
        return round((arch.left + arch.right) / 2), round(arch.top)

    def get_color(self, x, y):
        """Returns the color of a place in the picture of the graph."""
        picture = self.app.wifi.graph.picture
        return "#" + "".join(f"{plane[y * picture.width + x]:02x}" for plane in picture.planes)

    def get_graph_texts(self, tag="all"):
        """Returns the texts in the graph. One that has a rim is there several times."""
        graph = self.app.wifi.graph
        return [graph.itemcget(item, "text") for item in graph.find_withtag(tag) if graph.type(item) == "text"]

    def test_the_buttons_for_the_table_and_the_graph(self):
        tab = self.app.wifi
        self.assertEqual(tab.view_tools.winfo_manager(), "")
        self.show_graph()
        for name, shown in (("wifi", tab.graph), ("all", self.app.table), ("history", self.app.history), ("wifi", tab.graph)):
            self.app.choose_filter(name)
            places = (self.app.table, self.app.history, tab.table, tab.graph)
            with self.subTest(name):
                self.assertEqual([place for place in places if place.winfo_manager()], [shown])
                self.assertEqual([table for table, bar in self.app.bars.items() if bar.winfo_manager()], [shown] if shown in self.app.bars else [])
                self.assertEqual(tab.view_tools.winfo_manager(), "pack" if name == "wifi" else "")
        # What is chosen in one of them is chosen in the other too.
        tab.table.selection_set(IMITATION)
        tab.view_buttons["table"].invoke()
        self.assertEqual((tab.table.winfo_manager(), tab.graph.winfo_manager(), tab.get_chosen().mac), ("grid", "", IMITATION))

    def test_the_view_is_kept(self):
        self.app.wifi.view_buttons["graph"].invoke()
        registry = make_registry()
        for value, view in ((self.registry.settings["view"], "graph"), ("table", "table"), ("other", "table"), (None, "table")):
            registry.settings["view"] = value
            self.start(registry)
            with self.subTest(value):
                self.assertEqual((self.app.wifi.view, self.app.wifi.get_card()[1]), (view, f"Choose one in the {view}"))

    def test_the_arches_of_the_graph(self):
        graph, points = self.show_graph(), self.app.wifi.points
        self.assertEqual(set(graph.arches), set(points))
        for text in ("2.4 GHz", "8 access points", "5 GHz", "4 access points", "Known", "Risky", "Others", "(hidden)", "100%", "13"):
            self.assertIn(text, self.get_graph_texts())
        self.assertNotIn("6 GHz", self.get_graph_texts())
        # As high as the signal, and as wide as the channels.
        by_signal = sorted(points.values(), key=lambda point: -point.signal)
        self.assertEqual(sorted(by_signal, key=lambda point: self.get_top(point)[1]), by_signal)
        for band in ("2.4 GHz", "5 GHz"):
            units = [(graph.arches[point.mac].right - graph.arches[point.mac].left) / (point.span[1] - point.span[0])
                     for point in points.values() if get_band(point.frequency) == band]
            self.assertAlmostEqual(min(units), max(units), places=6)
        colors = app_module.THEMES[self.app.theme]
        tops = {mac: self.get_color(*self.get_top(point)) for mac, point in points.items()}
        self.assertEqual({points[mac].name for mac, color in tops.items() if color == colors["known"]}, {"Anna Home", "DIRECT-d0-HP M404 LaserJet"})
        self.assertEqual({points[mac].name for mac, color in tops.items() if color == colors["bad"]}, {"Anna Home", "Corner Cafe", "grandpa"})
        # The picture that Tk shows is the same one.
        self.assertEqual((graph.photo.width(), graph.photo.height()), graph.size)

    def test_a_click_in_the_graph(self):
        graph = self.show_graph()
        for point in self.app.wifi.points.values():
            x, y = self.get_top(point)
            graph.event_generate("<Button-1>", x=x, y=y)
            with self.subTest(point.mac):
                self.assertEqual(self.app.wifi.get_chosen(), point)
                self.assertIn(point.mac, self.app.texts[0].get("1.0", "end"))
        # Inside an arch too, but not beside them.
        graph.event_generate("<Button-1>", x=self.get_top(ACCESS_POINTS[5][1])[0], y=round(graph.bottom) - 5)
        self.assertEqual(self.app.wifi.get_chosen(), ACCESS_POINTS[5][1])
        graph.event_generate("<Button-1>", x=graph.size[0] - 30, y=round(graph.top) + 5)
        self.assertEqual((self.app.wifi.get_chosen(), self.get_text(self.app.chosen_state)), (None, "Choose one in the graph"))

    def test_the_name_under_the_mouse(self):
        graph = self.show_graph()
        self.assertEqual(graph.find_withtag("tip"), ())
        for number, text in ((2, "71%, channel 1, 20 MHz wide"), (5, "42%, channel 100, 160 MHz wide")):
            point = ACCESS_POINTS[number][1]
            x, y = self.get_top(point)
            graph.event_generate("<Motion>", x=x, y=y)
            self.assertEqual(self.get_graph_texts("tip")[:2], [point.name, text])
            left, top, right, bottom = graph.bbox(graph.find_withtag("tip")[-1])
            self.assertTrue(0 < left < right < graph.size[0] and 0 < top < bottom < graph.size[1])
        # A look that ends meanwhile draws it again.
        self.app.refresh()
        self.assertEqual(len(self.get_graph_texts("tip")), 3)
        graph.event_generate("<Leave>")
        self.assertEqual(graph.find_withtag("tip"), ())

    def test_the_search_in_the_graph(self):
        graph = self.show_graph()
        places = [graph.coords(item) for item in graph.find_all() if graph.type(item) == "text" and graph.itemcget(item, "text") == "124"]
        self.app.query.set("cafe")
        self.assertEqual({self.app.wifi.points[mac].name for mac in graph.arches}, {"Corner Cafe", "Corner Cafe staff"})
        self.assertIn("0 access points", self.get_graph_texts())
        # The channels stay where they are.
        self.assertEqual([graph.coords(item) for item in graph.find_all() if graph.type(item) == "text" and graph.itemcget(item, "text") == "124"], places)

    def test_the_sizes_and_bands_of_the_graph(self):
        graph, points = self.show_graph(), self.app.wifi.points
        wide = len(self.get_graph_texts())
        for width, height, shown in ((700, 200, True), (250, 400, False), (1300, 100, False)):
            self.show_graph(width, height)
            with self.subTest(width=width, height=height):
                self.assertEqual(bool(graph.arches), shown)
                self.assertLess(len(self.get_graph_texts()), wide)
        # Of 6 GHz it shows the part that all countries allow, and the rest when somebody is there.
        low, high = (ACCESS_POINTS[0][1]._replace(mac=f"02:00:00:00:00:0{number}", frequency=frequency, span=(frequency - 10, frequency + 10))
                     for number, frequency in enumerate((5975, 6855)))
        for point, channel in ((low, "85"), (high, "181")):
            points[point.mac] = point
            self.show_graph()
            self.assertIn("6 GHz", self.get_graph_texts())
            self.assertEqual(max(filter(str.isdigit, self.get_graph_texts()), key=int), "229" if point == high else "173")
            self.assertIn(channel, self.get_graph_texts())

    def test_the_graph_in_the_other_theme(self):
        graph = self.show_graph()
        for _ in range(2):
            self.app.switches["dark"].turn()
            self.assertEqual({graph.cget("bg"), self.get_color(0, 0)}, {app_module.THEMES[self.app.theme]["card"]})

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
            tab = self.app.wifi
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

    def test_each_tab_has_its_tools(self):
        self.scan(FOUND)
        self.app.choose([CAMERA])
        self.app.label.insert(0, "Garage")
        left = self.app.device_tools.master
        self.app.root.update_idletasks()
        size = left.winfo_reqwidth(), left.winfo_reqheight()
        for name, wifi in (("wifi", True), ("wifi", True), ("history", False), ("wifi", True), ("all", False)):
            self.app.choose_filter(name)
            self.app.root.update_idletasks()
            with self.subTest(name):
                self.assertEqual((bool(self.app.wifi_tools.winfo_manager()), bool(self.app.device_tools.winfo_manager())), (wifi, not wifi))
                least = self.app.card.columnconfigure(0)["minsize"], self.app.card.rowconfigure(0)["minsize"]
                self.assertEqual(least, (size[0] + self.app.scale(18), size[1]))
        # What was typed before the tab changed is not lost.
        self.assertEqual(self.registry.devices[CAMERA].label, "Garage")

    def test_new_devices_are_at_the_top(self):
        self.scan(FOUND)
        self.assertEqual(self.get_rows()[0], NEW_ONE)
        self.app.table.sort_by("ip")
        self.assertEqual(list(self.get_rows()), [mac for _, mac, *_ in DEVICES])
        self.app.table.sort_by("ip")
        self.assertEqual(list(self.get_rows()), [mac for _, mac, *_ in reversed(DEVICES)])

    def test_every_column_sorts(self):
        self.registry.devices[CAMERA].ips = []
        for column in COLUMNS:
            self.app.table.sort_by(column)
            self.assertEqual(len(self.get_rows()), 11)

    def test_the_pings(self):
        self.app.ping = ping_demo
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
        shown = {mac: self.app.table.set(mac, "ping") for mac in (ROUTER, PI, CAMERA, DEVICES[3][1], CONNECTION.mac)}
        self.assertEqual(shown, {ROUTER: "<1 ms", PI: "2 ms", CAMERA: "4 ms", DEVICES[3][1]: "", CONNECTION.mac: ""})
        self.app.choose([PI])
        self.assertIn("Ping\t2 ms\n", self.app.texts[0].get("1.0", "end"))
        # Those that do not answer are at the end, also when the slowest come first.
        for order in (1, -1):
            self.app.table.sort_by("ping")
            texts = [self.app.table.set(mac, "ping") for mac in self.get_rows()]
            numbers = [0 if text == "<1 ms" else int(text.split()[0]) for text in texts if text]
            with self.subTest(order):
                self.assertEqual(numbers, sorted(numbers, reverse=order < 0))
                self.assertEqual(texts[len(numbers):], [""] * 2)
        # The next pings take the place of these, and when they fail, these stay.
        self.worker.results.append(("pings", None, OSError("no adapter")))
        self.tick()
        self.assertEqual(self.app.table.set(PI, "ping"), "2 ms")
        self.worker.results.append(("pings", {"192.168.1.1": 1}, None))
        self.tick()
        self.assertEqual([self.app.table.set(mac, "ping") for mac in (ROUTER, PI)], ["1 ms", ""])

    def test_no_pings_on_the_network_of_somebody_else(self):
        self.app.ping = ping_demo
        others = {CONNECTION.mac: ["192.168.1.10"], "00:00:5e:00:53:01": ["192.168.1.1"], "00:00:5e:00:53:02": ["192.168.1.2"]}
        for found in (others, None):
            self.scan(found, answer=False)
            self.assertEqual(self.worker.jobs, [])

    def test_devices_with_nothing_in_a_column_come_last(self):
        without = {mac for mac in self.registry.devices if not self.registry.describe(self.registry.devices[mac])["model"]}
        self.assertTrue(without)
        for _ in range(2):
            self.app.table.sort_by("model")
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

    def test_the_history_shows_the_newest_first(self):
        self.app.filter_buttons["history"].invoke()
        rows = [self.app.history.item(row, "values") for row in self.app.history.get_children()]
        self.assertEqual([row[1] for row in rows], ["risky port opened", "new device", "started"])
        # What was worth a warning is red.
        self.assertEqual(self.app.history.item(self.app.history.get_children()[0], "tags"), (UNTRUSTED,))
        self.app.query.set("telnet")
        rows = self.app.history.get_children()
        self.assertEqual(len(rows), 1)
        # A click on a line shows its device.
        self.app.history.selection_set(rows)
        self.app.choose_from_history(None)
        self.assertEqual(self.get_text(self.app.chosen_name), "IP camera")

    ############################################################################
    # One device

    def test_what_is_known_about_a_device(self):
        self.scan(FOUND)
        self.answer_check("mappings", MAPPINGS)
        self.registry.devices[CAMERA].earlier = ["192.168.1.53"]
        self.app.choose([CAMERA])
        facts, notes = (text.get("1.0", "end") for text in self.app.texts)
        for text in ("192.168.1.52 (before: 192.168.1.53)", CAMERA, "Hikvision", "DS-2CD2043", "IP camera (UPnP)"):
            self.assertIn(text, facts)
        self.assertIn("Port 23, Telnet", notes)
        self.assertIn("not trusted", self.get_text(self.app.chosen_state))
        self.app.choose([DEVICES[6][1]])
        self.assertIn("the router sends TCP port 5001", self.app.texts[1].get("1.0", "end"))
        self.assertEqual(self.registry.mappings, MAPPINGS)
        self.app.choose([PI])
        self.assertIn("SSH key\tssh-ed25519 SHA256:", self.app.texts[0].get("1.0", "end"))

    def test_a_text_that_is_read_does_not_jump(self):
        self.scan(FOUND)
        self.app.choose([DEVICES[6][1]])
        notes = self.app.texts[1]
        notes.mark_set("insert", "3.0")
        self.app.filter_buttons["history"].invoke()
        rows = self.app.history.get_children()
        self.app.refresh()
        self.assertEqual(notes.index("insert"), "3.0")
        self.assertEqual(self.app.history.get_children(), rows)
        # Something that happened is in both at once.
        self.app.set_trust(UNTRUSTED)
        self.assertEqual(len(self.app.history.get_children()), len(rows) + 1)
        self.assertIn("To keep it out", notes.get("1.0", "end"))

    def test_a_name_belongs_to_the_device_for_which_it_was_typed(self):
        self.app.choose([CAMERA])
        self.app.label.insert(0, "Garage")
        # Another device is chosen before Enter.
        self.app.choose([NEW_ONE])
        self.assertEqual(self.app.label.get(), "")
        self.app.choose([CAMERA])
        self.assertEqual(self.app.label.get(), "Garage")
        self.assertEqual([self.registry.devices[mac].label for mac in (CAMERA, NEW_ONE)], ["Garage", ""])

    def test_without_a_choice_there_is_nothing_to_do(self):
        self.app.choose([])
        for name, button in self.app.buttons.items():
            self.assertTrue(button.instate(["disabled"]), name)
        self.assertEqual(self.get_text(self.app.chosen_name), "No device chosen")

    def test_trust_from_the_line_at_the_top(self):
        self.scan(FOUND)
        self.assertIn("1 device is new", self.get_text(self.app.banner_text))
        self.app.banner_button.invoke()
        self.assertEqual(self.app.table.selection(), (NEW_ONE,))
        self.scan(LATER)
        self.assertEqual(self.get_text(self.app.banner_button), "Trust all")
        self.app.banner_button.invoke()
        self.assertEqual(self.app.banner.winfo_manager(), "")
        self.assertIsNone(self.app.notice)
        # A device that is not trusted stays so.
        self.assertEqual(self.registry.devices[CAMERA].trust, UNTRUSTED)

    def test_copies(self):
        # The clipboard stays as it is.
        copied = []
        self.app.copy = copied.append
        self.app.choose([CAMERA, NEW_ONE])
        self.app.copy_details()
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

    ############################################################################
    # The settings

    def test_the_log_file(self):
        log = self.folder / "log.csv"
        self.scan(FOUND)
        for answer, on in (("", False), (str(log), True)):
            self.app.ask_log_file = lambda answer=answer: answer
            self.app.switches["log"].turn()
            with self.subTest(answer):
                self.assertEqual((self.app.switches["log"].value, bool(self.registry.settings.get("log"))), (on, on))
        self.assertEqual(self.get_text(self.app.log_text), str(log))
        self.scan(LATER)
        with open(log, encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual([row["event"] for row in rows], ["log started", *["online"] * 11, "new device"])
        self.app.switches["log"].turn()
        self.assertEqual(self.registry.settings["log"], "")

    def test_a_file_that_is_no_log_stays_as_it_is(self):
        other = self.folder / "data.csv"
        other.write_text("name,age\n", encoding="utf-8")
        self.app.ask_log_file = lambda: str(other)
        with mock.patch.object(app_module.messagebox, "showerror") as shown:
            self.app.switches["log"].turn()
        self.assertEqual(shown.call_count, 1)
        self.assertFalse(self.app.switches["log"].value)
        self.assertEqual(other.read_text(encoding="utf-8"), "name,age\n")

    def test_a_log_that_is_open_in_excel(self):
        self.registry.settings["log"] = str(self.folder)
        self.registry.record("started")
        self.app.refresh()
        self.assertIn("1 rows wait" if len(self.registry.unwritten) == 1 else "rows wait", self.get_text(self.app.log_text))

    def test_the_theme_is_kept(self):
        theme = self.app.theme
        self.app.switches["dark"].turn()
        self.assertNotEqual(self.app.theme, theme)
        self.assertEqual(self.registry.settings["theme"], self.app.theme)
        self.assertEqual(self.app.root.cget("bg"), app_module.THEMES[self.app.theme]["page"])

    ############################################################################
    # The window

    def test_a_low_window_leaves_room_for_the_table(self):
        event = tk.Event()
        event.widget = self.app.root
        for height, low in ((540, True), (541, True), (800, False), (540, True)):
            event.height = self.app.scale(height)
            self.app.fit_height(event)
            with self.subTest(height):
                self.assertEqual([widget.winfo_manager() for widget in (self.app.chosen_state, self.app.more_buttons)],
                                 ["", ""] if low else ["pack", "pack"])

    def test_the_columns_share_the_width(self):
        event = tk.Event()
        for width in (1000, 1300, 2400):
            event.width = self.app.scale(width)
            self.app.table.fit_columns(event)
            total = sum(self.app.table.column(name, "width") for name in COLUMNS)
            self.assertAlmostEqual(total, event.width, delta=self.app.scale(20))

    def test_the_icon_opens_looks_and_quits(self):
        self.scan(FOUND)
        self.tray.wishes = ["look"]
        self.app.tick()
        self.app.tick()
        self.assertTrue(self.app.scanning)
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

    def test_the_log_has_the_columns_that_the_readme_names(self):
        self.assertEqual(LOG, ("time", "event", "name", "ip", "mac", "manufacturer", "model", "type", "trust", "note"))


@unittest.skipUnless(can_open_window(), "no screen")
class TestSmoke(unittest.TestCase):
    def test_every_part_works_once(self):
        self.assertEqual(run_smoke_test(quiet=True), 0)


if __name__ == "__main__":
    unittest.main()
