"""Temporary X11 utilities. Overlays never send input to other applications."""

import math
import os

from gi.repository import Gdk, GLib, Gtk

from .controls import icon_button
from .tools import copy, text
import gi


def x11(box):
    try:
        gi.require_foreign("cairo")
    except ImportError:
        box.add(text("The PyGObject Cairo bridge is required for overlays."))
        return False
    if os.environ.get("XDG_SESSION_TYPE") == "x11":
        return True
    box.add(text("This overlay needs X11 screen coordinates."))
    return False


def mouse(app, window, box):
    if not x11(box):
        return

    def locate(control):
        control.set_sensitive(False)
        display = Gdk.Display.get_default()
        _, x, y = display.get_default_seat().get_pointer().get_position()
        overlay = Gtk.Window(type=Gtk.WindowType.POPUP, decorated=False, accept_focus=False)
        overlay.set_app_paintable(True)
        overlay.set_visual(overlay.get_screen().get_rgba_visual())
        overlay.set_keep_above(True)
        overlay.set_default_size(124, 124)
        overlay.move(x - 62, y - 62)
        frame = [0]

        def paint(_, context):
            import cairo
            context.set_operator(cairo.OPERATOR_SOURCE)
            context.set_source_rgba(0, 0, 0, 0)
            context.paint()
            context.set_operator(cairo.OPERATOR_OVER)
            phase = frame[0] / 28
            for radius, colour, width in ((31 + phase * 24, (0, 0, 0), 7), (31 + phase * 24, (0.4, 1, 0.72), 4)):
                context.set_source_rgba(*colour, 1 - 0.7 * phase)
                context.set_line_width(width)
                context.arc(62, 62, radius, 0, 2 * math.pi)
                context.stroke()
            return False

        def advance():
            frame[0] += 1
            if frame[0] >= 28 or window.get_application() is None:
                overlay.destroy()
                return GLib.SOURCE_REMOVE
            overlay.queue_draw()
            return GLib.SOURCE_CONTINUE

        overlay.connect("draw", paint)
        overlay.connect("destroy", lambda *_: control.set_sensitive(True))
        overlay.show_all()
        overlay.get_window().set_pass_through(True)
        GLib.timeout_add(22, advance)

    box.pack_start(icon_button("Highlight pointer", "input-mouse-symbolic", locate), False, False, 0)


def ruler(app, window, box):
    if not x11(box):
        return
    status = text("Drag between two points. Escape cancels.")

    def measure(_):
        display = Gdk.Display.get_default()
        monitor = display.get_monitor_at_window(window.get_window())
        overlay = Gtk.Window(type=Gtk.WindowType.TOPLEVEL, decorated=False)
        overlay.set_skip_taskbar_hint(True)
        overlay.set_keep_above(True)
        overlay.set_app_paintable(True)
        overlay.set_visual(overlay.get_screen().get_rgba_visual())
        overlay.fullscreen_on_monitor(overlay.get_screen(), next(
            i for i in range(display.get_n_monitors()) if display.get_monitor(i) == monitor
        ))
        overlay.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                           Gdk.EventMask.POINTER_MOTION_MASK)
        scale = monitor.get_scale_factor()
        points = [None, None]

        def paint(_, context):
            import cairo
            context.set_operator(cairo.OPERATOR_SOURCE)
            context.set_source_rgba(0, 0, 0, 0.24)
            context.paint()
            context.set_operator(cairo.OPERATOR_OVER)
            if points[0] and points[1]:
                (x1, y1), (x2, y2) = points
                context.set_source_rgba(0.3, 1, 0.8, 0.9)
                context.set_line_width(2)
                context.rectangle(min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))
                context.stroke()
            return False

        def press(_, event):
            if event.button == 1:
                points[0] = points[1] = (event.x, event.y)
            return True

        def motion(_, event):
            if points[0]:
                points[1] = (event.x, event.y)
                overlay.queue_draw()
            return True

        def release(_, event):
            if event.button == 1 and points[0]:
                x, y = points[0]
                width = round(abs(event.x - x) * scale)
                height = round(abs(event.y - y) * scale)
                distance = math.hypot(width, height)
                copy(f"{width} × {height} px · {distance:.1f} px diagonal", status)
                overlay.destroy()
            return True

        overlay.connect("draw", paint)
        overlay.connect("button-press-event", press)
        overlay.connect("motion-notify-event", motion)
        overlay.connect("button-release-event", release)
        overlay.connect("key-press-event", lambda _, event: overlay.destroy() if event.keyval == Gdk.KEY_Escape else False)
        close_handler = window.connect("destroy", lambda *_: overlay.destroy())

        def dismissed(*_):
            window.disconnect(close_handler)
            if window.get_application() and not window.in_destruction():
                window.present()

        overlay.connect("destroy", dismissed)
        window.hide()
        overlay.show_all()
        overlay.present()
        overlay.get_window().set_cursor(Gdk.Cursor.new_from_name(display, "crosshair"))

    box.add(icon_button("Measure on screen", "zoom-fit-best-symbolic", measure))
    box.add(status)


