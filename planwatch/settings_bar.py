"""The last row of the window: the switches, the menu of the checks that can be turned off, and the log file."""

import os
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from planwatch.autostart import read_autostart, write_autostart
from planwatch.devices import is_log
from planwatch.helpers import TITLE, WINDOWS, create_round_rect

# The checks that the user can turn off in a menu: the name in the settings, and the text.
CHOICES = (
    ("traps", "Trap ports on this computer"), ("wifi", "Imitations of your Wi-Fi"), ("addresses", "False addresses (DHCP and DNS)"),
)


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


class SettingsBar:
    """The switches and the menu. What the user chooses is kept in registry.settings."""

    def __init__(self, app):
        self.app, self.registry = app, app.registry
        s, settings = app.scale, app.registry.settings
        bar = app.paint(tk.Frame(app.root, padx=s(18)), bg="page")
        bar.grid(row=5, column=0, sticky="ew", pady=(0, s(12)))
        self.switches = {}
        for name, text, value, command in (
            ("ports", "Check open ports", settings.get("ports", True), self.set_ports),
            ("start", "Start with Windows" if WINDOWS else "Start after login",
             bool(self.registry.folder and read_autostart()), self.set_autostart),
            ("dark", "Dark mode", app.theme == "dark", app.set_dark),
            ("log", "Log file", bool(settings.get("log")), self.set_log),
        ):
            self.switches[name] = Switch(bar, app, text, value, command)
            self.switches[name].pack(side="left", padx=(0, s(18)))
        self.choices_button, menu = app.add_choice(bar)
        self.choices_button.configure(text="More checks")
        self.choices_button.pack(side="left", padx=(0, s(18)), after=self.switches["ports"])
        self.choices = {}
        for name, text in CHOICES:
            self.choices[name] = tk.BooleanVar(app.root, app.watch.is_on(name))
            menu.add_checkbutton(label=text, variable=self.choices[name], command=lambda name=name: self.set_choice(name))
        self.log_button = ttk.Button(bar, text="Open", command=self.open_log)
        self.log_text = app.add_label(bar, "page", "muted", "small")
        self.log_text.pack(side="left", fill="x", expand=True)
        self.show_log()

    ############################################################################
    # The checks and the start

    def set_ports(self, on):
        """Turns the check of the open ports on or off."""
        self.registry.settings["ports"] = on
        self.app.save()

    def set_choice(self, name):
        """Turns one of the other checks on or off. What they found shows again after the next ones."""
        self.registry.settings[name] = self.choices[name].get()
        self.app.watch.restart_checks()
        self.app.save()
        self.app.refresh()

    def set_autostart(self, on):
        """Starts the app after every login, or not any more."""
        if self.registry.folder:
            write_autostart(on)

    ############################################################################
    # The log file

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
        self.log_button.pack(side="left", padx=(0, self.app.scale(10)), before=self.log_text)

    def ask_log_file(self):
        """Asks where to keep the log file. Returns its path, or an empty text."""
        folder = Path.home() / "Documents"
        return filedialog.asksaveasfilename(
            parent=self.app.root, title="Where to keep the log file", defaultextension=".csv", filetypes=(("CSV", "*.csv"),),
            initialdir=folder if folder.is_dir() else Path.home(), initialfile="LAN Watch log.csv", confirmoverwrite=False)

    def set_log(self, on):
        """Starts a log file, in a place that it asks for, or ends it. A file that is there goes on."""
        path = self.ask_log_file() if on else ""
        if path and not is_log(path):
            messagebox.showerror(TITLE, f"{path} is not a log of this app, so it stays as it is. Choose another name.",
                                 parent=self.app.root)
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
