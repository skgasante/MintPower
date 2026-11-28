"""Event-driven clipboard history, symbols and emoji palette."""

from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import os
import struct
from pathlib import Path

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

from . import paste_x11
from .config import write_json
from . import toast
from .controls import icon_button
from .tools import paste, symbols, text


@dataclass
class Item:
    kind: str
    value: object
    key: str
    size: int
    pinned: bool = False

    @property
    def description(self):
        if self.kind == "image":
            _, width, height = self.value
            return f"Image · {width} × {height}"
        if self.kind == "files":
            return f"{len(self.value)} file references · {self.value[0]}"
        return " ".join(self.value.split())[:200]


class History:
    MAX_BYTES = 32 * 1024 * 1024

    def __init__(self):
        self.items = []
        self.maximum = 25

    def add(self, kind, value, payload):
        if not payload or len(payload) > self.MAX_BYTES:
            return
        key = hashlib.sha256(payload).hexdigest()
        old = next((item for item in self.items if item.kind == kind and item.key == key), None)
        if old:
            self.items.remove(old)
        self.items.insert(0, old or Item(kind, value, key, len(payload)))
        self.trim()

    def trim(self):
        total = sum(item.size for item in self.items)
        while len(self.items) > self.maximum or total > self.MAX_BYTES:
            item = next((item for item in reversed(self.items) if not item.pinned), self.items[-1])
            self.items.remove(item)
            total -= item.size


