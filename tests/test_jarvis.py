"""Checks for .Jarvis1, the Mac menu-bar assistant. No network, microphone or model needed."""
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

FOLDER = Path(__file__).resolve().parent.parent / ".Jarvis1"
spec = importlib.util.spec_from_file_location("jarvis", FOLDER / "jarvis.py")
jarvis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jarvis)
posix_only = pytest.mark.skipif(os.name == "nt", reason="Jarvis is a Mac app")
mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS")


def test_parse_key():
    assert jarvis.parse_key("f19") == (80, 0)
    assert jarvis.parse_key("Control + Option + J") == (38, 0x1800)
    for bad in ("", "hyper+j", "control+"):
        with pytest.raises(ValueError):
            jarvis.parse_key(bad)
    jarvis.parse_key(jarvis.KEY)


def test_hold_stops_only_after_key_is_up_for_the_full_delay():
    hold = jarvis.Hold(0)
    assert not hold.finished(5, True)
    assert not hold.finished(5.2, False)
    assert not hold.finished(5.25, True)  # a flicker does not end the recording
    assert not hold.finished(5.5, False)
    assert hold.finished(5.56, False)


def test_hold_uses_release_event_when_key_state_is_unavailable():
    hold = jarvis.Hold(0)
    assert not hold.finished(10, False)
    hold.released = True
    assert not hold.finished(10.2, False)
    assert hold.finished(10.31, False)


def test_hold_never_records_forever():
    assert jarvis.Hold(0).finished(jarvis.LONGEST_SECONDS, True)


def test_speakable_removes_markdown():
    assert jarvis.speakable("**Two** files: `a.txt` and [b](http://x.y)") == "Two files: a.txt and b"


def fake_brain(text):
    brain = jarvis.Brain()
    segments = [SimpleNamespace(text=text)] if text else []
    brain.whisper = SimpleNamespace(transcribe=lambda *a, **k: (iter(segments), None))
    return brain


def test_turn_flow(monkeypatch, tmp_path):
    monkeypatch.setattr(jarvis, "AUTO_MODE", tmp_path / "auto")
    calls = []

    def run(turn, command, text):
        calls.append((command, text))
        return json.dumps({"result": "**Hello.**", "session_id": "abc", "is_error": False}), ""

    brain = fake_brain(" What's in this folder? ")
    brain.run = run
    brain.answer(brain.interrupt(), None)
    assert calls[0][0][:2] == ["claude", "-p"] and calls[0][1] == "What's in this folder?"
    assert "--resume" not in calls[0][0] and "auto" not in calls[0][0]
    assert calls[1] == (["/usr/bin/say"], "Hello.")
    assert brain.status == "Ready"
    jarvis.AUTO_MODE.touch()
    brain.answer(brain.interrupt(), None)
    assert calls[2][0][-4:] == ["--permission-mode", "auto", "--resume", "abc"]


def test_silence_never_reaches_claude():
    calls = []
    brain = fake_brain("")
    brain.run = lambda turn, command, text: calls.append(command)
    brain.answer(brain.interrupt(), None)
    assert calls == [["/usr/bin/say"]]


@posix_only
def test_pressing_the_key_stops_the_current_program():
    brain = jarvis.Brain()
    turn, results = brain.interrupt(), []
    worker = threading.Thread(target=lambda: results.append(brain.run(turn, ["sleep", "30"], "")))
    worker.start()
    while brain.process is None:
        time.sleep(0.01)
    brain.interrupt()
    worker.join(5)
    assert not worker.is_alive() and results == [None]
    assert brain.run(turn, ["sleep", "30"], "") is None  # a stale turn starts nothing


@mac_only
def test_carbon_hot_key_registers():
    # A fresh process, because the window server connection belongs to the main thread.
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import jarvis\n"
            "key = jarvis.HotKey(print, print); assert key.is_down() is False")
    subprocess.run([sys.executable, "-B", "-c", code, str(FOLDER)], check=True, timeout=30)


@mac_only
def test_app_bundle_builds(tmp_path):
    app = tmp_path / "Jarvis.app"
    (app / "Contents/MacOS").mkdir(parents=True)
    (app / "Contents/Info.plist").write_bytes((FOLDER / "Info.plist").read_bytes())
    subprocess.run(["clang", "-O2", "-Wall", "-Werror", "-o", str(app / "Contents/MacOS/Jarvis"),
                    str(FOLDER / "launcher.c")], check=True)
    subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True)
    subprocess.run(["codesign", "--verify", "--strict", str(app)], check=True)
