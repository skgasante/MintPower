"""Explicit, local speech sessions using PulseAudio and PocketSphinx."""

import importlib
from pathlib import Path
import shutil
import subprocess
import sys
import threading

from gi.repository import GLib, Gtk

from .controls import icon_button
from .tools import copy, text


def decoder():
    private = Path(__file__).resolve().parents[1] / ".local-tools/speech/usr"
    modules = private / "lib/python3/dist-packages"
    if modules.is_dir():
        sys.path.append(str(modules))
    try:
        sphinx = importlib.import_module("pocketsphinx")
    except ImportError as error:
        raise RuntimeError("Install python3-pocketsphinx and pocketsphinx-en-us to transcribe offline.") from error
    model = Path("/usr/share/pocketsphinx/model/en-us")
    if not model.is_dir():
        model = private / "share/pocketsphinx/model/en-us"
    acoustic = model / "en-us"
    language = model / "en-us.lm.bin"
    words = model / "cmudict-en-us.dict"
    if not all(path.exists() for path in (acoustic, language, words)):
        raise RuntimeError("The PocketSphinx English model is unavailable.")
    configuration = sphinx.Decoder.default_config()
    for key, value in (("-hmm", acoustic), ("-lm", language), ("-dict", words), ("-logfn", "/dev/null")):
        configuration.set_string(key, str(value))
    return sphinx.Decoder(configuration)


def transcribe(model, chunks):
    """Yield finalized phrases without keeping the original audio."""
    model.start_utt()
    duration = 0
    silence = 0
    speech = False
    for chunk in chunks:
        model.process_raw(chunk, False, False)
        duration += len(chunk)
        if model.get_in_speech():
            speech = True
            silence = 0
        else:
            silence += len(chunk)
        if duration >= 320000 or (speech and silence >= 22400):
            model.end_utt()
            match = model.hyp()
            if match and match.hypstr:
                yield match.hypstr
            model.start_utt()
            duration = silence = 0
            speech = False
    model.end_utt()
    match = model.hyp()
    if match and match.hypstr:
        yield match.hypstr


def speech_panel(captions, app, window, box):
    status = text("Stopped. Audio capture begins only when you press Start.")
    status.get_style_context().add_class("speech-status")
    console = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    console.get_style_context().add_class("caption-text")
    buffer = console.get_buffer()
    scroll = Gtk.ScrolledWindow(min_content_height=200)
    scroll.add(console)
    punctuation = Gtk.CheckButton(label="Add a period after each phrase")
    cancelled = threading.Event()
    lock = threading.Lock()
    process = None
    working = False

    def finished(message):
        nonlocal working
        working = False
        if window.get_application():
            start.set_sensitive(True)
            stop_button.set_sensitive(False)
            status.set_text(message)
        return GLib.SOURCE_REMOVE

    def append(phrase):
        if not window.get_application():
            return GLib.SOURCE_REMOVE
        if punctuation.get_active():
            phrase = phrase[:1].upper() + phrase[1:] + "."
        buffer.insert(buffer.get_end_iter(), phrase + ("\n" if captions else " "))
        if buffer.get_char_count() > 50000:
            buffer.delete(buffer.get_start_iter(), buffer.get_iter_at_offset(10000))
        mark = buffer.create_mark(None, buffer.get_end_iter(), False)
        console.scroll_to_mark(mark, 0.01, False, 0, 1)
        buffer.delete_mark(mark)
        return GLib.SOURCE_REMOVE

    def run():
        nonlocal process
        message = "Audio capture stopped."
        try:
            model = decoder()
            with lock:
                if cancelled.is_set():
                    return
                source = "@DEFAULT_MONITOR@" if captions else "@DEFAULT_SOURCE@"
                child = subprocess.Popen(["parec", "--raw", f"--device={source}", "--format=s16le",
                                          "--rate=16000", "--channels=1"],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                process = child
            GLib.idle_add(lambda: status.set_text("Listening · system audio" if captions else "Listening · microphone")
                          if window.get_application() and not cancelled.is_set() else None)
            try:
                for phrase in transcribe(model, iter(lambda: child.stdout.read(3200), b"")):
                    GLib.idle_add(append, phrase)
            finally:
                child.stdout.close()
                if child.poll() is None:
                    child.terminate()
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                with lock:
                    process = None
            if child.returncode and not cancelled.is_set():
                message = "The selected audio device could not be read."
        except Exception as error:
            message = str(error)
        finally:
            GLib.idle_add(finished, message)

    def begin(_):
        nonlocal working
        if working:
            return
        if not shutil.which("parec"):
            status.set_text("Install pulseaudio-utils to use audio capture.")
            return
        working = True
        cancelled.clear()
        start.set_sensitive(False)
        stop_button.set_sensitive(True)
        status.set_text("Loading the local English model…")
        threading.Thread(target=run, daemon=False).start()

    def stop(*_):
        cancelled.set()
        with lock:
            if process and process.poll() is None:
                process.terminate()

    start = icon_button("Start listening", "audio-input-microphone-symbolic", begin)
    stop_button = icon_button("Stop listening", "media-playback-stop-symbolic", stop)
    stop_button.set_sensitive(False)
    window.connect("destroy", stop)
    if captions:
        window.set_keep_above(True)
    box.add(status)
    box.add(scroll)
    box.add(punctuation)
    for widget in (start, stop_button, icon_button("Clear text", "edit-clear-all-symbolic", lambda _: buffer.set_text("")),
                   icon_button("Copy text", "edit-copy-symbolic", lambda _: copy(buffer.get_text(*buffer.get_bounds(), True), status))):
        box.add(widget)


def voice(app, window, box):
    speech_panel(False, app, window, box)


def captions(app, window, box):
    speech_panel(True, app, window, box)
