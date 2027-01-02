"""Tests of how devices are identified. What devices answer is made up here, and the web pages come from a server on
this computer. Run them with `python -m unittest planwatch.test_identify` in the top folder of the repository."""

import base64
import http.server
import io
import ipaddress
import os
import random
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from planwatch import identify as identify_module
from planwatch.identify import (
    A, PTR, SRV, TXT, Makers, add_mdns_answer, build_dns_query, check_port, check_ports, guess_kind, identify, is_name,
    is_private, merge_descriptions, read_description, read_dns_name, read_dns_records, read_makers, read_mappings,
    read_mdns, read_netbios, read_txt, read_web_page, read_xml, run_together,
)
from planwatch.network import Connection

HOST = "127.0.0.1"
LARGE = ('Registry,Assignment,Organization Name,Organization Address\n'
         'MA-L,D83ADD,Raspberry Pi Trading Ltd,Maurice Wilkes Building Cambridge GB\n'
         'MA-L,B0C554,"D-Link ""International"", Inc.","1 Somewhere, SG"\n'
         'MA-L,70B3D5,IEEE Registration Authority,445 Hoes Lane US\n')
SMALL = "Registry,Assignment,Organization Name,Organization Address\nMA-S,70B3D5123,Small Maker,Here\n"


def make_name(name):
    """Returns a name as DNS packets have it."""
    return b"".join(bytes([len(label.encode())]) + label.encode() for label in name.split(".")) + b"\0"


def make_record(name, kind, data):
    return make_name(name) + struct.pack(">HHIH", kind, 1, 120, len(data)) + data


