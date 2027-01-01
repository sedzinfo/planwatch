"""The icon of the app beside the clock of Windows, with its menu. It needs nothing but ctypes.

Windows sends the clicks on the icon to a window, so this makes a hidden one, in a thread of its own. What the user
chooses waits in a queue until the app takes it.
"""

import ctypes
import queue
import threading
from ctypes import wintypes

from planwatch.icon import make_bitmap

MENU = ((1, "open", "Open LAN Watch"), (2, "look", "Look for devices now"), (0, "", ""), (3, "quit", "Quit"))

WM_DESTROY, WM_CLOSE, WM_NULL, WM_USER, WM_APP = 0x2, 0x10, 0x0, 0x400, 0x8000
WM_LBUTTONUP, WM_RBUTTONUP = 0x202, 0x205
# The user clicked the message of the icon.
NIN_BALLOONUSERCLICK = WM_USER + 5
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 1, 2, 4, 0x10
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x2, 0x100
MF_SEPARATOR = 0x800
SM_CXSMICON = 49

LRESULT = ctypes.c_ssize_t
# ctypes has WINFUNCTYPE only on Windows, and the tests read this file on other systems too.
WNDPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    """The kind of the hidden window."""

    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    """What Windows wants to know about the icon."""

    _fields_ = [
        ("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON), ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD), ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON),
    ]


def load_libraries():
    """Returns user32, shell32 and kernel32 of Windows with the types of the functions that are used here."""
    user32, shell32, kernel32 = (ctypes.WinDLL(name, use_last_error=True) for name in ("user32", "shell32", "kernel32"))
    handle, number, text = wintypes.HANDLE, ctypes.c_int, wintypes.LPCWSTR
    for function, result, arguments in (
        (kernel32.GetModuleHandleW, handle, [text]),
        (shell32.Shell_NotifyIconW, wintypes.BOOL, [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]),
        (user32.RegisterClassW, wintypes.ATOM, [ctypes.POINTER(WNDCLASSW)]),
        (user32.UnregisterClassW, wintypes.BOOL, [text, handle]),
        (user32.CreateWindowExW, handle, [wintypes.DWORD, text, text, wintypes.DWORD, number, number, number, number,
                                          handle, handle, handle, wintypes.LPVOID]),
        (user32.DestroyWindow, wintypes.BOOL, [handle]),
        (user32.DefWindowProcW, LRESULT, [handle, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]),
        (user32.RegisterWindowMessageW, wintypes.UINT, [text]),
        (user32.PostMessageW, wintypes.BOOL, [handle, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]),
        (user32.PostQuitMessage, None, [number]),
        (user32.GetMessageW, number, [ctypes.POINTER(wintypes.MSG), handle, wintypes.UINT, wintypes.UINT]),
        (user32.DispatchMessageW, LRESULT, [ctypes.POINTER(wintypes.MSG)]),
        (user32.GetSystemMetrics, number, [number]),
        (user32.CreateIconFromResourceEx, handle, [ctypes.c_char_p, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD,
                                                   number, number, wintypes.UINT]),
        (user32.DestroyIcon, wintypes.BOOL, [handle]),
        (user32.CreatePopupMenu, handle, []),
        (user32.AppendMenuW, wintypes.BOOL, [handle, wintypes.UINT, wintypes.WPARAM, text]),
        (user32.SetMenuDefaultItem, wintypes.BOOL, [handle, wintypes.UINT, wintypes.UINT]),
        (user32.TrackPopupMenu, number, [handle, wintypes.UINT, number, number, number, handle, wintypes.LPVOID]),
        (user32.DestroyMenu, wintypes.BOOL, [handle]),
        (user32.GetCursorPos, wintypes.BOOL, [ctypes.POINTER(wintypes.POINT)]),
        (user32.SetForegroundWindow, wintypes.BOOL, [handle]),
    ):
        function.restype, function.argtypes = result, arguments
    return user32, shell32, kernel32


class Tray(threading.Thread):
    """The icon beside the clock. `shown` says whether it is there: where it is not, as without a taskbar, the
    window of the app must stay reachable in another way."""

    def __init__(self, tip):
        super().__init__(daemon=True, name="planwatch tray")
        self.chosen = queue.SimpleQueue()
        self.shown = False
        self.tip = tip
        self.alert = False
        self.hwnd = None
        self.ready = threading.Event()
        self.lock = threading.Lock()

    def open(self, seconds=10):
        """Puts the icon there, and returns whether that went well."""
        self.start()
        self.ready.wait(seconds)
        return self.shown

    def run(self):
        """Makes the hidden window and the icon, and passes on the messages of Windows until close()."""
        try:
            self.user32, self.shell32, self.kernel32 = load_libraries()
            instance = self.kernel32.GetModuleHandleW(None)
            size = self.user32.GetSystemMetrics(SM_CXSMICON) or 16
            self.icons = {}
            for alert in (False, True):
                data = make_bitmap(size, alert)
                self.icons[alert] = self.user32.CreateIconFromResourceEx(data, len(data), True, 0x30000, size, size, 0)
            # Explorer says this when it starts again, and then all icons are gone.
            self.restarted = self.user32.RegisterWindowMessageW("TaskbarCreated")
            # Kept here, as Windows calls it for as long as the window is there.
            self.procedure = WNDPROC(self.handle_message)
            window = WNDCLASSW(lpfnWndProc=self.procedure, hInstance=instance, lpszClassName=f"planwatch{id(self)}")
            if not self.user32.RegisterClassW(ctypes.byref(window)):
                return
            self.hwnd = self.user32.CreateWindowExW(0, window.lpszClassName, "LAN Watch", 0, 0, 0, 0, 0,
                                                    None, None, instance, None)
            if not self.hwnd:
                return
            self.shown = self.notify(NIM_ADD)
        finally:
            self.ready.set()
        message = wintypes.MSG()
        while self.user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            self.user32.DispatchMessageW(ctypes.byref(message))
        self.shown = False
        for icon in self.icons.values():
            self.user32.DestroyIcon(icon)
        self.user32.UnregisterClassW(window.lpszClassName, instance)

    def notify(self, action, title="", text=""):
        """Adds, changes or removes the icon, with a message from it when there is a text."""
        with self.lock:
            data = NOTIFYICONDATAW(
                cbSize=ctypes.sizeof(NOTIFYICONDATAW), hWnd=self.hwnd, uID=1,
                uFlags=NIF_MESSAGE | NIF_ICON | NIF_TIP | (NIF_INFO if text else 0), uCallbackMessage=WM_APP,
                hIcon=self.icons[self.alert], szTip=self.tip[:127], szInfo=text[:255], szInfoTitle=title[:63],
            )
            return bool(self.shell32.Shell_NotifyIconW(action, ctypes.byref(data)))

    def handle_message(self, hwnd, message, wparam, lparam):
        """Does what a message of Windows asks for."""
        if message == WM_APP:
            if lparam in (WM_LBUTTONUP, NIN_BALLOONUSERCLICK):
                self.chosen.put("open")
            elif lparam == WM_RBUTTONUP:
                self.show_menu()
            return 0
        if message == self.restarted:
            self.shown = self.notify(NIM_ADD)
            return 0
        if message == WM_CLOSE:
            self.notify(NIM_DELETE)
            self.user32.DestroyWindow(hwnd)
            return 0
        if message == WM_DESTROY:
            self.user32.PostQuitMessage(0)
            return 0
        return self.user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def show_menu(self):
        """Shows the menu at the mouse pointer, and keeps what the user chooses."""
        menu = self.user32.CreatePopupMenu()
        for number, _, text in MENU:
            self.user32.AppendMenuW(menu, 0 if number else MF_SEPARATOR, number, text or None)
        self.user32.SetMenuDefaultItem(menu, 1, 0)
        point = wintypes.POINT()
        self.user32.GetCursorPos(ctypes.byref(point))
        # Without this, and the empty message after it, the menu stays open when the user clicks elsewhere.
        self.user32.SetForegroundWindow(self.hwnd)
        number = self.user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD, point.x, point.y, 0, self.hwnd, None)
        self.user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        self.user32.DestroyMenu(menu)
        for other, name, _ in MENU:
            if number and number == other:
                self.chosen.put(name)

    def set_state(self, tip, alert):
        """Changes the text that shows when the mouse is over the icon, and whether the icon has its red dot."""
        if (tip, alert) != (self.tip, self.alert):
            self.tip, self.alert = tip, alert
            if self.shown:
                self.notify(NIM_MODIFY)

    def show_message(self, title, text):
        """Shows a message of Windows from the icon."""
        if self.shown:
            self.notify(NIM_MODIFY, title, text)

    def take(self):
        """Returns what the user chose since the last time."""
        taken = []
        while True:
            try:
                taken.append(self.chosen.get_nowait())
            except queue.Empty:
                return taken

    def close(self):
        """Takes the icon away."""
        if self.hwnd and self.is_alive():
            self.user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            self.join(5)
