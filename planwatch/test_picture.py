"""Tests of the picture that the app draws itself, and of the arches in it. Run them with
`python -m unittest planwatch.test_picture` in the top folder of the repository."""

import math
import tkinter as tk
import unittest

from planwatch.picture import Picture, cover
from planwatch.test_app import can_open_window
from planwatch.wifi_graph import Arch


def get_pixels(picture):
    """Returns the colors of a picture, row by row."""
    colors = ["%02x%02x%02x" % color for color in zip(*picture.planes)]
    return [colors[row * picture.width:(row + 1) * picture.width] for row in range(picture.height)]


class TestPicture(unittest.TestCase):
    def test_how_much_of_a_pixel_is_covered(self):
        for low, high, cells in ((1.25, 3.5, [(1, 0.75), (2, 1), (3, 0.5)]), (1.25, 1.5, [(1, 0.25)]), (1, 3, [(1, 1), (2, 1)]),
                                 (2, 2, []), (3.5, 1, [])):
            with self.subTest(low=low, high=high):
                self.assertEqual(cover(low, high), cells)

    def test_colors(self):
        picture = Picture(4, 2, "#102030")
        picture.fill(1, 1, 3, "#ffffff")
        picture.blend({(0, 0): 1, (1, 0): 0.5, (2, 1): 0.5}, "#00ff30")
        self.assertEqual(get_pixels(picture), [["00ff30", "088f30", "102030", "102030"], ["102030", "ffffff", "80ff98", "102030"]])
        part = picture.cut(1, 0, 3, 2)
        self.assertEqual(get_pixels(part), [["088f30", "102030"], ["ffffff", "80ff98"]])
        # A part is a picture of its own.
        part.fill(0, 0, 2, "#000000")
        self.assertEqual(get_pixels(picture)[0][1], "088f30")

    @unittest.skipUnless(can_open_window(), "no screen")
    def test_what_tk_shows(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        picture = Picture(3, 2, "#0a0d1a")
        picture.fill(1, 2, 3, "#ff8000")
        photo = picture.make_photo(root)
        self.assertEqual((photo.width(), photo.height()), (3, 2))
        self.assertEqual([photo.get(x, 1) for x in range(3)], [(10, 13, 26), (10, 13, 26), (255, 128, 0)])


class TestArch(unittest.TestCase):
    # As the graph has them: at 2.4 and at 5 GHz, a weak one, one in a small window, and two that only a made-up
    # announcement has. Then the width of the line.
    SHAPES = (
        (Arch(100, 230, 40.3, 300), 2), (Arch(100.4, 121.2, 40.8, 300), 1.3), (Arch(100, 360, 270, 300), 3), (Arch(100, 104, 60, 90), 2),
        (Arch(100, 101, 40, 300), 3), (Arch(100, 230, 299, 300), 2),
    )

    def test_the_places_of_an_arch(self):
        arch = Arch(100, 300, 50, 150)
        self.assertEqual([arch.get_y(x) for x in (100, 200, 250, 300)], [150, 50, 56.25, 150])
        self.assertEqual([arch.get_sides(y) for y in (50, 56.25, 150)], [(200, 200), (150, 250), (100, 300)])
        # On the line, above it, below it, beside its foot, and where it is neither below nor beside it.
        for x, y, distance in ((200, 50, 0), (300, 150, 0), (200, 40, 10), (200, 60, 10), (307, 150, 7), (90, 40, math.inf)):
            with self.subTest(x=x, y=y):
                self.assertAlmostEqual(arch.get_distance(x, y), distance)

    def test_the_line_of_an_arch(self):
        for arch, width in self.SHAPES:
            cells = arch.find_line(width)
            with self.subTest(arch=arch, width=width):
                self.assertTrue(all(0 <= share <= 1 for share in cells.values()))
                # It stays where the arch is, and above the bottom.
                columns, rows = zip(*cells)
                self.assertTrue(math.floor(arch.left - width) <= min(columns) and max(columns) <= arch.right + width)
                self.assertTrue(math.floor(arch.top - width) <= min(rows) and max(rows) == arch.bottom - 1)
                # It has no gap: each pixel touches another one of the line on its way from foot to foot.
                solid = {cell for cell, share in cells.items() if share > 0.2}
                todo = [min(solid)]
                while todo:
                    column, row = todo.pop()
                    near = {(column + dx, row + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)} & solid
                    solid -= near
                    todo += near
                self.assertEqual(solid, set())

    def test_the_line_is_smooth(self):
        for arch, width in self.SHAPES[:3]:
            cells = arch.find_line(width)
            places = [arch.left + (arch.right - arch.left) * step / 20000 for step in range(20001)]
            length = sum(math.hypot(after - before, arch.get_y(after) - arch.get_y(before)) for before, after in zip(places, places[1:]))
            with self.subTest(arch=arch, width=width):
                # A line in whole pixels is wider where it is flat or steep than where it is in between.
                self.assertAlmostEqual(sum(cells.values()) / length, width, delta=width * 0.02)
                self.assertGreater(sum(0.05 < share < 0.95 for share in cells.values()), len(cells) / 4)
