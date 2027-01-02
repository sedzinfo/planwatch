"""What about a device matters for the security of the network, in words: the warnings about it, its open ports, the
ports that the router opens to the internet for it, and its MAC address.
"""

# How much a note matters: a warning is something to act on, a hint something to know before you trust a device.
WARNING, HINT, INFO = "warning", "hint", "info"

WEB = ("web page", INFO, "a page to set it up or to use it")
DATABASE = "a database: other devices should not reach it, or only with a password"

# The ports that are checked: what is there, how much it matters, and why.
PORTS = {
    21: ("FTP", WARNING, "sends files and passwords without encryption"),
    22: ("SSH", INFO, "remote login, encrypted"),
    23: ("Telnet", WARNING, "remote login without encryption. Hacked devices often have it: turn it off"),
    53: ("DNS", INFO, "looks up names for other devices, as a router does"),
    80: WEB,
    81: WEB,
    139: ("old file sharing", HINT, "shares files as old versions of Windows do"),
    443: ("secure web page", INFO, "a page to set it up or to use it, encrypted"),
    445: ("file sharing", HINT, "shares files as Windows does: check which folders, and with whom"),
    515: ("printing", INFO, "takes print jobs"),
    548: ("file sharing", INFO, "shares files as old versions of macOS do"),
    554: ("video", HINT, "sends the picture of a camera: check that it asks for a password"),
    631: ("printing", INFO, "takes print jobs"),
    1433: ("SQL Server", HINT, DATABASE),
    1883: ("MQTT", HINT, "messages of smart home devices, without encryption"),
    2323: ("Telnet", WARNING, "remote login without encryption. Hacked devices often have it: turn it off"),
    3306: ("MySQL", HINT, DATABASE),
    3389: ("Remote Desktop", HINT, "remote control of Windows: use a strong password"),
    5000: WEB,
    5001: WEB,
    5432: ("PostgreSQL", HINT, DATABASE),
    5555: ("Android debugging", WARNING, "lets others on the network control an Android device: turn it off"),
    5900: ("VNC", HINT, "remote control of the screen, often without encryption"),
    6379: ("Redis", WARNING, "a database that often has no password"),
    6668: ("Tuya", INFO, "how the app of a smart home device controls it"),
    7547: ("TR-069", HINT, "lets the internet provider manage the router"),
    8009: ("Google Cast", INFO, "plays what other devices send to it"),
    8080: WEB,
    8090: WEB,
    8443: ("secure web page", INFO, "a page to set it up or to use it, encrypted"),
    8888: WEB,
    9100: ("printing", INFO, "takes print jobs"),
    27017: ("MongoDB", HINT, DATABASE),
    32400: ("Plex", INFO, "a media server"),
    62078: ("iPhone sync", INFO, "how an iPhone or iPad talks to a computer"),
}
# What Tailscale, a VPN between your own devices, has the router open: the protocol, the port and the text.
TAILSCALE = ("UDP", "41641", "tailscale-portmap")
# What to do about a warning.
ACCEPT = "If you know why, or all is well, press Trust. Then this warning goes away and does not come back"


def describe_port(port, greeting=""):
    """Returns a line about an open port, with what the port says about itself."""
    name, _, text = PORTS.get(port, ("unknown", HINT, "an open port"))
    return f"Port {port}, {name}: {text}" + (f" ({greeting})" if greeting else "")


def is_tailscale(mapping):
    """Returns whether a port that the router opens to the internet looks like that of Tailscale."""
    return (mapping["protocol"], mapping["port"], mapping["text"]) == TAILSCALE


def describe_mapping(mapping):
    """Returns a line about a port that the router opens to the internet."""
    return f"Open to the internet: the router sends {mapping['protocol']} port {mapping['outside']} to its port " \
           f"{mapping['port']}" + (f" ({mapping['text']})" if mapping["text"] else "")


def get_notes(device, maker, private, mappings, earlier, remarks=()):
    """Returns the notes about a device, those that matter most first: (level, short text, text).

    mappings are the ports that the router opens to the internet, or None when it does not say. earlier is the
    name of a trusted device that had the same IP address before, or an empty text. remarks are texts about checks
    that went well. The short text of a warning is for the table.
    """
    notes = []
    for mapping in mappings or ():
        if mapping["ip"] in device.ips:
            text = describe_mapping(mapping)
            if is_tailscale(mapping):
                notes.append((HINT, "", text + ". That is how Tailscale connects your own devices, if you use it"))
            else:
                notes.append((WARNING, "open to the internet", text))
    ports = device.facts.get("ports")
    for port, greeting in sorted((ports or {}).items(), key=lambda item: int(item[0])):
        name, level, _ = PORTS.get(int(port), ("unknown", HINT, ""))
        notes.append((level, name, describe_port(int(port), greeting)))
    if earlier:
        notes.append((HINT, "", f"{earlier}, which you trust, had this IP address before. This can be its second "
                                "network card, such as Wi-Fi next to a cable"))
    if private:
        notes.append((INFO if device.trust == "trusted" else HINT, "",
                      "It made up its MAC address, as phones and laptops do for privacy. They change it now and "
                      "then, so a device that you know can look new"))
    elif not maker:
        notes.append((HINT, "", "The maker of its network card is not in the list of the IEEE, which is unusual"))
    if device.trust == "untrusted":
        notes.append((HINT, "", "To keep it out, block its MAC address in the router, or change the password of "
                                "the Wi-Fi. This app only tells you that it is there"))
    if device.facts.get("outside"):
        notes.append((HINT, "", "Its IP address is outside the range of your network, so this computer can't open its page or check "
                                "its ports. An old router that serves as an access point is often like that. To reach it, give it "
                                "an address in the range"))
    elif device.facts.get("silent"):
        notes.append((INFO, "", f"None of the {len(PORTS)} ports that are checked answers, not even to say that it is "
                                "closed. The device has a firewall, or it was asleep"))
    elif ports is not None and not ports:
        notes.append((INFO, "", f"None of the {len(PORTS)} ports that are checked is open"))
    elif ports is None:
        notes.append((INFO, "", "Its ports were not checked yet"))
    notes += [(INFO, "", remark) for remark in remarks]
    # What happened comes first. It says all of a note about the same port.
    alarms = [(WARNING, key.partition(":")[0], text) for key, text in device.alarms.items()]
    notes = [note for note in notes if not any(note[2] in text for _, _, text in alarms)]
    order = (WARNING, HINT, INFO)
    return [*alarms, *([(HINT, "", ACCEPT)] if alarms else ()), *sorted(notes, key=lambda note: order.index(note[0]))]


def summarize(notes, ports):
    """Returns the notes about a device in a few words, for the table."""
    warnings = list(dict.fromkeys(short for level, short, _ in notes if level == WARNING))
    if warnings:
        return "\u26a0 " + ", ".join(warnings)
    if ports is None:
        return ""
    return f"{len(ports)} open port{'s' if len(ports) != 1 else ''}" if ports else "no open ports"
