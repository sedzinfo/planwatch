"""The graph of the Wi-Fi networks: each access point is an arch, as wide as the channels that it uses and as high as
its signal. It shows who shares a channel, and where there is room.
"""

import math
import tkinter as tk

from planwatch.helpers import create_round_rect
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


class WifiGraph(tk.Canvas):
    """The arches of the access points that the search lets through, with a name on those that have room for it.

    A click on an arch chooses its access point, as a click on a row of the table does. Pointing at it tells what it is.
    """

    def __init__(self, parent, app, tab):
        super().__init__(parent, highlightthickness=0, borderwidth=0)
        self.app, self.tab = app, tab
        self.size = (0, 0)
        # Where the mouse is, the MAC addresses by the lines and the names on the canvas, and the curves by MAC address.
        self.mouse, self.marks, self.curves = None, {}, {}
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
        s = self.app.scale
        inside = any("fill" in self.gettags(item) for item in self.find_overlapping(x, y, x, y))
        for reach in range(1, max(self.size) if inside else s(12), s(3)):
            for item in reversed(self.find_overlapping(x - reach, y - reach, x + reach, y + reach)):
                if item in self.marks:
                    return self.marks[item]
        return None

    def follow(self, event):
        """Takes in where the mouse is, or that it left."""
        self.mouse = None if event.type == tk.EventType.Leave else (event.x, event.y)
        self.draw_tip()

    def choose(self, event):
        """Chooses the access point under the mouse, and shows what is known about it. A click beside all arches chooses none."""
        self.tab.table.selection_set(self.find_mac(event.x, event.y) or ())
        self.app.show_details()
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
        self.marks, self.curves = {}, {}
        self.hues = {"known": c["known"], "risky": c["bad"], "other": c["muted"]}
        # The axes are those of all access points, so that they stay as they are while the user types a search.
        points = self.tab.points.values()
        bands = [band for band in BANDS if any(get_band(point.frequency) == band for point in points)]
        width, height = self.size
        if not bands or width < s(300) or height < s(120):
            return
        self.top, self.bottom = s(62), height - s(34)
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
                self.create_line(start, y, start + (high - low) * axis.unit, y, fill=c["line"] if signal else c["track"])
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
        for point, _ in rows:
            x0, x1 = map(axis.get_x, point.span)
            steps = max(24, int((x1 - x0) / 3))
            self.curves[point.mac] = [(x0 + (x1 - x0) * step / steps, self.get_y(point.signal * (1 - abs(2 * step / steps - 1) ** 4)))
                                      for step in range(steps + 1)]
        # All fills come before all lines, so that none hides a line.
        for point, kind in rows:
            share = 0.28 if point == chosen else {"other": 0.07, "risky": 0.12, "known": 0.20}[kind]
            self.create_polygon(self.curves[point.mac], fill=mix(c["card"], self.hues[kind], share), outline="", tags="fill")
        for point, kind in rows:
            quiet = kind == "other" and point != chosen
            line = self.draw_curve(point.mac, mix(c["card"], self.hues[kind], 0.75) if quiet else self.hues[kind],
                                   s(3) if point == chosen else max(1, s(1)) if quiet else s(2))
            self.marks[line] = point.mac

    def draw_curve(self, mac, color, width, **options):
        """Draws the line of an arch, and returns it."""
        # A wider and paler line below it softens its steps.
        self.create_line(self.curves[mac], fill=mix(self.app.colors["card"], color, 0.4), width=width + 1.6, joinstyle="round", **options)
        return self.create_line(self.curves[mac], fill=color, width=width, joinstyle="round", **options)

    def draw_names(self, axis, rows, left, right):
        """Writes the names that have room: that of the chosen one first, then the known, the risky and the strongest ones."""
        c, s, fonts, chosen = self.app.colors, self.app.scale, self.app.fonts, self.tab.get_chosen()
        order, taken = {"known": 0, "risky": 1, "other": 2}, []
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
                box = (x - width / 2 - s(5), y - height / 2 - s(2), x + width / 2 + s(5), y + height / 2 + s(2))
                if all(box[2] < other[0] or box[0] > other[2] or box[3] < other[1] or box[1] > other[3] for other in taken):
                    break
            else:
                continue
            taken.append(box)
            start = x - width / 2
            # A rim in the color of the background keeps the text apart from the lines behind it.
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)):
                self.create_text(start + dx, y + dy, text=sign + name, anchor="w", fill=c["card"], font=font)
            self.create_text(start, y, text=sign, anchor="w", fill=c["bad"], font=font)
            color = c["muted"] if kind == "other" and point != chosen else c["text"]
            self.marks[self.create_text(start + font.measure(sign), y, text=name, anchor="w", fill=color, font=font)] = point.mac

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
        self.draw_curve(mac, self.hues[kind] if kind != "other" else c["text"], s(3), tags="tip")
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
