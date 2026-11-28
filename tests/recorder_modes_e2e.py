"""Exercise recorder output using isolated audio sources and local speech recognition."""

from array import array
from math import cos, pi, sin
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mintpower.app import GLib
from mintpower.recorder import Recording, Video, ffmpeg_args, pulse_input


def tone_power(samples, frequency):
    angle = 2 * pi * frequency / 8000
    real = sum(value * cos(index * angle) for index, value in enumerate(samples))
    imaginary = sum(value * sin(index * angle) for index, value in enumerate(samples))
    return (real ** 2 + imaginary ** 2) ** 0.5 / len(samples)


def check_capture(path, video, inputs, mode, streams):
    args = ffmpeg_args(video, inputs, mode, path)
    subprocess.run([*args[:-1], "-t", "1.5", args[-1]], check=True, timeout=12)
    reported = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", path], text=True
    )
    assert reported.splitlines() == streams, reported
    samples = array("h", subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"]
    ))[4000:8000]
    assert min(tone_power(samples, 440), tone_power(samples, 880)) > 120


def check_speech(folder, mode, markdown, also_transcribe):
    result = []
    loop = GLib.MainLoop()

    def done(paths, warning, cancelled):
        result.extend((paths, warning, cancelled))
        loop.quit()

    inputs = [("-f", "lavfi", "-i", "flite=text=hello world:voice=slt")]
    Recording(mode, None, inputs, folder, markdown, also_transcribe, done).start()
    loop.run()
    paths, warning, cancelled = result
    expected = [".md" if markdown else ".txt"]
    if also_transcribe:
        expected.insert(0, ".m4a")
    assert not warning and not cancelled, result
    assert [path.suffix for path in paths] == expected, paths
    assert "hello" in paths[-1].read_text().lower(), paths[-1].read_text()
    assert sorted(folder.iterdir()) == sorted(paths)


with tempfile.TemporaryDirectory() as directory:
    folder = Path(directory)
    processes = []
    try:
        for command in (("pipewire",), ("pipewire-pulse",), ("wireplumber", "-c", "policy.conf")):
            processes.append(subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        for attempt in range(40):
            if subprocess.run(["pactl", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                break
            time.sleep(0.1)
        inputs = []
        for sink, frequency in (("fixture_mic", 440), ("fixture_system", 880)):
            subprocess.run(["pactl", "load-module", "module-null-sink", f"sink_name={sink}"],
                           check=True, stdout=subprocess.DEVNULL)
            command = ["ffmpeg", "-v", "error", "-re", "-f", "lavfi", "-i", f"sine=frequency={frequency}",
                       "-f", "pulse", "-device", sink, "fixture"]
            processes.append(subprocess.Popen(command, stderr=subprocess.DEVNULL))
            inputs.append(pulse_input(sink + ".monitor"))
        time.sleep(0.5)
        check_capture(folder / "mixed.m4a", None, inputs, "audio", ["audio"])
        check_capture(folder / "mixed.mkv", Video(os.environ["DISPLAY"], 0, 0, 320, 240, 15),
                      inputs, "video", ["video", "audio"])
        print("Isolated PipeWire: separate 440 Hz and 880 Hz inputs survived in audio and video captures.")
    finally:
        for process in reversed(processes):
            process.terminate()
            process.wait(timeout=4)
    check_speech(folder / "plain", "transcript", False, False)
    check_speech(folder / "markdown", "transcript", True, False)
    check_speech(folder / "audio-with-transcript", "audio", False, True)
    print("PocketSphinx recognised speech locally in TXT and Markdown; transcript-only left no media file.")