def presenter(app, window, box):
    if not x11(box):
        return
    mode = Gtk.ComboBoxText()
    for name in ("Draw", "Laser", "Spotlight"):
        mode.append_text(name)
    mode.set_active(0)

    def activate(_):
        display = Gdk.Display.get_default()
        monitor = display.get_monitor_at_window(window.get_window())
        overlay = Gtk.Window(type=Gtk.WindowType.TOPLEVEL, decorated=False)
        overlay.set_skip_taskbar_hint(True)
        overlay.set_keep_above(True)
        overlay.set_app_paintable(True)
        overlay.set_visual(overlay.get_screen().get_rgba_visual())
        number = next(i for i in range(display.get_n_monitors()) if display.get_monitor(i) == monitor)
        overlay.fullscreen_on_monitor(overlay.get_screen(), number)
        overlay.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                           Gdk.EventMask.POINTER_MOTION_MASK)
        selected = mode.get_active()
        strokes = []
        drawing = False
        pointer = None

        def paint(_, context):
            import cairo
            context.set_operator(cairo.OPERATOR_SOURCE)
            context.set_source_rgba(0, 0, 0, 0.58 if selected == 2 else 0)
            context.paint()
            if selected == 2 and pointer:
                context.set_source_rgba(0, 0, 0, 0)
                context.arc(*pointer, 110, 0, 2 * math.pi)
                context.fill()
            context.set_operator(cairo.OPERATOR_OVER)
            if selected == 1 and pointer:
                context.set_source_rgba(1, 0.15, 0.1, 0.35)
                context.arc(*pointer, 18, 0, 2 * math.pi)
                context.fill()
                context.set_source_rgba(1, 0.24, 0.15, 1)
                context.arc(*pointer, 6, 0, 2 * math.pi)
                context.fill()
            context.set_line_cap(cairo.LINE_CAP_ROUND)
            context.set_line_join(cairo.LINE_JOIN_ROUND)
            context.set_line_width(4)
            context.set_source_rgba(0.22, 1, 0.73, 0.95)
            for stroke in strokes:
                context.move_to(*stroke[0])
                for point in stroke[1:]:
                    context.line_to(*point)
                context.stroke()
            return False

        def press(_, event):
            nonlocal drawing
            if event.button == 1 and selected == 0 and len(strokes) < 100:
                strokes.append([(event.x, event.y)])
                drawing = True
            return True

        def release(*_):
            nonlocal drawing
            drawing = False
            return True

        def motion(_, event):
            nonlocal pointer
            pointer = (event.x, event.y)
            if drawing and len(strokes[-1]) < 4096:
                strokes[-1].append(pointer)
            overlay.queue_draw()
            return True

        def key(_, event):
            if event.keyval == Gdk.KEY_Escape:
                overlay.destroy()
            elif event.keyval in (Gdk.KEY_c, Gdk.KEY_C):
                strokes.clear()
                release()
                overlay.queue_draw()
            return True

        overlay.connect("draw", paint)
        overlay.connect("button-press-event", press)
        overlay.connect("button-release-event", release)
        overlay.connect("motion-notify-event", motion)
        overlay.connect("key-press-event", key)
        close_handler = window.connect("destroy", lambda *_: overlay.destroy())

        def dismissed(*_):
            window.disconnect(close_handler)
            if window.get_application() and not window.in_destruction():
                window.present()

        overlay.connect("destroy", dismissed)
        window.hide()
        overlay.show_all()
        overlay.present()

    box.add(mode)
    box.add(icon_button("Start presentation overlay", "media-playback-start-symbolic", activate))
    box.add(text("Drag to draw, or move the pointer for laser and spotlight. Press C to clear drawings. Press Escape to return to the panel. The overlay captures input while active."))
