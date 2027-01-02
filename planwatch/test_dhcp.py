"""Tests of what devices say when they join, and of who answers them, with made-up packets on this computer only. Run them
with `python -m unittest planwatch.test_dhcp` in the top folder of the repository."""

import ipaddress
import random
import socket
import threading
import time
import unittest
from unittest import mock

from planwatch import dhcp
from planwatch.dhcp import Listener, Server, find_servers, read_offer, read_request
from planwatch.network import Connection

MAC = "7e:52:c4:9d:08:36"
HOST = "127.0.0.1"


def make_request(name=b"", kind=b"", mac=MAC, start=b"\1\1\6", before=b""):
    """Returns the question of a device for an IP address, with its name and the kind of its system."""
    options = b"\x35\1\3" + before + b"".join(bytes([number, len(text)]) + text for number, text in ((60, kind), (12, name)) if text)
    return (start + bytes(25) + bytes.fromhex(mac.replace(":", ""))).ljust(236, b"\0") + b"\x63\x82\x53\x63" + options + b"\xff" + bytes(20)


def make_offer(number, router=b"", names=b"", start=b"\2\1\6"):
    """Returns the answer of a server to the question with a number."""
    options = b"\x35\1\2" + b"".join(bytes([kind, len(value)]) + value for kind, value in ((3, router), (6, names)) if value)
    return (start + b"\0" + number).ljust(236, b"\0") + b"\x63\x82\x53\x63" + options + b"\xff"


