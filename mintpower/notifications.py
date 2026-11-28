"""Native desktop notifications without exposing clipboard contents."""

from gi.repository import Gio, GLib


def send(title, body="", icon="dialog-information-symbolic", app=None, delivered=None):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error:
        return
    if app is not None:
        app.hold()

    def done(connection, result):
        try:
            receipt, = connection.call_finish(result).unpack()
            if delivered:
                delivered(receipt)
        except GLib.Error:
            if delivered:
                delivered(None)
        finally:
            if app is not None:
                app.release()

    bus.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
             "org.freedesktop.Notifications", "Notify",
             GLib.Variant("(susssasa{sv}i)", ("MintPower", 0, icon, title,
                                             GLib.markup_escape_text(body), [], {}, 3200)),
             GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NO_AUTO_START, 1500, None, done)
