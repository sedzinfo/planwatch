"""Tests of the list of devices, the history and the log file, with made-up scans. Run them with
`python -m unittest planwatch.test_devices` in the top folder of the repository."""

import csv
import ipaddress
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from planwatch import devices
from planwatch.devices import AWAY, GONE, LEARN, LOG, NEW, TRUSTED, UNTRUSTED, Device, Registry, is_log, quote_cell
from planwatch.network import Connection

OWN, WIFI = "04:7c:16:00:00:0c", "00:11:6b:00:00:02"
ROUTER, TV, PHONE, CAMERA = "3c:84:6a:00:00:01", "54:60:09:00:00:14", "d6:1f:92:00:00:0f", "44:19:b6:00:00:34"
HOME = Connection(ipaddress.ip_network("192.168.1.0/24"), "192.168.1.11", OWN, "192.168.1.1", (WIFI, OWN))
# 2027-01-01, as the seconds of time.time().
START = 1798800000.0
MINUTE = 60


def make_facts(**values):
    """Returns what identify() finds out about a device that answers nothing but these values."""
    return {"names": {}, "make": "", "model": "", "system": "", "services": [], "types": [], "ports": None, "silent": False,
            "outside": False, "page": "", **values}


class FakeMakers:
    def find(self, mac):
        return {ROUTER: "TP-Link Systems Inc", CAMERA: "Hangzhou Hikvision Digital Technology Co.,Ltd."}.get(mac, "")


