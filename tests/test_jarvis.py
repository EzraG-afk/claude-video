"""Checks for .Jarvis1, the Windows voice assistant. No network, microphone or model needed."""
import importlib.util
import json
import os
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
windows_only = pytest.mark.skipif(os.name != "nt", reason="needs Windows")
SOUND = SimpleNamespace(any=lambda: True)
SILENCE = SimpleNamespace(any=lambda: False)


def test_parse_key():
    assert jarvis.parse_key("f19") == (0x82, 0)
    assert jarvis.parse_key("Ctrl + Alt + J") == (0x4A, 3)
    for bad in ("", "hyper+j", "ctrl+"):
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


def test_hold_never_records_forever():
    assert jarvis.Hold(0).finished(jarvis.LONGEST_SECONDS, True)


def test_speakable_removes_markdown():
    assert jarvis.speakable("**Two** files: `a.txt` and [b](http://x.y)") == "Two files: a.txt and b"


@pytest.fixture
def brain(monkeypatch, tmp_path):
    monkeypatch.setattr(jarvis, "AUTO_MODE", tmp_path / "auto")
    monkeypatch.setattr(jarvis, "find_claude", lambda: "claude")
    brain = jarvis.Brain()
    brain.heard, brain.calls, brain.spoken = " What's in this folder? ", [], []

    def transcribe(*args, **kwargs):
        return iter([SimpleNamespace(text=brain.heard)] if brain.heard else []), None

    def run(turn, command, text="", env=None):
        if env:
            brain.spoken.append(env["JARVIS_SAY"])
            return "", ""
        brain.calls.append((command, text))
        return json.dumps({"result": "**Hello.**", "session_id": "abc", "is_error": False}), ""

    brain.whisper = SimpleNamespace(transcribe=transcribe)
    brain.run = run
    return brain


def test_turn_flow(brain):
    statuses = []
    brain.on_status = statuses.append
    brain.answer(brain.interrupt(), SOUND)
    assert brain.calls[0][0][:2] == ["claude", "-p"]
    assert brain.calls[0][1] == "What's in this folder?"
    assert "--resume" not in brain.calls[0][0] and "auto" not in brain.calls[0][0]
    assert brain.spoken == ["Hello."]
    assert statuses == ["Thinking", "Speaking", "Ready"]
    jarvis.AUTO_MODE.touch()
    brain.answer(brain.interrupt(), SOUND)
    assert brain.calls[1][0][-4:] == ["--permission-mode", "auto", "--resume", "abc"]


def test_nothing_heard_never_reaches_claude(brain):
    brain.heard = ""
    brain.answer(brain.interrupt(), SOUND)
    brain.answer(brain.interrupt(), SILENCE)
    assert not brain.calls
    assert "didn't catch" in brain.spoken[0] and "Microphone" in brain.spoken[1]


@windows_only
def test_pressing_the_key_stops_the_current_program():
    brain = jarvis.Brain()
    turn, results = brain.interrupt(), []
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    worker = threading.Thread(target=lambda: results.append(brain.run(turn, sleeper)))
    worker.start()
    while brain.process is None:
        time.sleep(0.01)
    brain.interrupt()
    worker.join(10)
    assert not worker.is_alive() and results == [None]
    assert brain.run(turn, sleeper) is None  # a stale turn starts nothing
