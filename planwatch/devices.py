"""The devices that were seen, which of them you trust, and what happened: the list, its file and the history.

Nothing here opens a window or uses the network, so all of it can be tested with made-up scans.
"""

import csv
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from planwatch.helpers import format_length, format_moment, join_model, write_file
from planwatch.identify import KEYS, guess_kind, is_name, is_private
from planwatch.security import INFO, PORTS, describe_port, get_notes, summarize

NEW, TRUSTED, UNTRUSTED = "new", "trusted", "untrusted"
TRUST = {NEW: "New", TRUSTED: "Trusted", UNTRUSTED: "Not trusted"}

# The seconds after which a device that a scan does not find counts as gone: a phone that saves power can miss
# two scans a minute apart. When the scans are further apart, it is gone at the first that does not find it.
GONE = 200
# The seconds that a device that you do not trust has to be away before its return is worth a warning.
AWAY = 600
# For so many seconds after the very first scan, new devices do not open a warning: they are all new then.
LEARN = 300
# The names that a device can have, the best first. "system" is this computer's own. NetBIOS cuts a name after 15 letters.
SOURCES = ("system", "mDNS", "UPnP", "host", "LLMNR", "NetBIOS", "DHCP", "DNS")
# The names that tell whether a device is still the same one. The router keeps the one of DNS for the MAC address, whoever
# has that now, and a device can have several UPnP pages, each with a name of its own.
OWN_NAMES = ("mDNS", "host", "LLMNR", "NetBIOS", "DHCP")
# The events that open a warning. They are red in the history.
ALARMS = ("risky port opened", "opened to the internet", "trap touched", "device changed", "second DHCP server",
          "DHCP changed", "false address", "new access point")
# A device that always says something else gets no more warnings than this at a time, and no more of it is kept.
MOST_ALARMS = 20
# When the history is larger than this, in bytes, only its newest half stays. The log file is never cut.
LARGEST_HISTORY = 1_000_000
# The columns of the log file.
LOG = ("time", "event", "name", "ip", "mac", "manufacturer", "model", "type", "trust", "note")


@dataclass
class Device:
    """A network card that was seen. Most devices have one, a computer with a cable and Wi-Fi has two."""

    mac: str
    trust: str = NEW
    # The name that the user gave it.
    label: str = ""
    # The IP addresses it has now, or had when it was last there, and those before, the newest first.
    ips: list = field(default_factory=list)
    earlier: list = field(default_factory=list)
    first: float = 0
    last: float = 0
    # What identify() and others found out, and when its ports were checked.
    facts: dict = field(default_factory=dict)
    checked: float = 0
    # The ports that were ever open.
    opened: list = field(default_factory=list)
    # What it ever said about itself, by who or what said it. See get_marks().
    marks: dict = field(default_factory=dict)
    # The warnings that wait for an answer, by what they are about, and those that the user found to be all right.
    alarms: dict = field(default_factory=dict)
    accepted: list = field(default_factory=list)

    def get_name(self):
        """Returns the name that the user gave it, else the best that it has itself, else an empty text."""
        names = self.facts.get("names", {})
        return self.label or next((names[source] for source in SOURCES if names.get(source)), "")

    def add_facts(self, facts, now):
        """Takes in what identify() found, or a part of it that came in another way.

        What was not found this time stays, as a device can be asleep.
        """
        old = self.facts
        asleep = facts.get("ports") is None or facts["silent"] and bool(old.get("ports"))
        system, before = facts.get("system", ""), old.get("system", "")
        self.facts = {
            "names": {**old.get("names", {}), **facts.get("names", {})},
            "make": facts.get("make") or old.get("make", ""),
            "model": facts.get("model") or old.get("model", ""),
            # "Android 14" says more than "Android".
            "system": before if before.startswith(system) else system,
            "services": facts.get("services") or old.get("services", []),
            "types": facts.get("types") or old.get("types", []),
            "ports": old.get("ports") if asleep else facts["ports"],
            "silent": old.get("silent", False) if asleep else facts["silent"],
            "outside": facts.get("outside", old.get("outside", False)),
            "page": facts.get("page") or old.get("page", ""),
            "key": facts.get("key") or old.get("key", ""),
        }
        if not asleep:
            self.checked = now


