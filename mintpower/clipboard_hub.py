"""Event-driven clipboard history, symbols and emoji palette."""

from base64 import b64decode, b64encode
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import os
import stat
import struct
from pathlib import Path

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

from . import outside_click, paste_x11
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
    thumbnail: object = None

    @property
    def description(self):
        if self.kind in ("image", "gif"):
            _, width, height = self.value
            return f"{'GIF' if self.kind == 'gif' else 'Image'} · {width} × {height}"
        if self.kind == "files":
            return f"{len(self.value)} file references · {self.value[0]}"
        return " ".join(self.value.split())[:200]


class History:
    MAX_BYTES = 32 * 1024 * 1024

    def __init__(self):
        self.items = []
        self.maximum = 25

    def add(self, kind, value, payload, pinned=False):
        if not payload or len(payload) > self.MAX_BYTES:
            return
        key = hashlib.sha256(payload).hexdigest()
        old = next((item for item in self.items if item.kind == kind and item.key == key), None)
        if old:
            self.items.remove(old)
        self.items.insert(0, old or Item(kind, value, key, len(payload), pinned))
        self.trim()

    def trim(self):
        total = sum(item.size for item in self.items)
        while len(self.items) > self.maximum or total > self.MAX_BYTES:
            item = next((item for item in reversed(self.items) if not item.pinned), None)
            if item is None:
                break
            self.items.remove(item)
            total -= item.size


def valid_files(value):
    return bool(value and len(value) <= 256 and all(
        isinstance(uri, str) and uri.startswith("file://") and len(uri) <= 4096 for uri in value
    ))


def image_value(kind, payload):
    if not payload or len(payload) > 16 * 1024 * 1024:
        return None
    if kind == "image" and len(payload) >= 24 and payload.startswith(b"\x89PNG\r\n\x1a\n") and payload[12:16] == b"IHDR":
        width, height = struct.unpack_from(">II", payload, 16)
    elif kind == "gif" and len(payload) >= 13 and payload.startswith((b"GIF87a", b"GIF89a")):
        width, height = struct.unpack_from("<HH", payload, 6)
    else:
        return None
    if 0 < width and 0 < height and width * height <= 32000000:
        return bytes(payload), width, height
    return None


PREVIEW_WIDTH = 560
PREVIEW_HEIGHT = 250


def preview(item):
    if item.thumbnail is not None:
        return item.thumbnail
    if item.kind == "files":
        item.thumbnail = False
        if len(item.value) == 1:
            path = Gio.File.new_for_uri(item.value[0]).get_path()
            if path and Path(path).suffix.lower() in (".png", ".gif", ".jpeg", ".jpg", ".webp"):
                try:
                    info = os.stat(path, follow_symlinks=False)
                    if stat.S_ISREG(info.st_mode) and info.st_size <= 16 * 1024 * 1024:
                        _, width, height = GdkPixbuf.Pixbuf.get_file_info(path)
                        if 0 < width and 0 < height and width * height <= 32000000:
                            item.thumbnail = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, PREVIEW_WIDTH, PREVIEW_HEIGHT, True)
                except (OSError, ValueError, GLib.Error):
                    pass
        return item.thumbnail
    payload, width, height = item.value
    factor = min(PREVIEW_WIDTH / width, PREVIEW_HEIGHT / height, 3)
    loader = GdkPixbuf.PixbufLoader.new_with_type("gif" if item.kind == "gif" else "png")
    loader.set_size(max(1, round(width * factor)), max(1, round(height * factor)))
    try:
        loader.write(payload)
        loader.close()
        item.thumbnail = loader.get_pixbuf() or False
    except GLib.Error:
        item.thumbnail = False
    return item.thumbnail


