"""The tab of the devices: their table, what is known about the chosen ones, and what you can do with them."""

import ipaddress

from planwatch.devices import NEW, TRUST, TRUSTED, UNTRUSTED
from planwatch.helpers import format_moment
from planwatch.identify import SERVICES
from planwatch.table import Table

# The columns of the table: the heading, and the width and the least width at 100% size.
COLUMNS = {
    "online": ("", 30, 30),
    "name": ("Name", 180, 106),
    "trust": ("Trust", 90, 80),
    "ip": ("IP address", 110, 92),
    "mac": ("MAC address", 136, 124),
    "maker": ("Manufacturer", 180, 86),
    "model": ("Make and model", 180, 100),
    "kind": ("Type", 120, 76),
    "security": ("Security", 190, 97),
    "ping": ("Ping", 66, 54),
    "last": ("Last seen", 120, 62),
}


def get_sort_key(column, texts):
    """Returns what a row of the table is sorted by, for a column and the texts of the row."""
    address = texts["ip"].split(", ")[0]
    ip = int(ipaddress.ip_address(address)) if address else 1 << 32
    first = {
        "ip": ip,
        "trust": list(TRUST.values()).index(texts["trust"]),
        # What is there now comes first, then the latest.
        "last": (texts["last"] != "now", [-ord(letter) for letter in texts["last"]]),
        "security": (not texts["security"].startswith("\u26a0"), texts["security"]),
        "ping": int(texts["ping"].replace("<1", "0").removesuffix(" ms") or 0),
    }.get(column, texts[column].lower())
    return first, ip


