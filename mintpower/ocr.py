"""Local Tesseract OCR for files, the clipboard and a selected screen area."""

from pathlib import Path
import shutil
import tempfile

from gi.repository import Gdk, GLib, Gtk

from .controls import icon_button
from .desktop import run
from .tools import copy, text


def engine():
    installed = shutil.which("tesseract")
    if installed:
        return [installed]
    private = Path(__file__).resolve().parents[1] / ".local-tools/ocr/usr"
    binary = private / "bin/tesseract"
    if binary.is_file():
        return [str(binary)]
    return []


def ocr_args(path):
    command = engine()
    if command:
        options = []
        if Path(command[0]).parent != Path("/usr/bin") and ".local-tools" in command[0]:
            data = Path(command[0]).parents[1] / "share/tesseract-ocr/5/tessdata"
            options = ["--tessdata-dir", str(data)]
        return [*command, str(path), "stdout", "-l", "eng", *options]
    return []


def ocr(app, window, box):
    status = text("Choose an English-language image, clipboard image or screen region.")
    output = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
    scroll = Gtk.ScrolledWindow(min_content_height=210)
    scroll.add(output)
    buffer = output.get_buffer()
    busy = False

    def explain_error(error):
        nonlocal busy
        busy = False
        status.set_text(str(error))

    def extract(path, temporary=None):
        nonlocal busy
        arguments = ocr_args(path)
        if not arguments:
            explain_error("Tesseract and English language data are required.")
            if temporary:
                temporary.cleanup()
            return
        busy = True
        status.set_text("Recognising text locally…")

        def finished(ok, result):
            nonlocal busy
            if temporary:
                temporary.cleanup()
            busy = False
            if not window.get_application():
                return
            if ok:
                buffer.set_text(result)
            status.set_text(("Text ready." if result else "No text found.") if ok else result)

        run(arguments, finished)

    def file(_):
        if busy:
            return
        choice = Gtk.FileChooserDialog(title="Select an image", transient_for=window,
                                       action=Gtk.FileChooserAction.OPEN)
        choice.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Extract text", Gtk.ResponseType.OK)
        formats = Gtk.FileFilter()
        formats.set_name("Raster images")
        for kind in ("image/png", "image/jpeg", "image/tiff", "image/webp", "image/bmp"):
            formats.add_mime_type(kind)
        choice.add_filter(formats)
        try:
            if choice.run() == Gtk.ResponseType.OK:
                path = Path(choice.get_filename())
                if path.is_file() and path.stat().st_size <= 30 * 1024 * 1024:
                    extract(path)
                else:
                    status.set_text("Choose a regular image file up to 30 MiB.")
        except OSError as error:
            explain_error(error)
        finally:
            choice.destroy()

    def clipboard(_):
        nonlocal busy
        if busy:
            return
        busy = True

        def image_received(_, image, unused):
            if image is None or image.get_width() * image.get_height() > 32000000:
                explain_error("Copy an image of up to 32 megapixels first.")
                return
            if not window.get_application():
                return
            temporary = tempfile.TemporaryDirectory(prefix="mintpower-ocr-")
            path = Path(temporary.name) / "image.png"
            try:
                image.savev(str(path), "png", [], [])
                extract(path, temporary)
            except (GLib.Error, OSError) as error:
                temporary.cleanup()
                explain_error(error)

        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).request_image(image_received, None)

    def region(_):
        nonlocal busy
        if busy:
            return
        busy = True
        temporary = tempfile.TemporaryDirectory(prefix="mintpower-ocr-")
        path = Path(temporary.name) / "region.png"
        window.hide()

        def finish(ok, result):
            if not window.get_application():
                temporary.cleanup()
                return
            window.present()
            if ok and path.is_file():
                extract(path, temporary)
            else:
                temporary.cleanup()
                explain_error("Selection cancelled or unavailable.")

        def begin():
            if window.get_application():
                run(["gnome-screenshot", "-a", "-f", str(path)], finish)
            else:
                temporary.cleanup()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(250, begin)

    actions = Gtk.Box(spacing=5, halign=Gtk.Align.START)
    for control in (icon_button("Open image", "document-open-symbolic", file),
                    icon_button("Read clipboard image", "edit-paste-symbolic", clipboard),
                    icon_button("Select screen region", "edit-select-all-symbolic", region),
                    icon_button("Copy text", "edit-copy-symbolic",
                                lambda _: copy(buffer.get_text(*buffer.get_bounds(), True), status))):
        actions.add(control)
    for widget in (actions, scroll, status):
        box.add(widget)
