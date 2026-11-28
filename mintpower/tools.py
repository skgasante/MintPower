"""On-demand desktop tools."""

import shutil
import tempfile
from pathlib import Path
import unicodedata

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

from .transforms import TRANSFORMS, convert_units, evaluate

SYMBOLS = {
    "Mathematics": "± ∓ × ÷ ≠ ≈ ≡ ≤ ≥ ∞ ∑ ∏ √ ∛ ∫ ∬ ∂ ∇ ∈ ∉ ∅ ∩ ∪ ⊂ ⊆ ∀ ∃ ⇒ ⇔ ⊕ ⊗ ℝ ℤ ℚ ℕ",
    "Greek": "α β γ δ ε ζ η θ ι κ λ μ ν ξ ο π ρ σ τ υ φ χ ψ ω Δ Θ Λ Ξ Π Σ Φ Ψ Ω",
    "Science": "° ℃ ℉ µ Å Ω ℏ ⌀",
    "Currency": "₵ $ € £ ¥ ₹ ₦ ₿ ¢ ₩ ₱",
    "Fractions": "½ ⅓ ⅔ ¼ ¾ ⅕ ⅖ ⅗ ⅘ ⅙ ⅚ ⅛ ⅜ ⅝ ⅞",
    "Arrows": "← ↑ → ↓ ↔ ↕ ↖ ↗ ↘ ↙ ↵ ⇒ ⇐ ⇑ ⇓ ⇔",
    "Superscript and subscript": "⁰ ¹ ² ³ ⁴ ⁵ ⁶ ⁷ ⁸ ⁹ ⁺ ⁻ ⁼ ₀ ₁ ₂ ₃ ₄ ₅ ₆ ₇ ₈ ₉ ₊ ₋ ₌",
    "Punctuation": "– — … • ‣ § ¶ « » “ ” ‘ ’ ¿ ¡ © ® ™",
    "Emoji": "😀 😂 🙂 🙌 👍 👍🏻 👍🏿 ❤️ 🎉 ✨ 🔥 ✅ ❌ 📌 💡 👩‍💻 🚀 🇬🇭",
}


def text(value):
    return Gtk.Label(label=value, xalign=0, wrap=True)


def button(label, callback):
    item = Gtk.Button.new_with_mnemonic(label)
    item.connect("clicked", callback)
    return item


def copy(value, status):
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clipboard.set_text(value, -1)
    clipboard.store()
    status.set_text(f"Copied {value}")


