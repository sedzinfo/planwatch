"""Tests of wifi.py, with made-up announcements: no Wi-Fi adapter listens here."""

import ctypes
import struct
import subprocess
import unittest
from unittest import mock

from planwatch import wifi
from planwatch.security import HINT, INFO, WARNING
from planwatch.wifi import (
    AccessPoint, Adapter, Announcement, Available, Look, WifiProblem, count_neighbors, describe_security, get_band, get_channel,
    get_wifi_notes, look, read_announcement, read_points, read_states, split_line,
)

ROUTER = AccessPoint("3c:84:6a:5e:10:02", "Anna Home", 96, 2437, ("WPA2", "WPA3"))


def make_element(number, content):
    return bytes([number, len(content)]) + content


def make_suites(start, ciphers, ways):
    """Returns the content of an element about security, with the numbers of its ciphers and ways to sign in."""
    lists = b"".join(struct.pack("<H", len(numbers)) + b"".join(start[:3] + bytes([number]) for number in numbers)
                     for numbers in (ciphers, ways))
    return b"\1\0" + start[:3] + b"\4" + lists


def make_rsn(ciphers, ways):
    return make_element(48, make_suites(b"\0\x0f\xac", ciphers, ways) + b"\0\0")


def make_wpa(ciphers, ways):
    return make_element(221, b"\0\x50\xf2\1" + make_suites(b"\0\x50\xf2", ciphers, ways))


def make_wps(**values):
    numbers = {"make": 0x1021, "model": 0x1023, "state": 0x1044}
    return make_element(221, b"\0\x50\xf2\4" + b"".join(
        struct.pack(">2H", numbers[name], len(value)) + value for name, value in values.items()))


def make_ssid(name):
    return wifi.Ssid(len(name), (ctypes.c_uint8 * 32)(*name))


def make_points(*points):
    """Returns the answer of Windows with access points: their name, the last number of the MAC address, the frequency in
    kHz, the signal, the standard, the capability and the elements."""
    entries, rest = b"", b""
    size = ctypes.sizeof(Announcement)
    for number, (name, last, frequency, signal, standard, capability, elements) in enumerate(points):
        entry = Announcement(ssid=make_ssid(name), mac=(ctypes.c_uint8 * 6)(0x3c, 0x84, 0x6a, 0, 0, last), signal=signal,
                             level=signal // 2 - 100, frequency=frequency, standard=standard, capability=capability,
                             elements=(len(points) - number) * size + len(rest), size=len(elements))
        entries += bytes(entry)
        rest += elements
    data = entries + rest
    return struct.pack("<2L", 8 + len(data), len(points)) + data


def make_states(*networks):
    """Returns the answer of Windows with networks: their name, whether they have a password, and the flags."""
    return struct.pack("<2L", len(networks), 0) + b"".join(
        bytes(Available(ssid=make_ssid(name), protected=protected, flags=flags)) for name, protected, flags in networks)


def make_adapters(*names):
    """Returns the answer of Windows with Wi-Fi adapters, whose identifiers start with their number."""
    return struct.pack("<2L", len(names), 0) + b"".join(
        bytes([number]) + bytes(15) + name.encode("utf-16-le").ljust(512, b"\0") + bytes(4) for number, name in enumerate(names))


