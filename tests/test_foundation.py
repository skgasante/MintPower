import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mintpower.app import Application, Gtk, integration
from mintpower.config import MODULES, defaults, load, read, save, validate


def descendants(widget):
    yield widget
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from descendants(child)


class ConfigTest(unittest.TestCase):
    def test_round_trip_and_owner_only_file(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"XDG_CONFIG_HOME": root}):
            settings = defaults()
            self.assertEqual(load(), settings)
            settings["enabled"]["screen"] = False
            save(settings)
            path = Path(root) / "mintpower/settings.json"
            self.assertEqual(read(path), settings)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_invalid_settings(self):
        for value in ([], {"version": True}, {"version": 1, "enabled": {"screen": 1}}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate(value)


class DesktopTest(unittest.TestCase):
    def test_desktop_install_uninstall_preserves_other_files(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"XDG_DATA_HOME": root}):
            entry = integration.desktop_file()
            integration.sync_desktop()
            self.assertIn("Name=MintPower", entry.read_text())
            integration.sync_desktop(enabled=False)
            self.assertFalse(entry.exists())
            entry.write_text("someone else's file")
            with self.assertRaises(ValueError):
                integration.sync_desktop(enabled=False)
            self.assertEqual(entry.read_text(), "someone else's file")

    def test_shortcut_conflict_and_cleanup(self):
        before = integration.Gio.Settings.new(integration.BASE).get_strv("custom-list")
        self.assertTrue(list(integration.conflicts("<Alt>space")))
        with self.assertRaisesRegex(ValueError, "already in use"):
            integration.set_shortcut("<Alt>space")
        integration.set_shortcut("<Super><Shift>m")
        self.assertTrue(integration.current())
        integration.set_shortcut("")
        self.assertEqual(integration.Gio.Settings.new(integration.BASE).get_strv("custom-list"), before)


    def test_module_shortcut_conflicts_preserve_the_first_owner(self):
        integration.set_shortcut("<Super>z", "windows")
        try:
            self.assertTrue(integration.current("windows"))
            with self.assertRaisesRegex(ValueError, "Window Layouts"):
                integration.set_shortcut("<Super>z", "voice")
            self.assertFalse(integration.current("voice"))
        finally:
            integration.set_shortcut("", "windows")


    def test_automatic_shortcuts_preserve_conflicts_and_restore(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "XDG_CURRENT_DESKTOP": "X-Cinnamon", "XDG_SESSION_TYPE": "x11", "XDG_CONFIG_HOME": directory,
        }), patch.object(integration.os, "geteuid", return_value=1000), \
                patch.object(integration, "clipboard_running", return_value=False), \
                patch.object(integration, "start_clipboard") as start:
            integration.set_shortcut("<Super>v", "symbols")
            native_menu = integration.Gio.Settings.new(integration.WM).get_strv(integration.WINDOW_MENU)
            try:
                integration.setup_session()
                self.assertFalse(integration.current("clipboard"))
                self.assertEqual(integration.current("symbols"), integration.canonical("<Super>v"))
                self.assertEqual(integration.current("emoji"), integration.canonical("<Super>period"))
                self.assertEqual(integration.current("screen"), integration.canonical("<Super><Shift>s"))
                self.assertEqual(integration.current("command"), integration.canonical("<Super>Return"))
                self.assertEqual(integration.Gio.Settings.new(integration.WM).get_strv(integration.WINDOW_MENU),
                                 native_menu)
                start.assert_not_called()
                integration.set_shortcut("<Super><Shift>period", "emoji")
                integration.restore_session_shortcuts()
                self.assertEqual(integration.current("emoji"), integration.canonical("<Super><Shift>period"))
                self.assertFalse(integration.current("screen"))
                integration.set_shortcut("", "symbols")
                integration.setup_session()
                self.assertFalse(integration.current("clipboard"))
                integration.setup_session(restore_defaults=True)
                self.assertEqual(integration.current("clipboard"), integration.canonical("<Super>v"))
                start.assert_called_once()
            finally:
                integration.restore_session_shortcuts()
                for module in ("symbols", "emoji"):
                    if integration.current(module):
                        integration.set_shortcut("", module)


