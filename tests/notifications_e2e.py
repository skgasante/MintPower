"""Exercise screenshot and recording notifications on a private D-Bus."""

from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mintpower.app import Gdk, Gio, GLib, Gtk
from mintpower import capture_output, desktop
from gi.repository import GdkPixbuf

interface = Gio.DBusNodeInfo.new_for_xml("""
<node><interface name="org.freedesktop.Notifications"><method name="Notify">
<arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/>
<arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/>
</method></interface></node>
""")
notices = []
errors = []
app = Gtk.Application(application_id="org.mintpower.NotificationTest")
connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)


def notify(connection, sender, path, interface, method, params, invocation):
    name, _, icon, title, body, *_ = params.unpack()
    notices.append((name, icon, title, body))
    invocation.return_value(GLib.Variant("(u)", (len(notices),)))


connection.register_object("/org/freedesktop/Notifications", interface.interfaces[0], notify, None, None)
reply = connection.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                             "RequestName", GLib.Variant("(su)", ("org.freedesktop.Notifications", 0)),
                             GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 1500, None)
assert reply.unpack() == (1,)


def descendants(widget):
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from descendants(child)


def setup(*_):
    window = Gtk.ApplicationWindow(application=app, title="Notification fixture")
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    window.add(box)
    desktop.recording(app, window, box)
    window.show_all()
    data = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 234, 168)
    data.fill(0x41BD78FF)
    capture_output.quick_capture(app, data)
    controls = {widget.get_accessible().get_name(): widget for widget in descendants(box)
                if isinstance(widget, Gtk.Button)}
    gear = controls["Recording settings"]
    GLib.timeout_add(120, check_centre, window, controls, gear)


def check_centre(window, controls, gear):
    try:
        area = window.get_display().get_monitor_at_window(window.get_window()).get_workarea()
        x, y = window.get_position()
        width, height = window.get_size()
        assert abs(x + width / 2 - (area.x + area.width / 2)) <= 2, (x, width, area.width)
        assert abs(y - (area.y + 12)) <= 2, (y, height, area.height)
        gear.clicked()
        GLib.timeout_add(250, exercise, window, controls, gear, x, y, width, height, area)
    except AssertionError as error:
        errors.append(error)
        app.quit()
    return GLib.SOURCE_REMOVE


def exercise(window, controls, gear, x, y, width, height, area):
    try:
        dropdown = next(widget for widget in descendants(window) if isinstance(widget, Gtk.Revealer))
        assert dropdown.get_child_revealed()
        assert window.get_position() == (x, y), window.get_position()
        assert window.get_size()[1] > height
        assert y + window.get_size()[1] <= area.y + area.height, window.get_size()
        rate = next(widget for widget in descendants(dropdown) if isinstance(widget, Gtk.ComboBoxText)
                    and widget.get_active_id() == "15")
        event = Gdk.Event.new(Gdk.EventType.SCROLL)
        event.direction = Gdk.ScrollDirection.DOWN
        event.window = rate.get_window()
        event.set_device(rate.get_display().get_default_seat().get_pointer())
        assert rate.emit("scroll-event", event)
        assert rate.get_active_id() == "15"
        gear.clicked()
        print("Recorder centred on the monitor; the settings panel opened below and fit within the work area.")
        toolbar = controls["Record"].get_parent()
        assert [widget.get_accessible().get_name() for widget in toolbar.get_children()[:6]] == [
            "Record", "Microphone", "Device audio", "Transcription", "Screen video", "Keep audio with transcript"
        ]
        mic, audio, transcript, video = (controls[name] for name in
                                        ("Microphone", "Device audio", "Transcription", "Screen video"))
        keep = controls["Keep audio with transcript"]
        record = controls["Record"]
        assert video.get_active() and record.get_sensitive() and not keep.get_sensitive()
        assert not any(control.get_active() for control in (mic, audio, transcript))
        video.clicked()
        assert not record.get_sensitive()
        transcript.clicked()
        assert not record.get_sensitive()
        mic.clicked()
        audio.clicked()
        assert record.get_sensitive() and mic.get_active() and audio.get_active()
        assert keep.get_sensitive()
        for retain in (False, True):
            keep.set_active(retain)
            with patch("mintpower.recorder.audio_sources", return_value=[("fixture",)]) as sources, \
                 patch("mintpower.recorder.Recording") as recording:
                record.clicked()
                sources.assert_called_once_with(True, True)
                assert recording.call_args.args[0] == ("audio" if retain else "transcript")
                assert recording.call_args.args[5] == retain
                recording.call_args.args[-1]([], "", False)
        keep.set_active(False)
        assert audio.get_tooltip_text().endswith("On")
        mic.clicked()
        audio.clicked()
        transcript.clicked()
        video.clicked()
        assert record.get_sensitive() and audio.get_tooltip_text().endswith("Off")
    except AssertionError as error:
        errors.append(error)
        app.quit()
        return
    controls["Record"].clicked()
    GLib.timeout_add(1650, lambda: (controls["Stop"].clicked(), False)[1])
    GLib.timeout_add(100, verify, controls)


