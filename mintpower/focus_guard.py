"""Restore the previous Cinnamon preference if the focus panel exits."""

import sys

from gi.repository import Gio


def main():
    if sys.stdin.buffer.readline(32) != b"restore\n":
        return
    sys.stdin.buffer.read()
    settings = Gio.Settings.new("org.cinnamon.desktop.notifications")
    if not settings.get_boolean("display-notifications"):
        settings.set_boolean("display-notifications", True)
        Gio.Settings.sync()


if __name__ == "__main__":
    main()