class TestAnnouncements(unittest.TestCase):
    def test_how_a_network_is_protected(self):
        for elements, protected, security, tkip in (
            (make_rsn([4], [2]), True, ("WPA2",), False),
            (make_rsn([4], [8]), True, ("WPA3",), False),
            (make_rsn([4], [2, 8]), True, ("WPA2", "WPA3"), False),
            (make_rsn([4], [1]), True, ("WPA2", "802.1X"), False),
            (make_rsn([4], [18]), True, ("OWE",), False),
            (make_rsn([2, 4], [2]) + make_wpa([2], [2]), True, ("WPA", "WPA2"), True),
            (make_wpa([2], [2]), True, ("WPA",), True),
            (make_wpa([2], [1]), True, ("WPA", "802.1X"), True),
            # A way to sign in that is not known, and an element that says nothing more.
            (make_rsn([4], [99]), True, ("WPA2",), False),
            (make_element(48, b"\1\0"), True, ("WPA2",), False),
            (b"", True, ("WEP",), False),
            (b"", False, (), False),
            (make_wps(state=b"\2"), False, (), False),
        ):
            with self.subTest(security=security, elements=elements):
                found = read_announcement(elements, protected)
                self.assertEqual((found["security"], found.get("tkip", False)), (security, tkip))

    def test_what_else_it_says(self):
        found = read_announcement(make_element(11, struct.pack("<HBH", 7, 102, 0))
                                  + make_wps(make=b"Acme\0", model=b"Mo\x1bdem\xff") + make_element(7, b"GR "), False)
        self.assertEqual(found["load"], (7, 40))
        self.assertTrue(found["wps"])
        self.assertEqual((found["make"], found["model"]), ("Acme", "Mo dem\ufffd"))

    def test_a_cut_or_wrong_announcement_does_no_harm(self):
        whole = make_rsn([4, 2], [2, 8]) + make_wpa([2], [2]) + make_wps(make=b"Acme", model=b"X") + make_element(11, b"\1\0\1\0\0")
        for size in range(len(whole)):
            read_announcement(whole[:size], True)
        for place in range(len(whole)):
            read_announcement(whole[:place] + b"\xff" + whole[place + 1:], True)

    def test_bands_and_channels(self):
        for frequency, band, channel in ((2412, "2.4 GHz", 1), (2472, "2.4 GHz", 13), (2484, "2.4 GHz", 14), (5180, "5 GHz", 36),
                                         (5885, "5 GHz", 177), (5955, "6 GHz", 1), (7115, "6 GHz", 233)):
            with self.subTest(frequency):
                self.assertEqual((get_band(frequency), get_channel(frequency)), (band, channel))