def verify(controls):
    titles = {notice[2] for notice in notices}
    if not {"Screenshot saved and copied", "Recording started", "Recording saved"} <= titles:
        return GLib.SOURCE_CONTINUE
    try:
        assert all(name == "MintPower" for name, *_ in notices)
        output, = Path(directory).glob("*.mkv")
        streams = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
                                           "-of", "csv=p=0", str(output)], text=True)
        assert streams.strip() == "video", streams
        controls["Record"].clicked()
        GLib.timeout_add(950, lambda: (controls["Close recorder"].clicked(), False)[1])
        GLib.timeout_add(100, verify_cancel, controls, output)
        print("A real PNG was saved and FFmpeg produced a valid recording.")
        print("Screenshot saved and copied, Recording started, and Recording saved reached the notification service.")
    except Exception as error:
        errors.append(error)
        app.quit()
    return GLib.SOURCE_REMOVE


def verify_cancel(controls, output):
    if not controls["Record"].get_sensitive():
        return GLib.SOURCE_CONTINUE
    try:
        assert list(Path(directory).glob("*.mkv")) == [output]
        assert list(Path(directory).glob(".mintpower-recording-*")) == []
        print("Cancel discarded the second capture and cleaned its staging directory.")
        window = controls["Record"].get_toplevel()
        widgets = list(descendants(window))
        dropdown = next(widget for widget in widgets if isinstance(widget, Gtk.Revealer))
        assert not dropdown.get_visible()
        for key, selected in (("15", "30"), ("txt", "md")):
            combo = next(widget for widget in widgets if isinstance(widget, Gtk.ComboBoxText)
                         and widget.get_active_id() == key)
            combo.set_active_id(selected)
        chooser = next(widget for widget in widgets if isinstance(widget, Gtk.FileChooserButton))
        chooser.set_filename(directory)
        chooser.emit("file-set")
        controls["Microphone"].clicked()
        controls["Transcription"].clicked()
        window.destroy()
        replacement = Gtk.ApplicationWindow(application=app)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        replacement.add(box)
        desktop.recording(app, replacement, box)
        widgets = list(descendants(replacement))
        values = {widget.get_active_id() for widget in widgets if isinstance(widget, Gtk.ComboBoxText)}
        assert {"30", "md"} <= values, values
        chooser = next(widget for widget in widgets if isinstance(widget, Gtk.FileChooserButton))
        assert chooser.get_filename() == directory
        restored = {widget.get_accessible().get_name(): widget.get_active() for widget in widgets
                    if isinstance(widget, Gtk.ToggleButton)}
        assert restored["Microphone"] and restored["Transcription"]
        print("Dropdown collapses fully, scrolling preserves selections, and recorder preferences reload.")
    except AssertionError as error:
        errors.append(error)
    app.quit()
    return GLib.SOURCE_REMOVE


with tempfile.TemporaryDirectory() as directory:
    app.connect("activate", setup)
    GLib.timeout_add_seconds(12, lambda: (errors.append(AssertionError(notices)), app.quit(), False)[-1])
    with patch("mintpower.capture_output.GLib.get_user_special_dir", return_value=directory), \
         patch("mintpower.recorder.default_folder", return_value=Path(directory)):
        app.run(["mintpower-notification-test"])
if errors:
    raise errors[0]
