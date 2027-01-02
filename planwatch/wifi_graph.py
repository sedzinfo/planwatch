"""The graph of the Wi-Fi networks: each access point is an arch, as wide as the channels that it uses and as high as
its signal. It shows who shares a channel, and where there is room.
"""

import math
import tkinter as tk
from typing import NamedTuple

from planwatch.helpers import create_round_rect
from planwatch.picture import Picture, cover
from planwatch.wifi import CHANNEL_0, get_band, get_channel

# The parts of each band that Wi-Fi uses, in MHz, the channels that the axis names, and how much of the width it gets.
BANDS = {
    "2.4 GHz": (((2400, 2485),), range(1, 14), 1),
    "5 GHz": (((5165, 5335), (5485, 5900)), (36, 44, 52, 60, 100, 108, 116, 124, 132, 140, 149, 157, 165, 173), 1.15),
    "6 GHz": (((5935, 7125),), range(5, 234, 16), 1.15),
}
# Many countries allow only this part of 6 GHz, so the rest shows only when somebody uses it.
LOWER_6 = (5935, 6435)
# The kinds of networks from the back to the front, and their names in the legend.
KINDS = {"other": "Others", "risky": "Risky", "known": "Known"}


def mix(back, front, share):
    """Returns the color front as it looks when this share of it covers back. Tk has no see-through colors."""
    pairs = [(int(back[at:at + 2], 16), int(front[at:at + 2], 16)) for at in (1, 3, 5)]
    return "#" + "".join(f"{round(low + (high - low) * share):02x}" for low, high in pairs)


class Axis:
    """Where the frequencies of a band are, from left to right. Between its parts is a pause."""

    def __init__(self, parts, left, right, pause):
        self.unit = (right - left - pause * (len(parts) - 1)) / sum(high - low for low, high in parts)
        self.parts = []
        for low, high in parts:
            self.parts.append((low, high, left))
            left += (high - low) * self.unit + pause

    def get_x(self, frequency):
        """Returns the place of a frequency. One beside the parts is at the nearest end of one."""
        low, high, start = next((part for part in self.parts if frequency <= part[1]), self.parts[-1])
        return start + (min(max(frequency, low), high) - low) * self.unit


class Arch(NamedTuple):
    """Where an arch is, in pixels: its two feet, its top, and the bottom on which it stands."""

    left: float
    right: float
    top: float
    bottom: int

    def get_y(self, x):
        """Returns how far down the line is at a place between the feet."""
        return self.top + (self.bottom - self.top) * ((2 * x - self.left - self.right) / (self.right - self.left)) ** 4

    def get_sides(self, y):
        """Returns where the line is on the left and on the right, at a place between the top and the bottom."""
        middle = (self.left + self.right) / 2
        reach = (self.right - middle) * ((y - self.top) / (self.bottom - self.top)) ** 0.25
        return middle - reach, middle + reach

    def get_distance(self, x, y):
        """Returns about how far a place is from the line: up or down, or to the side."""
        ways = [math.inf]
        if self.left <= x <= self.right:
            ways.append(abs(y - self.get_y(x)))
        if self.top <= y <= self.bottom:
            ways += [abs(x - side) for side in self.get_sides(y)]
        return min(ways)

    def find_line(self, width):
        """Returns how much of each pixel the line covers, from 0 to 1, by the column and the row of the pixel."""
        # A flat top between two rows of pixels would look blurred.
        arch = self._replace(top=round(self.top - width / 2) + width / 2)
        middle, half, high = (self.left + self.right) / 2, (self.right - self.left) / 2, self.bottom - arch.top
        # How much of the way from the middle to a foot the line goes more to the side than down.
        turn = (half / high / 4) ** (1 / 3)
        cells = {}
        # After that, each row has a piece of the line on both sides, and before it, each column has one. Where the two
        # meet, both look, so that there is no gap.
        for row in range(math.ceil(arch.top), self.bottom) if turn < 1 else ():
            sides = arch.get_sides(row + 0.5)
            place = (sides[1] - middle) / half
            if place > 0.9 * turn:
                reach = width / 2 * math.hypot(1, half / high / 4 / place ** 3)
                for x in sides:
                    for column, share in cover(x - reach, x + reach):
                        cells[column, row] = max(share, cells.get((column, row), 0))
        flat = half * min(1, turn)
        for column in range(math.floor(middle - flat), math.ceil(middle + flat)):
            reach = width / 2 * math.hypot(1, 4 * high / half * ((column + 0.5 - middle) / half) ** 3)
            y = arch.get_y(column + 0.5)
            for row, share in cover(max(y - reach, arch.top - width / 2), min(y + reach, self.bottom)):
                cells[column, row] = max(share, cells.get((column, row), 0))
        return cells