class PanelTest(unittest.TestCase):
    def run_panel(self, module, inspect):
        from gi.repository import GLib
        app = Application(module)
        failures = []

        def check():
            try:
                window = app.get_active_window()
                self.assertIsNotNone(window)
                inspect(window)
            except Exception as error:
                failures.append(error)
            finally:
                for remaining in app.get_windows():
                    remaining.destroy()
                app.quit()
            return GLib.SOURCE_REMOVE

        app.connect_after("activate", lambda *_: GLib.idle_add(check))
        self.assertEqual(app.run(["mintpower-test"]), 0)
        if failures:
            raise failures[0]

    def test_every_panel_and_settings_build_under_light_and_dark(self):
        for dark in (False, True):
            Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", dark)
            for module in (None, *MODULES):
                with self.subTest(module=module, dark=dark):
                    if module == "mouse":
                        def check_mouse(window):
                            buttons = [widget for widget in descendants(window) if isinstance(widget, Gtk.Button)]
                            self.assertTrue(any(control.get_accessible().get_name() == "Highlight pointer"
                                                and isinstance(control.get_child(), Gtk.Image) for control in buttons))

                        self.run_panel(module, check_mouse)
                    else:
                        minimum = 3 if module in ("share", "ollama") else 5
                        self.run_panel(module, lambda window: self.assertGreater(len(list(descendants(window))), minimum))

    def test_clipboard_thumbnails_pin_icons_and_restart(self):
        from base64 import b64decode
        from gi.repository import GdkPixbuf
        from mintpower.app import clipboard_hub

        def check(window):
            monitor = window.get_application().clipboard_monitor
            fixture = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 413, 257)
            fixture.fill(0x17ADC7FF)
            _, png = fixture.save_to_bufferv("png", [], [])
            gif = b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
            for kind, data in (("image", png), ("gif", gif)):
                monitor.store_image(kind, data, monitor.generation)
            monitor.got_text(None, "temporary text", monitor.generation)
            for row in [widget for widget in descendants(window) if hasattr(widget, "item")]:
                if row.item.kind in ("image", "gif"):
                    thumbnails = [widget for widget in descendants(row) if isinstance(widget, Gtk.Image)
                                  and widget.get_storage_type() == Gtk.ImageType.PIXBUF]
                    self.assertEqual(len(thumbnails), 1)
                    self.assertEqual(thumbnails[0].get_size_request()[1], 174)
                    if row.item.kind == "image":
                        self.assertGreater(thumbnails[0].get_pixbuf().get_width(), 300)
                    pin = next(widget for widget in descendants(row) if isinstance(widget, Gtk.Button)
                               and widget.get_accessible().get_name() == "Pin item")
                    self.assertIsInstance(pin.get_child(), Gtk.Image)
                    pin.clicked()
                    self.assertTrue(row.item.pinned)
                    self.assertIsNotNone(window.get_application())
            restarted = clipboard_hub.Monitor()
            try:
                self.assertEqual({item.kind for item in restarted.history.items}, {"image", "gif", "text"})
                self.assertIn("legacy pin", [item.value for item in restarted.history.items])
                self.assertTrue(all(item.pinned for item in restarted.history.items))
                entry = next(item for item in restarted.history.items if item.kind == "gif")
                self.assertTrue(restarted.set(entry))
                selection = restarted.clipboard.wait_for_contents(clipboard_hub.Gdk.Atom.intern("image/gif", False))
                self.assertEqual(selection.get_data(), gif)
            finally:
                restarted.close()

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_STATE_HOME": directory}):
            legacy = Path(directory) / "mintpower" / "clipboard-text.json"
            legacy.parent.mkdir()
            legacy.write_text('[{"value":"legacy pin","pinned":true},{"value":"legacy transient","pinned":false}]')
            self.run_panel("clipboard", check)
            self.assertFalse(legacy.exists())

    def test_emoji_search_and_recent_button(self):
        from mintpower.app import clipboard_hub

        def check(window):
            search = next(widget for widget in descendants(window) if isinstance(widget, Gtk.SearchEntry))
            self.assertFalse(any(isinstance(widget, Gtk.ComboBox) for widget in descendants(window)))
            search.set_text("100")
            search.emit("search-changed")
            emoji = next(widget for widget in descendants(window)
                         if isinstance(widget, Gtk.Button) and widget.get_mapped() and widget.get_label() == "💯")
            emoji.clicked()
            recents = next(widget for widget in descendants(window) if isinstance(widget, Gtk.Button)
                           and widget.get_accessible().get_name() == "Recent emojis")
            recents.clicked()
            self.assertEqual(search.get_text(), "")
            self.assertTrue(any(isinstance(widget, Gtk.Button) and widget.get_label() == "💯"
                                for widget in descendants(window)))
            window.destroy()

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_STATE_HOME": directory}):
            self.run_panel("emoji", check)
            self.assertIn("💯", clipboard_hub.EmojiUsage().emoji_usage)

    def test_emoji_categories_jump_within_one_list(self):
        from mintpower.app import GLib

        def check(window):
            widgets = list(descendants(window))
            headings = [widget.get_text() for widget in widgets if isinstance(widget, Gtk.Label)
                        and widget.get_style_context().has_class("emoji-section-heading")]
            self.assertEqual(headings[:4], ["Recent", "Frequently used", "Smileys & Emotion", "People & Body"])
            self.assertEqual(headings[-1], "Flags")
            scroller = next(widget for widget in widgets if isinstance(widget, Gtk.ScrolledWindow))
            adjustment = scroller.get_vadjustment()

            def jump(name):
                control = next(widget for widget in widgets if isinstance(widget, Gtk.RadioButton)
                               and widget.get_accessible().get_name() == name)
                control.clicked()
                context = GLib.MainContext.default()
                for _ in range(20):
                    if not context.iteration(False):
                        break

            jump("People and body")
            self.assertGreater(adjustment.get_value(), 100)
            jump("Recent emojis")
            self.assertEqual(adjustment.get_value(), 0)
            self.assertTrue(any(isinstance(widget, Gtk.Button) and widget.get_label() == "🏁"
                                for widget in descendants(scroller)))

        self.run_panel("emoji", check)

    def test_emoji_tone_chooser(self):
        from mintpower.app import clipboard_hub

        def check(window):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            picker = Gtk.Window()
            picker.add(box)
            usage = clipboard_hub.EmojiUsage()
            chosen = []
            clipboard_hub.emoji_panel(usage, box, chosen.append)
            picker.show_all()
            people = next(widget for widget in descendants(box) if isinstance(widget, Gtk.RadioButton)
                          and widget.get_accessible().get_name() == "People and body")
            people.clicked()
            self.assertFalse(any(isinstance(widget, Gtk.RadioButton)
                                 and widget.get_accessible().get_name() == "Medium-dark"
                                 for widget in descendants(box)))
            wave = next(widget for widget in descendants(box)
                        if isinstance(widget, Gtk.Button) and widget.get_label() == "👋")
            popup = Gtk.Popover.new
            palettes = []

            def capture(widget):
                palette = popup(widget)
                palettes.append(palette)
                return palette

            try:
                with patch("mintpower.clipboard_hub.Gtk.Popover.new", side_effect=capture):
                    wave.clicked()
                self.assertEqual(chosen, [])
                medium_dark = next(widget for widget in descendants(palettes[0])
                                   if isinstance(widget, Gtk.Button) and widget.get_label() == "👋🏾")
                medium_dark.clicked()
                self.assertEqual(chosen, ["👋🏾"])
            finally:
                picker.destroy()

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_STATE_HOME": directory}):
            self.run_panel("emoji", check)

    def test_symbol_row_copies_math_character(self):
        from gi.repository import Gdk

        def check(window):
            rows = next(w for w in descendants(window) if isinstance(w, Gtk.ListBox))
            row = next(r for r in rows.get_children() if r.symbol == "∫")
            rows.emit("row-activated", row)
            self.assertEqual(Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text(), "∫")

        self.run_panel("symbols", check)


    def test_fullscreen_capture_to_clipboard(self):
        from gi.repository import Gdk, GLib

        def check(window):
            button = next(w for w in descendants(window) if isinstance(w, Gtk.Button)
                          and w.get_label() == "Copy _full screen")
            toggle = next(w for w in descendants(window) if isinstance(w, Gtk.CheckButton)
                          and w.get_label().startswith("Also save"))
            toggle.set_active(True)
            loop = GLib.MainLoop()
            timeout = GLib.timeout_add_seconds(8, loop.quit)
            window.connect("show", lambda *_: loop.quit())
            button.clicked()
            loop.run()
            if not window.get_visible():
                self.fail("Capture did not return to its panel")
            GLib.source_remove(timeout)
            image = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_image()
            self.assertIsNotNone(image)
            self.assertGreater(image.get_width(), 100)
            self.assertGreater(image.get_height(), 100)

        with tempfile.TemporaryDirectory() as folder:
            with patch("mintpower.tools.GLib.get_user_special_dir", return_value=folder):
                self.run_panel("screen", check)
            images = list((Path(folder) / "MintPower").glob("*.png"))
            self.assertEqual(len(images), 1)
            self.assertTrue(images[0].read_bytes().startswith(b"\x89PNG"))

    def test_colour_formats_use_selected_colour(self):
        from gi.repository import Gdk

        def check(window):
            picker = next(w for w in descendants(window) if isinstance(w, Gtk.ColorButton))
            rgba = Gdk.RGBA()
            self.assertTrue(rgba.parse("#FF0000"))
            picker.set_rgba(rgba)
            picker.emit("color-set")
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            controls = {w.get_label(): w for w in descendants(window) if isinstance(w, Gtk.Button)}
            for button, expected in (("Copy _HEX", "#FF0000"), ("Copy _RGB", "rgb(255, 0, 0)"),
                                     ("Copy HS_L", "hsl(0, 100%, 50%)")):
                controls[button].clicked()
                self.assertEqual(clipboard.wait_for_text(), expected)

        self.run_panel("colour", check)

    def test_command_catalog_dispatch(self):
        from unittest.mock import Mock

        app_info = Mock()
        app_info.should_show.return_value = True
        app_info.get_display_name.return_value = "MintPower Test App"
        app_info.get_description.return_value = "Test launcher"
        app_info.launch.return_value = True

        def check(window):
            rows = next(w for w in descendants(window) if isinstance(w, Gtk.ListBox))
            result = rows.get_row_at_index(0)
            self.assertIs(result.application, app_info)
            rows.emit("row-activated", result)
            app_info.launch.assert_called_once()

        with patch("mintpower.tools.Gio.AppInfo.get_all", return_value=[app_info]):
            self.run_panel("command", check)

    def test_workspace_save_reload_and_launch_folder(self):
        location = None

        def create(window):
            widgets = list(descendants(window))
            name = next(w for w in widgets if isinstance(w, Gtk.Entry))
            buffer = next(w for w in widgets if isinstance(w, Gtk.TextView)).get_buffer()
            name.set_text("Test workspace")
            buffer.set_text(str(location))
            controls = {w.get_label(): w for w in widgets if isinstance(w, Gtk.Button)}
            controls["_Save"].clicked()
            self.assertTrue((location / "mintpower/workspaces.json").exists())

        def launch(window):
            widgets = list(descendants(window))
            picker = next(w for w in widgets if isinstance(w, Gtk.ComboBoxText))
            self.assertTrue(picker.set_active_id("Test workspace"))
            controls = {w.get_label(): w for w in widgets if isinstance(w, Gtk.Button)}
            with patch("mintpower.workspaces.Gio.AppInfo.launch_default_for_uri") as open_uri:
                controls["_Launch saved"].clicked()
                self.assertEqual(open_uri.call_args.args[0], location.as_uri())

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}):
            location = Path(directory)
            self.run_panel("workspaces", create)
            self.run_panel("workspaces", launch)

    def test_focus_restores_notifications_on_stop_and_close(self):
        from mintpower.app import Gio
        setting = Gio.Settings.new("org.cinnamon.desktop.notifications")
        setting.set_boolean("display-notifications", True)

        def check(window):
            widgets = list(descendants(window))
            toggle = next(w for w in widgets if isinstance(w, Gtk.CheckButton))
            controls = {w.get_label(): w for w in widgets if isinstance(w, Gtk.Button)}
            toggle.set_active(True)
            controls["_Start focus"].clicked()
            self.assertFalse(setting.get_boolean("display-notifications"))
            controls["_End session"].clicked()
            self.assertTrue(setting.get_boolean("display-notifications"))
            controls["_Start focus"].clicked()
            window.destroy()
            self.assertTrue(setting.get_boolean("display-notifications"))

        self.run_panel("focus", check)

    def test_resize_preserves_aspect_ratio(self):
        from gi.repository import GdkPixbuf
        from mintpower.desktop import resized_image
        with tempfile.TemporaryDirectory() as directory:
            image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 320, 200)
            image.fill(0x20A060FF)
            path = Path(directory) / "original.png"
            image.savev(str(path), "png", [], [])
            data = resized_image(str(path), 160, "png")
            loader = GdkPixbuf.PixbufLoader()
            loader.write(data)
            loader.close()
            output = loader.get_pixbuf()
            self.assertEqual((output.get_width(), output.get_height()), (160, 100))
            self.assertEqual(GdkPixbuf.Pixbuf.get_file_info(str(path))[1:], (320, 200))

    def test_emoji_entry_point_has_only_one_picker(self):
        from gi.repository import GLib
        app = Application("emoji")
        result = []

        def check():
            window = app.picker_window
            app.activate()
            result.append((window.get_title(), len(app.get_windows()), app.picker_window is window))
            window.destroy()
            app.quit()
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(100, check)
        self.assertEqual(app.run(["mintpower-test"]), 0)
        self.assertEqual(result, [("Emoji Picker", 1, True)])
