"""The app with made-up devices and Wi-Fi networks: to try it, for the pictures of the README, and for the smoke
test of the .exe.

It scans nothing and writes nothing. The names of the makers are real, the devices are not.
"""

import ipaddress
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path

from planwatch.app import App
from planwatch.devices import NEW, TRUSTED, UNTRUSTED, Device, Registry
from planwatch.dhcp import Server
from planwatch.helpers import TITLE, WINDOWS
from planwatch.names import NAMES, Answer
from planwatch.network import Connection
from planwatch.security import describe_port
from planwatch.trap import TRAPS
from planwatch.tray import Tray
from planwatch.wifi import AccessPoint, Look
from planwatch.worker import Worker

CONNECTION = Connection(ipaddress.ip_network("192.168.1.0/24"), "192.168.1.10", "04:7c:16:2b:90:11", "192.168.1.1")


def make_facts(name="", make="", model="", services=(), ports=(), source="mDNS", page="", key=""):
    """Returns what identify() would find about a device."""
    return {"names": {source: name} if name else {}, "make": make, "model": model, "system": "", "services": list(services),
            "types": [], "ports": {str(port): "" for port in ports}, "silent": False, "outside": False, "page": page, "key": key}


# The last number of the IP address, the MAC address, whether it is trusted, the name that the user gave it, the
# maker of its network card, and what it is.
DEVICES = (
    (1, "3c:84:6a:5e:10:01", TRUSTED, "", "TP-Link Systems Inc",
     make_facts("Archer AX55", "TP-Link", "Archer AX55", ports=(53, 80, 443), source="UPnP")),
    (10, "04:7c:16:2b:90:11", TRUSTED, "", "Micro-Star INTL CO., LTD.",
     make_facts("DESKTOP-ANNA", ports=(139, 445), source="NetBIOS")),
    (12, "a4:83:e7:41:c2:09", TRUSTED, "", "Apple, Inc.",
     make_facts("Anna's MacBook Air", "", "Mac14,2", ("_airplay._tcp", "_companion-link._tcp"))),
    (15, "d6:1f:92:0a:7b:c3", TRUSTED, "Anna's phone", "", make_facts(ports=(62078,))),
    (20, "54:60:09:c8:33:a7", TRUSTED, "", "Google, Inc.",
     make_facts("Living Room TV", "Google", "Chromecast Ultra", ("_googlecast._tcp",), (8009, 8443))),
    (25, "9c:7b:ef:19:62:d0", TRUSTED, "", "Hewlett Packard",
     make_facts("HP LaserJet Pro M404dn", "HP", "LaserJet Pro M404dn", ("_ipp._tcp", "_pdl-datastream._tcp"),
                (80, 443, 515, 631, 9100))),
    (30, "00:11:32:a5:4e:18", TRUSTED, "", "Synology Incorporated",
     make_facts("DiskStation", "Synology", "DS220+", ("_smb._tcp", "_http._tcp"), (22, 80, 443, 445, 5000, 5001))),
    (31, "d8:3a:dd:60:71:b2", TRUSTED, "", "Raspberry Pi Trading Ltd",
     make_facts("raspberrypi", services=("_ssh._tcp",), ports=(22,), source="host",
                key="ssh-ed25519 SHA256:pkBIoRoHqcj79cpSs/8g48ZdIqRMLWl9n73LoIgbNFo")),
    (40, "ec:b5:fa:07:d3:5c", TRUSTED, "", "Philips Lighting BV",
     make_facts("Hue Bridge", "Signify", "Hue Bridge 2015", ("_hue._tcp",), (80, 443), "UPnP")),
    (52, "44:19:b6:8d:20:f4", UNTRUSTED, "", "Hangzhou Hikvision Digital Technology Co.,Ltd.",
     make_facts("IP camera", "", "DS-2CD2043", ports=(23, 80, 554), source="UPnP")),
    (57, "a0:20:a6:3b:77:e1", NEW, "", "Espressif Inc.", make_facts("ESP_3B77E1", ports=(80,), source="DNS")),
)
# This one joins while the demo runs.
LATE = (63, "7e:52:c4:9d:08:36", NEW, "", "", make_facts("Galaxy-S24", source="DNS"))
# The milliseconds that they take to answer a ping, by the last number of the IP address. The phones and the camera do not.
PINGS = {1: 0, 12: 4, 20: 1, 25: 0, 30: 0, 31: 2, 40: 3, 57: 38}
MAPPINGS = [{"protocol": "TCP", "outside": "5001", "ip": "192.168.1.30", "port": "5001", "text": "DSM"}]
# What the router says when it is asked for an IP address (DHCP) and for names (DNS).
SERVERS = [Server("192.168.1.1", "192.168.1.1", ("192.168.1.1",))]
ANSWERS = [Answer(server, name, "203.0.113.7") for server in ("", "192.168.1.1") for name in NAMES]
# Who touches the trap ports while the demo runs: the Raspberry Pi.
TOUCHED = {"192.168.1.31": [23, 2323]}
# The access points around, and the makers of their cards. The first two are in the router, and the third is an
# imitation of them.
SAFE = ("WPA2", "WPA3")
ACCESS_POINTS = (
    ("", AccessPoint("3c:84:6a:5e:10:02", "Anna Home", 96, 2437, SAFE, -46, "Wi-Fi 6", make="TP-Link", model="Archer AX55",
                     load=(4, 31), state="saved", span=(2427, 2447))),
    ("", AccessPoint("3c:84:6a:5e:10:03", "Anna Home", 86, 5180, SAFE, -55, "Wi-Fi 6", make="TP-Link", model="Archer AX55",
                     load=(5, 12), state="saved", span=(5170, 5250))),
    ("Espressif Inc.", AccessPoint("a0:20:a6:71:0c:3e", "Anna Home", 71, 2412, (), -64, "Wi-Fi 4", span=(2402, 2422))),
    ("", AccessPoint("9e:7b:ef:19:62:d1", "DIRECT-d0-HP M404 LaserJet", 79, 2437, ("WPA2",), -59, "Wi-Fi 4", wps=True,
                     make="HP", model="LaserJet Pro M404dn", span=(2427, 2447))),
    ("AVM GmbH", AccessPoint("3c:a6:2f:40:8b:17", "FRITZ!Box 7590 KL", 64, 2462, SAFE, -68, "Wi-Fi 6", load=(7, 44), span=(2452, 2472))),
    ("AVM GmbH", AccessPoint("3c:a6:2f:40:8b:18", "FRITZ!Box 7590 KL", 42, 5500, SAFE, -79, "Wi-Fi 6", load=(3, 9), span=(5490, 5650))),
    ("Ubiquiti Inc", AccessPoint("78:8a:20:c3:5f:90", "Corner Cafe", 58, 2412, (), -71, "Wi-Fi 5", load=(11, 62), span=(2402, 2422))),
    ("", AccessPoint("7a:8a:20:c3:5f:90", "Corner Cafe staff", 57, 2412, ("WPA2",), -71, "Wi-Fi 5", span=(2402, 2422))),
    ("Cisco-Linksys, LLC", AccessPoint("48:f8:b3:02:be:44", "Linksys04417", 49, 2452, ("WPA", "WPA2"), -75, "Wi-Fi 4",
                                       tkip=True, wps=True, make="Linksys", model="E1200", span=(2422, 2462))),
    ("Cisco Systems, Inc", AccessPoint("00:1b:2a:90:4e:62", "eduroam", 38, 5240, ("WPA2", "802.1X"), -81, "Wi-Fi 6", span=(5210, 5250))),
    ("NETGEAR", AccessPoint("20:e5:2a:0d:71:c8", "grandpa", 33, 2452, ("WEP",), -84, "802.11g", span=(2442, 2462))),
    ("", AccessPoint("aa:5f:81:3c:e0:17", "", 27, 5180, ("WPA2",), -86, "Wi-Fi 5", span=(5170, 5250))),
)
IMITATION = ACCESS_POINTS[2][1].mac
# The Wi-Fi adapters of the made-up computer. The one at USB hears only 2.4 GHz.
ADAPTERS = {"inside": "Intel Wi-Fi 6 AX200 160MHz", "usb": "TP-Link Wireless USB Adapter"}


