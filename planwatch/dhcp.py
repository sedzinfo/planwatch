"""Hears what devices say when they join the network: the name that they tell the router, and what system they have.

A device that joins asks for an IP address (DHCP). It does not know the router yet, so its question goes to everybody,
and most devices put their name in it, also phones that answer nothing later on. This only listens. What they say can be
made up, as the answers in identify.py, so it is cleaned and cut too.
"""

import re
import socket

from planwatch.helpers import WINDOWS, clean_text
from planwatch.identify import is_name

PORT = 67
# How many questions are read at once, so that a device that sends them without end does not stop the window.
MOST = 100


def read_request(packet):
    """Returns the MAC address of a device that asks for an IP address, and what it says about itself: some of the facts
    that identify() returns. Anything else is a ValueError.
    """
    if packet[:3] != b"\1\1\6" or packet[236:240] != b"\x63\x82\x53\x63":
        raise ValueError("not a question for an IP address")
    options, place = {}, 240
    while place + 1 < len(packet) and packet[place] != 255:
        number, size = packet[place], packet[place + 1]
        if number:
            options.setdefault(number, packet[place + 2:place + 2 + size].decode("utf-8", "replace"))
            place += 2 + size
        else:
            # A zero only fills up the room between two others.
            place += 1
    name, kind = clean_text(options.get(12, "")), options.get(60, "")
    android = re.match(r"android-dhcp-(\d+)", kind)
    system = f"Android {android[1]}" if android else "Windows" if kind == "MSFT 5.0" else ""
    return packet[28:34].hex(":"), {"names": {"DHCP": name} if is_name(name) else {}, "system": system}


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
            sock.bind((own if WINDOWS else "255.255.255.255", PORT))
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
