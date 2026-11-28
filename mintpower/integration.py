"""Own one Cinnamon custom shortcut and two user desktop entries."""

import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time

from gi.repository import Gio, GLib, Gtk

from .config import DEFAULT_SHORTCUT, MODULES, config_path, load, write_json

BASE = "org.cinnamon.desktop.keybindings"
CUSTOM = BASE + ".custom-keybinding"
ENTRY = "custom-mintpower"
COMMAND = f'"{Path(__file__).resolve().parents[1] / "mintpower-launch"}"'
FILENAME = "org.mintpower.Settings.desktop"


def xdg(name, default):
    return Path(os.environ.get(name, Path.home() / default))


def desktop_file(startup=False):
    root = xdg("XDG_CONFIG_HOME", ".config") if startup else xdg("XDG_DATA_HOME", ".local/share")
    return root / ("autostart" if startup else "applications") / FILENAME


def entry_contents(startup=False):
    return (
        "[Desktop Entry]\nType=Application\nName=MintPower\n"
        "Comment=Desktop utilities and settings\n"
        f"Exec={COMMAND}{' startup' if startup else ''}\n"
        "Icon=preferences-system\nTerminal=false\nCategories=Utility;Settings;\n"
    )


def sync_desktop(startup=False, enabled=True):
    path = desktop_file(startup)
    contents = entry_contents(startup)
    if path.exists() and path.read_text() not in (contents, entry_contents()):
        raise ValueError(f"Desktop entry is already owned by another configuration: {path}")
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
    else:
        path.unlink(missing_ok=True)


def custom(identifier):
    path = "/org/cinnamon/desktop/keybindings/custom-keybindings/" + identifier + "/"
    return Gio.Settings.new_with_path(CUSTOM, path)


def shortcut_identity(module):
    if module is None:
        return ENTRY, COMMAND, "MintPower"
    name = "Emoji Picker" if module == "emoji" else MODULES[module][0]
    return f"{ENTRY}-{module}", f"{COMMAND} {module}", f"MintPower · {name}"


def current(module=None):
    entry, command, _ = shortcut_identity(module)
    parent = Gio.Settings.new(BASE)
    item = custom(entry)
    bindings = item.get_strv("binding")
    if entry in parent.get_strv("custom-list") and item.get_string("command") == command:
        return bindings[0] if bindings else ""
    return ""


def canonical(value):
    key, modifiers = Gtk.accelerator_parse(value)
    if not key or not modifiers or not Gtk.accelerator_valid(key, modifiers):
        raise ValueError("Enter a shortcut with a modifier, such as <Super><Shift>m.")
    return Gtk.accelerator_name(key, modifiers)


def conflicts(value, module=None):
    entry, command, _ = shortcut_identity(module)
    wanted = canonical(value)
    source = Gio.SettingsSchemaSource.get_default()
    fixed, _ = source.list_schemas(True)
    for schema_name in sorted(fixed):
        if not schema_name.startswith((BASE, "org.cinnamon.settings-daemon.plugins.media-keys", "org.cinnamon.muffin")):
            continue
        settings = Gio.Settings.new(schema_name)
        for key in source.lookup(schema_name, True).list_keys():
            variant = settings.get_value(key)
            if variant.get_type_string() != "as" or key == "custom-list":
                continue
            for binding in variant.unpack():
                if same(binding, wanted):
                    yield f"{schema_name.split('.')[-1]} / {key}"
    for identifier in Gio.Settings.new(BASE).get_strv("custom-list"):
        if identifier == entry and custom(identifier).get_string("command") == command:
            continue
        item = custom(identifier)
        if any(same(binding, wanted) for binding in item.get_strv("binding")):
            yield item.get_string("name") or identifier


def same(binding, wanted):
    try:
        return canonical(binding) == wanted
    except ValueError:
        return False