class TestWindows(unittest.TestCase):
    """The answers of wlanapi.dll. The sizes are those of its header files."""

    def test_sizes(self):
        self.assertEqual([ctypes.sizeof(kind) for kind in (Adapter, Announcement, Available)], [532, 360, 628])

    def test_access_points(self):
        safe = make_rsn([4], [8])
        points = read_points(make_points(
            ("Σπίτι".encode("utf-8"), 1, 2437000, 90, 10, 0x431, safe),
            (b"Anna Home", 2, 5955000, 70, 10, 0x431, safe),
            (b"Anna Home", 3, 5180000, 60, 8, 0x421, b""),
            (b"", 4, 2412000, 50, 7, 0x431, safe),
            (b"\0\0\0\0", 5, 2412000, 50, 99, 0x431, safe),
        ), {("Anna Home", True): "saved", ("", True): "saved"})
        self.assertEqual([(point.mac[-2:], point.name, point.frequency, point.signal, point.level, point.standard, point.state) for point in points], [
            ("01", "Σπίτι", 2437, 90, -55, "Wi-Fi 6", ""),
            ("02", "Anna Home", 5955, 70, -65, "Wi-Fi 6E", "saved"),
            # The same name without a password is not the network that is saved.
            ("03", "Anna Home", 5180, 60, -70, "Wi-Fi 5", ""),
            ("04", "", 2412, 50, -75, "Wi-Fi 4", ""),
            ("05", "", 2412, 50, -75, "", ""),
        ])
        self.assertEqual([point.security for point in points[:3]], [("WPA3",), ("WPA3",), ()])

    def test_what_this_computer_knows(self):
        states = read_states(make_states((b"Home", 1, 0), (b"Home", 1, 2), (b"Work", 1, 3), (b"Work", 1, 2), (b"Cafe", 0, 0)))
        self.assertEqual(states, {("Home", True): "saved", ("Work", True): "connected"})

    def look(self, answers, fresh=False, scans=0, chosen="all"):
        """Looks with adapters that give these answers: pairs of networks and access points, or an error in their place.

        Returns what it found, how long it waited, and which of the adapters it asked for what.
        """
        waits, asked = [], []

        class Service:
            def __enter__(self):
                self.handle = None
                return self

            def __exit__(self, *_):
                pass

            def call(self, name, _, guid, *rest):
                asked.append((name, guid._obj[0]))
                return scans

            def ask(self, name, *arguments, size):
                if name == "WlanEnumInterfaces":
                    return make_adapters(*(f"Maker(R) {number}" for number in range(len(answers))))
                number = arguments[0]._obj[0]
                asked.append((name, number))
                if isinstance(answers[number], str):
                    raise WifiProblem(answers[number])
                return answers[number][name == "WlanGetNetworkBssList"]

        with mock.patch.object(wifi, "WifiService", Service), mock.patch.object(wifi, "WINDOWS", True):
            return look(waits.append, fresh, chosen), waits, asked

    def test_the_adapter_that_hears_it_best_counts(self):
        safe = make_rsn([4], [2])
        one = make_states((b"Home", 1, 2)), make_points((b"Home", 1, 2437000, 40, 7, 0x431, safe), (b"Far", 2, 2437000, 20, 7, 0x431, safe))
        two = make_states((b"Home", 1, 0)), make_points((b"Home", 1, 2437000, 80, 10, 0x431, safe))
        for answers in ((one, two), (two, one), (one, two, wifi.TURNED_OFF)):
            found, _, _ = self.look(answers)
            self.assertEqual({point.name: (point.signal, point.standard, point.state) for point in found.points.values()},
                             {"Home": (80, "Wi-Fi 6", "saved"), "Far": (20, "Wi-Fi 4", "")})

    def test_a_fresh_look_waits_for_the_adapters(self):
        quiet = make_states(), make_points()
        found, waits, asked = self.look([quiet, quiet], fresh=True)
        self.assertEqual((found.points, waits, asked[:2]), ({}, [wifi.SCAN_TIME], [("WlanScan", 0), ("WlanScan", 1)]))
        # No adapter listens, so there is nothing to wait for.
        self.assertEqual(self.look([quiet], fresh=True, scans=5)[1], [])
        self.assertNotIn(("WlanScan", 0), self.look([quiet])[2])

    def test_only_the_chosen_adapter_listens(self):
        quiet = make_states(), make_points()
        found, _, _ = self.look([quiet, quiet])
        self.assertEqual(list(found.adapters.values()), ["Maker 0", "Maker 1"])
        # Without the last one, as when it is not plugged in, all listen.
        for chosen, used in ((list(found.adapters)[1], {1}), ("ff" * 16, {0, 1}), ("all", {0, 1})):
            again, _, asked = self.look([quiet, quiet], fresh=True, chosen=chosen)
            self.assertEqual((again.adapters, {number for _, number in asked}), (found.adapters, used))

    def test_why_there_is_nothing_to_show(self):
        for answers, text in (([], wifi.NO_ADAPTER), ([wifi.NOT_ALLOWED], wifi.NOT_ALLOWED), ([wifi.TURNED_OFF, "x"], wifi.TURNED_OFF)):
            with self.subTest(text):
                found, _, _ = self.look(answers)
                # The adapters show all the same, so that another one can be chosen.
                self.assertEqual((found.problem, found.points, len(found.adapters)), (text, {}, len(answers)))

    def test_errors_in_words(self):
        for error, text in ((5, "location"), (1062, "no Wi-Fi adapter"), (0x80342002, "turned off"), (87, "error 0x57")):
            with self.subTest(error), self.assertRaisesRegex(WifiProblem, text):
                wifi.WifiService().check(error)
        self.assertIsNone(wifi.WifiService().check(0))

    def test_a_windows_without_wifi(self):
        with mock.patch.object(ctypes, "WinDLL", side_effect=FileNotFoundError, create=True), mock.patch.object(wifi, "WINDOWS", True):
            self.assertEqual(look(None), Look({}, {}, wifi.NO_ADAPTER))


