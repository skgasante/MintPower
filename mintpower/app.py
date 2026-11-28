"""Native GTK settings and utility entry points."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from . import VERSION, clipboard_hub, desktop, duplicates, focus, integration, ocr, ollama, overlays, paste_x11, share, snipper, speech, tools, workspaces
from .config import DEFAULT_SHORTCUT, MODULES, config_path, load, read, save


def application_id(module):
    if module is None:
        return "org.mintpower.Settings"
    if module == "screen":
        return "org.mintpower.Tool.screen.capture"
    return "org.mintpower.Tool." + module


class Application(Gtk.Application):
    def __init__(self, module=None):
        name = application_id(module)
        flags = Gio.ApplicationFlags.HANDLES_COMMAND_LINE if module in (None, "clipboard", "screen") else Gio.ApplicationFlags.FLAGS_NONE
        super().__init__(application_id=name, flags=flags)
        self.module = module
        self.start_minimized = False
        self.startup_timer = 0
        self.clipboard_monitor = None
        self.picker_window = None
        self.clipboard_search = None
        self.clipboard_target = None

    def do_command_line(self, invocation):
        operation = invocation.get_arguments()[1:2]
        if self.module is None and operation == ["startup"]:
            if not self.get_windows():
                self.start_minimized = True
                self.activate()
            return 0
        if operation == ["snip"]:
            if not load()["enabled"]["screen"]:
                self.activate()
            elif os.environ.get("XDG_SESSION_TYPE") != "x11":
                self.activate()
            else:
                try:
                    snipper.open_snipper(self)
                except (ValueError, OSError, GLib.Error, ImportError) as error:
                    invocation.printerr(f"MintPower capture: {error}\n")
                    return 1
            return 0
        if operation == ["monitor"]:
            if load()["enabled"]["clipboard"]:
                self.ensure_clipboard()
            return 0
        self.activate()
        return 0

    def ensure_clipboard(self):
        if self.clipboard_monitor is None:
            self.clipboard_monitor = clipboard_hub.Monitor()
            if self.clipboard_monitor.handler:
                self.hold()
        return self.clipboard_monitor

    def do_shutdown(self):
        if self.clipboard_monitor:
            self.clipboard_monitor.close()
        Gtk.Application.do_shutdown(self)

    def do_activate(self):
        is_picker = self.module in ("clipboard", "emoji")
        previous = self.picker_window if is_picker else self.get_active_window()
        if is_picker:
            focused = paste_x11.active_window()
            if previous is None or (focused and focused != paste_x11.window_xid(previous)):
                self.clipboard_target = focused
        if previous:
            if is_picker:
                paste_x11.associate_picker(previous, self.clipboard_target)
                if self.clipboard_search:
                    self.clipboard_search.grab_focus()
                paste_x11.present_picker(previous)
                return
            self.cancel_startup_minimize(previous)
            previous.present()
            return
        title = "Emoji Picker" if self.module == "emoji" else MODULES[self.module][0] if self.module else "MintPower"
        window = Gtk.ApplicationWindow(application=self, title=title)
        if is_picker:
            self.picker_window = window
            window.connect("destroy", lambda *_: setattr(self, "picker_window", None))
        if self.module == "emoji":
            window.set_keep_above(True)
        if self.module is None:
            window.set_default_size(790, 620)
        elif self.module == "clipboard":
            window.set_default_size(690, 565)
        elif self.module == "emoji":
            window.set_default_size(560, 420)
        else:
            window.set_default_size(530, 380)
        window.get_style_context().add_class("mintpower")
        provider = Gtk.CssProvider()
        try:
            provider.load_from_path(str(Path(__file__).with_name("style.css")))
            Gtk.StyleContext.add_provider_for_screen(window.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        except GLib.Error as error:
            print(f"MintPower theme: {error.message}", file=sys.stderr)
        window.connect("key-press-event", lambda win, event: close_on_escape(win, event, self.module))
        if self.module != "recording":
            header = Gtk.HeaderBar(title=window.get_title() if self.module else "", show_close_button=True)
            window.set_titlebar(header)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=18)
        window.add(body)
        try:
            settings = load()
            if self.module == "emoji":
                self.clipboard_search = clipboard_hub.persistent_emoji_panel(self, window, body)
            elif self.module:
                if not settings["enabled"][self.module]:
                    body.add(tools.text("This module is disabled in MintPower settings."))
                elif self.module == "clipboard":
                    self.clipboard_search = clipboard_hub.panel(
                        self, window, body, self.ensure_clipboard()
                    )
                else:
                    handler = getattr(tools, self.module, None) or getattr(desktop, self.module, None) or getattr(overlays, self.module, None) or getattr(workspaces, self.module, None) or getattr(ocr, self.module, None) or getattr(focus, self.module, None) or getattr(speech, self.module, None) or getattr(share, self.module, None) or getattr(ollama, self.module, None) or getattr(duplicates, self.module)
                    handler(self, window, body)
            else:
                self.settings(window, body, settings)
        except (ValueError, OSError, GLib.Error) as error:
            body.add(tools.text(str(error)))
        if is_picker:
            paste_x11.associate_picker(window, self.clipboard_target)
        if self.start_minimized:
            self.start_minimized = False
            self.minimize_at_startup(window)
            return
        window.show_all()
        if is_picker:
            if self.clipboard_search:
                self.clipboard_search.grab_focus()
            paste_x11.present_picker(window)
            return
        window.present()

    def cancel_startup_minimize(self, window):
        if self.startup_timer:
            GLib.source_remove(self.startup_timer)
            self.startup_timer = 0
            self.restore_window_controls(window)

    @staticmethod
    def restore_window_controls(window):
        window.set_opacity(1)
        window.set_accept_focus(True)
        window.set_focus_on_map(True)

    def minimize_at_startup(self, window):
        window.set_opacity(0)
        window.set_accept_focus(False)
        window.set_focus_on_map(False)
        window.iconify()
        window.show_all()

        deadline = GLib.get_monotonic_time() + 2_000_000

        def settle():
            handle = window.get_window()
            if not window.get_application():
                self.startup_timer = 0
                return GLib.SOURCE_REMOVE
            if handle and handle.get_state() & Gdk.WindowState.ICONIFIED:
                self.startup_timer = 0
                self.restore_window_controls(window)
                return GLib.SOURCE_REMOVE
            if GLib.get_monotonic_time() >= deadline:
                # A compositor may ignore iconify while the session is starting.
                window.hide()
                self.startup_timer = 0
                self.restore_window_controls(window)
                return GLib.SOURCE_REMOVE
            window.iconify()
            return GLib.SOURCE_CONTINUE

        self.startup_timer = GLib.timeout_add(70, settle)
        window.connect("destroy", lambda *_: self.cancel_startup_minimize(window))

    def settings(self, window, body, settings):
        def update(new):
            sync = settings["autostart"] != new["autostart"]
            if sync:
                integration.sync_desktop(startup=True, enabled=new["autostart"])
            try:
                save(new)
            except OSError:
                if sync:
                    integration.sync_desktop(startup=True, enabled=settings["autostart"])
                raise
            settings.update(new)

        status = tools.text("")
        status.get_style_context().add_class("dim-label")

        def action(callback):
            try:
                callback()
            except (ValueError, OSError, GLib.Error) as error:
                status.set_text(str(error))

        banner = Gtk.Box(spacing=14)
        banner.get_style_context().add_class("title-band")
        mark = Gtk.Image.new_from_icon_name("preferences-system-symbolic", Gtk.IconSize.DIALOG)
        mark.get_style_context().add_class("module-icon")
        mark.set_valign(Gtk.Align.CENTER)
        banner.add(mark)
        heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = tools.text("MintPower")
        title.get_style_context().add_class("display-title")
        heading.add(title)
        heading.add(tools.text("Capture, organise and control your desktop"))
        banner.add(heading)
        body.add(banner)
        notebook = Gtk.Notebook()
        body.pack_start(notebook, True, True, 0)
        body.add(status)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=10)
        notebook.append_page(page, Gtk.Label(label="Utilities"))
        search = Gtk.SearchEntry(placeholder_text="Find a utility")
        page.add(search)
        groups = Gtk.Box(spacing=5)
        page.add(groups)
        group_names = {
            "Capture": {"screen", "recording", "colour", "ruler", "ocr", "presenter"},
            "Text": {"clipboard", "symbols", "paste", "voice", "captions"},
            "Desktop": {"command", "windows", "files", "workspaces", "share", "ollama", "duplicates"},
            "System": {"awake", "system", "mouse", "focus"},
        }
        group_buttons = {}
        group = None
        for name in ("All utilities", *group_names):
            control = Gtk.RadioButton.new_with_label_from_widget(group, name)
            group = group or control
            control.set_mode(False)
            groups.add(control)
            group_buttons[name] = control
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        page.pack_start(scroll, True, True, 0)
        modules = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                              min_children_per_line=1, max_children_per_line=2,
                              row_spacing=10, column_spacing=10, valign=Gtk.Align.START)
        scroll.add(modules)
        icons = {
            "screen": "camera-photo-symbolic", "symbols": "edit-copy-symbolic",
            "clipboard": "edit-paste-symbolic",
            "recording": "media-record-symbolic",
            "voice": "audio-input-microphone-symbolic", "captions": "media-view-subtitles-symbolic",
            "share": "send-to-symbolic", "ollama": "applications-science-symbolic",
            "duplicates": "edit-copy-symbolic",
            "ocr": "edit-find-symbolic", "focus": "appointment-soon-symbolic", "presenter": "video-display-symbolic",
            "paste": "edit-paste-symbolic", "workspaces": "user-bookmarks-symbolic",
            "mouse": "input-mouse-symbolic", "ruler": "edit-select-all-symbolic",
            "colour": "applications-graphics-symbolic", "awake": "alarm-symbolic",
            "command": "system-search-symbolic", "windows": "view-grid-symbolic",
            "files": "folder-symbolic", "system": "utilities-system-monitor-symbolic",
        }
        rows = []
        switches = {}
        launchers = {}
        for key, (name, description) in MODULES.items():
            row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
            row.get_style_context().add_class("module-card")
            icon = Gtk.Image.new_from_icon_name(icons[key], Gtk.IconSize.LARGE_TOOLBAR)
            icon.set_valign(Gtk.Align.CENTER)
            icon.get_style_context().add_class("module-icon")
            top = Gtk.Box(spacing=10)
            top.pack_start(icon, False, False, 0)
            row.add(top)
            label = tools.text(name)
            label.get_style_context().add_class("module-title")
            top.add(label)
            sub = tools.text(description)
            sub.set_max_width_chars(32)
            sub.get_style_context().add_class("dim-label")
            row.pack_start(sub, True, True, 0)
            launch = tools.button("_Open", lambda _, k=key: action(lambda: subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve().parents[1] / "mintpower-launch"),
                 "screen-settings" if k == "screen" else k]
            )))
            launch.set_valign(Gtk.Align.CENTER)
            launch.get_accessible().set_name(f"Open {name}")
            launch.set_sensitive(settings["enabled"][key])
            switch = Gtk.Switch(active=settings["enabled"][key], valign=Gtk.Align.CENTER)
            switch.get_accessible().set_name(f"Enable {name}")
            switch.set_tooltip_text(f"Enable {name}")

            def changed(widget, enabled, k=key, launcher=launch):
                if enabled == settings["enabled"][k]:
                    return False
                def apply():
                    update({**settings, "enabled": {**settings["enabled"], k: enabled}})
                    launcher.set_sensitive(enabled)
                    if not enabled:
                        quit_module(k)
                    elif k == "clipboard" and integration.shortcut_profile_active():
                        integration.start_clipboard()
                    status.set_text("Settings saved.")
                action(apply)
                return enabled != settings["enabled"][k]

            switch.connect("state-set", changed)
            switches[key] = switch
            launchers[key] = launch
            controls = Gtk.Box(spacing=8)
            controls.pack_start(launch, False, False, 0)
            controls.pack_end(switch, False, False, 0)
            row.add(controls)
            modules.add(row)
            rows.append((key, row, f"{name} {description}".casefold()))

        def filter_utilities(*_):
            selected = next((name for name, control in group_buttons.items() if control.get_active()), "All utilities")
            query = search.get_text().casefold().strip()
            for key, row, search_text in rows:
                row.get_parent().set_visible(query in search_text and (selected == "All utilities" or key in group_names[selected]))

        search.connect("search-changed", filter_utilities)
        for control in group_buttons.values():
            control.connect("toggled", filter_utilities)

        desktop = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=14)
        notebook.append_page(desktop, Gtk.Label(label="Desktop"))
        desktop.add(tools.text("Cinnamon shortcut to open MintPower"))
        shortcut = Gtk.Entry(text=integration.current(), placeholder_text=DEFAULT_SHORTCUT)
        shortcut.get_accessible().set_name("Cinnamon shortcut")
        desktop.add(shortcut)

        def apply_shortcut():
            integration.set_shortcut(shortcut.get_text().strip())
            shortcut.set_text(integration.current())
            status.set_text("Shortcut updated.")

        desktop.add(tools.button("_Apply shortcut", lambda _: action(apply_shortcut)))
        desktop.add(tools.text("Leave a shortcut empty to remove it. Existing Cinnamon bindings are checked before saving."))
        desktop.add(tools.text("Utility shortcut"))
        hotkey_module = Gtk.ComboBoxText()
        for key, (title, _) in MODULES.items():
            hotkey_module.append(key, title)
        hotkey_module.append("emoji", "Emoji Picker")
        hotkey_module.set_active(0)
        utility_shortcut = Gtk.Entry(text=integration.current(hotkey_module.get_active_id()),
                                     placeholder_text="For example, <Super>z")
        utility_shortcut.get_accessible().set_name("Selected utility shortcut")
        hotkey_module.connect("changed", lambda *_: utility_shortcut.set_text(
            integration.current(hotkey_module.get_active_id())
        ))

        def apply_utility_shortcut():
            module = hotkey_module.get_active_id()
            integration.set_shortcut(utility_shortcut.get_text().strip(), module)
            utility_shortcut.set_text(integration.current(module))
            status.set_text("Utility shortcut updated.")

        desktop.add(hotkey_module)
        desktop.add(utility_shortcut)
        desktop.add(tools.button("Apply _utility shortcut", lambda _: action(apply_utility_shortcut)))
        startup = Gtk.CheckButton(label="Start MintPower minimized at sign-in", active=settings["autostart"])

        def change_startup(widget):
            wanted = widget.get_active()
            if wanted != settings["autostart"]:
                action(lambda: update({**settings, "autostart": wanted}))
                widget.set_active(settings["autostart"])

        startup.connect("toggled", change_startup)
        desktop.add(startup)

        data = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=14)
        notebook.append_page(data, Gtk.Label(label="Data and diagnostics"))
        data.add(tools.text(f"MintPower {VERSION} · {os.environ.get('XDG_SESSION_TYPE', 'unknown')}"))
        data.add(tools.text("The utility panels run on demand. Clipboard history is session-only unless you enable text persistence. Snips are saved to Pictures/MintPower."))
        data.add(tools.text(str(config_path())))

        def transfer(importing):
            dialog = Gtk.FileChooserDialog(title="Import settings" if importing else "Export settings",
                                           transient_for=window,
                                           action=Gtk.FileChooserAction.OPEN if importing else Gtk.FileChooserAction.SAVE)
            dialog.add_buttons("_Cancel", Gtk.ResponseType.CANCEL,
                               "_Import" if importing else "_Save", Gtk.ResponseType.OK)
            if not importing:
                dialog.set_current_name("mintpower-settings.json")
                dialog.set_do_overwrite_confirmation(True)
            try:
                if dialog.run() != Gtk.ResponseType.OK:
                    return
                path = Path(dialog.get_filename())
                if importing:
                    old = settings["enabled"].copy()
                    update(read(path))
                    for key, switch in switches.items():
                        if old[key] and not settings["enabled"][key]:
                            quit_module(key)
                        switch.set_active(settings["enabled"][key])
                        launchers[key].set_sensitive(settings["enabled"][key])
                    startup.set_active(settings["autostart"])
                else:
                    save(settings, path)
                status.set_text("Settings imported." if importing else "Settings exported.")
            finally:
                dialog.destroy()

        data.add(tools.button("_Import settings", lambda _: action(lambda: transfer(True))))
        data.add(tools.button("_Export settings", lambda _: action(lambda: transfer(False))))


def quit_module(module):
    connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    name = application_id(module)
    path = "/" + name.replace(".", "/")
    connection.call(name, path, "org.gtk.Actions", "Activate",
                    GLib.Variant("(sava{sv})", ("quit", [], {})), None,
                    Gio.DBusCallFlags.NO_AUTO_START, 1000, None, None)


def close_on_escape(window, event, module):
    if module and event.keyval == Gdk.KEY_Escape:
        window.close()
        return True
    return False


def main():
    parser = argparse.ArgumentParser(prog="mintpower")
    parser.add_argument("command", nargs="?", choices=(*MODULES, "emoji", "startup", "setup-session", "clipboard-monitor", "screen-settings", "install", "uninstall", "shortcut-profile", "restore-shortcuts", "check-shortcut"))
    parser.add_argument("shortcut", nargs="?")
    parser.add_argument("--version", action="version", version=VERSION)
    options = parser.parse_args()
    try:
        packaged = Path(__file__).resolve().parents[1].joinpath(".packaged").is_file()
        if options.command == "setup-session":
            integration.setup_session()
            return 0
        if packaged and options.command is None:
            try:
                integration.setup_session()
            except (OSError, ValueError, GLib.Error) as error:
                print(f"MintPower shortcut setup: {error}", file=sys.stderr)
        if options.command == "install":
            if packaged:
                integration.setup_session(restore_defaults=True)
            else:
                integration.install()
            return 0
        if options.command == "uninstall":
            for key in (*MODULES, "emoji"):
                quit_module(key)
            integration.uninstall()
            return 0
        if options.command == "shortcut-profile":
            integration.enable_shortcut_profile()
            return 0
        if options.command == "restore-shortcuts":
            integration.stop_clipboard()
            integration.restore_shortcut_profile()
            integration.restore_session_shortcuts()
            return 0
        if options.command == "check-shortcut":
            conflicts = list(integration.conflicts(options.shortcut or DEFAULT_SHORTCUT))
            print("\n".join(conflicts) if conflicts else "No Cinnamon binding conflict found.")
            return bool(conflicts)
        modes = {"startup": (None, "startup"), "clipboard-monitor": ("clipboard", "monitor"),
                 "screen": ("screen", "snip"), "screen-settings": ("screen", "settings")}
        module, mode = modes.get(options.command, (options.command, None))
        app = Application(module)
        quit_action = Gio.SimpleAction.new("quit", None)

        def quit_app(*_):
            for window in app.get_windows():
                window.destroy()
            if app.module == "clipboard":
                app.quit()

        quit_action.connect("activate", quit_app)
        app.add_action(quit_action)
        return app.run([sys.argv[0], mode] if mode else [sys.argv[0]])
    except (ValueError, OSError, GLib.Error) as error:
        print(f"MintPower: {error}", file=sys.stderr)
        return 1
