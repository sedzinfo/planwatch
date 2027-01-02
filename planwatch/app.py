"""The window of the app: its parts from the top to the bottom, and what they share, such as the colors and the fonts.

The window does nothing that takes time. Scans and the questions to devices are jobs of a Worker, and the
window takes their results four times a second. It needs only the Python standard library.
"""

import base64
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
from tkinter import ttk

from planwatch import network, wifi
from planwatch.autostart import refresh_autostart
from planwatch.details import Details
from planwatch.device_tab import DeviceTab
from planwatch.devices import NEW, TRUST, TRUSTED, UNTRUSTED, Registry, find_router, quote_cell
from planwatch.dhcp import Listener
from planwatch.helpers import (
    TITLE, WINDOWS, enable_dpi_awareness, get_folder, get_system_theme, get_work_area, pick_font_family, set_text_scaling,
    set_title_bar, take_lock,
)
from planwatch.history_tab import HistoryTab
from planwatch.icon import make_png
from planwatch.identify import Makers, find_mappings, identify
from planwatch.names import check_addresses
from planwatch.notices import Notices
from planwatch.ping import ping_all
from planwatch.settings_bar import SettingsBar
from planwatch.theme import FONTS, THEMES, set_styles
from planwatch.trap import Trap
from planwatch.tray import Tray
from planwatch.watch import INTERVALS, Watch
from planwatch.wifi_tab import WifiTab
from planwatch.worker import Worker

FILTERS = (("all", "All"), (NEW, "New"), (UNTRUSTED, "Not trusted"), (TRUSTED, "Trusted"), ("online", "Online"))
# The tabs beside these: they show something else than the devices.
TABS = (("history", "History"), ("wifi", "Wi-Fi"))


