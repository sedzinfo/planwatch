"""Tests of how the network and the devices on it are found, without using the network. Run them with
`python -m unittest planwatch.test_network` in the top folder of the repository."""

import ipaddress
import unittest
from unittest import mock

from planwatch import network
from planwatch.network import Connection

IPCONFIG = """
Ethernet adapter Ethernet:

   Media State . . . . . . . . . . . : Media disconnected
   Physical Address. . . . . . . . . : 04-7C-16-00-00-0B

Unknown adapter Tailscale:

   IPv4 Address. . . . . . . . . . . : 100.100.10.39(Preferred)
   Subnet Mask . . . . . . . . . . . : 255.255.255.255

Ethernet adapter Ethernet 2:

   Physical Address. . . . . . . . . : 04-7C-16-00-00-0C
   IPv4 Address. . . . . . . . . . . : 192.168.1.11(Preferred)
   Subnet Mask . . . . . . . . . . . : 255.255.255.0
   Default Gateway . . . . . . . . . : 192.168.1.1
   DHCPv6 Client DUID. . . . . . . . : 00-01-00-01-2B-7F-41-0D-04-7C-16-00-00-0C

Wireless LAN adapter Wi-Fi:

   Physical Address. . . . . . . . . : 00-11-6B-00-00-02
"""
ROUTES = """
          0.0.0.0          0.0.0.0      192.168.1.1     192.168.1.11     25
          0.0.0.0          0.0.0.0         On-link     100.100.10.39      5
"""
ARP = """
Interface: 192.168.1.11 --- 0x6
  Internet Address      Physical Address      Type
  192.168.1.1           3c-84-6a-00-00-01     dynamic
  192.168.1.20          54-60-09-00-00-14     dynamic
  192.168.1.255         ff-ff-ff-ff-ff-ff     static
  224.0.0.251           01-00-5e-00-00-fb     static
"""
PROC_ARP = """IP address       HW type     Flags       HW address            Mask     Device
192.168.1.1      0x1         0x2         3c:84:6a:00:00:01     *        eth0
192.168.1.9      0x1         0x0         00:00:00:00:00:00     *        eth0
"""


class FakeSocket:
    """A socket that keeps what it should send. Its own address is that of the adapter to the internet."""

    own = "192.168.1.11"
    sent = []

    def __init__(self, *_):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def connect(self, _):
        if not self.own:
            raise OSError("no network")

    def getsockname(self):
        return self.own, 50000

    def sendto(self, packet, address):
        self.sent.append((packet, address))


class TestTexts(unittest.TestCase):
    def test_ipconfig_gives_the_mask_and_the_mac_of_the_right_adapter(self):
        self.assertEqual(network.read_ipconfig(IPCONFIG, "192.168.1.11"), ("255.255.255.0", "04:7c:16:00:00:0c"))
        # 192.168.1.1 is the router here, and also the start of 192.168.1.11.
        self.assertEqual(network.read_ipconfig(IPCONFIG, "92.168.1.11"), ("", ""))
        self.assertEqual(network.read_ipconfig("", "192.168.1.11"), ("", ""))

    def test_route_print_gives_the_router_of_the_right_adapter(self):
        self.assertEqual(network.read_route_print(ROUTES, "192.168.1.11"), "192.168.1.1")
        self.assertEqual(network.read_route_print(ROUTES, "100.100.10.39"), "")

    def test_ip_of_linux_gives_the_mask_the_router_and_the_adapter(self):
        self.assertEqual(network.read_ip_addr("inet 127.0.0.1/8 lo\n inet 192.168.1.11/24 brd", "192.168.1.11"), "24")
        self.assertEqual(network.read_ip_route("192.0.2.1 via 192.168.1.1 dev eth0 src 192.168.1.11"), ("192.168.1.1", "eth0"))
        self.assertEqual(network.read_ip_route("192.0.2.1 dev wg0 src 10.0.0.2"), ("", "wg0"))

    def test_arp_tables_give_pairs(self):
        pairs = network.read_arp(ARP)
        self.assertIn(("192.168.1.20", "54:60:09:00:00:14"), pairs)
        self.assertNotIn("192.168.1.11", [ip for ip, _ in pairs])
        # The second one did not answer.
        self.assertEqual(network.read_proc_arp(PROC_ARP), [("192.168.1.1", "3c:84:6a:00:00:01")])


