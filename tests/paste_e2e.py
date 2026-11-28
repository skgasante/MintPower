"""Exercise actual X11 clicks, window focus return and clipboard paste."""

import ctypes as C
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mintpower.app import Application, Gdk, GLib, Gtk, paste_x11
from gi.repository import GdkPixbuf

standalone = sys.argv[1:] == ["emoji"]
app = Application("emoji" if standalone else "clipboard")
failure = []
verified = []
terminal = fixture = replacement = None


def descendants(widget):
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from descendants(child)


def wait(predicate, step, description):
    deadline = time.monotonic() + 4

    def check():
        try:
            if predicate():
                step()
                return GLib.SOURCE_REMOVE
            if time.monotonic() >= deadline:
                raise AssertionError(description)
        except Exception as error:
            failure.append(error)
            app.quit()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    GLib.timeout_add(45, check)


def mouse_click(widget):
    window = widget.get_toplevel()
    if not standalone and not window.is_active():
        raise AssertionError("MintPower did not receive focus before its item was clicked")
    handle = window.get_window()
    _, root_x, root_y = handle.get_origin()
    x, y = widget.translate_coordinates(window, widget.get_allocated_width() // 2,
                                        widget.get_allocated_height() // 2)
    mouse_at(root_x + x, root_y + y)


def mouse_at(x, y):
    x11, xtst = paste_x11.api()
    xtst.XTestFakeMotionEvent.argtypes = (C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_ulong)
    xtst.XTestFakeMotionEvent.restype = C.c_int
    xtst.XTestFakeButtonEvent.argtypes = (C.c_void_p, C.c_uint, C.c_int, C.c_ulong)
    xtst.XTestFakeButtonEvent.restype = C.c_int
    display = x11.XOpenDisplay(None)
    assert display
    try:
        xtst.XTestFakeMotionEvent(display, -1, x, y, 0)
        xtst.XTestFakeButtonEvent(display, 1, 1, 0)
        xtst.XTestFakeButtonEvent(display, 1, 0, 0)
    finally:
        x11.XCloseDisplay(display)


def open_picker(click):
    app.activate()
    first = app.picker_window
    app.activate()
    assert app.picker_window is first and len(app.get_windows()) == 1
    wait(lambda: bool(app.get_active_window() and app.get_active_window().is_active()),
         click, "Picker failed to take focus")


def click_text_row(pinned=False):
    panel = app.get_active_window()
    row = next(widget for widget in descendants(panel) if isinstance(widget, Gtk.ListBoxRow)
               and getattr(getattr(widget, "item", None), "value", None) == test_text)
    if not pinned:
        pin = next(widget for widget in descendants(row) if isinstance(widget, Gtk.Button)
                   and widget.get_accessible().get_name() == "Pin item")
        mouse_click(pin)
        wait(lambda: row.item.pinned and app.picker_window is panel, lambda: click_text_row(True),
             "Clicking the row pin did not pin the item and keep history open")
        return
    mouse_click(row)
    wait(lambda: target_text() == test_text, assert_text, "Clicking history did not paste into the text field")

def click_emoji(glyph="😀"):
    panel = app.get_active_window()
    tile = next(widget for widget in descendants(panel)
                if isinstance(widget, Gtk.Button) and widget.get_mapped() and widget.get_label() == glyph)
    mouse_click(tile)


def target_text():
    path = target_output.with_suffix(".text")
    return path.read_text() if path.exists() else ""


def assert_text():
    assert not app.get_windows(), "Clipboard history stayed open after a paste"
    verified.append("History row pasted into a separate GTK application and the picker closed")
    image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 413, 257)
    image.fill(0x17ADC7FF)
    Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_image(image)
    wait(lambda: any(item.kind == "image" for item in app.clipboard_monitor.history.items),
         lambda: open_picker(click_image), "Clipboard monitor did not capture the synthetic image")


def click_image():
    panel = app.get_active_window()
    row = next(widget for widget in descendants(panel) if isinstance(widget, Gtk.ListBoxRow)
               and getattr(getattr(widget, "item", None), "kind", None) == "image")
    mouse_click(row)
    result = target_output.with_suffix(".png")
    wait(lambda: result.is_file() and result.stat().st_size > 0, check_image, "Image paste did not reach the receiver")


