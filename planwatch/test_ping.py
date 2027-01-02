"""Tests of the pings, with made-up devices and with this computer, which answers itself without a network. Run them with
`python -m unittest planwatch.test_ping` in the top folder of the repository."""

import socket
import struct
import threading
import time
import unittest
from unittest import mock

from planwatch import ping as ping_module
from planwatch.helpers import WINDOWS
from planwatch.ping import ANSWER_TIME, DATA, TRIES, WORKERS, ask_linux, ask_windows, ping, ping_all

# The number of the address is larger than the largest one with a sign.
TV, PRINTER, PHONE = "192.168.1.220", "192.168.1.25", "192.168.1.15"


def send_echo(handle, target, data, size, options, reply, length, wait):
    """Answers as Windows does: the TV answers, the printer can't be reached, and the phone is silent."""
    count, problem, milliseconds = {TV: (1, 0, 4), PRINTER: (1, 11003, 0)}.get(socket.inet_ntoa(struct.pack("<L", target)), (0, 0, 0))
    struct.pack_into("<LLL", reply, 0, target, problem, milliseconds)
    return count


class FakeSocket:
    """A socket of Linux that pings. The answer comes after 30 ms, or never."""

    made = []
    silent = False

    def __init__(self, *kind):
        self.kind, self.sent, self.closed = kind, [], False
        self.made.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True

    def settimeout(self, seconds):
        self.seconds = seconds

    def connect(self, address):
        self.address = address

    def send(self, packet):
        self.sent.append(packet)

    def recv(self, _):
        if self.silent:
            raise socket.timeout("timed out")
        time.sleep(0.03)
        return b""


class TestPing(unittest.TestCase):
    def test_windows_says_how_long_it_took(self):
        library = mock.Mock(**{"IcmpCreateFile.return_value": 7, "IcmpSendEcho.side_effect": send_echo})
        with mock.patch.object(ping_module.ctypes, "WinDLL", lambda _: library, create=True):
            self.assertEqual(ask_windows(TV), 4)
            # That a device can't be reached is an answer too, but not one of the device.
            for address in (PRINTER, PHONE):
                with self.subTest(address), self.assertRaises(OSError):
                    ask_windows(address)
        self.assertEqual(library.IcmpSendEcho.call_args.args[-1], ANSWER_TIME * 1000)
        self.assertEqual((library.IcmpCreateFile.call_count, library.IcmpCloseHandle.call_count), (3, 3))

    def test_linux_waits_for_the_answer(self):
        FakeSocket.made = []
        with mock.patch.object(ping_module.socket, "socket", FakeSocket):
            self.assertTrue(30 <= ask_linux(TV) < ANSWER_TIME * 1000)
            with mock.patch.object(FakeSocket, "silent", True), self.assertRaises(OSError):
                ask_linux(PHONE)
        asker, other = FakeSocket.made
        self.assertEqual((asker.kind, asker.address, asker.seconds), ((socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP), (TV, 0), ANSWER_TIME))
        self.assertEqual(asker.sent, [bytes([8]) + bytes(7) + DATA])
        self.assertTrue(asker.closed and other.closed)

    def ping(self, *answers):
        """Pings a device that takes so long to answer. Returns what ping() says, and how often it asked."""
        with mock.patch.object(ping_module, "ask_windows" if WINDOWS else "ask_linux", side_effect=answers) as ask:
            return ping(TV), ask.call_count

    def test_the_fastest_answer_counts(self):
        # A phone has to wake up first.
        self.assertEqual(self.ping(195.7, 3.9, 4.2), (3, TRIES))
        self.assertEqual(self.ping(0.4, 0.3, 0.6), (0, TRIES))

    def test_an_answer_that_is_missing(self):
        # One of them gets lost now and then, also on the way to a device with a cable.
        for answers in ([TimeoutError(), 12, 14], [12, TimeoutError(), 14], [14, 12, TimeoutError()], [12, TimeoutError(), TimeoutError()]):
            with self.subTest(answers):
                self.assertEqual(self.ping(*answers), (12, TRIES))
        with mock.patch.object(ping_module, "ask_windows" if WINDOWS else "ask_linux", side_effect=TimeoutError) as ask:
            self.assertRaises(OSError, ping, PHONE)
        # A silent device is not asked a third time, as each question takes a second.
        self.assertEqual(ask.call_count, 2)

    def test_only_a_few_devices_at_once(self):
        asked, busy, most, lock = [], set(), [], threading.Lock()

        def ask(address):
            with lock:
                asked.append(address)
                busy.add(address)
                most.append(len(busy))
            time.sleep(0.01)
            with lock:
                busy.discard(address)
            if address == PHONE:
                raise TimeoutError
            return 7

        addresses = [f"192.168.1.{number}" for number in range(10, 30)]
        with mock.patch.object(ping_module, "ping", ask):
            self.assertEqual(ping_all(addresses), dict.fromkeys(set(addresses) - {PHONE}, 7))
        self.assertEqual((sorted(asked), max(most)), (addresses, WORKERS))
        self.assertEqual(ping_all([]), {})

    def test_this_computer_answers_itself(self):
        try:
            milliseconds = ping("127.0.0.1")
        except PermissionError:
            self.skipTest("only root may ping on this Linux")
        self.assertLess(milliseconds, ANSWER_TIME * 1000)


if __name__ == "__main__":
    unittest.main()
