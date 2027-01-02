"""Finds out what the devices on the network are: names, make and model, services and open ports.

It asks the devices in the ways that home devices answer: mDNS (Apple, Linux, printers, Google Cast), UPnP
(routers, TVs, media players), LLMNR (Windows, Linux), NetBIOS (Windows, network drives), the DNS server of the
router, and connections to a few dozen ports. What they answer can be made up, as anything on the network can
answer. So nothing here trusts it: texts are cleaned and cut, pages are read only from the device that answered,
only their start, and for a short time. It also asks the router which ports it opens to the internet.

Nothing leaves the local network, except the download of the makers of network cards from the IEEE.
"""

import base64
import ctypes
import hashlib
import html
import http.client
import ipaddress
import queue
import re
import select
import socket
import struct
import threading
import time
import urllib.request
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

from planwatch.helpers import WINDOWS, clean_text
from planwatch.network import run
from planwatch.security import PORTS
from planwatch.trap import ANSWER, GREETING, TRAPS

# The public lists of the makers of network cards, and how many digits of a MAC address each of them goes by.
MAKER_LISTS = {
    "oui.csv": ("https://standards-oui.ieee.org/oui/oui.csv", 6),
    "mam.csv": ("https://standards-oui.ieee.org/oui28/mam.csv", 7),
    "oui36.csv": ("https://standards-oui.ieee.org/oui36/oui36.csv", 9),
}
MAKER_AGE = 30 * 24 * 3600

# The services that devices offer by mDNS, and what each one means.
SERVICES = {
    "_googlecast._tcp": "Google Cast",
    "_airplay._tcp": "AirPlay",
    "_raop._tcp": "AirPlay sound",
    "_sonos._tcp": "Sonos",
    "_androidtvremote2._tcp": "Android TV",
    "_amzn-wplay._tcp": "Amazon Fire TV",
    "_spotify-connect._tcp": "Spotify Connect",
    "_ipp._tcp": "printing",
    "_ipps._tcp": "printing",
    "_printer._tcp": "printing",
    "_pdl-datastream._tcp": "printing",
    "_uscan._tcp": "scanning",
    "_axis-video._tcp": "camera",
    "_hap._tcp": "HomeKit",
    "_matter._tcp": "Matter",
    "_hue._tcp": "Philips Hue",
    "_shelly._tcp": "Shelly",
    "_esphomelib._tcp": "ESPHome",
    "_home-assistant._tcp": "Home Assistant",
    "_mqtt._tcp": "MQTT",
    "_companion-link._tcp": "Apple device",
    "_nearbypresence._tcp": "Android device",
    "_device-info._tcp": "device information",
    "_workstation._tcp": "computer",
    "_smb._tcp": "file sharing",
    "_afpovertcp._tcp": "file sharing (Apple)",
    "_nfs._tcp": "file sharing (NFS)",
    "_ssh._tcp": "SSH",
    "_sftp-ssh._tcp": "SFTP",
    "_rfb._tcp": "screen sharing",
    "_plexmediasvr._tcp": "Plex",
    "_http._tcp": "web page",
}
# Services whose name is that of the device, the best first. Others give a name of their own, or a number.
NAMING = (
    "_googlecast._tcp", "_airplay._tcp", "_companion-link._tcp", "_androidtvremote2._tcp", "_amzn-wplay._tcp",
    "_ipp._tcp", "_ipps._tcp", "_printer._tcp", "_pdl-datastream._tcp", "_hue._tcp", "_hap._tcp", "_raop._tcp",
    "_smb._tcp", "_workstation._tcp",
)
# What a service calls the model of its device. "ty" is the one of printers, "md" that of Google Cast.
MODEL_KEYS = ("md", "model", "am", "rpmd", "ty", "app", "board")
# The models that Linux computers and network drives give, to get an icon on a Mac.
FALSE_MODELS = ("xserve", "rackmac", "macsamba", "timecapsule")

