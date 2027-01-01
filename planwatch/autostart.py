"""Starts the app after every login, without its window, or stops doing so. This comes from lan_watch.py."""

import subprocess
import sys
from pathlib import Path

from planwatch.helpers import WINDOWS

# Where Windows and the desktops of Linux look for what starts after a login.
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "planwatch"
DESKTOP_FILE = Path.home() / ".config" / "autostart" / "planwatch.desktop"


def get_command():
    """Returns the command that starts the app without its window: the .exe, or Python with this package."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--hidden"]
    python = Path(sys.executable)
    # The Python without a console window.
    if WINDOWS and python.with_name("pythonw.exe").exists():
        python = python.with_name("pythonw.exe")
    return [str(python), str(Path(__file__).resolve().with_name("__main__.py")), "--hidden"]


def read_autostart():
    """Returns the command that starts after a login now, or an empty text."""
    if not WINDOWS:
        return DESKTOP_FILE.read_text(encoding="utf-8") if DESKTOP_FILE.exists() else ""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return str(winreg.QueryValueEx(key, NAME)[0])
    except OSError:
        return ""


def write_autostart(on):
    """Makes the app start after every login, or not any more."""
    if WINDOWS:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if on:
                winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(get_command()))
            else:
                try:
                    winreg.DeleteValue(key, NAME)
                except FileNotFoundError:
                    pass
    elif on:
        DESKTOP_FILE.parent.mkdir(parents=True, exist_ok=True)
        words = " ".join(f'"{word}"' for word in get_command())
        DESKTOP_FILE.write_text(f"[Desktop Entry]\nType=Application\nName=LAN Watch\nExec={words}\n"
                                "Comment=Warns when a new device joins the network\n", encoding="utf-8")
    else:
        DESKTOP_FILE.unlink(missing_ok=True)


def refresh_autostart():
    """Writes the command again when the app starts after a login, as the .exe can be in another folder now."""
    if read_autostart():
        write_autostart(True)
