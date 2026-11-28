"""An independent GTK text receiver for nested-display paste regressions."""

from pathlib import Path
import sys

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, Gtk

location = Path(sys.argv[1])
window = Gtk.Window(title="MintPower Paste Fixture")
window.set_default_size(550, 160)
entry = Gtk.Entry()
entry.connect("changed", lambda widget: location.with_suffix(".text").write_text(widget.get_text()))


def receive_image(_, event):
    if event.keyval != Gdk.KEY_v or not event.state & Gdk.ModifierType.CONTROL_MASK:
        return False
    clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    if not clip.wait_is_image_available():
        return False
    image = clip.wait_for_image()
    if image is not None:
        image.savev(str(location.with_suffix(".png")), "png", [], [])
    return True


entry.connect("key-press-event", receive_image)
window.add(entry)
window.connect("destroy", Gtk.main_quit)
window.show_all()
entry.grab_focus()
window.present()
location.with_suffix(".xid").write_text(str(GdkX11.X11Window.get_xid(window.get_window())))
Gtk.main()
