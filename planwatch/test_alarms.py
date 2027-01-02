"""Tests of what the checks find worth a warning, with made-up results. Run them with
`python -m unittest planwatch.test_alarms` in the top folder of the repository."""

import ipaddress
import unittest
from unittest import mock

from planwatch import alarms
from planwatch.alarms import MINE, SEEN, STRANGE, take_answers, take_mappings, take_points, take_servers, take_touches
from planwatch.devices import LEARN, TRUSTED, UNTRUSTED, Registry
from planwatch.dhcp import Server
from planwatch.names import Answer
from planwatch.network import Connection
from planwatch.wifi import AccessPoint

OWN, ROUTER, NAS = "04:7c:16:00:00:0c", "3c:84:6a:00:00:01", "00:11:32:00:00:1e"
HOME = Connection(ipaddress.ip_network("192.168.1.0/24"), "192.168.1.11", OWN, "192.168.1.1", (OWN,))
FOUND = {OWN: ["192.168.1.11"], ROUTER: ["192.168.1.1"], NAS: ["192.168.1.30"]}
# 2027-01-01, as the seconds of time.time().
START = 1798800000.0
MAPPING = {"protocol": "TCP", "outside": "5001", "ip": "192.168.1.30", "port": "5001", "text": "DSM"}


class FakeMakers:
    def find(self, mac):
        return "Maker"


