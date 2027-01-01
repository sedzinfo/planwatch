"""Finds the Wi-Fi networks around this computer: how strong they are, how they are protected, and who made them.

It only listens. An access point announces itself to everybody several times a second, and that is what shows. On
Windows the Wi-Fi service hands over the announcements themselves, and on Linux NetworkManager tells what is in
them. They can be made up, as the answers in identify.py, so their texts are cleaned and cut too.
"""

import ctypes
import os
import re
import shutil
import struct
import subprocess
from ctypes import c_int32, c_uint8, c_uint16, c_uint32, c_uint64
from typing import NamedTuple, Optional, Tuple

from planwatch.helpers import WINDOWS, clean_text, format_mac
from planwatch.security import HINT, INFO, WARNING

# An adapter needs up to 4 seconds to listen on every channel.
SCAN_TIME = 4

NO_ADAPTER = "This computer has no Wi-Fi adapter, so it can't see Wi-Fi networks."
TURNED_OFF = "Wi-Fi is turned off. Turn it on to see the networks. It does not have to be connected."
NOT_ALLOWED = "Windows shows Wi-Fi networks only to apps that may use the location, as the networks around you tell where " \
              "you are. In the settings, turn on \u201cLocation services\u201d and \u201cLet desktop apps access your location\u201d."

# The ways to sign in (AKM suites) of the element of an announcement that is about security (RSN).
SIGN_IN = {
    1: ("WPA2", "802.1X"), 2: ("WPA2",), 3: ("WPA2", "802.1X"), 4: ("WPA2",), 5: ("WPA2", "802.1X"), 6: ("WPA2",),
    8: ("WPA3",), 9: ("WPA3",), 11: ("WPA3", "802.1X"), 12: ("WPA3", "802.1X"), 13: ("WPA3", "802.1X"), 18: ("OWE",),
    24: ("WPA3",), 25: ("WPA3",),
}
# The order in which the words about security show.
SECURITY = ("WEP", "WPA", "WPA2", "WPA3", "OWE", "802.1X")
# The standards by their number in Windows (DOT11_PHY_TYPE).
STANDARDS = {4: "802.11a", 5: "802.11b", 6: "802.11g", 7: "Wi-Fi 4", 8: "Wi-Fi 5", 10: "Wi-Fi 6", 11: "Wi-Fi 7"}


class WifiProblem(Exception):
    """Why there are no networks to show, in words for the user."""


class AccessPoint(NamedTuple):
    """An access point, as it announces itself. A network can have several with the same name.

    The signal is in percent and the level in dBm, the frequency in MHz. security has words of SECURITY, and is empty
    when there is no password. tkip is an old encryption that it still allows. The load is how many devices are on it
    and how busy its channel is, in percent. state is "connected" or "saved" when this computer knows the network.
    """

    mac: str
    name: str = ""
    signal: int = 0
    frequency: int = 0
    security: Tuple[str, ...] = ()
    level: Optional[int] = None
    standard: str = ""
    tkip: bool = False
    wps: bool = False
    make: str = ""
    model: str = ""
    load: Optional[Tuple[int, int]] = None
    state: str = ""


class Look(NamedTuple):
    """What a look found, or the problem when there is nothing to show.

    adapters has the names of the Wi-Fi adapters of this computer by their identifier, and points the access points by
    their MAC address.
    """

    adapters: dict
    points: dict
    problem: str = ""


def get_band(frequency):
    """Returns the band of a frequency in MHz."""
    return "2.4 GHz" if frequency < 3000 else "5 GHz" if frequency < 5925 else "6 GHz"


def get_channel(frequency):
    """Returns the channel of a frequency in MHz."""
    if frequency == 2484:
        return 14
    return (frequency - (2407 if frequency < 3000 else 5000 if frequency < 5925 else 5950)) // 5


def decode_name(data):
    """Returns the name of a network, which is empty when it is hidden."""
    return clean_text(bytes(data).strip(b"\0").decode("utf-8", "replace"))


################################################################################
# What it means

