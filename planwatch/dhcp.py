"""Hears what devices say when they join the network, and finds out who gives out the IP addresses (DHCP).

A device that joins asks for an IP address. It does not know the router yet, so its question goes to everybody, and most
devices put their name in it, also phones that answer nothing later on. The Listener only listens. find_servers() asks such
a question itself: one server answers in most networks, the router, and a second one can lead the devices through itself.
What all of them say can be made up, as the answers in identify.py, so it is cleaned and cut too.
"""

import os
import re
import select
import socket
import time
from typing import NamedTuple

from planwatch.helpers import WINDOWS, clean_text
from planwatch.identify import is_name

# The port of the servers, that of the devices that ask, and the address of everybody on the network.
PORT, ASKING = 67, 68
EVERYBODY = "255.255.255.255"
# How a question and an answer start, and what is before their options. A packet has the number of the question at byte 4,
# the MAC address of the device that asks at 28 and the options after 236: https://www.rfc-editor.org/rfc/rfc2131
QUESTION, REPLY = b"\1\1\6", b"\2\1\6"
MAGIC = b"\x63\x82\x53\x63"
# The options that are read or sent, by their number: https://www.rfc-editor.org/rfc/rfc2132
SUBNET_MASK, ROUTER, NAME_SERVERS, HOST_NAME, MESSAGE_TYPE, WISHES, VENDOR_CLASS, CLIENT, END = 1, 3, 6, 12, 53, 55, 60, 61, 255
# The message of a device that looks for a server, and the kind of its MAC address.
DISCOVER, ETHERNET = 1, 1
# The seconds that the servers have for an answer. Some look first whether the address that they offer is free.
ANSWER_TIME = 3
# How many questions are read at once, so that a device that sends them without end does not stop the window, and how many
# servers count.
MOST = 100
MOST_SERVERS = 10


class Server(NamedTuple):
    """A server that gives out IP addresses, with the router and the name servers (DNS) that it tells the devices to use."""

    ip: str
    router: str = ""
    names: tuple = ()


def read_options(packet, start):
    """Returns the options of a packet by their number. start is QUESTION or REPLY, and anything else is a ValueError."""
    if packet[:3] != start or packet[236:240] != MAGIC:
        raise ValueError("another packet")
    options, place = {}, 240
    while place + 1 < len(packet) and packet[place] != END:
        number, size = packet[place], packet[place + 1]
        if number:
            options.setdefault(number, packet[place + 2:place + 2 + size])
            place += 2 + size
        else:
            # A zero only fills up the room between two others.
            place += 1
    return options


def read_request(packet):
    """Returns the MAC address of a device that asks for an IP address, and what it says about itself: some of the facts
    that identify() returns. Anything else is a ValueError.
    """
    options = {number: value.decode("utf-8", "replace") for number, value in read_options(packet, QUESTION).items()}
    name, kind = clean_text(options.get(HOST_NAME, "")), options.get(VENDOR_CLASS, "")
    android = re.match(r"android-dhcp-(\d+)", kind)
    system = f"Android {android[1]}" if android else "Windows" if kind == "MSFT 5.0" else ""
    return packet[28:34].hex(":"), {"names": {"DHCP": name} if is_name(name) else {}, "system": system}


def read_offer(packet, number):
    """Returns the router and the name servers in the answer to a question with this number, or a ValueError."""
    options = read_options(packet, REPLY)
    if packet[4:8] != number:
        raise ValueError("the answer to another question")
    routers, names = ([socket.inet_ntoa(value[at:at + 4]) for at in range(0, len(value) - 3, 4)]
                      for value in (options.get(ROUTER, b""), options.get(NAME_SERVERS, b"")))
    return routers[0] if routers else "", tuple(names)


def find_servers(connection):
    """Returns the Servers that give out IP addresses on the network, or None when this computer can't ask.

    It asks as it did when it joined, with its own MAC address, and takes none of the addresses that they offer.
    """
    number, mac = os.urandom(4), bytes.fromhex(connection.mac.replace(":", ""))
    # The answer has to go to everybody (the bit in 0x80), as the system drops one that goes to an address that it does not
    # have. The options are: a question, who asks, and what it wants to know, which is the mask, the router and the names.
    question = (QUESTION + b"\0" + number + b"\0\0\x80" + bytes(17) + mac).ljust(236, b"\0") + MAGIC + bytes((
        MESSAGE_TYPE, 1, DISCOVER, CLIENT, 7, ETHERNET, *mac, WISHES, 3, SUBNET_MASK, ROUTER, NAME_SERVERS, END))
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            # The system itself can be at this port too.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if not WINDOWS:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, connection.adapter.encode())
            sock.bind((connection.ip if WINDOWS else "", ASKING))
        except OSError:
            # On Linux only root may.
            return None
        for _ in range(2):
            try:
                sock.sendto(question.ljust(300, b"\0"), (EVERYBODY, PORT))
            except OSError:
                return None
            end = time.monotonic() + ANSWER_TIME
            while select.select([sock], [], [], max(0, end - time.monotonic()))[0]:
                try:
                    packet, (ip, _) = sock.recvfrom(9000)
                    if len(found) < MOST_SERVERS:
                        found[ip] = Server(ip, *read_offer(packet, number))
                except (OSError, ValueError):
                    pass
    return [found[ip] for ip in sorted(found)]


class Listener:
    """Listens to the devices that join. The system keeps what they say until the window takes it."""

    def __init__(self):
        self.own, self.sock = "", None

    def open(self, own):
        """Listens on the adapter with an IP address from now on, or no more when it is empty."""
        if own == self.own:
            return
        if self.sock:
            self.sock.close()
        self.own, self.sock = own, None
        if not own:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setblocking(False)
        try:
            # What goes to everybody reaches the address of the adapter on Windows, and only the address of all on Linux.
            sock.bind((own if WINDOWS else EVERYBODY, PORT))
        except OSError:
            # On Linux only root may, and a DHCP server of this computer can have the port for itself.
            sock.close()
        else:
            self.sock = sock

    def take(self):
        """Returns what devices said since the last time, by their MAC address."""
        said = {}
        for _ in range(MOST if self.sock else 0):
            try:
                mac, facts = read_request(self.sock.recv(65535))
            except BlockingIOError:
                break
            except ValueError:
                continue
            except OSError:
                # The adapter is gone. The next scan says where to listen.
                self.open("")
                break
            if facts["names"] or facts["system"]:
                said[mac] = facts
        return said
