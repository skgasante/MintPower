"""Exercise real draw/drag/clipboard handling on a synthetic desktop."""

from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mintpower.app import Gdk, GLib, Gtk, snipper
from mintpower.ocr import ocr_args


output = Path(sys.argv[1]) if len(sys.argv) > 1 else None
app = Gtk.Application(application_id="org.mintpower.CaptureTest")
errors = []
mode = sys.argv[2] if len(sys.argv) > 2 else "studio"
direct_ocr = mode == "direct-ocr"


def preview(filename):
    if output:
        root = Gdk.Screen.get_default().get_root_window()
        image = Gdk.pixbuf_get_from_window(root, 0, 0, root.get_width(), root.get_height())
        image.savev(str(output / filename), "png", [], [])


def capture():
    snipper.open_snipper(app, studio=mode == "studio")
    GLib.timeout_add(500, drag)
    return False


def drag():
    try:
        preview("capture-overlay.png")
        overlay = next(window for window in app.get_windows() if window.get_title() == "MintPower Capture")
        layer = overlay.get_child()
        canvas = layer.get_child()
        if direct_ocr:
            next(widget for widget in descendants(layer)
                 if isinstance(widget, Gtk.ToggleButton) and widget.get_accessible().get_name() == "OCR Text").clicked()
        for kind, signal, x, y in (
            (Gdk.EventType.BUTTON_PRESS, "button-press-event", 35, 75),
            (Gdk.EventType.MOTION_NOTIFY, "motion-notify-event", 675, 376),
            (Gdk.EventType.BUTTON_RELEASE, "button-release-event", 675, 376),
        ):
            event = Gdk.Event.new(kind)
            event.x, event.y = x, y
            if kind != Gdk.EventType.MOTION_NOTIFY:
                event.button = 1
            canvas.emit(signal, event)
        GLib.timeout_add(400, verify if mode == "studio" else verify_quick)
    except Exception as error:
        errors.append(error)
        app.quit()
    return False


def verify_quick():
    try:
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        assert not any((window.get_title() or "").startswith("Screen Studio") for window in app.get_windows())
        if direct_ocr:
            result = clipboard.wait_for_text()
            if not result or "MINTPOWER 123" not in result:
                return GLib.SOURCE_CONTINUE
            assert not list(pictures.glob("MintPower/*.png"))
            local = [window for window in Gtk.Window.list_toplevels()
                     if window.get_visible() and isinstance(window.get_child(), Gtk.Label)
                     and window.get_child().get_text() == "Text copied"]
            if not local:
                return GLib.SOURCE_CONTINUE
            x, y = local[0].get_position()
            assert 35 <= x <= 55 and 376 <= y <= 397, (x, y)
            print("Quick OCR copied MINTPOWER 123 and showed a small toast next to the selection.")
        else:
            image = clipboard.wait_for_image()
            if image is None:
                return GLib.SOURCE_CONTINUE
            assert (image.get_width(), image.get_height()) == (640, 301)
            captures = list(pictures.glob("MintPower/*.png"))
            assert len(captures) == 1 and captures[0].read_bytes().startswith(b"\x89PNG")
            print("Quick snip saved and copied a 640 × 301 PNG with no Studio window.")
        app.quit()
    except Exception as error:
        errors.append(error)
        app.quit()
    return GLib.SOURCE_REMOVE


def verify():
    try:
        preview("capture-review.png")
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        image = clipboard.wait_for_image()
        assert image is not None
        assert (image.get_width(), image.get_height()) == (640, 301)
        if ocr_args("/tmp/probe.png"):
            review = next(window for window in app.get_windows()
                          if (window.get_title() or "").startswith("Screen Studio"))
            controls = review.get_child().get_children()[0].get_children()
            if not direct_ocr:
                trigger = next(widget for widget in controls if widget.get_accessible().get_name() == "OCR Text")
                trigger.clicked()
            GLib.timeout_add(50, verify_text)
        else:
            print("Visual X11 drag and 640 × 301 image clipboard passed. OCR engine unavailable.")
            app.quit()
    except Exception as error:
        errors.append(error)
        app.quit()
    return False


def descendants(widget):
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from descendants(child)


def verify_text():
    review = next(window for window in app.get_windows() if (window.get_title() or "").startswith("Screen Studio"))
    copy_button = next(widget for widget in descendants(review)
                       if isinstance(widget, Gtk.Button) and widget.get_accessible().get_name() == "Copy text")
    if not copy_button.get_sensitive():
        return GLib.SOURCE_CONTINUE
    try:
        preview("capture-ocr.png")
        copy_button.clicked()
        GLib.idle_add(verify_ocr_clipboard)
    except Exception as error:
        errors.append(error)
        app.quit()
    return GLib.SOURCE_REMOVE


def verify_ocr_clipboard():
    try:
        captured = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text()
        assert captured and "MINTPOWER 123" in captured, captured
        print("Visual X11 drag, 640 × 301 image clipboard, embedded OCR results, and Copy text passed.")
    except Exception as error:
        errors.append(error)
    finally:
        app.quit()
    return GLib.SOURCE_REMOVE


def setup(*_):
    background = Gtk.ApplicationWindow(application=app, title="Synthetic visual capture sample")
    background.move(0, 0)
    background.set_default_size(900, 660)
    css = Gtk.CssProvider()
    css.load_from_data(b"window {background-color: #faf7ef;} label {color: #182735;}")
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    base = Gtk.Fixed()
    scene = Gtk.Label()
    scene.set_markup('<span size="24000" foreground="#204e5f">SCREEN CAPTURE TEST</span>\n\n'
                     '<span size="43000" weight="bold">MINTPOWER 123</span>\n\n'
                     '<span size="15000">Synthetic text for local recognition</span>')
    scene.set_xalign(0)
    base.put(scene, 60, 120)
    background.add(base)
    background.show_all()
    GLib.timeout_add(600, capture)


app.connect("activate", setup)
GLib.timeout_add_seconds(10, lambda: (errors.append(RuntimeError("Capture test timed out")), app.quit(), False)[-1])
with tempfile.TemporaryDirectory() as directory:
    pictures = Path(directory)
    with patch("mintpower.capture_output.GLib.get_user_special_dir", return_value=directory):
        app.run(["mintpower-capture-test"])
if errors:
    raise errors[0]