# The kinds of records in DNS: https://www.rfc-editor.org/rfc/rfc1035, and SRV in RFC 2782. mDNS is RFC 6762, LLMNR RFC 4795.
A, PTR, TXT, SRV = 1, 12, 16, 33
MDNS = ("224.0.0.251", 5353)
LLMNR = ("224.0.0.252", 5355)
# The number, the flags and the class of a question in each of the three ways that share the format of DNS. That of
# mDNS asks for an answer that comes straight to this computer.
QUESTIONS = {"mDNS": (0, 0, 0x8001), "LLMNR": (1, 0, 1), "DNS": (1, 0x100, 1)}
SSDP = ("239.255.255.250", 1900)
SEARCH = ('M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\n'
          "ST: {}\r\n\r\n")
# The question for all names of a computer (0x21): the name "*", in the coding of NetBIOS. https://www.rfc-editor.org/rfc/rfc1002
NETBIOS = struct.pack(">6H", 1, 0, 1, 0, 0, 0) + b"\x20CK" + b"A" * 30 + b"\0" + struct.pack(">2H", 0x21, 1)
# What a router calls itself in UPnP.
GATEWAYS = ("urn:schemas-upnp-org:device:InternetGatewayDevice:1", "urn:schemas-upnp-org:device:InternetGatewayDevice:2")
# The kinds of SSH keys, the best first.
KEYS = ("ssh-ed25519", "ecdsa-sha2-nistp256", "ssh-rsa")
# The most that is read of a page, in bytes.
LARGEST = 256 * 1024
WINSOCK = ctypes.WinDLL("ws2_32") if WINDOWS else None


################################################################################
# The makers of network cards

class Makers:
    """The makers of network cards by the first digits of a MAC address, from the lists of the IEEE."""

    def __init__(self, folder):
        self.folder = folder
        self.names = {}

    def read(self):
        """Reads the lists that are in the folder."""
        names = {}
        for name, (_, digits) in MAKER_LISTS.items():
            file = self.folder / name
            if file.exists():
                names.update(read_makers(file.read_text(encoding="utf-8", errors="replace"), digits))
        self.names = names

    def update(self):
        """Downloads the lists that are missing or a month old, and reads them. Without internet the old ones stay."""
        for name, (address, _) in MAKER_LISTS.items():
            file = self.folder / name
            if file.exists() and time.time() - file.stat().st_mtime < MAKER_AGE:
                continue
            try:
                request = urllib.request.Request(address, headers={"User-Agent": "planwatch"})
                with urllib.request.urlopen(request, timeout=60) as answer:
                    data = answer.read()
                if data.startswith(b"Registry,"):
                    self.folder.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(data)
            except (OSError, http.client.HTTPException):
                pass
        self.read()
        return bool(self.names)

    def find(self, mac):
        """Returns the maker of the network card with a MAC address, or an empty text."""
        digits = mac.replace(":", "").upper()
        # The longest first: a small maker has a part of a block that is under the name of the IEEE itself.
        return next((self.names[digits[:size]] for size in (9, 7, 6) if digits[:size] in self.names), "")


def read_makers(text, digits):
    """Returns the makers in a list of the IEEE by the first digits of a MAC address."""
    # MA-L,3C846A,"Name, Inc.",address: the name in quotes when it has a comma.
    rows = re.findall(r'^MA-[LMS],([0-9A-F]{%d}),(?:"((?:[^"]|"")*)"|([^,\r\n]*))' % digits, text, re.M)
    return {start: clean_text((quoted or plain).replace('""', '"')) for start, quoted, plain in rows
            if (quoted or plain) != "IEEE Registration Authority"}


def is_private(mac):
    """Returns whether the device made up its MAC address itself, as phones and new laptops do for privacy."""
    return bool(int(mac[1], 16) & 2)


################################################################################
# Many questions at once

def run_together(function, items, workers=64, seconds=20):
    """Returns what a function returns for each item, by item.

    It runs for many items at once. An item for which it fails, or takes too long, is left out: some devices
    answer slowly, and some never. The threads do not keep the app open when it closes.
    """
    todo = queue.SimpleQueue()
    for item in items:
        todo.put(item)
    results = {}

    def work():
        while True:
            try:
                item = todo.get_nowait()
            except queue.Empty:
                return
            try:
                results[item] = function(item)
            except (OSError, ValueError, LookupError, http.client.HTTPException, ElementTree.ParseError):
                pass

    threads = [threading.Thread(target=work, daemon=True) for _ in range(min(workers, todo.qsize()))]
    for thread in threads:
        thread.start()
    end = time.monotonic() + seconds
    for thread in threads:
        thread.join(max(0, end - time.monotonic()))
    return dict(results)


