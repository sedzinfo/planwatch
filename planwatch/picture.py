"""A picture that the app draws itself, pixel by pixel. Tk draws lines only in whole pixels, so that its curves have steps.
Here a line covers the pixels at its edges only in part, which looks smooth.
"""

import math
import tkinter as tk


def cover(low, high):
    """Returns the pixels between two places, each with how much of it is between them, from 0 to 1."""
    return [(pixel, min(pixel + 1, high) - max(pixel, low)) for pixel in range(math.floor(low), math.ceil(high))]


class Picture:
    """A picture of one color, to draw on. The columns and the rows of its pixels count from the top left, from 0."""

    def __init__(self, width, height, color):
        self.width, self.height = width, height
        # The red, the green and the blue of all pixels, row by row.
        self.planes = [bytearray([part]) * (width * height) for part in bytes.fromhex(color[1:])]

    def fill(self, row, start, end, color):
        """Colors the pixels of a row from start up to end."""
        at = row * self.width
        for plane, part in zip(self.planes, bytes.fromhex(color[1:])):
            plane[at + start:at + end] = bytes([part]) * (end - start)

    def blend(self, cells, color):
        """Puts a color on pixels. cells has how much of each pixel it covers, from 0 to 1, by its column and its row."""
        places = [(row * self.width + column, share) for (column, row), share in cells.items()]
        for plane, part in zip(self.planes, bytes.fromhex(color[1:])):
            for at, share in places:
                plane[at] += int((part - plane[at]) * share)

    def cut(self, left, top, right, bottom):
        """Returns the part of the picture between two columns and two rows as a picture of its own."""
        part = Picture(right - left, bottom - top, "#000000")
        starts = [row * self.width + left for row in range(top, bottom)]
        part.planes = [bytearray().join([plane[at:at + part.width] for at in starts]) for plane in self.planes]
        return part

    def make_photo(self, master):
        """Returns the picture as Tk shows it. It is gone when nobody keeps it."""
        pixels = bytearray(3 * self.width * self.height)
        for at, plane in enumerate(self.planes):
            pixels[at::3] = plane
        return tk.PhotoImage(master=master, data=b"P6 %d %d 255\n" % (self.width, self.height) + pixels, format="ppm")
