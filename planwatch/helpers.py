"""Helpers that the other files share: where the app keeps its files, the texts that come from devices, times,
and the theme, the fonts and the title bar of a window.

What is about windows comes from pgpuzzles (helpers.py), and a fix there goes here too.
"""

import ctypes
import os
import sys
import time
import tkinter.font as tkfont
from pathlib import Path

TITLE = "LAN Watch"
WINDOWS = os.name == "nt"


def get_folder():
    """Returns the folder of the list of devices, the history and the makers of network cards."""
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".config") / "planwatch"


def clean_text(text, length=60):
    """Returns a text that a device sent on one line, without control characters, and not too long."""
    return " ".join("".join(letter if letter.isprintable() else " " for letter in str(text)).split())[:length]


def format_mac(mac):
    """Returns a MAC address as the app writes it, such as 3c:84:6a:5e:10:01."""
    return mac.lower().replace("-", ":")


def join_model(make, model):
    """Returns a make and a model as one text, without the make twice."""
    return model if model.lower().startswith(make.lower()) else f"{make} {model}".strip()


def join_words(words):
    """Returns words as in a sentence: a, b and c."""
    *first, last = words
    return f"{', '.join(first)} and {last}" if first else last


def format_moment(moment):
    """Returns a time as date, hour and minute."""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(moment))


def format_length(seconds):
    """Returns a length of time in its largest unit, such as "3 min" or "2 days"."""
    for size, one, many in ((86400, "day", "days"), (3600, "hour", "hours"), (60, "min", "min")):
        if seconds >= size:
            count = int(seconds // size)
            return f"{count} {one if count == 1 else many}"
    return "less than a minute"


def write_file(path, text):
    """Writes a text file as a whole: a new file takes the place of the old one, so that none is ever half written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + ".new")
    new.write_text(text, encoding="utf-8")
    # An antivirus program can hold the old file for a moment.
    for attempt in range(5):
        try:
            new.replace(path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)


def take_lock(folder):
    """Returns the lock file, held until it is closed or the app ends, or None when the app runs already."""
    folder.mkdir(parents=True, exist_ok=True)
    file = open(folder / "lock", "w", encoding="ascii")
    try:
        if WINDOWS:
            import msvcrt

            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        file.close()
        return None
    return file


def pick_font_family(root):
    """Returns the first of a few clean fonts that is installed."""
    installed = set(tkfont.families(root))
    for family in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Ubuntu", "Cantarell", "DejaVu Sans"):
        if family in installed:
            return family
    return "Helvetica"


def set_text_scaling(root, family):
    """Makes text as large as its font size in pixels says, on a Linux desktop that enlarges text too.

    There most versions of Tk turn the pixels into points with the resolution of the screen, and the font
    library turns the points back into pixels with the resolution that the desktop asks for. On a screen
    set to 125% or 200% that can be twice as high, and the text is twice too large for its window. The
    font library leaves the size alone in a font name in the old notation of X, which starts with a dash.
    So this measures the same text both ways, and gives Tk the resolution that makes the two equal.
    """
    if root.tk.call("tk", "windowingsystem") != "x11":
        return
    text = "The quick brown fox jumps over the lazy dog"
    asked = root.tk.call("font", "measure", f"-*-{family}-bold-r-normal--100-*-*-*-*-*-*-*", text)
    drawn = root.tk.call("font", "measure", (family, -100, "bold"), text)
    root.tk.call("tk", "scaling", root.tk.call("tk", "scaling") * drawn / asked)


def get_system_theme():
    """Returns "light" or "dark", as Windows is set for apps, and "dark" elsewhere."""
    if WINDOWS:
        try:
            import winreg

            path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                light, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if light else "dark"
        except OSError:
            pass
    return "dark"


def enable_dpi_awareness():
    """Asks Windows to draw the window at the screen's own resolution, so text is sharp."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass


def set_title_bar(window, dark):
    """Makes the title bar dark or light on Windows 10 and 11."""
    if sys.platform != "win32":
        return
    try:
        window.update_idletasks()
        hwnd = int(window.wm_frame(), 16)
        value = ctypes.c_int(1 if dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE is 20, and was 19 before Windows 10 20H1.
        for attribute in (20, 19):
            result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            )
            if result == 0:
                break
    except (AttributeError, OSError, ValueError):
        pass


def get_work_area(root):
    """Returns the left, top, right and bottom of the screen without the taskbar of Windows."""
    if sys.platform == "win32":
        try:
            box = (ctypes.c_long * 4)()
            # SPI_GETWORKAREA
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, box, 0):
                return tuple(box)
        except (AttributeError, OSError):
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 48


def create_round_rect(canvas, x0, y0, x1, y1, radius, **options):
    """Draws a rectangle with rounded corners on a canvas and returns its id."""
    r = radius
    points = [
        x0 + r, y0, x0 + r, y0, x1 - r, y0, x1 - r, y0, x1, y0,
        x1, y0 + r, x1, y0 + r, x1, y1 - r, x1, y1 - r, x1, y1,
        x1 - r, y1, x1 - r, y1, x0 + r, y1, x0 + r, y1, x0, y1,
        x0, y1 - r, x0, y1 - r, x0, y0 + r, x0, y0 + r, x0, y0,
    ]
    return canvas.create_polygon(points, smooth=True, **options)