def open_socket(own):
    """Returns a socket for questions to all devices, which go out through the adapter with an IP address."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((own, 0))
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(own))
    # No router passes them on.
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
    return sock


def ask_all(own, questions, seconds, rounds=2):
    """Sends questions, as pairs of a packet and an address, and yields the answers: pairs of a packet and an IP address.

    They go out more than once, as a packet can get lost.
    """
    with open_socket(own) as sock:
        for _ in range(rounds):
            for packet, address in questions:
                try:
                    sock.sendto(packet, address)
                except OSError:
                    pass
            end = time.monotonic() + seconds / rounds
            while time.monotonic() < end:
                if select.select([sock], [], [], max(0, end - time.monotonic()))[0]:
                    try:
                        packet, (ip, _) = sock.recvfrom(9000)
                    except OSError:
                        # Windows tells here that a device has nothing at that port.
                        continue
                    yield packet, ip


################################################################################
# mDNS: the names and the services that devices announce themselves

def build_dns_query(name, kind, way="mDNS"):
    """Returns a question for what a name has of a kind, in one of the ways of QUESTIONS."""
    number, flags, klass = QUESTIONS[way]
    labels = b"".join(bytes([len(label)]) + label for label in name.encode().split(b"."))
    return struct.pack(">6H", number, flags, 1, 0, 0, 0) + labels + b"\0" + struct.pack(">2H", kind, klass)


def get_reverse_names(ips):
    """Returns the IP addresses by the names under which DNS has them, such as 20.1.168.192.in-addr.arpa."""
    return {".".join(reversed(ip.split("."))) + ".in-addr.arpa": ip for ip in ips}


def read_dns_name(packet, at):
    """Returns the name at a place of a DNS packet, and the place after it."""
    labels = []
    after = None
    first = at
    while packet[at]:
        size = packet[at]
        if size < 64:
            labels.append(packet[at + 1:at + 1 + size].decode("utf-8", "replace"))
            at += 1 + size
        else:
            # The rest of the name stands earlier in the packet. Each time earlier than before, or a packet
            # made for it would keep this going for ever.
            after = after or at + 2
            at = (size & 63) * 256 + packet[at + 1]
            if at >= first:
                raise ValueError("a name that does not end")
            first = at
    return ".".join(labels), after or at + 1


def read_txt(data):
    """Returns the pairs in a TXT record, such as md=Chromecast, by key in small letters."""
    pairs = {}
    at = 0
    while at < len(data):
        key, equals, value = data[at + 1:at + 1 + data[at]].partition(b"=")
        if equals:
            pairs.setdefault(key.decode("ascii", "replace").lower(), clean_text(value.decode("utf-8", "replace")))
        at += 1 + data[at]
    return pairs


def read_dns_records(packet):
    """Returns the records of a DNS answer as (name, kind, value), up to where the packet is damaged."""
    records = []
    try:
        questions, *counts = struct.unpack(">4H", packet[4:12])
        at = 12
        for _ in range(questions):
            at = read_dns_name(packet, at)[1] + 4
        for _ in range(sum(counts)):
            name, at = read_dns_name(packet, at)
            kind, size = struct.unpack(">H6xH", packet[at:at + 10])
            at += 10
            if kind == PTR:
                records.append((name, kind, read_dns_name(packet, at)[0]))
            elif kind == SRV:
                records.append((name, kind, read_dns_name(packet, at + 6)[0]))
            elif kind == TXT:
                records.append((name, kind, read_txt(packet[at:at + size])))
            elif kind == A and size == 4:
                records.append((name, kind, socket.inet_ntoa(packet[at:at + 4])))
            at += size
    except (IndexError, ValueError, struct.error, OSError):
        pass
    return records


def add_mdns_answer(said, records, source, reverse):
    """Adds the records of an answer to what the devices said, by IP address.

    reverse has the IP addresses by the questions for their names. source is the IP address that answered: it
    speaks for another device only if it gives the address of that one.
    """
    wanted = set(reverse.values())
    addresses = {name.lower(): value for name, kind, value in records if kind == A and value in wanted}
    targets = {name.lower(): value.lower() for name, kind, value in records if kind == SRV}
    texts = {name.lower(): value for name, kind, value in records if kind == TXT}
    for name, kind, value in records:
        name = name.lower()
        if kind != PTR:
            continue
        if name in reverse:
            said.setdefault(reverse[name], {"host": "", "services": {}})["host"] = clean_text(
                re.sub(r"\.local\.?$", "", value, flags=re.I))
        service = name[:-len(".local")] if name.endswith(".local") else ""
        if service in SERVICES:
            ip = addresses.get(targets.get(value.lower()), source)
            if ip in wanted:
                instance = clean_text(value[:-len(name) - 1]) if value.lower().endswith("." + name) else ""
                services = said.setdefault(ip, {"host": "", "services": {}})["services"]
                services[service] = (instance, texts.get(value.lower(), {}))


def ask_mdns(own, ips):
    """Returns the names and the services that devices announce themselves, by IP address."""
    reverse = get_reverse_names(ips)
    questions = []
    for question, ip in reverse.items():
        packet = build_dns_query(question, PTR)
        questions += [(packet, (ip, MDNS[1])), (packet, MDNS)]
    questions += [(build_dns_query(service + ".local", PTR), MDNS) for service in SERVICES]
    said = {}
    for packet, source in ask_all(own, questions, seconds=4):
        add_mdns_answer(said, read_dns_records(packet), source, reverse)
    return said


def is_name(text):
    """Returns whether a text can be a name: not one with a long number that a program made up, such as a UUID.

    Nor one that says nothing, or that Android makes up anew each time, such as Android_TQ4B7ZKM.
    """
    return bool(text) and not re.search(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}|[0-9a-f]{24}", text, re.I) \
        and not re.match(r"(localhost|Android(_[0-9A-Z]{8}|-\d+)?)$", text)


def read_mdns(said):
    """Returns the name, the model and the services in what a device said by mDNS."""
    services = said["services"]
    name = ""
    for service in NAMING:
        instance, pairs = services.get(service, ("", {}))
        # Google Cast and Fire TV have their name in the record, AirPlay sound has it after a number.
        name = pairs.get("fn") or pairs.get("n") or instance.rpartition("@")[2]
        # raspberrypi [b8:27:eb:12:34:56]
        name = re.sub(r"\s*\[[0-9A-Fa-f:]{17}\]$", "", name)
        if is_name(name):
            break
    models = [pairs[key] for key in MODEL_KEYS for _, pairs in services.values() if pairs.get(key)]
    model = next((model for model in models if not model.lower().startswith(FALSE_MODELS)), "")
    return name, model, sorted(services)


################################################################################
# UPnP: what devices say about themselves on a page

def fetch(ip, port, path="/", method="GET", body=None, headers=None):
    """Returns the status, the headers and the start of a page of a device."""
    link = http.client.HTTPConnection(ip, port, timeout=3)
    try:
        link.request(method, path, body=body, headers={"User-Agent": "planwatch", **(headers or {})})
        answer = link.getresponse()
        data = b""
        end = time.monotonic() + 5
        while len(data) < LARGEST and time.monotonic() < end:
            part = answer.read1(LARGEST - len(data))
            if not part:
                break
            data += part
        return answer.status, answer.headers, data
    finally:
        link.close()


def read_xml(data):
    """Returns the root of an XML page. One with definitions of its own is refused: they can fill the memory."""
    # A zero byte: another coding, in which the two words would not be found.
    if b"\0" in data or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("an XML page that is not as devices send it")
    root = ElementTree.fromstring(data)
    for element in root.iter():
        element.tag = element.tag.rpartition("}")[2]
    return root


def ask_ssdp(own, kinds=("upnp:rootdevice", "ssdp:all")):
    """Returns where devices of some kinds have their UPnP pages, as pairs of an IP address and the address of the page."""
    questions = [(SEARCH.format(kind).encode(), SSDP) for kind in kinds]
    places = set()
    for packet, ip in ask_all(own, questions, seconds=4):
        place = re.search(rb"^location:\s*(\S+)", packet, re.I | re.M)
        # No more than a few of each: a device could send addresses without end.
        if place and sum(ip == other for other, _ in places) < 4:
            places.add((ip, place[1].decode("ascii", "replace")))
    return places


def read_description(place):
    """Returns what a device says about itself on its UPnP page."""
    ip, address = place
    parts = urlsplit(address)
    if parts.scheme != "http" or parts.hostname != ip:
        raise ValueError("a page that is not on the device itself")
    path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
    root = read_xml(fetch(ip, parts.port or 80, path)[2])
    device = root.find(".//device")
    said = {child.tag: clean_text(child.text or "") for child in device if not len(child)} if device is not None else {}
    said["types"] = [clean_text(element.text or "") for element in root.iter("deviceType")]
    said["controls"] = []
    for service in root.iter("service"):
        kind = service.findtext("serviceType") or ""
        if re.search(r":WAN(IP|PPP)Connection:\d+$", kind):
            said["controls"].append((kind, urljoin(address, service.findtext("controlURL") or "")))
    return said


def merge_descriptions(pages):
    """Returns the name, make, model and types of a device from its UPnP pages."""
    def first(key):
        return next((page[key] for page in pages if page.get(key)), "")

    model = first("modelName")
    number = first("modelNumber")
    if number and number.lower() not in model.lower():
        model = clean_text(f"{model} {number}")
    name = first("friendlyName")
    # "UPNP IGD" is what a router calls its UPnP, not a name.
    if re.search(r"\bIGD\b|internet ?gateway ?device", name, re.I):
        name = ""
    return name, first("manufacturer"), model, sorted({kind for page in pages for kind in page["types"]})


################################################################################
# The ports that the router opens to the internet by UPnP

def call_router(ip, control, kind, action, **values):
    """Returns the values that a UPnP action of the router gives back."""
    parts = urlsplit(control)
    if parts.scheme != "http" or parts.hostname != ip:
        raise ValueError("a control address that is not on the router itself")
    fields = "".join(f"<{name}>{html.escape(str(value))}</{name}>" for name, value in values.items())
    body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{html.escape(kind)}">{fields}</u:{action}></s:Body></s:Envelope>')
    status, _, data = fetch(ip, parts.port or 80, parts.path or "/", "POST", body.encode(), {
        "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{kind}#{action}"'})
    if status != 200:
        raise ValueError(f"the router answers {status}")
    return {element.tag: clean_text(element.text or "") for element in read_xml(data).iter()
            if element.tag.startswith("New")}


def read_mappings(ip, controls):
    """Returns the ports that programs and devices had the router open to the internet by UPnP."""
    mappings = []
    for kind, control in controls[:4]:
        # The list ends with an error. A router that never ends it must not keep this going for ever.
        for number in range(100):
            try:
                row = call_router(ip, control, kind, "GetGenericPortMappingEntry", NewPortMappingIndex=number)
            except (OSError, ValueError, http.client.HTTPException, ElementTree.ParseError):
                break
            mapping = {
                "protocol": row.get("NewProtocol", ""), "outside": row.get("NewExternalPort", ""),
                "ip": row.get("NewInternalClient", ""), "port": row.get("NewInternalPort", ""),
                "text": row.get("NewPortMappingDescription", ""),
            }
            if row.get("NewEnabled") != "0" and mapping not in mappings:
                mappings.append(mapping)
    return mappings


def find_mappings(connection):
    """Returns the ports that the router opens to the internet, or None when it does not say."""
    places = [place for place in ask_ssdp(connection.ip, GATEWAYS) if place[0] == connection.gateway]
    controls = [control for page in run_together(read_description, places, seconds=12).values() for control in page["controls"]]
    return read_mappings(connection.gateway, controls) if controls else None


################################################################################
# LLMNR, NetBIOS and DNS: the names of computers, and those that the router knows

def ask_llmnr(own, ips):
    """Returns the names of the computers that speak LLMNR, as Windows and many Linux systems do, by IP address."""
    reverse = get_reverse_names(ips)
    names = {}
    for packet, source in ask_all(own, [(build_dns_query(name, PTR, "LLMNR"), LLMNR) for name in reverse], seconds=3):
        for name, kind, value in read_dns_records(packet):
            # A computer answers only for itself.
            if kind == PTR and reverse.get(name.lower()) == source:
                names[source] = clean_text(value)
    return names


def read_netbios(packet):
    """Returns the name of a computer in an answer of NetBIOS, or an empty text."""
    try:
        # The list comes after the header (12 bytes), the name that was asked for (34) and what it is (10).
        at = 12 + 34 + 10
        for number in range(packet[at]):
            row = packet[at + 1 + number * 18:at + 19 + number * 18]
            # The name of the computer itself: kind 0, and not that of a group.
            if len(row) == 18 and row[15] == 0 and not row[16] & 0x80:
                return clean_text(row[:15].decode("ascii", "replace"))
    except IndexError:
        pass
    return ""


def ask_netbios(own, ips):
    """Returns the names of Windows computers and network drives, by IP address."""
    names = {}
    for packet, ip in ask_all(own, [(NETBIOS, (ip, 137)) for ip in ips], seconds=3):
        name = read_netbios(packet)
        if name and ip in ips:
            names[ip] = name
    return names


def ask_dns(own, servers, ips):
    """Returns the names that the router, or another DNS server on the network, has for IP addresses.

    It does not ask the DNS server that this computer uses: that one can be on the internet, and what is on your
    network is none of its business.
    """
    reverse = get_reverse_names(ips)
    questions = [(build_dns_query(name, PTR, "DNS"), (server, 53)) for server in servers for name in reverse]
    names = {}
    for packet, source in ask_all(own, questions, seconds=2):
        for name, kind, value in read_dns_records(packet) if source in servers else ():
            # Phone.lan is Phone.
            value = re.sub(r"\.(lan|local|home|home\.arpa|localdomain|internal|fritz\.box)\.?$", "", value if kind == PTR else "", flags=re.I)
            # Some routers give the address again as the name.
            if name.lower() in reverse and value and not re.match(r"[\d.-]+$|.*\.in-addr\.arpa", value):
                names.setdefault(reverse[name.lower()], clean_text(value))
    return names


################################################################################
# The open ports

def connect(sock, place):
    """Connects to a port. A closed one is a ConnectionRefusedError at once, and no answer another OSError.

    Windows asks a closed port three times, which takes two seconds, and this tells it not to.
    """
    sock.settimeout(1.5)
    if WINDOWS:
        # SIO_TCP_INITIAL_RTO: the usual time to wait for an answer, and no second question.
        options = struct.pack("<HBx", 0xFFFF, 0xFE)
        WINSOCK.WSAIoctl(ctypes.c_void_p(sock.fileno()), ctypes.c_ulong(0x98000011), options, len(options), None, 0,
                         ctypes.byref(ctypes.c_ulong()), None, None)
    sock.connect(place)


def check_port(place):
    """Returns what an open port says by itself, such as the version of SSH, or None for a closed one.

    A trap port of LAN Watch on another computer counts as closed. A port that does not answer is an OSError.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            connect(sock, place)
        except ConnectionRefusedError:
            return None
        if place[1] not in (22, *TRAPS):
            return ""
        try:
            sock.settimeout(3)
            greeting = sock.recv(200)
            if greeting == GREETING:
                sock.sendall(ANSWER)
                return None
        except OSError:
            return ""
        return clean_text(greeting.decode("utf-8", "replace").strip().split("\n")[0]) if place[1] in (21, 22) else ""


