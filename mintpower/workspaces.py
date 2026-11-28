"""User-created workspaces with typed launch targets."""

import json
from pathlib import Path
from urllib.parse import urlsplit

from gi.repository import Gdk, Gio, GLib, Gtk

from .config import config_path, write_json
from .tools import button, text


def workspaces(app, window, box):
    location = config_path().with_name("workspaces.json")
    options = Gtk.ComboBoxText()
    name = Gtk.Entry(placeholder_text="Workspace name")
    targets = Gtk.TextView(wrap_mode=Gtk.WrapMode.CHAR)
    scroll = Gtk.ScrolledWindow(min_content_height=130)
    scroll.add(targets)
    status = text("Add app IDs (app:), absolute file paths, or http/https URLs, one per line.")
    catalog = {entry.get_id(): entry for entry in Gio.AppInfo.get_all() if entry.get_id() and entry.should_show()}
    picker = Gtk.ComboBoxText()
    for key, entry in sorted(catalog.items(), key=lambda item: item[1].get_display_name().casefold()):
        picker.append(key, entry.get_display_name())
    picker.set_active(0)
    buffer = targets.get_buffer()
    stored = {}

    def select(*_):
        selected = options.get_active_id()
        name.set_text(selected or "")
        buffer.set_text("\n".join(stored.get(selected, [])))

    def refresh(selected=None):
        options.remove_all()
        options.append("", "New workspace")
        for label in sorted(stored, key=str.casefold):
            options.append(label, label)
        options.set_active_id(selected or "")
        select()

    try:
        with location.open(encoding="utf-8") as handle:
            value = json.loads(handle.read(262145))
        if not isinstance(value, dict) or any(not isinstance(entries, list) or
                not all(isinstance(entry, str) for entry in entries) for entries in value.values()):
            raise ValueError("Invalid workspace data.")
        stored.update(value)
    except FileNotFoundError:
        pass
    except (ValueError, OSError) as error:
        box.add(text(str(error)))
        return

    def guard(callback):
        def invoke(*args):
            try:
                callback(*args)
            except (GLib.Error, ValueError, OSError) as error:
                status.set_text(str(error))
        return invoke

    def write(new, selection):
        write_json(new, location)
        stored.clear()
        stored.update(new)
        refresh(selection)

    def save(_):
        label = name.get_text().strip()
        if not 1 <= len(label) <= 80:
            raise ValueError("Enter a workspace name between 1 and 80 characters.")
        entries = [line.strip() for line in buffer.get_text(*buffer.get_bounds(), True).splitlines() if line.strip()]
        if len(entries) > 32 or any(len(entry) > 2048 for entry in entries):
            raise ValueError("A workspace can hold up to 32 entries of 2048 characters.")
        for entry in entries:
            resolve(entry)
        previous = options.get_active_id()
        if label in stored and label != previous:
            raise ValueError("That name already exists.")
        new = stored.copy()
        new.pop(previous, None)
        new[label] = entries
        write(new, label)
        status.set_text("Workspace saved.")

    def resolve(entry):
        if entry.startswith("app:"):
            application = catalog.get(entry.removeprefix("app:"))
            if application is None:
                raise ValueError(f"Application is missing: {entry}")
            return application, None
        if entry.startswith("/") and Path(entry).exists():
            path = Path(entry)
            if path.is_file():
                kind, _ = Gio.content_type_guess(entry, None)
                if path.stat().st_mode & 0o111 or Gio.content_type_can_be_executable(kind):
                    # Opening text via a known editor is a separate action.
                    raise ValueError(f"Executable or script file is outside the workspace launch policy: {entry}")
            return None, path.as_uri()
        url = urlsplit(entry)
        if url.scheme in ("http", "https") and url.hostname and not url.username and not url.password:
            return None, entry
        raise ValueError(f"Unknown or missing target: {entry}")

    def launch(_):
        selected = options.get_active_id()
        if not selected:
            raise ValueError("Save and select a workspace before launching.")
        actions = [resolve(entry) for entry in stored[selected]]
        context = Gdk.Display.get_default().get_app_launch_context()
        for application, uri in actions:
            if application:
                application.launch([], context)
            else:
                Gio.AppInfo.launch_default_for_uri(uri, context)
        status.set_text(f"Opened {len(actions)} targets.")

    def duplicate(_):
        selected = options.get_active_id()
        if not selected:
            raise ValueError("Select a saved workspace.")
        options.set_active_id("")
        name.set_text((selected[:71] + " copy"))
        buffer.set_text("\n".join(stored[selected]))
        status.set_text("Review the name, then save the copy.")

    def delete(_):
        selected = options.get_active_id()
        if not selected:
            return
        dialog = Gtk.MessageDialog(transient_for=window, modal=True, message_type=Gtk.MessageType.QUESTION,
                                   buttons=Gtk.ButtonsType.OK_CANCEL, text=f"Delete workspace “{selected}”?")
        try:
            if dialog.run() == Gtk.ResponseType.OK:
                write({key: value for key, value in stored.items() if key != selected}, None)
                status.set_text("Workspace removed.")
        finally:
            dialog.destroy()

    options.connect("changed", select)
    box.add(options)
    box.add(name)
    box.add(picker)
    box.add(button("_Add selected app", lambda _: buffer.insert_at_cursor(f"app:{picker.get_active_id()}\n")
                   if picker.get_active_id() else None))
    box.add(scroll)
    controls = Gtk.Box(spacing=6)
    for label, callback in (("_Save", save), ("_Launch saved", launch), ("_Duplicate", duplicate), ("_Delete", delete)):
        controls.add(button(label, guard(callback)))
    box.add(controls)
    box.add(status)
    refresh()