class Monitor:
    def __init__(self):
        self.history = History()
        self.paused = False
        self.generation = 0
        self.changed = None
        self.emoji_usage = {}
        state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
        self.persistence = state / "mintpower/clipboard-text.json"
        self.persist_error = False
        self.persistent = self.persistence.is_file()
        if self.persistent:
            self.read_disk()
        self.clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self.file_owner = Gtk.Invisible()
        self.file_owner.realize()
        self.uri_atom = Gdk.Atom.intern("text/uri-list", False)
        self.nemo_atom = Gdk.Atom.intern("x-special/gnome-copied-files", False)
        Gtk.selection_add_target(self.file_owner, Gdk.SELECTION_CLIPBOARD, self.uri_atom, 0)
        Gtk.selection_add_target(self.file_owner, Gdk.SELECTION_CLIPBOARD, self.nemo_atom, 1)
        self.file_owner.connect("selection-get", self.get_files)
        self.file_uris = ()
        self.handler = 0
        if os.environ.get("XDG_SESSION_TYPE") == "x11":
            self.handler = self.clipboard.connect("owner-change", self.owner_changed)

    def read_disk(self):
        try:
            with self.persistence.open(encoding="utf-8") as handle:
                records = json.loads(handle.read(4 * 1024 * 1024 + 1))
            if not isinstance(records, list):
                return
            for record in reversed(records[:50]):
                if not isinstance(record, dict):
                    continue
                value = record.get("value")
                if isinstance(value, str) and 0 < len(value) <= 262144:
                    self.history.add("text", value, value.encode("utf-8"))
                    self.history.items[0].pinned = record.get("pinned") is True
        except (OSError, ValueError):
            self.persist_error = True

    def save_disk(self):
        if not self.persistent:
            return
        records = []
        size = 0
        for item in sorted(self.history.items, key=lambda value: not value.pinned):
            if item.kind == "text":
                size += item.size
                if size > 1024 * 1024:
                    break
                records.append({"value": item.value, "pinned": item.pinned})
        try:
            write_json(records, self.persistence)
            self.persist_error = False
        except OSError:
            self.persist_error = True

    def owner_changed(self, *_):
        self.generation += 1
        if not self.paused:
            self.clipboard.request_targets(self.targets, self.generation)

    def targets(self, clipboard, atoms, count, generation):
        if self.paused or generation != self.generation:
            return
        formats = {atom.name().lower() for atom in atoms or []}
        if any(marker in name for name in formats for marker in (
            "password", "keepass", "secret", "x-kde-passwordmanagerhint", "concealed", "transient",
        )):
            return
        if "text/uri-list" in formats:
            clipboard.request_uris(self.got_files, generation)
        elif "image/png" in formats:
            clipboard.request_contents(Gdk.Atom.intern("image/png", False), self.got_png, generation)
        elif any(name.startswith("image/") for name in formats):
            clipboard.request_image(self.got_image, generation)
        elif formats.intersection({"utf8_string", "string", "text", "text/plain", "text/plain;charset=utf-8"}):
            clipboard.request_text(self.got_text, generation)

    def got_text(self, _, value, generation):
        if value and len(value) <= 262144:
            self.add("text", value, value.encode("utf-8"), generation)

    def got_files(self, _, value, generation):
        if value and len(value) <= 256 and all(uri.startswith("file://") and len(uri) <= 4096 for uri in value):
            files = tuple(value)
            self.add("files", files, "\n".join(files).encode(), generation)

    def store_png(self, payload, generation):
        if not payload or not 24 <= len(payload) <= 16 * 1024 * 1024:
            return
        if not payload.startswith(b"\x89PNG\r\n\x1a\n") or payload[12:16] != b"IHDR":
            return
        width, height = struct.unpack_from(">II", payload, 16)
        if 0 < width and 0 < height and width * height <= 32000000:
            self.add("image", (payload, width, height), payload, generation)

    def got_png(self, _, selection, generation):
        if generation == self.generation and not self.paused:
            self.store_png(selection.get_data(), generation)

    def got_image(self, _, image, generation):
        if generation != self.generation or self.paused or image is None:
            return
        if image.get_width() * image.get_height() <= 32000000:
            try:
                _, payload = image.save_to_bufferv("png", [], [])
                self.store_png(payload, generation)
            except GLib.Error:
                return

    def add(self, kind, value, payload, generation):
        if not self.paused and generation == self.generation:
            self.history.add(kind, value, payload)
            if kind == "text":
                self.save_disk()
            self.notify()

    def get_files(self, widget, selection, info, when):
        if info == 1:
            selection.set(self.nemo_atom, 8, ("copy\n" + "\n".join(self.file_uris)).encode())
        else:
            selection.set_uris(self.file_uris)

    def set(self, item):
        if item.kind == "image":
            loader = GdkPixbuf.PixbufLoader.new_with_type("png")
            try:
                loader.write(item.value[0])
                loader.close()
                image = loader.get_pixbuf()
            except GLib.Error:
                return False
            if image is None:
                return False
            self.clipboard.set_image(image)
        elif item.kind == "files":
            self.file_uris = item.value
            return Gtk.selection_owner_set(self.file_owner, Gdk.SELECTION_CLIPBOARD, Gdk.CURRENT_TIME)
        else:
            self.clipboard.set_text(item.value, -1)
        return True

    def notify(self):
        if self.changed:
            self.changed()

    def close(self):
        if self.handler:
            self.clipboard.disconnect(self.handler)
        self.file_owner.destroy()


@lru_cache(maxsize=1)
def emoji_catalog():
    result = []
    category = ""
    source = Path(__file__).with_name("data") / "emoji-test.txt"
    for line in source.read_text(encoding="utf-8").splitlines():
        if line.startswith("# group: "):
            category = line[9:]
        elif "; fully-qualified" in line:
            glyph, _, name = line.split("#", 1)[1].strip().split(" ", 2)
            tone = next((ord(char) - 0x1F3FA for char in glyph if 0x1F3FB <= ord(char) <= 0x1F3FF), 0)
            result.append((glyph, name, category, tone))
    return result