class Event(NamedTuple):
    """Something that happened, such as "new device", with the device and a note as a text."""

    when: str
    what: str
    text: str


def find_router(connection, found):
    """Returns the MAC address of the router in what a scan found, or an empty text when it did not answer."""
    return next((mac for mac, ips in found.items() if connection.gateway in ips), "")


class Sighting(NamedTuple):
    """What a scan means: whether this is a network to watch, the devices to warn about, those that are new or back
    after a while, and, when the router has a MAC address that is not known to be yours, the one before and this one."""

    home: bool
    warn: list
    back: tuple = ()
    router: tuple = ()


def read_texts(value):
    """Returns the texts in a list of the file."""
    return [text for text in value if isinstance(text, str)] if isinstance(value, list) else []


def read_pairs(value):
    """Returns the pairs of texts in a dictionary of the file."""
    if not isinstance(value, dict):
        return {}
    return {key: text for key, text in value.items() if isinstance(text, str)}


def read_groups(value, kind):
    """Returns the values of one kind, lists or dictionaries, in a dictionary of the file."""
    return {key: group for key, group in value.items() if isinstance(group, kind)} if isinstance(value, dict) else {}


def read_number(value):
    """Returns a number of the file, or 0."""
    return value if type(value) in (int, float) else 0


def read_device(mac, data):
    """Returns a device of the file. What has the wrong type, as after an edit by hand, is left out."""
    facts = data.get("facts") if isinstance(data.get("facts"), dict) else {}
    ports = facts.get("ports")
    return Device(
        mac=mac,
        trust=data["trust"] if isinstance(data.get("trust"), str) and data["trust"] in TRUST else NEW,
        label=data["label"] if isinstance(data.get("label"), str) else "",
        ips=read_texts(data.get("ips")),
        earlier=read_texts(data.get("earlier")),
        first=read_number(data.get("first")),
        last=read_number(data.get("last")),
        facts={
            # An older version of the app can have kept what is no name.
            "names": {source: name for source, name in read_pairs(facts.get("names")).items() if is_name(name)},
            **{key: facts[key] if isinstance(facts.get(key), str) else "" for key in ("make", "model", "system", "page", "key")},
            **{key: read_texts(facts.get(key)) for key in ("services", "types")},
            "ports": {port: text for port, text in read_pairs(ports).items() if port.isascii() and port.isdigit()}
            if isinstance(ports, dict) else None,
            **{key: facts.get(key) is True for key in ("silent", "outside")},
        },
        checked=read_number(data.get("checked")),
        opened=read_texts(data.get("opened")),
        marks={kind: read_texts(texts) for kind, texts in read_groups(data.get("marks"), list).items()},
        alarms=read_pairs(data.get("alarms")),
        accepted=read_texts(data.get("accepted")),
    )


def get_marks(facts):
    """Returns what a device said about itself that stays the same, by who or what said it.

    These are its names, its system without the version, and its SSH key.
    """
    marks = {}
    for source, name in facts.get("names", {}).items():
        if source in ("mDNS", "host"):
            # A device gets such a number when another one has its name already: raspberrypi-2, Living Room TV (2).
            name = re.sub(r"(-\d{1,2}| \(\d{1,2}\))$", "", name)
        if source in OWN_NAMES and name:
            marks[source] = name
    if facts.get("system"):
        marks["system"] = facts["system"].split()[0]
    kind, _, key = facts.get("key", "").partition(" ")
    if key:
        marks[kind] = key
    return marks


def read_lan_watch(path):
    """Returns the MAC addresses in the list of lan_watch.py, the script that this app grew out of."""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    macs = re.findall(r"^[ \t]*((?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2})\b", text, re.M | re.I)
    return [mac.lower().replace("-", ":") for mac in macs]


def quote_cell(text):
    """Returns a text for a cell of a spreadsheet, where a name such as =A1 must not become a formula."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def is_log(path):
    """Returns whether a file can be the log: a new one, an empty one, or one that this app began."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as file:
            return file.readline().strip() in ("", ",".join(LOG))
    except FileNotFoundError:
        return True
    except OSError:
        return False


