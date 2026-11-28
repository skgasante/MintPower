"""Read-only duplicate discovery within a folder chosen by the user."""

from collections import defaultdict
import hashlib
import os
from pathlib import Path
import stat
import threading

from gi.repository import GLib, Gtk

from .tools import button, text


def groups_in(root, cancelled, limit=20000):
    sizes = defaultdict(list)
    errors = 0
    count = 0

    def unreadable(error):
        nonlocal errors
        errors += 1

    for directory, dirs, files in os.walk(root, followlinks=False, onerror=unreadable):
        if cancelled.is_set():
            return [], errors, False
        dirs[:] = [name for name in dirs if not name.startswith(".")]
        for name in files:
            if cancelled.is_set() or count >= limit:
                break
            if name.startswith("."):
                continue
            path = Path(directory) / name
            try:
                info = path.lstat()
                if stat.S_ISREG(info.st_mode):
                    count += 1
                    sizes[info.st_size].append((path, info))
            except OSError:
                errors += 1
        if count >= limit:
            break

    groups = []
    for size, candidates in sizes.items():
        if len(candidates) < 2:
            continue
        digests = defaultdict(list)
        seen = set()
        for path, info in candidates:
            identity = (info.st_dev, info.st_ino)
            if identity in seen:
                continue
            seen.add(identity)
            try:
                flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
                with os.fdopen(os.open(path, flags), "rb") as handle:
                    digest = hashlib.sha256()
                    opened = os.fstat(handle.fileno())
                    if not stat.S_ISREG(opened.st_mode) or identity != (opened.st_dev, opened.st_ino):
                        continue
                    if opened.st_size != size or opened.st_mtime_ns != info.st_mtime_ns:
                        continue
                    while True:
                        if cancelled.is_set():
                            return [], errors, False
                        block = handle.read(1024 * 1024)
                        if not block:
                            break
                        digest.update(block)
                    finished = os.fstat(handle.fileno())
                    if (finished.st_size, finished.st_mtime_ns) == (size, opened.st_mtime_ns):
                        digests[digest.digest()].append(path)
            except OSError:
                errors += 1
        groups.extend(entries for entries in digests.values() if len(entries) > 1)
    return groups, errors, count >= limit


def duplicates(app, window, box):
    picker = Gtk.FileChooserButton(title="Choose a folder to inspect",
                                   action=Gtk.FileChooserAction.SELECT_FOLDER, local_only=True)
    status = text("Hidden entries and symbolic links are skipped. This tool never deletes files.")
    view = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.CHAR)
    scroll = Gtk.ScrolledWindow(min_content_height=230)
    scroll.add(view)
    cancelled = threading.Event()

    def found(root, result):
        if not window.get_application():
            return GLib.SOURCE_REMOVE
        start.set_sensitive(True)
        stop.set_sensitive(False)
        if cancelled.is_set():
            status.set_text("Scan cancelled.")
            return GLib.SOURCE_REMOVE
        groups, errors, limited = result
        view.get_buffer().set_text("\n\n".join("\n".join(
            str(path.relative_to(root)) for path in group
        ) for group in groups[:500]))
        status.set_text(f"{len(groups)} duplicate groups · {errors} skipped read errors" +
                        (" · stopped listing after 20,000 files" if limited else ""))
        return GLib.SOURCE_REMOVE

    def inspect(_):
        path = picker.get_filename()
        if not path or not Path(path).is_dir():
            status.set_text("Choose an existing folder.")
            return
        root = Path(path)
        cancelled.clear()
        start.set_sensitive(False)
        stop.set_sensitive(True)
        view.get_buffer().set_text("")
        status.set_text("Comparing file sizes and checksums…")

        def worker():
            GLib.idle_add(found, root, groups_in(root, cancelled))

        threading.Thread(target=worker, daemon=True).start()

    start = button("_Scan folder", inspect)
    stop = button("_Cancel scan", lambda _: cancelled.set())
    stop.set_sensitive(False)
    window.connect("destroy", lambda *_: cancelled.set())
    box.add(picker)
    box.add(start)
    box.add(stop)
    box.add(scroll)
    box.add(status)
