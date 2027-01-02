"""The tab of the history: what happened, the newest first."""

from tkinter import ttk

from planwatch.devices import ALARMS, NEW, TRUSTED, UNTRUSTED


class HistoryTab:
    """The table of the events in registry.history. A click on one shows its device at the bottom of the window."""

    def __init__(self, app, place):
        self.app, self.registry = app, app.registry
        # The events that the table shows. It is filled only when they change, or it would jump back to its start while the
        # user reads it.
        self.shown_events = None
        self.table = ttk.Treeview(place, columns=("when", "what", "text"), show="headings", selectmode="browse")
        for name, text, width in (("when", "Time", 160), ("what", "What happened", 170), ("text", "Device", 900)):
            self.table.heading(name, text=text, anchor="w")
            self.table.column(name, width=app.scale(width), stretch=name == "text")
        self.table.bind("<<TreeviewSelect>>", self.choose_from_history)

    def get_events(self):
        """Returns the events that the search lets through, the newest first."""
        words = self.app.query.get().lower().split()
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
        self.table.delete(*self.table.get_children())
        for event, tag in events:
            self.table.insert("", "end", values=event, tags=(tag,))

    def choose_from_history(self, event):
        """Shows what is known about the device in the chosen line of the history."""
        chosen = self.table.selection()
        text = self.table.set(chosen[0], "text") if chosen else ""
        devices = self.app.device_tab.table
        macs = [mac for mac in self.registry.devices if mac in text and devices.exists(mac)]
        if macs:
            devices.selection_set(macs[0])
            self.app.details.show_details()