# What nmcli prints about the network cards of a computer.
ADAPTERS = "\n".join((
    "GENERAL.DEVICE:eth0", "GENERAL.TYPE:ethernet", "GENERAL.VENDOR:", "GENERAL.PRODUCT:", "",
    "GENERAL.DEVICE:wlan0", "GENERAL.TYPE:wifi", "GENERAL.VENDOR:", "GENERAL.PRODUCT:", "",
    "GENERAL.DEVICE:wlp2s0", "GENERAL.TYPE:wifi", "GENERAL.VENDOR:Intel Corporation", "GENERAL.PRODUCT:Wi-Fi 6 AX200", "",
    "GENERAL.DEVICE:p2p-dev-wlan0", "GENERAL.TYPE:wifi-p2p", "GENERAL.VENDOR:", "GENERAL.PRODUCT:", ""))


class TestLinux(unittest.TestCase):
    """The answers of nmcli, NetworkManager 1.52."""

    def look(self, state="connected", networks="", fresh=True, chosen="all", adapters=ADAPTERS):
        """Looks with two adapters, of which the second has this state. Returns what it found, and the commands."""
        answers = {"device wifi": networks, "device show": adapters, "DEVICE,STATE": f"wlan0:unavailable\nwlp2s0:{state}\neth0:connected\n",
                   "connection": "Anna Home:802-11-wireless\nWired connection 1:802-3-ethernet\n"}
        asked = []

        def run(command, **_):
            asked.append(command)
            return mock.Mock(stdout=next(answer for words, answer in answers.items() if words in " ".join(command)))

        with mock.patch.object(wifi.shutil, "which", return_value="nmcli"), mock.patch.object(wifi.subprocess, "run", run), \
                mock.patch.object(wifi, "WINDOWS", False):
            return look(None, fresh, chosen), asked

    def test_networks(self):
        found, asked = self.look(networks="\n".join((
            r" :3C\:84\:6A\:5E\:10\:02:Anna Home:2437 MHz:96:WPA2 WPA3:(none):pair_ccmp group_ccmp psk sae",
            r"*:3C\:84\:6A\:5E\:10\:03:Anna Home:5180 MHz:86:WPA2 WPA3:(none):pair_ccmp group_ccmp psk sae",
            r" :28\:C8\:7A\:02\:BE\:44:a\:b\\:2452 MHz:49:WPA1 WPA2:pair_tkip group_tkip psk:pair_ccmp group_tkip psk",
            r" :78\:8A\:20\:C3\:5F\:90::2412 MHz:58::(none):(none)",
            r" :00\:1B\:2A\:90\:4E\:62:eduroam:5240 MHz:38:WPA2 802.1X:(none):pair_ccmp group_ccmp 802.1X",
        )) + "\n")
        self.assertEqual([(point.mac[-2:], point.name, point.frequency, point.signal, point.security, point.tkip, point.state)
                          for point in found.points.values()], [
            ("02", "Anna Home", 2437, 96, ("WPA2", "WPA3"), False, "saved"),
            ("03", "Anna Home", 5180, 86, ("WPA2", "WPA3"), False, "connected"),
            ("44", "a:b\\", 2452, 49, ("WPA", "WPA2"), True, ""),
            ("90", "", 2412, 58, (), False, ""),
            ("62", "eduroam", 5240, 38, ("WPA2", "802.1X"), False, ""),
        ])
        self.assertEqual(asked[-1][-2:], ["--rescan", "yes"])
        self.assertEqual(self.look(fresh=False)[1][-1][-2:], ["--rescan", "no"])

    def test_adapters(self):
        found, asked = self.look()
        self.assertEqual(found.adapters, {"wlan0": "wlan0", "wlp2s0": "wlp2s0: Intel Corporation Wi-Fi 6 AX200"})
        self.assertNotIn("ifname", asked[-1])
        self.assertEqual(self.look(chosen="wlp2s0")[1][-1][-4:], ["ifname", "wlp2s0", "--rescan", "yes"])
        self.assertNotIn("ifname", self.look(chosen="wlan9")[1][-1])

    def test_lines(self):
        self.assertEqual(split_line(r"a\:b:\\:c")[:3], ["a:b", "\\", "c"])

    def test_why_there_is_nothing_to_show(self):
        for changes, text in (({"adapters": ADAPTERS.split("\n\n")[0]}, wifi.NO_ADAPTER), ({"state": "unavailable"}, wifi.TURNED_OFF),
                              ({"chosen": "wlan0"}, wifi.TURNED_OFF), ({}, "")):
            with self.subTest(text):
                self.assertEqual(self.look(**changes)[0].problem, text)
        with mock.patch.object(wifi.shutil, "which", return_value=None), mock.patch.object(wifi, "WINDOWS", False):
            self.assertIn("NetworkManager", look(None).problem)
        for error, text in ((subprocess.TimeoutExpired("nmcli", 30), "timed out"),
                            (subprocess.CalledProcessError(8, "nmcli", stderr="Error: NetworkManager is not running.\n"), "is not running")):
            with mock.patch.object(wifi.subprocess, "run", side_effect=error), self.assertRaisesRegex(WifiProblem, text):
                wifi.run_nmcli("device")


