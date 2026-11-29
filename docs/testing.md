# Test plan

Run automated tests in an isolated session with a temporary XDG configuration, memory GSettings backend and Xvfb, using the system Python. Test real Cinnamon separately for key grab, session inhibitor and clipboard manager behavior.

| Area | Verification |
|---|---|
| Config and installation | Version/schema rejection, round-trip and private mode, application and startup desktop files, shortcut conflicts, uninstall preserving unrelated files. |
| Module lifecycle | Launch via menu or settings, reopen, explicitly disable while running, exit on close, inspect processes after all panels close. |
| Screen Studio | Sample synthetic desktop or use a deliberately chosen test image. Verify fullscreen, selected area, docked/window targets, delayed timing, cancel, destinations, and missing backend. |
| Symbols and colour | Search including Greek/math and multi-codepoint emoji, copy to another process, dismiss panel, verify sampled colours and conversion values. |
| Awake | Confirm session bus inhibitor exists only while active, test stop and closure, then test timed expiry and session logout. |
| Display and accessibility | Test keyboard traversal, screen reader, light and dark GTK themes, 1× and 2×, multiple monitors, and separate X11 and Wayland sessions. |
| End-to-end | Check persistence across restart and remove the application through its uninstall path. Report actual limitations and deferred tests. |
| Performance | Measure process RSS and CPU ticks while settings are open, then verify zero suite processes after close. Compare steady-state battery-only trials with matched brightness and workload before estimating energy overhead. |

## Verified on 2026-11-26

- `./tests/run` passed 9 automated tests. The UI suite constructed all five module panels and the settings panel in light and dark. It exercised Unicode clipboard copy, red HEX/RGB/HSL conversion, fullscreen capture of a synthetic X11 display into the clipboard, and Command Centre dispatch against a controlled test application object.
- Actual Cinnamon X11 session opened MintPower through its application entry and dispatched Super+Shift+M to its window. The uninstall round trip restored the original custom shortcut list in the same order. The suite was reinstalled afterwards.
- `./tests/live-awake` acquired an actual Cinnamon session inhibitor, released it on explicit stop, started again, and released it on remote module close.
- Remaining manual checks include window/area capture and cancellation, real eyedropper sampling, CopyQ interactions, launch of arbitrary desktop applications, timer expiry, startup after login, Wayland, screen-reader operation, scaling and additional monitors. The host accessibility-bus endpoint warned that its socket was unavailable during live launches, so screen-reader behavior remains unverified.

## Resource measurements

Host before install had 4,613 MiB RAM in use and 27,285 MiB available. Three one-second host CPU samples were 64–71% idle. After install and closing MintPower, three samples were 75–80% idle. The host workload varied, so these snapshots cannot attribute a difference to MintPower.

The settings process held 61,228 KiB RSS and accrued 0 CPU ticks during an eight-second idle interval. After closing the window, no MintPower process remained. Measurements include toolkit memory mapped into the process and are specific to this host.

UPower reported about 47.49 W before and 47.52 W after while the battery was **charging**. These are battery charging rates. There is no matched battery-discharge or wall-power measurement for installation overhead. The suite made no graphics or power-profile changes.

## Version 0.2.0 verification

- The expanded suite exercises all panels in both GTK colour preferences. Additional regressions cover restricted arithmetic, table and PDF text transformations, and workspace save/reload/launch dispatch.
- FFmpeg produced a playable H.264 320×240 MKV from an isolated X11 display and closed cleanly. Audio, finalise from the UI, and scaling remain to test on live hardware.
- Ubuntu’s Tesseract and English data were extracted to ignored private project storage. OCR recovered MINTPOWER 123 from a locally generated test image. UI selection and other languages remain unverified.
- Two independent binary Debian builds matched byte for byte. The launcher ran from an extracted package. The active installation still uses the user-scoped checkout.
- The previously measured 0.1.0 resource baseline remains historical. Follow-up power tests require a matched discharging workload.
- The final 0.2.0 automated run passed 13 tests. The live Cinnamon launcher loaded the redesigned window, and Awake again acquired and released its inhibitor.
- The 0.2.0 settings process measured 62,404–62,684 KiB RSS and consumed 15 CPU ticks in a five-second sample beginning one second after launch. With 100 ticks per second, that is about 3% of one logical CPU during the sample. Closing the window left no MintPower process. The battery was fully charged on AC, so this run does not establish battery overhead.

