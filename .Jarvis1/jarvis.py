"""Jarvis: hold a key, talk, let go, and Claude Code answers out loud. For Windows."""
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

# The keys you hold to talk. The video uses "f19", which most keyboards lack.
# Examples: "f19", "f9", "ctrl+alt+j", "ctrl+shift+space".
KEY = "ctrl+alt+j"

HOME = Path(__file__).resolve().parent
MODEL = HOME / ".runtime" / "small.en"
AUTO_MODE = HOME / "auto-mode-on"  # exists while Auto mode is ticked in the menu
RATE = 16000
RELEASE_SECONDS = 0.3   # stop once the key has been up this long
LONGEST_SECONDS = 120   # stop no matter what after this long
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
STYLE = (
    "You are Jarvis, a voice assistant. Your reply is read aloud, so answer in one to "
    "three short plain sentences with no markdown, lists, code or links, unless asked "
    "for more. The request came through speech recognition and may contain small mistakes. "
    "If something was blocked, say what you could not do."
)

# Windows virtual key codes.
KEYCODES = {
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    **{f"f{n}": 0x6F + n for n in range(1, 25)}, "space": 0x20,
}
MODIFIERS = {"alt": 1, "ctrl": 2, "shift": 4}


def parse_key(text):
    *mods, key = text.lower().replace(" ", "").split("+")
    if key not in KEYCODES or any(m not in MODIFIERS for m in mods):
        raise ValueError(f"KEY = {text!r} in jarvis.py is not a key Jarvis knows.")
    return KEYCODES[key], sum(MODIFIERS[m] for m in set(mods))


class Hold:
    """Decides when the talk key has really been let go."""

    def __init__(self, now):
        self.started = self.last_down = now

    def finished(self, now, key_is_down):
        if key_is_down:
            self.last_down = now
        return (now - self.last_down >= RELEASE_SECONDS
                or now - self.started >= LONGEST_SECONDS)


def speakable(text):
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"[*_`#>|]", "", text).strip()


def find_claude():
    # The installer's folder, in case Windows has not picked up the new PATH yet.
    return shutil.which("claude") or shutil.which("claude", path=str(Path.home() / ".local" / "bin"))