def set_shortcut(value, module=None):
    entry, command, name = shortcut_identity(module)
    parent = Gio.Settings.new(BASE)
    item = custom(entry)
    entries = parent.get_strv("custom-list")
    owner = item.get_string("command")
    if owner not in ("", command) or (entry in entries and owner != command):
        raise ValueError("MintPower’s shortcut slot is already occupied.")
    if not value:
        if entry in entries:
            if not parent.set_strv("custom-list", [key for key in entries if key != entry]):
                raise ValueError("Cinnamon refused to unregister the shortcut.")
        if owner == command:
            for setting in ("name", "command", "binding"):
                item.reset(setting)
        Gio.Settings.sync()
        return
    value = canonical(value)
    taken = list(conflicts(value, module))
    if taken:
        raise ValueError("Shortcut already in use by " + ", ".join(taken))
    # Use a fresh Settings object for each transaction.
    item.delay()
    if not all((item.set_string("name", name), item.set_string("command", command),
                item.set_strv("binding", [value]))):
        item.revert()
        raise ValueError("Cinnamon refused to save the shortcut.")
    item.apply()
    if entry in entries:
        # Cinnamon refreshes custom bindings when the list changes.
        parent.set_strv("custom-list", [key for key in entries if key != entry])
    if not parent.set_strv("custom-list", entries if entry in entries else entries + [entry]):
        raise ValueError("Cinnamon refused to register the shortcut.")
    Gio.Settings.sync()


def install():
    settings = load()
    sync_desktop()
    sync_desktop(startup=True, enabled=settings["autostart"])
    if not current() and not list(conflicts(DEFAULT_SHORTCUT)):
        set_shortcut(DEFAULT_SHORTCUT)
    for module, binding in (("windows", "<Super>z"), ("voice", "<Super>h")):
        if settings["enabled"][module] and not current(module) and not list(conflicts(binding, module)):
            set_shortcut(binding, module)


def uninstall():
    if shortcut_profile_active():
        restore_shortcut_profile()
    restore_session_shortcuts()
    set_shortcut("")
    for module in (*MODULES, "emoji"):
        if current(module):
            set_shortcut("", module)
    sync_desktop(startup=True, enabled=False)
    sync_desktop(enabled=False)


PROFILE = {
    "clipboard": "<Super>v",
    "emoji": "<Super>period",
    "screen": "<Super><Shift>s",
    "command": "<Alt>space",
}
WM = BASE + ".wm"
WINDOW_MENU = "activate-window-menu"


def profile_backup():
    return config_path().with_name("shortcut-profile-backup.json")


def shortcut_profile_active():
    return profile_backup().is_file()


def session_setup_path():
    return config_path().with_name("session-shortcuts.json")


def setup_session(restore_defaults=False):
    """Register packaged defaults once, from the user's Cinnamon session."""
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").casefold().split(":")
    if (os.geteuid() == 0 or os.environ.get("XDG_SESSION_TYPE") != "x11"
            or not {"cinnamon", "x-cinnamon"}.intersection(desktop) or shortcut_profile_active()):
        return

    state_path = session_setup_path()
    state_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with state_path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        settings = load()
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else None
        if state is None or (restore_defaults and state.get("disabled")):
            registered = {}
            defaults = [
                (None, DEFAULT_SHORTCUT), ("windows", "<Super>z"), ("voice", "<Super>h"),
                *((module, binding) for module, binding in PROFILE.items() if module != "command"),
                ("command", "<Super>Return"),
            ]
            for module, binding in defaults:
                enabled = module is None or settings["enabled"].get("clipboard" if module == "emoji" else module)
                if not enabled or current(module) or list(conflicts(binding, module)):
                    continue
                if module == "screen" and sound_path().is_file():
                    try:
                        sound = json.loads(sound_path().read_text(encoding="utf-8"))
                        if same(sound.get("keyOpen", {}).get("value", ""), canonical(binding)):
                            continue
                    except (OSError, ValueError, AttributeError, TypeError):
                        continue
                try:
                    set_shortcut(binding, module)
                    registered[module or "settings"] = canonical(binding)
                except (ValueError, GLib.Error) as error:
                    print(f"MintPower: {error}", file=sys.stderr)
            state = {"registered": registered}
            try:
                write_json(state, state_path)
            except OSError:
                for name in registered:
                    set_shortcut("", None if name == "settings" else name)
                raise
        if not state.get("disabled") and settings["enabled"]["clipboard"] and current("clipboard"):
            if not clipboard_running():
                start_clipboard()