class App:
    """The window, with its parts: the three tabs, the details below them, the settings, and the warnings beside it.

    Each part has a file and a class of its own, and reaches the others through the App. look_wifi returns the access points
    around: the function of wifi.py, or a made-up one. Watch tells what look, identify, listener, trap, checks, ping and every
    are. With quiet no window shows, for the tests.
    """

    def __init__(self, root, registry, worker, look, identify, look_wifi, tray=None, listener=None, trap=None, checks=None,
                 ping=None, every=None, quiet=False):
        self.root, self.registry, self.worker, self.tray = root, registry, worker, tray
        self.look_wifi, self.quiet = look_wifi, quiet
        self.watch = Watch(self, look, identify, listener, trap, checks, ping, every)
        self.notices = Notices(self)
        # Which devices show, or which other tab: a name in FILTERS or TABS.
        self.filter = "all"
        # When the window is brought up to date and the list is written next, by the clock of time.monotonic().
        self.next_refresh = self.next_save = 0
        self.show_file = registry.folder / "show" if registry.folder else None
        theme = registry.settings.get("theme")
        self.theme = theme if theme in THEMES else get_system_theme()

        root.withdraw()
        root.title(TITLE)
        root.report_callback_exception = self.report_error
        self.unit = self.get_unit()
        family = pick_font_family(root)
        set_text_scaling(root, family)
        self.fonts = {name: tkfont.Font(root=root, family=family, size=-self.scale(size), weight=weight)
                      for name, (size, weight) in FONTS.items()}
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.pictures = [tk.PhotoImage(master=root, data=base64.b64encode(make_png(size))) for size in (48, 32, 16)]
        root.iconphoto(True, *self.pictures)
        # The plain widgets with the names of their colors, for a change of the theme.
        self.painted = []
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
    # What the parts of the window are made of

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

    ############################################################################
    # The parts of the window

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
        # Its buttons belong to the tabs, so these come first.
        self.details = Details(self)
        self.settings_bar = SettingsBar(self)
        root.bind("<Configure>", self.details.fit_height)

    def build_header(self):
        """Makes the top: the title, the state of the watch, and when to look for devices."""
        s, every = self.scale, self.watch.every
        header = self.paint(tk.Frame(self.root, padx=s(18), pady=s(12)), bg="page")
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        self.add_label(header, "page", font="title", text=TITLE).grid(row=0, column=0, sticky="w")
        self.status = self.add_label(header, "page", "muted")
        self.status.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.tools = self.paint(tk.Frame(header), bg="page")
        self.tools.grid(row=0, column=1, sticky="e")
        self.interval = tk.IntVar(self.root, every if every in dict(INTERVALS) else -1)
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
        place = self.paint(tk.Frame(self.root, padx=self.scale(18)), bg="page")
        place.grid(row=3, column=0, sticky="nsew")
        place.columnconfigure(0, weight=1)
        place.rowconfigure(0, weight=1)
        self.device_tab = DeviceTab(self, place)
        self.history_tab = HistoryTab(self, place)
        self.wifi_tab = WifiTab(self, place, self.look_wifi)
        # The scroll bar of each table.
        self.bars = {}
        for table in (self.device_tab.table, self.history_tab.table, self.wifi_tab.table):
            bar = ttk.Scrollbar(place, orient="vertical", command=table.yview)
            table.configure(yscrollcommand=bar.set)
            table.grid(row=0, column=0, sticky="nsew")
            bar.grid(row=0, column=1, sticky="ns")
            self.bars[table] = bar
        self.show_view()

    def apply_theme(self):
        """Gives everything the colors of the theme."""
        c, dark = THEMES[self.theme], self.theme == "dark"
        self.colors = c
        for widget, colors in self.painted:
            widget.configure(**{option: c[name] for option, name in colors.items()})
        for switch in self.settings_bar.switches.values():
            switch.draw()
        set_styles(self.style, c, self.fonts, self.scale, dark)
        # New devices are red too until you trust them, and bold.
        for table in self.bars:
            table.tag_configure(NEW, foreground=c["bad"], font=self.fonts["label"])
            table.tag_configure(UNTRUSTED, foreground=c["bad"])
            table.tag_configure("gone", foreground=c["muted"])
        self.details.set_colors(c)
        set_title_bar(self.root, dark)
        self.refresh()
        if self.notices.notice:
            self.notices.show_notice()

    ############################################################################
    # What happens by itself

    def tick(self):
        """Runs four times a second: takes results and wishes, and starts the next scan when it is time."""
        for name, result, error in self.worker.take():
            self.take_result(name, result, error)
        for wish in self.tray.take() if self.tray else ():
            {"open": self.show, "look": self.watch.scan_now, "quit": self.quit}[wish]()
            if wish == "quit":
                return
        # Somebody started the app again: it runs already, so its window shows.
        if self.show_file and self.show_file.exists():
            self.show_file.unlink(missing_ok=True)
            self.show()
        now = time.monotonic()
        self.watch.tick(now)
        self.wifi_tab.tick(now)
        if self.registry.alarmed:
            macs, self.registry.alarmed = self.registry.alarmed, []
            self.notices.warn(macs, again=True)
            self.next_refresh = self.next_save = 0
        if now >= self.next_refresh:
            self.refresh()
        if now >= self.next_save:
            self.save()
        self.root.after(250, self.tick)

    def take_result(self, name, result, error):
        """Takes in what a job returned."""
        if name == "wifi":
            self.wifi_tab.take(result, error)
        else:
            self.watch.take_result(name, result, error)
        self.refresh()

    def save(self):
        """Writes the list, and says so when that fails."""
        self.next_save = time.monotonic() + 600
        if not self.registry.save():
            self.watch.problem = f"The list can't be written to {self.registry.folder}"
            self.next_save = time.monotonic() + 30

    ############################################################################
    # What the window shows

    def refresh(self):
        """Brings everything in the window up to date. What is chosen stays chosen."""
        self.next_refresh = time.monotonic() + 15
        self.device_tab.refresh()
        if self.filter == "history":
            self.history_tab.show_history()
        elif self.filter == "wifi":
            self.wifi_tab.refresh()
        self.show_counts()
        self.show_state()
        self.settings_bar.show_log()
        self.details.show_details()

    def show_counts(self):
        """Shows how many devices there are: on the filters, in the title of the window, and at the icon beside the clock."""
        devices = list(self.registry.devices.values())
        online = [device for device in devices if device.mac in self.registry.online]
        counts = {"all": len(devices), "online": len(online),
                  **{trust: sum(device.trust == trust for device in devices) for trust in TRUST}}
        for name, text in (*FILTERS, *TABS):
            self.filter_buttons[name].configure(text=f"{text} {counts[name]}" if name in counts else text,
                                                style="Chosen.TButton" if name == self.filter else "Filter.TButton")
        new = sum(device.trust == NEW for device in online)
        self.root.title(f"{TITLE}: {new} new" if new else TITLE)
        if self.tray:
            self.tray.set_state(f"{TITLE}: {len(online)} online" + (f", {new} new" if new else ""),
                                any(self.registry.needs_look(device.mac) for device in online))

    def show_state(self):
        """Shows how the looks go, and the line that asks for something."""
        every, wifi_shows = self.watch.every, self.filter == "wifi"
        self.interval_button.configure(text=f"Look {dict(INTERVALS).get(every, f'every {every} seconds')}")
        self.status.configure(text=(self.wifi_tab if wifi_shows else self.watch).get_state())
        self.scan_button.state(["disabled" if (self.wifi_tab.looking if wifi_shows else self.watch.scanning) else "!disabled"])
        wish = self.get_wish()
        if wish:
            text, button, command = wish
            self.banner_text.configure(text=text)
            self.banner_button.configure(text=button, command=command)
            self.banner.grid(row=1, column=0, sticky="ew", padx=self.scale(18))
        else:
            self.banner.grid_remove()

    def get_wish(self):
        """Returns what the line under the title asks for: a text, and the text and the command of its button. Or None."""
        tab = self.device_tab
        if self.watch.connection and not self.watch.home:
            return ("This looks like the network of somebody else, as none of your devices is on it. It is not watched.",
                    "Watch this network too", self.accept_network)
        alarmed = [device for device in self.registry.devices.values() if device.alarms and device.trust == TRUSTED]
        if alarmed:
            names = ", ".join(device.get_name() or device.mac for device in alarmed[:3]) + (" and others" if len(alarmed) > 3 else "")
            return (f"There is a warning about {names}. Look at it, and press Trust when all is well.",
                    "Show them" if len(alarmed) > 1 else "Show it", lambda: tab.choose([device.mac for device in alarmed]))
        new = tab.get_new()
        if len(new) > 1:
            return (f"{len(new)} devices are new. Do you know them? Choose the ones that you know and press Trust, or trust them all.",
                    "Trust all", tab.trust_all)
        if new:
            return "1 device is new. Do you know it? Choose it and press Trust or Don't trust.", "Show it", tab.show_new
        return None

    def show_view(self):
        """Shows the table of the tab with its scroll bar, or the graph of the Wi-Fi networks, and takes the others away."""
        shown = {"history": self.history_tab.table, "wifi": self.wifi_tab.get_view()}.get(self.filter, self.device_tab.table)
        for widget in (*self.bars, *self.bars.values(), self.wifi_tab.graph):
            if widget in (shown, self.bars.get(shown)):
                widget.grid()
            else:
                widget.grid_remove()
        self.wifi_tab.show_views()

    ############################################################################
    # What the user does

    def choose_filter(self, name):
        """Shows only some of the devices, or another tab."""
        self.details.save_label()
        self.filter = name
        self.show_view()
        self.details.show_tools(self.details.wifi_tools if name == "wifi" else self.details.device_tools)
        self.wifi_tab.show_adapters(self.wifi_tab.adapters)
        if name == "wifi":
            self.wifi_tab.open()
        self.refresh()

    def look_now(self):
        """Looks at once for what the tab shows, devices or Wi-Fi networks."""
        (self.wifi_tab.look_now if self.filter == "wifi" else self.watch.scan_now)()

    def accept_network(self):
        """Watches the network that this computer is on from now on."""
        self.registry.accept_router(find_router(self.watch.connection, self.watch.found))
        self.watch.scan_now()

    def copy(self, text):
        """Copies a text."""
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    def copy_list(self):
        """Copies what the tab shows, to paste it in a spreadsheet."""
        if self.filter == "history":
            what, rows = "lines", [("Time", "What happened", "Device"), *self.history_tab.get_events()]
        else:
            tab, what = (self.wifi_tab, "access points") if self.filter == "wifi" else (self.device_tab, "devices")
            names = [name for name, (heading, _, _) in tab.table.columns.items() if heading]
            rows = [[tab.table.columns[name][0] for name in names]]
            rows += [[texts[name] for name in names] for _, texts in tab.get_rows()]
        self.copy("\n".join("\t".join(map(quote_cell, row)) for row in rows))
        self.status.configure(text=f"{len(rows) - 1} {what} copied: paste them in a spreadsheet")

    def set_interval(self):
        """Takes the interval that the user chose."""
        self.watch.every = self.registry.settings["every"] = self.interval.get()
        self.watch.plan_scan()
        self.wifi_tab.plan_look()
        self.save()
        self.show_state()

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
        self.details.save_label()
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