def screen(app, window, box):
    from .history import remember, shelf
    status = text("Choose a capture mode. The MintPower panel hides during capture.")
    delay = Gtk.SpinButton.new_with_range(0, 30, 1)
    order = Gtk.Box(spacing=8)
    order.pack_start(text("Delay in seconds"), False, False, 0)
    order.pack_start(delay, False, False, 0)
    box.add(order)
    autosave = Gtk.CheckButton(label="Also save to Pictures/MintPower")
    alerts = Gtk.CheckButton(label="Show a desktop notification")
    box.add(autosave)
    box.add(alerts)

    image = None

    def save_image(_):
        dialog = Gtk.FileChooserDialog(title="Save screenshot", transient_for=window,
                                       action=Gtk.FileChooserAction.SAVE)
        dialog.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Save", Gtk.ResponseType.OK)
        dialog.set_current_name("Screenshot.png")
        dialog.set_do_overwrite_confirmation(True)
        try:
            if dialog.run() == Gtk.ResponseType.OK:
                filename = dialog.get_filename()
                image.savev(filename, "png", [], [])
                remember("screenshots", filename)
                update_shelf()
                status.set_text("Screenshot saved.")
        except (GLib.Error, OSError) as error:
            status.set_text(str(error))
        finally:
            dialog.destroy()

    save_button = button("_Save last screenshot", save_image)
    save_button.set_sensitive(False)

    def capture(_, command, delayed=False, copy_image=False):
        if not shutil.which(command[0]):
            status.set_text(f"{command[0]} is unavailable.")
            return
        window.hide()

        def start():
            nonlocal image
            if window.get_application() is None or window.in_destruction():
                return GLib.SOURCE_REMOVE
            temporary = None
            try:
                arguments = command
                if copy_image:
                    temporary = tempfile.TemporaryDirectory(prefix="mintpower-capture-")
                    output = str(Path(temporary.name) / "capture.png")
                    arguments = [*command, "-f", output]
                process = Gio.Subprocess.new(arguments, Gio.SubprocessFlags.STDERR_SILENCE)

                def finished(proc, result):
                    nonlocal image
                    try:
                        proc.wait_finish(result)
                        if window.get_application() is None:
                            return
                        if proc.get_successful() and copy_image:
                            image = GdkPixbuf.Pixbuf.new_from_file(output)
                            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
                            clipboard.set_image(image)
                            clipboard.store()
                            save_button.set_sensitive(True)
                            result = f"Copied {image.get_width()} × {image.get_height()} pixels."
                            if autosave.get_active():
                                pictures = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
                                folder = (Path(pictures) if pictures else Path.home() / "Pictures") / "MintPower"
                                try:
                                    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                                    with tempfile.NamedTemporaryFile(prefix="Screenshot-", suffix=".png",
                                                                     dir=folder, delete=False) as file:
                                        target = file.name
                                        try:
                                            _, data = image.save_to_bufferv("png", [], [])
                                            file.write(data)
                                        except (GLib.Error, OSError):
                                            Path(target).unlink(missing_ok=True)
                                            raise
                                    remember("screenshots", target)
                                    update_shelf()
                                    result += f" Saved {Path(target).name}."
                                except (OSError, GLib.Error) as error:
                                    result += f" Automatic save failed: {error}"
                            status.set_text(result)
                            if alerts.get_active():
                                notice = Gio.Notification.new("Screenshot copied")
                                notice.set_body(result)
                                scale = min(1, 160 / image.get_width(), 90 / image.get_height())
                                thumb = image.scale_simple(max(1, int(image.get_width() * scale)),
                                                           max(1, int(image.get_height() * scale)),
                                                           GdkPixbuf.InterpType.BILINEAR)
                                _, contents = thumb.save_to_bufferv("png", [], [])
                                notice.set_icon(Gio.BytesIcon.new(GLib.Bytes.new(contents)))
                                app.send_notification("screenshot", notice)
                        elif proc.get_successful():
                            status.set_text("Capture tool closed. Check the selected destination.")
                        else:
                            status.set_text("Capture cancelled or unavailable. Check the capture tool.")
                    except GLib.Error as error:
                        if window.get_application() is not None:
                            status.set_text(error.message)
                    finally:
                        if temporary is not None:
                            temporary.cleanup()
                        if window.get_application() is not None:
                            window.show()

                process.wait_async(None, finished)
            except (GLib.Error, OSError) as error:
                if temporary is not None:
                    temporary.cleanup()
                status.set_text(str(error))
                window.show()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(250 + (1000 * delay.get_value_as_int() if delayed else 0), start)

    def open_visual_snipper(_):
        import os
        from .snipper import open_snipper

        if os.environ.get("XDG_SESSION_TYPE") != "x11":
            capture(None, ["gnome-screenshot", "-a"], True, True)
            return
        window.hide()

        def start_visual():
            if window.get_application() is None:
                return GLib.SOURCE_REMOVE
            try:
                open_snipper(app, studio=True)
                window.destroy()
            except (ValueError, OSError, GLib.Error, ImportError) as error:
                status.set_text(str(error))
                window.present()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(250 + 1000 * delay.get_value_as_int(), start_visual)

    box.add(button("_Select and annotate with OCR", open_visual_snipper))
    box.add(button("Copy _full screen", lambda b: capture(b, ["gnome-screenshot"], True, True)))
    box.add(button("Copy active _window", lambda b: capture(b, ["gnome-screenshot", "-w"], True, True)))
    box.add(button("Screenshot _options", lambda b: capture(b, ["gnome-screenshot", "-i"])))
    box.add(save_button)
    box.add(status)
    update_shelf = shelf(box, "screenshots")


def symbols(app, window, box, on_choose=None):
    entry = Gtk.SearchEntry(placeholder_text="Search by character or Unicode name")
    category = Gtk.ComboBoxText()
    category.append_text("All categories")
    for name in SYMBOLS:
        category.append_text(name)
    category.set_active(0)
    rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, activate_on_single_click=True)
    scroll = Gtk.ScrolledWindow(min_content_height=260)
    scroll.add(rows)
    status = text("Select a row to copy the character.")

    def rebuild(*_):
        for row in rows.get_children():
            rows.remove(row)
        query = entry.get_text().casefold().strip()
        selected = category.get_active_text()
        seen = set()
        for name, values in SYMBOLS.items():
            if selected not in ("All categories", name):
                continue
            for value in values.split():
                description = " ".join(unicodedata.name(char, "") for char in value).strip()
                if value in seen or (query and query not in f"{value} {description} {name}".casefold()):
                    continue
                seen.add(value)
                row = Gtk.ListBoxRow()
                row.symbol = value
                content = text(f"{value}    {description.title()}")
                content.set_margin_top(7)
                content.set_margin_bottom(7)
                content.set_margin_start(8)
                row.add(content)
                rows.add(row)
        rows.show_all()

    rows.connect("row-activated", lambda _, row: on_choose(row.symbol) if on_choose else copy(row.symbol, status))
    entry.connect("search-changed", rebuild)
    category.connect("changed", rebuild)
    for widget in (entry, category, scroll, status):
        box.add(widget)

    rebuild()
    entry.grab_focus()


