"""Finds the network of this computer and the devices that are on it, on Windows and on Linux.

To find the devices, an empty packet goes to every address of the network, so that the system asks who has it
(ARP), and the answers are in a table of the system. A device that answers no ping answers this too, and it
needs no sudo and no administrator. This comes from lan_watch.py of shell_scripts.
"""

import ipaddress
import re
import socket
import subprocess
import time
from pathlib import Path
from typing import NamedTuple

from planwatch.helpers import WINDOWS, format_mac

# The seconds that the answers to a scan take: the system asks three times, a second apart.
ANSWER_TIME = 4
# An address where nothing is. Connecting to it sends nothing: it only makes the system choose an adapter.
NOWHERE = "192.0.2.1"
MAC = r"(?<![0-9A-Fa-f-])(?:[0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f-])"
# These stand for all devices, and for none.
NO_MACS = ("ff:ff:ff:ff:ff:ff", "00:00:00:00:00:00")


class Connection(NamedTuple):
    """The network that this computer is on. mac and gateway are empty when they are not known.

    cards has the MAC addresses of all network cards of this computer, as its Wi-Fi can be on the network next
    to the cable.
    """

    network: ipaddress.IPv4Network
    ip: str
    mac: str
    gateway: str
    cards: tuple = ()


def run(*command):
    """Returns what a program of the system prints, without a window for it on Windows."""
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
    result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, check=False, timeout=30, **flags)
    return result.stdout.decode("ascii", "replace")


# The words that these programs print depend on the language of the system, the numbers do not.

def read_ipconfig(text, own):
    """Returns the mask and the MAC address of the adapter with an IP address, from ipconfig /all."""
    place = re.search(r"(?<![\d.])" + re.escape(own) + r"(?![\d.])", text)
    if not place:
        return "", ""
    # The mask is the next address after this computer's own, and the MAC address the last one before it.
    mask = re.search(r"\d+\.\d+\.\d+\.\d+", text[place.end():])
    macs = re.findall(MAC, text[:place.start()])
    return mask[0] if mask else "", format_mac(macs[-1]) if macs else ""


def read_route_print(text, own):
    """Returns the router that an adapter uses, from route print."""
    row = re.search(r"\b0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)\s+" + re.escape(own) + r"\s", text)
    return row[1] if row else ""


def read_ip_addr(text, own):
    """Returns the mask of an IP address, from ip addr."""
    mask = re.search(r"(?<![\d.])" + re.escape(own) + r"/(\d+)", text)
    return mask[1] if mask else ""


def read_ip_route(text):
    """Returns the router and the adapter that lead to an address, from ip route get."""
    gateway = re.search(r"\bvia (\d+\.\d+\.\d+\.\d+)", text)
    adapter = re.search(r"\bdev (\S+)", text)
    return gateway[1] if gateway else "", adapter[1] if adapter else ""


def find_connection():
    """Returns the network of the adapter that leads to the internet, or None without one.

    The address of a VPN has no network around it, and one larger than a /20 takes too long to scan.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect((NOWHERE, 9))
        except OSError:
            return None
        own = probe.getsockname()[0]
    if WINDOWS:
        text = run("ipconfig", "/all")
        mask, mac = read_ipconfig(text, own)
        cards = [format_mac(card) for card in re.findall(MAC, text)]
        gateway = read_route_print(run("route", "-4", "print", "0.0.0.0"), own)
    else:
        mask = read_ip_addr(run("ip", "-4", "addr"), own)
        gateway, adapter = read_ip_route(run("ip", "-4", "route", "get", NOWHERE))
        addresses = {file.parent.name: file.read_text(encoding="ascii").strip().lower()
                     for file in Path("/sys/class/net").glob("*/address")}
        mac, cards = addresses.get(adapter, ""), addresses.values()
    try:
        network = ipaddress.ip_network(f"{own}/{mask}", strict=False)
    except ValueError:
        return None
    if not 20 <= network.prefixlen <= 30:
        return None
    return Connection(network, own, mac, gateway, tuple(sorted({mac, *cards} - {"", *NO_MACS})))


def read_arp(text):
    """Returns the pairs of IP and MAC addresses in what arp -a of Windows prints."""
    return [(ip, format_mac(mac)) for ip, mac in re.findall(r"(\d+\.\d+\.\d+\.\d+)\s+(" + MAC + ")", text)]


def read_proc_arp(text):
    """Returns the pairs of IP and MAC addresses in /proc/net/arp of Linux."""
    rows = [line.split() for line in text.splitlines()[1:]]
    # 0x0: asked, but no answer.
    return [(row[0], format_mac(row[3])) for row in rows if len(row) > 3 and row[2] != "0x0"]


def read_table():
    """Returns the IP and MAC addresses of the devices that the system knows, in pairs."""
    if WINDOWS:
        return read_arp(run("arp", "-a"))
    return read_proc_arp(Path("/proc/net/arp").read_text(encoding="ascii"))


def scan(connection, wait=time.sleep, rounds=1):
    """Returns the devices on the network now, with this computer: their IP addresses by MAC address.

    A device that saves power can miss one round of questions, and seldom misses three.
    """
    hosts = [str(host) for host in connection.network.hosts()]
    found = {connection.mac: {connection.ip}} if connection.mac else {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        # In parts, as Windows keeps no more than 256 devices in its table.
        for start in [*range(0, len(hosts), 254)] * rounds:
            for host in hosts[start:start + 254]:
                try:
                    sender.sendto(b"", (host, 9))
                except OSError:
                    pass
            wait(ANSWER_TIME)
            for ip, mac in read_table():
                if mac not in NO_MACS and ipaddress.ip_address(ip) in connection.network:
                    found.setdefault(mac, set()).add(ip)
    return {mac: sorted(ips, key=ipaddress.ip_address) for mac, ips in found.items()}


def look(wait=time.sleep, rounds=1):
    """Returns the network of this computer and the devices on it, or None without a network to watch."""
    connection = find_connection()
    return (connection, scan(connection, wait, rounds)) if connection else None