class TestRegistry(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.folder = Path(place.name) / "planwatch"
        self.registry = Registry(self.folder, FakeMakers())
        self.now = START

    def see(self, *macs, after=MINUTE, connection=HOME, **places):
        """Takes in a scan that finds this computer, the router and these devices, so many seconds after the last one."""
        self.now += after
        found = {OWN: [connection.ip], places.pop("router", ROUTER): [connection.gateway]}
        found.update({mac: [f"192.168.1.{int(mac[-2:], 16)}"] for mac in macs})
        return self.registry.see(connection, found, self.now, self.now)

    def learn(self, *macs, trust=True):
        """Takes in the first scans, after which a new device is worth a warning."""
        self.assertEqual(self.see(*macs).warn, [])
        self.assertEqual(self.see(*macs, after=LEARN).warn, [])
        if trust:
            self.registry.set_trust([ROUTER, *macs], TRUSTED)

    def get_events(self):
        return [event.what for event in self.registry.history]

    ############################################################################
    # New devices

    def test_the_devices_of_the_first_scans_are_new_without_a_warning(self):
        self.learn(TV, trust=False)
        trust = {mac: device.trust for mac, device in self.registry.devices.items()}
        self.assertEqual(trust, {OWN: TRUSTED, ROUTER: NEW, TV: NEW})
        self.assertEqual(self.get_events(), ["new device"] * 3)

    def test_a_device_that_joins_later_gets_one_warning(self):
        self.learn(TV)
        self.assertEqual(self.see(TV, PHONE).warn, [PHONE])
        self.assertEqual(self.see(TV, PHONE).warn, [])
        self.assertEqual(self.registry.devices[PHONE].first, self.now - MINUTE)

    def test_the_other_network_cards_of_this_computer_are_trusted(self):
        self.learn(TV)
        self.assertEqual(self.see(TV, WIFI).warn, [])
        device = self.registry.devices[WIFI]
        self.assertEqual((device.trust, self.registry.get_kind(device)), (TRUSTED, "This computer"))
        # The user can still say that one is not.
        self.registry.set_trust([WIFI], UNTRUSTED)
        self.see(TV, WIFI)
        self.assertEqual(device.trust, UNTRUSTED)

    def test_the_kinds_of_the_router_and_of_this_computer(self):
        self.learn(CAMERA)
        kinds = {mac: self.registry.get_kind(device) for mac, device in self.registry.devices.items()}
        self.assertEqual(kinds, {OWN: "This computer", ROUTER: "Router", CAMERA: "Camera"})

    ############################################################################
    # Devices that leave and come back

    def test_a_device_that_misses_a_scan_is_still_there(self):
        self.learn(TV)
        self.see()
        self.assertIn(TV, self.registry.online)
        self.see(after=GONE)
        self.assertNotIn(TV, self.registry.online)
        self.see(TV)
        self.assertEqual([event.what for event in self.registry.history if TV in event.text][-2:], ["offline", "online"])
        self.assertIn("after 5 min", self.registry.history[-1].text)

    def test_only_a_device_that_is_not_trusted_warns_again_after_a_while(self):
        self.learn(TV)
        self.see(TV, PHONE, CAMERA)
        self.registry.set_trust([PHONE], UNTRUSTED)
        for pause, warned in ((GONE, []), (AWAY, [PHONE, CAMERA])):
            # Seen by the scans in between, as the router still answers.
            self.see(after=pause)
            with self.subTest(pause):
                self.assertEqual(self.see(TV, PHONE, CAMERA).warn, warned)

    def test_with_an_hour_between_scans_nothing_comes_back_that_was_there(self):
        self.learn(TV)
        self.assertEqual(self.see(TV, PHONE, after=3600).warn, [PHONE])
        count = len(self.registry.history)
        for _ in range(5):
            self.assertEqual(self.see(TV, PHONE, after=3600).warn, [])
        self.assertEqual(len(self.registry.history), count)
        # Gone at the first scan that does not find it, and back at the next.
        self.assertEqual(self.see(TV, after=3600).warn, [])
        self.assertNotIn(PHONE, self.registry.online)
        self.assertEqual(self.see(TV, PHONE, after=3600).warn, [PHONE])

    def test_a_clock_that_was_wrong_makes_no_device_come_back(self):
        self.learn(TV, trust=False)
        found = {OWN: ["192.168.1.11"], ROUTER: ["192.168.1.1"], TV: ["192.168.1.20"]}
        # The time of day jumps by a year, and the other clock goes on.
        self.assertEqual(self.registry.see(HOME, found, self.now + 365 * 86400, self.now + MINUTE).warn, [])

    def test_earlier_addresses_are_kept(self):
        self.learn(TV)
        for number in (30, 31, 20):
            self.now += MINUTE
            self.registry.see(HOME, {OWN: ["192.168.1.11"], ROUTER: ["192.168.1.1"], TV: [f"192.168.1.{number}"]}, self.now, self.now)
        device = self.registry.devices[TV]
        self.assertEqual((device.ips, device.earlier), (["192.168.1.20"], ["192.168.1.31", "192.168.1.30"]))

    def test_the_second_network_card_of_a_device_that_you_trust(self):
        self.learn(TV)
        self.registry.add_facts(TV, make_facts(names={"mDNS": "Living Room TV"}))
        self.now += MINUTE
        self.registry.see(HOME, {OWN: ["192.168.1.11"], ROUTER: ["192.168.1.1"], PHONE: ["192.168.1.20"]}, self.now, self.now)
        notes = [text for _, _, text in self.registry.get_notes(self.registry.devices[PHONE])]
        self.assertTrue(any(text.startswith("Living Room TV, which you trust, had this IP address") for text in notes))

    ############################################################################
    # Other networks and other routers

    def test_the_network_of_somebody_else_is_not_watched(self):
        self.learn(TV, CAMERA)
        sighting = self.see(PHONE, "00:00:5e:00:53:31", router="00:00:5e:00:53:01")
        self.assertEqual((sighting.home, sighting.warn), (False, []))
        self.assertNotIn(PHONE, self.registry.devices)
        # Until the user wants it.
        found = {OWN: ["192.168.1.11"], "00:00:5e:00:53:01": ["192.168.1.1"]}
        self.registry.accept_router(HOME, found)
        self.assertTrue(self.see(PHONE, router="00:00:5e:00:53:01").home)
        self.assertIn(PHONE, self.registry.devices)

    def test_another_router_among_your_devices_is_a_warning(self):
        self.learn(TV, CAMERA)
        other = "00:00:5e:00:53:01"
        sighting = self.see(TV, CAMERA, router=other)
        self.assertEqual((sighting.home, sighting.router, sighting.warn), (True, (ROUTER, other), [other]))
        self.assertIn("router changed", self.get_events())
        # Only once, and not when the old one is back.
        self.assertEqual(self.see(TV, CAMERA, router=other).router, ())
        self.assertEqual(self.see(TV, CAMERA).router, ())

    def test_a_router_that_does_not_answer_is_no_other_router(self):
        self.learn(TV)
        self.now += MINUTE
        sighting = self.registry.see(HOME, {OWN: ["192.168.1.11"], TV: ["192.168.1.20"]}, self.now, self.now)
        self.assertEqual((sighting.home, sighting.router), (True, ()))

    def test_a_short_break_of_the_network_is_no_event(self):
        self.learn(TV)
        self.registry.lose_network(self.now + MINUTE, self.now + MINUTE)
        self.assertIn(TV, self.registry.online)
        self.registry.lose_network(self.now + GONE, self.now + GONE)
        self.registry.lose_network(self.now + GONE, self.now + GONE)
        self.assertEqual(self.get_events().count("no network"), 1)
        self.assertEqual(self.registry.online, set())

    ############################################################################
    # What is known about a device

    def test_a_port_that_opens_later_is_an_event(self):
        self.learn(CAMERA)
        self.registry.add_facts(CAMERA, make_facts(ports={"80": ""}), self.now)
        self.assertNotIn("port opened", self.get_events())
        self.registry.add_facts(CAMERA, make_facts(ports={"80": "", "23": "login:"}), self.now)
        self.registry.add_facts(CAMERA, make_facts(ports={"80": ""}), self.now)
        self.registry.add_facts(CAMERA, make_facts(ports={"80": "", "23": ""}), self.now)
        self.assertEqual(self.get_events().count("port opened"), 1)
        self.assertIn("Port 23, Telnet", self.registry.history[-1].text)
        self.registry.add_facts("00:00:5e:00:53:99", make_facts())

    def test_the_ports_of_a_device_that_was_asleep_are_no_event(self):
        self.learn(TV)
        # It answers at no port at the first check, and at two the next time.
        self.registry.add_facts(TV, make_facts(ports={}, silent=True), self.now)
        self.assertIn("firewall", self.registry.get_notes(self.registry.devices[TV])[-1][2])
        self.registry.add_facts(TV, make_facts(ports={"22": "", "5900": ""}), self.now)
        self.assertNotIn("port opened", self.get_events())
        # Asleep again: what was open is still known. Then another port opens.
        self.registry.add_facts(TV, make_facts(ports={}, silent=True), self.now + 5)
        device = self.registry.devices[TV]
        self.assertEqual((sorted(device.facts["ports"]), device.checked), (["22", "5900"], self.now))
        self.registry.add_facts(TV, make_facts(ports={"22": "", "5900": "", "23": ""}), self.now)
        self.assertEqual(self.get_events().count("port opened"), 1)

    def test_a_device_that_sleeps_keeps_what_is_known(self):
        device = Device(TV)
        device.add_facts(make_facts(names={"mDNS": "TV"}, model="X1", ports={"80": ""}, services=["_hue._tcp"]), 5)
        device.add_facts(make_facts(names={"DNS": "tv.lan"}), 9)
        self.assertEqual(device.facts["names"], {"mDNS": "TV", "DNS": "tv.lan"})
        self.assertEqual((device.facts["model"], device.facts["ports"], device.facts["services"], device.checked),
                         ("X1", {"80": ""}, ["_hue._tcp"], 5))
        device.add_facts(make_facts(ports={}), 12)
        self.assertEqual((device.facts["ports"], device.checked), ({}, 12))

    def test_what_comes_in_another_way(self):
        """What a device says when it joins, and the model in the announcement of an access point, are only a part of the facts."""
        known = make_facts(names={"mDNS": "TV"}, make="Acme", model="X1", ports={"80": ""}, outside=True, page="Setup")
        device = Device(TV, facts=dict(known), checked=5)
        device.add_facts({"names": {"DHCP": "tv"}, "system": "Android 14"}, 9)
        self.assertEqual(device.facts, {**known, "names": {"mDNS": "TV", "DHCP": "tv"}, "system": "Android 14"})
        self.assertEqual(device.checked, 5)
        # Of a device that nobody asked yet.
        device = self.registry.devices[PHONE] = Device(PHONE)
        self.registry.add_facts(PHONE, {"make": "Netgear", "model": "R7000"})
        self.assertEqual((self.registry.describe(device)["name"], device.facts["ports"]), ("Netgear R7000", None))

    def test_the_system_of_a_device(self):
        device = self.registry.devices[PHONE] = Device(PHONE)
        for said, system in (("Android", "Android"), ("Android 14", "Android 14"), ("Android", "Android 14"), ("", "Android 14"), ("Android 15", "Android 15")):
            device.add_facts(make_facts(system=said), 9)
            self.assertEqual(device.facts["system"], system)
        # It shows until there is something better.
        self.assertEqual([self.registry.describe(device)[name] for name in ("name", "model", "kind")], ["Android 15", "Android 15", "Phone or tablet"])
        device.add_facts(make_facts(names={"DHCP": "Galaxy-S24"}, make="Samsung", model="SM-S921B"), 9)
        self.assertEqual([self.registry.describe(device)[name] for name in ("name", "model")], ["Galaxy-S24", "Samsung SM-S921B"])

    def test_names(self):
        self.learn(TV)
        device = self.registry.devices[TV]
        self.assertEqual(self.registry.describe(device)["name"], "(no name)")
        self.registry.add_facts(TV, make_facts(make="Google", model="Chromecast"))
        self.assertEqual(self.registry.describe(device)["name"], "Google Chromecast")
        self.registry.add_facts(TV, make_facts(names={"DNS": "tv.lan", "UPnP": "Living Room"}))
        self.assertEqual(self.registry.describe(device)["name"], "Living Room")
        self.registry.set_label(TV, "  My TV ")
        self.assertEqual(self.registry.describe(device)["name"], "My TV")
        self.registry.set_label(TV, "")
        self.assertEqual(self.registry.describe(device)["name"], "Living Room")

    def test_the_make_is_not_said_twice(self):
        device = Device(TV, facts=make_facts(make="Archer", model="Archer AX55"))
        self.assertEqual(self.registry.get_model(device), "Archer AX55")

    ############################################################################
    # The files

    def test_everything_is_there_after_a_restart(self):
        self.learn(TV, CAMERA)
        self.registry.set_trust([CAMERA], UNTRUSTED)
        self.registry.set_label(TV, "Τηλεόραση")
        for mac in self.registry.devices:
            self.registry.add_facts(mac, make_facts(names={"mDNS": "TV"}, ports={"80": "x"}), self.now)
        self.registry.settings.update(theme="light", every=300, ports=False, adapter="usb")
        self.assertTrue(self.registry.save())
        again = Registry(self.folder, FakeMakers())
        self.assertEqual(again.devices, self.registry.devices)
        self.assertEqual((again.settings, again.routers, again.created, again.history),
                         (self.registry.settings, [ROUTER], self.registry.created, self.registry.history))
        # A device that you know is not new after the start, and its return is no line in the history.
        count = len(again.history)
        found = {OWN: ["192.168.1.11"], ROUTER: ["192.168.1.1"], TV: ["192.168.1.20"], CAMERA: ["192.168.1.52"]}
        self.assertEqual(again.see(HOME, found, self.now + MINUTE, 5).warn, [])
        self.assertEqual(len(again.history), count)
        # The camera that is not trusted was away for a day.
        again = Registry(self.folder, FakeMakers())
        self.assertEqual(again.see(HOME, found, self.now + 86400, 5).warn, [CAMERA])

    def test_a_damaged_list_is_kept_under_another_name(self):
        self.folder.mkdir()
        for text in ("{", "[1, 2]", "[" * 100000, "\udcff"):
            file = self.folder / "devices.json"
            file.write_bytes(text.encode("utf-8", "surrogateescape"))
            with self.subTest(text[:9]):
                self.assertEqual(Registry(self.folder, FakeMakers()).devices, {})
                self.assertFalse(file.exists())
                self.assertTrue(list(self.folder.glob("devices-damaged-*.json")))

    def test_what_has_the_wrong_type_is_left_out(self):
        self.folder.mkdir()
        self.learn(TV)
        self.registry.save()
        file = self.folder / "devices.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        luck = [None, 5, "x", [], {}, [1, {}], {"a": 1}, {"names": 3, "ports": {"x": "", "80": 1, "22": ""}}, True]
        for key in data["devices"][TV]:
            for value in luck:
                with self.subTest(key=key, value=value):
                    file.write_text(json.dumps({**data, "devices": {TV: {**data["devices"][TV], key: value}, "no MAC": {}, OWN: 7}}),
                                    encoding="utf-8")
                    registry = Registry(self.folder, FakeMakers())
                    self.assertEqual(list(registry.devices), [TV])
                    registry.describe(registry.devices[TV])
                    registry.get_notes(registry.devices[TV])
                    registry.see(HOME, {OWN: ["192.168.1.11"], TV: ["192.168.1.20"]}, self.now, self.now)
        for key in ("settings", "routers", "created", "devices"):
            for value in luck:
                with self.subTest(key=key, value=value):
                    file.write_text(json.dumps({**data, key: value}), encoding="utf-8")
                    Registry(self.folder, FakeMakers()).see(HOME, {OWN: ["192.168.1.11"]}, self.now, self.now)

    def test_what_an_older_version_took_for_a_name(self):
        self.learn(PHONE)
        self.registry.add_facts(PHONE, make_facts(names={"host": "Android_TQ4B7ZKM", "DNS": "Annas-S24"}))
        self.registry.save()
        self.assertEqual(Registry(self.folder, FakeMakers()).devices[PHONE].facts["names"], {"DNS": "Annas-S24"})

    def test_a_list_that_cannot_be_written_is_no_crash(self):
        self.folder.parent.joinpath("planwatch").write_text("a file, not a folder", encoding="utf-8")
        self.learn(TV)
        self.assertFalse(self.registry.save())

    def test_the_devices_that_lan_watch_trusts(self):
        other = self.folder.parent / "lan_watch"
        other.mkdir()
        other.joinpath("trusted.txt").write_text(f"# trusted\n{ROUTER}  router\n{TV.upper().replace(':', '-')}  # TV\n#{PHONE}\nx\n", encoding="utf-8")
        registry = Registry(self.folder, FakeMakers())
        self.assertEqual({mac: device.trust for mac, device in registry.devices.items()}, {ROUTER: TRUSTED, TV: TRUSTED})
        self.assertEqual(registry.describe(registry.devices[TV])["last"], "never")
        # Only at the first start: what is forgotten here stays so.
        registry.forget([TV])
        self.assertEqual(list(Registry(self.folder, FakeMakers()).devices), [ROUTER])

    def test_the_history_does_not_grow_without_end(self):
        with mock.patch.object(devices, "LARGEST_HISTORY", 2000):
            for number in range(100):
                self.registry.record("started", note=str(number), now=START + number)
        size = (self.folder / "history.txt").stat().st_size
        self.assertLess(size, 2200)
        again = Registry(self.folder, FakeMakers())
        self.assertEqual(again.history[-1].text, "99")
        self.assertEqual(again.history, self.registry.history)

    def test_forgotten_devices_are_new_again(self):
        self.learn(TV)
        self.registry.forget([TV, "00:00:5e:00:53:99"])
        self.assertNotIn(TV, self.registry.devices)
        self.assertEqual(self.see(TV).warn, [TV])

    ############################################################################
    # The log file

    def read_log(self, path):
        with open(path, encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))

    def test_the_log_file_has_a_row_for_each_event(self):
        path = self.folder.parent / "log.csv"
        self.learn(TV)
        self.registry.set_label(TV, "Τηλεόραση, μεγάλη")
        self.registry.set_log(path)
        self.see(TV, PHONE)
        self.registry.set_trust([PHONE], UNTRUSTED)
        rows = self.read_log(path)
        self.assertEqual(path.read_bytes()[:3], b"\xef\xbb\xbf")
        self.assertEqual(path.read_text(encoding="utf-8-sig").splitlines()[0], ",".join(LOG))
        self.assertEqual([row["event"] for row in rows], ["log started", "online", "online", "online", "new device", "not trusted"])
        self.assertIn("Τηλεόραση, μεγάλη", [row["name"] for row in rows])
        self.assertEqual({key: rows[-1][key] for key in ("ip", "mac", "manufacturer", "trust")},
                         {"ip": "192.168.1.15", "mac": PHONE, "manufacturer": "private address", "trust": "Not trusted"})
        self.registry.set_log("")
        self.see(TV, "00:00:5e:00:53:33")
        self.assertEqual(self.read_log(path)[-1]["event"], "log ended")
        # A file that is there goes on, with its heading only once.
        self.registry.set_log(path)
        self.assertEqual(path.read_text(encoding="utf-8").count("manufacturer,"), 1)

    def test_rows_wait_while_another_program_holds_the_log(self):
        path = self.folder.parent / "log.csv"
        self.registry.set_log(path)
        with mock.patch.object(devices, "open", side_effect=PermissionError, create=True):
            self.learn(TV)
            self.assertFalse(self.registry.write_log())
        waiting = len(self.registry.unwritten)
        self.assertEqual(waiting, 5)
        self.assertTrue(self.registry.write_log())
        self.assertEqual(self.registry.unwritten, [])
        self.assertEqual(len(self.read_log(path)), 1 + waiting)

    def test_the_log_has_what_happens_at_a_start_and_the_history_does_not(self):
        path = self.folder.parent / "log.csv"
        self.learn(TV)
        self.registry.set_log(path)
        again = Registry(self.folder, FakeMakers())
        again.see(HOME, {OWN: ["192.168.1.11"], TV: ["192.168.1.20"]}, self.now + 50, 5)
        self.assertEqual([row["event"] for row in self.read_log(path)].count("online"), 3 + 2)
        self.assertNotIn("online", [event.what for event in again.history])

    def test_a_name_in_the_log_is_no_formula(self):
        for text in ("=HYPERLINK(1)", "+1", "-1", "@x"):
            self.assertEqual(quote_cell(text), "'" + text)
        self.assertEqual(quote_cell("TV"), "TV")
        path = self.folder.parent / "log.csv"
        self.registry.set_log(path)
        self.see(TV)
        self.registry.add_facts(TV, make_facts(names={"mDNS": "=1+1"}))
        self.registry.set_trust([TV], TRUSTED)
        self.assertEqual(self.read_log(path)[-1]["name"], "'=1+1")

    def test_only_a_log_of_this_app_goes_on(self):
        folder = self.folder.parent
        (folder / "empty.csv").touch()
        (folder / "other.csv").write_text("name,age\nAnna,40\n", encoding="utf-8")
        (folder / "log.csv").write_text(",".join(LOG) + "\n", encoding="utf-8-sig")
        self.assertEqual([is_log(folder / name) for name in ("none.csv", "empty.csv", "log.csv", "other.csv", ".")],
                         [True, True, True, False, False])


if __name__ == "__main__":
    unittest.main()