def check_image():
    data = GdkPixbuf.Pixbuf.new_from_file(str(target_output.with_suffix(".png")))
    assert (data.get_width(), data.get_height()) == (413, 257)
    assert data.get_pixels()[:3] == b"\x17\xad\xc7"
    assert not app.get_windows(), "Clipboard history stayed open after an image paste"
    verified.append("History image pasted with its original size and pixel values and the picker closed")
    global replacement
    replacement = subprocess.Popen([sys.executable, str(Path(__file__).with_name("paste_fixture.py")),
                                    str(replacement_output)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait(lambda: replacement_output.with_suffix(".xid").exists(), assert_focus_guard,
         "Alternate text window did not start")


def assert_focus_guard():
    global replacement_id
    replacement_id = int(replacement_output.with_suffix(".xid").read_text())
    wait(lambda: paste_x11.active_window() == replacement_id, check_no_paste, "Alternate text window did not focus")


def check_no_paste():
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clipboard.set_text("must not be sent", -1)
    clipboard.get_display().sync()
    paste_x11.schedule(target_id, None, paste_x11.selection_owner())
    GLib.timeout_add(800, after_focus_guard)


def after_focus_guard():
    try:
        assert not replacement_output.with_suffix(".text").exists(), "Clipboard pasted into a different application"
        verified.append("Focus guard left the other text field untouched")
        if shutil.which("tilix"):
            test_tilix()
        else:
            app.quit()
    except Exception as error:
        failure.append(error)
        app.quit()
    return GLib.SOURCE_REMOVE


def test_tilix():
    global terminal
    # Use a fresh local terminal with a fixed synthetic command. Nothing from clipboard
    # history is executed. The program only reads one line and saves it privately.
    command = "IFS= read -r line; printf '%s' \"$line\" > " + shlex.quote(str(terminal_output))
    terminal = subprocess.Popen(["tilix", "--new-process", "--title=MintPowerPasteFixture",
                                 "--command=" + shlex.join(["/bin/sh", "-c", command])],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait(lambda: bool(paste_x11.active_window() not in (None, target_id, replacement_id)),
         lambda: open_picker(pick_text_into_tilix), "Tilix did not take focus")


def pick_text_into_tilix():
    panel = app.picker_window
    row = next(widget for widget in descendants(panel) if isinstance(widget, Gtk.ListBoxRow)
               and getattr(getattr(widget, "item", None), "value", None) == test_text)
    mouse_click(row)
    wait(lambda: not app.picker_window, wait_for_terminal_paste, "Picker did not close for Tilix")


def wait_for_terminal_paste():
    GLib.timeout_add(350, finish_terminal_line)


def finish_terminal_line():
    x11, xtst = paste_x11.api()
    display = x11.XOpenDisplay(None)
    try:
        code = x11.XKeysymToKeycode(display, x11.XStringToKeysym(b"Return"))
        xtst.XTestFakeKeyEvent(display, code, 1, 0)
        xtst.XTestFakeKeyEvent(display, code, 0, 0)
    finally:
        x11.XCloseDisplay(display)
    wait(terminal_output.exists, assert_terminal, "Tilix did not receive the synthetic line")
    return GLib.SOURCE_REMOVE


def assert_terminal():
    assert terminal_output.read_text() == test_text, "Tilix did not receive the history text"
    verified.append("Clipboard history row pasted inside real Tilix")
    app.quit()


def setup():
    global fixture
    fixture = subprocess.Popen([sys.executable, str(Path(__file__).with_name("paste_fixture.py")),
                                str(target_output)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait(lambda: target_output.with_suffix(".xid").exists(), prepare_target, "Test text window did not start")
    return GLib.SOURCE_REMOVE


def prepare_target():
    global target_id
    target_id = int(target_output.with_suffix(".xid").read_text())
    wait(lambda: paste_x11.active_window() == target_id, prepare_clipboard, "Test text window did not focus")


def prepare_clipboard():
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clipboard.set_text(test_text, -1)
    wait(lambda: any(item.value == test_text for item in app.clipboard_monitor.history.items),
         lambda: open_picker(click_text_row), "Clipboard monitor did not capture the test text")


def launch_fixture_before_picker():
    global fixture, target_id
    fixture = subprocess.Popen([sys.executable, str(Path(__file__).with_name("paste_fixture.py")),
                                str(target_output)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    until = time.monotonic() + 4
    while time.monotonic() < until:
        path = target_output.with_suffix(".xid")
        if path.exists() and path.read_text():
            target_id = int(path.read_text())
            if paste_x11.active_window() == target_id:
                return
        time.sleep(.05)
    raise AssertionError("The standalone emoji test receiver never took focus")


def start_repeated_pick():
    def first():
        click_emoji("😀")
        wait(lambda: target_text() == "😀", second, "First emoji did not reach the text target")

    def second():
        window = app.picker_window
        assert window and window.get_visible()
        assert paste_x11.active_window() == target_id
        app.activate()
        assert app.picker_window is window and len(app.get_windows()) == 1
        wait(window.is_active, choose_second, "Reopened picker did not receive focus")

    def choose_second():
        click_emoji("😂")
        wait(lambda: target_text() == "😀😂", finished, "Second emoji did not reach the same text target")

    def finished():
        from unittest.mock import patch

        window = app.picker_window
        app.activate()
        popovers = []
        original = Gtk.Popover.new

        def capture(relative):
            popup = original(relative)
            popovers.append(popup)
            return popup

        def open_palette():
            app.clipboard_search.set_text("waving hand")
            GLib.timeout_add(300, click_base)

        def click_base():
            patcher = patch("mintpower.clipboard_hub.Gtk.Popover.new", side_effect=capture)
            patcher.start()
            click_emoji("👋")

            def choose_variant():
                patcher.stop()
                assert target_text() == "😀😂"
                tile = next(widget for widget in descendants(popovers[0])
                            if isinstance(widget, Gtk.Button) and widget.get_label() == "👋🏾")
                mouse_click(tile)
                wait(lambda: target_text() == "😀😂👋🏾", verify_tone, "Selected skin tone did not paste")

            wait(lambda: popovers and popovers[0].get_mapped(), choose_variant, "Skin-tone chooser did not open")
            return GLib.SOURCE_REMOVE

        wait(window.is_active, open_palette, "Picker did not refocus before the skin-tone test")

    def verify_tone():
        assert app.get_active_window() and app.get_active_window().get_visible()
        assert paste_x11.active_window() == target_id
        verified.append("Repeated emoji and the chosen skin-tone variant pasted into the same app")
        window = app.picker_window
        area = window.get_display().get_monitor_at_window(window.get_window()).get_geometry()
        x, y = window.get_position()
        width, height = window.get_size()
        point = next((px, py) for px, py in ((area.x + 12, area.y + 12),
                                            (area.x + area.width - 12, area.y + area.height - 12))
                     if not (x <= px < x + width and y <= py < y + height))
        app.hold()
        mouse_at(*point)

        def dismissed():
            verified.append("An outside mouse click dismissed the picker after focus had already returned")
            app.release()
            app.quit()

        wait(lambda: app.picker_window is None, dismissed, "Outside click did not dismiss the emoji picker")

    wait(lambda: bool(app.get_active_window() and app.get_active_window().is_active()),
         first, "Standalone emoji picker failed to get focus")
    return GLib.SOURCE_REMOVE


test_text = "MintPower pasted this text"
with tempfile.TemporaryDirectory() as directory:
    terminal_output = Path(directory) / "terminal-output"
    target_output = Path(directory) / "gtk-output"
    replacement_output = Path(directory) / "other-output"
    if standalone:
        launch_fixture_before_picker()
        GLib.timeout_add(200, start_repeated_pick)
        app.run(["mintpower-paste-test"])
    else:
        GLib.timeout_add(200, setup)
        app.run(["mintpower-paste-test", "monitor"])
    for process in (terminal, fixture, replacement):
        if process is not None and process.poll() is None:
            process.terminate()
            process.wait(timeout=3)
if failure:
    raise failure[0]
assert len(verified) >= (1 if standalone else 4)
for line in verified:
    print(line)
