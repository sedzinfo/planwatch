"""Checks whether the name servers (DNS) tell the truth, and who tells the devices which one to use.

A name server says which address a name such as www.paypal.com has. One that lies leads to a false page, although the name
in the browser is the right one. But a site proves with a certificate who it is, and nobody else has one for its name.
So this asks for the addresses of a few well-known names, and looks whether the right server is there.

This is the only check that needs the internet. It connects to the servers of these names, as a browser does, and only when
one of them is not at its address it asks a name server on the internet for the right one. It sends nothing about your
network.
"""

import http.client
import os
import socket
import ssl
import struct
import urllib.request
from typing import NamedTuple

from planwatch.dhcp import find_servers
from planwatch.identify import A, LARGEST, ask_all, build_dns_query, read_dns_records, run_together

# The name servers on the internet that answer with encryption (DNS over HTTPS), so that nobody in between can change it.
TRUSTED = ("1.1.1.1", "8.8.8.8")
# No more name servers of the network than this are asked.
MOST_SERVERS = 4
# The answers of a filter for advertising or for children, which lead nowhere.
NOWHERE = ("", "0.0.0.0", "127.0.0.1")


class Answer(NamedTuple):
    """The address that a name server gave for a name. server is empty for what this computer itself gets, and right is
    empty when the address is right."""

    server: str
    name: str
    ip: str
    right: str = ""


################################################################################
# Who is at an address

def prove_site(ip, name):
    """Returns that the site with a name is at an address, or an OSError."""
    with socket.create_connection((ip, 443), timeout=5) as link, \
            ssl.create_default_context().wrap_socket(link, server_hostname=name):
        return True


def prove_stun(ip, name):
    """Returns whether a STUN server is at an address, which tells video calls and cameras how to find each other."""
    # A question (1) with nothing in it (0), the number that stands in all of STUN, and one of its own, which is in the answer
    # too: https://www.rfc-editor.org/rfc/rfc8489
    question = struct.pack(">2HL", 1, 0, 0x2112A442) + os.urandom(12)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(1)
        for _ in range(3):
            try:
                sock.sendto(question, (ip, 19302))
                if sock.recv(1000)[4:20] == question[4:20]:
                    return True
            except OSError:
                pass
    return False


# The names that are asked for, and how the server proves that it is the right one. People sign in at the first four.
NAMES = {
    "accounts.google.com": prove_site,
    "login.live.com": prove_site,
    "www.amazon.com": prove_site,
    "www.paypal.com": prove_site,
    "stun.l.google.com": prove_stun,
}


################################################################################
# The name servers

def ask_server(own, server, name):
    """Returns the address that a name server gives for a name, or an empty text."""
    for packet, source in ask_all(own, [(build_dns_query(name, A, "DNS"), (server, 53))], seconds=4):
        ips = [value for _, kind, value in read_dns_records(packet) if kind == A]
        if source == server and ips:
            return ips[0]
    return ""


def ask_trusted(name):
    """Returns the addresses of a name from a server that nobody can imitate, or an OSError when none of them answers."""
    for server in TRUSTED:
        request = urllib.request.Request(f"https://{server}/dns-query", build_dns_query(name, A, "DNS"), {
            "Content-Type": "application/dns-message", "Accept": "application/dns-message", "User-Agent": "planwatch"})
        try:
            with urllib.request.urlopen(request, timeout=5) as answer:
                ips = [value for _, kind, value in read_dns_records(answer.read(LARGEST)) if kind == A]
        except (OSError, http.client.HTTPException):
            continue
        if ips:
            return ips
    raise OSError("no name server to trust")


def find_right_address(given):
    """Returns the right address of a name when a given one is false, or an empty text when that one is right.

    given is the address and the name. It is a ValueError or an OSError when nobody can tell, as without the internet.
    """
    ip, name = given

    def is_there(ip):
        try:
            return NAMES[name](ip, name)
        except OSError:
            # Another certificate, or no answer.
            return False

    if is_there(ip):
        return ""
    right = ask_trusted(name)
    # A site has many addresses, so another one than here is no proof. And anything can fail once.
    if ip in right or not is_there(right[0]) or is_there(ip):
        raise ValueError("nobody can tell")
    return right[0]


def check_names(own, servers):
    """Returns the Answers of name servers, and those that this computer itself gets, as far as they can be checked."""
    # One after the other, as some routers answer only the first of many questions at once.
    given = {(server, name): ask_server(own, server, name) for server in servers for name in NAMES}
    mine = run_together(lambda name: socket.getaddrinfo(name, None, socket.AF_INET)[0][4][0], NAMES, seconds=10)
    given.update((("", name), ip) for name, ip in mine.items())
    checked = run_together(find_right_address, {(ip, name) for (_, name), ip in given.items() if ip not in NOWHERE}, seconds=40)
    return [Answer(server, name, ip, checked[ip, name]) for (server, name), ip in sorted(given.items()) if (ip, name) in checked]


def check_addresses(connection):
    """Returns who gives out IP addresses, as find_servers() does, and the Answers of the name servers that they name."""
    servers = find_servers(connection)
    names = {ip for server in servers or () for ip in server.names} or {connection.gateway} - {""}
    return servers, check_names(connection.ip, sorted(names)[:MOST_SERVERS])
