"""Observe X11 mouse presses without grabbing or consuming input."""

import ctypes as C

from gi.repository import GLib

from .paste_x11 import api


RAW_BUTTON_PRESS = 15
GENERIC_EVENT = 35
ALL_MASTER_DEVICES = 1


class EventMask(C.Structure):
    _fields_ = [("device", C.c_int), ("length", C.c_int), ("mask", C.POINTER(C.c_ubyte))]


class Cookie(C.Structure):
    _fields_ = [("type", C.c_int), ("serial", C.c_ulong), ("sent", C.c_int),
                ("display", C.c_void_p), ("extension", C.c_int), ("event_type", C.c_int),
                ("cookie", C.c_uint), ("data", C.c_void_p)]


class RawButton(C.Structure):
    _fields_ = Cookie._fields_[:6] + [("time", C.c_ulong), ("device", C.c_int),
                                    ("source", C.c_int), ("button", C.c_int)]


def watch(window, callback):
    try:
        x11, _ = api()
        xi = C.CDLL("libXi.so.6")
    except OSError:
        return False

    def bind(library, name, result, *arguments):
        function = getattr(library, name)
        function.argtypes = arguments
        function.restype = result
        return function

    display_type = C.c_void_p
    int_ref = C.POINTER(C.c_int)
    cookie_ref = C.POINTER(Cookie)
    query = bind(x11, "XQueryExtension", C.c_int, display_type, C.c_char_p, int_ref, int_ref, int_ref)
    root = bind(x11, "XDefaultRootWindow", C.c_ulong, display_type)
    connection = bind(x11, "XConnectionNumber", C.c_int, display_type)
    pending = bind(x11, "XPending", C.c_int, display_type)
    next_event = bind(x11, "XNextEvent", C.c_int, display_type, C.c_void_p)
    event_data = bind(x11, "XGetEventData", C.c_int, display_type, cookie_ref)
    free_data = bind(x11, "XFreeEventData", None, display_type, cookie_ref)
    version = bind(xi, "XIQueryVersion", C.c_int, display_type, int_ref, int_ref)
    select = bind(xi, "XISelectEvents", C.c_int, display_type, C.c_ulong, C.POINTER(EventMask), C.c_int)

    display = x11.XOpenDisplay(window.get_display().get_name().encode())
    if not display:
        return False
    extension, event, error = C.c_int(), C.c_int(), C.c_int()
    major, minor = C.c_int(2), C.c_int(1)
    if (not query(display, b"XInputExtension", C.byref(extension), C.byref(event), C.byref(error))
            or version(display, C.byref(major), C.byref(minor)) != 0):
        x11.XCloseDisplay(display)
        return False

    mask = (C.c_ubyte * 2)()
    mask[RAW_BUTTON_PRESS // 8] = 1 << (RAW_BUTTON_PRESS % 8)
    selection = EventMask(ALL_MASTER_DEVICES, len(mask), mask)
    if select(display, root(display), C.byref(selection), 1) != 0:
        x11.XCloseDisplay(display)
        return False
    x11.XSync(display, 0)

    def ready(*_):
        buffer = (C.c_long * 24)()
        while pending(display):
            next_event(display, buffer)
            cookie = Cookie.from_buffer(buffer)
            if (cookie.type != GENERIC_EVENT or cookie.extension != extension.value
                    or cookie.event_type != RAW_BUTTON_PRESS or not event_data(display, C.byref(cookie))):
                continue
            button = RawButton.from_address(cookie.data).button
            free_data(display, C.byref(cookie))
            if button not in (4, 5, 6, 7):
                _, x, y = window.get_display().get_default_seat().get_pointer().get_position()
                GLib.idle_add(callback, x, y)
        return GLib.SOURCE_CONTINUE

    source = GLib.io_add_watch(connection(display), GLib.PRIORITY_DEFAULT, GLib.IO_IN, ready)

    def cleanup(*_):
        GLib.source_remove(source)
        x11.XCloseDisplay(display)

    window.connect("destroy", cleanup)
    return True