## Version 0.3.0 verification

- Inspected actual screenshots of the two-column dashboard using Mint-Y-Aqua and Mint-Y-Dark-Aqua on a synthetic display. These previews contain no personal desktop content.
- Cinnamon dispatched Super+Z to Window Layouts and Super+H to Voice Typing. The voice panel remained stopped while testing shortcut dispatch. Original shortcut entries remain in place.
- Tested that Focus restores the original notification state on stop and close with a memory settings backend. Actual Cinnamon notification and forced-exit recovery were not toggled during testing.
- Verified the PocketSphinx decoder on a synthesized hello world utterance. No physical microphone or system-audio content was captured. Real transcription accuracy and latency remain unmeasured.
- Rechecked recording of a synthetic area and the live Awake inhibitor. Window recording while moving the target, presenter overlays on external displays, and new Hardware Centre state-changing controls still require targeted live validation.
- KDE Connect requires a separately paired peer. No data was sent. Ollama stays disabled by default. Its filtering was tested without asking the installed service to start a model.
- On the live Cinnamon desktop, the settled 0.3.0 launcher maintained 68,324 KiB RSS and accumulated zero CPU ticks in five seconds. It left no process after close. Confirmed no matched battery-discharge measurement.
- The synthetic screenshot regression verified both clipboard image data and an opt-in PNG saved to a temporary Pictures directory. History tests use temporary XDG state and do not access real captures.
- Final 0.3.0 regression run passed 21 tests. Two independently staged final Debian packages matched byte for byte, and the extracted launcher reported version 0.3.0.

## Version 0.4.0 verification

- Live Cinnamon dispatched Super+V, Super+Period, Super+Shift+S, Alt+Space, Super+Z and Super+H. The targeted emoji entry point was separately verified to select the Emoji tab. Nemo Space opened the native preview for a selected synthetic PNG.
- Screen Studio rendered its toolbar and native review canvas on a test desktop. A real GTK drag produced a 640×301 clipboard image. The Extract Text button ran local Tesseract, opened the recognised text dialog and copied MINTPOWER 123.
- Clipboard monitoring captured a generated text sample and round-tripped local file references. The test suite verifies emoji sequences, deduplication, pins and history limits. Unmarked sensitive clipboard content cannot be reliably identified.
- The live clipboard daemon held 89,904 KiB RSS and accrued zero CPU ticks in five seconds with both panels closed. No matched battery benchmark.
- CopyQ’s autostart and conflicting shortcuts were backed up. The original database was kept and no contents were migrated.
- Unicode emoji data is from Unicode Emoji 16.0 and the included Unicode License V3 notice covers redistribution of that data.

## Version 0.4.1

The screenshot toolbar and review now both label their text action OCR Text. The visual regression checks both entry points and verifies embedded selectable results and the Copy text action against a synthetic capture. Screen Studio’s menu entry uses the same native snipper on X11.

## Version 0.4.2

- The live clipboard service was restarted with the user’s approval. Saved text history and the CopyQ archive were left in place.
- In an isolated X11 desktop with Metacity, actual mouse clicks pasted a history row and an emoji into a separate GTK app. The test also verified emoji paste in Tilix and confirmed that a different focused window did not receive a scheduled paste.
- A synthetic rectangle snip saved a PNG and put the same capture on the clipboard without opening Studio. Direct OCR copied the fixture text without an editor window or persistent capture. A separate test exercised explicit Studio and its embedded OCR pane.
- The quick capture clipboard owner uses Ubuntu’s xclip package. The development checkout uses a local extracted copy. The Debian package declares xclip and libxtst6 as runtime dependencies.
- Separate post-exit checks read the PNG and recognised text through xclip after the capture application had exited. The final automated regression suite also passed.

## Version 0.4.3

- Nested X11 mouse tests pasted two different emoji into the same GTK receiver without reopening the independent Super+Period picker. Separate history row tests pasted text and a synthetic 413×257 image, checked the source pixel values, and confirmed that Clipboard Hub closed in both cases.
- Native notification calls reached a private test notification service for a successful screenshot and for real FFmpeg recording start and successful completion. The live Cinnamon notification service separately accepted a MintPower test message.
- The startup test observed Iconic window state under Metacity and Normal state when the same settings window was reopened. The live user autostart entry runs the minimized startup command.
- All 24 regression tests passed. Two independently rebuilt Debian packages matched.