def check_ports(ips):
    """Returns what the ports of devices say, by IP address and port. Those that do not answer are left out.

    They are asked once more first, as the first question can wake up a device that sleeps.
    """
    places = [(ip, port) for ip in ips for port in PORTS]
    answers = run_together(check_port, places, 128, 20)
    return {**answers, **run_together(check_port, [place for place in places if place not in answers], 128, 20)}


def ask_ssh_key(ip):
    """Returns the kind and the fingerprint of the key by which a computer with SSH proves who it is, or an empty text."""
    answer = run("ssh-keyscan", "-T", "3", "-t", "ed25519,ecdsa,rsa", ip)
    # 192.168.1.31 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA...
    keys = dict(re.findall(r"^[^#\s]\S* (\S+) ([\w+/=]+)", answer, re.M))
    kind = next((kind for kind in KEYS if kind in keys), "")
    # The fingerprint as SSH itself shows it.
    return f"{kind} SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(keys[kind])).digest()).decode().rstrip("=") \
        if kind else ""


def read_web_page(place):
    """Returns the title of the web page of a device, or what its login window says."""
    ip, port = place
    path = "/"
    for _ in range(3):
        status, headers, data = fetch(ip, port, path)
        target = urlsplit(urljoin(f"http://{ip}:{port}{path}", headers.get("Location", "")))
        # Follows it only to another page of the same device.
        if status not in (301, 302, 303, 307, 308) or target.scheme != "http" or target.hostname != ip \
                or (target.port or 80) != port:
            break
        path = (target.path or "/") + ("?" + target.query if target.query else "")
    title = re.search(rb"<title[^>]*>(.*?)</title", data, re.I | re.S)
    login = re.search(r'realm="([^"]+)"', headers.get("WWW-Authenticate", ""))
    return clean_text(html.unescape(title[1].decode("utf-8", "replace"))) if title else clean_text(login[1]) if login else ""


