"""The bottom of the window: what is known about the chosen device or access point, and what you can do with it."""

import tkinter as tk
from tkinter import ttk

from planwatch.devices import TRUSTED, UNTRUSTED
from planwatch.security import INFO, WARNING


class HidingScrollbar(ttk.Scrollbar):
    """A scroll bar that shows only when there is something to scroll."""

    def set(self, first, last):
        """Takes in which part of the text shows, from 0 to 1."""
        if float(first) <= 0 and float(last) >= 1:
            self.grid_remove()
        else:
            self.grid()
        super().set(first, last)


class Details:
    """The card with the name, the buttons and two texts: what is known, and what matters for security.

    A tab says with get_card() what the card shows. The buttons are those for a device, or those for an access point.
    """

    def __init__(self, app):
        self.app = app
        # Whether the window is too low for everything.
        self.low = False
        # What the two texts show. They are written only when it changes, or they would jump back to their start while the
        # user reads them.
        self.shown_texts = None
        # The label belongs to one device, also when another one is chosen before it is saved.
        self.labeled = ""
        s = app.scale
        outside = app.paint(tk.Frame(app.root, padx=s(18), pady=s(14)), bg="page")
        outside.grid(row=4, column=0, sticky="ew")
        outside.columnconfigure(0, weight=1)
        card = self.card = app.paint(tk.Frame(outside, padx=s(16), pady=s(12)), bg="card")
        card.grid(row=0, column=0, sticky="ew")
        # An IP and a MAC address fit in the first. The scroll bars have their room also when they do not show, or
        # the lines would break in other places with them.
        card.columnconfigure(1, weight=1, minsize=s(270))
        card.columnconfigure(3, weight=6)
        for column in (2, 4):
            card.columnconfigure(column, minsize=s(18))
        self.build_tools()
        self.texts = [self.add_text(column) for column in (1, 3)]

    ############################################################################
    # Its parts

    def build_tools(self):
        """Makes the left side: the name of what is chosen, and the buttons for an access point and for a device."""
        app, s = self.app, self.app.scale
        left = app.paint(tk.Frame(self.card), bg="card")
        left.grid(row=0, column=0, sticky="nw", padx=(0, s(18)))
        self.chosen_name = app.add_label(left, "card", font="big", width=24)
        self.chosen_name.pack(anchor="w")
        self.chosen_state = app.add_label(left, "card", "muted")
        self.chosen_state.pack(anchor="w", pady=(0, s(8)))
        self.wifi_tools, self.device_tools = (app.paint(tk.Frame(left), bg="card") for _ in range(2))
        self.wifi_copy = ttk.Button(self.wifi_tools, text="Copy", command=app.wifi_tab.copy_chosen)
        self.wifi_copy.pack(side="left")
        self.wifi_mine = ttk.Button(self.wifi_tools, text="It's mine", command=app.wifi_tab.accept_chosen)
        self.wifi_mine.pack(side="left", padx=(s(6), 0))
        self.device_tools.pack(anchor="w", fill="x")
        app.add_label(self.device_tools, "card", "muted", "small", text="Your name for it").pack(anchor="w")
        self.label = ttk.Entry(self.device_tools, font=app.fonts["body"])
        self.label.pack(anchor="w", fill="x", pady=(0, s(10)))
        self.label.bind("<Return>", lambda event: self.save_label())
        self.label.bind("<FocusOut>", lambda event: self.save_label())
        self.buttons = {}
        tab = app.device_tab
        for row in ((("Trust", lambda: tab.set_trust(TRUSTED)), ("Don't trust", lambda: tab.set_trust(UNTRUSTED))),
                    (("Check now", tab.check_chosen), ("Copy", tab.copy_details), ("Forget", tab.forget_chosen))):
            line = self.more_buttons = app.paint(tk.Frame(self.device_tools), bg="card")
            line.pack(anchor="w", pady=(0, s(6)))
            for text, command in row:
                self.buttons[text] = ttk.Button(line, text=text, command=command)
                self.buttons[text].pack(side="left", padx=(0, s(6)))

    def add_text(self, column):
        """Returns a new text in a column of the card, with its scroll bar."""
        app, s = self.app, self.app.scale
        text = tk.Text(self.card, height=10, width=10, wrap="word", relief="flat", borderwidth=0, highlightthickness=0,
                       font=app.fonts["body"], cursor="arrow", padx=s(4), pady=0, spacing3=s(2), takefocus=False)
        # The second line of a long value starts under the first.
        text.configure(tabs=(s(120),))
        text.tag_configure("fact", lmargin2=s(120))
        text.tag_configure("note", lmargin2=s(18), tabs=(s(18),))
        text.tag_configure("head", font=app.fonts["label"])
        text.grid(row=0, column=column, sticky="nsew")
        bar = HidingScrollbar(self.card, orient="vertical", command=text.yview)
        bar.grid(row=0, column=column + 1, sticky="nsw")
        text.configure(yscrollcommand=bar.set)
        return app.paint(text, bg="card", fg="text", selectbackground="choice", selectforeground="text")

    def set_colors(self, colors):
        """Gives the parts of the texts the colors of a theme."""
        for text in self.texts:
            for tag, color in (("muted", "muted"), (WARNING, "bad"), (INFO, "muted"), ("good", "good")):
                text.tag_configure(tag, foreground=colors[color])

    def fit_height(self, event):
        """Leaves more room for the table in a low window: what the table and its menu have too goes away."""
        low = event.height < self.app.scale(680)
        if event.widget is not self.app.root or low == self.low:
            return
        self.low = low
        if low:
            self.chosen_state.pack_forget()
            self.more_buttons.pack_forget()
        else:
            self.chosen_state.pack(anchor="w", pady=(0, self.app.scale(8)), after=self.chosen_name)
            self.more_buttons.pack(anchor="w", pady=(0, self.app.scale(6)))
        for text in self.texts:
            text.configure(height=6 if low else 10)
        self.card.rowconfigure(0, minsize=0)

    def show_tools(self, tools):
        """Shows what you can do with a device or with a network."""
        other = self.device_tools if tools is self.wifi_tools else self.wifi_tools
        if tools.winfo_manager():
            return
        if other is self.device_tools:
            # The bottom keeps the size that it has with the larger of the two, so that nothing jumps.
            left = self.device_tools.master
            left.update_idletasks()
            self.card.columnconfigure(0, minsize=left.winfo_reqwidth() + self.app.scale(18))
            self.card.rowconfigure(0, minsize=left.winfo_reqheight())
        other.pack_forget()
        tools.pack(anchor="w", fill="x")

    ############################################################################
    # What it shows

    def show_details(self):
        """Shows what is known about the chosen device or network."""
        if self.app.filter == "wifi":
            tab = self.app.wifi_tab
            self.wifi_copy.state(["!disabled" if tab.get_chosen() else "disabled"])
            self.wifi_mine.state(["!disabled" if tab.can_accept() else "disabled"])
        else:
            tab = self.app.device_tab
            self.show_label(tab.get_chosen())
        self.show_card(*tab.get_card())

    def show_label(self, chosen):
        """Shows the name that you gave the first of the chosen devices, and turns the buttons on or off."""
        device = self.app.registry.devices[chosen[0]] if chosen else None
        for button in self.buttons.values():
            button.state(["!disabled" if device else "disabled"])
        if self.labeled != (device.mac if device else ""):
            self.save_label()
            self.label.state(["!disabled"])
            self.label.delete(0, "end")
            self.label.insert(0, device.label if device else "")
            self.labeled = device.mac if device else ""
        self.label.state(["!disabled" if device and len(chosen) == 1 else "disabled"])

    def save_label(self):
        """Gives the device whose label was typed its new name."""
        device = self.app.registry.devices.get(self.labeled)
        if device and self.label.get().strip() != device.label:
            self.app.registry.set_label(device.mac, self.label.get())
            self.app.refresh()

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
