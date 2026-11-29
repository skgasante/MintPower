# MintPower

A native GTK 3 desktop utility suite for Linux Mint Cinnamon. Version 0.5.5 includes a compact recorder with video, audio and offline transcript modes.

## Install and use

**Tested on Linux Mint 22.3 Cinnamon, 64-bit Intel or AMD.** Use an X11 session for global shortcuts, direct paste, and screen capture. To check your session, run `echo "$XDG_SESSION_TYPE"` in a terminal. If it prints `wayland`, select the Cinnamon X11 session at the sign-in screen for these features.

### Option 1 · Install the latest release

Download [MintPower 0.5.5 for Linux Mint](https://github.com/skgasante/MintPower/releases/download/v0.5.5/mintpower_0.5.5_all.deb). Open the folder containing the download in Nemo, right-click an empty area, choose **Open in Terminal**, and run:

```sh
sudo apt update
sudo apt install ./mintpower_0.5.5_all.deb
mintpower --version
```

Keep the `./` so APT treats the filename as a local package. APT resolves dependencies from your existing Mint and Ubuntu repositories.

<details>
<summary>Download and verify the package from the terminal</summary>

```sh
sudo apt install curl
(
  set -eu
  work=$(mktemp -d)
  trap 'find "$work" -depth -delete' EXIT
  cd "$work"
  release=https://github.com/skgasante/MintPower/releases/download/v0.5.5
  curl -fLO "$release/mintpower_0.5.5_all.deb"
  curl -fLO "$release/SHA256SUMS"
  sha256sum -c SHA256SUMS
  chmod 755 "$work"
  sudo apt install ./mintpower_0.5.5_all.deb
)
```

The checksum check must report `OK` before installation starts. The temporary download directory is removed when the command finishes.

</details>

### Option 2 · Use the signed APT repository

For upgrades through APT, follow the [one-time repository setup](docs/install-apt.md). It walks through downloading the archive key, checking its fingerprint, adding the scoped source, and refreshing your package lists. Then run:

```sh
sudo apt install mintpower
apt-cache policy mintpower
```

`apt-cache policy mintpower` shows the available and installed versions. If the GitHub release is newer than the APT candidate, use the GitHub package above to get that release.

### First launch

Open **MintPower** from the Cinnamon menu, or run `mintpower` as your regular user. Starting with 0.5.5, the package registers available shortcuts on the first launch or next Cinnamon X11 sign-in.

| Shortcut | Opens |
|---|---|
| Super+Shift+S | Screen snipper and OCR |
| Super+V | Clipboard Hub |
| Super+Period | Emoji picker |

If a shortcut is already assigned, MintPower preserves it. Open the utility from the app or choose another key in the **Desktop** tab. See the [full shortcut list](#keyboard-profile). Run `mintpower restore-shortcuts` as your regular user to undo the automatic setup.

### Optional features

| Feature | Install |
|---|---|
| Local English transcription and voice typing | `sudo apt install python3-pocketsphinx pocketsphinx-en-us` |
| Nemo file previews | `sudo apt install nemo-preview` |
| Local sharing with paired devices | `sudo apt install kdeconnect` |

English screenshot OCR and FFmpeg are recommended dependencies installed by APT with its default settings. If you used `--no-install-recommends`, install them with `sudo apt install tesseract-ocr tesseract-ocr-eng ffmpeg pulseaudio-utils`.

### Update or uninstall

- **APT repository installs.** Run `sudo apt update`, then `sudo apt install --only-upgrade mintpower`.
- **Direct downloads.** Install the new release's `.deb` with APT as above.
- **Uninstall.** Run `mintpower uninstall` as your regular user to restore desktop integration, then run `sudo apt remove mintpower`. Your settings and pinned history are retained. To remove the APT source and key as well, see [repository removal](docs/install-apt.md#remove-the-package-and-repository).

### Development checkout

Clone the repository into a permanent directory and run `./mintpower-launch install` as your regular user. Start it with `./mintpower-launch`. Run `./mintpower-launch uninstall` before moving the checkout or switching to the Debian package.

## Project documentation

- [System and reuse assessment](docs/assessment.md)
- [Architecture and integration](docs/architecture.md)
- [Roadmap and implementation tracker](docs/roadmap.md)
- [Test plan and evidence](docs/testing.md)

## Optional integrations and packaging

X11 Window Layouts use wmctrl. Screen Recorder uses FFmpeg and libx264, with optional PulseAudio-compatible PipeWire sources. File Preview uses Nemo Preview for allowlisted formats. Hardware Centre uses WirePlumber and Power Profiles Daemon where available. Mouse Finder and Screen Ruler use PyGObject Cairo.

Run `./packaging/build-deb` to build the reproducible package into `dist/`. The package ships a desktop menu entry and has no maintainer scripts.

Workspace records live in a separate private JSON file beside the settings. Stored targets open after you press Launch. Settings import and export cover module switches and startup.

Where available, Super+Z opens Window Layouts and Super+H opens Voice Typing. Opening the Voice Typing panel does not start audio capture. Speech starts only after pressing Start listening. Quick Share requires installed KDE Connect and a paired peer, and asks before each send. Focus notification suppression is opt-in.

See the [light](docs/settings-Mint-Y-Aqua.png) and [dark](docs/settings-Mint-Y-Dark-Aqua.png) launcher previews.

Screen Studio can copy captures without retaining them in MintPower. If you save a file, its path appears in local history until you clear it. The optional save and notification switches apply to the current panel session. The system clipboard manager follows its own retention rules.

## Keyboard profile

On Cinnamon X11, the packaged defaults register free shortcuts and leave existing bindings in place. Use the **Desktop** tab to choose another binding for a shortcut that was already taken.

| Shortcut | Action |
|---|---|
| Super+Shift+S | Open the fullscreen visual snipping toolbar. |
| Super+V | Open MintPower clipboard history. Click a row or press Enter to paste into the previous X11 window. |
| Super+Period | Open the Emoji tab directly. Clicking an emoji pastes it into the original X11 window and leaves the picker open for another selection. |
| Super+Enter | Open Command Centre with the packaged defaults. |
| Super+Z | Open Window Layouts. |
| Super+H | Open Voice Typing without starting the microphone. |
| Space on a selected Nemo file | Open Nemo Preview. |
| Super+Shift+M | Open MintPower settings. |

The optional `mintpower shortcut-profile` command enables the replacement profile. It can replace known Flameshot and CopyQ bindings, pause CopyQ and move Cinnamon’s window menu to Alt+Shift+Space to use Alt+Space for Command Centre. MintPower records clipboard changes in one event-driven user process. Unpinned history is session-only. Use a row’s pin icon to keep an item across restarts. Pins are stored unencrypted in a user-only file. History skips recognised sensitive clipboard formats, but unmarked secrets can still be captured. Pause history before copying sensitive text.

Run `mintpower restore-shortcuts` to remove automatically added bindings that are still unchanged, turn off automatic registration, and restore settings displaced by the optional replacement profile. Run `mintpower install` to re-enable the packaged defaults.

A normal snip copies the image and saves a private PNG in your Pictures folder under MintPower, without opening an editor. Select OCR Text before dragging to copy recognised English text directly. Enable Studio in the snip toolbar to open the captured image in the full editor. Studio provides selectable OCR results and Edit Tools for annotations, crop, resize, erasing, blur and pixelation. Crop and resize apply existing marks and reset the annotation undo stack. Window capture uses visible desktop pixels in the selected bounds. Wayland and multi-monitor scaling still require separate validation.

[Capture toolbar](docs/capture-overlay.png) · [Capture review](docs/capture-review.png)

Direct paste checks that the original window regained focus and that the selected clipboard owner is still current. It leaves the item on the clipboard if focus changes. For known Linux terminals, single-line text and emoji use the terminal paste shortcut. Multiline terminal text asks for confirmation before sending a paste. Files, images, and unsupported control characters are left on the clipboard for explicit paste in terminals. Copy only is also available in history.

## Recorder

Open the snipper with **Super+Shift+S** and click the record icon. Immediately after Record are independent toggles for Microphone, Device audio, Transcription and Screen video. An additional toggle keeps an audio file with an audio-only transcript. Hover over an icon for its name and state. On X11, the toolbar opens at the top centre of the monitor under the pointer. The gear opens settings below it. Recorder selections are saved automatically and restored the next time you open it.

- **Video** saves an MKV to Videos/MintPower. Leave both audio inputs off for silent video.
- **Audio only** saves AAC in an M4A file to Music/MintPower when Screen video and Transcription are off. Enable Microphone and Device audio together to mix both. The recorder uses the Cinnamon default input and playback device.
- **Transcript only** saves TXT or Markdown to Documents/MintPower when Screen video is off and Transcription is on. PocketSphinx recognises English offline and the recorder streams audio directly to the recogniser without writing a media file. Enable Screen video and Transcription to save video with a separate transcript. To save M4A with a transcript, turn Screen video off and enable Keep audio with transcript.
- The square **Stop** button finalises and saves automatically. **Cancel** discards the current capture. The same cross closes the toolbar when idle.

Video requires X11. Audio and transcription require a PulseAudio-compatible audio service. On the development checkout, the local PocketSphinx installation can be reused. Debian package users need the optional `python3-pocketsphinx` and `pocketsphinx-en-us` packages for transcription.

[Recorder toolbar](docs/recorder-toolbar.png)

## Feedback and startup

Clipboard history closes after a paste, and reopening it reuses its existing window. Super+Period opens the single emoji picker, which stays open while you select more emoji. Super+Period from another window retargets the picker. Image and GIF rows show wide thumbnails beneath their pin and remove controls. GIF previews show a still frame, and pasting sends the original GIF to apps that accept it. The emoji picker uses one category icon row and opens tone choices beside emoji that support them. Category icons jump within one list, starting with Recents. Searching 100 finds 💯. An outside click dismisses the picker. Emoji insertion is silent. OCR and clipboard actions use small, local toasts that omit the contents. Screenshots and recordings keep native desktop notifications, which Cinnamon Do Not Disturb can suppress.

Enable background startup in the Desktop tab to launch MintPower at sign-in without a window or taskbar button. Open it from the menu or with Super+Shift+M when you need the settings window.

## Licensing

MintPower’s original source is published for viewing. A project-wide reuse licence has yet to be selected. Bundled Unicode emoji data is covered by the [Unicode licence](mintpower/data/UNICODE-LICENSE.txt).