class DemoTrap:
    """Trap ports that somebody touches only when the demo says so."""

    def __init__(self):
        self.touched = {}

    def open(self, own):
        """Opens no port."""

    def get_ports(self):
        """Returns the ports that the app would have as traps."""
        return TRAPS

    def take(self):
        """Returns who touched them."""
        touched, self.touched = self.touched, {}
        return touched


class DemoMakers:
    """The makers of the made-up network cards."""

    def find(self, mac):
        """Returns the maker of a network card."""
        makers = {mac: maker for _, mac, _, _, maker, _ in DEVICES}
        makers.update((point.mac, maker) for maker, point in ACCESS_POINTS)
        return makers.get(mac, "")


def make_registry():
    """Returns a list with the made-up devices, as after a month of use."""
    registry = Registry(None, DemoMakers())
    now = time.time()
    registry.created = now - 30 * 24 * 3600
    registry.routers = [DEVICES[0][1]]
    for number, mac, trust, label, _, facts in DEVICES:
        since = registry.created if trust == TRUSTED else now - 2 * 24 * 3600
        registry.devices[mac] = Device(mac, trust, label, [f"192.168.1.{number}"], [], since, now - 60, dict(facts),
                                       now - 3600, list(facts["ports"]))
    # That the network drive can be reached from the internet was all right.
    registry.devices[DEVICES[6][1]].accepted = ["open to the internet: port 5001"]
    registry.record("started", now=now - 2 * 24 * 3600)
    registry.record("new device", registry.devices[DEVICES[10][1]], now=now - 2 * 24 * 3600 + 3000)
    registry.record("risky port opened", registry.devices[DEVICES[9][1]], describe_port(23), now - 7000)
    return registry


