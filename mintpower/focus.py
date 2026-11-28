"""Explicit focus cycles and reversible Cinnamon notification silencing."""

import math
import os
from pathlib import Path
import subprocess
import sys
import time

from gi.repository import Gio, GLib, Gtk

from .tools import button, text


def focus(app, window, box):
    title = Gtk.Label(label="25:00")
    title.get_style_context().add_class("timer-display")
    phase_label = Gtk.Label(label="Ready to focus")
    status = text("")
    minutes = Gtk.SpinButton.new_with_range(1, 180, 1)
    minutes.set_value(25)
    restore = Gtk.CheckButton(label="Silence Cinnamon notifications during focus")
    settings = Gio.Settings.new("org.cinnamon.desktop.notifications")
    deadline = 0
    source = 0
    phase = "ready"
    owns_dnd = False
    guardian = None

    def release():
        nonlocal owns_dnd, guardian
        if guardian is not None:
            guardian.stdin.close()
            try:
                guardian.wait(timeout=1)
            except subprocess.TimeoutExpired:
                # The guardian restores the preference independently if saving is slow.
                pass
            guardian = None
        if owns_dnd and not settings.get_boolean("display-notifications"):
            settings.set_boolean("display-notifications", True)
            Gio.Settings.sync()
        owns_dnd = False

    def stop(*_):
        nonlocal source, phase
        if source:
            GLib.source_remove(source)
            source = 0
        release()
        phase = "ready"
        phase_label.set_text("Ready to focus")
        title.set_text(f"{minutes.get_value_as_int():02d}:00")
        start.set_sensitive(True)
        stop_button.set_sensitive(False)
        minutes.set_sensitive(True)
        restore.set_sensitive(True)

    def notify(message):
        notification = Gio.Notification.new("MintPower Focus")
        notification.set_body(message)
        app.send_notification("focus-cycle", notification)

    def tick():
        nonlocal deadline, phase, source
        remaining = max(0, math.ceil(deadline - time.monotonic()))
        title.set_text(f"{remaining // 60:02d}:{remaining % 60:02d}")
        if remaining:
            return GLib.SOURCE_CONTINUE
        if phase == "focus":
            release()
            phase = "break"
            deadline = time.monotonic() + 300
            phase_label.set_text("Break")
            notify("Focus session finished. Take a five-minute break.")
            return GLib.SOURCE_CONTINUE
        notify("Your break is over.")
        source = 0
        stop()
        return GLib.SOURCE_REMOVE

    def begin(_):
        nonlocal deadline, phase, source, owns_dnd, guardian
        phase = "focus"
        deadline = time.monotonic() + minutes.get_value_as_int() * 60
        if restore.get_active() and settings.get_boolean("display-notifications"):
            try:
                if os.environ.get("GSETTINGS_BACKEND") != "memory":
                    guardian = subprocess.Popen(
                        [sys.executable, str(Path(__file__).with_name("focus_guard.py"))],
                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                owns_dnd = settings.set_boolean("display-notifications", False)
                Gio.Settings.sync()
                if owns_dnd and guardian is not None:
                    guardian.stdin.write(b"restore\n")
                    guardian.stdin.flush()
                if not owns_dnd:
                    status.set_text("Cinnamon refused notification silencing.")
            except OSError as error:
                release()
                status.set_text(f"Could not start the notification recovery process: {error}")
        phase_label.set_text("Focus")
        start.set_sensitive(False)
        stop_button.set_sensitive(True)
        minutes.set_sensitive(False)
        restore.set_sensitive(False)
        tick()
        source = GLib.timeout_add_seconds(1, tick)

    start = button("_Start focus", begin)
    stop_button = button("_End session", stop)
    stop_button.set_sensitive(False)
    minutes.connect("value-changed", lambda *_: title.set_text(f"{minutes.get_value_as_int():02d}:00"))
    window.connect("destroy", stop)
    box.add(title)
    box.add(phase_label)
    box.add(text("Focus duration in minutes"))
    box.add(minutes)
    box.add(restore)
    box.add(start)
    box.add(stop_button)
    box.add(status)
