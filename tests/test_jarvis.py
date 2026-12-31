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


def test_waits_for_the_second_tap_however_long_you_pause():
    pause = jarvis.Pause(0)
    assert not pause.finished(2, True)
    assert not pause.finished(100, False)


def test_optional_pause_sends_after_you_go_quiet(monkeypatch):
    monkeypatch.setattr(jarvis, "PAUSE_SECONDS", 1.4)
    pause = jarvis.Pause(0)
    assert not pause.finished(3, False)  # still waiting for the first word
    assert not pause.finished(4, True)
    assert not pause.finished(4 + jarvis.PAUSE_SECONDS - 0.1, False)
    assert not pause.finished(5.5, True)  # carrying on restarts the wait
    assert pause.finished(5.6 + jarvis.PAUSE_SECONDS, False)
    assert pause.spoke


def test_listening_never_goes_on_forever():
    silent = jarvis.Pause(0)
    assert silent.finished(jarvis.GIVE_UP_SECONDS, False) and not silent.spoke
    assert jarvis.Pause(0).finished(jarvis.LONGEST_SECONDS, True)


def test_pieces_keep_every_word():
    text = "Hi. Yes. This is a much longer first sentence. Is it? It is!\nDone."
    parts = jarvis.pieces(text)
    assert len(parts) > 1 and " ".join(parts).split() == text.split()
    assert jarvis.pieces("") == []


def test_voice_choice(monkeypatch, tmp_path):
    monkeypatch.setattr(jarvis, "VOICE", tmp_path / "voice")
    assert jarvis.chosen_voice() == "George"
    jarvis.VOICE.write_text("Lewis", "utf-8")
    assert jarvis.chosen_voice() == "Lewis"
    jarvis.VOICE.write_text("nonsense", "utf-8")
    assert jarvis.chosen_voice() == "George"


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


def test_broken_voice_falls_back_to_windows(brain, monkeypatch):
    monkeypatch.setattr(brain, "kokoro", object())
    monkeypatch.setattr(brain, "say_naturally", lambda *_: 1 / 0)
    brain.say(brain.interrupt(), "Hello.")
    assert brain.spoken == ["Hello."]


def test_silence_closes_quietly_but_speech_is_answered(brain, monkeypatch):
    for spoke in (False, True):
        monkeypatch.setattr(brain, "listen", lambda *_: (SOUND, spoke))
        brain.converse(brain.interrupt(), threading.Event())
        assert len(brain.calls) == spoke and brain.send_now is None


def test_closing_the_screen_still_gets_an_answer(brain, monkeypatch):
    def listen(turn, send_now):
        brain.dismiss()
        assert send_now.is_set()
        return SOUND, True

    monkeypatch.setattr(brain, "listen", listen)
    brain.send_now = threading.Event()
    brain.converse(brain.interrupt(), brain.send_now)
    assert brain.spoken == ["Hello."]


def test_cancelled_turn_never_reaches_claude(brain, monkeypatch):
    monkeypatch.setattr(brain, "listen", lambda *_: (brain.interrupt() and SOUND, True))
    brain.converse(brain.interrupt(), threading.Event())
    assert not brain.calls and not brain.spoken


def test_lost_conversation_starts_a_new_one(brain):
    normal, brain.session = brain.run, "gone"

    def run(turn, command, text="", env=None):
        if "--resume" in command:
            return "", "No conversation found with session ID: gone"
        return normal(turn, command, text, env)

    brain.run = run
    brain.answer(brain.interrupt(), SOUND)
    assert brain.spoken == ["Hello."] and brain.session == "abc"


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