def emoji_panel(monitor, box, on_choose):
    search = Gtk.SearchEntry(placeholder_text="Search emojis")
    categories = Gtk.ComboBoxText()
    for category in ("All", "Recent", "Frequently used", *dict.fromkeys(row[2] for row in emoji_catalog())):
        categories.append_text(category)
    categories.set_active(0)
    tones = Gtk.ComboBoxText()
    for label in ("Default", "Light", "Medium-light", "Medium", "Medium-dark", "Dark", "All skin tones"):
        tones.append_text(label)
    tones.set_active(0)
    controls = Gtk.Box(spacing=8)
    controls.add(categories)
    controls.add(tones)
    grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=9,
                       min_children_per_line=4, column_spacing=4, row_spacing=4)
    grid.set_valign(Gtk.Align.START)
    scroll = Gtk.ScrolledWindow(min_content_height=260, hscrollbar_policy=Gtk.PolicyType.NEVER)
    scroll.add(grid)

    def choose(_, glyph):
        count = monitor.emoji_usage.pop(glyph, 0)
        monitor.emoji_usage[glyph] = count + 1
        on_choose(glyph)

    def rebuild(*_):
        for child in grid.get_children():
            grid.remove(child)
        group = categories.get_active_text()
        tone = tones.get_active()
        query = search.get_text().casefold().split()
        entries = emoji_catalog()
        if group in ("Recent", "Frequently used"):
            usage = monitor.emoji_usage
            ordering = list(reversed(usage)) if group == "Recent" else sorted(usage, key=usage.get, reverse=True)
            by_glyph = {item[0]: item for item in entries}
            entries = [by_glyph[glyph] for glyph in ordering]
        count = 0
        for glyph, name, category, skin in entries:
            if (group not in ("All", "Recent", "Frequently used", category)
                    or (group not in ("Recent", "Frequently used") and tone not in (6, skin) and skin)
                    or not all(word in f"{glyph} {name}".casefold() for word in query)):
                continue
            tile = Gtk.Button(label=glyph)
            tile.get_style_context().add_class("emoji-tile")
            tile.set_tooltip_text(name)
            tile.get_accessible().set_name(name)
            tile.connect("clicked", choose, glyph)
            grid.add(tile)
            count += 1
            if count == 180:
                break
        grid.show_all()

    search.connect("search-changed", rebuild)
    categories.connect("changed", rebuild)
    tones.connect("changed", rebuild)
    for widget in (search, controls, scroll):
        box.add(widget)
    rebuild()
    return search


