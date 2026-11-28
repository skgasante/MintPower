# Architecture

MintPower uses the distro’s Python and GTK 3 via PyGObject. GTK supplies the system theme, accessibility tree, clipboard and colour chooser. GApplication scopes each window type to a distinct session D-Bus application ID. Modules launch in separate processes and exit when their window closes. Cinnamon handles global shortcut dispatch, so MintPower needs no process to listen for keystrokes. The default sign-in choice is off.

The settings application owns a versioned JSON document written atomically with mode 0600. The schema permits only enablement booleans and startup preference. Imports contain no commands. Desktop integration owns one relocatable Cinnamon shortcut entry per assigned utility plus the launcher binding and two possible XDG desktop files. It checks Cinnamon’s active binding schemas and custom bindings before changing its slot. Old shortcut assignments are preserved because no competing binding is overwritten. Custom bind checks cannot discover arbitrary grabs from unrelated programs. Shortcut uninstall removes only MintPower’s entry and preserves the relative order of the others. Desktop files point at the checkout used to install them.

Screen capture delegates to installed tools with fixed argument lists. The colour picker delegates screen sampling to GTK; the compositor decides whether sampling works. Awake uses the Cinnamon session-manager inhibitor, released on stop or window close. The settings application can close a running module when disabled over its own D-Bus action without starting a stopped module. External capture tools remain independent.

## Deployment

The first install is user-scoped and reversible without admin access. A Debian package can install code and an application entry, with a separate per-user shortcut registration step. Package maintainer scripts should avoid editing live desktop sessions. Flatpak isolation makes direct X11/Cinnamon integrations harder, so evaluate it against actual portal support before committing to that format.

## Display servers

Sessions that expose the Cinnamon schemas can register shortcuts through Cinnamon. GTK windows and text clipboard operations use the native toolkit. The capture/eyedropper backend must be tested separately on Wayland. Future window placement and global input should expose a capability check and use compositor APIs where available.

## Speech and optional components

PocketSphinx model load and audio capture begin only after pressing Start. The utility uses a worker and parec, keeps transcript text in memory, and releases the input process when stopped or closed. The desktop package suggests the distro model and bindings. The local checkout uses copies extracted from Ubuntu packages under ignored private project storage.

KDE Connect owns discovery, pairing and transfer. MintPower does not send data until a paired peer and payload have been chosen and explicitly confirmed.