################################################################################
# All of it

def identify(connection, devices, checked):
    """Finds out what devices are, from their IP addresses by MAC address.

    checked has the MAC addresses of those whose ports it checks. It connects to no port of the others, except for the
    UPnP pages. Returns what it found by MAC address.
    """
    # What is sent to an address outside the range goes to the router, so nothing can be asked there.
    ips = [ip for addresses in devices.values() for ip in addresses if ipaddress.ip_address(ip) in connection.network]
    found = ask_devices(connection, ips, [ip for mac in checked for ip in devices[mac] if ip in ips])
    result = {}
    for mac, addresses in devices.items():
        outside = not set(addresses) & set(ips)
        facts = result[mac] = {"names": {}, "make": "", "model": "", "system": "", "services": [], "types": [], "ports": None,
                               "page": "", "key": "", "outside": outside, "silent": False}
        if mac in connection.cards:
            facts["names"]["system"] = clean_text(socket.gethostname())
        for ip in addresses:
            add_answers(facts, ip, found)
        if mac in checked and not outside:
            add_ports(facts, addresses, found["ports"])
    return result


def run_jobs(jobs, seconds):
    """Runs functions at the same time. Returns what each one returned by its name, or nothing for one that failed or took
    too long."""
    done = run_together(lambda name: jobs[name](), jobs, seconds=seconds)
    return {name: done.get(name, {}) for name in jobs}