def make_answer(*records):
    return struct.pack(">6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)


def make_said(**services):
    """Returns what a device said by mDNS: the services without _ and ._tcp, each with an instance and its pairs."""
    return {"host": "", "services": {f"_{name.replace('_', '-')}._tcp": value for name, value in services.items()}}


class TestMakers(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.makers = Makers(Path(place.name))

    def test_names_with_commas_and_quotes(self):
        names = read_makers(LARGE, 6)
        self.assertEqual(names, {"D83ADD": "Raspberry Pi Trading Ltd", "B0C554": 'D-Link "International", Inc.'})

    def test_the_longest_block_wins(self):
        self.makers.names = {**read_makers(LARGE, 6), **read_makers(SMALL, 9)}
        self.assertEqual(self.makers.find("70:b3:d5:12:3a:bc"), "Small Maker")
        self.assertEqual(self.makers.find("70:b3:d5:99:9a:bc"), "")
        self.assertEqual(self.makers.find("d8:3a:dd:00:00:01"), "Raspberry Pi Trading Ltd")

    def update(self, answer):
        """Downloads the lists, with this answer from the internet. Returns how often it was asked."""
        with mock.patch.object(identify_module.urllib.request, "urlopen", side_effect=answer) as asked:
            self.makers.update()
        return asked.call_count

    def test_the_lists_are_kept_for_a_month(self):
        self.assertEqual(self.update(lambda *_, **__: io.BytesIO(LARGE.encode())), 3)
        self.assertEqual(self.update(OSError), 0)
        self.assertEqual(self.makers.find("d8:3a:dd:00:00:01"), "Raspberry Pi Trading Ltd")
        old = time.time() - 40 * 24 * 3600
        for file in self.makers.folder.iterdir():
            os.utime(file, (old, old))
        # Without internet the old lists are still good.
        self.assertEqual(self.update(OSError), 3)
        self.assertEqual(self.makers.find("d8:3a:dd:00:00:01"), "Raspberry Pi Trading Ltd")

    def test_the_login_page_of_a_hotel_is_not_a_list(self):
        self.update(lambda *_, **__: io.BytesIO(b"<html>Log in</html>"))
        self.assertEqual(list(self.makers.folder.iterdir()), [])

    def test_private_addresses(self):
        self.assertTrue(is_private("d6:1f:92:0a:7b:c3"))
        self.assertFalse(is_private("d8:3a:dd:00:00:01"))


class TestTogether(unittest.TestCase):
    def test_what_fails_or_takes_too_long_is_left_out(self):
        def work(item):
            if item == "slow":
                time.sleep(3)
            if item == "bad":
                raise ValueError(item)
            return item.upper()

        start = time.monotonic()
        self.assertEqual(run_together(work, ["good", "bad", "slow"], seconds=0.5), {"good": "GOOD"})
        self.assertLess(time.monotonic() - start, 2)
        self.assertEqual(run_together(work, []), {})


class TestDns(unittest.TestCase):
    def test_a_question_has_its_name(self):
        for way, head, klass in (("mDNS", b"\0\0\0\0", b"\x80\x01"), ("LLMNR", b"\0\1\0\0", b"\0\1"), ("DNS", b"\0\1\1\0", b"\0\1")):
            packet = build_dns_query("_hue._tcp.local", PTR, way)
            with self.subTest(way):
                self.assertEqual(read_dns_name(packet, 12), ("_hue._tcp.local", len(packet) - 4))
                self.assertEqual((packet[:4], packet[-4:]), (head, b"\0\x0c" + klass))

    def test_a_name_can_go_on_earlier_in_the_packet(self):
        packet = make_name("tv.local") + b"\x03abc\xc0\x03"
        self.assertEqual(read_dns_name(packet, 10), ("abc.local", len(packet)))

    def test_a_name_that_goes_round_in_circles_is_refused(self):
        for packet in (b"\xc0\x00", b"\x01a\xc0\x00", b"\xc0\x02\xc0\x00"):
            with self.assertRaises((ValueError, IndexError)):
                read_dns_name(packet, 0)

    def test_pairs_of_a_text_record(self):
        self.assertEqual(read_txt(b"\x0dmd=Chromecast\x05alone\x05FN=TV"), {"md": "Chromecast", "fn": "TV"})
        self.assertEqual(read_txt(b"\x05FN=TV\x05fn=no"), {"fn": "TV"})

    def test_records_up_to_where_the_packet_is_damaged(self):
        packet = make_answer(make_record("tv.local", A, bytes([192, 168, 1, 20])),
                             make_record("x._hue._tcp.local", SRV, struct.pack(">3H", 0, 0, 80) + make_name("tv.local")),
                             make_record("x._hue._tcp.local", TXT, b"\x04a=bc"))
        records = [("tv.local", A, "192.168.1.20"), ("x._hue._tcp.local", SRV, "tv.local"), ("x._hue._tcp.local", TXT, {"a": "bc"})]
        self.assertEqual(read_dns_records(packet), records)
        for size in range(len(packet)):
            self.assertEqual(read_dns_records(packet[:size])[:2], records[:2][:len(read_dns_records(packet[:size]))])

    def test_no_packet_breaks_it(self):
        luck = random.Random(1)
        good = make_answer(make_record("_hue._tcp.local", PTR, make_name("x._hue._tcp.local")), make_record("x", TXT, b"\x03a=b"))
        for _ in range(3000):
            packet = bytearray(good)
            for _ in range(luck.randint(1, 6)):
                packet[luck.randrange(len(packet))] = luck.randrange(256)
            read_dns_records(bytes(packet))
            read_netbios(bytes(luck.randrange(256) for _ in range(luck.randrange(120))))


class TestMdns(unittest.TestCase):
    REVERSE = {"20.1.168.192.in-addr.arpa": "192.168.1.20", "30.1.168.192.in-addr.arpa": "192.168.1.30"}

    def add(self, source, *records):
        said = {}
        add_mdns_answer(said, records, source, self.REVERSE)
        return said

    def test_the_name_of_a_host(self):
        said = self.add("192.168.1.20", ("20.1.168.192.in-addr.arpa", PTR, "raspberrypi.local"))
        self.assertEqual(said["192.168.1.20"]["host"], "raspberrypi")

    def test_a_service_belongs_to_the_device_that_has_its_address(self):
        name = "Living Room._googlecast._tcp.local"
        records = [("_googlecast._tcp.local", PTR, name), (name, SRV, "tv.local"), (name, TXT, {"md": "Chromecast"})]
        said = self.add("192.168.1.30", *records, ("tv.local", A, "192.168.1.20"))
        self.assertEqual(said, {"192.168.1.20": {"host": "", "services": {"_googlecast._tcp": ("Living Room", {"md": "Chromecast"})}}})
        # Without the address it is about the device that answered.
        self.assertEqual(list(self.add("192.168.1.30", *records)), ["192.168.1.30"])
        # An address that nobody asked about, and a device that is not on the list.
        self.assertEqual(self.add("192.168.1.99", *records, ("tv.local", A, "10.0.0.1")), {})

    def test_the_best_name_and_model(self):
        for said, name, model in (
            (make_said(workstation=("raspberrypi [b8:27:eb:12:34:56]", {})), "raspberrypi", ""),
            (make_said(googlecast=("Chromecast-9f8e7d6c5b4a39281706f5e4d3c2b1a0", {"fn": "Kitchen", "md": "Nest Mini"})), "Kitchen", "Nest Mini"),
            (make_said(raop=("A4B1C2D3E4F5@Living Room", {"am": "AudioAccessory5,1"})), "Living Room", "AudioAccessory5,1"),
            (make_said(ipp=("HP LaserJet", {"ty": "HP LaserJet M404"}), smb=("NAS", {"model": "MacSamba"})), "HP LaserJet", "HP LaserJet M404"),
            # The name is a number that a program made up, so the next one counts.
            (make_said(hap=("1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f", {}), smb=("NAS", {})), "NAS", ""),
            (make_said(), "", ""),
        ):
            with self.subTest(said):
                self.assertEqual(read_mdns(said)[:2], (name, model))

    def test_what_is_a_name(self):
        self.assertTrue(is_name("DS-2CD2043G0-I20200101AAWR123456789"))
        self.assertTrue(is_name("Android_Kitchen"))
        for text in ("1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f.agentdvr", "Android_TQ4B7ZKM", "Android", "Android-2", "localhost", ""):
            self.assertFalse(is_name(text), text)


DESCRIPTION = b"""<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<deviceType>urn:schemas-upnp-org:device:InternetGatewayDevice:1</deviceType><friendlyName>Archer
  AX55</friendlyName>
<manufacturer>TP-Link</manufacturer><modelName>Archer AX55</modelName><modelNumber>1.0</modelNumber>
<serviceList><service><serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>
<controlURL>/control</controlURL></service></serviceList></device></root>"""
MAPPING = """<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>
<u:Answer xmlns:u="urn:x"><NewExternalPort>5001</NewExternalPort><NewProtocol>TCP</NewProtocol>
<NewInternalPort>5001</NewInternalPort><NewInternalClient>192.168.1.30</NewInternalClient><NewEnabled>{}</NewEnabled>
<NewPortMappingDescription>DSM</NewPortMappingDescription></u:Answer></s:Body></s:Envelope>"""


class Pages(http.server.BaseHTTPRequestHandler):
    """The pages of a made-up device."""

    def log_message(self, *_):
        pass

    def answer(self, status, data=b"", **headers):
        self.send_response(status)
        for name, value in {"Content-Length": str(len(data)), **headers}.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        port = self.server.server_port
        pages = {
            "/description.xml": (200, DESCRIPTION),
            "/bomb.xml": (200, b'<!DOCTYPE a [<!ENTITY b "bbbb">]><a>&b;</a>'),
            "/": (302, b"", f"http://{HOST}:{port}/login"),
            "/login": (200, b"<html><TITLE>\n Router &amp; more\n</TITLE></html>"),
            "/away": (302, b"", "http://192.0.2.1/"),
            "/round": (302, b"", "/round"),
        }
        status, data, *place = pages.get(self.path, (401, b""))
        self.answer(status, data, **({"Location": place[0]} if place else {}), **({"WWW_Authenticate": 'Basic realm="IP Camera"'} if status == 401 else {}))

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        # Two entries, of which one is off, and then the error that ends the list.
        for number, on in ((0, 1), (1, 0)):
            if f"<NewPortMappingIndex>{number}<" in body:
                self.answer(200, MAPPING.format(on).encode())
                return
        self.answer(500)


class TestPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer((HOST, 0), Pages)
        cls.port = cls.server.server_port
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_a_description_and_the_open_ports_of_the_router(self):
        said = read_description((HOST, f"http://{HOST}:{self.port}/description.xml"))
        self.assertEqual(merge_descriptions([said]), ("Archer AX55", "TP-Link", "Archer AX55 1.0",
                                                      ["urn:schemas-upnp-org:device:InternetGatewayDevice:1"]))
        self.assertEqual(said["controls"], [("urn:schemas-upnp-org:service:WANIPConnection:1", f"http://{HOST}:{self.port}/control")])
        self.assertEqual(read_mappings(HOST, said["controls"]),
                         [{"protocol": "TCP", "outside": "5001", "ip": "192.168.1.30", "port": "5001", "text": "DSM"}])

    def test_the_ports_that_the_router_opens(self):
        connection = Connection(ipaddress.ip_network("127.0.0.0/24"), "127.0.0.9", "", HOST)
        places = {(HOST, f"http://{HOST}:{self.port}/description.xml"), ("192.168.1.99", "http://192.168.1.99/other.xml")}
        with mock.patch.object(identify_module, "ask_ssdp", lambda own, kinds: places if "InternetGatewayDevice:1" in kinds[0] else set()):
            self.assertEqual([mapping["port"] for mapping in identify_module.find_mappings(connection)], ["5001"])
            # A router that does not say is another thing than one that opens none.
            self.assertIsNone(identify_module.find_mappings(connection._replace(gateway="192.168.1.1")))

    def test_pages_are_read_only_from_the_device_itself(self):
        for address in ("http://192.0.2.1/x.xml", f"https://{HOST}/x.xml", "file:///etc/passwd", f"http://{HOST}:{self.port}/bomb.xml"):
            with self.subTest(address), self.assertRaises(ValueError):
                read_description((HOST, address))
        self.assertEqual(read_mappings(HOST, [("x", "http://192.0.2.1/control")]), [])

    def test_xml_that_could_do_harm_is_refused(self):
        for data in (b'<!DOCTYPE a><a/>', b"<a>\0</a>", "<!DOCTYPE a><a/>".encode("utf-16")):
            with self.subTest(data), self.assertRaises(ValueError):
                read_xml(data)
        self.assertEqual(read_xml(b'<a xmlns="urn:x"><b/></a>')[0].tag, "b")

    def test_the_name_of_a_router_that_is_only_its_upnp(self):
        page = {"friendlyName": "UPNP IGD", "manufacturer": "Acme", "modelName": "R200", "modelNumber": "V3", "types": []}
        self.assertEqual(merge_descriptions([page]), ("", "Acme", "R200 V3", []))
        self.assertEqual(merge_descriptions([]), ("", "", "", []))

    def test_the_title_of_a_web_page(self):
        self.assertEqual(read_web_page((HOST, self.port)), "Router & more")

    def test_pages_that_lead_elsewhere_or_need_a_password(self):
        for path, title in (("/away", ""), ("/round", ""), ("/secret", "IP Camera")):
            real = identify_module.fetch
            with self.subTest(path), mock.patch.object(
                    identify_module, "fetch", lambda ip, port, place, path=path: real(ip, port, path if place == "/" else place)):
                self.assertEqual(read_web_page((HOST, self.port)), title)


class TestPorts(unittest.TestCase):
    def test_open_and_closed_ports(self):
        with socket.create_server((HOST, 0)) as server:
            port = server.getsockname()[1]
            self.assertEqual(check_port((HOST, port)), "")
        # A closed port says so at once, also on Windows.
        start = time.monotonic()
        self.assertIsNone(check_port((HOST, port)))
        self.assertLess(time.monotonic() - start, 1)

    def test_a_device_that_sleeps_is_asked_twice(self):
        asked = []

        def answer(place):
            asked.append(place)
            if place == ("192.168.1.20", 22) and asked.count(place) == 2:
                return "SSH-2.0"
            if place == ("192.168.1.21", 80):
                return None
            raise TimeoutError

        with mock.patch.object(identify_module, "check_port", answer):
            self.assertEqual(check_ports(["192.168.1.20", "192.168.1.21"]), {("192.168.1.20", 22): "SSH-2.0", ("192.168.1.21", 80): None})
        self.assertEqual((asked.count(("192.168.1.20", 23)), asked.count(("192.168.1.21", 80))), (2, 1))

    def test_what_ssh_says(self):
        with socket.create_server((HOST, 0)) as server:
            port = server.getsockname()[1]
            real = identify_module.connect

            def answer():
                link, _ = server.accept()
                link.sendall(b"SSH-2.0-OpenSSH_9.6\x1b[31m\r\nmore")
                link.close()

            threading.Thread(target=answer, daemon=True).start()
            with mock.patch.object(identify_module, "connect", lambda sock, place: real(sock, (HOST, port))):
                self.assertEqual(check_port((HOST, 22)), "SSH-2.0-OpenSSH_9.6 [31m")

    def test_what_the_ports_that_can_be_traps_say(self):
        """Another LAN Watch greets at its traps, and waits for an answer. Telnet talks too, and the rest waits for the other side."""
        for port, said, found, answered in ((23, identify_module.GREETING, None, identify_module.ANSWER), (23, b"\xff\xfd\x18login:", "", b""),
                                            (21, b"220 (vsFTPd 3.0.3)\r\n", "220 (vsFTPd 3.0.3)", b""), (21, identify_module.GREETING, None, identify_module.ANSWER)):
            heard = []
            with socket.create_server((HOST, 0)) as server:
                place, real = server.getsockname(), identify_module.connect

                def answer(said=said, heard=heard):
                    link, _ = server.accept()
                    with link:
                        link.sendall(said)
                        heard.append(link.recv(100))

                worker = threading.Thread(target=answer, daemon=True)
                worker.start()
                with self.subTest(said), mock.patch.object(identify_module, "connect", lambda sock, _: real(sock, place)):
                    self.assertEqual(check_port((HOST, port)), found)
                    worker.join(5)
                    self.assertEqual(heard, [answered])

    def test_the_key_of_a_computer_with_ssh(self):
        """The first key was made for this test, and its fingerprint is the one that ssh-keygen shows."""
        def ask(*lines):
            with mock.patch.object(identify_module, "run", lambda *command: "\r\n".join(lines)):
                return identify_module.ask_ssh_key("192.168.1.31")

        curve = "192.168.1.31 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPeFLJNC6lI5TwLuOqKna8XRREQaum4er40NSS5Y8z0X"
        rsa, new = "192.168.1.31 ssh-rsa AAAA", "192.168.1.31 ssh-new AAAA"
        self.assertEqual(ask("# 192.168.1.31:22 SSH-2.0-OpenSSH_9.2", rsa, curve), "ssh-ed25519 SHA256:pkBIoRoHqcj79cpSs/8g48ZdIqRMLWl9n73LoIgbNFo")
        self.assertRegex(ask(rsa, new), r"^ssh-rsa SHA256:\S{43}$")
        self.assertEqual([ask(new), ask()], ["", ""])

    def test_the_names_that_the_router_has(self):
        ips = [f"192.168.1.{number}" for number in range(20, 26)]
        names = ("Galaxy-S24.lan", "printer.fritz.box", "192.168.1.22", "23.1.168.192.in-addr.arpa", "nas.example.org", "")
        answers = [(make_answer(make_record(f"{ip.split('.')[3]}.1.168.192.in-addr.arpa", PTR, make_name(name) if name else b"\0")), "192.168.1.1")
                   for ip, name in zip(ips, names)]
        # Not asked, and not about a device on the list.
        answers.append((make_answer(make_record("20.1.168.192.in-addr.arpa", PTR, make_name("fake"))), "192.168.1.66"))
        answers.append((make_answer(make_record("99.1.168.192.in-addr.arpa", PTR, make_name("other"))), "192.168.1.1"))
        with mock.patch.object(identify_module, "ask_all", return_value=answers) as asked:
            found = identify_module.ask_dns("192.168.1.11", {"192.168.1.1"}, ips)
        self.assertEqual(found, {"192.168.1.20": "Galaxy-S24", "192.168.1.21": "printer", "192.168.1.24": "nas.example.org"})
        packet, place = asked.call_args[0][1][0]
        self.assertEqual((place, packet[2:4], packet[-2:]), (("192.168.1.1", 53), b"\x01\x00", b"\x00\x01"))

    def test_the_names_of_computers_that_speak_llmnr(self):
        answers = [(make_answer(make_record("20.1.168.192.IN-ADDR.arpa", PTR, make_name("annas-laptop"))), "192.168.1.20"),
                   # Nobody speaks for another device, nor about one that is not on the list.
                   (make_answer(make_record("21.1.168.192.in-addr.arpa", PTR, make_name("fake"))), "192.168.1.66"),
                   (make_answer(make_record("66.1.168.192.in-addr.arpa", PTR, make_name("other"))), "192.168.1.66")]
        with mock.patch.object(identify_module, "ask_all", return_value=answers) as asked:
            self.assertEqual(identify_module.ask_llmnr("192.168.1.11", ["192.168.1.20", "192.168.1.21"]), {"192.168.1.20": "annas-laptop"})
        self.assertEqual([place for _, place in asked.call_args[0][1]], [("224.0.0.252", 5355)] * 2)

    def test_netbios(self):
        def make_row(name, kind, flags):
            return name.encode().ljust(15) + bytes([kind]) + struct.pack(">H", flags)

        rows = [make_row("WORKGROUP", 0, 0x8400), make_row("DESKTOP-ANNA", 0x20, 0x400), make_row("DESKTOP-ANNA", 0, 0x400)]
        self.assertEqual(read_netbios(bytes(56) + bytes([3]) + b"".join(rows)), "DESKTOP-ANNA")
        self.assertEqual(read_netbios(b""), "")


class TestIdentify(unittest.TestCase):
    CONNECTION = Connection(ipaddress.ip_network("192.168.1.0/24"), "192.168.1.11", "04:7c:16:00:00:0c", "192.168.1.1",
                            ("04:7c:16:00:00:0c", "00:11:6b:00:00:02"))
    DEVICES = {"04:7c:16:00:00:0c": ["192.168.1.11"], "3c:84:6a:00:00:01": ["192.168.1.1"],
               "b8:27:eb:00:00:14": ["192.168.1.20", "192.168.1.21"], "20:e5:2a:00:00:01": ["10.0.0.1", "192.168.0.1"]}

    def identify(self, checked, **changes):
        """Returns what identify() finds out from made-up answers, when it checks the ports of these devices."""
        answers = {
            "ask_mdns": lambda own, ips: self.assertNotIn("192.168.0.1", ips) or {"192.168.1.21": make_said(workstation=("raspberrypi [b8:27:eb:00:00:14]", {})),
                                          "192.168.1.11": {"host": "1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f.agentdvr", "services": {}}},
            "ask_ssdp": lambda own: {("192.168.1.1", "http://192.168.1.1/a"), ("192.168.1.99", "http://192.168.1.99/a")},
            "ask_llmnr": lambda own, ips: {"192.168.1.11": "desktop-anna"},
            "ask_netbios": lambda own, ips: {"192.168.1.11": "DESKTOP-ANNA"},
            "ask_dns": lambda own, servers, ips: {"192.168.1.20": " ".join(sorted(servers))},
            "check_port": lambda place: {("192.168.1.20", 22): "SSH-2.0", ("192.168.1.21", 80): "", ("192.168.1.21", 53): "",
                                         ("192.168.1.1", 23): None}[place],
            "ask_ssh_key": lambda ip: {"192.168.1.20": "ssh-ed25519 SHA256:abc"}[ip],
            "read_web_page": lambda place: "Home Assistant",
            "read_description": lambda place: {"friendlyName": "Archer", "manufacturer": "TP-Link", "modelName": "AX55", "types": ["t"]},
        }
        with mock.patch.multiple(identify_module, **{**answers, **changes}), mock.patch.object(socket, "gethostname", lambda: "MYPC"):
            return identify(self.CONNECTION, self.DEVICES, checked)

    def test_everything_is_put_together(self):
        facts = self.identify(list(self.DEVICES))
        self.assertEqual(list(facts), list(self.DEVICES))
        self.assertEqual(facts["b8:27:eb:00:00:14"], {
            # The router and the device with a DNS server of its own were asked for names.
            "names": {"mDNS": "raspberrypi", "DNS": "192.168.1.1 192.168.1.21"}, "make": "", "model": "", "system": "",
            "services": ["_workstation._tcp"], "types": [], "ports": {"22": "SSH-2.0", "53": "", "80": ""}, "page": "Home Assistant",
            "key": "ssh-ed25519 SHA256:abc", "silent": False, "outside": False})
        # Nothing can be asked outside the range.
        outside = facts["20:e5:2a:00:00:01"]
        self.assertEqual((outside["outside"], outside["ports"], outside["silent"], outside["names"]), (True, None, False, {}))
        # The router says that a port is closed, and this computer says nothing.
        self.assertEqual([(what["ports"], what["silent"]) for what in facts.values()][:2], [({}, True), ({}, False)])
        self.assertEqual(facts["3c:84:6a:00:00:01"]["model"], "AX55")
        # This computer knows its own name, and the one with a number of a program does not count.
        self.assertEqual(facts["04:7c:16:00:00:0c"]["names"], {"system": "MYPC", "LLMNR": "desktop-anna", "NetBIOS": "DESKTOP-ANNA"})

    def test_without_the_ports_of_some_or_of_all(self):
        facts = self.identify([])
        self.assertEqual({(what["ports"], what["silent"]) for what in facts.values()}, {(None, False)})
        facts = self.identify(["3c:84:6a:00:00:01"])
        self.assertEqual([(what["ports"], what["silent"]) for what in facts.values()], [(None, False), ({}, False), (None, False), (None, False)])

    def test_what_shows_that_it_is_an_android(self):
        for host, services, system in (("Android_TQ4B7ZKM", {}, "Android"), ("Android-3", {}, "Android"), ("Androids", {}, ""),
                                       ("", {"_nearbypresence._tcp": ("nearby", {})}, "Android")):
            facts = self.identify([], ask_mdns=lambda own, ips, said={"host": host, "services": services}: {"192.168.1.20": said})
            with self.subTest(host):
                found = facts["b8:27:eb:00:00:14"]
                self.assertEqual((found["system"], found["names"].get("host")), (system, "Androids" if host == "Androids" else None))

    def test_a_gadget_of_tuya(self):
        for ports, make in (((6668,), "Tuya"), ((6668, 22), ""), ((80,), "")):
            facts = self.identify(["b8:27:eb:00:00:14"], check_port=lambda place, ports=ports: {port: "" for port in ports}[place[1]])
            with self.subTest(ports):
                self.assertEqual(facts["b8:27:eb:00:00:14"]["make"], make)


class TestKinds(unittest.TestCase):
    def test_kinds(self):
        for expected, maker, private, facts in (
            ("Camera", "", False, {"ports": {"554": ""}}),
            ("Camera", "D-Link International", False, {"names": {"host": "DCS-6100LH-A1B2C3"}}),
            ("Camera", "Hangzhou Hikvision Digital Technology Co.,Ltd.", False, {}),
            ("Printer", "HP Inc.", False, {"services": ["_ipp._tcp"]}),
            # A computer that shares a printer is no printer.
            ("Computer", "", False, {"services": ["_ipp._tcp", "_ssh._tcp"]}),
            ("Phone or tablet", "", True, {"ports": {"62078": ""}}),
            ("Phone or tablet", "", True, {"names": {"DHCP": "Annas-iPhone"}}),
            ("Phone or tablet", "", True, {"system": "Android 14"}),
            ("TV or speaker", "", False, {"system": "Android 12", "services": ["_androidtvremote2._tcp"]}),
            ("Phone or tablet?", "", True, {}),
            ("Computer", "Intel Corporate", True, {"system": "Windows"}),
            ("Computer", "", False, {"names": {"LLMNR": "annas-laptop"}}),
            ("Access point?", "NETGEAR", False, {"outside": True}),
            ("Network drive", "Synology Incorporated", False, {"ports": {"445": "", "22": ""}}),
            ("Raspberry Pi", "Raspberry Pi Trading Ltd", False, {"ports": {"22": ""}}),
            ("Computer", "", False, {"ports": {"445": ""}}),
            ("Computer", "Apple, Inc.", False, {"model": "Mac14,2", "services": ["_airplay._tcp"]}),
            ("Game console", "Nintendo Co.,Ltd", False, {}),
            ("TV or speaker", "Google, Inc.", False, {"services": ["_googlecast._tcp"]}),
            ("TV or speaker", "", False, {"types": ["urn:schemas-upnp-org:device:MediaRenderer:1"]}),
            ("Smart home", "Espressif Inc.", False, {}),
            ("Smart home", "", False, {"make": "Tuya", "ports": {"6668": ""}}),
            ("", "Cisco Systems, Inc", False, {"ports": {}}),
            ("", "", False, {}),
        ):
            with self.subTest(expected=expected, maker=maker, facts=facts):
                self.assertEqual(guess_kind(facts, maker, private), expected)


if __name__ == "__main__":
    unittest.main()