def describe_security(security):
    """Returns the words about security as one text."""
    if not security:
        return "no password"
    if "OWE" in security:
        return "Enhanced Open"
    text = " and ".join(word for word in security if word != "802.1X")
    return f"{text} Enterprise" if "802.1X" in security else text


def count_neighbors(point, points):
    """Returns how many access points are on the same channel, without those of the same machine."""
    return sum(other.frequency == point.frequency and other.mac[3:14] != point.mac[3:14] for other in points)


def get_wifi_notes(point, points, owned):
    """Returns what about an access point matters for security, those notes that matter most first.

    A note is its level, a few words for the table and the whole text, as in get_notes() in security.py. points are
    all access points, and owned the MAC addresses of those that belong to a device on your network.
    """
    notes, security = [], point.security
    namesakes = [other for other in points if other.name == point.name and other.mac != point.mac] if point.name else []
    if not security and any(other.security for other in namesakes):
        notes.append((WARNING, "imitation?", "Others with this name have a password, and this one does not. It can be an "
                                             "imitation that reads what you send, so don't join it"))
    elif not security:
        notes.append((WARNING, "no password", "It has no password: anybody near can join it, and read what you send "
                                              "without encryption"))
    elif point.mac not in owned and any(other.mac in owned for other in namesakes):
        notes.append((HINT, "", "It has the name of your Wi-Fi, but this app does not see it on your network. If it is not a "
                                "repeater or an access point of yours, it can be an imitation"))
    if "WEP" in security:
        notes.append((WARNING, "WEP", "WEP is so old that its password can be found in minutes. If this is yours, choose WPA2 "
                                      "or WPA3 in the router"))
    elif "WPA" in security and not {"WPA2", "WPA3"} & set(security):
        notes.append((WARNING, "WPA", "WPA is old and weak. If this is yours, choose WPA2 or WPA3 in the router"))
    elif "WPA" in security or point.tkip:
        notes.append((HINT, "", "It still allows the old WPA, which is weaker. If this is yours, allow only WPA2 and WPA3 in "
                                "the router"))
    if point.wps:
        notes.append((HINT, "", "WPS is on: devices can join with a button or a PIN, and the PIN has been a way in for others. "
                                "If this is yours, turn WPS off in the router"))
    if "OWE" in security:
        notes.append((INFO, "", "It has no password, but it encrypts what you send"))
    if "802.1X" in security:
        notes.append((INFO, "", "Everybody signs in with a name and a password of their own, as in companies and universities"))
    if "WPA3" in security:
        notes.append((INFO, "", "WPA3 is the best protection that Wi-Fi has" + (". WPA2 is for older devices" if "WPA2" in security else "")))
    elif "WPA2" in security:
        notes.append((INFO, "", "WPA2 protects well when the password is long"))
    if not point.name:
        notes.append((INFO, "", "It hides its name, which does not protect it"))
    order = (WARNING, HINT, INFO)
    return sorted(notes, key=lambda note: order.index(note[0]))


################################################################################
# What is in an announcement

def read_elements(data):
    """Yields the elements of an announcement, as their number and content, until one that is cut."""
    place = 0
    while place + 2 <= len(data):
        number, size = data[place], data[place + 1]
        content = data[place + 2:place + 2 + size]
        if len(content) < size:
            return
        yield number, content
        place += 2 + size


def read_suites(data):
    """Returns the numbers of the ciphers and of the ways to sign in, from an element about security."""
    # The version (2 bytes) and the cipher for messages to all (4) come first, then the two lists.
    place, lists = 6, []
    for _ in range(2):
        count = int.from_bytes(data[place:place + 2], "little")
        lists.append([data[at + 3] for at in range(place + 2, min(place + 2 + 4 * count, len(data) - 3), 4)])
        place += 2 + 4 * count
    return lists


def read_wps(data):
    """Returns the values in the element about WPS, by their number."""
    values, place = {}, 0
    while place + 4 <= len(data):
        number, size = struct.unpack_from(">2H", data, place)
        values[number] = data[place + 4:place + 4 + size]
        place += 4 + size
    return values