## Version 0.4.4

- The standalone emoji picker emits no toast or desktop notification. Repeated clicks still pasted into the same GTK target. The click path no longer writes emoji history to disk or requests clipboard-manager storage before pasting.
- A synthetic OCR selection produced a small “Text copied” toast at the selection coordinates. OCR text remained readable after the capture process exited.
- Clipboard history local toasts use a native empty X11 input region. The X11 paste regression verified that an overlapping toast did not obstruct a following emoji click.
- Screenshot and recording notifications continued to reach the test notification service. Independent package builds matched.

## Version 0.4.5

- Metacity reported Iconic for both startup and a duplicate startup invocation. A normal launch restored the same window.
- In the running Cinnamon session, the window manager reported a hidden startup window without confirming the GTK iconified state. The fallback left the window unmapped, and a normal launch restored that same window. No sign-out or reboot was triggered.

## Version 0.4.6

- Repeated activation reused a single Clipboard Hub window and a single Emoji Picker window. The hub no longer contains a second emoji grid.
- Actual X11 row clicks pasted text and an image into a separate GTK client and single-line text into Tilix. The tests passed using both Metacity and Muffin with an isolated display, using synthetic content.
- Paste targets the source window explicitly, then checks the current focus and clipboard owner again before sending. The focus guard test left an unrelated window untouched.


## Version 0.5.0

- `tests/check-recorder-modes` uses two private PipeWire playback monitors with distinct synthetic tones. Both frequencies were measured in audio-only M4A and in the audio track of X11 MKV. No physical microphone is needed by the test.
- The same test exercises the real local PocketSphinx decoder with synthetic speech. It checks plain text, Markdown, an audio file with a sidecar transcript, and transcript-only output with no media or staging files left behind.
- `tests/check-notifications` clicks the GTK Record, Stop and Cancel controls. It checks silent H.264 video, screenshot and recording notifications, and removal of staging files after cancellation.
- The recorder toolbar was rendered using the Mint-Y-Dark-Aqua theme in nested X11. Its rendered size is 369 × 58 pixels. The recorder uses no persistent process of its own when closed. The idle toolbar used 0.026 CPU seconds over five seconds, about 0.5% of one core, with 118 MiB RSS in a nested X11 session. This is one sample without a battery comparison.
- All 24 regression tests passed. The snipper PNG, direct OCR, and X11 clipboard insertion fixtures also passed. Two independent Debian package builds matched.

## Version 0.5.1

- The isolated GTK test checks the toolbar order, independent microphone and device audio states, and dispatch of transcript-only versus M4A plus transcript. It also records and cancels a silent video using the revised toolbar.

## Version 0.5.2

- The recorder geometry test passed in isolated X11 with Cinnamon’s Muffin window manager at 800 × 620. It checked centring in the monitor work area, opening settings below the toolbar without moving it, and keeping settings within the work area.

## Version 0.5.4

- The GTK clipboard test verifies media thumbnails, per-row pin icons, pinned-only restore, and the original GIF bytes on the clipboard.
- The emoji test searches for 100, selects 💯, opens Recents, and checks that the selection survives reopening.
- Inspected synthetic Mint-Y screenshots of the icon rows and wider clipboard media cards. The X11 paste fixture still passed with the larger rows.
- The tone controls are now attached to each emoji that supports variants. The fixture verifies opening the chooser without immediately pasting, then selecting and inserting the exact variant.
- The emoji category regression verifies that Recents, Frequently used and the standard categories share one scroll view. The X11 fixture verifies ordinary picks, a tone variant, and dismissal on an outside click even after focus returned to the receiving app.
- The release package built twice with identical bytes. A Mint 22.3 APT dry run resolved dependencies and proposed no upgrades or removals. The extracted package's launcher, desktop entry, user-level installation and removal passed in an isolated X11 session.

## Version 0.5.5

- The packaged launcher registered the three primary shortcuts in an isolated Cinnamon X11 session on first launch. The rollback removed the defaults, and running the session setup again respected the user's opt-out.
- Unit tests verified that automatic setup preserves conflicting and subsequently edited shortcuts, and retains Cinnamon's native Alt+Space binding.


## Background startup

- `tests/check-startup` verifies that the sign-in and duplicate startup commands leave no window, a regular launch displays a window in the same process, and a later startup command leaves the manually opened window alone. Both Muffin and Metacity paths are supported.