class Registry:
    """The devices, the settings and the history, with the files they are kept in.

    makers finds the maker of a network card by its MAC address. Without a folder nothing is written.
    """

    def __init__(self, folder, makers):
        self.folder = folder
        self.makers = makers
        self.devices = {}
        self.settings = {}
        # The MAC addresses of the routers of your networks. The one that was there last is at the end.
        self.routers = []
        # Those that were there in place of your router, until you say that they are yours, and when each was last there.
        self.strangers = {}
        # The servers that gave out IP addresses at the first check (DHCP), by the MAC address of the router, and then by
        # their IP address: what each one told the devices.
        self.servers = {}
        # The access points with the name of your Wi-Fi: by this name, and then by MAC address, whether it was there from the
        # start ("seen"), you said that it is yours ("mine"), or it was not there before ("strange").
        self.wifi = {}
        # When the first scan was, or 0 before it.
        self.created = 0
        # The ports that the router opens to the internet, or None when it does not say.
        self.mappings = None
        # The network cards of this computer and the router, by MAC address, as the last scan found them.
        self.own, self.router = (), ""
        # When each device was last there, by a clock that does not jump when Windows sets a wrong time, the devices that are
        # there, and the milliseconds that those took to answer a ping, by MAC address.
        self.seen = {}
        self.online = set()
        self.pings = {}
        # The devices with a warning that no window showed yet, and what checks found to be all right, by MAC address and
        # by the name of the check.
        self.alarmed = []
        self.remarks = {}
        self.history = []
        # The rows that are not in the log file yet, as another program can keep it closed for others.
        self.unwritten = []
        if folder:
            self.load()

    ############################################################################
    # The files

    def load(self):
        """Reads the files. A list that can't be read is kept under another name, and a new one starts."""
        file = self.folder / "devices.json"
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not a list of devices")
        except FileNotFoundError:
            # The devices that you trusted in lan_watch.py stay trusted here.
            for mac in read_lan_watch(self.folder.parent / "lan_watch" / "trusted.txt"):
                self.devices[mac] = Device(mac, TRUSTED)
            data = {}
        except (OSError, ValueError, RecursionError):
            try:
                file.replace(file.with_name(f"devices-damaged-{time.strftime('%Y%m%d-%H%M%S')}.json"))
            except OSError:
                pass
            data = {}
        devices = data.get("devices")
        for mac, values in (devices if isinstance(devices, dict) else {}).items():
            if re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac) and isinstance(values, dict):
                self.devices[mac] = read_device(mac, values)
        settings = data.get("settings") if isinstance(data.get("settings"), dict) else {}
        kinds = {"theme": str, "log": str, "adapter": str, "view": str, "ports": bool, "traps": bool, "wifi": bool,
                 "addresses": bool, "told": bool, "every": int}
        self.settings = {name: value for name, value in settings.items() if type(value) is kinds.get(name)}
        self.routers = read_texts(data.get("routers"))
        self.servers, self.wifi = ({name: read_pairs(group) for name, group in read_groups(data.get(key), dict).items()}
                                   for key in ("servers", "wifi"))
        self.created = read_number(data.get("created"))
        try:
            lines = (self.folder / "history.txt").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        # 2027-01-01 12:41:03  new device: raspberrypi  192.168.1.31  d8:3a:dd:60:71:b2
        for line in lines:
            parts = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)  ([^:]+)(?:: (.*))?$", line)
            if parts:
                self.history.append(Event(parts[1], parts[2], parts[3] or ""))

    def save(self):
        """Writes the list and the settings. Returns whether that went well."""
        if not self.folder:
            return True
        data = {
            "created": self.created, "settings": self.settings, "routers": self.routers, "servers": self.servers,
            "wifi": self.wifi,
            "devices": {device.mac: {key: value for key, value in vars(device).items() if key != "mac"}
                        for device in self.devices.values()},
        }
        try:
            write_file(self.folder / "devices.json", json.dumps(data, indent=1, ensure_ascii=False))
        except OSError:
            return False
        return True

    def record(self, what, device=None, note="", now=None, log_only=False):
        """Adds something that happened to the history, and to the log file when there is one."""
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
        event = Event(when, what, "  ".join(part for part in (self.get_line(device) if device else "", note) if part))
        if not log_only:
            self.history.append(event)
            self.write_history(event)
        if self.settings.get("log"):
            texts = self.describe(device) if device else {}
            row = [texts.get(name, "") for name in ("name", "ip", "mac", "maker", "model", "kind", "trust")]
            self.unwritten = [*self.unwritten, [when, what, *map(quote_cell, row), quote_cell(note)]][-10000:]
            self.write_log()

    def write_history(self, event):
        """Adds a line to the file of the history."""
        if not self.folder:
            return
        file = self.folder / "history.txt"

        def get_text(event):
            return f"{event.when}  {event.what}" + (f": {event.text}" if event.text else "") + "\n"

        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if file.exists() and file.stat().st_size > LARGEST_HISTORY:
                self.history = self.history[len(self.history) // 2:]
                write_file(file, "".join(map(get_text, self.history)))
            else:
                with open(file, "a", encoding="utf-8") as lines:
                    lines.write(get_text(event))
        except OSError:
            pass

    def write_log(self):
        """Writes the rows that wait to the log file. Returns whether they are all there, as Excel can hold the file."""
        if not self.unwritten or not self.settings.get("log"):
            return True
        path = Path(self.settings["log"])
        try:
            fresh = not path.exists() or not path.stat().st_size
            # The mark at the start of a UTF-8 file tells Excel how to read names that are not in Latin letters.
            with open(path, "a", encoding="utf-8-sig" if fresh else "utf-8", newline="") as file:
                csv.writer(file).writerows([LOG, *self.unwritten] if fresh else self.unwritten)
        except OSError:
            return False
        self.unwritten = []
        return True

    def set_log(self, path):
        """Starts a log file, or ends it with an empty path."""
        if not path:
            self.record("log ended", log_only=True)
        self.settings["log"] = str(path)
        if path:
            self.record("log started", log_only=True)
            # The log begins with what is there, so that it can be read on its own.
            for mac in sorted(self.online):
                self.record("online", self.devices[mac], log_only=True)
        self.save()

    ############################################################################
    # The scans

    def see(self, connection, found, now=None, clock=None):
        """Takes in a scan: the network, and the IP addresses of the devices on it by MAC address.

        now is the time and clock the seconds of a clock that never jumps. Returns a Sighting.
        """
        now = time.time() if now is None else now
        clock = time.monotonic() if clock is None else clock
        router = find_router(connection, found)
        own = {connection.mac, *connection.cards}
        others = [mac for mac in found if mac not in own]
        known = [mac for mac in others if mac in self.devices]
        changed = ()
        if not self.created:
            self.created = now
        learning = now - self.created < LEARN
        if not learning and router not in self.routers and others and (router or not known):
            # A router that is not known. With less than half of the devices known, it is the network of
            # somebody else, as with a laptop. Else it is yours with another router, or one that poses as it.
            if 2 * len(known) < len(others):
                self.lose_network(now, clock)
                return Sighting(False, [])
            if self.routers:
                changed = self.see_stranger(connection.gateway, router, now, clock)
        if learning or not self.routers or router in self.routers:
            self.accept_router(router)
        self.own, self.router = own, router

        # After a start, or after the network was gone, every device comes back: only the log file has those rows.
        again = not self.online
        back = [mac for mac, ips in found.items() if self.see_device(mac, ips, again, now, clock)]
        for mac in sorted(self.online - set(found)):
            if clock - self.seen[mac] >= GONE:
                self.online.discard(mac)
                self.record("offline", self.devices[mac], now=now)
        warn = [mac for mac in back if self.needs_look(mac) and not learning]
        return Sighting(True, warn, tuple(back), changed)

    def see_stranger(self, gateway, router, now, clock):
        """Takes in that another router is there in place of yours. Returns the MAC addresses of both, yours first, if that is
        worth a warning, and otherwise an empty tuple."""
        # One warning while it is there, and another one each time that it is back after a while.
        again = router not in self.strangers or router != self.router and clock - self.strangers[router] >= AWAY
        self.strangers[router] = clock
        if not again:
            return ()
        self.record("router changed", note=f"{gateway} was {self.routers[-1]}, and now it is {router}", now=now)
        return self.routers[-1], router

    def see_device(self, mac, ips, again, now, clock):
        """Takes in that a device is there, at these IP addresses. Returns whether it is new, or back after a while.

        again is whether all of them come back, as after a start.
        """
        fresh, was_there = mac not in self.devices, mac in self.online
        if fresh:
            self.devices[mac] = Device(mac, first=now)
        device = self.devices[mac]
        if mac in self.own and device.trust == NEW:
            device.trust = TRUSTED
        # After a start of the app only the time of day tells how long a device was away.
        away = clock - self.seen[mac] if mac in self.seen else now - device.last
        device.first = device.first or now
        if ips != device.ips:
            device.earlier = [ip for ip in dict.fromkeys(device.ips + device.earlier) if ip not in ips][:10]
            device.ips = list(ips)
        device.last = now
        self.seen[mac] = clock
        self.online.add(mac)
        if fresh:
            self.record("new device", device, now=now)
        elif not was_there:
            self.record("online", device, f"after {format_length(away)}" if away >= 60 and not again else "", now, log_only=again)
        return not was_there and (fresh or not 0 <= away < AWAY)

    def lose_network(self, now=None, clock=None):
        """Takes in that there is no network to watch. A short break, as of the Wi-Fi, does not count."""
        clock = time.monotonic() if clock is None else clock
        if self.online and clock - max(self.seen[mac] for mac in self.online) >= GONE:
            self.online = set()
            self.record("no network", now=now)

    def add_facts(self, mac, facts, now=None):
        """Takes in what was found out about a device. A port that opens later on is worth a line in the history, and a
        warning when it is a risky one."""
        device = self.devices.get(mac)
        if not device:
            return
        # Only a device that answered before can have a port that was closed then.
        answered = device.facts.get("ports") is not None and not device.facts.get("silent")
        device.add_facts(facts, time.time() if now is None else now)
        for port in facts.get("ports") or ():
            if port not in device.opened:
                device.opened.append(port)
                text = describe_port(int(port), facts["ports"][port])
                name, level, _ = PORTS.get(int(port), ("", INFO, ""))
                if answered and level != INFO:
                    self.alarm(device, "risky port opened", f"{name}: port {port}",
                               f"It opened a port that was closed before. {text}", now)
                elif answered:
                    self.record("port opened", device, text, now)
        self.compare_marks(device, get_marks(facts), now)

    def compare_marks(self, device, marks, now=None):
        """Warns when a device that you trust seems to be another one, as one that copied its MAC address.

        What it says counts only against what the same source said before, as no device answers everything each time.
        """
        known = device.marks
        other = {kind: mark for kind, mark in marks.items() if known.get(kind) and mark not in known[kind]}
        # Many devices have the same system, so that one proves nothing.
        same = any(mark in known.get(kind, ()) for kind, mark in marks.items() if kind != "system")
        key = next((kind for kind in other if kind in KEYS), "")
        if device.trust != TRUSTED or device.mac in self.own or len(device.ips) > 1:
            # Behind some repeaters several devices have the MAC address of the repeater.
            pass
        elif key:
            self.alarm(device, "device changed", f"another SSH key: {other[key]}",
                       f"It has another SSH key than before: {other[key]} now, and {known[key][-1]} before. That is normal after a "
                       "new installation of its system. If nobody did that, another device may pose as this one, so don't type "
                       "a password there", now)
        elif other and not same:
            new, old = (", ".join(dict.fromkeys(texts)) for texts in (other.values(), [known[kind][-1] for kind in other]))
            self.alarm(device, "device changed", f"changed: {new}",
                       f"It says that it is {new} now, and it was {old} before. That is normal after a new name or a new system. "
                       "If nobody did that, another device may have copied its MAC address", now)
        for kind, mark in marks.items():
            # What it says now comes last.
            known[kind] = [*(text for text in known.get(kind, ()) if text != mark), mark][-MOST_ALARMS:]

    def needs_look(self, mac):
        """Returns whether a device is worth a warning: you do not trust it, or something happened."""
        device = self.devices.get(mac)
        return bool(device) and (device.trust != TRUSTED or bool(device.alarms))

    def find(self, *ips):
        """Returns the device that is there with the first of these IP addresses that one has, or None."""
        online = [self.devices[mac] for mac in sorted(self.online)]
        return next((device for ip in ips for device in online if ip in device.ips), None)

    def alarm(self, device, what, key, text, now=None):
        """Warns about a device that is there, unless the same warning waits already or the user said that all is well.

        what is the name of the event, one of ALARMS. key says what the warning is about: a few words for the table, and after
        a colon what makes it another one. In the first minutes after the first start no window opens for it. device is None
        when this computer does not know its own MAC address, and then there is nothing to warn about.
        """
        if not device or key in device.alarms or key in device.accepted or len(device.alarms) >= MOST_ALARMS:
            return
        now = time.time() if now is None else now
        device.alarms[key] = f"{format_moment(now)}: {text}"
        self.record(what, device, text, now)
        if now - self.created >= LEARN:
            self.alarmed.append(device.mac)

    def add_remark(self, device, check, text):
        """Keeps what a check found to be all right about a device, if there is one, or forgets it with an empty text."""
        if device:
            self.remarks.setdefault(device.mac, {})[check] = text

    def accept_router(self, mac):
        """Takes a router as yours, if there is one, so that its network is one to watch."""
        if mac:
            self.routers = [*(other for other in self.routers if other != mac), mac]

    ############################################################################
    # What the user decides

    def set_trust(self, macs, trust):
        """Makes devices trusted or not. Trust also answers the warnings about a device: all is well."""
        for mac in macs:
            device = self.devices.get(mac)
            answered = list(device.alarms) if device and trust == TRUSTED else []
            if device and (device.trust != trust or answered):
                device.trust = trust
                self.record("trusted" if trust == TRUSTED else "not trusted", device, ", ".join(answered))
            if answered:
                device.accepted += answered
                device.alarms = {}
        self.save()

    def set_label(self, mac, label):
        """Gives a device a name, or takes it away again with an empty one."""
        self.devices[mac].label = label.strip()
        self.save()

    def forget(self, macs):
        """Takes devices out of the list. One that is still there is new again at the next scan."""
        for mac in macs:
            device = self.devices.pop(mac, None)
            if device:
                self.seen.pop(mac, None)
                self.online.discard(mac)
                self.record("forgotten", device)
        self.save()

    ############################################################################
    # What to show

    def get_line(self, device):
        """Returns a device in one line, for the history."""
        parts = (device.get_name(), ", ".join(device.ips), device.mac, self.get_maker(device))
        return "  ".join(part for part in parts if part)

    def get_maker(self, device):
        """Returns the maker of the network card, or that the device made up its address."""
        return self.makers.find(device.mac) or ("private address" if is_private(device.mac) else "")

    def get_model(self, device):
        """Returns the make and the model of a device, as it gives them itself, or at least its system, such as Android 14."""
        return join_model(device.facts.get("make", ""), device.facts.get("model", "")) or device.facts.get("system", "")

    def get_kind(self, device):
        """Returns what sort of device it is, or an empty text."""
        if device.mac in self.own:
            return "This computer"
        if device.mac == self.router:
            return "Router"
        return guess_kind(device.facts, self.makers.find(device.mac), is_private(device.mac))

    def get_earlier_owner(self, device):
        """Returns the name of a trusted device that had an IP address of this one, and is not there now."""
        for other in self.devices.values():
            if other is not device and other.trust == TRUSTED and device.trust != TRUSTED \
                    and set(device.ips) & {*other.ips, *other.earlier}:
                return other.get_name() or other.mac
        return ""

    def get_notes(self, device):
        """Returns what about a device matters for security, those that matter most first."""
        return get_notes(device, self.makers.find(device.mac), is_private(device.mac), self.mappings,
                         self.get_earlier_owner(device), filter(None, self.remarks.get(device.mac, {}).values()))

    def describe(self, device):
        """Returns the texts of a device for the columns of the table."""
        online = device.mac in self.online
        # With long intervals, what was there in the last scan can be gone by now.
        recent = time.time() - device.last < 300
        ping = self.pings.get(device.mac) if online else None
        return {
            "online": "\u25cf" if online else "\u25cb",
            "name": device.get_name() or self.get_model(device) or "(no name)",
            "trust": TRUST[device.trust],
            "ip": ", ".join(device.ips),
            "mac": device.mac,
            "maker": self.get_maker(device) or "unknown",
            "model": self.get_model(device),
            "kind": self.get_kind(device),
            "security": summarize(self.get_notes(device), device.facts.get("ports")),
            "ping": "" if ping is None else f"{ping} ms" if ping else "<1 ms",
            "last": "now" if online and recent else format_moment(device.last) if device.last else "never",
        }