def panel(app, window, box, monitor):
    tabs = Gtk.Notebook()
    box.pack_start(tabs, True, True, 0)
    history = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
    search = Gtk.SearchEntry(placeholder_text="Search clipboard history")
    rows = Gtk.ListBox(activate_on_single_click=True)
    scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, min_content_height=220)
    scroll.add(rows)
    history.pack_start(search, False, False, 0)
    history.pack_start(scroll, True, True, 0)
    footer = Gtk.Box(spacing=6)
    status = text("Click or press Enter to paste. Use Copy only to keep the picker open.")
    privacy = Gtk.CheckButton(label="Pause history", active=monitor.paused)
    privacy.set_tooltip_text("Apps that do not mark sensitive content may still be recorded.")
    persistence = Gtk.CheckButton(label="Keep text history after sign-out", active=monitor.persistent)
    persistence.set_tooltip_text("Saves unencrypted text in a user-only file. Images and file references stay in memory.")
    limit = Gtk.ComboBoxText()
    for value in (10, 25, 50):
        limit.append(str(value), f"{value} items")
    limit.set_active_id(str(monitor.history.maximum))

    def redraw(*_):
        for row in rows.get_children():
            rows.remove(row)
        query = search.get_text().casefold().strip()
        for item in sorted(monitor.history.items, key=lambda value: not value.pinned):
            if query and query not in item.description.casefold():
                continue
            row = Gtk.ListBoxRow()
            row.item = item
            label = text(("Pinned · " if item.pinned else "") + item.description)
            label.set_margin_top(7)
            label.set_margin_bottom(7)
            label.set_margin_start(8)
            line = Gtk.Box(spacing=8, margin_start=8)
            icon_name = {"image": "image-x-generic-symbolic", "files": "folder-symbolic",
                         "text": "text-x-generic-symbolic"}[item.kind]
            line.add(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU))
            line.pack_start(label, True, True, 0)
            row.add(line)
            rows.add(row)
        rows.show_all()
        if rows.get_row_at_index(0):
            rows.select_row(rows.get_row_at_index(0))
        extra = " · saved text across sessions" if monitor.persistent else " · this session only"
        status.set_text("Could not read or write saved history." if monitor.persist_error else
                        f"{len(monitor.history.items)} items{extra}")

    def put(item, insert=True, feedback=True):
        kind = {"image": "Image", "text": "Text", "files": "Files"}[item.kind]
        anchor = toast.widget_anchor(rows.get_selected_row() or status)

        def action(sent):
            if feedback:
                toast.show(f"{kind} paste sent" if sent else f"{kind} copied", anchor, app)
        if not monitor.set(item):
            status.set_text("Could not set the clipboard.")
            if feedback:
                toast.show("Could not copy", anchor, app)
            return
        if not insert:
            action(False)
            return
        target = app.clipboard_target
        picker = paste_x11.window_xid(window)
        if not target or not picker or paste_x11.active_window() not in (target, picker):
            window.close()
            action(False)
            return

        terminal_safe = item.kind == "text" and not any(
            ord(char) < 32 or 127 <= ord(char) < 160 for char in item.value
        )
        if (item.kind == "text" and not terminal_safe and paste_x11.is_terminal(target)
                and ("\n" in item.value or "\r" in item.value)
                and not any((ord(char) < 32 and char not in "\r\n\t") or 127 <= ord(char) < 160
                            for char in item.value)):
            dialog = Gtk.MessageDialog(transient_for=window, modal=True, message_type=Gtk.MessageType.WARNING,
                                       buttons=Gtk.ButtonsType.CANCEL,
                                       text="Paste multiple lines into the terminal?")
            dialog.format_secondary_text("A shell may run commands contained in the text.")
            dialog.add_button("_Paste", Gtk.ResponseType.ACCEPT)
            dialog.set_default_response(Gtk.ResponseType.CANCEL)
            terminal_safe = dialog.run() == Gtk.ResponseType.ACCEPT
            dialog.destroy()

        monitor.clipboard.get_display().sync()
        owner = paste_x11.selection_owner()
        if owner:
            paste_x11.return_focus(window, target, picker)
        window.close()
        paste_x11.schedule(target, picker, owner, permit_terminal=terminal_safe, finished=action)

    def choose(row, insert=True):
        if row:
            put(row.item, insert)

    def pin(_):
        row = rows.get_selected_row()
        if row:
            row.item.pinned = not row.item.pinned
            monitor.save_disk()
            redraw()
            toast.show("Pinned" if row.item.pinned else "Unpinned", app=app)

    def delete(_):
        row = rows.get_selected_row()
        if row:
            monitor.history.items.remove(row.item)
            monitor.save_disk()
            redraw()
            toast.show("Item removed", app=app)

    def set_pause(widget):
        monitor.paused = widget.get_active()
        monitor.generation += 1
        status.set_text("History paused." if monitor.paused else "History resumed.")
        toast.show("History paused" if monitor.paused else "History resumed", toast.widget_anchor(widget), app)

    def set_limit(widget):
        monitor.history.maximum = int(widget.get_active_id())
        monitor.history.trim()
        monitor.save_disk()
        redraw()

    def set_persistent(widget):
        wanted = widget.get_active()
        try:
            if not wanted:
                monitor.persistence.unlink(missing_ok=True)
            monitor.persistent = wanted
            monitor.persist_error = False
            monitor.save_disk()
            redraw()
        except OSError as error:
            widget.set_active(monitor.persistent)
            status.set_text(str(error))

    def clear(_):
        monitor.history.items.clear()
        monitor.save_disk()
        redraw()
        toast.show("History cleared", app=app)

    rows.connect("row-activated", lambda _, row: choose(row))
    search.connect("activate", lambda _: choose(rows.get_selected_row()))
    search.connect("search-changed", redraw)
    privacy.connect("toggled", set_pause)
    persistence.connect("toggled", set_persistent)
    limit.connect("changed", set_limit)
    monitor.changed = redraw
    window.connect("destroy", lambda *_: setattr(monitor, "changed", None))
    for action in (icon_button("Paste", "edit-paste-symbolic", lambda _: choose(rows.get_selected_row())),
                   icon_button("Copy only", "edit-copy-symbolic", lambda _: choose(rows.get_selected_row(), False)),
                   icon_button("Pin or unpin", "view-pin-symbolic", pin), icon_button("Delete item", "edit-delete-symbolic", delete),
                   icon_button("Clear history", "edit-clear-all-symbolic", clear)):
        footer.add(action)
    for widget in (footer, privacy, persistence, limit, status):
        history.pack_start(widget, False, False, 0)
    tabs.append_page(history, Gtk.Label(label="History"))

    history.add(text("Emoji picker: Super+Period"))

    symbol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
    symbols(app, window, symbol, on_choose=lambda glyph: put(Item("text", glyph, "", 0)))
    tabs.append_page(symbol, Gtk.Label(label="Symbols"))
    advanced = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
    paste(app, window, advanced)
    tabs.append_page(advanced, Gtk.Label(label="Advanced paste"))
    redraw()
    return search