class Brain:
    """Turns a recording into a spoken reply. Runs on background threads."""

    def __init__(self, on_status=lambda status: None):
        self.lock = threading.Lock()
        self.on_status = on_status
        self.turn = 0
        self.process = None
        self.session = None
        self.whisper = None

    def load(self):
        from faster_whisper import WhisperModel
        self.whisper = WhisperModel(str(MODEL), device="cpu", compute_type="auto")

    def interrupt(self):
        """Drop whatever is in progress and return the new turn's number."""
        with self.lock:
            self.turn += 1
            if self.process and self.process.poll() is None:
                # /T also stops anything Claude Code itself started.
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.process.pid)],
                               capture_output=True, creationflags=NO_WINDOW)
            self.process = None
            return self.turn

    def run(self, turn, command, text="", env=None):
        with self.lock:
            if turn != self.turn:
                return None
            self.process = process = subprocess.Popen(
                command, cwd=HOME, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                env={**os.environ, **(env or {})}, creationflags=NO_WINDOW)
        out, err = process.communicate(text)
        return (out, err) if turn == self.turn else None

    def show(self, turn, status):
        if turn == self.turn:
            self.on_status(status)

    def say(self, turn, text):
        """Speak with the voice built into Windows."""
        self.show(turn, "Speaking")
        powershell = (Path(os.environ.get("SystemRoot", r"C:\Windows"))
                      / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
        # The words travel in an environment variable, so they are never run as code.
        # 16 means "plain text, not XML".
        script = "[void](New-Object -ComObject SAPI.SpVoice).Speak($env:JARVIS_SAY, 16)"
        result = self.run(turn, [str(powershell), "-NoProfile", "-Command", script],
                          env={"JARVIS_SAY": speakable(text)[:30000]})
        if result and result[1].strip():
            print("Speech error:", result[1].strip(), flush=True)
        self.show(turn, "Ready")

    def answer(self, turn, audio):
        try:
            self.show(turn, "Thinking")
            if not audio.any():
                reply = ("I heard no sound at all. In Windows Settings, open Privacy and security, "
                         "Microphone, and let desktop apps use the microphone.")
            else:
                segments, _ = self.whisper.transcribe(audio, language="en", vad_filter=True)
                text = " ".join(s.text.strip() for s in segments).strip()
                print("You:", text, flush=True)
                reply = self.ask(turn, text) if text else "I didn't catch that."
            if reply:
                print("Jarvis:", reply, flush=True)
                self.say(turn, reply)
        except Exception as error:
            print("Error:", repr(error), flush=True)
            self.say(turn, "Something went wrong. The details are in jarvis dot log.")

    def ask(self, turn, text):
        claude = find_claude()
        if not claude:
            return "I can't find Claude Code. Please install it, then try again."
        command = [claude, "-p", "--output-format", "json", "--append-system-prompt", STYLE]
        if AUTO_MODE.exists():
            command += ["--permission-mode", "auto"]
        if self.session:  # remember the conversation until Jarvis quits
            command += ["--resume", self.session]
        result = self.run(turn, command, text)
        if result is None:
            return None
        out, err = result
        try:
            answer = json.loads(out)
            reply = answer["result"]
        except (ValueError, KeyError, TypeError):
            print("Error:", err.strip() or out.strip(), flush=True)
            return "Claude Code had a problem. The details are in jarvis dot log."
        if not answer.get("is_error"):
            self.session = answer.get("session_id")
        return reply


def record(key_is_down):
    """Record from the microphone until the key is let go."""
    import numpy
    import sounddevice
    chunks = []
    with sounddevice.InputStream(samplerate=RATE, channels=1, dtype="float32",
                                 callback=lambda data, *_: chunks.append(data[:, 0].copy())):
        hold = Hold(time.monotonic())
        while not hold.finished(time.monotonic(), key_is_down()):
            time.sleep(0.02)
    return numpy.concatenate(chunks) if chunks else numpy.zeros(1, "float32")


def talk_key_loop(brain, on_error):
    """Wait for the hot key. Windows delivers it to the thread that registered it."""
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetAsyncKeyState.restype = ctypes.c_short
    try:
        code, modifiers = parse_key(KEY)
    except ValueError as error:
        return on_error(str(error))
    # 0x4000: do not repeat while the key is held.
    if not user32.RegisterHotKey(None, 1, modifiers | 0x4000, code):
        return on_error(f"Another app already uses {KEY}, or Jarvis is already running.\n\n"
                        "To use different keys, change KEY at the top of jarvis.py.")
    message = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        if message.message != 0x0312 or not brain.whisper:  # WM_HOTKEY
            continue
        turn = brain.interrupt()  # pressing the key also stops Jarvis talking
        try:
            brain.on_status("Recording")
            audio = record(lambda: user32.GetAsyncKeyState(code) & 0x8000)
        except Exception as error:
            print("Microphone error:", repr(error), flush=True)
            threading.Thread(target=brain.say, daemon=True,
                             args=(turn, "I couldn't open the microphone.")).start()
            continue
        threading.Thread(target=brain.answer, args=(turn, audio), daemon=True).start()


COLORS = {"Loading": "#7d8590", "Ready": "#ff7a3d", "Recording": "#e5344a",
          "Thinking": "#3b82f6", "Speaking": "#22a565"}


def draw(status):
    """The video's orb: a colored disc with a white sound wave."""
    from PIL import Image, ImageDraw
    image = Image.new("RGBA", (256, 256))
    pen = ImageDraw.Draw(image)
    pen.ellipse((4, 4, 252, 252), fill=COLORS[status])
    for x, half in zip(range(56, 201, 36), (28, 62, 38, 74, 32)):
        pen.rounded_rectangle((x - 10, 128 - half, x + 10, 128 + half), 10, fill="white")
    return image


def main():
    import pystray
    icons = {status: draw(status) for status in COLORS}

    def show(status):
        icon.icon = icons[status]
        icon.title = f"Jarvis: hold {KEY} and talk" if status == "Ready" else f"Jarvis: {status.lower()}"

    def fail(message):
        print("Error:", message, flush=True)
        ctypes.windll.user32.MessageBoxW(None, message, "Jarvis", 0x10)
        icon.stop()

    def toggle_auto(*_):
        if AUTO_MODE.exists():
            AUTO_MODE.unlink()
        else:
            AUTO_MODE.touch()

    def quit_jarvis(*_):
        brain.interrupt()
        icon.stop()

    def load():
        try:
            brain.load()
        except Exception as error:
            return fail(f"The speech model could not start. Run the setup command again.\n\n{error}")
        show("Ready")

    def started(_icon):
        icon.visible = True
        threading.Thread(target=load, daemon=True).start()
        threading.Thread(target=talk_key_loop, args=(brain, fail), daemon=True).start()

    brain = Brain(show)
    icon = pystray.Icon("Jarvis", icons["Loading"], "Jarvis: loading", pystray.Menu(
        pystray.MenuItem(f"Hold {KEY} and talk", None, enabled=False),
        pystray.MenuItem("Auto mode", toggle_auto, checked=lambda _item: AUTO_MODE.exists()),
        pystray.MenuItem("Quit Jarvis", quit_jarvis)))
    icon.run(setup=started)


def load_microsoft_dlls():
    # Smart App Control blocks the unsigned 'av' package. faster_whisper imports it only to
    # decode audio files; Jarvis passes raw microphone samples, so an empty stand-in is enough.
    import types
    sys.modules.setdefault("av", types.ModuleType("av"))
    # Installed by the msvc-runtime package. Loading them by full path first means the
    # speech engine finds them even if this PC never had Microsoft's runtime installed.
    for name in ("msvcp140", "msvcp140_1", "vcomp140"):
        path = Path(sys.prefix) / f"{name}.dll"
        if path.exists():
            ctypes.WinDLL(str(path))


if __name__ == "__main__":
    # pythonw has no console, so everything printed goes to the log.
    sys.stdout = sys.stderr = open(HOME / "jarvis.log", "w", buffering=1, encoding="utf-8")
    load_microsoft_dlls()
    main()