class Monitor:
    def __init__(self):
        self.history = History()
        self.paused = False
        self.generation = 0
        self.changed = None
        state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
        self.persistence = state / "mintpower/clipboard-pins.json"
        self.legacy = self.persistence.with_name("clipboard-text.json")
        self.persist_error = False
        self.read_disk()
        self.clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self.file_owner = Gtk.Invisible()
        self.file_owner.realize()
        self.nemo_atom = Gdk.Atom.intern("x-special/gnome-copied-files", False)
        self.file_owner.connect("selection-get", self.get_files)
        self.file_uris = ()
        self.handler = 0
        if os.environ.get("XDG_SESSION_TYPE") == "x11":
            self.handler = self.clipboard.connect("owner-change", self.owner_changed)

    def read_disk(self):
        legacy = self.legacy.exists()
        source = self.persistence if self.persistence.exists() else self.legacy
        try:
            with source.open(encoding="utf-8") as handle:
                records = json.loads(handle.read(48 * 1024 * 1024 + 1))
            if not isinstance(records, list):
                return
            images_total = 0
            for record in reversed(records[:50]):
                if not isinstance(record, dict) or record.get("pinned") is not True:
                    continue
                value = record.get("value")
                kind = record.get("kind", "text")
                if kind == "text" and isinstance(value, str) and 0 < len(value) <= 262144:
                    self.history.add(kind, value, value.encode(), pinned=True)
                elif kind == "files" and isinstance(value, list) and valid_files(value):
                    self.history.add(kind, tuple(value), "\n".join(value).encode(), pinned=True)
                elif kind in ("image", "gif") and isinstance(value, str) and len(value) <= 22369624:
                    try:
                        payload = b64decode(value, validate=True)
                    except ValueError:
                        continue
                    info = image_value(kind, payload)
                    if info and images_total + len(payload) <= History.MAX_BYTES:
                        images_total += len(payload)
                        self.history.add(kind, info, payload, pinned=True)
            if legacy and self.save_disk():
                self.legacy.unlink()
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.persist_error = True

    def save_disk(self):
        records = []
        for item in self.history.items:
            if not item.pinned:
                continue
            value = b64encode(item.value[0]).decode("ascii") if item.kind in ("image", "gif") else item.value
            records.append({"kind": item.kind, "value": value, "pinned": True})
        try:
            write_json(records, self.persistence)
            self.persist_error = False
            return True
        except OSError:
            self.persist_error = True
            return False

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
        elif "image/gif" in formats:
            clipboard.request_contents(Gdk.Atom.intern("image/gif", False), self.got_gif, generation)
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
        if valid_files(value):
            files = tuple(value)
            self.add("files", files, "\n".join(files).encode(), generation)

    def store_image(self, kind, payload, generation):
        info = image_value(kind, payload)
        if info:
            self.add(kind, info, payload, generation)

    def got_png(self, _, selection, generation):
        if generation == self.generation and not self.paused:
            self.store_image("image", selection.get_data(), generation)

    def got_gif(self, _, selection, generation):
        if generation == self.generation and not self.paused:
            self.store_image("gif", selection.get_data(), generation)

    def got_image(self, _, image, generation):
        if generation != self.generation or self.paused or image is None:
            return
        if image.get_width() * image.get_height() <= 32000000:
            try:
                _, payload = image.save_to_bufferv("png", [], [])
                self.store_image("image", payload, generation)
            except GLib.Error:
                return

    def add(self, kind, value, payload, generation):
        if not self.paused and generation == self.generation:
            self.history.add(kind, value, payload)
            self.notify()

    def get_files(self, widget, selection, info, when):
        if info == 2:
            selection.set(selection.get_target(), 8, self.gif_data)
        elif info == 1:
            selection.set(self.nemo_atom, 8, ("copy\n" + "\n".join(self.file_uris)).encode())
        else:
            selection.set_uris(self.file_uris)

    def set(self, item):
        if item.kind == "gif":
            self.gif_data = item.value[0]
            return self.own_selection((("image/gif", 2),))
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
            return self.own_selection((("text/uri-list", 0), ("x-special/gnome-copied-files", 1)))
        else:
            self.clipboard.set_text(item.value, -1)
        return True

    def own_selection(self, targets):
        Gtk.selection_clear_targets(self.file_owner, Gdk.SELECTION_CLIPBOARD)
        for name, info in targets:
            Gtk.selection_add_target(self.file_owner, Gdk.SELECTION_CLIPBOARD, Gdk.Atom.intern(name, False), info)
        return Gtk.selection_owner_set(self.file_owner, Gdk.SELECTION_CLIPBOARD, Gdk.CURRENT_TIME)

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


