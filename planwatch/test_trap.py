"""Tests of the trap ports, at free ports of this computer only. Run them with
`python -m unittest planwatch.test_trap` in the top folder of the repository."""

import socket
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from planwatch import identify, trap
from planwatch.helpers import WINDOWS
from planwatch.trap import ANSWER, GREETING, TRAPS, Trap, find_used_ports

# This computer, and two addresses that it has too, which stand for other devices.
HOST, VISITOR, OTHER = "127.0.0.1", "127.0.0.2", "127.0.0.3"


def find_free_ports(count):
    """Returns ports at which nothing listens."""
    socks = [socket.create_server((HOST, 0)) for _ in range(count)]
    ports = [sock.getsockname()[1] for sock in socks]
    for sock in socks:
        sock.close()
    return ports


class TestTrap(unittest.TestCase):
    def setUp(self):
        self.ports = find_free_ports(2)
        self.trap = Trap(self.ports)
        self.addCleanup(self.trap.open, "")

    def visit(self, ip, port):
        """Connects to a trap from an address."""
        link = socket.create_connection((HOST, port), timeout=5, source_address=(ip, 0))
        self.addCleanup(link.close)
        return link

    def wait(self, seconds=5):
        """Returns who touched a trap, as soon as somebody did, or nothing after a while."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            touched = self.trap.take()
            if touched:
                return touched
            time.sleep(0.01)
        return {}

    def test_who_connects_has_touched_a_trap(self):
        self.trap.open(HOST)
        self.assertEqual((self.trap.get_ports(), self.trap.take()), (sorted(self.ports), {}))
        link = self.visit(VISITOR, self.ports[0])
        self.trap.take()
        self.assertEqual(link.recv(100), GREETING)
        link.close()
        self.assertEqual(self.wait(), {VISITOR: [self.ports[0]]})
        # It is told once.
        self.assertEqual(self.trap.take(), {})

    def test_who_connects_to_several_is_told_once(self):
        self.trap.open(HOST)
        first, second = (self.visit(VISITOR, port) for port in self.ports)
        self.visit(OTHER, self.ports[0]).close()
        first.close()
        # The second connection is still open.
        self.assertEqual(self.wait(), {OTHER: [self.ports[0]]})
        second.close()
        self.assertEqual(self.wait(), {VISITOR: sorted(self.ports)})

    def test_who_says_nothing_has_only_a_moment(self):
        with mock.patch.object(trap, "PATIENCE", 0.1):
            self.trap.open(HOST)
            link = self.visit(VISITOR, self.ports[0])
            self.assertEqual(self.wait(), {VISITOR: [self.ports[0]]})
            self.assertEqual((link.recv(100), link.recv(100)), (GREETING, b""))

    def test_lan_watch_on_another_computer_does_not_count(self):
        self.trap.open(HOST)
        link = self.visit(VISITOR, self.ports[0])
        self.trap.take()
        link.sendall(ANSWER)
        self.assertEqual(self.wait(0.3), {})
        # Nor does this computer itself.
        self.visit(HOST, self.ports[0]).close()
        self.assertEqual((self.wait(0.3), self.trap.visitors), ({}, []))

    def test_the_check_of_the_ports_takes_a_trap_for_closed(self):
        self.trap.open(HOST)
        answers = []
        with mock.patch.object(identify, "TRAPS", self.ports):
            worker = threading.Thread(target=lambda: answers.append(identify.check_port((HOST, self.ports[0]))))
            worker.start()
            while worker.is_alive():
                self.trap.take()
                time.sleep(0.01)
        self.assertEqual(answers, [None])

    def test_a_crowd_waits_outside(self):
        with mock.patch.object(trap, "MOST", 2):
            self.trap.open(HOST)
            links = [self.visit(VISITOR, self.ports[0]) for _ in range(5)]
            self.trap.take()
            self.assertEqual(len(self.trap.visitors), 2)
            for link in links:
                link.close()
            self.assertEqual(self.wait(), {VISITOR: [self.ports[0]]})

    def test_where_the_traps_are(self):
        self.trap.open(HOST)
        socks = list(self.trap.socks.values())
        self.trap.open(HOST)
        self.assertEqual(list(self.trap.socks.values()), socks)
        # Another address of this computer, and then none.
        self.trap.open(OTHER)
        self.assertEqual([sock.getsockname()[0] for sock in self.trap.socks.values()], [OTHER] * 2)
        self.assertEqual([sock.fileno() for sock in socks], [-1] * 2)
        self.trap.open("")
        self.assertEqual(self.trap.get_ports(), [])
        with self.assertRaises(OSError):
            self.visit(VISITOR, self.ports[0])

    def test_another_program_keeps_its_port(self):
        taken, free = self.ports
        with socket.create_server((HOST, taken)):
            self.trap.open(HOST)
            self.assertEqual(self.trap.get_ports(), [free])
        self.trap.open(HOST)
        self.assertEqual(self.trap.get_ports(), sorted(self.ports))
        # A program that starts later gets it back at the next scan.
        with mock.patch.object(trap, "find_used_ports", lambda: {free}):
            self.trap.open(HOST)
        self.assertEqual(self.trap.get_ports(), [taken])

    @unittest.skipUnless(WINDOWS, "Linux does not let two programs have one port")
    def test_the_ports_of_other_programs(self):
        code = "import socket; sock = socket.create_server(('', 0)); print(sock.getsockname()[1], flush=True); input()"
        with socket.create_server((HOST, 0)) as sock, subprocess.Popen(
                [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as other:
            port = int(other.stdout.readline())
            used = find_used_ports()
            own = sock.getsockname()[1]
            other.stdin.write("\n")
        # Those of this program itself don't count.
        self.assertEqual((port in used, own in used), (True, False))

    def test_the_traps_are_ports_that_are_checked(self):
        self.assertLessEqual(set(TRAPS), set(identify.PORTS))


if __name__ == "__main__":
    unittest.main()
