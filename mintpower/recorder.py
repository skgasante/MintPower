"""Compact X11 recorder with independent capture and output choices."""

from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time

from gi.repository import Gdk, GLib, Gtk

from . import toast
from .config import config_path, write_json
from .controls import icon_button
from .history import remember, shelf
from .notifications import send
from .speech import decoder, transcribe
from .tools import text


@dataclass(frozen=True)
class Video:
    display: str
    x: int
    y: int
    width: int
    height: int
    fps: int


def ffmpeg_args(video, audio_inputs, mode, target):
    """Build a capture command with explicit maps for every input combination."""
    arguments = ["ffmpeg", "-n", "-hide_banner", "-loglevel", "error"]
    if video:
        arguments += ["-thread_queue_size", "256", "-f", "x11grab", "-framerate", str(video.fps),
                      "-video_size", f"{video.width}x{video.height}", "-i",
                      f"{video.display}+{video.x},{video.y}"]
    for audio in audio_inputs:
        arguments += list(audio)
    index = int(video is not None)
    audio_map = None
    if len(audio_inputs) == 2:
        # Resample each clock to keep simultaneous PipeWire sources aligned.
        filters = (
            f"[{index}:a]aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo[mic];"
            f"[{index + 1}:a]aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo[system];"
            "[mic][system]amix=inputs=2:duration=longest:normalize=1[mixed]"
        )
        arguments += ["-filter_complex", filters]
        audio_map = "[mixed]"
    elif audio_inputs:
        audio_map = f"{index}:a:0"

    if video:
        arguments += ["-map", "0:v:0", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                      "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-threads", "2"]
    if audio_map:
        arguments += ["-map", audio_map]
    elif video:
        arguments += ["-an"]

    if mode == "transcript":
        return [*arguments, "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"]
    if audio_map:
        arguments += ["-c:a", "aac", "-b:a", "160k"]
    return [*arguments, "-f", "matroska" if mode == "video" else "ipod", str(target)]


def pulse_input(source):
    return ("-thread_queue_size", "256", "-f", "pulse", "-i", source)


def audio_sources(microphone, system):
    sources = []
    if microphone:
        mic = subprocess.check_output(["pactl", "get-default-source"], text=True, timeout=2).strip()
        if not mic or mic.endswith(".monitor"):
            raise ValueError("Select a physical microphone as Cinnamon’s default input.")
        sources.append(pulse_input(mic))
    if system:
        sink = subprocess.check_output(["pactl", "get-default-sink"], text=True, timeout=2).strip()
        if not sink:
            raise ValueError("No default playback device was found.")
        sources.append(pulse_input(sink + ".monitor"))
    return sources


def recording_args(display, width, height, x, y, fps, source, target):
    return ffmpeg_args(Video(display, x, y, width, height, fps),
                       [pulse_input(source)] if source else [], "video", target)


def default_folder(mode):
    directories = {"video": (GLib.UserDirectory.DIRECTORY_VIDEOS, "Videos"),
                   "audio": (GLib.UserDirectory.DIRECTORY_MUSIC, "Music"),
                   "transcript": (GLib.UserDirectory.DIRECTORY_DOCUMENTS, "Documents")}
    category, fallback = directories[mode]
    return Path(GLib.get_user_special_dir(category) or Path.home() / fallback) / "MintPower"


def publish(source, target):
    source.chmod(0o600)
    os.link(source, target)


