"""Remember the previous window and paste the finished dictation into it."""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import os
import shutil
import subprocess
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)

_TERMINAL_CLASSES = {
    "gnome-terminal",
    "gnome-terminal-server",
    "kgx",
    "ptyxis",
    "xterm",
    "uxterm",
    "terminator",
    "kitty",
    "alacritty",
    "wezterm",
    "tilix",
    "xfce4-terminal",
    "mate-terminal",
    "konsole",
    "lxterminal",
}


@dataclass
class PasteTarget:
    xid: int
    wm_class: str = ""
    terminal: bool = False


def capture_paste_target() -> PasteTarget | None:
    """Return the window that is active right now, if Voice can paste back into it."""
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" and not os.environ.get("DISPLAY"):
        return None
    xid = active_window_xid()
    if not xid:
        return None
    if _is_voice_window(xid):
        return None
    wm_class = window_wm_class(xid)
    if "gnome-shell" in wm_class:
        return None
    return PasteTarget(xid=xid, wm_class=wm_class, terminal=_is_terminal(wm_class))


def paste_into_target(target: PasteTarget | None) -> bool:
    if target is None or not target.xid:
        return False
    if not window_exists(target.xid):
        log.info("paste target window is gone")
        return False
    try:
        activate_window(target.xid)
        if not _wait_until_active(target.xid, timeout=1.0):
            log.info("could not switch back to window 0x%x", target.xid)
        time.sleep(0.08)
        _send_paste(terminal=target.terminal)
        time.sleep(0.05)
        return True
    except Exception:
        log.exception("could not paste into the previous window")
        return False


def active_window_xid() -> int:
    dpy, x11 = _display()
    if not dpy:
        return 0
    root = x11.XDefaultRootWindow(dpy)
    value = _window_property(dpy, x11, root, b"_NET_ACTIVE_WINDOW")
    x11.XCloseDisplay(dpy)
    return int(value or 0)


def window_exists(xid: int) -> bool:
    dpy, x11 = _display()
    if not dpy:
        return False
    attrs = ctypes.create_string_buffer(256)
    ok = x11.XGetWindowAttributes(dpy, xid, attrs)
    x11.XCloseDisplay(dpy)
    return bool(ok)


