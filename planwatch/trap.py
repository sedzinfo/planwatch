"""Trap ports: ports of this computer that nobody has a reason to connect to, with nothing behind them.

Who connects all the same tries the ports of one device after the other, as an infected device or an intruder does, and
the window warns about it. LAN Watch on another computer checks the ports of all devices too. A trap greets its visitors,
and LAN Watch answers that, so that it counts neither as an intruder nor as a computer with open ports. Somebody who knows
this can answer too: a trap catches what tries everything, not who knows about it.
"""

import ctypes
import os
import socket
import struct
import time

from planwatch.helpers import WINDOWS

# FTP, Telnet with its other port, and the remote control of Android. Hacked devices look for these, and a computer
# hardly ever needs them for itself.
TRAPS = (21, 23, 2323, 5555)
GREETING, ANSWER = b"LAN Watch trap\r\n", b"LAN Watch\r\n"
# The seconds that a visitor has for the answer, and how many visitors can wait at once.
PATIENCE = 2
MOST = 50


def find_used_ports():
    """Returns the ports at which other programs of this computer listen.

    Windows would let a trap take away the connections of such a program. Linux does not let the trap open.
    """
    used = set()
    if not WINDOWS:
        return used
    ask = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
    # IPv4 and IPv6: how long a row is, and where it has the port and the number of the program.
    for family, size, port, program in ((socket.AF_INET, 24, 8, 20), (socket.AF_INET6, 56, 20, 52)):
        length = ctypes.c_ulong(1 << 18)
        table = ctypes.create_string_buffer(length.value)
        # 3: only the ports that wait for connections.
        if ask(table, ctypes.byref(length), False, int(family), 3, 0):
            return set(TRAPS)
        for row in range(4, 4 + struct.unpack_from("<L", table)[0] * size, size):
            if struct.unpack_from("<L", table, row + program)[0] != os.getpid():
                used.add(struct.unpack_from(">H", table, row + port)[0])
    return used


class Trap:
    """The traps of this computer. The system lets visitors in, and they wait until the window looks at them."""

    def __init__(self, ports=TRAPS):
        # The open traps by their port, and the visitors: their socket, IP address, port and how long they may take.
        self.own, self.ports, self.socks, self.visitors = "", ports, {}, []
        # The ports that visitors touched, by IP address, until all of their connections are over.
        self.touched = {}

    def open(self, own):
        """Opens the traps at an IP address of this computer, or closes them all when it is empty.

        The app calls this after every scan, so a program that needs such a port later on gets it back.
        """
        if own != self.own:
            for sock in (*self.socks.values(), *(visitor[0] for visitor in self.visitors)):
                sock.close()
            self.own, self.socks, self.visitors = own, {}, []
        used = find_used_ports() if own else ()
        for port in self.ports if own else ():
            if port in used and port in self.socks:
                self.socks.pop(port).close()
            if port in used or port in self.socks:
                continue
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            # On Windows nobody else can share the port. On Linux it can open again right after a visit.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE if WINDOWS else socket.SO_REUSEADDR, 1)
            sock.setblocking(False)
            try:
                sock.bind((own, port))
                sock.listen()
            except OSError:
                # Another program has it. On Linux only root may have the ports below 1024.
                sock.close()
            else:
                self.socks[port] = sock

    def get_ports(self):
        """Returns the trap ports that are open."""
        return sorted(self.socks)

    def let_in(self):
        """Greets the visitors that the system let in."""
        for port, sock in self.socks.items():
            while len(self.visitors) < MOST:
                try:
                    visitor, (ip, _) = sock.accept()
                except OSError:
                    # Nobody is there, or nobody any more.
                    break
                visitor.setblocking(False)
                try:
                    visitor.send(GREETING)
                except OSError:
                    pass
                self.visitors.append((visitor, ip, port, time.monotonic() + PATIENCE))

    def take(self):
        """Returns the ports that others touched since the last time, by their IP address."""
        self.let_in()
        waiting = []
        for visitor in self.visitors:
            sock, ip, port, end = visitor
            try:
                said = sock.recv(len(ANSWER))
            except BlockingIOError:
                if time.monotonic() < end:
                    waiting.append(visitor)
                    continue
                said = b""
            except OSError:
                said = b""
            sock.close()
            if said != ANSWER and ip != self.own:
                self.touched.setdefault(ip, set()).add(port)
        self.visitors = waiting
        over = set(self.touched) - {ip for _, ip, _, _ in waiting}
        return {ip: sorted(self.touched.pop(ip)) for ip in sorted(over)}
