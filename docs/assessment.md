# System and reuse assessment

Inspected 2026-11-26 on HP ZBook 17 G6. Mint 22.3 Cinnamon 6.6.9, Nemo 6.6.3, X11, internal 1920×1080 display, one active monitor. The previous comprehensive host audit identified i7-9750H, approximately 32 GB RAM, Intel UHD 630 and NVIDIA Quadro T1000. NVIDIA still reported RTD3 unavailable during this inspection.

| Capability | Reuse or integrate | Development still needed |
|---|---|---|
| Screenshots and annotations | Existing Super+Shift+S invokes Flameshot. GNOME Screenshot handles window, fullscreen, interactive and delayed capture. | History, freeform capture, resize, general-purpose image editing, notifications and unified save preferences. |
| Clipboard and symbols | Super+V invokes CopyQ. MintPower opens its existing UI on request and offers a separate offline picker. IBus ships emoji and Unicode dictionaries. | Evaluate whether CopyQ can provide app exclusions and transient clipboard controls before implementing any monitor. Add full emoji metadata and transformations. |
| Command Centre | Cinnamon application menus and desktop entries; GIO app launching. Alt+Space is Cinnamon’s window menu. | Search providers, ranking and safe action dispatch. Optional local AI needs explicit activation. |
| Window manager | Cinnamon tile, monitor-move, workspace and magnifier shortcuts. wmctrl is installed for X11. | Layout model and compositor adapter. Investigate a Cinnamon extension for drag edge zones. Maximise-button hover is compositor/theme-specific. |
| File preview | Nemo Preview installed. | Test format coverage and sandboxed conversion for document types that need additional engines. |
| System controls | Cinnamon network, sound, notifications and power applets, wpctl, nmcli, UPower, Power Profiles and sysfs. | Consolidated on-demand panel, capability checks and per-application volume. Read NVIDIA counters only when explicitly requested if sampling might wake the GPU. |
| Presenter | Cinnamon has magnifier shortcuts. | Overlay, pointer and click feedback, masking, annotation and timers. X11 and Cinnamon Wayland need different capabilities. |
| Voice and captions | Evaluate whisper.cpp and Vosk; use native microphone and PipeWire monitor streams. | Start/stop audio ownership, model benchmarks, insertion and caption overlay. |
| Workspaces and files | Cinnamon workspaces, Nemo actions, GIO, GNU tools and available desktop file handlers. | Workspace manifest and restore logic, previews for destructive operations, safe argv parsing and explicit trust for imports. |
| Colour, ruler, Awake, input and focus | GTK colour chooser, Cinnamon accessibility, system session inhibitor, desktop DND. | Ruler, key remapping and timed focus. Global input and pointer capabilities depend on the compositor. |
| OCR and recording | FFmpeg is installed. Evaluate Tesseract, portal/PipeWire capture and hardware encoders. | Local OCR workflow and benchmark, safe recording controls and overlays. |
| Quick Share and GIFs | Evaluate KDE Connect / LocalSend and optional provider APIs. | Explicit transfers and configured API access. No network provider ships in this version. |

## Dependency licences

Stage A uses Python (PSF), PyGObject (primarily LGPL-2.1-or-later) and GTK (primarily LGPL). Stage B invokes the independently packaged Flameshot (GPL-3-or-later with component exceptions), GNOME Screenshot and Nemo Preview (GPL-2-or-later), and CopyQ (GPL-3.0-or-later with separately licensed components). MintPower does not bundle those programs, icon files or any model assets. Check the relevant distro copyright files before distributing bundled material. Tesseract uses Apache-2.0. Model weights, emoji metadata, multimedia builds and any future redistributed files need individual licence review.

- [Cinnamon source](https://github.com/linuxmint/cinnamon)
- [Nemo extensions](https://github.com/linuxmint/nemo-extensions)
- [Flameshot CLI](https://flameshot.org/docs/advanced/commandline-options/)
- [Tesseract licence](https://github.com/tesseract-ocr/tesseract/blob/main/LICENSE)
- [Desktop portal shortcuts](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GlobalShortcuts.html)

## Additional reuse in 0.3.0

The checkout uses Ubuntu’s packaged PocketSphinx bindings and English acoustic data for local speech. These files live in private working storage and are excluded from the source and MintPower package. Inspect the distribution copyright notices before any redistribution. MintPower calls KDE Connect for paired-device transfer and requests the existing loopback Ollama service only through an opt-in module.

- [KDE Connect CLI implementation](https://github.com/KDE/kdeconnect-kde/blob/master/cli/kdeconnect-cli.cpp)
- [Ollama model listing](https://docs.ollama.com/api/tags)
- [Ollama generation and keep-alive](https://docs.ollama.com/api/generate)
