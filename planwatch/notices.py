"""The warnings: small windows at the bottom right of the screen that stay until they are answered.

One is about the devices that need a look, one about a router with another MAC address, and one about access points that
have the name of your Wi-Fi. What is worth a warning is decided in devices.py and alarms.py.
"""

import tkinter as tk
from tkinter import ttk

from planwatch.device_tab import COLUMNS
from planwatch.devices import TRUSTED, UNTRUSTED
from planwatch.helpers import TITLE, WINDOWS, get_work_area, set_title_bar
from planwatch.security import ACCEPT, INFO, WARNING
from planwatch.wifi import describe_security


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


class Notices:
    """The warnings that show now, each of them None when it does not show."""

    def __init__(self, app):
        self.app, self.registry = app, app.registry
        self.notice = self.router_notice = self.wifi_notice = None
        # The devices in the warning that shows, by MAC address.
        self.warned = []
        # The access points in the warning about those with the name of your Wi-Fi.
        self.strange = []

    ############################################################################
    # Devices

    def warn(self, macs, again=False):
        """Warns about devices, in the window that is there already or a new one.

        With again something new happened, so the window shows once more, also when it is about them already.
        """
        macs = [mac for mac in macs if self.registry.needs_look(mac) and (again or mac not in self.warned)]
        if macs:
            self.warned = list(dict.fromkeys([*self.warned, *macs]))
            self.show_notice()

    def show_notice(self):
        """Shows the warning about the devices in self.warned, or takes it away when there is none left."""
        if self.notice:
            self.notice.destroy()
            self.notice = None
        self.warned = list(filter(self.registry.needs_look, self.warned))
        if not self.warned:
            return
        devices = [self.registry.devices[mac] for mac in self.warned]
        if len(devices) > 1:
            parts = self.describe_several(devices)
        elif devices[0].trust == TRUSTED:
            parts = self.describe_trusted(devices[0])
        else:
            parts = self.describe_stranger(devices[0])
        self.notice = Notice(self.app, *parts, self.close_notice)

    def describe_several(self, devices):
        """Returns the title, the lines and the buttons of a warning about several devices."""
        title = f"{len(devices)} devices on your network " \
            + ("to look at" if any(device.trust == TRUSTED for device in devices) else "that you do not trust")
        lines = [(self.get_short_line(device), "text", "body") for device in devices[:6]]
        if len(devices) > 6:
            lines.append((f"and {len(devices) - 6} more", "muted", "body"))
        return title, lines, (("Close", "TButton", self.close_notice), ("Show them", "Accent.TButton", self.show_warned))

    def describe_trusted(self, device):
        """Returns the title, the lines and the buttons of a warning about what a device did that you trust."""
        own = device.mac in self.registry.own
        title = "A warning about " + ("this computer" if own else "a device that you trust")
        texts = self.registry.describe(device)
        lines = [(texts["name"], "text", "label"), (f"IP address: {texts['ip']}", "text", "body")]
        lines += [(text + ".", "bad", "body") for text in list(device.alarms.values())[-3:]]
        lines.append((ACCEPT + ".", "muted", "body"))
        return title, lines, (("Show", "TButton", self.show_warned),
                              *(() if own else (("Don't trust", "TButton", lambda: self.answer_notice(UNTRUSTED)),)),
                              ("Trust", "Accent.TButton", lambda: self.answer_notice(TRUSTED)))

    def describe_stranger(self, device):
        """Returns the title, the lines and the buttons of a warning about a device that is new, or that you do not trust."""
        known = device.trust == UNTRUSTED
        title = "A device that you do not trust is on your network" if known else "New device on your network"
        texts = self.registry.describe(device)
        lines = [(texts["name"], "text", "label")]
        lines += [(f"{COLUMNS[name][0]}: {texts[name]}", "text", "body") for name in ("model", "kind", "maker", "ip", "mac")
                  if texts[name]]
        lines += [(text + ".", "bad" if level == WARNING else "muted", "body")
                  for level, _, text in self.registry.get_notes(device) if level != INFO][:4]
        return title, lines, (("Show", "TButton", self.show_warned),
                              ("Don't trust", "TButton", lambda: self.answer_notice(UNTRUSTED)),
                              ("Trust", "Accent.TButton", lambda: self.answer_notice(TRUSTED)))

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
        self.app.refresh()

    def close_notice(self):
        """Closes the warning without a decision: it comes again when the device has been away."""
        self.warned = []
        self.show_notice()

    def show_warned(self):
        """Shows the devices of the warning in the table."""
        macs = self.warned
        self.close_notice()
        self.app.show()
        self.app.device_tab.choose(macs)

    def drop(self, macs):
        """Takes devices out of the warning that shows, as the user decided about them elsewhere."""
        if set(macs) & set(self.warned):
            self.warned = [mac for mac in self.warned if mac not in macs]
            self.show_notice()

    ############################################################################
    # The router

    def warn_router(self, old, new):
        """Warns that the router has another MAC address than before. It comes again until you say that it is yours."""
        if self.router_notice:
            self.router_notice.destroy()

        def close():
            self.router_notice.destroy()
            self.router_notice = None

        def accept():
            self.registry.accept_router(new)
            self.app.save()
            close()

        device = self.registry.devices.get(new)
        owner = f", which was {device.get_name() or 'another device'} until now" if device and device.last != device.first else ""
        self.router_notice = Notice(self.app, "Your router has another MAC address", [
            (f"{self.app.watch.connection.gateway} was {old} before, and now it is {new}{owner}.", "text", "body"),
            ("If you have a new router, all is well. If not, another device may pose as the router to read what "
             "goes through it. Look at the router before you type a password.", "text", "body"),
        ], (("Close", "TButton", close), ("It's mine", "Accent.TButton", accept)), close)

    ############################################################################
    # Wi-Fi

    def warn_wifi(self, points=()):
        """Warns about access points that have the name of your Wi-Fi and were not there before, until they are answered."""
        if self.wifi_notice:
            self.wifi_notice.destroy()
            self.wifi_notice = None
        self.strange += points
        if not self.strange:
            return
        tab = self.app.wifi_tab

        def close():
            self.strange = []
            self.warn_wifi()

        def show():
            mac = self.strange[0].mac
            close()
            self.app.show()
            self.app.choose_filter("wifi")
            tab.choose(mac)

        def accept():
            tab.accept(self.strange)
            close()

        many = len(self.strange) > 1
        lines = []
        for point in self.strange[:6]:
            texts = tab.describe(point)
            security = describe_security(point.security)
            lines.append((point.name, "text", "label"))
            lines.append((f"{point.mac}, {texts['maker']}, {security}, signal {texts['signal']}", "text", "body"))
        lines.append((("They have the name of your Wi-Fi, but they were" if many else "It has the name of your Wi-Fi, but it was")
                      + " not there before. With a new router, repeater or access point of yours all is well. If you have none, "
                      "this can be an imitation that reads what you send, so don't join it.", "text", "body"))
        self.wifi_notice = Notice(self.app, "Are these access points yours?" if many else "Is this access point yours?", lines, (
            ("Show", "TButton", show), ("They are mine" if many else "It's mine", "Accent.TButton", accept)), close)