def restore_session_shortcuts():
    path = session_setup_path()
    if not path.exists():
        return
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(path.read_text(encoding="utf-8"))
        for name, binding in state.get("registered", {}).items():
            module = None if name == "settings" else name
            if current(module) == binding:
                set_shortcut("", module)
        write_json({"disabled": True}, path)


def monitor_entry():
    return xdg("XDG_CONFIG_HOME", ".config") / "autostart/org.mintpower.Clipboard.desktop"


def copyq_entry():
    return xdg("XDG_CONFIG_HOME", ".config") / "autostart/copyq.desktop"


def spawn(arguments):
    return subprocess.Popen(arguments, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)


def stop_clipboard():
    connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    try:
        connection.call_sync("org.mintpower.Tool.clipboard", "/org/mintpower/Tool/clipboard", "org.gtk.Actions",
                             "Activate", GLib.Variant("(sava{sv})", ("quit", [], {})), None,
                             Gio.DBusCallFlags.NO_AUTO_START, 1000, None)
    except GLib.Error:
        pass


def start_clipboard():
    spawn([str(Path(__file__).resolve().parents[1] / "mintpower-launch"), "clipboard-monitor"])


def clipboard_running():
    connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    name = "org.freedesktop.DBus"
    return connection.call_sync(name, "/org/freedesktop/DBus", name, "NameHasOwner",
                                GLib.Variant("(s)", ("org.mintpower.Tool.clipboard",)),
                                GLib.VariantType.new("(b)"), Gio.DBusCallFlags.NONE, 500, None).unpack()[0]


def monitor_ready():
    for _ in range(20):
        if clipboard_running():
            return True
        time.sleep(.1)
    return False


def write_monitor_entry():
    path = monitor_entry()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[Desktop Entry]\nType=Application\nName=MintPower Clipboard\n"
                    f"Exec={COMMAND} clipboard-monitor\nTerminal=false\n")


def sound_path():
    uuid = "sound@cinnamon.org"
    return xdg("XDG_CONFIG_HOME", ".config") / "cinnamon/spices" / uuid / f"{uuid}.json"


def write_sound_binding(value):
    path = sound_path()
    settings = json.loads(path.read_text(encoding="utf-8"))
    settings["keyOpen"]["value"] = value
    write_json(settings, path)
    session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    uuid = "sound@cinnamon.org"
    session.call_sync("org.Cinnamon", "/org/Cinnamon", "org.Cinnamon", "updateSetting",
                      GLib.Variant("(ssss)", (uuid, uuid, "keyOpen", json.dumps(value))),
                      None, Gio.DBusCallFlags.NO_AUTO_START, 1500, None)


def move_sound_binding(snapshot):
    path = sound_path()
    if not path.is_file():
        return
    current_key = json.loads(path.read_text(encoding="utf-8")).get("keyOpen", {}).get("value", "")
    if not same(current_key, canonical(PROFILE["screen"])):
        return
    alternative = "<Super><Shift>a"
    if list(conflicts(alternative)):
        raise ValueError("Super+Shift+A is occupied. The Sound applet shortcut was preserved.")
    snapshot["sound_binding"] = [current_key, alternative]
    write_json(snapshot, profile_backup())
    write_sound_binding(alternative)