def colour(app, window, box):
    import colorsys

    status = text("Use the colour dialog’s eyedropper to sample the screen where supported.")
    picker = Gtk.ColorButton(title="Pick a colour", use_alpha=False)
    history = Gtk.ComboBoxText()
    history.set_sensitive(False)
    swatches = []

    def formats():
        rgba = picker.get_rgba()
        rgb = [round(255 * value) for value in (rgba.red, rgba.green, rgba.blue)]
        hue, lightness, saturation = colorsys.rgb_to_hls(rgba.red, rgba.green, rgba.blue)
        return (("#%02X%02X%02X" % tuple(rgb)), f"rgb({rgb[0]}, {rgb[1]}, {rgb[2]})",
                f"hsl({hue * 360:.0f}, {saturation:.0%}, {lightness:.0%})")

    def remember(_):
        code = formats()[0]
        if code in swatches:
            swatches.remove(code)
        swatches.insert(0, code)
        del swatches[12:]
        history.remove_all()
        for value in swatches:
            history.append_text(value)
        history.set_sensitive(True)
        history.set_active(0)

    def select(_):
        value = history.get_active_text()
        if value:
            rgba = Gdk.RGBA()
            rgba.parse(value)
            picker.set_rgba(rgba)

    picker.connect("color-set", remember)
    history.connect("changed", select)
    box.add(picker)
    box.add(text("Recent colours for this session"))
    box.add(history)
    for index, label in enumerate(("_HEX", "_RGB", "HS_L")):
        box.add(button(f"Copy {label}", lambda _, i=index: copy(formats()[i], status)))
    box.add(status)


def awake(app, window, box):
    status = text("Inactive. Closing this panel releases the inhibition.")
    duration = Gtk.ComboBoxText()
    for label in ("15 minutes", "30 minutes", "1 hour", "Until this panel closes"):
        duration.append_text(label)
    duration.set_active(0)
    cookie = timer = 0

    def call(method, parameters, result_type):
        connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        interface = "org.gnome.SessionManager"
        return connection.call_sync(
            interface, "/org/gnome/SessionManager", interface, method, parameters,
            GLib.VariantType.new(result_type), Gio.DBusCallFlags.NO_AUTO_START, 1500, None,
        ).unpack()

    def stop(*_):
        nonlocal cookie, timer
        if timer:
            GLib.source_remove(timer)
            timer = 0
        if cookie:
            try:
                call("Uninhibit", GLib.Variant("(u)", (cookie,)), "()")
            except GLib.Error as error:
                status.set_text(f"Could not release inhibition. Close the panel to disconnect: {error.message}")
                return
            cookie = 0
        status.set_text("Inactive. Closing this panel releases the inhibition.")
        start_button.set_sensitive(True)
        stop_button.set_sensitive(False)
        duration.set_sensitive(True)

    def timeout():
        nonlocal timer
        timer = 0
        stop()
        return GLib.SOURCE_REMOVE

    def start(_):
        nonlocal cookie, timer
        flags = int(Gtk.ApplicationInhibitFlags.SUSPEND | Gtk.ApplicationInhibitFlags.IDLE)
        try:
            cookie, = call("Inhibit", GLib.Variant("(susu)", (
                "MintPower", 0, "MintPower Awake session", flags,
            )), "(u)")
        except GLib.Error as error:
            status.set_text(f"The Cinnamon session could not start Awake: {error.message}")
            return
        minutes = (15, 30, 60, None)[duration.get_active()]
        if minutes:
            timer = GLib.timeout_add_seconds(minutes * 60, timeout)
        status.set_text(f"Active · {duration.get_active_text()}")
        start_button.set_sensitive(False)
        stop_button.set_sensitive(True)
        duration.set_sensitive(False)

    start_button = button("_Start Awake", start)
    stop_button = button("S_top Awake", stop)
    stop_button.set_sensitive(False)
    window.connect("destroy", stop)
    for widget in (duration, start_button, stop_button, status):
        box.add(widget)


