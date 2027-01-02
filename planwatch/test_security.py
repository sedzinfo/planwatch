"""Tests of the notes about the security of a device. Run them with `python -m unittest planwatch.test_security` in the
top folder of the repository."""

import unittest

from planwatch.devices import NEW, TRUSTED, UNTRUSTED, Device
from planwatch.security import ACCEPT, HINT, INFO, PORTS, WARNING, describe_mapping, describe_port, get_notes, summarize

MAPPING = {"protocol": "TCP", "outside": "5001", "ip": "192.168.1.30", "port": "5001", "text": "DSM"}


def make_notes(trust=TRUSTED, ports=None, maker="Maker", private=False, mappings=None, earlier="", outside=False, alarms=(), remarks=()):
    device = Device("d8:3a:dd:00:00:01", trust, ips=["192.168.1.30"], facts={"ports": ports, "outside": outside}, alarms=dict(alarms))
    return get_notes(device, maker, private, mappings, earlier, remarks)


class TestNotes(unittest.TestCase):
    def test_warnings_come_first(self):
        notes = make_notes(UNTRUSTED, {"80": "", "23": "login:", "445": ""}, mappings=[MAPPING])
        self.assertEqual([level for level, _, _ in notes], [WARNING, WARNING, HINT, HINT, INFO])
        self.assertIn("the router sends TCP port 5001 to its port 5001 (DSM)", notes[0][2])
        self.assertTrue(notes[1][2].endswith("turn it off (login:)"))
        self.assertEqual(summarize(notes, {"80": ""}), "\u26a0 open to the internet, Telnet")

    def test_what_happened_is_at_the_top(self):
        alarms = {"Telnet: port 23": f"12:41: It opened a port. {describe_port(23)}", "open to the internet": f"12:50: {describe_mapping(MAPPING)}. Look",
                  "touched a trap": "12:55: It did"}
        notes = make_notes(ports={"23": "", "445": "", "80": ""}, mappings=[MAPPING], alarms=alarms, remarks=["All is well"])
        # What a warning says already is not there again.
        self.assertEqual([text for _, _, text in notes], [*alarms.values(), ACCEPT, describe_port(445), describe_port(80), "All is well"])
        self.assertEqual([level for level, _, _ in notes], [WARNING] * 3 + [HINT] * 2 + [INFO] * 2)
        self.assertEqual(summarize(notes, {"80": ""}), "\u26a0 Telnet, open to the internet, touched a trap")

    def test_the_port_of_another_device_is_no_matter(self):
        self.assertEqual(len(make_notes(ports={"80": ""}, mappings=[{**MAPPING, "ip": "192.168.1.3"}])), 1)

    def test_tailscale_is_no_warning(self):
        mapping = {"protocol": "UDP", "outside": "50123", "ip": "192.168.1.30", "port": "41641", "text": "tailscale-portmap"}
        self.assertEqual([level for level, _, _ in make_notes(ports={}, mappings=[mapping])], [HINT, INFO])
        # Another program that only calls itself so is one.
        self.assertEqual(make_notes(mappings=[{**mapping, "port": "22"}])[0][0], WARNING)

    def test_a_private_address_and_an_unknown_maker(self):
        self.assertEqual(make_notes(NEW, {}, "", private=True)[0][0], HINT)
        self.assertEqual({level for level, _, _ in make_notes(TRUSTED, {}, "", private=True)}, {INFO})
        self.assertIn("not in the list of the IEEE", make_notes(maker="")[0][2])

    def test_ports_that_were_not_checked_and_that_are_closed(self):
        self.assertIn("not checked yet", make_notes()[-1][2])
        self.assertIn(f"None of the {len(PORTS)} ports", make_notes(ports={})[-1][2])
        for ports, text in ((None, ""), ({}, "no open ports"), ({"80": ""}, "1 open port"), ({"80": "", "22": ""}, "2 open ports")):
            self.assertEqual(summarize(make_notes(ports=ports), ports), text)

    def test_a_device_outside_the_range(self):
        notes = make_notes(outside=True)
        self.assertEqual([level for level, _, _ in notes], [HINT])
        self.assertIn("outside the range of your network", notes[0][2])

    def test_the_ports_have_words(self):
        for port, (name, level, text) in PORTS.items():
            self.assertTrue(name and text and level in (WARNING, HINT, INFO), port)
        self.assertEqual(describe_port(4711), "Port 4711, unknown: an open port")


if __name__ == "__main__":
    unittest.main()
