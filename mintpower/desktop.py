"""Optional desktop integrations that run only with their panel open."""

import os
from pathlib import Path
import re
import shutil
import stat

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

from .tools import button, copy, text
from .recorder import recording, recording_args


def run(arguments, done, stdin=False):
    flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
    if stdin:
        flags |= Gio.SubprocessFlags.STDIN_PIPE
    try:
        process = Gio.Subprocess.new(arguments, flags)
    except GLib.Error as error:
        done(False, error.message)
        return None

    def finished(child, result):
        try:
            _, output, errors = child.communicate_utf8_finish(result)
            success = child.get_successful()
            done(success, (output if success else errors or output).strip())
        except GLib.Error as error:
            done(False, error.message)

    process.communicate_utf8_async(None, None, finished)
    return process


def system(app, window, host):
    scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
    host.pack_start(scroll, True, True, 0)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=5)
    scroll.add(box)
    status = text("")
    report = Gtk.Label(xalign=0, yalign=0, selectable=True, wrap=True)
    report.set_max_width_chars(65)

    def refresh(*_):
        memory = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            memory[key] = int(value.split()[0])
        free = shutil.disk_usage(Path.home())
        lines = [
            f"Load average: {' / '.join(f'{value:.2f}' for value in os.getloadavg())}",
            f"Available memory: {memory['MemAvailable'] / 1048576:.1f} GiB",
            f"Free space in home: {free.free / 2**30:.1f} GiB",
        ]
        for item in sorted(Path("/sys/class/power_supply").glob("BAT*")):
            try:
                lines.append(f"Battery: {(item / 'capacity').read_text().strip()}% · {(item / 'status').read_text().strip()}")
                full, design = [int((item / key).read_text()) for key in ("energy_full", "energy_full_design")]
                if design:
                    lines.append(f"Battery health: {full / design:.0%} of design capacity")
            except (OSError, ValueError):
                continue
        for sensor in Path("/sys/class/hwmon").glob("hwmon*"):
            try:
                if (sensor / "name").read_text().strip() == "coretemp":
                    lines.append(f"CPU package: {int((sensor / 'temp1_input').read_text()) / 1000:.0f}°C")
            except (OSError, ValueError):
                continue
        report.set_text("\n".join(lines))

    def operation(_, arguments):
        status.set_text("Applying…")
        run(arguments, lambda ok, output: status.set_text(output or ("Applied." if ok else "Command failed.")))

    box.add(report)
    box.add(button("_Refresh hardware", refresh))
    audio = Gtk.Box(spacing=8)
    for label, value in (("Volume −", "5%-"), ("Volume +", "5%+")):
        control = button(label, lambda widget, step=value: operation(
            widget, ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", step]
        ))
        control.set_sensitive(bool(shutil.which("wpctl")))
        audio.add(control)
    box.add(audio)
    for label, arguments in (
        ("_Mute or unmute output", ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]),
        ("Mute or unmute _microphone", ["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"]),
        ("Use _balanced profile", ["powerprofilesctl", "set", "balanced"]),
        ("Use _power saver", ["powerprofilesctl", "set", "power-saver"]),
        ("Open Cinnamon _sound settings", ["cinnamon-settings", "sound"]),
        ("Open Cinnamon _network settings", ["cinnamon-settings", "network"]),
    ):
        control = button(label, lambda widget, args=arguments: operation(widget, args))
        control.set_sensitive(bool(shutil.which(arguments[0])))
        box.add(control)
    box.add(button("Read _network status", lambda widget: operation(
        widget, ["nmcli", "-t", "-f", "TYPE,STATE", "device", "status"]
    )))
    box.add(button("Read _Bluetooth status", lambda widget: operation(widget, ["bluetoothctl", "show"])))
    def radio(label, tool, cases):
        if not shutil.which(tool):
            return
        controls = Gtk.Box(spacing=8)
        for word, enabled in (("On", "on"), ("Off", "off")):
            args = [tool, *cases, enabled]
            control = button(f"{label} {word}", lambda widget, args=args: operation(widget, args))
            controls.add(control)
        box.add(controls)

    radio("Wi-Fi", "nmcli", ["radio", "wifi"])
    radio("Bluetooth", "bluetoothctl", ["power"])

    def preference(label, schema_name, key, inverse=False):
        settings = Gio.Settings.new(schema_name)
        control = Gtk.CheckButton(label=label)
        settings.bind(key, control, "active",
                      Gio.SettingsBindFlags.INVERT_BOOLEAN if inverse else Gio.SettingsBindFlags.DEFAULT)
        box.add(control)

    preference("Night light", "org.cinnamon.settings-daemon.plugins.color", "night-light-enabled")
    preference("Do Not Disturb", "org.cinnamon.desktop.notifications", "display-notifications", True)

    backlights = sorted(Path("/sys/class/backlight").iterdir()) if Path("/sys/class/backlight").is_dir() else []
    if backlights:
        light = backlights[0]

        def brightness(widget, change):
            try:
                maximum = int((light / "max_brightness").read_text())
                current = int((light / "brightness").read_text())
                value = min(maximum, max(max(1, maximum // 20), current + change * max(1, maximum // 10)))
                operation(widget, ["gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
                          "--object-path", "/org/freedesktop/login1/session/self", "--method",
                          "org.freedesktop.login1.Session.SetBrightness", "backlight", light.name, str(value)])
            except (OSError, ValueError) as error:
                status.set_text(str(error))

        controls = Gtk.Box(spacing=8)
        controls.add(button("Brightness −", lambda widget: brightness(widget, -1)))
        controls.add(button("Brightness +", lambda widget: brightness(widget, 1)))
        box.add(controls)

    box.add(status)
    refresh()


def resized_image(path, maximum, kind):
    _, width, height = GdkPixbuf.Pixbuf.get_file_info(path)
    if not width or not height or width * height > 40000000:
        raise ValueError("Choose a supported raster image up to 40 megapixels.")
    image = GdkPixbuf.Pixbuf.new_from_file(path).apply_embedded_orientation()
    width, height = image.get_width(), image.get_height()
    scale = min(1.0, maximum / max(width, height))
    if scale < 1:
        image = image.scale_simple(max(1, round(width * scale)), max(1, round(height * scale)),
                                   GdkPixbuf.InterpType.BILINEAR)
    _, data = image.save_to_bufferv(kind, ["quality"] if kind == "jpeg" else [],
                                   ["85"] if kind == "jpeg" else [])
    return data


def files(app, window, box):
    picker = Gtk.FileChooserButton(title="Choose a local file", action=Gtk.FileChooserAction.OPEN, local_only=True)
    status = Gtk.Label(xalign=0, selectable=True, wrap=True, max_width_chars=65)

    def selected(_):
        path = picker.get_filename()
        if not path:
            return
        info = Path(path).stat()
        kind, _ = Gio.content_type_guess(path, None)
        status.set_text(f"{info.st_size:,} bytes · {Gio.content_type_get_description(kind)}")

    def checksum(_):
        path = picker.get_filename()
        if not path or not stat.S_ISREG(Path(path).stat().st_mode):
            return
        status.set_text("Calculating SHA-256…")
        run(["sha256sum", "--", path], lambda ok, output: status.set_text(output if not ok else output.split()[0]))

    def preview(_):
        path = picker.get_filename()
        if not path:
            return
        kind, _ = Gio.content_type_guess(path, None)
        allowed = {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp",
                   "text/plain", "text/markdown"}
        if kind not in allowed and not kind.startswith(("audio/", "video/")):
            status.set_text("This file type is outside MintPower’s preview allowlist.")
            return
        if os.environ.get("XDG_SESSION_TYPE") != "x11":
            status.set_text("This Nemo Preview integration needs an X11 parent window.")
            return
        from gi.repository import GdkX11
        xid = GdkX11.X11Window.get_xid(window.get_window())
        run(["gdbus", "call", "--session", "--dest", "org.nemo.Preview", "--object-path",
             "/org/nemo/Preview", "--method", "org.nemo.Preview.ShowFile", Path(path).as_uri(),
             str(xid if xid < 2**31 else xid - 2**32), "false"],
            lambda ok, output: status.set_text("Preview requested." if ok else output))

    def convert(_):
        path = picker.get_filename()
        if not path or not Path(path).is_file():
            status.set_text("Choose a regular image file first.")
            return
        dialog = Gtk.FileChooserDialog(title="Export an image copy", transient_for=window,
                                       action=Gtk.FileChooserAction.SAVE)
        dialog.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Export", Gtk.ResponseType.OK)
        dialog.set_current_name(f"{Path(path).stem}-copy.png")
        options = Gtk.Box(spacing=10)
        options.add(text("Maximum edge in pixels"))
        size = Gtk.SpinButton.new_with_range(32, 8192, 1)
        size.set_value(1920)
        options.add(size)
        options.show_all()
        dialog.set_extra_widget(options)
        try:
            if dialog.run() != Gtk.ResponseType.OK:
                return
            target = Path(dialog.get_filename())
            kind = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png"}.get(target.suffix.lower())
            if kind is None:
                raise ValueError("Use a .png, .jpg or .jpeg filename.")
            if target.exists():
                raise ValueError("Choose a new filename. Existing files are preserved.")
            data = resized_image(path, size.get_value_as_int(), kind)
            with target.open("xb") as output:
                output.write(data)
            status.set_text(f"Saved image copy ({len(data):,} bytes).")
        finally:
            dialog.destroy()

    def action(handler):
        def guarded(widget):
            try:
                handler(widget)
            except (OSError, ValueError, GLib.Error) as error:
                status.set_text(str(error))
        return guarded

    picker.connect("file-set", action(selected))
    box.add(picker)
    box.add(button("Copy _path", lambda _: copy(picker.get_filename(), status) if picker.get_filename() else None))
    box.add(button("Compute _SHA-256", action(checksum)))
    box.add(button("Open _preview", action(preview)))
    box.add(button("_Export resized image copy", action(convert)))
    box.add(status)


def windows(app, window, box):
    status = text("Choose another window from the list.")
    targets = Gtk.ComboBoxText()
    screen = Gdk.Display.get_default()
    if os.environ.get("XDG_SESSION_TYPE") != "x11" or not shutil.which("wmctrl"):
        box.add(text("Window layouts require wmctrl in an X11 Cinnamon session."))
        return
    owned = window.get_title()

    def refresh(*_):
        targets.remove_all()

        def populate(ok, result):
            if not ok:
                status.set_text(result)
                return
            for line in result.splitlines():
                fields = line.split(None, 3)
                if len(fields) == 4 and re.fullmatch(r"0x[0-9a-f]+", fields[0]) and fields[3] != owned:
                    targets.append(fields[0], fields[3])
            targets.set_active(0)

        run(["wmctrl", "-l"], populate)

    def tile(_, column, count):
        target = targets.get_active_id()
        if not target:
            return
        area = screen.get_monitor_at_window(window.get_window()).get_workarea()
        start, end = area.width * column // count, area.width * (column + 1) // count
        geometry = f"0,{area.x + start},{area.y},{end - start},{area.height}"

        def move(ok, output):
            if not ok:
                status.set_text(output)
                return
            GLib.timeout_add(120, apply)

        def apply():
            run(["wmctrl", "-ir", target, "-e", geometry],
                lambda ok, output: status.set_text("Layout requested." if ok else output))
            return GLib.SOURCE_REMOVE

        run(["wmctrl", "-ir", target, "-b", "remove,maximized_vert,maximized_horz"], move)

    def above(_):
        if targets.get_active_id():
            run(["wmctrl", "-ir", targets.get_active_id(), "-b", "toggle,above"],
                lambda ok, output: status.set_text("Always-on-top toggled." if ok else output))

    box.add(targets)
    box.add(button("_Refresh windows", refresh))
    for label, column, count in (("_Left half", 0, 2), ("_Right half", 1, 2),
                                 ("Left _third", 0, 3), ("_Middle third", 1, 3), ("Right thir_d", 2, 3)):
        box.add(button(label, lambda widget, c=column, n=count: tile(widget, c, n)))
    box.add(button("Toggle always on _top", above))
    box.add(status)
    refresh()