class TestAlarms(unittest.TestCase):
    def setUp(self):
        self.registry = Registry(None, FakeMakers())
        for number in (0, 1):
            self.now = START + number * LEARN
            self.registry.see(HOME, FOUND, self.now, self.now)
        self.registry.set_trust(list(FOUND), TRUSTED)
        self.registry.history.clear()

    def get_alarms(self, mac=NAS):
        """Returns what the warnings about a device are about."""
        return list(self.registry.devices[mac].alarms)

    def get_remarks(self, mac=ROUTER):
        return [text for text in self.registry.remarks.get(mac, {}).values() if text]

    ############################################################################
    # The ports that the router opens

    def test_a_port_that_is_open_to_the_internet(self):
        take_mappings(self.registry, [MAPPING], self.now)
        self.assertEqual((self.get_alarms(), self.registry.alarmed), (["open to the internet: port 5001"], [NAS]))
        self.assertEqual([event.what for event in self.registry.history], ["opened to the internet"])
        # It stays one warning, and its note is not there twice.
        take_mappings(self.registry, [MAPPING], self.now)
        notes = [text for _, _, text in self.registry.get_notes(self.registry.devices[NAS])]
        self.assertEqual((len(self.registry.history), sum("the router sends TCP port 5001" in text for text in notes)), (1, 1))

    def test_ports_without_a_known_meaning_count_as_one(self):
        ports = ("49152", "50321", "", "x")
        for port in ports:
            take_mappings(self.registry, [{**MAPPING, "port": port, "outside": port}], self.now)
        self.assertEqual(self.get_alarms(), ["open to the internet"])
        self.registry.set_trust([NAS], TRUSTED)
        take_mappings(self.registry, [{**MAPPING, "port": port} for port in (*ports, "60000", "23")], self.now)
        # Telnet is another matter.
        self.assertEqual(self.get_alarms(), ["open to the internet: port 23"])

    def test_ports_that_are_no_matter(self):
        take_mappings(self.registry, [
            # No device is there now, and a VPN between your own devices.
            {**MAPPING, "ip": "192.168.1.99"}, {**MAPPING, "protocol": "UDP", "port": "41641", "text": "tailscale-portmap"}], self.now)
        take_mappings(self.registry, None, self.now)
        self.assertEqual((self.registry.alarmed, self.registry.mappings), ([], None))

    ############################################################################
    # The trap ports

    def touch(self, *ips, ports=(23, 2323)):
        take_touches(self.registry, HOME, dict.fromkeys(ips, ports), self.now)

    def test_a_device_that_touches_a_trap(self):
        self.touch("192.168.1.30")
        self.touch("192.168.1.30", ports=(21,))
        self.assertEqual(self.get_alarms(), ["touched a trap"])
        self.assertIn("ports 23 (Telnet) and 2323 (Telnet) of this computer", self.registry.devices[NAS].alarms["touched a trap"])
        # This computer has more than one address in some networks.
        self.touch("192.168.1.11")
        self.assertEqual(self.get_alarms(OWN), [])

    def test_somebody_from_the_internet_and_somebody_unknown(self):
        self.touch("203.0.113.5", "198.51.100.7", "192.168.1.77", ports=(5555,))
        self.assertEqual(self.get_alarms(OWN), ["reached from outside", "trap touched: 192.168.1.77"])
        self.assertIn("Somebody outside your network, at 203.0.113.5, connected to port 5555 (Android debugging)",
                      self.registry.devices[OWN].alarms["reached from outside"])

    def test_without_this_computer_in_the_list(self):
        self.registry.forget([OWN, ROUTER])
        self.touch("203.0.113.5")
        take_servers(self.registry, HOME, [Server("192.168.1.66")], self.now)
        take_servers(self.registry, HOME, None, self.now)
        take_answers(self.registry, HOME, [Answer("192.168.1.1", "www.paypal.com", "203.0.113.66", "192.0.2.10")], self.now)
        self.assertEqual(self.registry.alarmed, [])

    ############################################################################
    # Who gives out IP addresses

    def serve(self, *servers):
        take_servers(self.registry, HOME, list(servers), self.now)

    def test_only_the_router_gives_out_addresses(self):
        for _ in range(2):
            self.serve(Server("192.168.1.1", "192.168.1.1", ("192.168.1.1",)))
        self.assertEqual(self.registry.servers, {ROUTER: {"192.168.1.1": "192.168.1.1 192.168.1.1"}})
        self.assertEqual(self.registry.alarmed, [])
        self.assertRegex(self.get_remarks()[0], r"At \d\d:\d\d it gave out the IP addresses \(DHCP\), and no other device did")

    def test_a_second_server(self):
        # Also when both are there at the first check: the router is the right one.
        self.serve(Server("192.168.1.30", "192.168.1.30"), Server("192.168.1.1", "192.168.1.1"))
        self.assertEqual((self.get_alarms(), self.get_alarms(ROUTER)), (["gives out IP addresses: 192.168.1.30"], []))
        self.assertEqual(self.get_remarks(), [])
        self.assertIn("which 192.168.1.1 does already", self.registry.history[0].text)

    def test_a_second_server_with_an_address_from_elsewhere(self):
        # No device on the list has that address, so it is a matter of the router. Nor is it first for its small number.
        self.serve(Server("10.0.0.1", "10.0.0.1"), Server("192.168.1.1", "192.168.1.1"))
        self.assertEqual(self.get_alarms(ROUTER), ["gives out IP addresses: 10.0.0.1"])

    def test_a_server_that_is_not_the_router(self):
        self.serve(Server("192.168.1.30", "192.168.1.1", ("192.168.1.30",)))
        self.assertEqual((self.registry.alarmed, len(self.get_remarks(NAS))), ([], 1))

    def test_a_server_that_says_something_else(self):
        self.serve(Server("192.168.1.1", "192.168.1.1", ("192.0.2.2", "192.0.2.1")))
        # Only the order is another one.
        self.serve(Server("192.168.1.1", "192.168.1.1", ("192.0.2.1", "192.0.2.2")))
        self.assertEqual(self.registry.alarmed, [])
        self.serve(Server("192.168.1.1", "192.168.1.1", ("203.0.113.9",)))
        self.assertEqual(self.get_alarms(ROUTER), ["other router or DNS: 192.168.1.1 203.0.113.9"])
        self.assertIn("the router 192.168.1.1 and the name server 203.0.113.9 now. Before it was the router 192.168.1.1 and the name "
                      "servers 192.0.2.1 and 192.0.2.2", self.registry.history[0].text)
        # Nothing but its address is known of this one.
        self.assertEqual(alarms.describe_settings("-"), "the router - and the name server -")

    def test_each_network_has_its_own_servers(self):
        self.serve(Server("192.168.1.1", "192.168.1.1"))
        self.registry.router = "9c:c9:eb:00:00:01"
        self.serve(Server("192.168.1.1", "192.168.1.1", ("192.0.2.1",)))
        self.registry.router = ""
        self.serve(Server("192.168.1.66", "192.168.1.66"))
        self.assertEqual((self.registry.alarmed, len(self.registry.servers)), ([], 2))

    def test_a_computer_that_cannot_ask(self):
        for windows, words in ((True, "(DHCP)"), (False, "as only root may")):
            with mock.patch.object(alarms, "WINDOWS", windows):
                take_servers(self.registry, HOME, None, self.now)
            self.assertTrue(self.get_remarks()[0].endswith(words))
        # Without any answer there may be a firewall in between.
        self.serve()
        self.assertIn("nobody answered", self.get_remarks()[0])
        self.assertEqual((self.registry.alarmed, self.registry.servers, len(self.get_remarks())), ([], {}, 1))

    ############################################################################
    # The name servers

    def test_the_right_addresses(self):
        answers = [Answer(server, name, "192.0.2.1") for server in ("", "192.168.1.1", "192.0.2.53") for name in "ab"]
        take_answers(self.registry, HOME, answers, self.now)
        self.assertEqual(self.registry.alarmed, [])
        self.assertIn("its name server (DNS) gave the right addresses of 2 well-known sites", self.get_remarks()[0])

    def test_a_false_address(self):
        good = Answer("192.168.1.1", "login.live.com", "192.0.2.1")
        take_answers(self.registry, HOME, [good], self.now)
        # This computer asks the router, so the matter is told once.
        false = [Answer(server, "www.paypal.com", "203.0.113.66", "192.0.2.10") for server in ("", "192.168.1.1")]
        take_answers(self.registry, HOME, [good, *false], self.now)
        self.assertEqual(self.get_alarms(ROUTER), ["false address: www.paypal.com"])
        self.assertEqual((self.get_alarms(OWN), self.get_remarks()), ([], []))
        self.assertIn("The name server 192.168.1.1 gives a false address for www.paypal.com: 203.0.113.66. The right one is "
                      "192.0.2.10", self.registry.history[0].text)

    def test_a_false_address_that_only_this_computer_gets(self):
        take_answers(self.registry, HOME, [Answer("", "www.paypal.com", "203.0.113.66", "192.0.2.10")], self.now)
        self.assertEqual((self.get_alarms(OWN), self.get_alarms(ROUTER)), (["false address: www.paypal.com"], []))
        # A name server on the internet is no device of the network: the router leads to it.
        take_answers(self.registry, HOME, [Answer("192.0.2.53", "www.amazon.com", "203.0.113.66", "192.0.2.10")], self.now)
        self.assertEqual(self.get_alarms(ROUTER), ["false address: www.amazon.com"])


