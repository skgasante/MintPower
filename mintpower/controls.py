"""Compact GTK actions with accessible names and hover labels."""

from gi.repository import Gtk


def icon_button(label, icon, callback, toggle=False, labelled=False):
    control = Gtk.ToggleButton() if toggle else Gtk.Button()
    picture = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
    if labelled:
        content = Gtk.Box(spacing=6)
        content.add(picture)
        content.add(Gtk.Label(label=label))
    else:
        content = picture
        control.get_style_context().add_class("icon-tool")
    control.add(content)
    control.get_accessible().set_name(label)
    control.set_tooltip_text(label)
    if callback is not None:
        control.connect("clicked", callback)
    return control


def menu_button(label, icon, child):
    control = Gtk.MenuButton()
    control.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
    control.get_accessible().set_name(label)
    control.set_tooltip_text(label)
    control.get_style_context().add_class("icon-tool")
    popover = Gtk.Popover.new(control)
    popover.add(child)
    child.show_all()
    control.set_popover(popover)
    return control
