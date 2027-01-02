"""Measures how long the devices take to answer a ping, on Windows and on Linux, without an administrator or sudo.

Some devices never answer one, such as many computers with Windows. That says nothing bad about them.
"""

import ctypes
import socket
import struct
import time

from planwatch.helpers import WINDOWS
from planwatch.identify import run_together

# How often each device is asked, and the seconds to wait for its answer. One that saves power has to wake up for the
# first question, so the fastest answer counts.
TRIES = 3
ANSWER_TIME = 1
# How many devices are asked at once. With more of them the answers wait for each other on Windows: of 16 at once, each
# seemed 2 ms slower than it is.
WORKERS = 4
DATA = b"LAN Watch".ljust(32)


def ask_windows(address):
    """Pings a device once. Returns the milliseconds until its answer, as Windows counts them."""
    library = ctypes.WinDLL("iphlpapi")
    library.IcmpCreateFile.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(library.IcmpCreateFile())
    target = struct.unpack("<L", socket.inet_aton(address))[0]
    reply = ctypes.create_string_buffer(256)
    count = library.IcmpSendEcho(handle, target, DATA, len(DATA), None, reply, len(reply), ANSWER_TIME * 1000)
    library.IcmpCloseHandle(handle)
    # The answer starts with who sent it, what went wrong, and the milliseconds.
    _, problem, milliseconds = struct.unpack_from("<LLL", reply)
    if not count or problem:
        raise TimeoutError(f"{address} does not answer")
    return milliseconds


def ask_linux(address):
    """Pings a device once. Returns the milliseconds until its answer."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP) as asker:
        asker.settimeout(ANSWER_TIME)
        asker.connect((address, 0))
        # 8 is the type of a question. The system fills in the checksum, and a number by which it knows the answer.
        question = struct.pack("!BBHHH", 8, 0, 0, 0, 0) + DATA
        start = time.perf_counter()
        asker.send(question)
        asker.recv(1024)
        return (time.perf_counter() - start) * 1000


def ping(address):
    """Returns the milliseconds that a device takes to answer, without a fraction. It fails when there is no answer."""
    times = []
    for tried in range(TRIES):
        try:
            times.append((ask_windows if WINDOWS else ask_linux)(address))
        except OSError:
            # A single answer gets lost now and then, also one of the router. After two, the device counts as silent.
            if tried and not times:
                raise
    return int(min(times))


def ping_all(addresses):
    """Returns the milliseconds that devices take to answer, by IP address, without those that do not answer."""
    return run_together(ping, addresses, WORKERS)
