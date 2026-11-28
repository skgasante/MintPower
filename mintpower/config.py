"""Versioned, user-private settings."""

import json
import os
from pathlib import Path
import tempfile

MODULES = {
    "screen": ("Screen Studio", "Capture and annotate with the installed screenshot tools."),
    "recording": ("Screen Recorder", "Capture video, audio or a local transcript."),
    "ocr": ("Text Extraction", "Recognise English text in an image or selected screen region."),
    "clipboard": ("Clipboard Hub", "Find and reuse clipboard items, emoji, and symbols."),
    "symbols": ("Symbol Hub", "Search and copy mathematical symbols, Unicode and emoji."),
    "paste": ("Advanced Paste", "Clean text and transform tables or JSON locally."),
    "colour": ("Colour Picker", "Pick screen colours and copy HEX, RGB or HSL."),
    "focus": ("Focus", "Run a focus session and a timed break."),
    "awake": ("Awake", "Temporarily inhibit idle sleep through the desktop session."),
    "mouse": ("Mouse Finder", "Highlight the pointer with a brief on-screen ring."),
    "ruler": ("Screen Ruler", "Measure a rectangular area and its diagonal on X11."),
    "presenter": ("Presenter", "Draw, spotlight or show a laser pointer on X11."),
    "voice": ("Voice Typing", "Transcribe the default microphone offline."),
    "captions": ("Live Captions", "Transcribe the default system audio offline."),
    "workspaces": ("Workspace Manager", "Save and launch groups of apps, folders and websites."),
    "share": ("Quick Share", "Send files and text to paired KDE Connect devices."),
    "windows": ("Window Layouts", "Arrange X11 windows in halves or thirds."),
    "files": ("File Toolkit", "Inspect and preview local files, and calculate checksums."),
    "duplicates": ("Duplicate Finder", "Compare local files and report matching groups."),
    "system": ("Hardware Centre", "See system health and access audio and power controls."),
    "ollama": ("Local AI", "Send one prompt to an installed Ollama model on this computer."),
    "command": ("Command Centre", "Search and launch installed applications and system settings."),
}
DEFAULT_SHORTCUT = "<Super><Shift>m"


def config_path():
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "mintpower/settings.json"


def defaults():
    return {"version": 1, "enabled": {key: key != "ollama" for key in MODULES}, "autostart": False}


def validate(value):
    if not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] != 1:
        raise ValueError("Unsupported MintPower settings format.")
    enabled = value.get("enabled")
    if not isinstance(enabled, dict) or any(type(v) is not bool for v in enabled.values()):
        raise ValueError("Module switches must be true or false.")
    if type(value.get("autostart", False)) is not bool:
        raise ValueError("Startup preference must be true or false.")
    return {
        "version": 1,
        "enabled": {key: enabled.get(key, key != "ollama") for key in MODULES},
        "autostart": value.get("autostart", False),
    }


def read(path):
    with path.open(encoding="utf-8") as handle:
        return validate(json.loads(handle.read(65537)))


def load():
    try:
        return read(config_path())
    except FileNotFoundError:
        return defaults()


def save(value, path=None):
    path = path or config_path()
    write_json(validate(value), path)


def write_json(value, path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            json.dump(value, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
