"""Small, non-interactive feedback positioned near an action."""

import gi

from gi.repository import Gdk, GLib, Gtk


def widget_anchor(widget):
    handle = widget.get_window()
    if handle is None:
        return None
    toplevel = widget.get_toplevel()
    origin = toplevel.get_window()
    coords = widget.translate_coordinates(toplevel, 0, widget.get_allocated_height())
    if origin is None or coords is None:
        return None
    _, x, y = origin.get_origin()
    return x + coords[0], y + coords[1]


def show(message, anchor=None, app=None):
    display = Gdk.Display.get_default()
    if display is None:
        return
    if anchor is None:
        pointer = display.get_default_seat().get_pointer()
        if pointer is None:
            return
        _, x, y = pointer.get_position()
    else:
        x, y = anchor

    popup = Gtk.Window(type=Gtk.WindowType.POPUP, accept_focus=False, focus_on_map=False)
    label = Gtk.Label(label=message)
    label.get_style_context().add_class("mintpower-local-toast")
    css = Gtk.CssProvider()
    css.load_from_data(b".mintpower-local-toast { background-color: #233033; color: #ffffff;"
                       b" border-radius: 5px; padding: 4px 7px; font-size: 11px; }")
    label.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    popup.add(label)
    label.show()
    size = label.get_preferred_size()[1]
    monitor = display.get_monitor_at_point(x, y)
    area = monitor.get_workarea()
    left = max(area.x, min(x + 7, area.x + area.width - size.width - 5))
    below = y + 8
    top = below if below + size.height < area.y + area.height else max(area.y, y - size.height - 7)
    popup.move(left, top)
    if app is not None:
        app.hold()
        popup.connect("destroy", lambda *_: app.release())
    popup.show()
    handle = popup.get_window()
    handle.set_pass_through(True)
    # Override-redirect X11 windows also need an empty native input region.
    try:
        gi.require_foreign("cairo")
        import cairo
        handle.input_shape_combine_region(cairo.Region(), 0, 0)
    except (ImportError, TypeError):
        pass
    GLib.timeout_add(850, lambda: (popup.destroy(), GLib.SOURCE_REMOVE)[1])