class TestMeaning(unittest.TestCase):
    def test_security_in_words(self):
        for security, text in (((), "no password"), (("WPA2",), "WPA2"), (("WPA2", "WPA3"), "WPA2 and WPA3"), (("OWE",), "Enhanced Open"),
                               (("WPA2", "802.1X"), "WPA2 Enterprise")):
            self.assertEqual(describe_security(security), text)

    def test_notes(self):
        """The level and the short text of the first note, which the table shows when it is a warning."""
        for changes, level, short, text in (
            ({"security": (), "name": "Cafe"}, WARNING, "no password", "anybody near can join"),
            ({"security": ()}, WARNING, "imitation?", "don't join it"),
            ({"security": ("WEP",)}, WARNING, "WEP", "found in minutes"),
            ({"security": ("WPA",)}, WARNING, "WPA", "old and weak"),
            ({"security": ("WPA", "WPA2")}, HINT, "", "still allows the old WPA"),
            ({"security": ("WPA2",), "tkip": True}, HINT, "", "still allows the old WPA"),
            ({"wps": True}, HINT, "", "WPS is on"),
            ({}, HINT, "", "has the name of your Wi-Fi"),
            ({"name": "Other"}, INFO, "", "WPA3 is the best"),
            ({"name": "Other", "security": ("WPA2",)}, INFO, "", "when the password is long"),
            ({"name": "Other", "security": ("OWE",)}, INFO, "", "encrypts what you send"),
            ({"name": "Other", "security": ("WPA2", "802.1X")}, INFO, "", "of their own"),
        ):
            point = ROUTER._replace(mac="a0:20:a6:71:0c:3e", **changes)
            notes = get_wifi_notes(point, [ROUTER, point], {ROUTER.mac})
            with self.subTest(changes):
                self.assertEqual(notes[0][:2], (level, short))
                self.assertTrue(any(text in note for _, _, note in notes), notes)

    def test_the_own_network_has_no_hint(self):
        sister = ROUTER._replace(mac="3c:84:6a:5e:10:03", frequency=5180)
        self.assertEqual([level for level, _, _ in get_wifi_notes(ROUTER, [ROUTER, sister], {ROUTER.mac, sister.mac})], [INFO])
        # Nor have two access points of somebody else.
        self.assertEqual([level for level, _, _ in get_wifi_notes(ROUTER, [ROUTER, sister], set())], [INFO])
        # Hidden networks have no name in common.
        hidden = [ROUTER._replace(name="", security=()), sister._replace(name="")]
        self.assertEqual(get_wifi_notes(hidden[0], hidden, set())[0][1], "no password")

    def test_neighbors_on_the_channel(self):
        points = [ROUTER, ROUTER._replace(mac="3e:84:6a:5e:10:02"), ROUTER._replace(mac="a0:20:a6:71:0c:3e"),
                  ROUTER._replace(mac="a0:20:a6:71:0c:3f", frequency=2412)]
        self.assertEqual(count_neighbors(ROUTER, points), 1)
