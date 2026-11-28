"""Keep quick captures usable after their capture window closes."""

from datetime import datetime
from pathlib import Path
import shutil
import tempfile

from gi.repository import Gdk, Gio, GLib, Gtk

from .history import remember
from .ocr import ocr_args
from .notifications import send
from . import toast


def png_bytes(pixbuf):
    _, payload = pixbuf.save_to_bufferv("png", [], [])
    return payload


def save_capture(payload):
    pictures = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
    folder = (Path(pictures) if pictures else Path.home() / "Pictures") / "MintPower"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(prefix=datetime.now().strftime("Screenshot-%Y%m%d-%H%M%S-"),
                                     suffix=".png", dir=folder, delete=False) as handle:
        path = Path(handle.name)
        try:
            handle.write(payload)
            handle.flush()
        except OSError:
            path.unlink(missing_ok=True)
            raise
    try:
        remember("screenshots", path)
    except OSError:
        pass
    return path


def clipboard_program():
    executable = shutil.which("xclip")
    if executable:
        return executable
    private = Path(__file__).resolve().parents[1] / ".local-tools/clipboard/usr/bin/xclip"
    return str(private) if private.is_file() else None


def communicate(arguments, data, callback):
    try:
        process = Gio.Subprocess.new(arguments, Gio.SubprocessFlags.STDIN_PIPE |
                                     Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
    except GLib.Error as error:
        callback(False, b"", error.message)
        return

    def complete(child, result):
        try:
            _, out, err = child.communicate_finish(result)
            callback(child.get_successful(), out.get_data(), err.get_data().decode("utf-8", errors="replace").strip())
        except GLib.Error as error:
            callback(False, b"", error.message)

    process.communicate_async(GLib.Bytes.new(data), None, complete)


def copy_bytes(app, mime, data, image, callback):
    executable = clipboard_program()

    def fallback():
        # Keep the Gtk owner alive until another app claims the clipboard.
        clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        if image is None:
            clip.set_text(data.decode("utf-8", errors="replace"), -1)
        else:
            clip.set_image(image)
        clip.get_display().sync()
        from .paste_x11 import selection_owner
        own = selection_owner()
        if own:
            app.hold()

            def changed(*_):
                def release():
                    if selection_owner() != own:
                        clip.disconnect(handler)
                        app.release()
                    return GLib.SOURCE_REMOVE
                GLib.idle_add(release)

            handler = clip.connect("owner-change", changed)
        clip.store()
        callback()

    if not executable:
        fallback()
        return

    def done(process, result):
        try:
            process.communicate_finish(result)
            if process.get_successful():
                callback()
                return
        except GLib.Error:
            pass
        fallback()

    try:
        # Silence stdout/stderr so the background selection owner cannot keep a pipe open.
        process = Gio.Subprocess.new(
            [executable, "-selection", "clipboard", "-target", mime, "-silent", "-i"],
            Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE,
        )
        process.communicate_async(GLib.Bytes.new(data), None, done)
    except GLib.Error:
        fallback()


def quick_capture(app, image, use_ocr=False, after=None, anchor=None):
    app.hold()

    def finish():
        try:
            if after:
                after()
        finally:
            app.release()

    try:
        payload = png_bytes(image)
    except GLib.Error as error:
        send("Screenshot failed", error.message, "dialog-error-symbolic", app)
        finish()
        return
    if use_ocr:
        args = ocr_args("stdin")
        if not args:
            toast.show("OCR unavailable", anchor, app)
            finish()
            return

        def extracted(ok, output, error):
            value = output.decode("utf-8", errors="replace").strip()
            if not ok or not value:
                toast.show("OCR failed" if not ok else "No text found", anchor, app)
                finish()
                return

            def copied():
                toast.show("Text copied", anchor, app)
                finish()

            copy_bytes(app, "UTF8_STRING", value.encode(), None, copied)

        communicate(args, payload, extracted)
        return

    try:
        path = save_capture(payload)
        title, message = "Screenshot saved and copied", str(path)
    except OSError as error:
        title, message = "Screenshot copied", f"Could not save the image: {error.strerror or error}"

    def copied():
        send(title, message, "camera-photo-symbolic", app)
        finish()

    copy_bytes(app, "image/png", payload, image, copied)
