"""An explicit sender for peers already paired in KDE Connect."""

from pathlib import Path
import re
import shutil

from gi.repository import Gio, GLib, Gtk

from .desktop import run
from .tools import button, text


def paired_devices(output):
    for line in output.splitlines():
        device, _, name = line.partition(" ")
        if name and re.fullmatch(r"[A-Za-z0-9_]+", device):
            yield device, name.strip()


def share(app, window, box):
    status = text("Use KDE Connect to pair the other device, then refresh this list.")
    devices = Gtk.ComboBoxText()
    chooser = Gtk.FileChooserButton(title="Choose a file to send", local_only=True)
    message = Gtk.Entry(placeholder_text="Text to send · paste explicitly if needed")
    active = Gio.Cancellable()
    window.connect("destroy", lambda *_: active.cancel())

    def refresh(_):
        def loaded(ok, output):
            if not window.get_application():
                return
            devices.remove_all()
            for device, name in paired_devices(output if ok else ""):
                devices.append(device, name)
            devices.set_active(0)
            status.set_text("Choose a paired peer." if devices.get_active_id() else "No paired, reachable devices found.")
        run(["kdeconnect-cli", "-a", "--id-name-only"], loaded)

    def send(_, method):
        device = devices.get_active_id()
        if not device:
            status.set_text("Select a paired device first.")
            return
        if method == "shareUrls":
            filename = chooser.get_filename()
            if not filename or not Path(filename).is_file():
                status.set_text("Select a regular file first.")
                return
            data = GLib.Variant("(as)", ([Path(filename).as_uri()],))
        else:
            value = message.get_text().strip()
            if not value:
                status.set_text("Enter text to send.")
                return
            data = GLib.Variant("(s)", (value,))
        dialog = Gtk.MessageDialog(transient_for=window, modal=True,
                                   message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.OK_CANCEL,
                                   text=f"Send to {devices.get_active_text()}?")
        try:
            if dialog.run() != Gtk.ResponseType.OK:
                return
        finally:
            dialog.destroy()

        def complete(connection, result):
            if not window.get_application():
                return
            try:
                connection.call_finish(result)
                status.set_text("KDE Connect accepted the share request.")
            except GLib.Error as error:
                status.set_text(error.message)

        bus = Gio.bus_get_sync(Gio.BusType.SESSION, active)
        bus.call("org.kde.kdeconnect", f"/modules/kdeconnect/devices/{device}/share",
                 "org.kde.kdeconnect.device.share", method, data, None, Gio.DBusCallFlags.NONE,
                 5000, active, complete)

    if not shutil.which("kdeconnect-cli"):
        status.set_text("Install KDE Connect to share with paired Android or Linux devices.")
        box.add(status)
        return
    box.add(button("_Refresh paired devices", refresh))
    box.add(devices)
    box.add(chooser)
    box.add(button("Send _file", lambda widget: send(widget, "shareUrls")))
    box.add(message)
    box.add(button("Send _text", lambda widget: send(widget, "shareText")))
    box.add(status)