def enable_shortcut_profile():
    if os.environ.get("XDG_SESSION_TYPE") != "x11":
        raise ValueError("The clipboard replacement currently requires a Cinnamon X11 session.")
    if not load()["enabled"]["clipboard"]:
        raise ValueError("Enable Clipboard Hub before switching the shortcuts.")
    if shortcut_profile_active():
        move_sound_binding(json.loads(profile_backup().read_text()))
        start_clipboard()
        return
    parent = Gio.Settings.new(BASE)
    wm = Gio.Settings.new(WM)
    entries = parent.get_strv("custom-list")
    old_menu = wm.get_strv(WINDOW_MENU)
    alt_space = canonical(PROFILE["command"])
    displaced = []
    for identifier in entries:
        item = custom(identifier)
        command = shlex.split(item.get_string("command"))
        argv = [Path(command[0]).name, *command[1:]] if command else []
        for key, expected in (("screen", ["flameshot", "gui"]), ("clipboard", ["copyq", "toggle"])):
            bindings = item.get_strv("binding")
            if argv == expected and len(bindings) == 1 and same(bindings[0], canonical(PROFILE[key])):
                displaced.append(identifier)
    assets = copyq_entry()
    copyq_running = bool(shutil.which("copyq") and subprocess.run(
        ["pgrep", "-u", str(os.getuid()), "-x", "copyq"], stdout=subprocess.DEVNULL,
    ).returncode == 0)
    if monitor_entry().exists():
        raise ValueError("The MintPower clipboard startup entry already exists.")
    original_bindings = {module: current(module) for module in PROFILE}
    new_menu = [binding for binding in old_menu if not same(binding, alt_space)]
    alternate = "<Alt><Shift>space"
    if old_menu != new_menu and not new_menu:
        if list(conflicts(alternate)):
            raise ValueError("Alt+Shift+Space is taken. Clear that conflict before moving the window menu.")
        new_menu.append(alternate)
    snapshot = {
        "entries": entries, "displaced": displaced, "original_bindings": original_bindings,
        "window_menu": old_menu, "new_window_menu": new_menu,
        "copyq_autostart": assets.read_text() if assets.is_file() else None,
        "copyq_running": copyq_running,
    }
    write_json(snapshot, profile_backup())
    try:
        move_sound_binding(snapshot)
        if not parent.set_strv("custom-list", [entry for entry in entries if entry not in displaced]):
            raise ValueError("Cinnamon refused to remove the two replaced shortcut registrations.")
        if not wm.set_strv(WINDOW_MENU, new_menu):
            raise ValueError("Could not move the Cinnamon window-menu shortcut.")
        for module, binding in PROFILE.items():
            set_shortcut(binding, module)
        write_monitor_entry()
        start_clipboard()
        if not monitor_ready():
            raise ValueError("MintPower’s clipboard monitor failed to start.")
        if copyq_running:
            subprocess.run(["copyq", "exit"], capture_output=True, check=True, timeout=5)
        if snapshot["copyq_autostart"] is not None:
            assets.rename(profile_backup().with_name("copyq-autostart.desktop.backup"))
    except (OSError, ValueError, subprocess.SubprocessError, GLib.Error):
        restore_shortcut_profile()
        raise


def restore_shortcut_profile(restart=True):
    if not shortcut_profile_active():
        return
    snapshot = json.loads(profile_backup().read_text())
    stop_clipboard()
    for module in PROFILE:
        if current(module):
            set_shortcut("", module)
    if snapshot.get("sound_binding") and sound_path().is_file():
        old, new = snapshot["sound_binding"]
        if json.loads(sound_path().read_text()).get("keyOpen", {}).get("value") == new:
            write_sound_binding(old)
    wm = Gio.Settings.new(WM)
    if wm.get_strv(WINDOW_MENU) == snapshot["new_window_menu"]:
        wm.set_strv(WINDOW_MENU, snapshot["window_menu"])
    parent = Gio.Settings.new(BASE)
    entries = parent.get_strv("custom-list")
    for identifier in snapshot["displaced"]:
        if identifier not in entries:
            entries.insert(min(snapshot["entries"].index(identifier), len(entries)), identifier)
    parent.set_strv("custom-list", entries)
    for module, old in snapshot["original_bindings"].items():
        if old:
            set_shortcut(old, module)
    backup = profile_backup().with_name("copyq-autostart.desktop.backup")
    if backup.is_file() and not copyq_entry().exists():
        backup.rename(copyq_entry())
    path = monitor_entry()
    if path.is_file() and f"Exec={COMMAND} clipboard-monitor" in path.read_text():
        path.unlink()
    profile_backup().unlink()
    Gio.Settings.sync()
    if restart and snapshot["copyq_running"] and shutil.which("copyq"):
        spawn(["copyq", "--start-server"])
