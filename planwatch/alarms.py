"""What the checks beside the scans found, and what of it is worth a warning.

Each check looks now and then at something that attackers change or use. Here its result is compared with what was there
before. Nothing here uses the network, so all of it can be tested with made-up results.
"""

import ipaddress
import time

from planwatch.devices import TRUSTED
from planwatch.helpers import WINDOWS, join_words
from planwatch.security import PORTS, describe_mapping, is_tailscale

# The states of an access point with the name of your Wi-Fi. See Registry.wifi.
SEEN, MINE, STRANGE = "seen", "mine", "strange"
# Of access points with one name, no more than so many are kept, as somebody can make them up without end.
MOST_POINTS = 100


def get_time(now):
    """Returns the hour and minute of a check."""
    return time.strftime("%H:%M", time.localtime(now))


def take_mappings(registry, mappings, now=None):
    """Takes in the ports that the router opens to the internet, or None when it does not say."""
    registry.mappings = mappings
    for mapping in mappings or ():
        # When its device is not there, nobody reaches anything at that port.
        device = registry.find(mapping["ip"])
        if device and not is_tailscale(mapping):
            port = mapping["port"]
            # Games and programs for file sharing open another port each time. All those without a known meaning count as one.
            known = port.isascii() and port.isdigit() and int(port) in PORTS
            registry.alarm(device, "opened to the internet", "open to the internet" + (f": port {port}" if known else ""),
                           f"{describe_mapping(mapping)}. So anybody on the internet can connect to that port. If you don't "
                           "need this, turn it off in the program that asked for it, or turn off UPnP in the router", now)


def take_touches(registry, connection, touched, now=None):
    """Takes in who connected to the trap ports of this computer: the ports by IP address."""
    for ip, ports in touched.items():
        device = registry.find(ip)
        named = f"port{'s' if len(ports) > 1 else ''} " + join_words(f"{port} ({PORTS[port][0]})" for port in ports)
        if device and device.mac not in registry.own:
            registry.alarm(device, "trap touched", "touched a trap", f"It connected to {named} of this computer, where nothing is. "
                           "An infected device or an intruder tries the ports of all devices like that. A program that checks the "
                           "network does it too, such as some antivirus programs", now)
        elif not device and ipaddress.ip_address(ip) not in connection.network:
            registry.alarm(registry.find(connection.ip), "trap touched", "reached from outside", "Somebody outside your network, "
                           f"at {ip}, connected to {named} of this computer, where nothing is. So the router lets others in. Look "
                           "there for port forwarding or DMZ that leads to this computer, or for a guest network that is not "
                           "kept apart", now)
        elif not device:
            registry.alarm(registry.find(connection.ip), "trap touched", f"trap touched: {ip}", f"A device at {ip} that no look "
                           f"found connected to {named} of this computer, where nothing is", now)


def describe_settings(said):
    """Returns what a server told the devices to use, in words. said has the router and then the name servers."""
    router, *names = said.split()
    return f"the router {router} and the name server{'s' if len(names) > 1 else ''} {join_words(names or '-')}"


def take_servers(registry, connection, servers, now=None):
    """Takes in the servers that give out IP addresses (DHCP), or None when this computer can't ask."""
    router = registry.find(connection.gateway, connection.ip)
    if servers is None:
        registry.add_remark(router, "servers", f"At {get_time(now)} this computer could not ask who gives out the IP addresses "
                            "(DHCP)" + ("" if WINDOWS else ", as only root may"))
    elif not servers:
        registry.add_remark(router, "servers", f"At {get_time(now)} nobody answered when this computer asked who gives out the IP "
                            "addresses (DHCP). If that stays so, its firewall keeps the answer of the router away")
    if not servers or not registry.router:
        return
    known = registry.servers.setdefault(registry.router, {})
    for server in sorted(servers, key=lambda server: server.ip != connection.gateway):
        said = " ".join([server.router or "-", *sorted(server.names)])
        # At the first check the router is the right one, or else the first that there is.
        before = known.get(server.ip) if known else known.setdefault(server.ip, said)
        device = registry.find(server.ip) or router
        registry.add_remark(device, "servers", "")
        if before is None:
            registry.alarm(device, "second DHCP server", f"gives out IP addresses: {server.ip}", f"The address {server.ip} gives out "
                           f"IP addresses (DHCP), which {join_words(known)} does already. A second one can lead what the other "
                           "devices send through itself. If you did not set it up, unplug it", now)
        elif before != said:
            registry.alarm(device, "DHCP changed", f"other router or DNS: {said}", f"It tells the devices to use "
                           f"{describe_settings(said)} now. Before it was {describe_settings(before)}. Who rules these can lead you "
                           "to false pages. If nobody changed this, look at the settings of the router, and change its password", now)
        elif len(servers) == 1:
            registry.add_remark(device, "servers", f"At {get_time(now)} it gave out the IP addresses (DHCP), and no other device did")


def take_answers(registry, connection, answers, now=None):
    """Takes in the addresses that name servers (DNS) gave for well-known names."""
    false = [answer for answer in answers if answer.right]
    told = {answer.name for answer in false if answer.server}
    for answer in false:
        if answer.server or answer.name not in told:
            # A name server on the internet has no device here, and the router is what leads to it.
            device = registry.find(answer.server or connection.ip, connection.gateway, connection.ip)
            who = f"The name server {answer.server} gives" if answer.server else "This computer gets"
            registry.alarm(device, "false address", f"false address: {answer.name}", f"{who} a false address for {answer.name}: "
                           f"{answer.ip}. The right one is {answer.right}. This can lead you to false pages. A filter, as for "
                           "children, does it too. If you have none, look at the name servers (DNS) in the settings of the router, "
                           "and change its password", now)
    for server in {answer.server for answer in answers if answer.server}:
        device, names = registry.find(server), [answer for answer in answers if answer.server == server]
        if device:
            right = not any(answer.right for answer in names)
            registry.add_remark(device, "answers", f"At {get_time(now)} its name server (DNS) gave the right addresses of "
                                f"{len(names)} well-known sites" if right else "")


def take_points(registry, points, owners, now=None):
    """Takes in the access points around. Returns the new ones that have the name of your Wi-Fi.

    points and owners, the devices on the network that some of them belong to, are by MAC address. A name is that of your
    Wi-Fi when it has a password, and this computer is connected to it, or it belongs to a device that you trust.
    """
    def is_yours(point):
        if not point.name or not point.security or "802.1X" in point.security or point.name.startswith("DIRECT-"):
            # A company has access points without end, and a printer or a TV has a small Wi-Fi of its own (Wi-Fi Direct).
            return False
        return point.state == "connected" or point.mac in owners and owners[point.mac].trust == TRUSTED

    for point in points.values():
        if point.name not in registry.wifi and is_yours(point):
            # Those that are there at the first time count as known, except for one without a password, as below.
            registry.wifi[point.name] = {other.mac: SEEN for other in points.values() if other.name == point.name}
    strange = []
    for point in points.values():
        known = registry.wifi.get(point.name)
        state = known.get(point.mac) if known else MINE
        if state == MINE:
            continue
        if point.security and (state == SEEN or point.mac in owners and owners[point.mac].trust == TRUSTED):
            known[point.mac] = SEEN
        elif state != STRANGE and len(known) < MOST_POINTS:
            known[point.mac] = STRANGE
            strange.append(point)
            registry.record("new access point", note=f"{point.name}  {point.mac}  has the name of your Wi-Fi", now=now)
    return strange
