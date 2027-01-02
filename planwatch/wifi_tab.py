"""The tab of the Wi-Fi networks around this computer: their table or graph, and what is known about the chosen one."""

import os
import time
import tkinter as tk
from tkinter import ttk

from planwatch.alarms import MINE, STRANGE, take_points
from planwatch.devices import TRUSTED, UNTRUSTED
from planwatch.helpers import join_model
from planwatch.identify import is_private
from planwatch.security import WARNING
from planwatch.table import Table
from planwatch.wifi import NOT_ALLOWED, Look, count_neighbors, describe_security, get_band, get_channel, get_wifi_notes
from planwatch.wifi_graph import WifiGraph

# The columns of the table: the heading, and the width and the least width at 100% size.
WIFI_COLUMNS = {
    "name": ("Name", 200, 110),
    "state": ("Known", 90, 84),
    "security": ("Security", 150, 120),
    "signal": ("Signal", 76, 66),
    "band": ("Band", 76, 68),
    "channel": ("Channel", 84, 76),
    "standard": ("Standard", 90, 84),
    "mac": ("MAC address", 136, 130),
    "maker": ("Manufacturer", 190, 90),
    "model": ("Make and model", 170, 106),
}
# What this computer knows about a network, in the order in which it is sorted.
STATES = ("connected", "yours", "saved", "")
# How the networks can show, and the texts of the buttons for that.
VIEWS = {"table": "Table", "graph": "Graph"}
# The seconds between two looks for imitations of your Wi-Fi, while the tab does not show.
WATCH = 600