def read_announcement(data, protected):
    """Returns what an announcement says, as fields of AccessPoint. protected is whether it asks for a password."""
    words, found = set(), {}
    for number, content in read_elements(data):
        if number == 48:
            ciphers, ways = read_suites(content)
            words.update(*(SIGN_IN.get(way, ()) for way in ways))
            found["tkip"] = found.get("tkip", False) or 2 in ciphers
            if not words:
                words.add("WPA2")
        elif number == 221 and content[:4] == b"\0\x50\xf2\x01":
            ciphers, ways = read_suites(content[4:])
            words.update(("WPA", "802.1X") if 1 in ways else ("WPA",))
            found["tkip"] = found.get("tkip", False) or 2 in ciphers
        elif number == 221 and content[:4] == b"\0\x50\xf2\x04":
            values = read_wps(content[4:])
            found["wps"] = True
            found["make"], found["model"] = (clean_text(values.get(key, b"").decode("utf-8", "replace"), 40).strip()
                                             for key in (0x1021, 0x1023))
        elif number == 11 and len(content) >= 3:
            found["load"] = int.from_bytes(content[:2], "little"), round(content[2] * 100 / 255)
    if protected and not words:
        words.add("WEP")
    found["security"] = tuple(word for word in SECURITY if word in words)
    return found


################################################################################
# Windows: wlanapi.dll. The types have fixed sizes, so that the tests can use them on Linux too.

class Ssid(ctypes.Structure):
    """DOT11_SSID: the name of a network."""
    _fields_ = [("size", c_uint32), ("name", c_uint8 * 32)]


class Adapter(ctypes.Structure):
    """WLAN_INTERFACE_INFO: a Wi-Fi adapter."""
    _fields_ = [("guid", c_uint8 * 16), ("description", c_uint16 * 256), ("state", c_uint32)]


class Announcement(ctypes.Structure):
    """WLAN_BSS_ENTRY: an access point. Its elements are further on in the same answer."""
    _fields_ = [
        ("ssid", Ssid), ("phy", c_uint32), ("mac", c_uint8 * 6), ("kind", c_uint32), ("standard", c_uint32),
        ("level", c_int32), ("signal", c_uint32), ("allowed", c_uint8), ("period", c_uint16), ("sent", c_uint64),
        ("heard", c_uint64), ("capability", c_uint16), ("frequency", c_uint32), ("rates", c_uint32),
        ("rate", c_uint16 * 126), ("elements", c_uint32), ("size", c_uint32),
    ]


class Available(ctypes.Structure):
    """WLAN_AVAILABLE_NETWORK: a network, and whether this computer knows it."""
    _fields_ = [
        ("profile", c_uint16 * 256), ("ssid", Ssid), ("kind", c_uint32), ("points", c_uint32), ("usable", c_uint32),
        ("reason", c_uint32), ("phys", c_uint32), ("phy", c_uint32 * 8), ("more", c_uint32), ("signal", c_uint32),
        ("protected", c_uint32), ("sign_in", c_uint32), ("cipher", c_uint32), ("flags", c_uint32), ("reserved", c_uint32),
    ]


def read_items(data, kind):
    """Returns the items of an answer of the Wi-Fi service, which start after two numbers, the first being how many."""
    return [kind.from_buffer_copy(data, 8 + number * ctypes.sizeof(kind)) for number in range(struct.unpack_from("<L", data)[0])]


def read_states(data):
    """Returns what this computer knows about the networks, by their name and whether they have a password."""
    states = {}
    for network in read_items(data, Available):
        place = decode_name(network.ssid.name[:network.ssid.size]), bool(network.protected)
        if network.flags & 1:
            states[place] = "connected"
        elif network.flags & 2:
            states.setdefault(place, "saved")
    return states