def activate_window(xid: int) -> None:
    wmctrl = shutil.which("wmctrl")
    if wmctrl:
        subprocess.run([wmctrl, "-ia", hex(xid)], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    dpy, x11 = _display()
    if not dpy:
        raise RuntimeError("No X display")
    root = x11.XDefaultRootWindow(dpy)
    atom = x11.XInternAtom(dpy, b"_NET_ACTIVE_WINDOW", False)
    event = _client_message(x11, xid, atom, 1, 0, 0, 0, 0)
    mask = 0x180000  # SubstructureRedirectMask | SubstructureNotifyMask
    x11.XSendEvent(dpy, root, False, mask, ctypes.byref(event))
    x11.XRaiseWindow(dpy, xid)
    x11.XSetInputFocus(dpy, xid, 1, 0)
    x11.XFlush(dpy)
    x11.XCloseDisplay(dpy)


def window_wm_class(xid: int) -> str:
    dpy, x11 = _display()
    if not dpy:
        return ""
    raw = _window_property_bytes(dpy, x11, xid, b"WM_CLASS")
    x11.XCloseDisplay(dpy)
    if not raw:
        return ""
    parts = [part.decode("utf-8", "replace") for part in raw.split(b"\x00") if part]
    return " ".join(parts).lower()


def _is_voice_window(xid: int) -> bool:
    return _window_pid(xid) == os.getpid() or _window_title(xid) == "MarvinOS Voice"


def _window_title(xid: int) -> str:
    dpy, x11 = _display()
    if not dpy:
        return ""
    raw = _window_property_bytes(dpy, x11, xid, b"_NET_WM_NAME") or _window_property_bytes(
        dpy, x11, xid, b"WM_NAME"
    )
    x11.XCloseDisplay(dpy)
    return raw.decode("utf-8", "replace") if raw else ""


def _window_pid(xid: int) -> int:
    dpy, x11 = _display()
    if not dpy:
        return 0
    value = _window_property(dpy, x11, xid, b"_NET_WM_PID")
    x11.XCloseDisplay(dpy)
    return int(value or 0)


def _is_terminal(wm_class: str) -> bool:
    tokens = set((wm_class or "").replace(".", " ").split())
    return bool(tokens & _TERMINAL_CLASSES) or "terminal" in (wm_class or "")


def _wait_until_active(xid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if active_window_xid() == xid:
            return True
        time.sleep(0.04)
    return active_window_xid() == xid


def _send_paste(*, terminal: bool) -> None:
    dpy, x11 = _display()
    if not dpy:
        raise RuntimeError("No X display")
    xtst = ctypes.cdll.LoadLibrary(ctypes.util.find_library("Xtst"))
    x11.XStringToKeysym.restype = ctypes.c_ulong
    x11.XKeysymToKeycode.restype = ctypes.c_uint

    def keycode(name: str) -> int:
        keysym = x11.XStringToKeysym(name.encode())
        return int(x11.XKeysymToKeycode(dpy, keysym))

    def fake(name: str, press: bool) -> None:
        xtst.XTestFakeKeyEvent(dpy, keycode(name), press, 0)

    fake("Control_L", True)
    if terminal:
        fake("Shift_L", True)
    fake("v", True)
    fake("v", False)
    if terminal:
        fake("Shift_L", False)
    fake("Control_L", False)
    x11.XFlush(dpy)
    x11.XCloseDisplay(dpy)


def _display():
    x11 = ctypes.cdll.LoadLibrary(ctypes.util.find_library("X11"))
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XInternAtom.restype = ctypes.c_ulong
    display = os.environ.get("DISPLAY", ":0").encode()
    dpy = x11.XOpenDisplay(display)
    return dpy, x11


def _window_property(dpy, x11, xid: int, name: bytes) -> int:
    raw_ptr, nitems, fmt = _get_property(dpy, x11, xid, name)
    if not raw_ptr or nitems < 1:
        return 0
    if fmt == 32:
        value = ctypes.cast(raw_ptr, ctypes.POINTER(ctypes.c_ulong))[0]
    else:
        value = ctypes.cast(raw_ptr, ctypes.POINTER(ctypes.c_ulong))[0]
    x11.XFree(raw_ptr)
    return int(value)


def _window_property_bytes(dpy, x11, xid: int, name: bytes) -> bytes:
    raw_ptr, nitems, fmt = _get_property(dpy, x11, xid, name)
    if not raw_ptr or nitems < 1:
        return b""
    length = nitems if fmt == 8 else nitems * (fmt // 8)
    data = ctypes.string_at(raw_ptr, length)
    x11.XFree(raw_ptr)
    return data


def _get_property(dpy, x11, xid: int, name: bytes):
    x11.XInternAtom.restype = ctypes.c_ulong
    atom = x11.XInternAtom(dpy, name, False)
    actual_type = ctypes.c_ulong()
    actual_format = ctypes.c_int()
    nitems = ctypes.c_ulong()
    bytes_after = ctypes.c_ulong()
    prop = ctypes.c_void_p()
    x11.XGetWindowProperty(
        dpy,
        xid,
        atom,
        0,
        1024,
        False,
        0,
        ctypes.byref(actual_type),
        ctypes.byref(actual_format),
        ctypes.byref(nitems),
        ctypes.byref(bytes_after),
        ctypes.byref(prop),
    )
    return prop, int(nitems.value), int(actual_format.value)


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", ctypes.c_long * 5),
    ]


def _client_message(x11, xid: int, atom: int, *data: int) -> _XClientMessageEvent:
    event = _XClientMessageEvent()
    event.type = 33  # ClientMessage
    event.window = xid
    event.message_type = atom
    event.format = 32
    for index, value in enumerate(data[:5]):
        event.data[index] = value
    return event