def emoji_matches(glyph, name, query):
    aliases = {"💯": "100 100% one hundred red perfect score"}
    keywords = f"{glyph} {name} {aliases.get(glyph, '')}".casefold()
    return all(word in keywords for word in query)


@lru_cache(maxsize=1)
def emoji_tone_groups():
    groups = {}
    by_glyph = {}
    for glyph, name, category, skin in emoji_catalog():
        key = category, name.rsplit(": ", 1)[0] if skin else name
        groups.setdefault(key, []).append((glyph, name))
        by_glyph[glyph] = key
    return {glyph: groups[key] for glyph, key in by_glyph.items()}


def emoji_panel(monitor, box, on_choose, on_palette=None):
    search = Gtk.SearchEntry(placeholder_text="Search emojis")
    category_row = Gtk.Box(spacing=3)
    categories = {}

    def choice(row, group, value, label, *, glyph=None, icon=None):
        control = Gtk.RadioButton.new_from_widget(next(iter(group.values()), None))
        control.set_mode(False)
        control.get_style_context().add_class("emoji-filter")
        control.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON) if icon else Gtk.Label(label=glyph))
        control.set_tooltip_text(label)
        control.get_accessible().set_name(label)
        row.add(control)
        group[value] = control
        return control

    for key, label, glyph, icon in (
        ("All", "All emojis", None, "view-grid-symbolic"),
        ("Recent", "Recent emojis", None, "document-open-recent-symbolic"),
        ("Frequently used", "Frequently used", None, "starred-symbolic"),
        ("Smileys & Emotion", "Smileys and emotion", "😀", None),
        ("People & Body", "People and body", "👥", None),
        ("Animals & Nature", "Animals and nature", "🐱", None),
        ("Food & Drink", "Food and drink", "🍕", None),
        ("Travel & Places", "Travel and places", "✈️", None),
        ("Activities", "Activities", "⚽", None),
        ("Objects", "Objects", "💡", None),
        ("Symbols", "Symbols", "💯", None),
        ("Flags", "Flags", "🏁", None),
    ):
        choice(category_row, categories, key, label, glyph=glyph, icon=icon)

    def new_grid():
        grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=9,
                           min_children_per_line=4, column_spacing=4, row_spacing=4)
        grid.set_valign(Gtk.Align.START)
        return grid

    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    scroll = Gtk.ScrolledWindow(min_content_height=260, hscrollbar_policy=Gtk.PolicyType.NEVER)
    scroll.add(content)
    adjustment = scroll.get_vadjustment()
    sections = {}
    base_entries = [entry for entry in emoji_catalog() if not entry[3]]
    by_glyph = {entry[0]: entry for entry in emoji_catalog()}

    def choose(glyph):
        count = monitor.emoji_usage.pop(glyph, 0)
        monitor.emoji_usage[glyph] = count + 1
        on_choose(glyph)
        refresh_usage()

    def tile_for(glyph, name, callback):
        tile = Gtk.Button(label=glyph)
        tile.get_style_context().add_class("emoji-tile")
        tile.set_tooltip_text(name)
        tile.get_accessible().set_name(name)
        tile.connect("clicked", callback)
        return tile

    def pick(tile, glyph):
        choices = emoji_tone_groups()[glyph]
        if len(choices) == 1:
            choose(glyph)
            return
        palette = Gtk.Popover.new(tile)
        palette.set_position(Gtk.PositionType.BOTTOM)
        variants = Gtk.Grid(column_spacing=4, row_spacing=4, margin=6)
        palette.add(variants)
        palette.connect("closed", lambda popover: popover.destroy())
        if on_palette:
            on_palette(palette)

        def insert(_, variant):
            palette.destroy()
            choose(variant)

        for index, (variant, label) in enumerate(choices):
            option = tile_for(variant, label, lambda button, value=variant: insert(button, value))
            variants.attach(option, index % 6, index // 6, 1, 1)
        variants.show_all()
        palette.popup()
        variants.get_child_at(0, 0).grab_focus()

    def fill(grid, entries):
        for child in grid.get_children():
            child.destroy()
        for glyph, name, _, _ in entries:
            tile = tile_for(glyph, name, lambda widget, value=glyph: pick(widget, value))
            if len(emoji_tone_groups()[glyph]) > 1:
                tile.set_tooltip_text(f"{name.split(': ', 1)[0]} · Choose skin tone")
            grid.add(tile)
            tile.get_parent().show_all()

    def refresh_usage():
        usage = monitor.emoji_usage
        newest = list(reversed(usage))
        for key, ordering in (("Recent", newest),
                              ("Frequently used", sorted(newest, key=usage.get, reverse=True))):
            _, grid, empty = sections[key]
            fill(grid, [by_glyph[glyph] for glyph in ordering])
            grid.set_visible(bool(ordering))
            empty.set_visible(not ordering)

    for key in categories:
        if key == "All":
            continue
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        heading = Gtk.Label(label=key, xalign=0)
        heading.get_style_context().add_class("emoji-section-heading")
        section.add(heading)
        grid = new_grid()
        section.add(grid)
        empty = Gtk.Label(label="Your used emoji will appear here.", xalign=0, no_show_all=True)
        if key in ("Recent", "Frequently used"):
            grid.set_no_show_all(True)
            section.add(empty)
        else:
            fill(grid, [entry for entry in base_entries if entry[2] == key])
        content.add(section)
        sections[key] = section, grid, empty
    refresh_usage()

    results = new_grid()
    results.set_no_show_all(True)
    content.add(results)

    def search_changed(*_):
        query = search.get_text().casefold().split()
        for section, _, _ in sections.values():
            section.set_visible(not query)
        results.set_visible(bool(query))
        if query:
            matches = [entry for entry in base_entries if emoji_matches(entry[0], entry[1], query)]
            fill(results, matches)
        adjustment.set_value(0)

    def jump(button, key):
        if not button.get_active():
            return
        if search.get_text():
            search.set_text("")
            search_changed()

        def position():
            if key == "All":
                adjustment.set_value(0)
            else:
                point = sections[key][0].translate_coordinates(content, 0, 0)
                if point is not None:
                    adjustment.set_value(point[1])
            return GLib.SOURCE_REMOVE

        GLib.idle_add(position)

    search.connect("changed", search_changed)
    for key, button in categories.items():
        button.connect("clicked", lambda control, value=key: jump(control, value))
    for widget in (search, category_row):
        box.pack_start(widget, False, False, 0)
    box.pack_start(scroll, True, True, 0)
    return search


def panel(app, window, box, monitor):
    tabs = Gtk.Notebook()
    box.pack_start(tabs, True, True, 0)
    history = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
    search = Gtk.SearchEntry(placeholder_text="Search clipboard history")
    rows = Gtk.ListBox(activate_on_single_click=True)
    rows.get_style_context().add_class("clipboard-history-list")
    scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, min_content_height=220)
    scroll.add(rows)
    history.pack_start(search, False, False, 0)
    history.pack_start(scroll, True, True, 0)
    footer = Gtk.Box(spacing=6)
    status = text("Click or press Enter to paste. Use Copy only to keep the picker open.")
    privacy = Gtk.CheckButton(label="Pause history", active=monitor.paused)
    privacy.set_tooltip_text("Apps that do not mark sensitive content may still be recorded.")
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
            label = text(item.description)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_lines(2)
            line = Gtk.Box(spacing=10, margin=8)
            line.get_style_context().add_class("clipboard-item")
            image = preview(item) if item.kind in ("image", "gif", "files") else None
            if not image:
                icon_name = {"image": "image-x-generic-symbolic", "gif": "image-x-generic-symbolic",
                             "files": "folder-symbolic", "text": "text-x-generic-symbolic"}[item.kind]
                line.add(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU))
            line.pack_start(label, True, True, 0)
            pin_button = icon_button("Unpin item" if item.pinned else "Pin item",
                                     "xapp-unpin-symbolic" if item.pinned else "xapp-pin-symbolic",
                                     lambda button, entry=item: pin(button, entry))
            if item.pinned:
                pin_button.get_style_context().add_class("clipboard-pinned")
            remove_button = icon_button("Remove item", "edit-delete-symbolic",
                                        lambda button, entry=item: delete(button, entry))
            for control in (pin_button, remove_button):
                control.set_valign(Gtk.Align.CENTER)
                line.pack_start(control, False, False, 0)
            if image:
                card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
                picture = Gtk.Image.new_from_pixbuf(image)
                picture.set_size_request(-1, 174)
                frame = Gtk.Frame()
                frame.get_style_context().add_class("clipboard-preview")
                frame.add(picture)
                line.set_margin_top(0)
                line.set_margin_bottom(0)
                card.pack_start(line, False, False, 0)
                card.pack_start(frame, False, False, 0)
                row.add(card)
            else:
                row.add(line)
            rows.add(row)
        rows.show_all()
        if rows.get_row_at_index(0):
            rows.select_row(rows.get_row_at_index(0))
        pinned = sum(item.pinned for item in monitor.history.items)
        status.set_text("Could not read or save pinned items." if monitor.persist_error else
                        f"{len(monitor.history.items)} items · {pinned} pinned")

    def put(item, insert=True, feedback=True):
        kind = {"image": "Image", "gif": "GIF", "text": "Text", "files": "Files"}[item.kind]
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

    def pin(widget, item):
        anchor = toast.widget_anchor(widget)
        item.pinned = not item.pinned
        if not monitor.save_disk():
            item.pinned = not item.pinned
        else:
            toast.show("Pinned" if item.pinned else "Unpinned", anchor, app)
        redraw()

    def delete(widget, item):
        anchor = toast.widget_anchor(widget)
        index = monitor.history.items.index(item)
        monitor.history.items.pop(index)
        if item.pinned and not monitor.save_disk():
            monitor.history.items.insert(index, item)
        else:
            toast.show("Item removed", anchor, app)
        redraw()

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

    def clear(_):
        monitor.history.items[:] = [item for item in monitor.history.items if item.pinned]
        redraw()
        toast.show("Unpinned history cleared", app=app)

    rows.connect("row-activated", lambda _, row: choose(row))
    search.connect("activate", lambda _: choose(rows.get_selected_row()))
    search.connect("search-changed", redraw)
    privacy.connect("toggled", set_pause)
    limit.connect("changed", set_limit)
    monitor.changed = redraw
    window.connect("destroy", lambda *_: setattr(monitor, "changed", None))
    for action in (icon_button("Paste", "edit-paste-symbolic", lambda _: choose(rows.get_selected_row())),
                   icon_button("Copy only", "edit-copy-symbolic", lambda _: choose(rows.get_selected_row(), False)),
                   icon_button("Clear unpinned history", "edit-clear-all-symbolic", clear)):
        footer.add(action)
    footer.pack_end(limit, False, False, 0)
    footer.pack_end(privacy, False, False, 0)
    for widget in (footer, status):
        history.pack_start(widget, False, False, 0)
    tabs.append_page(history, Gtk.Label(label="History"))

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

    active_palette = None

    def set_palette(palette):
        nonlocal active_palette
        active_palette = palette

        def clear(*_):
            nonlocal active_palette
            if active_palette is palette:
                active_palette = None

        palette.connect("destroy", clear)

    def contains(widget, x, y):
        surface = widget.get_window()
        if not surface or not widget.get_mapped():
            return False
        _, left, top = surface.get_origin()
        return left <= x < left + surface.get_width() and top <= y < top + surface.get_height()

    def outside(x, y):
        if window.get_mapped():
            if not contains(window, x, y) and not (active_palette and contains(active_palette, x, y)):
                window.close()
        return GLib.SOURCE_REMOVE

    def watch_clicks(*_):
        if os.environ.get("XDG_SESSION_TYPE") == "x11" and outside_click.watch(window, outside):
            return
        window.connect("focus-out-event", lambda *_: window.close())

    window.connect("realize", watch_clicks)
    search = emoji_panel(usage, box, choose, set_palette)
    window.connect("destroy", flush_usage)
    box.add(status)
    return search
