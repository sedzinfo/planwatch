"""What happens by itself: the scans of the network, the questions to the devices, the pings, and the checks beside them.

Each of these is a job of a Worker, which takes seconds. The Watch starts the jobs when it is time, and takes in what they
return. It has no window: what it finds goes into the Registry, and the warnings go to the Notices of the app.
"""

import ipaddress
import time

from planwatch import alarms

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


class Watch:
    """The network that the app watches, and the jobs for it.

    look returns the network and the devices on it, and identify what they are: the functions of network.py and identify.py,
    or made-up ones. listener is the one of dhcp.py, trap that of trap.py, checks has the functions for CHECKS by their name,
    and ping tells how long devices take to answer. every is the interval of the demo, in place of the one in the settings.
    """

    def __init__(self, app, look, identify, listener=None, trap=None, checks=None, ping=None, every=None):
        self.app, self.registry, self.worker = app, app.registry, app.worker
        self.look, self.identify, self.listener, self.trap = look, identify, listener, trap
        self.checks, self.ping = checks or {}, ping
        chosen = self.registry.settings.get("every")
        self.every = every or (chosen if chosen in dict(INTERVALS) else INTERVALS[0][0])
        # The network that the last scan found, the devices on it, with their IP addresses by MAC address, and whether it is
        # yours.
        self.connection = None
        self.found = {}
        self.home = True
        # What went wrong, in words for the user.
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
        # The new devices whose warning waits until it is known what they are.
        self.waiting = []

    ############################################################################
    # When something starts

    def tick(self, now):
        """Takes in what others did since the last time, and starts the jobs for which it is time."""
        if self.listener:
            self.take_names(self.listener.take())
        if self.trap:
            self.take_touches(self.trap.take())
        if not self.scanning and now >= self.next_scan:
            self.scanning = True
            self.scans += 1
            # The first scan is quick, to show something, and the second is thorough and follows at once. So
            # are those that come seldom.
            self.worker.add("scan", self.look, 1 if self.scans == 1 or self.scans > 2 and self.every < 300 else 3)
            self.app.show_state()
        for name, check in self.checks.items():
            if now >= self.next_checks[name] and self.connection and self.home and self.is_on(name):
                self.next_checks[name] = now + CHECKS[name]
                self.worker.add_apart(name, check, self.connection)

    def plan_scan(self):
        """Works out when the next scan starts: after the interval, or never by itself."""
        self.next_scan = self.last_end + (self.every or float("inf"))

    def scan_now(self):
        """Starts a scan, without waiting until it is time."""
        self.next_scan = 0

    def is_on(self, name):
        """Returns whether a check is on. Only those in the menu of settings_bar.py can be off."""
        return self.registry.settings.get(name, True)

    def restart_checks(self):
        """Has all checks run again soon, and forgets what they found to be all right."""
        self.registry.remarks = {}
        self.next_checks = dict.fromkeys(self.checks, 0)
        self.listen()

    def check_devices(self, devices):
        """Finds out again what devices are, and which ports are open, from their IP addresses by MAC address. Returns
        whether it can: not without one, and not on the network of somebody else."""
        if not devices or not self.connection or not self.home:
            return False
        self.worker.add("facts", self.identify, self.connection, devices, list(devices))
        return True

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

    ############################################################################
    # What the jobs return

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
                self.app.save()
            else:
                self.registry.record("error", note=f"could not find out what the devices are: {error}")
            self.warn_waiting()
        elif name == "pings" and not error:
            # A device can have several addresses. The fastest one counts.
            times = {mac: [result[ip] for ip in ips if ip in result] for mac, ips in self.found.items()}
            self.registry.pings = {mac: min(answers) for mac, answers in times.items() if answers}
        elif name in CHECKS and not error and self.connection and self.home:
            # Without an answer, as when the internet is gone, the next check can tell more.
            if name == "mappings":
                alarms.take_mappings(self.registry, result)
            elif name == "addresses":
                servers, answers = result
                alarms.take_servers(self.registry, self.connection, servers)
                alarms.take_answers(self.registry, self.connection, answers)

    def take_scan(self, result):
        """Takes in a scan: who is there, who is new, and who has to be asked what it is."""
        touched, self.touched = self.touched, {}
        if result is None:
            self.connection, self.found = None, {}
            self.registry.lose_network()
            return
        self.connection, self.found = result
        self.last_scan = time.strftime("%H:%M:%S")
        appeared = set(self.found) - self.registry.online
        sighting = self.registry.see(self.connection, self.found)
        self.home = sighting.home
        if not self.home:
            return
        if sighting.router:
            self.app.notices.warn_router(*sighting.router)
        self.take_names()
        alarms.take_touches(self.registry, self.connection, touched)
        self.waiting += [mac for mac in sighting.warn if mac not in self.waiting]
        if self.ping:
            # Before the questions to the devices, as these would keep them busy.
            self.worker.add("pings", self.ping, [ip for mac, ips in self.found.items() if mac not in self.registry.own
                                                 for ip in ips if ipaddress.ip_address(ip) in self.connection.network])
        todo, checked = self.choose_questions(appeared, sighting.back)
        if todo:
            ports = self.registry.settings.get("ports", True) is not False
            self.worker.add("facts", self.identify, self.connection, todo, checked if ports else [])
        else:
            self.warn_waiting()
        if sighting.warn:
            self.app.save()

    def choose_questions(self, appeared, back):
        """Returns who is asked what it is, as IP addresses by MAC address, and the MAC addresses of those whose ports are
        checked too.

        appeared has the devices that were not there at the scan before, and back those that are new or were away for a while.
        """
        now = time.monotonic()
        if now >= self.next_names:
            self.next_names = now + ASK_NAMES
            appeared = set(self.found)
        todo, checked = {}, []
        for mac, ips in self.found.items():
            tries, when, where = self.asked.get(mac, (0, 0, set()))
            device = self.registry.devices[mac]
            unknown = not device.get_name() and not device.facts.get("model")
            # An address that it had before is not new: a computer with two network cards on the same network
            # answers for both of its addresses now with the one, now with the other.
            moved = not where.issuperset(ips)
            # After a while away it can be another device, which copied its MAC address.
            if moved or mac in back or now - when > ASK_AGAIN or (unknown and tries < TRIES):
                self.asked[mac] = (1 if moved or mac in back else tries + 1, now, where | set(ips))
                todo[mac] = ips
                checked.append(mac)
            elif unknown and mac in appeared and not device.facts.get("outside"):
                todo[mac] = ips
        return todo, checked

    def warn_waiting(self):
        """Warns about the new devices, now that it is known what they are, or that nobody can tell."""
        macs, self.waiting = self.waiting, []
        self.app.notices.warn(macs)

    ############################################################################
    # What others do to this computer

    def take_names(self, heard=()):
        """Takes in what devices said when they joined. One that no scan found yet gets it at the next one."""
        self.heard.update(heard)
        for mac in [mac for mac in self.heard if mac in self.registry.devices]:
            self.registry.add_facts(mac, self.heard.pop(mac))
            self.app.next_refresh = 0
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
    # How it goes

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
