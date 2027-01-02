"""The window of the app: the table of devices, what is known about one of them, the other tabs, and the warnings.

The window does nothing that takes time. Scans and the questions to devices are jobs of a Worker, and the
window takes their results four times a second. It needs only the Python standard library.
"""

import base64
import ipaddress
import os
import subprocess
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from planwatch import alarms, network, wifi
from planwatch.autostart import read_autostart, refresh_autostart, write_autostart
from planwatch.devices import ALARMS, NEW, TRUST, TRUSTED, UNTRUSTED, Registry, find_router, is_log, quote_cell
from planwatch.dhcp import Listener
from planwatch.helpers import (
    WINDOWS, create_round_rect, enable_dpi_awareness, format_moment, get_folder, get_system_theme, get_work_area,
    pick_font_family, set_text_scaling, set_title_bar, take_lock,
)
from planwatch.icon import make_png
from planwatch.identify import SERVICES, Makers, find_mappings, identify
from planwatch.names import check_addresses
from planwatch.ping import ping_all
from planwatch.security import ACCEPT, INFO, WARNING
from planwatch.table import Table
from planwatch.trap import Trap
from planwatch.tray import Tray
from planwatch.wifi_tab import WifiTab
from planwatch.worker import Worker

TITLE = "LAN Watch"
# The intervals to choose from: the seconds from the end of one scan to the start of the next, and their name.
# The first is the usual one: with longer ones, a device that comes for a few minutes can be missed.
INTERVALS = (
    (60, "every minute"), (300, "every 5 minutes"), (600, "every 10 minutes"), (1800, "every 30 minutes"),
    (3600, "every hour"), (0, "only when I ask"),
)
# A device is asked again what it is after so many seconds, and at the next scans while it has neither a name
# nor a model, but no more than so many times: one that just joined can need a minute.
ASK_AGAIN = 6 * 3600
TRIES = 3
# Those that still have none are asked again after so many seconds, without a look at their ports, and when they come
# back: a phone answers only while somebody uses it.
ASK_NAMES = 300
# The checks beside the scans, and the seconds between two of them: the ports that the router opens to the internet, and who
# gives out IP addresses and names. wifi_tab.py has one more.
CHECKS = {"mappings": 600, "addresses": 3600}
# The checks that the user can turn off in a menu: the name in the settings, and the text.
CHOICES = (
    ("traps", "Trap ports on this computer"), ("wifi", "Imitations of your Wi-Fi"), ("addresses", "False addresses (DHCP and DNS)"),
)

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
FILTERS = (("all", "All"), (NEW, "New"), (UNTRUSTED, "Not trusted"), (TRUSTED, "Trusted"), ("online", "Online"))
# The tabs beside these: they show something else than the devices.
TABS = (("history", "History"), ("wifi", "Wi-Fi"))