def ask_devices(connection, ips, checked):
    """Asks devices in all the ways. Returns the answers by the way, and in each by IP address, or by IP address and port or page.

    checked has the IP addresses of those whose ports it checks.
    """
    own = connection.ip
    found = run_jobs({
        "mdns": lambda: ask_mdns(own, ips),
        "places": lambda: ask_ssdp(own),
        "llmnr": lambda: ask_llmnr(own, ips),
        "netbios": lambda: ask_netbios(own, ips),
        "ports": lambda: check_ports(checked),
    }, seconds=45)
    # These answers tell whom to ask more: who has a page, a name server or a key.
    places = [place for place in found["places"] if place[0] in ips or place[0] == connection.gateway]
    open_ports = [place for place, greeting in found["ports"].items() if greeting is not None]
    servers = {connection.gateway, *(ip for ip, port in open_ports if port == 53)} - {"", own}
    return {**found, **run_jobs({
        "dns": lambda: ask_dns(own, servers, ips),
        "pages": lambda: run_together(read_description, places, seconds=12),
        "titles": lambda: run_together(read_web_page, [place for place in open_ports if place[1] in (80, 8080)], seconds=12),
        "keys": lambda: run_together(ask_ssh_key, [ip for ip, port in open_ports if port == 22], seconds=12),
    }, seconds=15)}


