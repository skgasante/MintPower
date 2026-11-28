"""Paste only into the X11 window that opened the picker."""

import ctypes as C
from ctypes.util import find_library
from functools import lru_cache
import os

import gi
from gi.repository import Gdk, GLib


def window_xid(window):
    if os.environ.get("XDG_SESSION_TYPE") != "x11" or window is None:
        return None
    gi.require_version("GdkX11", "3.0")
    from gi.repository import GdkX11
    handle = window.get_window()
    return GdkX11.X11Window.get_xid(handle) if isinstance(handle, GdkX11.X11Window) else None


def active_window():
    if os.environ.get("XDG_SESSION_TYPE") != "x11":
        return None
    try:
        gi.require_version("GdkX11", "3.0")
        from gi.repository import GdkX11
        window = Gdk.Screen.get_default().get_active_window()
        return GdkX11.X11Window.get_xid(window) if isinstance(window, GdkX11.X11Window) else None
    except (AttributeError, ValueError):
        return None


class ClassHint(C.Structure):
    _fields_ = [("name", C.c_void_p), ("klass", C.c_void_p)]


@lru_cache(maxsize=1)
def api():
    libx11 = find_library("X11")
    libxtst = find_library("Xtst")
    if not libx11 or not libxtst:
        raise OSError("X11 paste libraries are unavailable")
    x11, xtst = C.CDLL(libx11), C.CDLL(libxtst)

    def bind(library, name, args, result):
        function = getattr(library, name)
        function.argtypes = args
        function.restype = result

    bind(x11, "XOpenDisplay", (C.c_char_p,), C.c_void_p)
    bind(x11, "XCloseDisplay", (C.c_void_p,), C.c_int)
    bind(x11, "XSync", (C.c_void_p, C.c_int), C.c_int)
    bind(x11, "XInternAtom", (C.c_void_p, C.c_char_p, C.c_int), C.c_ulong)
    bind(x11, "XGetSelectionOwner", (C.c_void_p, C.c_ulong), C.c_ulong)
    bind(x11, "XGetClassHint", (C.c_void_p, C.c_ulong, C.POINTER(ClassHint)), C.c_int)
    bind(x11, "XQueryKeymap", (C.c_void_p, C.POINTER(C.c_char)), C.c_int)
    bind(x11, "XKeysymToKeycode", (C.c_void_p, C.c_ulong), C.c_ubyte)
    bind(x11, "XStringToKeysym", (C.c_char_p,), C.c_ulong)
    bind(x11, "XFree", (C.c_void_p,), C.c_int)
    bind(xtst, "XTestFakeKeyEvent", (C.c_void_p, C.c_uint, C.c_int, C.c_ulong), C.c_int)
    return x11, xtst


def selection_owner():
    try:
        x11, _ = api()
    except OSError:
        return 0
    display = x11.XOpenDisplay(None)
    if not display:
        return 0
    try:
        atom = x11.XInternAtom(display, b"CLIPBOARD", 0)
        return x11.XGetSelectionOwner(display, atom)
    finally:
        x11.XCloseDisplay(display)


def terminal_class(names):
    terminals = {"tilix", "com.gexperts.tilix", "gnome-terminal", "gnome-terminal-server",
                 "org.gnome.terminal", "xfce4-terminal", "mate-terminal", "terminator",
                 "konsole", "org.kde.konsole", "kitty", "alacritty"}
    return any(value.casefold() in terminals for value in names)


def class_names(x11, display, target):
    hint = ClassHint()
    names = []
    if x11.XGetClassHint(display, target, C.byref(hint)):
        for value in (hint.name, hint.klass):
            if value:
                names.append(C.string_at(value).decode(errors="replace"))
                x11.XFree(value)
    return names


def is_terminal(target):
    if not target:
        return False
    try:
        x11, _ = api()
    except OSError:
        return False
    display = x11.XOpenDisplay(None)
    if not display:
        return False
    try:
        return terminal_class(class_names(x11, display, target))
    finally:
        x11.XCloseDisplay(display)