# The colors of pgpuzzles, with those that only the tables and the graph need.
THEMES = {
    "dark": {
        "page": "#1b1e28", "card": "#252a36", "line": "#323848", "button": "#343a49", "press": "#434a5e",
        "track": "#3a4052", "knob": "#1b1e28", "text": "#eceef4", "muted": "#9aa1b5", "accent": "#f5c542",
        "on_accent": "#1b1e28", "choice": "#3a4260", "good": "#63d297", "bad": "#ff8a80", "known": "#5b9dff",
    },
    "light": {
        "page": "#dfe3ec", "card": "#f7f8fb", "line": "#cfd5e1", "button": "#d5dae6", "press": "#c3cada",
        "track": "#b9c0cf", "knob": "#ffffff", "text": "#1c2030", "muted": "#565e73", "accent": "#c2410c",
        "on_accent": "#ffffff", "choice": "#cdd8f3", "good": "#2b7a3e", "bad": "#c0262d", "known": "#2563eb",
    },
}
FONTS = {
    "title": (22, "bold"), "big": (17, "bold"), "label": (12, "bold"), "body": (13, "normal"), "small": (12, "normal"),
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


class Switch(tk.Canvas):
    """A switch with a text, as the Dark mode switch of pgpuzzles."""

    def __init__(self, parent, app, text, value, command):
        self.app, self.text, self.value, self.command = app, text, value, command
        s = app.scale
        super().__init__(parent, width=app.fonts["body"].measure(text) + s(54), height=s(26), highlightthickness=0,
                         borderwidth=0, takefocus=True, cursor="hand2")
        self.bind("<Button-1>", self.turn)
        self.bind("<space>", self.turn)
        self.bind("<FocusIn>", lambda event: self.draw())
        self.bind("<FocusOut>", lambda event: self.draw())

    def turn(self, event=None):
        """Turns the switch, and says so to the app."""
        self.value = not self.value
        self.draw()
        self.command(self.value)

    def draw(self):
        """Draws the switch in the colors of the theme."""
        c, s = self.app.colors, self.app.scale
        self.delete("all")
        self.configure(bg=c["page"])
        middle = s(13)
        on, end = self.value, s(40)
        edge = c["text"] if self.focus_get() is self else ""
        create_round_rect(self, s(2), middle - s(10), end, middle + s(10), s(10),
                          fill=c["good"] if on else c["track"], outline=edge)
        knob = end - s(10) if on else s(12)
        self.create_oval(knob - s(7), middle - s(7), knob + s(7), middle + s(7), fill=c["knob"], outline="")
        self.create_text(s(48), middle, text=self.text, fill=c["text"], font=self.app.fonts["body"], anchor="w")


class HidingScrollbar(ttk.Scrollbar):
    """A scroll bar that shows only when there is something to scroll."""

    def set(self, first, last):
        """Takes in which part of the text shows, from 0 to 1."""
        if float(first) <= 0 and float(last) >= 1:
            self.grid_remove()
        else:
            self.grid()
        super().set(first, last)


class Notice(tk.Toplevel):
    """A small window at the bottom right, above the others, that stays until it is answered.

    lines are a text, the name of its color and the name of its font, buttons (text, style, command). No button
    has the focus, so that a key that the user happens to press answers nothing.
    """

    def __init__(self, app, title, lines, buttons, on_close):
        super().__init__(app.root)
        self.withdraw()
        self.title(TITLE)
        self.resizable(False, False)
        c, s = app.colors, app.scale
        self.configure(bg=c["card"])
        body = tk.Frame(self, bg=c["card"], padx=s(20), pady=s(16))
        body.pack()
        tk.Label(body, text=title, font=app.fonts["big"], bg=c["card"], fg=c["bad"], justify="left",
                 wraplength=s(380)).pack(anchor="w", pady=(0, s(8)))
        for text, color, font in lines:
            tk.Label(body, text=text, font=app.fonts[font], bg=c["card"], fg=c[color], justify="left",
                     wraplength=s(380)).pack(anchor="w", pady=(0, s(3)))
        row = tk.Frame(body, bg=c["card"])
        row.pack(anchor="e", pady=(s(12), 0))
        self.buttons = {}
        for text, style, command in buttons:
            self.buttons[text] = ttk.Button(row, text=text, style=style, command=command)
            self.buttons[text].pack(side="left", padx=(s(8), 0))
        self.protocol("WM_DELETE_WINDOW", on_close)
        self.update_idletasks()
        right, bottom = get_work_area(app.root)[2:]
        # Above the others that wait for an answer.
        others = [child for child in app.root.winfo_children() if isinstance(child, Notice) and child is not self]
        bottom = min([bottom, *(other.top for other in others)])
        self.top = max(0, bottom - self.winfo_reqheight() - s(56))
        self.geometry(f"+{right - self.winfo_reqwidth() - s(24)}+{self.top}")
        self.attributes("-topmost", True)
        if WINDOWS:
            self.attributes("-toolwindow", True)
        set_title_bar(self, app.theme == "dark")
        if not app.quiet:
            self.deiconify()
            self.bell()


class App:
    """The window, and what happens by itself: the scans, the warnings and the icon beside the clock.

    look returns the network and the devices on it, identify what they are, and look_wifi the access points around:
    the functions of network.py, identify.py and wifi.py, or made-up ones. listener is the one of dhcp.py, trap that of
    trap.py, checks has the functions for CHECKS by their name, and ping tells how long devices take to answer. every is the
    interval of the demo, in place of the one in the settings. With quiet no window shows, for the tests.
    """

    def __init__(self, root, registry, worker, look, identify, look_wifi, tray=None, listener=None, trap=None, checks=None,
                 ping=None, every=None, quiet=False):
        self.root, self.registry, self.worker, self.tray = root, registry, worker, tray
        self.listener, self.trap, self.checks, self.ping = listener, trap, checks or {}, ping
        self.look, self.identify, self.look_wifi, self.quiet = look, identify, look_wifi, quiet
        chosen = registry.settings.get("every")
        self.every = every or (chosen if chosen in dict(INTERVALS) else INTERVALS[0][0])
        self.connection = None
        self.home = True
        self.found = {}
        self.problem = ""
        self.scanning = False
        # When the next scan starts, by the clock of time.monotonic(), when the last one ended, and how many
        # there were.
        self.next_scan = self.last_end = 0
        self.scans = 0
        self.last_scan = ""
        # By MAC address: how many times a device was asked what it is, when, and at which IP addresses.
        self.asked = {}
        # When those without a name are asked again, and what devices said that no scan found yet, by MAC address.
        self.next_names, self.heard = 0, {}
        # When each check starts next, and who touched a trap port and waits for a scan: the ports by IP address.
        self.next_checks, self.touched = dict.fromkeys(self.checks, 0), {}
        # The new devices whose warning waits until it is known what they are, and those in the warning that shows.
        self.waiting, self.warned = [], []
        # The access points in the warning about those with the name of your Wi-Fi.
        self.strange = []
        self.notice = self.router_notice = self.wifi_notice = None
        self.filter = "all"
        self.next_refresh = self.next_save = 0
        # Whether the window is too low for everything.
        self.low = False
        # What the two texts and the history show. They are written only when it changes, or they would jump back
        # to their start while the user reads them.
        self.shown_texts = self.shown_events = None
        self.show_file = registry.folder / "show" if registry.folder else None
        theme = registry.settings.get("theme")
        self.theme = theme if theme in ("dark", "light") else get_system_theme()

        root.withdraw()
        root.title(TITLE)
        root.report_callback_exception = self.report_error
        self.unit = self.get_unit()
        self.family = pick_font_family(root)
        set_text_scaling(root, self.family)
        self.fonts = {name: tkfont.Font(root=root, family=self.family, size=-self.scale(size), weight=weight)
                      for name, (size, weight) in FONTS.items()}
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.pictures = [tk.PhotoImage(master=root, data=base64.b64encode(make_png(size))) for size in (48, 32, 16)]
        root.iconphoto(True, *self.pictures)
        # The plain widgets with the names of their colors, for a change of the theme.
        self.painted = []
        self.switches = {}
        self.build()
        self.apply_theme()
        root.protocol("WM_DELETE_WINDOW", self.close_window)
        root.bind("<F5>", lambda event: self.look_now())
        root.bind("<Control-f>", lambda event: self.search.focus_set())
        root.bind("<Destroy>", self.cancel_timers)
        self.tick()

    def get_unit(self):
        """Returns how many pixels a length of 1 in this file has: more on a screen with small pixels."""
        if WINDOWS:
            return max(1, self.root.winfo_fpixels("1i") / 96)
        return min(2.5, max(1, self.root.winfo_screenheight() / 1200))

    def scale(self, value):
        """Returns a length at 100% size in pixels of this screen."""
        return round(value * self.unit)

    def report_error(self, kind, error, trace):
        """Writes an error that nothing expected to the history, as the .exe has no console."""
        self.registry.record("error", note="please report it: " + " | ".join(
            " ".join(line.split()) for line in traceback.format_exception(kind, error, trace)))

    def cancel_timers(self, event):
        """Cancels what is planned with after() when the window closes, as Tk would complain about it."""
        if event.widget is self.root:
            tk_app = self.root.tk
            for timer in tk_app.splitlist(tk_app.call("after", "info")):
                tk_app.call("after", "cancel", timer)

    ############################################################################
    # The parts of the window

    def paint(self, widget, **colors):
        """Keeps a plain widget with the names of its colors. Returns the widget."""
        self.painted.append((widget, colors))
        return widget

    def add_label(self, parent, back, color="text", font="body", **options):
        """Returns a new label with the names of its colors and its font."""
        return self.paint(tk.Label(parent, font=self.fonts[font], anchor="w", **options), bg=back, fg=color)

    def make_menu(self, parent):
        """Returns a new menu, without entries yet."""
        return self.paint(tk.Menu(parent, tearoff=0, font=self.fonts["body"], borderwidth=0), bg="card", fg="text",
                          activebackground="choice", activeforeground="text", selectcolor="text")

    def add_choice(self, parent):
        """Returns a new button that opens a menu, and the menu."""
        button = ttk.Menubutton(parent)
        menu = self.make_menu(button)
        button.configure(menu=menu)
        return button, menu

    def build(self):
        """Makes all the parts of the window."""
        root, s = self.root, self.scale
        self.paint(root, bg="page")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(3, weight=1)
        left, top, right, bottom = get_work_area(root)
        width = min(s(1340), round((right - left) * 0.94))
        height = min(s(800), round((bottom - top) * 0.9))
        root.geometry(f"{width}x{height}+{left + (right - left - width) // 2}+{top + (bottom - top - height) // 3}")
        root.minsize(min(width, s(1000)), min(height, s(540)))
        self.build_header()
        self.build_banner()
        self.build_filters()
        self.build_table()
        self.build_details()
        self.build_settings()
        root.bind("<Configure>", self.fit_height)

    def fit_height(self, event):
        """Leaves more room for the table in a low window: what the table and its menu have too goes away."""
        low = event.height < self.scale(680)
        if event.widget is not self.root or low == self.low:
            return
        self.low = low
        if low:
            self.chosen_state.pack_forget()
            self.more_buttons.pack_forget()
        else:
            self.chosen_state.pack(anchor="w", pady=(0, self.scale(8)), after=self.chosen_name)
            self.more_buttons.pack(anchor="w", pady=(0, self.scale(6)))
        for text in self.texts:
            text.configure(height=6 if low else 10)
        self.card.rowconfigure(0, minsize=0)

    def build_header(self):
        """Makes the top: the title, the state of the watch, and when to look for devices."""
        s = self.scale
        header = self.paint(tk.Frame(self.root, padx=s(18), pady=s(12)), bg="page")
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        self.add_label(header, "page", font="title", text=TITLE).grid(row=0, column=0, sticky="w")
        self.status = self.add_label(header, "page", "muted")
        self.status.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.tools = self.paint(tk.Frame(header), bg="page")
        self.tools.grid(row=0, column=1, sticky="e")
        self.interval = tk.IntVar(self.root, self.every if self.every in dict(INTERVALS) else -1)
        self.interval_button, menu = self.add_choice(self.tools)
        self.interval_button.pack(side="left", padx=(0, s(8)))
        for seconds, name in INTERVALS:
            menu.add_radiobutton(label=name.capitalize(), variable=self.interval, value=seconds, command=self.set_interval)
        self.scan_button = ttk.Button(self.tools, text="Look now", style="Accent.TButton", command=self.look_now)
        self.scan_button.pack(side="left")

    def build_banner(self):
        """Makes the line that asks for something, such as which of the new devices you trust."""
        s = self.scale
        self.banner = self.paint(tk.Frame(self.root, padx=s(14), pady=s(8)), bg="choice")
        self.banner.columnconfigure(0, weight=1)
        self.banner_text = self.add_label(self.banner, "choice", justify="left")
        self.banner_text.grid(row=0, column=0, sticky="ew")
        self.banner_button = ttk.Button(self.banner, style="Accent.TButton")
        self.banner_button.grid(row=0, column=1, sticky="e")

    def build_filters(self):
        """Makes the buttons that choose which devices show or another tab, and the search."""
        s = self.scale
        bar = self.bar = self.paint(tk.Frame(self.root, padx=s(18), pady=s(8)), bg="page")
        bar.grid(row=2, column=0, sticky="ew")
        self.filter_buttons = {}
        for name, text in (*FILTERS, *TABS):
            button = ttk.Button(bar, text=text, command=lambda name=name: self.choose_filter(name))
            button.pack(side="left", padx=(s(10) if name == TABS[0][0] else 0, s(6)))
            self.filter_buttons[name] = button
        ttk.Button(bar, text="Copy list", command=self.copy_list).pack(side="right")
        self.query = tk.StringVar(self.root)
        self.query.trace_add("write", lambda *_: self.refresh())
        self.search = ttk.Entry(bar, textvariable=self.query, width=24, font=self.fonts["body"])
        self.search.pack(side="right", padx=(s(8), s(12)))
        self.add_label(bar, "page", "muted", text="Search").pack(side="right")

    def build_table(self):
        """Makes the table of the devices, and those of the other tabs in the same place."""
        s = self.scale
        place = self.paint(tk.Frame(self.root, padx=s(18)), bg="page")
        place.grid(row=3, column=0, sticky="nsew")
        place.columnconfigure(0, weight=1)
        place.rowconfigure(0, weight=1)
        self.table = Table(place, self, COLUMNS, ("trust", False), selectmode="extended")
        self.history = ttk.Treeview(place, columns=("when", "what", "text"), show="headings", selectmode="browse")
        for name, text, width in (("when", "Time", 160), ("what", "What happened", 170), ("text", "Device", 900)):
            self.history.heading(name, text=text, anchor="w")
            self.history.column(name, width=s(width), stretch=name == "text")
        self.wifi = WifiTab(self, place, self.look_wifi)
        self.bars = {}
        for table in (self.table, self.history, self.wifi.table):
            bar = ttk.Scrollbar(place, orient="vertical", command=table.yview)
            table.configure(yscrollcommand=bar.set)
            table.grid(row=0, column=0, sticky="nsew")
            bar.grid(row=0, column=1, sticky="ns")
            self.bars[table] = bar
        self.show_view()
        self.table.bind("<<TreeviewSelect>>", lambda event: self.show_details())
        self.history.bind("<<TreeviewSelect>>", self.choose_from_history)
        self.table.bind("<Control-a>", lambda event: self.table.selection_set(self.table.get_children()))
        self.add_menu(self.table, (
            ("Trust", lambda: self.set_trust(TRUSTED)),
            ("Don't trust", lambda: self.set_trust(UNTRUSTED)),
            ("Check now", self.check_chosen),
            ("Copy details", self.copy_details),
            ("Copy MAC address", lambda: self.copy("\n".join(self.get_chosen()))),
            ("Forget", self.forget_chosen),
        ))

    def add_menu(self, table, entries):
        """Gives a table a menu for its rows, which opens with a right click. The entries have a text and a command."""
        menu = self.make_menu(self.root)
        for text, command in entries:
            menu.add_command(label=text, command=command)

        def show(event):
            row = table.identify_row(event.y)
            if row:
                if row not in table.selection():
                    table.selection_set(row)
                menu.tk_popup(event.x_root, event.y_root)

        table.bind("<Button-3>", show)

    def build_details(self):
        """Makes the bottom: what is known about the chosen device or network, and what you can do with it."""
        s = self.scale
        outside = self.paint(tk.Frame(self.root, padx=s(18), pady=s(14)), bg="page")
        outside.grid(row=4, column=0, sticky="ew")
        outside.columnconfigure(0, weight=1)
        card = self.card = self.paint(tk.Frame(outside, padx=s(16), pady=s(12)), bg="card")
        card.grid(row=0, column=0, sticky="ew")
        # An IP and a MAC address fit in the first. The scroll bars have their room also when they do not show, or
        # the lines would break in other places with them.
        card.columnconfigure(1, weight=1, minsize=s(270))
        card.columnconfigure(3, weight=6)
        for column in (2, 4):
            card.columnconfigure(column, minsize=s(18))
        left = self.paint(tk.Frame(card), bg="card")
        left.grid(row=0, column=0, sticky="nw", padx=(0, s(18)))
        self.chosen_name = self.add_label(left, "card", font="big", width=24)
        self.chosen_name.pack(anchor="w")
        self.chosen_state = self.add_label(left, "card", "muted")
        self.chosen_state.pack(anchor="w", pady=(0, s(8)))
        self.wifi_tools, self.device_tools = (self.paint(tk.Frame(left), bg="card") for _ in range(2))
        self.wifi_copy = ttk.Button(self.wifi_tools, text="Copy", command=self.wifi.copy_chosen)
        self.wifi_copy.pack(side="left")
        self.wifi_mine = ttk.Button(self.wifi_tools, text="It's mine", command=self.wifi.accept_chosen)
        self.wifi_mine.pack(side="left", padx=(s(6), 0))
        self.device_tools.pack(anchor="w", fill="x")
        self.add_label(self.device_tools, "card", "muted", "small", text="Your name for it").pack(anchor="w")
        self.label = ttk.Entry(self.device_tools, font=self.fonts["body"])
        self.label.pack(anchor="w", fill="x", pady=(0, s(10)))
        self.label.bind("<Return>", lambda event: self.save_label())
        self.label.bind("<FocusOut>", lambda event: self.save_label())
        self.buttons = {}
        for row in ((("Trust", lambda: self.set_trust(TRUSTED)), ("Don't trust", lambda: self.set_trust(UNTRUSTED))),
                    (("Check now", self.check_chosen), ("Copy", self.copy_details), ("Forget", self.forget_chosen))):
            line = self.more_buttons = self.paint(tk.Frame(self.device_tools), bg="card")
            line.pack(anchor="w", pady=(0, s(6)))
            for text, command in row:
                self.buttons[text] = ttk.Button(line, text=text, command=command)
                self.buttons[text].pack(side="left", padx=(0, s(6)))
        self.texts = []
        for column in (1, 3):
            text = tk.Text(card, height=10, width=10, wrap="word", relief="flat", borderwidth=0, highlightthickness=0,
                           font=self.fonts["body"], cursor="arrow", padx=s(4), pady=0, spacing3=s(2), takefocus=False)
            # The second line of a long value starts under the first.
            text.configure(tabs=(s(120),))
            text.tag_configure("fact", lmargin2=s(120))
            text.tag_configure("note", lmargin2=s(18), tabs=(s(18),))
            text.tag_configure("head", font=self.fonts["label"])
            text.grid(row=0, column=column, sticky="nsew")
            bar = HidingScrollbar(card, orient="vertical", command=text.yview)
            bar.grid(row=0, column=column + 1, sticky="nsw")
            text.configure(yscrollcommand=bar.set)
            self.paint(text, bg="card", fg="text", selectbackground="choice", selectforeground="text")
            self.texts.append(text)
        # The label belongs to one device, also when another one is chosen before it is saved.
        self.labeled = ""

    def build_settings(self):
        """Makes the last row: the switches, and the place of the log file."""
        s = self.scale
        bar = self.paint(tk.Frame(self.root, padx=s(18)), bg="page")
        bar.grid(row=5, column=0, sticky="ew", pady=(0, s(12)))
        settings = self.registry.settings
        for name, text, value, command in (
            ("ports", "Check open ports", settings.get("ports", True), self.set_ports),
            ("start", "Start with Windows" if WINDOWS else "Start after login",
             bool(self.registry.folder and read_autostart()), self.set_autostart),
            ("dark", "Dark mode", self.theme == "dark", self.set_dark),
            ("log", "Log file", bool(settings.get("log")), self.set_log),
        ):
            self.switches[name] = Switch(bar, self, text, value, command)
            self.switches[name].pack(side="left", padx=(0, s(18)))
        self.choices_button, menu = self.add_choice(bar)
        self.choices_button.configure(text="More checks")
        self.choices_button.pack(side="left", padx=(0, s(18)), after=self.switches["ports"])
        self.choices = {}
        for name, text in CHOICES:
            self.choices[name] = tk.BooleanVar(self.root, self.is_on(name))
            menu.add_checkbutton(label=text, variable=self.choices[name], command=lambda name=name: self.set_choice(name))
        self.log_button = ttk.Button(bar, text="Open", command=self.open_log)
        self.log_text = self.add_label(bar, "page", "muted", "small")
        self.log_text.pack(side="left", fill="x", expand=True)
        self.show_log()

    def apply_theme(self):
        """Gives everything the colors of the theme."""
        c, s, style = THEMES[self.theme], self.scale, self.style
        self.colors = c
        for widget, colors in self.painted:
            widget.configure(**{option: c[name] for option, name in colors.items()})
        for switch in self.switches.values():
            switch.draw()
        style.configure("Treeview", background=c["card"], fieldbackground=c["card"], foreground=c["text"],
                        bordercolor=c["line"], lightcolor=c["line"], darkcolor=c["line"], font=self.fonts["body"],
                        rowheight=s(28))
        # The text of a chosen row keeps its color, so that a device that is not trusted stays red.
        style.map("Treeview", background=[("selected", c["choice"])], foreground=[])
        style.configure("Treeview.Heading", background=c["button"], foreground=c["text"], font=self.fonts["label"],
                        bordercolor=c["button"], lightcolor=c["button"], darkcolor=c["button"], relief="flat",
                        padding=(s(2), s(5)))
        style.map("Treeview.Heading", background=[("active", c["press"])])
        for name, back, front, over in (("TButton", "button", "text", "press"), ("Accent.TButton", "accent", "on_accent", "accent"),
                                        ("Filter.TButton", "button", "text", "press"), ("Chosen.TButton", "choice", "text", "choice")):
            style.configure(name, background=c[back], foreground=c[front], bordercolor=c[back], lightcolor=c[back],
                            darkcolor=c[back], focuscolor=c[front], relief="flat", padding=(s(12), s(5)),
                            font=self.fonts["body"])
            style.map(name, background=[("disabled", c["line"]), ("pressed", c[over]), ("active", c[over])],
                      foreground=[("disabled", c["muted"])], bordercolor=[("focus", c["text"])])
        # The filters are only as wide as their text.
        for name in ("Filter.TButton", "Chosen.TButton"):
            style.configure(name, width=-5)
        style.configure("TMenubutton", background=c["button"], foreground=c["text"], bordercolor=c["button"],
                        lightcolor=c["button"], darkcolor=c["button"], arrowcolor=c["text"], relief="flat",
                        arrowsize=s(5), padding=(s(12), s(5)), font=self.fonts["body"])
        style.map("TMenubutton", background=[("active", c["press"])], bordercolor=[("focus", c["text"])])
        style.configure("TEntry", fieldbackground=c["page"] if self.theme == "dark" else "#ffffff", foreground=c["text"],
                        insertcolor=c["text"], bordercolor=c["line"], lightcolor=c["line"], darkcolor=c["line"],
                        selectbackground=c["choice"], selectforeground=c["text"], padding=(s(6), s(4)))
        style.map("TEntry", bordercolor=[("focus", c["muted"])], lightcolor=[("focus", c["muted"])],
                  foreground=[("disabled", c["muted"])], fieldbackground=[("disabled", c["card"])])
        style.configure("Vertical.TScrollbar", background=c["track"], troughcolor=c["card"], bordercolor=c["card"],
                        lightcolor=c["track"], darkcolor=c["track"], arrowcolor=c["text"], relief="flat", gripcount=0,
                        arrowsize=s(13))
        style.map("Vertical.TScrollbar", background=[("disabled", c["card"]), ("active", c["press"])],
                  arrowcolor=[("disabled", c["card"])], lightcolor=[("disabled", c["card"])], darkcolor=[("disabled", c["card"])])
        # New devices are red too until you trust them, and bold.
        for table in self.bars:
            table.tag_configure(NEW, foreground=c["bad"], font=self.fonts["label"])
            table.tag_configure(UNTRUSTED, foreground=c["bad"])
            table.tag_configure("gone", foreground=c["muted"])
        for text in self.texts:
            for tag, color in (("muted", "muted"), (WARNING, "bad"), (INFO, "muted"), ("good", "good")):
                text.tag_configure(tag, foreground=c[color])
        set_title_bar(self.root, self.theme == "dark")
        self.refresh()
        if self.notice:
            self.show_notice()

    ############################################################################
    # What happens by itself

    def tick(self):
        """Runs four times a second: takes results and wishes, and starts the next scan when it is time."""
        for name, result, error in self.worker.take():
            self.take_result(name, result, error)
        for wish in self.tray.take() if self.tray else ():
            {"open": self.show, "look": self.scan_now, "quit": self.quit}[wish]()
            if wish == "quit":
                return
        # Somebody started the app again: it runs already, so its window shows.
        if self.show_file and self.show_file.exists():
            self.show_file.unlink(missing_ok=True)
            self.show()
        if self.listener:
            self.take_names(self.listener.take())
        if self.trap:
            self.take_touches(self.trap.take())
        now = time.monotonic()
        if not self.scanning and now >= self.next_scan:
            self.scanning = True
            self.scans += 1
            # The first scan is quick, to show something, and the second is thorough and follows at once. So
            # are those that come seldom.
            self.worker.add("scan", self.look, 1 if self.scans == 1 or self.scans > 2 and self.every < 300 else 3)
            self.show_state()
        for name, check in self.checks.items():
            if now >= self.next_checks[name] and self.connection and self.home and self.is_on(name):
                self.next_checks[name] = now + CHECKS[name]
                self.worker.add_apart(name, check, self.connection)
        self.wifi.tick(now)
        if self.registry.alarmed:
            macs, self.registry.alarmed = self.registry.alarmed, []
            self.warn(macs, again=True)
            self.next_refresh = self.next_save = 0
        if now >= self.next_refresh:
            self.refresh()
        if now >= self.next_save:
            self.save()
        self.root.after(250, self.tick)

    def save(self):
        """Writes the list, and says so when that fails."""
        self.next_save = time.monotonic() + 600
        if not self.registry.save():
            self.problem = f"The list can't be written to {self.registry.folder}"
            self.next_save = time.monotonic() + 30

    def plan_scan(self):
        """Works out when the next scan starts: after the interval, or never by itself."""
        self.next_scan = self.last_end + (self.every or float("inf"))

    def scan_now(self):
        """Starts a scan, without waiting until it is time."""
        self.next_scan = 0

    def look_now(self):
        """Looks at once for what the tab shows, devices or Wi-Fi networks."""
        (self.wifi.look_now if self.filter == "wifi" else self.scan_now)()

    def take_result(self, name, result, error):
        """Takes in what a job returned."""
        if name == "scan":
            self.scanning = False
            self.last_end = time.monotonic()
            self.plan_scan()
            if self.scans == 1:
                self.next_scan = min(self.next_scan, self.last_end + 1)
            self.problem = f"The last look failed: {error}" if error else ""
            if not error:
                self.take_scan(result)
            self.listen()
        elif name == "facts":
            if not error:
                for mac, found in result.items():
                    self.registry.add_facts(mac, found)
                self.save()
            else:
                self.registry.record("error", note=f"could not find out what the devices are: {error}")
            self.warn(self.waiting)
            self.waiting = []
        elif name == "pings" and not error:
            # A device can have several addresses. The fastest one counts.
            times = {mac: [result[ip] for ip in ips if ip in result] for mac, ips in self.found.items()}
            self.registry.pings = {mac: min(answers) for mac, answers in times.items() if answers}
        elif name == "wifi":
            self.wifi.take(result, error)
        elif name in CHECKS and not error and self.connection and self.home:
            # Without an answer, as when the internet is gone, the next check can tell more.
            if name == "mappings":
                alarms.take_mappings(self.registry, result)
            else:
                servers, answers = result
                alarms.take_servers(self.registry, self.connection, servers)
                alarms.take_answers(self.registry, self.connection, answers)
        self.refresh()

    def listen(self):
        """Opens what others can reach on this computer, but not on the network of somebody else: the ear for the devices
        that join, and the trap ports."""
        own = self.connection.ip if self.connection and self.home else ""
        if self.listener:
            self.listener.open(own)
        if self.trap:
            self.trap.open(own if self.is_on("traps") else "")
            ports = ", ".join(map(str, self.trap.get_ports()))
            self.registry.add_remark(self.registry.find(own), "traps", ports and f"These ports are traps: {ports}. Nothing is "
                                     "there, so you get a warning about who connects to them")

    def take_scan(self, result):
        """Takes in a scan: who is there, who is new, and who has to be asked what it is."""
        touched, self.touched = self.touched, {}
        if result is None:
            self.connection, self.found = None, {}
            self.registry.lose_network()
            return
        self.connection, self.found = result
        self.last_scan = time.strftime("%H:%M:%S")
        back = set(self.found) - self.registry.online
        sighting = self.registry.see(self.connection, self.found)
        self.home = sighting.home
        if not self.home:
            return
        if sighting.router:
            self.warn_router(*sighting.router)
        self.take_names()
        alarms.take_touches(self.registry, self.connection, touched)
        now = time.monotonic()
        if now >= self.next_names:
            self.next_names = now + ASK_NAMES
            back = set(self.found)
        # Who is asked what it is, and whose ports are checked too.
        todo, checked = {}, []
        for mac, ips in self.found.items():
            tries, when, where = self.asked.get(mac, (0, 0, set()))
            device = self.registry.devices[mac]
            unknown = not device.get_name() and not device.facts.get("model")
            # An address that it had before is not new: a computer with two network cards on the same network
            # answers for both of its addresses now with the one, now with the other.
            moved = not where.issuperset(ips)
            # After a while away it can be another device, which copied its MAC address.
            if moved or mac in sighting.back or now - when > ASK_AGAIN or (unknown and tries < TRIES):
                self.asked[mac] = (1 if moved or mac in sighting.back else tries + 1, now, where | set(ips))
                todo[mac] = ips
                checked.append(mac)
            elif unknown and mac in back and not device.facts.get("outside"):
                todo[mac] = ips
        self.waiting += [mac for mac in sighting.warn if mac not in self.waiting]
        if self.ping:
            # Before the questions to the devices, as these would keep them busy.
            self.worker.add("pings", self.ping, [ip for mac, ips in self.found.items() if mac not in self.registry.own
                                                 for ip in ips if ipaddress.ip_address(ip) in self.connection.network])
        if todo:
            ports = self.registry.settings.get("ports", True) is not False
            self.worker.add("facts", self.identify, self.connection, todo, checked if ports else [])
        else:
            self.warn(self.waiting)
            self.waiting = []
        if sighting.warn:
            self.save()

    def take_names(self, heard=()):
        """Takes in what devices said when they joined. One that no scan found yet gets it at the next one."""
        self.heard.update(heard)
        for mac in [mac for mac in self.heard if mac in self.registry.devices]:
            self.registry.add_facts(mac, self.heard.pop(mac))
            self.next_refresh = 0
        # Of those that no scan ever finds, only the last ones are kept.
        for mac in list(self.heard)[:-100]:
            del self.heard[mac]

    def take_touches(self, touched):
        """Takes in who touched a trap port. For a device that no scan found yet, the next one starts at once."""
        if not self.connection:
            return
        unknown = {ip for ip in touched if ipaddress.ip_address(ip) in self.connection.network and not self.registry.find(ip)}
        alarms.take_touches(self.registry, self.connection, {ip: ports for ip, ports in touched.items() if ip not in unknown})
        for ip in unknown:
            self.touched[ip] = sorted({*self.touched.get(ip, ()), *touched[ip]})
            self.scan_now()

    ############################################################################
    # The warnings

    def needs_look(self, mac):
        """Returns whether a device is worth a warning: you do not trust it, or something happened."""
        device = self.registry.devices.get(mac)
        return bool(device) and (device.trust != TRUSTED or bool(device.alarms))

    def warn(self, macs, again=False):
        """Warns about devices, in the window that is there already or a new one.

        With again something new happened, so the window shows once more, also when it is about them already.
        """
        macs = [mac for mac in macs if self.needs_look(mac) and (again or mac not in self.warned)]
        if macs:
            self.warned = list(dict.fromkeys([*self.warned, *macs]))
            self.show_notice()

    def show_notice(self):
        """Shows the warning about the devices in self.warned, or takes it away when there is none left."""
        if self.notice:
            self.notice.destroy()
            self.notice = None
        self.warned = list(filter(self.needs_look, self.warned))
        if not self.warned:
            return
        devices = [self.registry.devices[mac] for mac in self.warned]
        if len(devices) > 1:
            title = f"{len(devices)} devices on your network " \
                + ("to look at" if any(device.trust == TRUSTED for device in devices) else "that you do not trust")
            lines = [(self.get_short_line(device), "text", "body") for device in devices[:6]]
            if len(devices) > 6:
                lines.append((f"and {len(devices) - 6} more", "muted", "body"))
            buttons = (("Close", "TButton", self.close_notice), ("Show them", "Accent.TButton", self.show_warned))
        elif devices[0].trust == TRUSTED:
            device, own = devices[0], self.warned[0] in self.registry.own
            title = "A warning about " + ("this computer" if own else "a device that you trust")
            texts = self.registry.describe(device)
            lines = [(texts["name"], "text", "label"), (f"IP address: {texts['ip']}", "text", "body")]
            lines += [(text + ".", "bad", "body") for text in list(device.alarms.values())[-3:]]
            lines.append((ACCEPT + ".", "muted", "body"))
            buttons = (("Show", "TButton", self.show_warned),
                       *(() if own else (("Don't trust", "TButton", lambda: self.answer_notice(UNTRUSTED)),)),
                       ("Trust", "Accent.TButton", lambda: self.answer_notice(TRUSTED)))
        else:
            device = devices[0]
            known = device.trust == UNTRUSTED
            title = "A device that you do not trust is on your network" if known else "New device on your network"
            texts = self.registry.describe(device)
            lines = [(texts["name"], "text", "label")]
            lines += [(f"{COLUMNS[name][0]}: {texts[name]}", "text", "body") for name in ("model", "kind", "maker", "ip", "mac")
                      if texts[name]]
            lines += [(text + ".", "bad" if level == WARNING else "muted", "body")
                      for level, _, text in self.registry.get_notes(device) if level != INFO][:4]
            buttons = (("Show", "TButton", self.show_warned),
                       ("Don't trust", "TButton", lambda: self.answer_notice(UNTRUSTED)),
                       ("Trust", "Accent.TButton", lambda: self.answer_notice(TRUSTED)))
        self.notice = Notice(self, title, lines, buttons, self.close_notice)

    def get_short_line(self, device):
        """Returns a device in one line, for a warning about several."""
        texts = self.registry.describe(device)
        return f"{texts['ip']}   {device.get_name() or texts['model'] or texts['maker']}" \
            + (f"   {texts['security']}" if device.alarms else "")

    def answer_notice(self, trust):
        """Does what the user decided in the warning."""
        macs, self.warned = self.warned, []
        self.registry.set_trust(macs, trust)
        self.show_notice()
        self.refresh()

    def close_notice(self):
        """Closes the warning without a decision: it comes again when the device has been away."""
        self.warned = []
        self.show_notice()

    def show_warned(self):
        """Shows the devices of the warning in the table."""
        macs = self.warned
        self.close_notice()
        self.show()
        self.choose(macs)

    def warn_router(self, old, new):
        """Warns that the router has another MAC address than before. It comes again until you say that it is yours."""
        if self.router_notice:
            self.router_notice.destroy()

        def close():
            self.router_notice.destroy()
            self.router_notice = None

        def accept():
            self.registry.accept_router(new)
            self.save()
            close()

        device = self.registry.devices.get(new)
        owner = f", which was {device.get_name() or 'another device'} until now" if device and device.last != device.first else ""
        self.router_notice = Notice(self, "Your router has another MAC address", [
            (f"{self.connection.gateway} was {old} before, and now it is {new}{owner}.", "text", "body"),
            ("If you have a new router, all is well. If not, another device may pose as the router to read what "
             "goes through it. Look at the router before you type a password.", "text", "body"),
        ], (("Close", "TButton", close), ("It's mine", "Accent.TButton", accept)), close)

    def warn_wifi(self, points=()):
        """Warns about access points that have the name of your Wi-Fi and were not there before, until they are answered."""
        if self.wifi_notice:
            self.wifi_notice.destroy()
            self.wifi_notice = None
        self.strange += points
        if not self.strange:
            return

        def close():
            self.strange = []
            self.warn_wifi()

        def show():
            mac = self.strange[0].mac
            close()
            self.show()
            self.choose_filter("wifi")
            self.wifi.choose(mac)

        def accept():
            self.wifi.accept(self.strange)
            close()

        many = len(self.strange) > 1
        lines = []
        for point in self.strange[:6]:
            texts = self.wifi.describe(point)
            security = wifi.describe_security(point.security)
            lines.append((point.name, "text", "label"))
            lines.append((f"{point.mac}, {texts['maker']}, {security}, signal {texts['signal']}", "text", "body"))
        lines.append((("They have the name of your Wi-Fi, but they were" if many else "It has the name of your Wi-Fi, but it was")
                      + " not there before. With a new router, repeater or access point of yours all is well. If you have none, "
                      "this can be an imitation that reads what you send, so don't join it.", "text", "body"))
        self.wifi_notice = Notice(self, "Are these access points yours?" if many else "Is this access point yours?", lines, (
            ("Show", "TButton", show), ("They are mine" if many else "It's mine", "Accent.TButton", accept)), close)

    ############################################################################
    # What the window shows

    def get_rows(self):
        """Returns the devices that the filter and the search let through, in order, with their texts."""
        words = self.query.get().lower().split()
        rows = []
        for device in self.registry.devices.values():
            if self.filter in TRUST and device.trust != self.filter \
                    or self.filter == "online" and device.mac not in self.registry.online:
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

    def refresh(self):
        """Brings everything in the window up to date. What is chosen stays chosen."""
        self.next_refresh = time.monotonic() + 15
        self.table.fill([
            (device.mac, texts, device.trust if device.trust != TRUSTED else UNTRUSTED if device.alarms
             else "" if device.mac in self.registry.online else "gone")
            for device, texts in self.get_rows()])
        if self.filter == "history":
            self.show_history()
        elif self.filter == "wifi":
            self.wifi.refresh()
        devices = list(self.registry.devices.values())
        online = [device for device in devices if device.mac in self.registry.online]
        counts = {"all": len(devices), "online": len(online),
                  **{trust: sum(device.trust == trust for device in devices) for trust in TRUST}}
        for name, button in self.filter_buttons.items():
            text = dict((*FILTERS, *TABS))[name]
            button.configure(text=f"{text} {counts[name]}" if name in counts else text,
                             style="Chosen.TButton" if name == self.filter else "Filter.TButton")
        new = sum(device.trust == NEW for device in online)
        self.root.title(f"{TITLE}: {new} new" if new else TITLE)
        if self.tray:
            self.tray.set_state(f"{TITLE}: {len(online)} online" + (f", {new} new" if new else ""),
                                any(self.needs_look(device.mac) for device in online))
        self.show_state()
        self.show_log()
        self.show_details()

    def show_log(self):
        """Shows where the log file is, and whether the rows are in it."""
        path = self.registry.settings.get("log")
        if not path:
            self.log_button.pack_forget()
            self.log_text.configure(text="Writes the history to a file")
            return
        text = path
        if not self.registry.write_log():
            text = f"{len(self.registry.unwritten)} rows wait, as the file can't be written now. Is it open in Excel? {path}"
        self.log_text.configure(text=text)
        self.log_button.pack(side="left", padx=(0, self.scale(10)), before=self.log_text)

    def get_state(self):
        """Returns how the watch goes, for the line under the title."""
        if self.problem:
            state = self.problem
        elif self.scanning and not self.last_scan:
            state = "Looking for the devices on your network"
        elif not self.connection:
            state = "No network to watch: this computer is not connected, or a VPN is in the way"
        elif not self.home:
            state = f"{self.connection.network} is not watched"
        else:
            state = f"{len(self.registry.online)} of {len(self.registry.devices)} devices online on {self.connection.network}. " \
                    f"Last look at {self.last_scan}"
        if self.scanning and self.last_scan:
            state += ", looking now"
        elif self.last_scan and self.every >= 300:
            state += time.strftime(", the next at %H:%M", time.localtime(time.time() + self.next_scan - time.monotonic()))
        return state

    def show_state(self):
        """Shows how the looks go, and the line that asks for something."""
        self.interval_button.configure(text=f"Look {dict(INTERVALS).get(self.every, f'every {self.every} seconds')}")
        wifi_shows = self.filter == "wifi"
        self.status.configure(text=(self.wifi if wifi_shows else self).get_state())
        self.scan_button.state(["disabled" if (self.wifi.looking if wifi_shows else self.scanning) else "!disabled"])
        new = [device.mac for device in self.registry.devices.values() if device.trust == NEW]
        alarmed = [device.mac for device in self.registry.devices.values() if device.alarms and device.trust == TRUSTED]
        if self.connection and not self.home:
            text = "This looks like the network of somebody else, as none of your devices is on it. It is not watched."
            button, command = "Watch this network too", self.accept_network
        elif alarmed:
            names = ", ".join(self.registry.devices[mac].get_name() or mac for mac in alarmed[:3])
            text = f"There is a warning about {names}{' and others' if len(alarmed) > 3 else ''}. Look at it, and press Trust " \
                "when all is well."
            button, command = "Show them" if len(alarmed) > 1 else "Show it", lambda: self.choose(alarmed)
        elif new:
            many = len(new) > 1
            text = (f"{len(new)} devices are" if many else "1 device is") + " new. Do you know " \
                + ("them? Choose the ones that you know and press Trust, or trust them all." if many
                   else "it? Choose it and press Trust or Don't trust.")
            button, command = ("Trust all" if many else "Show it"), self.trust_all if many else self.show_new
        else:
            self.banner.grid_remove()
            return
        self.banner_text.configure(text=text)
        self.banner_button.configure(text=button, command=command)
        self.banner.grid(row=1, column=0, sticky="ew", padx=self.scale(18))

    def show_details(self):
        """Shows what is known about the chosen device or network."""
        if self.filter == "wifi":
            self.wifi_copy.state(["!disabled" if self.wifi.get_chosen() else "disabled"])
            self.wifi_mine.state(["!disabled" if self.wifi.can_accept() else "disabled"])
            self.show_card(*self.wifi.get_card())
            return
        chosen = self.get_chosen()
        device = self.registry.devices.get(chosen[0]) if chosen else None
        for button in self.buttons.values():
            button.state(["!disabled" if device else "disabled"])
        if self.labeled != (device.mac if device else ""):
            self.save_label()
            self.label.state(["!disabled"])
            self.label.delete(0, "end")
            self.label.insert(0, device.label if device else "")
            self.labeled = device.mac if device else ""
        self.label.state(["!disabled" if device and len(chosen) == 1 else "disabled"])
        if not device:
            self.show_card("No device chosen", "Choose one in the table", (), ())
            return
        texts = self.registry.describe(device)
        more = f" and {len(chosen) - 1} more" if len(chosen) > 1 else ""
        online = "online" if device.mac in self.registry.online else "not there now"
        self.show_card(texts["name"] + more, ", ".join(filter(None, (texts["kind"], texts["trust"].lower(), online))),
                       self.get_facts(device), self.registry.get_notes(device))

    def show_card(self, name, state, facts, notes):
        """Fills the bottom: the facts are pairs of a name and a value, and the notes are those about security."""
        self.chosen_name.configure(text=name)
        self.chosen_state.configure(text=state)
        # The parts of the two texts, each with its tags.
        facts = [part for name, value in facts for part in (f"{name}\t", ("fact", "muted"), f"{value}\n", "fact")]
        notes = [part for level, _, text in notes
                 for part in (("\u26a0" if level == WARNING else "\u2022") + f"\t{text}.\n", ("note", level))]
        if notes:
            notes = ["Security\n", "head", *notes]
        if (facts, notes) == self.shown_texts:
            return
        self.shown_texts = facts, notes
        for text, parts in zip(self.texts, self.shown_texts):
            text.configure(state="normal")
            text.delete("1.0", "end")
            if parts:
                text.insert("end", *parts)
            # Without the end of the last line, which would be an empty line to scroll to.
            text.delete("end-2c")
            text.configure(state="disabled")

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

    def get_events(self):
        """Returns the events that the search lets through, the newest first."""
        words = self.query.get().lower().split()
        return [event for event in reversed(self.registry.history) if all(word in " ".join(event).lower() for word in words)]

    def get_event_tag(self, event):
        """Returns how a line of the history looks: red for a warning, and for a new device until you trust it."""
        if event.what == "new device":
            return NEW if any(device.mac in event.text and device.trust != TRUSTED
                              for device in self.registry.devices.values()) else ""
        return UNTRUSTED if event.what in ("router changed", "error", *ALARMS) else ""

    def show_history(self):
        """Shows the newest events."""
        events = [(event, self.get_event_tag(event)) for event in self.get_events()[:500]]
        if events == self.shown_events:
            return
        self.shown_events = events
        self.history.delete(*self.history.get_children())
        for event, tag in events:
            self.history.insert("", "end", values=event, tags=(tag,))

    ############################################################################
    # What the user does

    def get_chosen(self):
        """Returns the MAC addresses of the chosen devices. The identifier of a row is its MAC address."""
        return [mac for mac in self.table.selection() if mac in self.registry.devices]

    def choose(self, macs):
        """Chooses devices in the table, and shows what is known about the first."""
        self.query.set("")
        self.choose_filter("all")
        macs = [mac for mac in macs if self.table.exists(mac)]
        self.table.selection_set(macs)
        if macs:
            self.table.show_row(macs[0])
        # Tk says that the choice changed only when the window shows.
        self.show_details()

    def choose_from_history(self, event):
        """Shows what is known about the device in the chosen line of the history."""
        chosen = self.history.selection()
        text = self.history.set(chosen[0], "text") if chosen else ""
        macs = [mac for mac in self.registry.devices if mac in text and self.table.exists(mac)]
        if macs:
            self.table.selection_set(macs[0])
            self.show_details()

    def choose_filter(self, name):
        """Shows only some of the devices, or another tab."""
        self.save_label()
        self.filter = name
        self.show_view()
        self.show_tools(self.wifi_tools if name == "wifi" else self.device_tools)
        self.wifi.show_adapters(self.wifi.adapters)
        if name == "wifi":
            self.wifi.open()
        self.refresh()

    def show_view(self):
        """Shows the table of the tab with its scroll bar, or the graph of the Wi-Fi networks, and takes the others away."""
        shown = {"history": self.history, "wifi": self.wifi.get_view()}.get(self.filter, self.table)
        for widget in (*self.bars, *self.bars.values(), self.wifi.graph):
            if widget in (shown, self.bars.get(shown)):
                widget.grid()
            else:
                widget.grid_remove()
        self.wifi.show_views()

    def show_tools(self, tools):
        """Shows what you can do with a device or with a network."""
        other = self.device_tools if tools is self.wifi_tools else self.wifi_tools
        if tools.winfo_manager():
            return
        if other is self.device_tools:
            # The bottom keeps the size that it has with the larger of the two, so that nothing jumps.
            left = self.device_tools.master
            left.update_idletasks()
            self.card.columnconfigure(0, minsize=left.winfo_reqwidth() + self.scale(18))
            self.card.rowconfigure(0, minsize=left.winfo_reqheight())
        other.pack_forget()
        tools.pack(anchor="w", fill="x")

    def set_trust(self, trust):
        """Makes the chosen devices trusted or not."""
        macs = self.get_chosen()
        self.registry.set_trust(macs, trust)
        if set(macs) & set(self.warned):
            self.warned = [mac for mac in self.warned if mac not in macs]
            self.show_notice()
        self.refresh()

    def trust_all(self):
        """Trusts all new devices."""
        self.registry.set_trust([device.mac for device in self.registry.devices.values() if device.trust == NEW], TRUSTED)
        self.show_notice()
        self.refresh()

    def show_new(self):
        """Chooses the new devices in the table."""
        self.choose([device.mac for device in self.registry.devices.values() if device.trust == NEW])

    def save_label(self):
        """Gives the device whose label was typed its new name."""
        device = self.registry.devices.get(self.labeled)
        if device and self.label.get().strip() != device.label:
            self.registry.set_label(device.mac, self.label.get())
            self.refresh()

    def check_chosen(self):
        """Finds out again what the chosen devices are, and which ports are open."""
        devices = {mac: self.registry.devices[mac].ips for mac in self.get_chosen() if self.registry.devices[mac].ips}
        if devices and self.connection and self.home:
            self.worker.add("facts", self.identify, self.connection, devices, list(devices))
            self.status.configure(text=f"Checking {len(devices)} device{'s' if len(devices) > 1 else ''}, which takes up to a minute")

    def forget_chosen(self):
        """Takes the chosen devices out of the list."""
        self.registry.forget(self.get_chosen())
        self.labeled = ""
        self.refresh()

    def copy(self, text):
        """Copies a text."""
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    def copy_details(self):
        """Copies what is known about the chosen devices."""
        parts = []
        for mac in self.get_chosen():
            device = self.registry.devices[mac]
            lines = [self.registry.describe(device)["name"], *(f"{name}: {value}" for name, value in self.get_facts(device)),
                     *(text for _, _, text in self.registry.get_notes(device))]
            parts.append("\n".join(lines))
        self.copy("\n\n".join(parts))

    def copy_list(self):
        """Copies what the tab shows, to paste it in a spreadsheet."""
        if self.filter == "history":
            what, rows = "lines", [("Time", "What happened", "Device"), *self.get_events()]
        else:
            tab, what = (self.wifi, "access points") if self.filter == "wifi" else (self, "devices")
            names = [name for name, (heading, _, _) in tab.table.columns.items() if heading]
            rows = [[tab.table.columns[name][0] for name in names]]
            rows += [[texts[name] for name in names] for _, texts in tab.get_rows()]
        self.copy("\n".join("\t".join(map(quote_cell, row)) for row in rows))
        self.status.configure(text=f"{len(rows) - 1} {what} copied: paste them in a spreadsheet")

    def accept_network(self):
        """Watches the network that this computer is on from now on."""
        self.registry.accept_router(find_router(self.connection, self.found))
        self.scan_now()

    def set_interval(self):
        """Takes the interval that the user chose."""
        self.every = self.registry.settings["every"] = self.interval.get()
        self.plan_scan()
        self.wifi.plan_look()
        self.save()
        self.show_state()

    def ask_log_file(self):
        """Asks where to keep the log file. Returns its path, or an empty text."""
        folder = Path.home() / "Documents"
        return filedialog.asksaveasfilename(
            parent=self.root, title="Where to keep the log file", defaultextension=".csv", filetypes=(("CSV", "*.csv"),),
            initialdir=folder if folder.is_dir() else Path.home(), initialfile="LAN Watch log.csv", confirmoverwrite=False)

    def set_log(self, on):
        """Starts a log file, in a place that it asks for, or ends it. A file that is there goes on."""
        path = self.ask_log_file() if on else ""
        if path and not is_log(path):
            messagebox.showerror(TITLE, f"{path} is not a log of this app, so it stays as it is. Choose another name.",
                                 parent=self.root)
            path = ""
        if path or self.registry.settings.get("log"):
            self.registry.set_log(path)
        self.switches["log"].value = bool(path)
        self.switches["log"].draw()
        self.show_log()

    def open_log(self):
        """Opens the log file in the program that the system has for it."""
        path = self.registry.settings.get("log")
        try:
            if WINDOWS:
                os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as error:
            self.log_text.configure(text=f"It can't be opened: {error}")

    def set_ports(self, on):
        """Turns the check of the open ports on or off."""
        self.registry.settings["ports"] = on
        self.save()

    def is_on(self, name):
        """Returns whether a check is on. Only those of CHOICES can be off."""
        return self.registry.settings.get(name, True)

    def set_choice(self, name):
        """Turns one of the other checks on or off. What they found shows again after the next ones."""
        self.registry.settings[name] = self.choices[name].get()
        self.registry.remarks = {}
        self.next_checks = dict.fromkeys(self.checks, 0)
        self.listen()
        self.save()
        self.refresh()

    def set_autostart(self, on):
        """Starts the app after every login, or not any more."""
        if self.registry.folder:
            write_autostart(on)

    def set_dark(self, on):
        """Changes the theme, and remembers it."""
        self.theme = "dark" if on else "light"
        self.registry.settings["theme"] = self.theme
        self.save()
        self.apply_theme()

    ############################################################################
    # The window and the icon beside the clock

    def show(self):
        """Shows the window, above the others."""
        if not self.quiet:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()

    def hide(self):
        """Takes the window away, to the icon beside the clock. Without that icon it stays in the taskbar."""
        if self.tray and self.tray.shown:
            self.root.withdraw()
        elif not self.quiet:
            self.root.iconify()

    def close_window(self):
        """Keeps watching when the window closes, where there is an icon to open it again. Elsewhere it ends."""
        if not WINDOWS:
            self.quit()
            return
        self.hide()
        if self.tray and self.tray.shown and not self.registry.settings.get("told"):
            self.registry.settings["told"] = True
            self.save()
            self.tray.show_message("LAN Watch keeps watching", "Click this icon to open the window. Right-click it to quit.")

    def quit(self):
        """Ends the app."""
        self.save_label()
        self.registry.record("stopped")
        self.registry.save()
        self.worker.stop()
        if self.tray:
            self.tray.close()
        self.root.destroy()


def main():
    """Starts the app, or shows the window of the one that runs already."""
    options = sys.argv[1:]
    enable_dpi_awareness()
    if "--smoke-test" in options or "--demo" in options:
        from planwatch.demo import run_demo, run_smoke_test

        sys.exit(run_smoke_test() if "--smoke-test" in options else run_demo())
    folder = get_folder()
    lock = take_lock(folder)
    if not lock:
        (folder / "show").touch()
        return
    (folder / "show").unlink(missing_ok=True)
    refresh_autostart()
    makers = Makers(folder)
    makers.read()
    worker = Worker()
    worker.start()
    # The download can take a minute, and nothing waits for it.
    worker.add_apart("makers", makers.update)
    root = tk.Tk()
    tray = Tray(TITLE) if WINDOWS else None
    if tray:
        tray.open()
    registry = Registry(folder, makers)
    registry.record("started")
    app = App(root, registry, worker, lambda rounds: network.look(worker.wait, rounds), identify,
              lambda fresh, adapter: wifi.look(worker.wait, fresh, adapter), tray, Listener(), Trap(),
              {"mappings": find_mappings, "addresses": check_addresses}, ping_all)
    if "--hidden" in options:
        app.hide()
    else:
        app.show()
    root.mainloop()
    lock.close()