def add_answers(facts, ip, found):
    """Adds what a device answered at one of its IP addresses to the facts about it. What an address before this one said stays."""
    said = found["mdns"].get(ip, {"host": "", "services": {}})
    name, model, services = read_mdns(said)
    upnp_name, make, upnp_model, types = merge_descriptions(
        [page for (place, _), page in sorted(found["pages"].items()) if place == ip])
    names = {"mDNS": name, "UPnP": upnp_name, "host": said["host"], "LLMNR": found["llmnr"].get(ip, ""),
             "NetBIOS": found["netbios"].get(ip, ""), "DNS": found["dns"].get(ip, "")}
    for source, text in names.items():
        if is_name(text):
            facts["names"].setdefault(source, text)
    facts["make"] = facts["make"] or make
    facts["model"] = facts["model"] or upnp_model or model
    if "_nearbypresence._tcp" in services or re.match(r"Android(_|-\d|$)", said["host"]):
        facts["system"] = "Android"
    facts["services"] = sorted({*facts["services"], *services})
    facts["types"] = sorted({*facts["types"], *types})
    facts["page"] = facts["page"] or next(
        (title for (place, _), title in sorted(found["titles"].items()) if place == ip and title), "")
    facts["key"] = facts["key"] or found["keys"].get(ip, "")