def make_look(joins):
    """Returns a function that gives a scan, in which one more device shows up after so many scans."""
    scans = []

    def look(rounds):
        scans.append(rounds)
        shown = DEVICES + ((LATE,) if len(scans) > joins else ())
        return CONNECTION, {mac: [f"192.168.1.{number}"] for number, mac, *_ in shown}

    return look


def identify_demo(connection, devices, checked):
    """Returns what the made-up devices are, as identify() does."""
    return {mac: facts for _, mac, _, _, _, facts in (*DEVICES, LATE) if mac in devices}


def ping_demo(addresses):
    """Returns the milliseconds that the made-up devices take to answer, as ping_all() does."""
    times = {f"192.168.1.{number}": milliseconds for number, milliseconds in PINGS.items()}
    return {address: times[address] for address in addresses if address in times}


def look_wifi_demo(fresh, adapter="all"):
    """Returns the made-up Wi-Fi adapters and access points, as look() in wifi.py does."""
    return Look(ADAPTERS, {point.mac: point for _, point in ACCESS_POINTS if adapter != "usb" or point.frequency < 3000})


def start_demo(joins, every, quiet=False, with_tray=False):
    """Returns the app with the made-up devices."""
    worker = Worker()
    worker.start()
    tray = Tray(TITLE) if with_tray and WINDOWS else None
    if tray:
        tray.open()
    checks = {"mappings": lambda connection: MAPPINGS, "addresses": lambda connection: (SERVERS, ANSWERS)}
    return App(tk.Tk(), make_registry(), worker, make_look(joins), identify_demo, look_wifi_demo, tray, trap=DemoTrap(),
               checks=checks, ping=ping_demo, every=every, quiet=quiet)


def run_demo():
    """Shows the app with the made-up devices until it is closed. Returns the exit code."""
    app = start_demo(joins=2, every=4)
    app.root.after(30000, lambda: app.watch.trap.touched.update(TOUCHED))
    app.root.protocol("WM_DELETE_WINDOW", app.quit)
    app.show()
    app.root.mainloop()
    return 0