class EmojiUsage:
    """Store only the last emoji selections and their use counts."""

    def __init__(self):
        state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
        self.path = state / "mintpower/emoji-usage.json"
        self.emoji_usage = {}
        try:
            with self.path.open(encoding="utf-8") as handle:
                data = json.loads(handle.read(16384))
            supported = {entry[0] for entry in emoji_catalog()}
            if isinstance(data, dict):
                self.emoji_usage = {emoji: count for emoji, count in data.items()
                                    if emoji in supported and type(count) is int and 0 < count <= 1000000}
        except (OSError, ValueError):
            pass

    def save(self):
        try:
            values = list(self.emoji_usage.items())[-64:]
            write_json(dict(values), self.path)
        except OSError:
            pass


def persistent_emoji_panel(app, window, box):
    """Use a separate on-demand window so the live history monitor stays intact."""
    usage = EmojiUsage()
    clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    status = text("Click to paste into the previous app. The picker stays open.")
    save_timer = 0

    def save_usage():
        nonlocal save_timer
        save_timer = 0
        usage.save()
        return GLib.SOURCE_REMOVE

    def flush_usage(*_):
        if save_timer:
            GLib.source_remove(save_timer)
            save_usage()

    def choose(glyph):
        nonlocal save_timer
        if save_timer:
            GLib.source_remove(save_timer)
        save_timer = GLib.timeout_add(500, save_usage)
        clip.set_text(glyph, -1)
        target = app.clipboard_target
        if not target:
            status.set_text("Emoji copied. Paste it in the app you want.")
            return
        clip.get_display().sync()
        from gi.repository import GdkX11
        handle = window.get_window()
        picker = GdkX11.X11Window.get_xid(handle)
        owner = paste_x11.selection_owner()
        def finished(sent):
            if window.get_application():
                status.set_text("Click another emoji to insert it." if sent else
                                "Emoji copied. Paste it in the app you want.")

        if owner and paste_x11.return_focus(window, target, picker):
            paste_x11.schedule(target, picker, owner, finished=finished)
        else:
            finished(False)

    search = emoji_panel(usage, box, choose)
    window.connect("destroy", flush_usage)
    box.add(status)
    return search