class WifiGraph(tk.Canvas):
    """The arches of the access points that the search lets through, with a name on those that have room for it.

    A click on an arch chooses its access point, as a click on a row of the table does. Pointing at it tells what it is.
    """

    def __init__(self, parent, app, tab):
        super().__init__(parent, highlightthickness=0, borderwidth=0)
        self.app, self.tab = app, tab
        self.size = (0, 0)
        # Where the mouse is, and by MAC address the arches and the boxes of the names.
        self.mouse, self.arches, self.names = None, {}, {}
        # The lines and the arches, and what Tk shows of them: all, and the arch under the mouse.
        self.picture = self.photo = self.spot = None
        self.bind("<Configure>", self.fit)
        self.bind("<Motion>", self.follow)
        self.bind("<Leave>", self.follow)
        self.bind("<Button-1>", self.choose)

    ############################################################################
    # The mouse

    def find_mac(self, x, y):
        """Returns the MAC address of the access point whose line or name is the nearest to a place, or None.

        Inside an arch there is always one, and elsewhere it has to be near.
        """
        near = {mac: arch.get_distance(x, y) for mac, arch in self.arches.items()}
        for mac, (left, top, right, bottom) in self.names.items():
            near[mac] = min(near[mac], math.hypot(max(left - x, 0, x - right), max(top - y, 0, y - bottom)))
        inside = any(arch.left < x < arch.right and arch.get_y(x) < y < arch.bottom for arch in self.arches.values())
        mac = min(near, key=near.get, default=None)
        return mac if mac and (inside or near[mac] < self.app.scale(12)) else None

    def follow(self, event):
        """Takes in where the mouse is, or that it left."""
        self.mouse = None if event.type == tk.EventType.Leave else (event.x, event.y)
        self.draw_tip()

    def choose(self, event):
        """Chooses the access point under the mouse, and shows what is known about it. A click beside all arches chooses none."""
        self.tab.table.selection_set(self.find_mac(event.x, event.y) or ())
        self.app.details.show_details()
        self.draw()

    ############################################################################
    # The drawing

    def fit(self, event):
        """Takes in the size, and draws everything for it."""
        self.size = (event.width, event.height)
        self.draw()

    def draw(self):
        """Draws everything again."""
        c, s, fonts = self.app.colors, self.app.scale, self.app.fonts
        self.delete("all")
        self.configure(bg=c["card"])
        self.arches, self.names = {}, {}
        self.hues = {"known": c["known"], "risky": c["bad"], "other": c["muted"]}
        # The axes are those of all access points, so that they stay as they are while the user types a search.
        points = self.tab.points.values()
        bands = [band for band in BANDS if any(get_band(point.frequency) == band for point in points)]
        width, height = self.size
        if not bands or width < s(300) or height < s(120):
            return
        self.top, self.bottom = s(62), height - s(34)
        self.picture = Picture(width, height, c["card"])
        rows = [(point, self.get_kind(texts)) for point, texts in self.tab.get_rows()]
        legend = self.draw_legend({kind for _, kind in rows})
        left, gap = max(s(58), fonts["small"].measure("Channel") + s(16)), s(40)
        room = (width - s(20) - left - gap * (len(bands) - 1)) / sum(BANDS[band][2] for band in bands)
        for band in bands:
            right = left + room * BANDS[band][2]
            parts, channels, _ = BANDS[band]
            if band == "6 GHz" and all(point.span[1] <= LOWER_6[1] for point in points if get_band(point.frequency) == band):
                parts = (LOWER_6,)
            axis = Axis(parts, left, right, s(18))
            inside = [(point, kind) for point, kind in rows if get_band(point.frequency) == band]
            self.draw_axes(axis, left, band == bands[0])
            self.draw_channels(axis, band, channels)
            self.create_text(left, s(24), text=band, anchor="w", fill=c["text"], font=fonts["label"])
            count = f"{len(inside)} access point{'s' if len(inside) != 1 else ''}"
            start = left + fonts["label"].measure(band) + s(10)
            if band != bands[-1] or start + fonts["small"].measure(count) < legend - s(10):
                self.create_text(start, s(24), text=count, anchor="w", fill=c["muted"], font=fonts["small"])
            self.draw_arches(axis, inside)
            self.draw_names(axis, inside, left, right)
            left = right + gap
        self.photo = self.picture.make_photo(self)
        self.tag_lower(self.create_image(0, 0, image=self.photo, anchor="nw", tags="picture"))
        self.draw_tip()

    def get_kind(self, texts):
        """Returns the kind of an access point with these texts in the table."""
        return "risky" if texts["security"].startswith("\u26a0") else "known" if texts["state"] else "other"

    def get_y(self, signal):
        """Returns the place of a signal in percent, from the top."""
        return self.bottom - (self.bottom - self.top) * signal / 100

    def draw_legend(self, kinds):
        """Draws what the colors mean, at the top right. Returns where it starts."""
        c, s, font = self.app.colors, self.app.scale, self.app.fonts["small"]
        right = self.size[0] - s(20)
        for kind, name in KINDS.items():
            if kind in kinds:
                self.create_text(right, s(24), text=name, anchor="e", fill=c["text"], font=font)
                right -= font.measure(name) + s(8)
                self.create_line(right - s(18), s(24), right, s(24), width=s(3), fill=self.hues[kind], capstyle="round")
                right -= s(18) + s(18)
        return right + s(18)

    def draw_axes(self, axis, left, first):
        """Draws the lines for the signal. They are quiet, as the arches are what counts. Only the first band has numbers."""
        c, s, font = self.app.colors, self.app.scale, self.app.fonts["small"]
        for signal in (0, 25, 50, 75, 100):
            y = self.get_y(signal)
            for low, high, start in axis.parts:
                self.picture.fill(round(y), round(start), round(start + (high - low) * axis.unit), c["line" if signal else "track"])
            if first:
                self.create_text(left - s(8), y, text=f"{signal}%", anchor="e", fill=c["muted"], font=font)
        if first:
            self.create_text(left - s(8), self.bottom + s(16), text="Channel", anchor="e", fill=c["muted"], font=font)

    def draw_channels(self, axis, band, channels):
        """Writes the numbers of the channels, or only every second or third when they would touch."""
        s, font = self.app.scale, self.app.fonts["small"]
        room = (channels[1] - channels[0]) * 5 * axis.unit
        step = max(1, math.ceil((font.measure(str(channels[-1])) + s(4)) / room))
        for channel in channels[::step]:
            frequency = CHANNEL_0[band] + 5 * channel
            if frequency < axis.parts[-1][1]:
                self.create_text(axis.get_x(frequency), self.bottom + s(16), text=channel, fill=self.app.colors["muted"], font=font)

    def draw_arches(self, axis, rows):
        """Draws the arches: the strongest at the back, then the risky ones, the known ones, and the chosen one in front."""
        c, s, chosen = self.app.colors, self.app.scale, self.tab.get_chosen()
        kinds = list(KINDS)
        rows = sorted(rows, key=lambda row: (row[0] == chosen, kinds.index(row[1]), -row[0].signal))
        # All fills come before all lines, so that none hides a line.
        for point, kind in rows:
            left, right = map(axis.get_x, point.span)
            # Made-up ones can have neither a width nor a signal.
            arch = Arch(left, max(right, left + 1), min(self.get_y(point.signal), self.bottom - 1), self.bottom)
            self.arches[point.mac] = arch
            share = 0.28 if point == chosen else {"other": 0.07, "risky": 0.12, "known": 0.20}[kind]
            color = mix(c["card"], self.hues[kind], share)
            for row in range(math.ceil(arch.top), arch.bottom):
                self.picture.fill(row, *map(round, arch.get_sides(row + 0.5)), color)
        for point, kind in rows:
            quiet = kind == "other" and point != chosen
            line = self.arches[point.mac].find_line(s(3) if point == chosen else 1.3 * self.app.unit if quiet else s(2))
            self.picture.blend(line, mix(c["card"], self.hues[kind], 0.75) if quiet else self.hues[kind])

    def draw_names(self, axis, rows, left, right):
        """Writes the names that have room: that of the chosen one first, then the known, the risky and the strongest ones."""
        c, s, fonts, chosen = self.app.colors, self.app.scale, self.app.fonts, self.tab.get_chosen()
        order = {"known": 0, "risky": 1, "other": 2}
        for point, kind in sorted(rows, key=lambda row: (row[0] != chosen, order[row[1]], -row[0].signal)):
            font = fonts["label" if kind == "known" or point == chosen else "small"]
            name, sign = point.name or "(hidden)", "\u26a0 " if kind == "risky" else ""
            while font.measure(sign + name) > s(170):
                name = name[:-2].rstrip() + "\u2026"
            width, height = font.measure(sign + name), font.metrics("linespace")
            y = self.get_y(point.signal) - s(3) - height / 2
            x0, x1 = map(axis.get_x, point.span)
            for share in (0.5, 0.35, 0.65):
                x = min(max(x0 + (x1 - x0) * share, left + width / 2), right - width / 2)
                box = (x - width / 2, y - height / 2, x + width / 2, y + height / 2)
                if all(box[2] + s(10) < other[0] or box[0] > other[2] + s(10) or box[3] + s(4) < other[1] or box[1] > other[3] + s(4)
                       for other in self.names.values()):
                    break
            else:
                continue
            self.names[point.mac] = box
            start = x - width / 2
            # A rim in the color of the background keeps the text apart from the lines behind it.
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)):
                self.create_text(start + dx, y + dy, text=sign + name, anchor="w", fill=c["card"], font=font)
            self.create_text(start, y, text=sign, anchor="w", fill=c["bad"], font=font)
            color = c["muted"] if kind == "other" and point != chosen else c["text"]
            self.create_text(start + font.measure(sign), y, text=name, anchor="w", fill=color, font=font)

    def draw_tip(self):
        """Tells beside the mouse what is under it, and makes the line of its arch stand out."""
        c, s, fonts = self.app.colors, self.app.scale, self.app.fonts
        self.delete("tip")
        mac = self.find_mac(*self.mouse) if self.mouse else None
        self.configure(cursor="hand2" if mac else "")
        if not mac:
            return
        point = self.tab.points[mac]
        texts = self.tab.describe(point)
        kind = self.get_kind(texts)
        # Its line again, but wider, on a copy of that part of the picture. It goes below the names.
        arch, edge = self.arches[mac], s(3)
        x, y = math.floor(arch.left) - edge, math.floor(arch.top) - edge
        part = self.picture.cut(x, y, math.ceil(arch.right) + edge, arch.bottom)
        part.blend(Arch(arch.left - x, arch.right - x, arch.top - y, arch.bottom - y).find_line(edge),
                   self.hues[kind] if kind != "other" else c["text"])
        self.spot = part.make_photo(self)
        self.tag_raise(self.create_image(x, y, image=self.spot, anchor="nw", tags="tip"), "picture")
        lines = (
            (texts["name"], fonts["label"]),
            (f"{texts['signal']}, channel {get_channel(point.frequency)}, {point.span[1] - point.span[0]} MHz wide", fonts["small"]),
            (", ".join(filter(None, (texts["security"], texts["state"]))), fonts["small"]),
        )
        width = max(font.measure(text) for text, font in lines) + s(20)
        height = sum(font.metrics("linespace") for _, font in lines) + s(14)
        x, y = self.mouse[0] + s(14), min(self.mouse[1] + s(18), self.size[1] - height - s(4))
        if x + width > self.size[0] - s(4):
            x = self.mouse[0] - s(8) - width
        create_round_rect(self, x, y, x + width, y + height, s(6), fill=c["button"], outline=c["track"], tags="tip")
        y += s(7)
        for text, font in lines:
            self.create_text(x + s(10), y, text=text, anchor="nw", fill=c["text"], font=font, tags="tip")
            y += font.metrics("linespace")