class WifiTab:
    """The table and the graph of the networks, and a message in their place when there are none.

    While it shows, it looks as often as the app looks for devices. Otherwise it looks seldom, and only for imitations of your
    Wi-Fi: while an adapter listens on the other channels its own network has to wait, and Windows shows each time that an
    app uses the location.
    """

    def __init__(self, app, place, look):
        """Makes the tab. look(fresh, adapter) returns what it found, as look() in wifi.py."""
        self.app, self.look = app, look
        # The names of the Wi-Fi adapters of this computer by their identifier, the one that the user chose, or "all", and
        # what the look at work uses. The menu has what is used when the chosen one is not plugged in.
        self.adapters = {}
        self.chosen = self.asked = app.registry.settings.get("adapter", "all")
        self.adapter = tk.StringVar(app.root)
        self.adapter_button, self.adapter_menu = app.add_choice(app.tools)
        # The access points, and the devices on the network that some of them belong to, both by MAC address.
        self.points, self.owners = {}, {}
        self.problem = ""
        self.looking = False
        # How many looks there were. The first shows what the system knows already, and the next ones listen.
        self.looks = 0
        # When the next look starts and when the last one ended, by the clock of time.monotonic(), and its time.
        self.next_look = self.last_end = 0
        self.last_look = ""
        self.table = Table(place, app, WIFI_COLUMNS, ("signal", True), selectmode="browse")
        self.table.bind("<<TreeviewSelect>>", lambda event: app.details.show_details())
        app.add_menu(self.table, (
            ("It's mine", self.accept_chosen), ("Copy details", self.copy_chosen), ("Copy MAC address", self.copy_mac)))
        self.graph = WifiGraph(place, app, self)
        self.graph.grid(row=0, column=0, columnspan=2, sticky="nsew")
        self.view = "graph" if app.registry.settings.get("view") == "graph" else "table"
        self.view_tools = app.paint(tk.Frame(app.bar), bg="page")
        self.view_buttons = {}
        for name, text in VIEWS.items():
            self.view_buttons[name] = ttk.Button(self.view_tools, text=text, command=lambda name=name: self.choose_view(name))
            self.view_buttons[name].pack(side="left", padx=(0, app.scale(1)))
        self.message = app.paint(tk.Frame(place), bg="card")
        self.message_text = app.add_label(self.message, "card", "muted", justify="center", wraplength=app.scale(520))
        self.message_text.pack()
        self.message_button = ttk.Button(self.message, text="Open the settings", style="Accent.TButton", command=self.open_settings)

    ############################################################################
    # The looks

    def open(self):
        """Looks again when the tab opens, unless it just did."""
        if time.monotonic() - self.last_end > 10:
            self.look_now()

    def look_now(self):
        """Starts a look, without waiting until it is time."""
        self.next_look = 0

    def plan_look(self):
        """Works out when the next look starts: after the interval of the app, or soon when there is a problem."""
        self.next_look = self.last_end + (5 if self.problem else self.app.watch.every or float("inf"))

    def is_watching(self):
        """Returns whether it looks for imitations of your Wi-Fi: on your network, and when the user did not turn that off."""
        return bool(self.app.watch.connection) and self.app.watch.home and self.app.watch.is_on("wifi")

    def tick(self, now):
        """Starts a look when it is time."""
        app = self.app
        if app.filter == "wifi" and (app.quiet or app.root.winfo_viewable()):
            due = self.next_look
        elif app.registry.wifi and self.is_watching():
            # The first look of all waits for the user to open the tab, as Windows asks then whether the app may use the location.
            due = self.last_end + WATCH if self.looks > 1 else 0
        else:
            return
        if self.looking or now < due:
            return
        self.looking, self.asked = True, self.chosen
        app.worker.add_apart("wifi", self.look, self.looks > 0, self.chosen)
        app.show_state()

    def take(self, found, error):
        """Takes in what a look found."""
        self.looking = False
        if error:
            found = Look(self.adapters, {}, f"The networks can't be shown: {error}")
        self.show_adapters(found.adapters)
        if self.asked != self.chosen:
            # The user chose another adapter in the meantime, and its look starts now.
            return
        self.looks += 1
        self.points, self.problem = found.points, found.problem
        self.last_end, self.last_look = time.monotonic(), time.strftime("%H:%M:%S")
        self.plan_look()
        if self.looks == 1 and not self.problem:
            self.look_now()
        self.find_owners()
        if self.looks > 1 and self.is_watching():
            # What the system knew before can lack an access point of yours, which would seem to be new later on.
            strange = take_points(self.app.registry, self.points, self.owners)
            if strange:
                self.app.notices.warn_wifi(strange)

    ############################################################################
    # The adapters

    def show_adapters(self, adapters):
        """Shows the menu of the adapters, if there is a choice."""
        if adapters != self.adapters:
            self.adapters = adapters
            self.adapter_menu.delete(0, "end")
            for adapter, name in (("all", "All adapters"), *sorted(adapters.items(), key=lambda item: item[1].lower())):
                self.adapter_menu.add_radiobutton(label=name, variable=self.adapter, value=adapter, command=self.choose_adapter)
        self.adapter.set(self.chosen if self.chosen in adapters else "all")
        self.adapter_button.configure(text=adapters.get(self.chosen, "All adapters"))
        if len(adapters) > 1 and self.app.filter == "wifi":
            self.adapter_button.pack(side="left", padx=(0, self.app.scale(8)), before=self.app.interval_button)
        else:
            self.adapter_button.pack_forget()

    def choose_adapter(self):
        """Looks with the adapter that the user chose: what it knows already comes first again."""
        self.chosen = self.app.registry.settings["adapter"] = self.adapter.get()
        self.looks = 0
        self.look_now()
        self.app.save()
        self.show_adapters(self.adapters)
        self.app.show_state()

    ############################################################################
    # The table and the graph

    def get_view(self):
        """Returns what shows the networks, the table or the graph."""
        return self.graph if self.view == "graph" else self.table

    def show_views(self):
        """Shows the buttons for the table and the graph, but only while the tab shows."""
        for name, button in self.view_buttons.items():
            button.configure(style="Chosen.TButton" if name == self.view else "Filter.TButton")
        if self.app.filter == "wifi":
            self.view_tools.pack(side="right", padx=(0, self.app.scale(12)), before=self.app.search)
        else:
            self.view_tools.pack_forget()

    def choose_view(self, name):
        """Shows the networks as a table or as a graph from now on. What is chosen stays chosen."""
        self.view = self.app.registry.settings["view"] = name
        self.app.save()
        self.app.show_view()
        self.app.refresh()

    ############################################################################
    # What shows

    def get_maker(self, mac):
        """Returns the maker of an access point. One that made up its address can have a sister in the same machine."""
        sisters = (other for other in (*self.points, *self.app.registry.devices) if other[3:14] == mac[3:14])
        return next(filter(None, map(self.app.registry.makers.find, (mac, *sisters))), "") \
            or ("private address" if is_private(mac) else "unknown")

    def find_owners(self):
        """Finds out which access points belong to a device on the network."""
        # The addresses of one machine differ only at their ends, as its maker gives it a few in a row.
        devices = {device.mac[3:14]: device for device in self.app.registry.devices.values()}
        self.owners = {mac: devices[mac[3:14]] for mac in self.points if mac[3:14] in devices}

    def get_known(self, point):
        """Returns how an access point with the name of your Wi-Fi is known, one of the states in alarms.py, or an empty text."""
        return self.app.registry.wifi.get(point.name, {}).get(point.mac, "")

    def get_notes(self, point):
        """Returns what about an access point matters for security."""
        return get_wifi_notes(point, self.points.values(), self.owners, self.get_known(point))

    def describe(self, point):
        """Returns the texts of an access point for the columns of the table."""
        owner = self.owners.get(point.mac)
        own = owner and owner.trust == TRUSTED or self.get_known(point) == MINE
        warnings = [short for level, short, _ in self.get_notes(point) if level == WARNING]
        return {
            "name": point.name or "(hidden)",
            "state": "yours" if own and point.state != "connected" else point.state,
            "security": "\u26a0 " + ", ".join(warnings) if warnings else describe_security(point.security),
            "signal": f"{point.signal}%",
            "band": get_band(point.frequency),
            "channel": str(get_channel(point.frequency)),
            "standard": point.standard,
            "mac": point.mac,
            "maker": self.get_maker(point.mac),
            "model": join_model(point.make, point.model),
        }

    def get_rows(self):
        """Returns the access points that the search lets through, in order, with their texts."""
        words = self.app.query.get().lower().split()
        rows = [(point, self.describe(point)) for point in self.points.values()]
        rows = [(point, texts) for point, texts in rows if all(word in " ".join(texts.values()).lower() for word in words)]
        column, backward = self.table.sorting

        def get_key(row):
            point, texts = row
            first = {
                "signal": point.signal,
                "band": point.frequency,
                "channel": point.frequency,
                "state": STATES.index(texts["state"]),
                "security": (not texts["security"].startswith("\u26a0"), texts["security"]),
            }.get(column, texts[column].lower())
            return first, -point.signal

        return sorted(rows, key=get_key, reverse=backward)

    def refresh(self):
        """Brings the table and the graph up to date, and the message in their place."""
        self.find_owners()
        for mac, owner in self.owners.items():
            # An announcement can tell the model of a device that answers no question.
            if self.points[mac].model and not owner.facts.get("model"):
                self.app.registry.add_facts(owner.mac, {"make": self.points[mac].make, "model": self.points[mac].model})
        self.table.fill([(point.mac, texts, UNTRUSTED if texts["security"].startswith("\u26a0") else "")
                         for point, texts in self.get_rows()])
        if self.view == "graph":
            self.graph.draw()
        if self.points:
            self.message.place_forget()
            return
        self.message_text.configure(text=self.problem or ("No Wi-Fi network is in reach." if self.looks > 1
                                                          else "Looking for the Wi-Fi networks around you"))
        if self.problem == NOT_ALLOWED:
            self.message_button.pack(pady=(self.app.scale(12), 0))
        else:
            self.message_button.pack_forget()
        self.message.place(in_=self.get_view(), relx=0.5, rely=0.5, anchor="center")

    def get_state(self):
        """Returns how the looks go, for the line under the title."""
        if not self.points:
            return "No Wi-Fi networks to show" if self.problem or self.looks > 1 else "Looking for the Wi-Fi networks around you"
        names = {point.name or point.mac for point in self.points.values()}
        state = f"{len(names)} Wi-Fi network{'s' if len(names) != 1 else ''} in reach, from {len(self.points)} access " \
                f"point{'s' if len(self.points) != 1 else ''}. Last look at {self.last_look}"
        if self.looking or self.next_look <= time.monotonic():
            return state + ", looking now"
        if self.app.watch.every >= 300:
            state += time.strftime(", the next at %H:%M", time.localtime(time.time() + self.next_look - time.monotonic()))
        return state

    def get_facts(self, point):
        """Returns what is known about an access point, as pairs of a name and a value."""
        texts, owner = self.describe(point), self.owners.get(point.mac)
        neighbors = count_neighbors(point, self.points.values())
        shared = f"shared with {neighbors} other{'s' if neighbors > 1 else ''}" if neighbors else "not shared"
        facts = (
            ("MAC address", point.mac),
            ("Manufacturer", texts["maker"]),
            ("Make and model", texts["model"]),
            ("Belongs to", owner and ", ".join(filter(None, (self.app.registry.describe(owner)["name"], *owner.ips)))),
            ("Signal", texts["signal"] + (f", {point.level} dBm" if point.level else "")),
            ("Channel", f"{texts['channel']} ({texts['band']}), {shared}"),
            ("Standard", point.standard),
            ("Security", describe_security(point.security)),
            ("Devices on it", point.load and f"{point.load[0]}, and the channel is {point.load[1]}% busy"),
            ("Known", {"connected": "this computer is connected to it", "saved": "saved on this computer"}.get(point.state)),
        )
        return [(name, value) for name, value in facts if value]

    def get_card(self):
        """Returns what the bottom of the window shows about the chosen one: name, state, facts and notes."""
        point = self.get_chosen()
        if not point:
            return "No network chosen", f"Choose one in the {self.view}", (), ()
        texts = self.describe(point)
        state = ", ".join(filter(None, (texts["state"], describe_security(point.security), texts["signal"])))
        return texts["name"], state[0].upper() + state[1:], self.get_facts(point), self.get_notes(point)

    ############################################################################
    # What the user does

    def get_chosen(self):
        """Returns the chosen access point, or None."""
        return next((self.points[mac] for mac in self.table.selection() if mac in self.points), None)

    def choose(self, mac):
        """Chooses an access point, and shows what is known about it."""
        self.app.query.set("")
        if self.table.exists(mac):
            self.table.selection_set(mac)
            self.table.show_row(mac)
        self.app.details.show_details()

    def can_accept(self):
        """Returns whether there is a doubt about the chosen access point, which the user can take away."""
        point = self.get_chosen()
        return bool(point) and point.name in self.app.registry.wifi and self.get_known(point) != MINE \
            and (point.mac not in self.owners or self.get_known(point) == STRANGE)

    def accept_chosen(self):
        """Takes in that the chosen access point is one of yours."""
        if self.can_accept():
            self.accept([self.get_chosen()])

    def accept(self, points):
        """Takes in that access points with the name of your Wi-Fi are yours."""
        for point in points:
            self.app.registry.wifi[point.name][point.mac] = MINE
            self.app.registry.record("trusted", note=f"{point.name}  {point.mac}  is an access point of yours")
        self.app.save()
        self.app.refresh()

    def copy_chosen(self):
        """Copies what is known about the chosen access point."""
        if self.get_chosen():
            name, _, facts, notes = self.get_card()
            self.app.copy("\n".join([name, *(f"{name}: {value}" for name, value in facts), *(text for _, _, text in notes)]))

    def copy_mac(self):
        """Copies the MAC address of the chosen access point."""
        if self.get_chosen():
            self.app.copy(self.get_chosen().mac)

    def open_settings(self):
        """Opens the page of the Windows settings where apps get to use the location."""
        os.startfile("ms-settings:privacy-location")
