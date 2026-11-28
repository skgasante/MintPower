"""Bounded history of files the user chose to save."""

import json
import os
from pathlib import Path

from gi.repository import Gio, GLib, Gtk

from .config import write_json
from .tools import button, text


def history_path(category):
    base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    return base / "mintpower" / f"{category}.json"


def read_paths(category):
    try:
        with history_path(category).open(encoding="utf-8") as handle:
            values = json.loads(handle.read(262145))
        if not isinstance(values, list) or not all(isinstance(path, str) for path in values):
            return []
        return [path for path in values[:25] if Path(path).is_absolute() and Path(path).is_file()]
    except (OSError, ValueError):
        return []


def remember(category, path):
    values = [item for item in read_paths(category) if item != str(path)]
    write_json([str(path), *values[:24]], history_path(category))


def shelf(box, category):
    picker = Gtk.ComboBoxText()
    status = text("")

    def refresh():
        picker.remove_all()
        for path in read_paths(category):
            picker.append(path, Path(path).name)
        picker.set_active(0)
        controls.set_visible(bool(picker.get_active_id()))

    def open_file(_):
        try:
            path = Path(picker.get_active_id())
            if path.suffix.lower() not in (".png", ".mkv", ".m4a", ".txt", ".md") or path.stat().st_mode & 0o111:
                raise ValueError("The saved path is outside the image and recording history policy.")
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
        except (GLib.Error, OSError, TypeError, ValueError) as error:
            status.set_text(str(error))

    def clear(_):
        try:
            history_path(category).unlink(missing_ok=True)
            refresh()
            status.set_text("History cleared. Saved files are still on disk.")
        except OSError as error:
            status.set_text(str(error))

    controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
    controls.set_no_show_all(True)
    controls.add(text("Recently saved files"))
    controls.add(picker)
    actions = Gtk.Box(spacing=8)
    actions.add(button("_Open saved file", open_file))
    actions.add(button("C_lear history", clear))
    controls.add(actions)
    for child in controls.get_children():
        child.show_all()
    box.add(controls)
    box.add(status)
    refresh()
    return refresh