def run_smoke_test(quiet=False):
    """Uses every part of the app once, with the made-up devices. Returns 0, or 1 after an error.

    The build workflow starts the .exe with --smoke-test.
    """
    app = start_demo(joins=1, every=0.5, quiet=quiet, with_tray=True)
    root, errors = app.root, []
    root.report_callback_exception = lambda kind, error, trace: errors.append(error)
    app.show()
    late = LATE[1]
    place = tempfile.TemporaryDirectory()
    log = Path(place.name) / "log.csv"
    app.settings_bar.ask_log_file = lambda: str(log)
    # The clipboard stays as it is.
    copied = []
    app.copy = copied.append

    def check(fits, what):
        if not fits:
            errors.append(AssertionError(what))

    def use_table():
        check(len(app.device_tab.table.get_children()) >= len(DEVICES), "the devices are in the table")
        for name in app.filter_buttons:
            app.filter_buttons[name].invoke()
        app.filter_buttons["all"].invoke()
        for column in ("ip", "ip", "last", "security", "ping", "trust"):
            app.device_tab.table.sort_by(column)
        app.query.set("camera")
        check(len(app.device_tab.table.get_children()) == 1, "the search finds the camera")
        app.device_tab.choose([DEVICES[9][1]])

    def use_details():
        check("Telnet" in app.details.texts[1].get("1.0", "end"), "the camera has a warning about Telnet")
        app.details.label.insert(0, "Garage camera")
        app.details.save_label()
        check(app.registry.devices[DEVICES[9][1]].get_name() == "Garage camera", "the camera has its new name")
        app.details.buttons["Trust"].invoke()
        app.details.buttons["Check now"].invoke()
        app.details.buttons["Copy"].invoke()
        app.copy_list()
        check("Garage camera" in copied[-1], "the list is copied")
        # The switch for the start after a login does nothing here, as the demo has no folder.
        for switch in app.settings_bar.switches.values():
            switch.turn()
            root.update_idletasks()
        for name, choice in app.settings_bar.choices.items():
            for on in (False, True):
                choice.set(on)
                app.settings_bar.set_choice(name)
        check("Garage camera" in log.read_text(encoding="utf-8-sig"), "the log file has the devices")
        app.interval.set(300)
        app.set_interval()
        check("5 minutes" in app.interval_button.cget("text"), "the interval is the chosen one")
        app.watch.every = 0.5
        app.watch.plan_scan()

    def answer():
        check(app.device_tab.table.set(DEVICES[0][1], "ping") == "<1 ms", "the router answers a ping")
        check(app.notices.notice is not None, "the new device has a warning")
        if app.notices.notice:
            app.notices.notice.buttons["Trust"].invoke()
        check(app.registry.devices[late].trust == TRUSTED, "the new device is trusted")
        app.details.buttons["Forget"].invoke()
        app.hide()
        root.after(300, app.show)
        app.watch.trap.touched = dict(TOUCHED)

    def use_warning():
        pi = app.registry.devices[DEVICES[7][1]]
        check(pi.alarms and app.notices.notice, "the device that touched a trap has a warning")
        if app.notices.notice:
            app.notices.notice.buttons["Trust"].invoke()
        check(pi.accepted and not pi.alarms and not app.notices.notice, "the warning is answered")
        root.after(300, app.filter_buttons["wifi"].invoke)

    def use_wifi():
        table = app.wifi_tab.table
        check(app.notices.wifi_notice is not None, "the imitation of a network has a warning")
        if app.notices.wifi_notice:
            app.notices.wifi_notice.buttons["Show"].invoke()
        check(table.selection() == (IMITATION,), "the warning shows the imitation in the table")
        check(len(table.get_children()) == len(ACCESS_POINTS), "the Wi-Fi networks are in the table")
        for column in ("name", "channel", "security", "state", "signal"):
            table.sort_by(column)
        table.selection_set(IMITATION)
        app.details.show_details()
        check("imitation" in app.details.texts[1].get("1.0", "end"), "the imitation of a network has a warning")
        app.wifi_tab.copy_chosen()
        check("Espressif" in copied[-1], "the details of the network are copied")
        app.copy_list()
        check("eduroam" in copied[-1], "the networks are copied")
        table.selection_set(())
        app.wifi_tab.view_buttons["graph"].invoke()
        if quiet:
            # A window that never shows gives the graph neither a window of its own nor a size.
            app.wifi_tab.graph.winfo_id()
            app.wifi_tab.graph.event_generate("<Configure>", width=app.scale(1300), height=app.scale(400))

    def use_graph():
        graph = app.wifi_tab.graph
        check(set(graph.arches) == set(app.wifi_tab.points), "the Wi-Fi networks are in the graph")
        arch = graph.arches[IMITATION]
        x, y = round((arch.left + arch.right) / 2), round(arch.top)
        for event in ("<Motion>", "<Button-1>"):
            graph.event_generate(event, x=x, y=y)
        check(graph.find_withtag("tip"), "the graph tells what is under the mouse")
        check("imitation" in app.details.texts[1].get("1.0", "end"), "a click in the graph chooses a network")
        app.wifi_tab.view_buttons["table"].invoke()
        app.wifi_tab.adapter_menu.invoke(ADAPTERS["usb"])

    def use_adapter():
        check(ADAPTERS["usb"] in app.wifi_tab.adapter_button.cget("text"), "the Wi-Fi adapter is the chosen one")
        bands = {app.wifi_tab.table.set(row, "band") for row in app.wifi_tab.table.get_children()}
        check(bands == {"2.4 GHz"}, "its networks are in the table")
        root.after(500, app.quit)

    def wait_for(fits, step, since=None):
        # A computer with a lot to do needs longer, but the test must end.
        since = since or time.monotonic()
        if fits() or time.monotonic() - since > 20:
            step()
        else:
            root.after(100, wait_for, fits, step, since)

    wait_for(lambda: app.watch.last_scan, use_table)
    wait_for(lambda: app.device_tab.table.selection(), use_details)
    wait_for(lambda: app.notices.notice and app.details.label.get(), answer)
    wait_for(lambda: app.notices.notice and DEVICES[7][1] in app.notices.warned, use_warning)
    wait_for(lambda: late in app.registry.devices and app.registry.devices[late].trust == TRUSTED and app.filter == "wifi"
             and app.wifi_tab.looks > 1, use_wifi)
    wait_for(lambda: app.wifi_tab.graph.arches, use_graph)
    wait_for(lambda: 0 < len(app.wifi_tab.points) < len(ACCESS_POINTS), use_adapter)
    root.after(60000, lambda: (check(False, "the test ended by itself"), root.destroy()))
    root.mainloop()
    place.cleanup()
    for error in errors:
        # The .exe has no console to write to.
        if sys.stderr:
            print(f"{type(error).__name__}: {error}", file=sys.stderr)
    return 1 if errors else 0
