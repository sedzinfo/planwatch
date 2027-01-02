"""Tests of the warnings, with the hidden window and made-up devices. Run them with
`python -m unittest planwatch.test_notices` in the top folder of the repository."""

import tkinter as tk

from planwatch.alarms import MINE, SEEN, STRANGE
from planwatch.demo import ACCESS_POINTS, DEVICES, IMITATION, LATE, TOUCHED, DemoMakers, look_wifi_demo
from planwatch.devices import AWAY, TRUSTED, UNTRUSTED, Registry
from planwatch.fakes import CAMERA, FOUND, LATER, NEW_ONE, PI, ROUTER, WindowTest


class TestNotices(WindowTest):
    def test_the_warning_waits_until_it_is_known_what_the_device_is(self):
        self.scan(FOUND)
        self.registry.set_trust([NEW_ONE, CAMERA], TRUSTED)
        self.scan(LATER, answer=False)
        self.assertIsNone(self.get_notice())
        self.identify()
        texts = self.get_notice()
        self.assertEqual(texts[:2], ["New device on your network", "Galaxy-S24"])
        self.assertIn("IP address: 192.168.1.63", texts)
        self.app.notices.notice.buttons["Trust"].invoke()
        self.assertIsNone(self.app.notices.notice)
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
        self.app.notices.notice.buttons["Don't trust"].invoke()
        self.assertEqual(self.registry.devices[LATE[1]].trust, UNTRUSTED)
        # Away for a while, and back.
        self.registry.seen[LATE[1]] -= AWAY
        self.registry.online.discard(LATE[1])
        self.scan(LATER)
        self.assertEqual(self.get_notice()[0], "A device that you do not trust is on your network")
        self.app.notices.notice.buttons["Show"].invoke()
        self.assertIsNone(self.app.notices.notice)
        self.assertEqual(self.app.device_tab.table.selection(), (LATE[1],))

    def test_one_window_for_many_devices(self):
        self.scan(FOUND)
        many = {f"00:00:5e:00:53:{number:02x}": [f"192.168.1.{100 + number}"] for number in range(8)}
        self.scan({**LATER, **many})
        texts = self.get_notice()
        self.assertEqual(texts[0], "9 devices on your network that you do not trust")
        self.assertEqual((len(texts), texts[-1]), (8, "and 3 more"))
        # A decision in the table takes the device out of the window.
        self.app.device_tab.choose(list(many))
        self.app.device_tab.set_trust(TRUSTED)
        self.assertEqual(self.get_notice()[:2], ["New device on your network", "Galaxy-S24"])
        self.app.device_tab.choose([LATE[1]])
        self.app.device_tab.forget_chosen()
        self.app.notices.show_notice()
        self.assertIsNone(self.app.notices.notice)

    def test_something_new_about_a_device_in_the_warning(self):
        self.scan(FOUND)
        self.trap.said = dict(TOUCHED)
        self.tick()
        self.registry.alarm(self.registry.devices[PI], "device changed", "changed: kali", "It says that it is kali now")
        self.tick()
        self.assertIn("It says that it is kali now.", self.get_notice()[4])
        self.app.notices.notice.buttons["Don't trust"].invoke()
        pi = self.registry.devices[PI]
        self.assertEqual((pi.trust, len(pi.alarms), self.app.notices.notice), (UNTRUSTED, 2, None))

    def test_a_warning_about_this_computer(self):
        self.scan(FOUND)
        self.trap.said = {"203.0.113.5": [5555]}
        self.tick()
        self.assertEqual(self.get_notice()[:2], ["A warning about this computer", "DESKTOP-ANNA"])
        self.assertEqual(list(self.app.notices.notice.buttons), ["Show", "Trust"])
        # A second device shares the window, with a few words about each.
        self.trap.said = {"192.168.1.52": [23]}
        self.tick()
        texts = self.get_notice()
        self.assertEqual(texts[0], "2 devices on your network to look at")
        self.assertEqual(texts[1:], ["192.168.1.10   DESKTOP-ANNA   \u26a0 reached from outside",
                                     "192.168.1.52   IP camera   \u26a0 touched a trap, Telnet"])

    def test_another_router(self):
        self.scan(FOUND)
        router = DEVICES[0][1]
        found = {mac: ips for mac, ips in FOUND.items() if mac != router}
        self.scan({**found, "00:00:5e:00:53:01": ["192.168.1.1"]})
        labels = [child.cget("text") for child in self.app.notices.router_notice.winfo_children()[0].winfo_children() if isinstance(child, tk.Label)]
        self.assertEqual(labels[0], "Your router has another MAC address")
        self.assertIn(f"192.168.1.1 was {router} before, and now it is 00:00:5e:00:53:01.", labels[1])
        self.app.notices.router_notice.buttons["Close"].invoke()
        self.assertIsNone(self.app.notices.router_notice)
        self.assertEqual(self.registry.routers, [router])

    def test_another_router_that_is_yours(self):
        # With a folder, as only then the list is kept.
        self.registry.folder = self.folder
        self.scan(FOUND)
        found = {mac: ips for mac, ips in FOUND.items() if mac != ROUTER}
        self.scan({**found, "00:00:5e:00:53:01": ["192.168.1.1"]})
        self.app.notices.router_notice.buttons["It's mine"].invoke()
        self.assertIsNone(self.app.notices.router_notice)
        self.assertEqual(Registry(self.folder, DemoMakers()).routers, [ROUTER, "00:00:5e:00:53:01"])

    def test_a_device_that_poses_as_the_router(self):
        self.scan(FOUND)
        router = DEVICES[0][1]
        self.registry.devices[CAMERA].last += 1
        found = {mac: ips for mac, ips in FOUND.items() if mac != router}
        self.scan({**found, CAMERA: ["192.168.1.1", "192.168.1.52"]})
        labels = [child.cget("text") for child in self.app.notices.router_notice.winfo_children()[0].winfo_children() if isinstance(child, tk.Label)]
        self.assertIn("which was IP camera until now", labels[1])

    def test_two_windows_do_not_hide_each_other(self):
        self.scan(FOUND)
        self.scan(LATER)
        self.open_wifi(look_wifi_demo(False), look_wifi_demo(True))
        first, second = self.app.notices.notice, self.app.notices.wifi_notice
        self.assertLess(second.top + second.winfo_reqheight(), first.top)
        # The first has its place again, also when it is made anew.
        self.app.notices.show_notice()
        self.assertLessEqual(self.app.notices.notice.top, second.top)

    def get_wifi_notice(self):
        """Returns the texts in the warning about access points, or None without one."""
        if not self.app.notices.wifi_notice:
            return None
        return [child.cget("text") for child in self.app.notices.wifi_notice.winfo_children()[0].winfo_children() if isinstance(child, tk.Label)]

    def test_an_imitation_of_your_wifi(self):
        self.open_wifi(look_wifi_demo(False), look_wifi_demo(True))
        texts = self.get_wifi_notice()
        self.assertEqual(texts[:3], ["Is this access point yours?", "Anna Home",
                                     f"{IMITATION}, Espressif Inc., no password, signal 71%"])
        self.assertEqual({mac: state for mac, state in self.registry.wifi["Anna Home"].items()},
                         {ACCESS_POINTS[0][1].mac: SEEN, ACCESS_POINTS[1][1].mac: SEEN, IMITATION: STRANGE})
        self.app.choose_filter("all")
        self.app.query.set("camera")
        self.app.notices.wifi_notice.buttons["Show"].invoke()
        self.assertEqual((self.app.notices.wifi_notice, self.app.filter, self.app.wifi_tab.get_chosen().mac), (None, "wifi", IMITATION))
        # It is told once, but stays red. The answer is in the card too.
        self.app.wifi_tab.look_now()
        self.open_wifi(look_wifi_demo(True))
        self.assertIsNone(self.app.notices.wifi_notice)
        self.assertEqual(self.app.wifi_tab.table.item(IMITATION, "tags"), (UNTRUSTED,))
        self.assertTrue(self.app.details.wifi_mine.instate(["!disabled"]))
        self.app.details.wifi_mine.invoke()
        self.assertEqual((self.registry.wifi["Anna Home"][IMITATION], self.app.wifi_tab.table.set(IMITATION, "state")), (MINE, "yours"))
        self.assertIn("is an access point of yours", self.registry.history[-1].text)
        self.assertTrue(self.app.details.wifi_mine.instate(["disabled"]))

    def test_new_access_points_with_the_name_of_your_wifi(self):
        self.open_wifi(look_wifi_demo(False), look_wifi_demo(True))
        self.app.notices.wifi_notice.buttons["It's mine"].invoke()
        self.assertEqual((self.app.notices.wifi_notice, self.registry.wifi["Anna Home"][IMITATION]), (None, MINE))
        point = ACCESS_POINTS[0][1]
        more = {mac: point._replace(mac=mac) for mac in (f"9c:c9:eb:00:00:0{number}" for number in range(8))}
        found = look_wifi_demo(True)
        self.app.wifi_tab.look_now()
        self.open_wifi(found._replace(points={**found.points, **more}))
        texts = self.get_wifi_notice()
        self.assertEqual((texts[0], len(texts)), ("Are these access points yours?", 2 + 2 * 6))
        self.app.wifi_tab.choose("9c:c9:eb:00:00:01")
        self.assertIn("press It's mine", self.app.details.texts[1].get("1.0", "end"))
        # Closed without an answer, they stay strange.
        self.app.notices.wifi_notice.destroy()
        self.app.notices.warn_wifi()
        self.app.notices.wifi_notice.buttons["They are mine"].invoke()
        self.assertEqual(set(self.registry.wifi["Anna Home"].values()), {SEEN, MINE})