class Recording:
    """Capture privately and publish files only after a successful Stop."""

    def __init__(self, mode, video, inputs, folder, markdown, also_transcribe, finished):
        self.mode = mode
        self.video = video
        self.inputs = inputs
        self.folder = folder
        self.markdown = markdown
        self.also_transcribe = also_transcribe
        self.finished = finished
        self.lock = threading.Lock()
        self.cancelled = threading.Event()
        self.stop_requested = False
        self.process = None
        self.done = False

    def start(self):
        threading.Thread(target=self.run, daemon=False).start()

    def stop(self):
        with self.lock:
            self.stop_requested = True
            if self.process and self.process.poll() is None:
                try:
                    self.process.stdin.write(b"q\n")
                    self.process.stdin.flush()
                except (BrokenPipeError, OSError, AttributeError):
                    pass

    def cancel(self):
        with self.lock:
            if self.done:
                return
            self.cancelled.set()
            if self.process and self.process.poll() is None:
                try:
                    process = self.process
                    process.terminate()
                    watchdog = threading.Timer(2, self.kill_if_running, args=(process,))
                    watchdog.daemon = True
                    watchdog.start()
                except ProcessLookupError:
                    pass

    @staticmethod
    def kill_if_running(process):
        if process.poll() is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass

    def process_output(self, process, model, target):
        with target.open("w", encoding="utf-8") as handle:
            if self.markdown:
                handle.write("# Transcript\n\n")
            for phrase in transcribe(model, iter(lambda: process.stdout.read(3200), b"")):
                if self.cancelled.is_set():
                    break
                handle.write(phrase + ("\n\n" if self.markdown else "\n"))

    def run(self):
        outputs = []
        warning = ""
        try:
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.TemporaryDirectory(prefix=".mintpower-recording-", dir=self.folder) as stage:
                outputs, warning = self.run_in(Path(stage))
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            warning = str(error)
        finally:
            with self.lock:
                self.done = True
            GLib.idle_add(self.finished, outputs, warning, self.cancelled.is_set())

    def run_command(self, arguments, log, model=None, transcript=None):
        with log.open("wb") as errors:
            with self.lock:
                if self.cancelled.is_set() or (self.stop_requested and self.process is None and model is not None):
                    return False, ""
                process = subprocess.Popen(
                    arguments, stdin=subprocess.PIPE, stdout=subprocess.PIPE if model else subprocess.DEVNULL,
                    stderr=errors,
                )
                self.process = process
                if self.stop_requested and model is None:
                    process.stdin.write(b"q\n")
                    process.stdin.flush()
            try:
                if model:
                    self.process_output(process, model, transcript)
                result = process.wait(timeout=3 if self.cancelled.is_set() else None)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                process.stdin.close()
                if process.stdout:
                    process.stdout.close()
        with log.open("rb") as errors:
            errors.seek(max(0, log.stat().st_size - 4096))
            diagnostic = errors.read().decode(errors="replace").strip()
        return result == 0, diagnostic

    def run_in(self, stage):
        suffix = {"video": ".mkv", "audio": ".m4a", "transcript": ".md" if self.markdown else ".txt"}[self.mode]
        stem = datetime.now().strftime("Recording-%Y%m%d-%H%M%S") + "-" + stage.name[-8:]
        target = stage / ("capture" + suffix)
        model = decoder() if self.mode == "transcript" else None
        ok, diagnostic = self.run_command(ffmpeg_args(self.video, self.inputs, self.mode, target),
                                          stage / "ffmpeg.log", model, target)
        if self.cancelled.is_set():
            return [], ""
        if not ok or not target.is_file():
            return [], diagnostic or "No recording was produced."

        outputs = []
        warning = ""
        transcript = None
        if self.also_transcribe:
            transcript = stage / ("transcript.md" if self.markdown else "transcript.txt")
            try:
                with self.lock:
                    self.stop_requested = False
                conversion = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(target),
                              "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"]
                ok, diagnostic = self.run_command(conversion, stage / "speech.log", decoder(), transcript)
                if not ok:
                    transcript = None
                    warning = diagnostic or "Could not create a transcript."
            except (RuntimeError, OSError) as error:
                transcript = None
                warning = str(error)
        with self.lock:
            if self.cancelled.is_set():
                return [], ""
            for staged in (target, transcript):
                if staged is not None:
                    output = self.folder / (stem + staged.suffix)
                    try:
                        publish(staged, output)
                    except OSError as error:
                        warning = str(error)
                        break
                    outputs.append(output)
            self.done = True
        return outputs, warning


def combo(items):
    result = Gtk.ComboBoxText()
    for key, label in items:
        result.append(key, label)
    result.set_active(0)
    return result


