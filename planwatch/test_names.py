"""Tests of the check of name servers (DNS), which use no network: the answers are made up. Run them with
`python -m unittest planwatch.test_names` in the top folder of the repository."""

import contextlib
import io
import ipaddress
import socket
import threading
import unittest
import urllib.error
from unittest import mock

from planwatch import names
from planwatch.dhcp import Server
from planwatch.names import NAMES, Answer, ask_server, ask_trusted, check_addresses, check_names, find_right_address, prove_site, prove_stun
from planwatch.network import Connection
from planwatch.test_identify import make_answer, make_name, make_record

HOST, ROUTER = "127.0.0.1", "192.168.1.1"
CONNECTION = Connection(ipaddress.ip_network("192.168.1.0/24"), "192.168.1.11", "04:7c:16:00:00:0c", ROUTER)
SITE, RIGHT, FALSE = "www.paypal.com", "192.0.2.10", "203.0.113.66"


def make_dns_answer(*ips, name=SITE):
    """Returns the answer of a name server, which starts with the other name that many sites have."""
    return make_answer(make_record(name, 5, make_name("other.example")), *(make_record("other.example", 1, socket.inet_aton(ip)) for ip in ips))


class TestNames(unittest.TestCase):
    def prove(self, **answers):
        """Lets a site be at some addresses only, and an address that is not given answer nothing."""
        def is_there(ip, name):
            answer = answers[name.split(".")[1]]
            if ip not in answer:
                raise ConnectionRefusedError
            return True

        return mock.patch.dict(names.NAMES, dict.fromkeys(NAMES, is_there))

    def test_an_address_that_is_right(self):
        with self.prove(paypal=[RIGHT]), mock.patch.object(names, "ask_trusted") as trusted:
            self.assertEqual(find_right_address((RIGHT, SITE)), "")
        # Nobody on the internet was asked.
        trusted.assert_not_called()

    def test_an_address_that_is_false(self):
        with self.prove(paypal=[RIGHT]), mock.patch.object(names, "ask_trusted", lambda name: [RIGHT, "192.0.2.11"]):
            self.assertEqual(find_right_address((FALSE, SITE)), RIGHT)

    def test_when_nobody_can_tell(self):
        for there, trusted in (
            # The site is down everywhere, and the address is one of its own but does not answer.
            ([], [RIGHT]), ([], [FALSE]),
            # It is one of its own, and only the others answer now.
            ([RIGHT], [RIGHT, FALSE]),
            # The address of the trusted one does not answer either.
            (["192.0.2.11"], [RIGHT, "192.0.2.11"]),
        ):
            with self.subTest(trusted), self.prove(paypal=there), mock.patch.object(names, "ask_trusted", lambda name, ips=trusted: ips), \
                    self.assertRaises(ValueError):
                find_right_address((FALSE, SITE))
        with self.prove(paypal=[]), mock.patch.object(names, "ask_trusted", side_effect=OSError), self.assertRaises(OSError):
            find_right_address((FALSE, SITE))

    def test_an_address_that_fails_only_once(self):
        answers = iter((False, True, True))
        with mock.patch.dict(names.NAMES, {SITE: lambda ip, name: next(answers)}), \
                mock.patch.object(names, "ask_trusted", lambda name: [RIGHT]), self.assertRaises(ValueError):
            find_right_address((FALSE, SITE))

    def test_what_a_name_server_says(self):
        answers = [(make_dns_answer(FALSE), "192.168.1.66"), (b"x", ROUTER), (make_dns_answer(), ROUTER), (make_dns_answer(RIGHT, FALSE), ROUTER)]
        with mock.patch.object(names, "ask_all", return_value=answers) as asked:
            self.assertEqual(ask_server("192.168.1.11", ROUTER, SITE), RIGHT)
            asked.return_value = answers[:3]
            self.assertEqual(ask_server("192.168.1.11", ROUTER, SITE), "")
        (packet, place), = asked.call_args[0][1]
        self.assertEqual((place, make_name(SITE) in packet), ((ROUTER, 53), True))

    def test_the_servers_on_the_internet(self):
        asked = []

        def answer(request, timeout):
            asked.append(request.full_url)
            if "1.1.1.1" in request.full_url:
                raise urllib.error.URLError("no way")
            self.assertIn(make_name(SITE), request.data)
            return contextlib.closing(io.BytesIO(make_dns_answer(RIGHT)))

        with mock.patch.object(names.urllib.request, "urlopen", answer):
            self.assertEqual(ask_trusted(SITE), [RIGHT])
        self.assertEqual(asked, ["https://1.1.1.1/dns-query", "https://8.8.8.8/dns-query"])
        with mock.patch.object(names.urllib.request, "urlopen", side_effect=OSError), self.assertRaises(OSError):
            ask_trusted(SITE)

    def test_all_names_of_all_servers(self):
        given = {name: f"192.0.2.{number}" for number, name in enumerate(NAMES)}
        mine = {**given, SITE: FALSE}

        def resolve(name, port, family):
            if name == "www.amazon.com":
                raise socket.gaierror
            return [(family, 0, 0, "", (mine[name], 0))]

        def find(pair):
            ip, name = pair
            if name == "login.live.com":
                raise OSError("no internet")
            return "" if ip == given[name] else given[name]

        # The first server blocks a name, and does not know another one.
        blocked = {"www.amazon.com": "0.0.0.0", "accounts.google.com": ""}
        with mock.patch.object(names, "ask_server", lambda own, server, name: blocked.get(name, given[name])), \
                mock.patch.object(names.socket, "getaddrinfo", resolve), mock.patch.object(names, "find_right_address", find):
            answers = check_names("192.168.1.11", [ROUTER])
        self.assertEqual(answers, [
            Answer("", "accounts.google.com", given["accounts.google.com"]), Answer("", "stun.l.google.com", given["stun.l.google.com"]),
            Answer("", SITE, FALSE, given[SITE]), Answer(ROUTER, "stun.l.google.com", given["stun.l.google.com"]), Answer(ROUTER, SITE, given[SITE])])

    def test_which_servers_are_asked(self):
        many = tuple(f"192.0.2.{number}" for number in range(10, 30))
        for found, asked in (
            (None, [ROUTER]), ([], [ROUTER]), ([Server(ROUTER, ROUTER)], [ROUTER]),
            ([Server(ROUTER, ROUTER, ("192.168.1.53",)), Server("192.168.1.66", "", ("192.0.2.1", "192.168.1.53"))], ["192.0.2.1", "192.168.1.53"]),
            ([Server(ROUTER, ROUTER, many)], list(many[:names.MOST_SERVERS])),
        ):
            with self.subTest(found), mock.patch.object(names, "find_servers", lambda connection, found=found: found), \
                    mock.patch.object(names, "check_names", lambda own, servers: servers):
                self.assertEqual(check_addresses(CONNECTION), (found, asked))

    def test_who_has_no_certificate_is_no_site(self):
        with socket.create_server((HOST, 0)) as server:
            def answer():
                link, _ = server.accept()
                link.recv(1000)
                link.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
                link.close()

            threading.Thread(target=answer, daemon=True).start()
            port, real = server.getsockname()[1], socket.create_connection
            with mock.patch.object(names.socket, "create_connection", lambda place, timeout: real((HOST, port), timeout)), \
                    self.assertRaises(OSError):
                prove_site(HOST, SITE)

    def test_a_stun_server(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
            server.bind((HOST, 0))
            port, real = server.getsockname()[1], socket.socket
            right = True

            def answer():
                while True:
                    try:
                        packet, place = server.recvfrom(100)
                    except OSError:
                        return
                    server.sendto(b"\1\1\0\0" + (packet[4:20] if right else bytes(16)) + b"more", place)

            class Client(real):
                def sendto(self, packet, place):
                    return super().sendto(packet, (HOST, port))

            threading.Thread(target=answer, daemon=True).start()
            with mock.patch.object(names.socket, "socket", Client):
                self.assertTrue(prove_stun(HOST, "stun.l.google.com"))
                right = False
                self.assertFalse(prove_stun(HOST, "stun.l.google.com"))


if __name__ == "__main__":
    unittest.main()