class TestPoints(unittest.TestCase):
    NAME = "Anna Home"

    def setUp(self):
        self.registry = Registry(None, FakeMakers())
        self.registry.see(HOME, FOUND, START, START)
        self.router = self.registry.devices[ROUTER]
        self.router.trust = TRUSTED

    def look(self, *points, owned=("01",)):
        """Takes in access points: the end of the MAC address, the security and what differs. Returns the strange ones."""
        points = [AccessPoint(f"3c:84:6a:00:01:{end}", **{"name": self.NAME, "security": security, **more})
                  for end, security, more in points]
        owners = {point.mac: self.router for point in points if point.mac[-2:] in owned}
        return [point.mac[-2:] for point in take_points(self.registry, {point.mac: point for point in points}, owners, START)]

    def get_states(self):
        return {mac[-2:]: state for mac, state in self.registry.wifi.get(self.NAME, {}).items()}

    WPA2 = ("WPA2",)

    def test_what_is_there_at_first_is_known(self):
        self.assertEqual(self.look(("01", self.WPA2, {}), ("02", self.WPA2, {}), ("03", self.WPA2, {"name": "Cafe"})), [])
        self.assertEqual((list(self.registry.wifi), self.get_states()), ([self.NAME], {"01": SEEN, "02": SEEN}))
        self.assertEqual(self.look(("01", self.WPA2, {}), ("02", self.WPA2, {})), [])

    def test_which_names_are_yours(self):
        # A network that belongs to nobody here, one of a device that is not trusted, and one without a password.
        self.look(("05", self.WPA2, {}))
        self.router.trust = UNTRUSTED
        self.look(("01", self.WPA2, {}))
        self.router.trust = TRUSTED
        self.look(("01", (), {}))
        self.look(("01", self.WPA2, {"name": ""}))
        self.look(("05", ("WPA2", "802.1X"), {"state": "connected"}), ("01", self.WPA2, {"name": "DIRECT-d0-HP"}))
        self.assertEqual(self.registry.wifi, {})
        self.look(("05", self.WPA2, {"state": "connected"}))
        self.assertEqual(self.get_states(), {"05": SEEN})

    def test_a_new_one_is_strange_until_you_say_that_it_is_yours(self):
        self.look(("01", self.WPA2, {}))
        self.assertEqual(self.look(("01", self.WPA2, {}), ("07", self.WPA2, {})), ["07"])
        self.assertEqual([event.what for event in self.registry.history][-1], "new access point")
        # It is told once, and stays strange.
        self.assertEqual(self.look(("07", self.WPA2, {})), [])
        self.assertEqual(self.get_states(), {"01": SEEN, "07": STRANGE})
        self.registry.wifi[self.NAME]["3c:84:6a:00:01:07"] = MINE
        self.assertEqual(self.look(("07", (), {})), [])
        self.assertEqual(self.get_states()["07"], MINE)

    def test_one_of_a_device_that_you_trust_is_not_strange(self):
        self.look(("01", self.WPA2, {}))
        # A new router is a new device first. Once you trust it, its access points are fine too.
        self.router.trust = UNTRUSTED
        self.assertEqual(self.look(("02", self.WPA2, {}), owned=("02",)), ["02"])
        self.router.trust = TRUSTED
        self.assertEqual(self.look(("02", self.WPA2, {}), owned=("02",)), [])
        self.assertEqual(self.get_states()["02"], SEEN)

    def test_one_without_a_password_is_always_strange(self):
        # Also at the first look, and with the address of the real one.
        self.assertEqual(self.look(("01", self.WPA2, {}), ("08", (), {})), ["08"])
        self.assertEqual(self.look(("01", (), {})), ["01"])
        self.assertEqual(self.get_states(), {"01": STRANGE, "08": STRANGE})

    def test_no_end_of_them(self):
        self.look(("01", self.WPA2, {}))
        with mock.patch.object(alarms, "MOST_POINTS", 3):
            self.assertEqual(self.look(*((f"{number}", self.WPA2, {}) for number in range(10, 20))), ["10", "11"])


if __name__ == "__main__":
    unittest.main()