class DeviceTab:
    """The table of the devices. The identifier of a row is the MAC address of its device."""

    def __init__(self, app, place):
        self.app, self.registry = app, app.registry
        self.table = Table(place, app, COLUMNS, ("trust", False), selectmode="extended")
        self.table.bind("<<TreeviewSelect>>", lambda event: app.details.show_details())
        self.table.bind("<Control-a>", lambda event: self.table.selection_set(self.table.get_children()))
        app.add_menu(self.table, (
            ("Trust", lambda: self.set_trust(TRUSTED)),
            ("Don't trust", lambda: self.set_trust(UNTRUSTED)),
            ("Check now", self.check_chosen),
            ("Copy details", self.copy_details),
            ("Copy MAC address", lambda: app.copy("\n".join(self.get_chosen()))),
            ("Forget", self.forget_chosen),
        ))

    ############################################################################
    # What shows

    def get_rows(self):
        """Returns the devices that the filter and the search let through, in order, with their texts."""
        words, chosen = self.app.query.get().lower().split(), self.app.filter
        rows = []
        for device in self.registry.devices.values():
            if chosen in TRUST and device.trust != chosen or chosen == "online" and device.mac not in self.registry.online:
                continue
            texts = self.registry.describe(device)
            everything = " ".join([*texts.values(), *device.facts.get("names", {}).values()]).lower()
            if all(word in everything for word in words):
                rows.append((device, texts))
        column, backward = self.table.sorting
        rows.sort(key=lambda row: get_sort_key(column, row[1]), reverse=backward)
        # Those with nothing in the column come last, whichever way it is sorted.
        rows.sort(key=lambda row: not row[1][column])
        return rows

    def get_tag(self, device):
        """Returns how the row of a device looks: red for a new one, one that you do not trust and one with a warning."""
        if device.trust != TRUSTED:
            return device.trust
        if device.alarms:
            return UNTRUSTED
        return "" if device.mac in self.registry.online else "gone"

    def refresh(self):
        """Brings the table up to date."""
        self.table.fill([(device.mac, texts, self.get_tag(device)) for device, texts in self.get_rows()])

    def get_facts(self, device):
        """Returns what is known about a device, as pairs of a name and a value."""
        texts = self.registry.describe(device)
        names = {}
        for source, name in device.facts.get("names", {}).items():
            names.setdefault(name, []).append({"host": "mDNS"}.get(source, source))
        facts = (
            ("IP address", texts["ip"] + (f" (before: {', '.join(device.earlier)})" if device.earlier else "")),
            ("MAC address", texts["mac"]),
            ("Manufacturer", texts["maker"]),
            ("Make and model", texts["model"]),
            ("Type", texts["kind"]),
            ("Its own names", ", ".join(f"{name} ({', '.join(dict.fromkeys(sources))})" for name, sources in names.items())),
            ("Services", ", ".join(dict.fromkeys(SERVICES.get(service, service) for service in device.facts.get("services", ())))),
            ("Web page", device.facts.get("page", "")),
            ("First seen", format_moment(device.first) if device.first else ""),
            ("Last seen", texts["last"]),
            ("Ping", texts["ping"]),
            ("Ports checked", format_moment(device.checked) if device.checked else "not yet"),
            ("SSH key", device.facts.get("key", "")),
        )
        return [(name, value) for name, value in facts if value]

    def get_card(self):
        """Returns what the bottom of the window shows about the first of the chosen devices: name, state, facts and notes."""
        chosen = self.get_chosen()
        if not chosen:
            return "No device chosen", "Choose one in the table", (), ()
        device = self.registry.devices[chosen[0]]
        texts = self.registry.describe(device)
        more = f" and {len(chosen) - 1} more" if len(chosen) > 1 else ""
        online = "online" if device.mac in self.registry.online else "not there now"
        state = ", ".join(filter(None, (texts["kind"], texts["trust"].lower(), online)))
        return texts["name"] + more, state, self.get_facts(device), self.registry.get_notes(device)

    ############################################################################
    # What the user does

    def get_chosen(self):
        """Returns the MAC addresses of the chosen devices."""
        return [mac for mac in self.table.selection() if mac in self.registry.devices]

    def choose(self, macs):
        """Chooses devices in the table, and shows what is known about the first."""
        self.app.query.set("")
        self.app.choose_filter("all")
        macs = [mac for mac in macs if self.table.exists(mac)]
        self.table.selection_set(macs)
        if macs:
            self.table.show_row(macs[0])
        # Tk says that the choice changed only when the window shows.
        self.app.details.show_details()

    def get_new(self):
        """Returns the MAC addresses of the new devices."""
        return [device.mac for device in self.registry.devices.values() if device.trust == NEW]

    def set_trust(self, trust):
        """Makes the chosen devices trusted or not."""
        macs = self.get_chosen()
        self.registry.set_trust(macs, trust)
        self.app.notices.drop(macs)
        self.app.refresh()

    def trust_all(self):
        """Trusts all new devices."""
        self.registry.set_trust(self.get_new(), TRUSTED)
        self.app.notices.show_notice()
        self.app.refresh()

    def show_new(self):
        """Chooses the new devices in the table."""
        self.choose(self.get_new())

    def check_chosen(self):
        """Finds out again what the chosen devices are, and which ports are open."""
        devices = {mac: self.registry.devices[mac].ips for mac in self.get_chosen() if self.registry.devices[mac].ips}
        if self.app.watch.check_devices(devices):
            self.app.status.configure(
                text=f"Checking {len(devices)} device{'s' if len(devices) > 1 else ''}, which takes up to a minute")

    def forget_chosen(self):
        """Takes the chosen devices out of the list."""
        self.registry.forget(self.get_chosen())
        self.app.details.labeled = ""
        self.app.refresh()

    def copy_details(self):
        """Copies what is known about the chosen devices."""
        parts = []
        for mac in self.get_chosen():
            device = self.registry.devices[mac]
            lines = [self.registry.describe(device)["name"], *(f"{name}: {value}" for name, value in self.get_facts(device)),
                     *(text for _, _, text in self.registry.get_notes(device))]
            parts.append("\n".join(lines))
        self.app.copy("\n\n".join(parts))