def read_points(data, states):
    """Returns the access points in an answer of the Wi-Fi service."""
    points = []
    for number in range(struct.unpack_from("<2L", data)[1]):
        start = 8 + number * ctypes.sizeof(Announcement)
        entry = Announcement.from_buffer_copy(data, start)
        place = start + entry.elements
        name, frequency = decode_name(entry.ssid.name[:entry.ssid.size]), entry.frequency // 1000
        # Bit 4 of the capability says that there is a password.
        found = read_announcement(data[place:place + entry.size], bool(entry.capability & 16))
        standard = STANDARDS.get(entry.standard, "")
        points.append(AccessPoint(
            format_mac(bytes(entry.mac).hex(":")), name, min(entry.signal, 100), frequency, level=entry.level,
            standard="Wi-Fi 6E" if standard == "Wi-Fi 6" and get_band(frequency) == "6 GHz" else standard,
            state=states.get((name, bool(found["security"])), "") if name else "", **found))
    return points


class WifiService:
    """The Wi-Fi service of Windows, for the time of a with block."""

    def __enter__(self):
        try:
            self.api = ctypes.WinDLL("wlanapi")
        except OSError:
            # Windows Server comes without it.
            raise WifiProblem(NO_ADAPTER) from None
        self.handle = ctypes.c_void_p()
        self.check(self.call("WlanOpenHandle", 2, None, ctypes.byref(c_uint32()), ctypes.byref(self.handle)))
        return self

    def __exit__(self, *_):
        self.call("WlanCloseHandle", self.handle, None)

    def call(self, name, *arguments):
        """Calls a function of the service. Returns its error code, which is 0 when all went well."""
        function = getattr(self.api, name)
        function.restype = c_uint32
        return function(*arguments)

    def check(self, error):
        """Says in words what an error means."""
        if error:
            raise WifiProblem({5: NOT_ALLOWED, 1062: NO_ADAPTER, 0x80342002: TURNED_OFF}.get(
                error, f"Windows could not say which networks there are (error {error:#x})."))

    def ask(self, name, *arguments, size):
        """Returns the answer of a function that makes a list, as bytes. size is that of an item, or 0 if it says its own."""
        place = ctypes.c_void_p()
        self.check(self.call(name, self.handle, *arguments, None, ctypes.byref(place)))
        try:
            first = struct.unpack("<L", ctypes.string_at(place, 4))[0]
            return ctypes.string_at(place, 8 + first * size if size else first)
        finally:
            self.api.WlanFreeMemory(place)


def find_adapters_windows():
    """Returns the names of the Wi-Fi adapters by their identifier (GUID)."""
    with WifiService() as service:
        adapters = read_items(service.ask("WlanEnumInterfaces", size=ctypes.sizeof(Adapter)), Adapter)
    names = {bytes(adapter.guid).hex(): bytes(adapter.description).decode("utf-16-le", "replace") for adapter in adapters}
    # Intel(R) Wi-Fi 6 AX200 160MHz
    return {adapter: clean_text(re.sub(r"\((?:R|TM|C)\)", "", name.split("\0")[0])) for adapter, name in names.items()}


def listen_windows(adapters, wait, fresh):
    """Returns the access points that these adapters hear, by MAC address: the one that hears it best counts."""
    guids = [ctypes.byref((c_uint8 * 16).from_buffer_copy(bytes.fromhex(adapter))) for adapter in adapters]
    with WifiService() as service:
        if fresh and 0 in [service.call("WlanScan", service.handle, guid, None, None, None) for guid in guids]:
            wait(SCAN_TIME)
        points, problems = {}, []
        for guid in guids:
            try:
                states = read_states(service.ask("WlanGetAvailableNetworkList", guid, 0, size=ctypes.sizeof(Available)))
                found = read_points(service.ask("WlanGetNetworkBssList", guid, None, 3, 0, size=0), states)
            except WifiProblem as problem:
                problems.append(problem)
                continue
            for point in found:
                other = points.get(point.mac, point)
                known = (point.state, other.state)
                state = next((state for state in ("connected", "saved") if state in known), "")
                points[point.mac] = max(other, point, key=lambda one: one.signal)._replace(state=state)
        if len(problems) == len(guids):
            raise problems[0]
        return points