class TestServers(unittest.TestCase):
    """The servers and the question are at free ports of this computer, where nothing of the network arrives."""

    OTHER = "127.0.0.2"

    def setUp(self):
        self.socks = []
        # The server at the second address answers from the port of the first.
        for host, port in ((HOST, 0), (self.OTHER, 0), (HOST, 0)):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind((host, port))
            self.addCleanup(sock.close)
            self.socks.append(sock)
        self.socks.pop().close()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((HOST, 0))
            asking = sock.getsockname()[1]
        for name, value in (("PORT", self.socks[0].getsockname()[1]), ("ASKING", asking), ("EVERYBODY", HOST), ("WINDOWS", True),
                            ("ANSWER_TIME", 0.2)):
            patch = mock.patch.object(dhcp, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.asked = []

    def find(self, *offers):
        """Returns the servers that are found when they answer so: pairs of a server and what makes its packet."""
        def answer():
            while True:
                try:
                    packet, place = self.socks[0].recvfrom(2000)
                except OSError:
                    return
                self.asked.append(packet)
                for server, make in offers:
                    self.socks[server].sendto(make(packet[4:8]), place)

        threading.Thread(target=answer, daemon=True).start()
        return find_servers(Connection(ipaddress.ip_network("127.0.0.0/24"), HOST, MAC, HOST))

    def test_who_answers(self):
        router, names = socket.inet_aton("192.168.1.1"), socket.inet_aton("192.0.2.1") + socket.inet_aton("192.0.2.2")
        found = self.find((0, lambda number: make_offer(number, router, names)), (1, make_offer))
        self.assertEqual(found, [Server(HOST, "192.168.1.1", ("192.0.2.1", "192.0.2.2")), Server(self.OTHER)])
        # It asked twice, as devices do: with its own MAC address, for an answer to everybody, and in a packet of the usual size.
        self.assertEqual((len(self.asked), {len(packet) for packet in self.asked}), (2, {300}))
        self.assertEqual((read_request(self.asked[0])[0], self.asked[0][10:12], self.asked[0][240:243]), (MAC, b"\x80\0", b"\x35\1\1"))

    def test_answers_that_do_not_count(self):
        self.assertEqual(self.find((0, lambda number: b"x"), (0, lambda number: make_offer(b"abcd")), (0, lambda number: make_offer(number, start=b"\1\1\6")),
                                   (1, lambda number: make_offer(number, b"abc"))), [Server(self.OTHER)])
        with mock.patch.object(dhcp, "MOST_SERVERS", 0):
            self.assertEqual(find_servers(Connection(ipaddress.ip_network("127.0.0.0/24"), HOST, MAC, HOST)), [])

    def test_a_computer_that_may_not_ask(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            # Nobody has this address, which is for examples.
            self.assertIsNone(find_servers(Connection(ipaddress.ip_network("192.0.2.0/24"), "192.0.2.7", MAC, "")), sock)

    def test_no_offer_breaks_it(self):
        luck, good = random.Random(1), make_offer(b"abcd", bytes(4), bytes(8))
        self.assertEqual(read_offer(good, b"abcd"), ("0.0.0.0", ("0.0.0.0", "0.0.0.0")))
        for _ in range(3000):
            packet = bytearray(good)
            for _ in range(luck.randint(1, 4)):
                packet[luck.randrange(240, len(packet))] = luck.randrange(256)
            read_offer(bytes(packet), b"abcd")


class TestRequests(unittest.TestCase):
    def test_what_a_device_says(self):
        for name, kind, text, system in (
            (b"Galaxy-S24", b"android-dhcp-14", "Galaxy-S24", "Android 14"),
            (b"", b"android-dhcp-8.1.0", "", "Android 8"),
            (b"Annas-iPhone", b"", "Annas-iPhone", ""),
            (b"DESKTOP-ANNA\0", b"MSFT 5.0", "DESKTOP-ANNA", "Windows"),
            ("Κινητό\n".encode("utf-8"), b"dhcpcd-9.4.1:Linux", "Κινητό", ""),
            (b"\xff\x1b[31m", b"", "\ufffd [31m", ""),
            # Names that say nothing.
            (b"localhost", b"udhcp 1.24.1", "", ""),
            (b"1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f", b"", "", ""),
        ):
            with self.subTest(name):
                self.assertEqual(read_request(make_request(name, kind)), (MAC, {"names": {"DHCP": text} if text else {}, "system": system}))

    def test_zeros_between_the_options(self):
        self.assertEqual(read_request(make_request(b"TV", before=b"\0\0\0"))[1]["names"], {"DHCP": "TV"})

    def test_other_packets(self):
        for packet in (b"", b"x" * 300, make_request(b"TV", start=b"\2\1\6"), make_request(b"TV")[:236], make_request(b"TV").replace(b"\x63\x82\x53\x63", b"abcd")):
            with self.assertRaises(ValueError):
                read_request(packet)

    def test_no_packet_breaks_it(self):
        luck, good = random.Random(1), make_request(b"Galaxy-S24", b"android-dhcp-14")
        for size in range(240, len(good)):
            self.assertEqual(read_request(good[:size])[0], MAC)
        for _ in range(3000):
            packet = bytearray(good)
            for _ in range(luck.randint(1, 8)):
                packet[luck.randrange(240, len(packet))] = luck.randrange(256)
            _, facts = read_request(bytes(packet))
            self.assertLessEqual(len(facts["names"].get("DHCP", "")), 60)


class TestListener(unittest.TestCase):
    """It listens at a free port of this computer, where nothing of the network arrives."""

    def setUp(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((HOST, 0))
            self.port = sock.getsockname()[1]
        for name, value in (("PORT", self.port), ("WINDOWS", True)):
            patch = mock.patch.object(dhcp, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.listener = Listener()
        self.addCleanup(self.listener.open, "")

    def send(self, *packets):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            for packet in packets:
                sock.sendto(packet, (HOST, self.port))
        time.sleep(0.05)

    def test_what_it_hears(self):
        self.assertEqual(self.listener.take(), {})
        self.listener.open(HOST)
        self.assertEqual(self.listener.take(), {})
        other = "00:00:5e:00:53:01"
        self.send(make_request(b"Galaxy-S24", b"android-dhcp-14"), b"x", make_request(b"TV", mac=other), b"x" * 60000, make_request(mac=other), make_request(b"Radio", mac=other))
        self.assertEqual(self.listener.take(), {MAC: {"names": {"DHCP": "Galaxy-S24"}, "system": "Android 14"}, other: {"names": {"DHCP": "Radio"}, "system": ""}})
        self.assertEqual(self.listener.take(), {})

    def test_it_reads_only_so_many_at_once(self):
        self.listener.open(HOST)
        with mock.patch.object(dhcp, "MOST", 2):
            self.send(*(make_request(b"TV", mac=f"00:00:5e:00:53:0{number}") for number in range(3)))
            self.assertEqual([len(self.listener.take()) for _ in range(3)], [2, 1, 0])

    def test_where_it_listens(self):
        self.listener.open(HOST)
        sock = self.listener.sock
        self.listener.open(HOST)
        self.assertIs(self.listener.sock, sock)
        # The port belongs to another program, such as a DHCP server.
        other = Listener()
        other.open(HOST)
        self.assertEqual((other.sock, other.take()), (None, {}))
        self.listener.open("")
        self.assertEqual((self.listener.sock, sock.fileno()), (None, -1))

    def test_an_adapter_that_is_gone(self):
        self.listener.open(HOST)
        real, self.listener.sock = self.listener.sock, mock.Mock()
        real.close()
        self.listener.sock.recv.side_effect = OSError("gone")
        self.assertEqual((self.listener.take(), self.listener.own, self.listener.sock), ({}, "", None))
        # The next scan opens it again.
        self.listener.open(HOST)
        self.send(make_request(b"TV"))
        self.assertEqual(list(self.listener.take()), [MAC])


if __name__ == "__main__":
    unittest.main()