def add_ports(facts, addresses, answers):
    """Adds the open ports of a device to the facts about it, with what each one said."""
    # Whether no port answers, not even to say that it is closed.
    facts["silent"] = not any(ip in addresses for ip, _ in answers)
    facts["ports"] = {str(port): greeting for ip in addresses for (place, port), greeting in sorted(answers.items())
                      if place == ip and greeting is not None}
    if list(facts["ports"]) == ["6668"]:
        # The gadgets that the app Smart Life controls, of many makers, say nothing but have this port.
        facts["make"] = facts["make"] or "Tuya"


def guess_kind(facts, maker, private):
    """Returns what sort of device it is, as far as its services, its ports and its maker tell, or an empty text."""
    services = set(facts.get("services", ()))
    ports = set(facts.get("ports") or ())
    names = facts.get("names", {})
    model = facts.get("model", "")
    system = facts.get("system", "")
    words = " ".join([facts.get("make", ""), model, facts.get("page", ""), maker, *names.values()]).lower()
    computer = {"_workstation._tcp", "_ssh._tcp", "_sftp-ssh._tcp"} & services or "22" in ports or "LLMNR" in names
    renderer = any("MediaRenderer" in kind for kind in facts.get("types", ()))
    rules = (
        ("Camera", "554" in ports or "_axis-video._tcp" in services
         or re.search(r"\b(ip ?cam\w*|camera|hikvision|dahua|reolink|dvr|nvr|netcam|dcs-\d\w*|ds-2\w+)\b", words)),
        ("Printer", not computer and ({"_ipp._tcp", "_ipps._tcp", "_printer._tcp", "_pdl-datastream._tcp"} & services
                                      or {"9100", "515"} & ports)),
        ("Phone or tablet", "62078" in ports or re.search(r"\bi(phone|pad)\b", words)),
        ("Network drive", re.search(r"synology|qnap|western digital|diskstation|\bnas\b", words)),
        ("Raspberry Pi", "raspberry pi" in words),
        ("Computer", re.match(r"(Mac|iMac)", model) or "NetBIOS" in names or "_workstation._tcp" in services
         or "3389" in ports or "445" in ports or system == "Windows"),
        ("Game console", re.search(r"nintendo|sony interactive|playstation|xbox", words)),
        ("TV or speaker", renderer or {"_googlecast._tcp", "_airplay._tcp", "_raop._tcp", "_sonos._tcp",
                                       "_androidtvremote2._tcp", "_amzn-wplay._tcp"} & services),
        ("Smart home", {"_hap._tcp", "_matter._tcp", "_hue._tcp", "_shelly._tcp", "_esphomelib._tcp"} & services
         or re.search(r"espressif|tuya|shelly|sonoff|signify|philips lighting", words)),
        ("Phone or tablet", system.startswith("Android")),
        ("Computer", computer),
        ("Access point?", facts.get("outside")),
        ("Phone or tablet?", private),
    )
    return next((kind for kind, fits in rules if fits), "")