def recording(app, window, box):
    x11 = os.environ.get("XDG_SESSION_TYPE") == "x11"
    if not shutil.which("ffmpeg"):
        box.add(text("Recording requires FFmpeg."))
        return
    window.set_decorated(False)
    window.set_resizable(False)
    window.set_keep_above(True)
    window.set_skip_taskbar_hint(True)
    window.set_type_hint(Gdk.WindowTypeHint.UTILITY)
    window.set_default_size(355, 58)
    window.get_style_context().add_class("capture-window")
    box.set_spacing(0)
    box.set_margin_start(9)
    box.set_margin_end(9)
    box.set_margin_top(7)
    box.set_margin_bottom(7)
    display = window.get_display()
    window.set_position(Gtk.WindowPosition.CENTER)
    preferences_path = config_path().with_name("recorder.json")
    try:
        with preferences_path.open(encoding="utf-8") as handle:
            preferences = json.loads(handle.read(65537))
        if not isinstance(preferences, dict):
            preferences = {}
    except (OSError, ValueError):
        preferences = {}
    preferences_warning = False

    def active_monitor():
        pointer = display.get_default_seat().get_pointer()
        _, x, y = pointer.get_position()
        return display.get_monitor_at_point(x, y)

    def centre(toolbar_window):
        if x11:
            area = active_monitor().get_workarea()
            width, _ = toolbar_window.get_size()
            toolbar_window.move(area.x + (area.width - width) // 2, area.y + 12)

    window.connect("map", centre)
    toolbar = Gtk.Box(spacing=5)
    toolbar.get_style_context().add_class("capture-toolbar")
    box.add(toolbar)
    timer = Gtk.Label(label="00:00", width_chars=5)
    timer.get_style_context().add_class("capture-timer")
    mover = Gtk.EventBox()
    mover.add(timer)
    mover.set_tooltip_text("Recording time. Drag to move the toolbar.")
    mover.connect("button-press-event", lambda _, event: window.begin_move_drag(
        event.button, round(event.x_root), round(event.y_root), event.time
    ) or True if event.button == 1 else False)

    settings = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
    monitors = combo((str(index), display.get_monitor(index).get_model() or f"Display {index + 1}")
                     for index in range(display.get_n_monitors()))
    area_type = combo((("display", "Entire display"), ("rectangle", "Custom rectangle"), ("window", "Window bounds")))
    region = Gtk.Entry(placeholder_text="x,y,width,height")
    target_window = Gtk.ComboBoxText()
    quality = combo((("15", "15 fps"), ("30", "30 fps")))
    markdown = combo((("txt", "Plain text (.txt)"), ("md", "Markdown (.md)")))
    folder_picker = Gtk.FileChooserButton(title="Recording folder", action=Gtk.FileChooserAction.SELECT_FOLDER)
    session = None
    closing = False
    started = 0.0
    clock_id = 0

    video_settings = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
    video_settings.set_no_show_all(True)
    for widget in (text("Display"), monitors, text("Area"), area_type, region, target_window, text("Frame rate"), quality):
        video_settings.add(widget)
        widget.show()

    def update_area(*_):
        area = area_type.get_active_id()
        region.set_visible(area == "rectangle")
        target_window.set_visible(area == "window")
        if area == "window":
            target_window.remove_all()
            matches = []
            try:
                output = subprocess.check_output(["wmctrl", "-l"], text=True, timeout=1)
                for line in output.splitlines():
                    fields = line.split(None, 3)
                    if len(fields) == 4 and fields[-1] != window.get_title():
                        target_window.append(fields[0], fields[-1])
                        if fields[-1] == preferences.get("window_title"):
                            matches.append(fields[0])
                if len(matches) == 1:
                    target_window.set_active_id(matches[0])
            except (OSError, subprocess.SubprocessError):
                pass

    area_type.connect("changed", update_area)
    settings.add(video_settings)
    for widget in (text("Transcript format"), markdown, text("Save to"), folder_picker):
        settings.add(widget)
    update_shelf = shelf(settings, "recordings")
    scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                 vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                 propagate_natural_width=True, propagate_natural_height=True)
    scroller.add(settings)
    dropdown = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                            transition_duration=120)
    dropdown.set_no_show_all(True)
    dropdown.add(scroller)
    scroller.show_all()

    def hide_collapsed(revealer, _):
        if not revealer.get_reveal_child() and not revealer.get_child_revealed():
            revealer.hide()

    dropdown.connect("notify::child-revealed", hide_collapsed)
    box.add(dropdown)

    def fit_settings(*_):
        monitor = display.get_monitor_at_window(window.get_window())
        workarea = monitor.get_workarea()
        _, y = window.get_position()
        toolbar_height = toolbar.get_allocated_height() + box.get_margin_top() + box.get_margin_bottom()
        available = workarea.y + workarea.height - y - toolbar_height
        scroller.set_max_content_height(max(60, available - 18))

    def toggle_settings(control):
        if control.get_active():
            fit_settings()
            dropdown.show()
        dropdown.set_reveal_child(control.get_active())
        if not control.get_active() and not dropdown.get_child_revealed():
            dropdown.hide()

    gear = icon_button("Recording settings", "emblem-system-symbolic", None, toggle=True)
    gear.connect("toggled", toggle_settings)

    def output_mode():
        if screen.get_active():
            return "video"
        return "transcript" if local_text.get_active() and not save_audio.get_active() else "audio"

    def refresh(*_):
        video_settings.set_visible(screen.get_active())
        save_audio.set_sensitive(session is None and local_text.get_active() and not screen.get_active())
        has_audio = microphone.get_active() or system.get_active()
        can_record = has_audio or (screen.get_active() and not local_text.get_active())
        begin.set_sensitive(session is None and can_record)
        if session is None:
            message = "Record"
            if not can_record:
                message = ("Enable microphone or device audio for transcription" if local_text.get_active()
                           else "Enable screen video, microphone, or device audio")
            begin.set_tooltip_text(message)
        folder_picker.set_tooltip_text(f"Default: {default_folder(output_mode())}")

    def option(label, on_icon, off_icon):
        control = icon_button(label, off_icon, None, toggle=True)
        control.get_style_context().add_class("record-option")

        def changed(*_):
            enabled = control.get_active()
            control.get_child().set_from_icon_name(on_icon if enabled else off_icon, Gtk.IconSize.BUTTON)
            control.set_tooltip_text(f"{label} · {'On' if enabled else 'Off'}")
            refresh()

        control.connect("toggled", changed)
        control.set_tooltip_text(f"{label} · Off")
        return control

    microphone = option("Microphone", "audio-input-microphone-symbolic", "microphone-sensitivity-muted-symbolic")
    system = option("Device audio", "audio-volume-high-symbolic", "audio-volume-muted-symbolic")
    local_text = option("Transcription", "text-x-generic-symbolic", "text-x-generic-symbolic")
    screen = option("Screen video", "video-x-generic-symbolic", "video-x-generic-symbolic")
    save_audio = option("Keep audio with transcript", "audio-x-generic-symbolic", "audio-x-generic-symbolic")

    def geometry():
        monitor = display.get_monitor(int(monitors.get_active_id()))
        dimensions = monitor.get_geometry()
        scale = monitor.get_scale_factor()
        x, y, width, height = [value * scale for value in (dimensions.x, dimensions.y, dimensions.width, dimensions.height)]
        area = area_type.get_active_id()
        if area == "rectangle":
            try:
                left, top, w, h = [int(part.strip()) for part in region.get_text().split(",")]
            except ValueError as error:
                raise ValueError("Enter a rectangle as x,y,width,height.") from error
            if not (left >= 0 and top >= 0 and w >= 32 and h >= 32 and left + w <= width and top + h <= height):
                raise ValueError("The rectangle must fit within the display.")
            x, y, width, height = x + left, y + top, w, h
        if area == "window":
            xid = target_window.get_active_id()
            if not xid:
                raise ValueError("Select a window to record.")
            info = subprocess.check_output(["xwininfo", "-id", xid], text=True, timeout=2,
                                           env={**os.environ, "LC_ALL": "C"})
            values = re.findall(r"^\s*(?:Absolute upper-left X|Absolute upper-left Y|Width|Height):\s*(-?\d+)",
                                info, re.MULTILINE)
            if len(values) != 4:
                raise ValueError("Could not read the selected window’s geometry.")
            x, y, width, height = map(int, values)
        return Video(display.get_name(), x, y, width, height, int(quality.get_active_id()))

    def set_recording(active):
        for control in (microphone, system, local_text):
            control.set_sensitive(not active)
        screen.set_sensitive(x11 and not active)
        if active and gear.get_active():
            gear.set_active(False)
        gear.set_sensitive(not active)
        refresh()
        stop_button.set_sensitive(active)
        cancel_button.set_tooltip_text("Cancel without saving" if active else "Close recorder")
        cancel_button.get_accessible().set_name(cancel_button.get_tooltip_text())
        cancel_button.set_sensitive(True)

    def elapsed():
        seconds = int(time.monotonic() - started)
        timer.set_text(f"{seconds // 60:02d}:{seconds % 60:02d}")
        return GLib.SOURCE_CONTINUE

    def finished(paths, warning, cancelled):
        nonlocal session, clock_id
        session = None
        if clock_id:
            GLib.source_remove(clock_id)
            clock_id = 0
        if not closing:
            set_recording(False)
            timer.set_text("00:00")
        if paths:
            for path in paths:
                try:
                    remember("recordings", path)
                except OSError:
                    pass
            if not closing:
                update_shelf()
            send("Transcript saved" if paths[0].suffix in (".txt", ".md") else "Recording saved",
                 "\n".join(str(path) for path in paths), "document-save-symbolic", app)
        if warning and not cancelled:
            send("Recording incomplete" if paths else "Recording failed", warning, "dialog-error-symbolic", app)
        if cancelled:
            toast.show("Cancelled", None if closing else toast.widget_anchor(cancel_button), app)
        if closing:
            window.destroy()
        app.release()

    def start(_):
        nonlocal session, started, clock_id
        mode = output_mode()
        try:
            inputs = audio_sources(microphone.get_active(), system.get_active())
            if (mode != "video" or local_text.get_active()) and not inputs:
                raise ValueError("Enable microphone or device audio on the recorder toolbar.")
            video = geometry() if mode == "video" else None
            directory = folder_picker.get_filename()
            folder = Path(directory) if directory else default_folder(mode)
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            send("Cannot record", str(error), "dialog-error-symbolic", app)
            return
        session = Recording(mode, video, inputs, folder, markdown.get_active_id() == "md",
                            mode != "transcript" and local_text.get_active(), finished)
        app.hold()
        started = time.monotonic()
        set_recording(True)
        clock_id = GLib.timeout_add(250, elapsed)
        send("Recording started" if mode != "transcript" else "Transcription started",
             icon="media-record-symbolic", app=app)
        session.start()

    def stop(_):
        if session:
            stop_button.set_sensitive(False)
            session.stop()

    def cancel(_):
        if session:
            stop_button.set_sensitive(False)
            cancel_button.set_sensitive(False)
            session.cancel()
        else:
            window.close()

    def close(*_):
        nonlocal closing
        if session:
            closing = True
            session.cancel()
            return True
        return False

    begin = icon_button("Record", "media-record-symbolic", start)
    begin.get_style_context().add_class("record-action")
    stop_button = icon_button("Stop", "media-playback-stop-symbolic", stop)
    cancel_button = icon_button("Close recorder", "window-close-symbolic", cancel)
    separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
    for widget in (begin, microphone, system, local_text, screen, save_audio, separator, stop_button, cancel_button, mover, gear):
        toolbar.add(widget)
    window.connect("delete-event", close)
    window.connect("destroy", lambda *_: session.cancel() if session else None)
    combos = {"display": monitors, "area": area_type, "frame_rate": quality, "transcript_format": markdown}
    switches = {"microphone": microphone, "device_audio": system, "transcription": local_text,
                "keep_audio": save_audio}
    if x11:
        switches["screen_video"] = screen
    else:
        screen.set_tooltip_text("Screen video requires X11")

    for key, control in combos.items():
        value = preferences.get(key)
        if isinstance(value, str):
            control.set_active_id(value)
    if isinstance(preferences.get("rectangle"), str):
        region.set_text(preferences["rectangle"])
    folder = preferences.get("folder")
    if isinstance(folder, str) and Path(folder).is_absolute() and Path(folder).is_dir():
        folder_picker.set_filename(folder)
    for key, control in switches.items():
        value = preferences.get(key)
        control.set_active(value if type(value) is bool else key == "screen_video")
    update_area()
    set_recording(False)

    def persist(key, value):
        nonlocal preferences_warning
        if key in preferences and preferences[key] == value:
            return
        preferences[key] = value
        try:
            write_json(preferences, preferences_path)
            preferences_warning = False
        except OSError as error:
            if not preferences_warning:
                send("Recorder settings could not be saved", str(error), "dialog-error-symbolic", app)
                preferences_warning = True

    def scroll_settings(_, event):
        scroller.event(event)
        return True

    for control in (*combos.values(), target_window):
        control.connect("scroll-event", scroll_settings)
    for key, control in combos.items():
        control.connect("changed", lambda widget, name=key: persist(name, widget.get_active_id()))
    for key, control in switches.items():
        control.connect("toggled", lambda widget, name=key: persist(name, widget.get_active()))
    region.connect("changed", lambda widget: persist("rectangle", widget.get_text()))
    folder_picker.connect("file-set", lambda widget: persist("folder", widget.get_filename()))
    target_window.connect("changed", lambda widget: persist("window_title", widget.get_active_text())
                          if widget.get_active_id() else None)