################################################################################
# Linux: NetworkManager

def split_line(line):
    """Returns the fields of a line of nmcli, which writes a colon in a field as a backslash and a colon."""
    return [re.sub(r"\\(.)", r"\1", field) for field in re.findall(r"((?:\\.|[^:\\])*)(?::|$)", line)]


def run_nmcli(*arguments):
    """Returns what NetworkManager prints."""
    try:
        answer = subprocess.run(["nmcli", "-t", *arguments], check=True, capture_output=True, encoding="utf-8",
                                errors="replace", env={**os.environ, "LC_ALL": "C.UTF-8"}, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        raise WifiProblem(f"NetworkManager does not answer: {clean_text(getattr(error, 'stderr', '') or error, 200)}") from None
    return answer.stdout


def read_nmcli(fields, *arguments):
    """Returns a table of NetworkManager, as rows with these fields."""
    return [split_line(line) for line in run_nmcli("-f", fields, *arguments).splitlines()]


def find_adapters_linux():
    """Returns the names of the Wi-Fi adapters by that of their device, such as wlan0."""
    if not shutil.which("nmcli"):
        raise WifiProblem("This needs NetworkManager, with its program nmcli, which is not on this computer.")
    adapters = {}
    # Each device has a line for each fact, such as GENERAL.DEVICE:wlan0, and an empty line after them.
    for block in run_nmcli("-f", "GENERAL.DEVICE,GENERAL.TYPE,GENERAL.VENDOR,GENERAL.PRODUCT", "device", "show").split("\n\n"):
        facts = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
        if facts.get("GENERAL.TYPE") == "wifi":
            device, model = facts["GENERAL.DEVICE"], f"{facts.get('GENERAL.VENDOR', '')} {facts.get('GENERAL.PRODUCT', '')}"
            adapters[device] = clean_text(f"{device}: {model}" if model.strip() else device)
    return adapters


def listen_linux(adapters, fresh):
    """Returns the access points that these adapters, one or all of them, hear by MAC address."""
    states = {fields[0]: fields[1] for fields in read_nmcli("DEVICE,STATE", "device")}
    if all(states.get(adapter) == "unavailable" for adapter in adapters):
        raise WifiProblem(TURNED_OFF)
    saved = {fields[0] for fields in read_nmcli("NAME,TYPE", "connection") if fields[1] == "802-11-wireless"}
    points = {}
    for fields in read_nmcli("IN-USE,BSSID,SSID,FREQ,SIGNAL,SECURITY,WPA-FLAGS,RSN-FLAGS", "device", "wifi", "list",
                             *(("ifname", *adapters) if len(adapters) == 1 else ()), "--rescan", "yes" if fresh else "no"):
        used, mac, name, frequency, signal, security, *flags = fields[:8]
        words = {"WPA" if word == "WPA1" else word for word in security.split()}
        name = clean_text(name)
        point = AccessPoint(
            format_mac(mac), name, int(signal), int(frequency.split()[0]), tuple(word for word in SECURITY if word in words),
            tkip="tkip" in " ".join(flags), state="connected" if used == "*" else "saved" if name and name in saved else "")
        if point.signal >= points.get(point.mac, point).signal:
            points[point.mac] = point
    return points


def look(wait, fresh=True, chosen="all"):
    """Returns a Look: the Wi-Fi adapters of this computer, and the access points that they hear.

    With fresh the adapters listen on every channel first, which takes some seconds. Otherwise it is what the system
    knows already. chosen is the identifier of the only adapter to use. All listen when it is not there.
    wait(seconds) is time.sleep() or the like.
    """
    adapters = {}
    try:
        adapters = find_adapters_windows() if WINDOWS else find_adapters_linux()
        if not adapters:
            raise WifiProblem(NO_ADAPTER)
        used = [chosen] if chosen in adapters else list(adapters)
        return Look(adapters, listen_windows(used, wait, fresh) if WINDOWS else listen_linux(used, fresh))
    except WifiProblem as problem:
        return Look(adapters, {}, str(problem))
