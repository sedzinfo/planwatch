"""What the tests of the window share: a worker, an icon, a listener and trap ports that only pretend, and the app with
made-up devices, whose window stays hidden."""

import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from planwatch.app import App
from planwatch.demo import CONNECTION, DEVICES, LATE, identify_demo, look_wifi_demo, make_registry
from planwatch.trap import TRAPS
from planwatch.wifi import Look

ROUTER, PI, CAMERA, NEW_ONE = (DEVICES[number][1] for number in (0, 7, 9, 10))
FOUND = {mac: [f"192.168.1.{number}"] for number, mac, *_ in DEVICES}
LATER = {**FOUND, LATE[1]: [f"192.168.1.{LATE[0]}"]}
# A look for Wi-Fi networks that finds none.
NOTHING = Look({}, {})


class FakeWorker:
    """Keeps the jobs, and gives their results when a test says so."""

    def __init__(self):
        self.jobs, self.results = [], []
        self.stopped = False

    def add(self, name, function, *arguments):
        self.jobs.append((name, function, arguments))

    add_apart = add

    def take(self):
        results, self.results = self.results, []
        return results

    def stop(self):
        self.stopped = True


class FakeTray:
    """An icon beside the clock that is only a list of wishes."""

    shown = True

    def __init__(self):
        self.wishes, self.state, self.messages = [], None, []

    def take(self):
        wishes, self.wishes = self.wishes, []
        return wishes

    def set_state(self, tip, alert):
        self.state = tip, alert

    def show_message(self, title, text):
        self.messages.append(title)

    def close(self):
        self.shown = False


class FakeListener:
    """Devices that join only in a test."""

    def __init__(self):
        self.own, self.said = None, {}

    def open(self, own):
        self.own = own

    def take(self):
        said, self.said = self.said, {}
        return said


class FakeTrap(FakeListener):
    """Trap ports that somebody touches only in a test."""

    def get_ports(self):
        return TRAPS if self.own else []


def can_open_window():
    """Returns whether a window can open: not on a Linux computer without a screen, as in some workflows."""
    try:
        tk.Tk().destroy()
        return True
    except tk.TclError:
        return False


@unittest.skipUnless(can_open_window(), "no screen")
class WindowTest(unittest.TestCase):
    """What the tests of the window start with: the app with made-up devices, and functions that end its jobs."""

    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.folder = Path(place.name)
        self.start(make_registry())

    def start(self, registry):
        """Opens the app, without a window that shows, and with a clock that stands still between the scans."""
        self.worker, self.tray, self.listener, self.trap = FakeWorker(), FakeTray(), FakeListener(), FakeTrap()
        self.app = App(tk.Tk(), registry, self.worker, "look", identify_demo, "look_wifi", self.tray, self.listener, self.trap, quiet=True)
        self.registry = registry
        self.addCleanup(self.close, self.app)

    def close(self, app):
        try:
            app.root.destroy()
        except tk.TclError:
            pass

    def tick(self):
        """Lets the app do what is due, and then waits for the next call."""
        self.app.tick()
        self.app.root.update_idletasks()

    def scan(self, found, answer=True):
        """Ends the scan that runs, with these devices, and then tells what they are."""
        if not self.app.watch.scanning:
            self.app.watch.scan_now()
            self.tick()
        self.assertEqual(self.worker.jobs.pop()[0], "scan")
        self.worker.results.append(("scan", found and (CONNECTION, found), None))
        self.app.watch.next_scan = float("inf")
        self.app.watch.plan_scan = lambda: None
        self.tick()
        self.app.watch.next_scan = float("inf")
        if answer:
            self.identify()

    def identify(self):
        """Does the job that finds out what devices are. Returns their MAC addresses."""
        asked = []
        for name, function, arguments in self.worker.jobs:
            self.assertEqual(name, "facts")
            self.worker.results.append((name, function(*arguments), None))
            asked += arguments[1]
        self.worker.jobs.clear()
        self.tick()
        return asked

    def get_rows(self):
        return self.app.device_tab.table.get_children()

    def get_text(self, widget):
        return widget.cget("text")

    def get_jobs(self):
        """Returns the names of the jobs that started since the last time, without the scans."""
        jobs, self.worker.jobs = [name for name, _, _ in self.worker.jobs if name != "scan"], []
        return jobs

    def answer_check(self, name, result, error=None):
        self.worker.results.append((name, result, error))
        self.tick()

    def get_notice(self):
        """Returns the texts in the warning, or None without one."""
        if not self.app.notices.notice:
            return None
        labels = [child for frame in self.app.notices.notice.winfo_children() for child in frame.winfo_children()]
        return [label.cget("text") for label in labels if isinstance(label, tk.Label)]

    def answer_wifi(self, result):
        """Gives the look for Wi-Fi networks that is at work its result, or an error. Returns what it was asked."""
        name, look, arguments = self.worker.jobs.pop()
        self.assertEqual((name, look), ("wifi", "look_wifi"))
        self.worker.results.append((name, None, result) if isinstance(result, Exception) else (name, result, None))
        self.tick()
        return arguments

    def open_wifi(self, *results):
        """Opens the Wi-Fi tab, and gives its looks these results. Returns what each was asked."""
        if not self.registry.online:
            self.scan(FOUND)
        self.app.choose_filter("wifi")
        self.tick()
        return [self.answer_wifi(result) for result in results]

    def show_graph(self, width=1300, height=400):
        """Opens the graph of the Wi-Fi networks, as large as in a window that shows. Returns it."""
        if not self.app.wifi_tab.points:
            self.open_wifi(NOTHING, look_wifi_demo(True))
        self.app.wifi_tab.view_buttons["graph"].invoke()
        graph = self.app.wifi_tab.graph
        # It takes in events once it has a window of its own, which Tk makes when the window shows or something asks for it.
        graph.winfo_id()
        self.app.root.update_idletasks()
        graph.event_generate("<Configure>", width=self.app.scale(width), height=self.app.scale(height))
        return graph