def command(app, window, box):
    entry = Gtk.SearchEntry(placeholder_text="Find an application or system setting")
    entry.get_accessible().set_name("Find an application or system setting")
    rows = Gtk.ListBox(activate_on_single_click=True)
    scroll = Gtk.ScrolledWindow(min_content_height=270)
    scroll.add(rows)
    status = text("Press Enter to open the first result, or use the arrow keys to select a result.")
    catalog = sorted((item for item in Gio.AppInfo.get_all() if item.should_show()),
                     key=lambda item: item.get_display_name().casefold())

    def add_row(label_value, item=None, path=None):
        row = Gtk.ListBoxRow()
        row.application = item
        row.path = path
        label = text(label_value)
        label.set_margin_top(8)
        label.set_margin_bottom(8)
        label.set_margin_start(9)
        row.add(label)
        rows.add(row)

    def find_files(value):
        tool = shutil.which("plocate") or shutil.which("locate")
        if tool is None or len(value) < 2:
            status.set_text("Enter at least two characters. File search needs plocate.")
            return
        from .desktop import run
        status.set_text("Searching the local file index…")
        home = Path.home()

        def populate(ok, result):
            if not window.get_application() or not entry.get_text().strip().startswith("/") or entry.get_text().strip()[1:].strip() != value:
                return
            for filename in result.split("\0") if ok else ():
                path = Path(filename)
                if path.is_relative_to(home) and path.exists():
                    add_row(str(path.relative_to(home)), path=path)
            rows.show_all()
            status.set_text("Enter opens the selected file." if rows.get_children() else
                            "No indexed files found in your home directory.")

        run([tool, "-i", "-0", "-l", "100", "--", value], populate)

    def numeric(value):
        return convert_units(value[1:].strip()) if " to " in value or " in " in value else evaluate(value[1:].strip())

    def rebuild(*_):
        for row in rows.get_children():
            rows.remove(row)
        value = entry.get_text().strip()
        if value.startswith("="):
            try:
                status.set_text("Result: " + numeric(value) + " · Enter copies it")
            except ValueError as error:
                status.set_text(str(error))
            return
        if value.startswith("/"):
            find_files(value[1:].strip())
            return
        query = value.casefold().split()
        hits = []
        for item in catalog:
            name = item.get_display_name().casefold()
            description = (item.get_description() or "").casefold()
            if all(word in name or word in description for word in query):
                rank = 0 if name.startswith(" ".join(query)) else 1
                hits.append((rank, item))
        hits.sort(key=lambda hit: hit[0])
        for _, item in hits[:60]:
            add_row(item.get_display_name(), item=item)
        rows.show_all()
        status.set_text("Enter opens a result. Use = for maths or / for files." if hits else "No matching applications.")

    def launch(row):
        if row is None:
            return
        try:
            context = Gdk.Display.get_default().get_app_launch_context()
            if row.path is not None:
                kind, _ = Gio.content_type_guess(str(row.path), None)
                if row.path.is_file() and (row.path.stat().st_mode & 0o111 or Gio.content_type_can_be_executable(kind)):
                    status.set_text("Executable files cannot be opened from search.")
                    return
                launched = Gio.AppInfo.launch_default_for_uri(row.path.as_uri(), context)
            else:
                launched = row.application.launch([], context)
            if launched:
                window.close()
        except (GLib.Error, OSError) as error:
            status.set_text(str(error))

    def navigate(_, event):
        if event.keyval == Gdk.KEY_Down:
            first = rows.get_row_at_index(0)
            if first is not None:
                rows.select_row(first)
                first.grab_focus()
                return True
        return False

    rows.connect("row-activated", lambda _, row: launch(row))
    def activate(_):
        value = entry.get_text().strip()
        if value.startswith("="):
            try:
                copy(numeric(value), status)
            except ValueError as error:
                status.set_text(str(error))
        else:
            launch(rows.get_selected_row() or rows.get_row_at_index(0))

    entry.connect("activate", activate)
    entry.connect("search-changed", rebuild)
    entry.connect("key-press-event", navigate)
    box.add(entry)
    box.add(scroll)
    box.add(status)
    rebuild()
    entry.grab_focus()


def paste(app, window, box):
    options = Gtk.ComboBoxText()
    for label in TRANSFORMS:
        options.append_text(label)
    options.set_active(0)
    editor = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
    scroll = Gtk.ScrolledWindow(min_content_height=220)
    scroll.add(editor)
    status = text("Read clipboard text on demand or type into the editor.")
    buffer = editor.get_buffer()

    def load_text(_):
        def received(clipboard, value, unused):
            if not value:
                status.set_text("The clipboard does not contain text.")
            elif len(value) > 262144:
                status.set_text("Clipboard text is larger than 256 Ki characters.")
            else:
                buffer.set_text(value)
                status.set_text("Clipboard text loaded.")
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).request_text(received, None)

    def transform(_):
        value = buffer.get_text(*buffer.get_bounds(), True)
        if len(value) > 262144:
            status.set_text("Text is larger than 256 Ki characters.")
            return
        try:
            revised = TRANSFORMS[options.get_active_text()](value)
            if revised:
                buffer.set_text(revised)
                copy(revised, status)
                status.set_text("Result copied.")
            else:
                status.set_text("The result is empty.")
        except (ValueError, RecursionError) as error:
            status.set_text(str(error))

    for widget in (options, button("_Read clipboard", load_text), scroll, button("_Transform and copy", transform), status):
        box.add(widget)