def paste_shortcut(target, permit_terminal):
    """Return None to retry, or whether a paste key was sent."""
    try:
        x11, xtst = api()
    except OSError:
        return False
    display = x11.XOpenDisplay(None)
    if not display:
        return False

    def key(symbol):
        return x11.XKeysymToKeycode(display, x11.XStringToKeysym(symbol))

    try:
        pressed = C.create_string_buffer(32)
        if not x11.XQueryKeymap(display, pressed):
            return False
        modifiers = (b"Control_L", b"Control_R", b"Shift_L", b"Shift_R", b"Alt_L", b"Alt_R",
                     b"Super_L", b"Super_R", b"ISO_Level3_Shift")
        for symbol in modifiers:
            code = key(symbol)
            if code and pressed.raw[code // 8] & (1 << (code % 8)):
                return None

        in_terminal = terminal_class(class_names(x11, display, target))
        if in_terminal and not permit_terminal:
            return False
        symbols = (b"Control_L", b"Shift_L", b"v") if in_terminal else (b"Control_L", b"v")
        keys = [key(symbol) for symbol in symbols]
        if all(keys) and active_window() == target:
            for code in keys:
                xtst.XTestFakeKeyEvent(display, code, 1, 0)
            for code in reversed(keys):
                xtst.XTestFakeKeyEvent(display, code, 0, 0)
            x11.XSync(display, 0)
            return True
        return False
    finally:
        x11.XCloseDisplay(display)


def schedule(target, picker, owner, permit_terminal=True, finished=None):
    def finish(sent):
        if finished:
            finished(sent)
        return GLib.SOURCE_REMOVE

    if not target or target == picker or not owner:
        finish(False)
        return
    deadline = GLib.get_monotonic_time() + 700_000

    def dispatch():
        if GLib.get_monotonic_time() >= deadline:
            return finish(False)
        focused = active_window()
        if focused is None or focused == picker:
            return GLib.SOURCE_CONTINUE
        if focused != target or selection_owner() != owner:
            return finish(False)
        sent = paste_shortcut(target, permit_terminal)
        return GLib.SOURCE_CONTINUE if sent is None else finish(sent)

    GLib.timeout_add(30, dispatch)


def associate_picker(window, target):
    """Ask the WM to associate the short-lived picker with its source window."""
    if not target:
        return
    try:
        gi.require_version("GdkX11", "3.0")
        from gi.repository import GdkX11
        display = window.get_display()
        parent = GdkX11.X11Window.foreign_new_for_display(display, target)
        if parent:
            window.realize()
            window.get_window().set_transient_for(parent)
    except (AttributeError, ValueError, TypeError):
        return


def present_picker(window):
    try:
        if os.environ.get("XDG_SESSION_TYPE") == "x11":
            gi.require_version("GdkX11", "3.0")
            from gi.repository import GdkX11
            handle = window.get_window()
            if isinstance(handle, GdkX11.X11Window):
                window.present_with_time(GdkX11.x11_get_server_time(handle))
                return
    except (AttributeError, ValueError, TypeError):
        pass
    window.present()


def return_focus(window, target, picker):
    """Request focus for the original window while leaving the picker mapped."""
    if not target or not picker or target == picker:
        return False
    focused = active_window()
    if focused == target:
        return True
    if focused != picker:
        return False
    try:
        from gi.repository import GdkX11
        display = window.get_display()
        receiver = GdkX11.X11Window.foreign_new_for_display(display, target)
        handle = window.get_window()
        if receiver is None or not isinstance(handle, GdkX11.X11Window):
            return False
        timestamp = GdkX11.x11_get_server_time(handle)
        if active_window() != picker:
            return False
        receiver.focus(timestamp)
        display.flush()
        return True
    except (AttributeError, ValueError, TypeError):
        return False
