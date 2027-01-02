"""Tests of the graph of the Wi-Fi networks, with the hidden window and made-up devices. Run them with
`python -m unittest planwatch.test_wifi_graph` in the top folder of the repository."""

from planwatch.demo import ACCESS_POINTS
from planwatch.fakes import WindowTest
from planwatch.theme import THEMES
from planwatch.wifi import get_band


class TestWifiGraph(WindowTest):
    def get_top(self, point):
        """Returns the place of the top of an arch in the graph."""
        arch = self.app.wifi_tab.graph.arches[point.mac]
        return round((arch.left + arch.right) / 2), round(arch.top)

    def get_color(self, x, y):
        """Returns the color of a place in the picture of the graph."""
        picture = self.app.wifi_tab.graph.picture
        return "#" + "".join(f"{plane[y * picture.width + x]:02x}" for plane in picture.planes)

    def get_graph_texts(self, tag="all"):
        """Returns the texts in the graph. One that has a rim is there several times."""
        graph = self.app.wifi_tab.graph
        return [graph.itemcget(item, "text") for item in graph.find_withtag(tag) if graph.type(item) == "text"]

    def test_the_arches_of_the_graph(self):
        graph, points = self.show_graph(), self.app.wifi_tab.points
        self.assertEqual(set(graph.arches), set(points))
        for text in ("2.4 GHz", "8 access points", "5 GHz", "4 access points", "Known", "Risky", "Others", "(hidden)", "100%", "13"):
            self.assertIn(text, self.get_graph_texts())
        self.assertNotIn("6 GHz", self.get_graph_texts())
        # As high as the signal, and as wide as the channels.
        by_signal = sorted(points.values(), key=lambda point: -point.signal)
        self.assertEqual(sorted(by_signal, key=lambda point: self.get_top(point)[1]), by_signal)
        for band in ("2.4 GHz", "5 GHz"):
            units = [(graph.arches[point.mac].right - graph.arches[point.mac].left) / (point.span[1] - point.span[0])
                     for point in points.values() if get_band(point.frequency) == band]
            self.assertAlmostEqual(min(units), max(units), places=6)
        colors = THEMES[self.app.theme]
        tops = {mac: self.get_color(*self.get_top(point)) for mac, point in points.items()}
        self.assertEqual({points[mac].name for mac, color in tops.items() if color == colors["known"]}, {"Anna Home", "DIRECT-d0-HP M404 LaserJet"})
        self.assertEqual({points[mac].name for mac, color in tops.items() if color == colors["bad"]}, {"Anna Home", "Corner Cafe", "grandpa"})
        # The picture that Tk shows is the same one.
        self.assertEqual((graph.photo.width(), graph.photo.height()), graph.size)

    def test_a_click_in_the_graph(self):
        graph = self.show_graph()
        for point in self.app.wifi_tab.points.values():
            x, y = self.get_top(point)
            graph.event_generate("<Button-1>", x=x, y=y)
            with self.subTest(point.mac):
                self.assertEqual(self.app.wifi_tab.get_chosen(), point)
                self.assertIn(point.mac, self.app.details.texts[0].get("1.0", "end"))
        # Inside an arch too, but not beside them.
        graph.event_generate("<Button-1>", x=self.get_top(ACCESS_POINTS[5][1])[0], y=round(graph.bottom) - 5)
        self.assertEqual(self.app.wifi_tab.get_chosen(), ACCESS_POINTS[5][1])
        graph.event_generate("<Button-1>", x=graph.size[0] - 30, y=round(graph.top) + 5)
        self.assertEqual((self.app.wifi_tab.get_chosen(), self.get_text(self.app.details.chosen_state)), (None, "Choose one in the graph"))

    def test_the_name_under_the_mouse(self):
        graph = self.show_graph()
        self.assertEqual(graph.find_withtag("tip"), ())
        for number, text in ((2, "71%, channel 1, 20 MHz wide"), (5, "42%, channel 100, 160 MHz wide")):
            point = ACCESS_POINTS[number][1]
            x, y = self.get_top(point)
            graph.event_generate("<Motion>", x=x, y=y)
            self.assertEqual(self.get_graph_texts("tip")[:2], [point.name, text])
            left, top, right, bottom = graph.bbox(graph.find_withtag("tip")[-1])
            self.assertTrue(0 < left < right < graph.size[0] and 0 < top < bottom < graph.size[1])
        # A look that ends meanwhile draws it again.
        self.app.refresh()
        self.assertEqual(len(self.get_graph_texts("tip")), 3)
        graph.event_generate("<Leave>")
        self.assertEqual(graph.find_withtag("tip"), ())

    def test_the_search_in_the_graph(self):
        graph = self.show_graph()
        places = [graph.coords(item) for item in graph.find_all() if graph.type(item) == "text" and graph.itemcget(item, "text") == "124"]
        self.app.query.set("cafe")
        self.assertEqual({self.app.wifi_tab.points[mac].name for mac in graph.arches}, {"Corner Cafe", "Corner Cafe staff"})
        self.assertIn("0 access points", self.get_graph_texts())
        # The channels stay where they are.
        self.assertEqual([graph.coords(item) for item in graph.find_all() if graph.type(item) == "text" and graph.itemcget(item, "text") == "124"], places)

    def test_the_sizes_and_bands_of_the_graph(self):
        graph, points = self.show_graph(), self.app.wifi_tab.points
        wide = len(self.get_graph_texts())
        for width, height, shown in ((700, 200, True), (250, 400, False), (1300, 100, False)):
            self.show_graph(width, height)
            with self.subTest(width=width, height=height):
                self.assertEqual(bool(graph.arches), shown)
                self.assertLess(len(self.get_graph_texts()), wide)
        # Of 6 GHz it shows the part that all countries allow, and the rest when somebody is there.
        low, high = (ACCESS_POINTS[0][1]._replace(mac=f"02:00:00:00:00:0{number}", frequency=frequency, span=(frequency - 10, frequency + 10))
                     for number, frequency in enumerate((5975, 6855)))
        for point, channel in ((low, "85"), (high, "181")):
            points[point.mac] = point
            self.show_graph()
            self.assertIn("6 GHz", self.get_graph_texts())
            self.assertEqual(max(filter(str.isdigit, self.get_graph_texts()), key=int), "229" if point == high else "173")
            self.assertIn(channel, self.get_graph_texts())

    def test_the_graph_in_the_other_theme(self):
        graph = self.show_graph()
        for _ in range(2):
            self.app.settings_bar.switches["dark"].turn()
            self.assertEqual({graph.cget("bg"), self.get_color(0, 0)}, {THEMES[self.app.theme]["card"]})