class TestScan(unittest.TestCase):
    def setUp(self):
        FakeSocket.sent = []
        patcher = mock.patch.object(network.socket, "socket", FakeSocket)
        patcher.start()
        self.addCleanup(patcher.stop)

    def find_connection(self, own="192.168.1.11", ipconfig=IPCONFIG):
        """Returns what find_connection() finds on a Windows with this address and this ipconfig."""
        answers = {"ipconfig": ipconfig, "route": ROUTES}
        with mock.patch.object(FakeSocket, "own", own), mock.patch.object(network, "WINDOWS", True), \
                mock.patch.object(network, "run", lambda program, *_: answers[program]):
            return network.find_connection()

    def test_the_connection_has_all_network_cards_of_this_computer(self):
        connection = self.find_connection()
        self.assertEqual(connection[:4], (ipaddress.ip_network("192.168.1.0/24"), "192.168.1.11", "04:7c:16:00:00:0c", "192.168.1.1"))
        self.assertEqual(connection.cards, ("00:11:6b:00:00:02", "04:7c:16:00:00:0b", "04:7c:16:00:00:0c"))

    def test_there_is_nothing_to_watch_without_a_home_network(self):
        self.assertIsNone(self.find_connection(own=""))
        # The address of a VPN, and a network that is too large.
        self.assertIsNone(self.find_connection(own="100.100.10.39"))
        self.assertIsNone(self.find_connection(ipconfig=IPCONFIG.replace("255.255.255.0", "255.255.0.0")))

    def scan(self, size, rounds, tables):
        """Scans a network with what the table of the system has after each part. Returns the devices and the waits."""
        waits = []
        connection = Connection(ipaddress.ip_network(f"192.168.0.0/{size}"), "192.168.0.11", "04:7c:16:00:00:0c", "192.168.0.1")
        with mock.patch.object(network, "read_table", side_effect=tables):
            return network.scan(connection, waits.append, rounds), waits

    def test_a_scan_asks_every_address_and_keeps_every_answer(self):
        router, phone = ("192.168.0.1", "3c:84:6a:00:00:01"), ("192.168.0.20", "d6:1f:92:00:00:14")
        outside = [("192.168.0.255", "ff:ff:ff:ff:ff:ff"), ("224.0.0.251", "01:00:5e:00:00:fb"), ("10.0.0.1", "3c:84:6a:00:00:09")]
        # The phone sleeps in the first round, and the router has a second address.
        found, waits = self.scan(24, 2, [[router, *outside], [phone, ("192.168.0.2", router[1])]])
        self.assertEqual(found, {"04:7c:16:00:00:0c": ["192.168.0.11"], router[1]: ["192.168.0.1", "192.168.0.2"],
                                 phone[1]: ["192.168.0.20"]})
        self.assertEqual(len(waits), 2)
        self.assertEqual(len(FakeSocket.sent), 2 * 254)
        self.assertEqual({packet for packet, _ in FakeSocket.sent}, {b""})

    def test_a_large_network_is_asked_in_parts(self):
        _, waits = self.scan(22, 1, [[]] * 5)
        self.assertEqual(len(waits), 5)
        self.assertEqual(len({address for _, address in FakeSocket.sent}), 1022)

    def test_look_gives_none_without_a_network(self):
        with mock.patch.object(network, "find_connection", lambda: None):
            self.assertIsNone(network.look())


if __name__ == "__main__":
    unittest.main()
