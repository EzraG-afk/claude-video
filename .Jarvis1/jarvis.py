"""Jarvis: tap a key, talk, and Claude Code answers out loud. For Windows."""
import ctypes
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

# Tap these keys to start talking, and again to stop and send. They also interrupt a reply.
# Examples: "f19", "f9", "ctrl+alt+j", "ctrl+shift+space".
KEY = "ctrl+space"
PAUSE_SECONDS = 0       # 0 waits for your second tap; 1.4 would also send after 1.4 quiet seconds

HOME = Path(__file__).resolve().parent
MODEL = HOME / ".runtime" / "small.en"
SPEECH = HOME / ".runtime" / "voice"
VOICE = HOME / "voice"             # holds the name picked in the Voice menu
VOICES = {"George": "bm_george", "Fable": "bm_fable", "Lewis": "bm_lewis"}  # all British
AUTO_MODE = HOME / "auto-mode-on"  # exists while Auto mode is ticked in the menu
RATE = 16000
GIVE_UP_SECONDS = 20    # stop if nobody has said anything by now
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


class Pause:
    """Decides when you have finished talking."""

    def __init__(self, now):
        self.started = self.last_heard = now
        self.spoke = False

    def finished(self, now, talking):
        if talking:
            self.spoke, self.last_heard = True, now
        if now - self.started >= LONGEST_SECONDS:
            return True
        limit = PAUSE_SECONDS if self.spoke else GIVE_UP_SECONDS
        return limit > 0 and now - self.last_heard >= limit


def speakable(text):
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"[*_`#>|]", "", text).strip()


def pieces(text):
    """Split a reply into sentences, so the first can play while the rest are made."""
    parts = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if parts and len(parts[-1]) < 25:
            parts[-1] += " " + sentence
        elif sentence.strip():
            parts.append(sentence)
    return parts


def loudness(sound):
    """How loud a short piece of sound is, from 0 to about 1."""
    return min(1.0, float((sound ** 2).mean()) ** 0.5 * 6)


def chosen_voice():
    try:
        name = VOICE.read_text("utf-8").strip()
    except OSError:
        name = ""
    return name if name in VOICES else "George"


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
        self.whisper = self.kokoro = self.detector = None
        self.kokoro_lock = threading.Lock()  # it can only work on one sentence at a time
        self.send_now = None  # set while listening; tapping the key again triggers it
        self.dismissed = False
        self.level = 0.0      # how loud you or Jarvis are right now; moves the orb

    def load(self):
        from faster_whisper import WhisperModel
        from faster_whisper.vad import get_vad_model
        from kokoro_onnx import Kokoro
        self.detector = get_vad_model()
        self.kokoro = Kokoro(str(SPEECH / "kokoro.onnx"), str(SPEECH / "voices.bin"))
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

    def dismiss(self):
        """The screen was closed. Stop listening, but still answer what was said, out loud."""
        self.dismissed = True
        if self.send_now:
            self.send_now.set()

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
        text = speakable(text)
        try:
            if self.kokoro:
                return self.say_naturally(turn, text)
        except Exception as error:
            print("Voice error:", repr(error), flush=True)
        finally:
            if turn == self.turn:
                self.level = 0.0
        self.say_with_windows(turn, text)

    def say_naturally(self, turn, text):
        import sounddevice
        voice, ready = VOICES[chosen_voice()], queue.Queue()

        def make():
            try:
                for piece in pieces(text):
                    with self.kokoro_lock:
                        if turn != self.turn:
                            break
                        ready.put(self.kokoro.create(piece, voice=voice, speed=1.0, lang="en-gb"))
                ready.put(None)
            except Exception as error:
                ready.put(error)

        threading.Thread(target=make, daemon=True).start()
        stream = None
        try:
            while (made := ready.get()) is not None:
                if isinstance(made, Exception):
                    raise made
                sound, rate = made
                if stream is None:
                    stream = sounddevice.OutputStream(samplerate=rate, channels=1, dtype="float32")
                    stream.start()
                    self.show(turn, "Speaking")
                for start in range(0, len(sound), rate // 25):
                    if turn != self.turn:
                        stream.abort()  # go quiet at once
                        return
                    part = sound[start:start + rate // 25].astype("float32")
                    self.level = loudness(part)
                    stream.write(part.reshape(-1, 1).copy())
            if stream:
                stream.stop()  # waits for the last words
        finally:
            if stream:
                stream.close()
        self.show(turn, "Ready")

    def say_with_windows(self, turn, text):
        """The backup: the plainer voice built into Windows."""
        self.show(turn, "Speaking")
        powershell = (Path(os.environ.get("SystemRoot", r"C:\Windows"))
                      / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
        # The words travel in an environment variable, so they are never run as code.
        # 16 means "plain text, not XML".
        script = "[void](New-Object -ComObject SAPI.SpVoice).Speak($env:JARVIS_SAY, 16)"
        result = self.run(turn, [str(powershell), "-NoProfile", "-Command", script],
                          env={"JARVIS_SAY": text[:30000]})
        if result and result[1].strip():
            print("Speech error:", result[1].strip(), flush=True)
        self.show(turn, "Ready")

    def converse(self, turn, send_now):
        """Listen, then answer."""
        self.dismissed = False
        try:
            self.show(turn, "Listening")
            audio, spoke = self.listen(turn, send_now)
        except Exception as error:
            print("Microphone error:", repr(error), flush=True)
            return self.say(turn, "I couldn't open the microphone.")
        finally:
            if turn == self.turn:
                self.send_now, self.level = None, 0.0
        if turn != self.turn:
            return  # cancelled
        if spoke or not audio.any():
            self.answer(turn, audio)
        else:
            self.show(turn, "Ready")  # nobody spoke, so close quietly

    def listen(self, turn, send_now):
        """Record until the key is tapped again. Returns the sound and whether anyone spoke."""
        import numpy
        import sounddevice
        block = 512  # the size the speech detector works in
        chunks = []
        with sounddevice.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=block,
                                     callback=lambda data, *_: chunks.append(data[:, 0].copy())):
            pause = Pause(time.monotonic())
            while turn == self.turn:
                sent = send_now.wait(0.05)
                recent = chunks[-32:]  # about the last second
                talking = False
                if recent:
                    self.level = loudness(recent[-1])
                    chance = self.detector(numpy.concatenate(recent))
                    talking = float(chance.reshape(-1)[-4:].max()) > 0.5
                if pause.finished(time.monotonic(), talking) or sent:
                    break
        audio = numpy.concatenate(chunks) if chunks else numpy.zeros(1, "float32")
        return audio, pause.spoke or (send_now.is_set() and not self.dismissed)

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
            if self.session and "No conversation found" in err + out:
                print("The earlier conversation is gone, so starting a new one.", flush=True)
                self.session = None
                return self.ask(turn, text)
            print("Error:", err.strip() or out.strip(), flush=True)
            return "Claude Code had a problem. The details are in jarvis dot log."
        if not answer.get("is_error"):
            self.session = answer.get("session_id")
        return reply


def talk_key_loop(brain, on_error):
    """Wait for the hot key. Windows delivers it to the thread that registered it."""
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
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
        if brain.send_now:
            brain.send_now.set()  # second tap: stop listening and send
            continue
        turn = brain.interrupt()  # tapping the key also stops Jarvis talking
        brain.send_now = send_now = threading.Event()
        threading.Thread(target=brain.converse, args=(turn, send_now), daemon=True).start()


COLORS = {"Loading": "#7d8590", "Ready": "#ff7a3d", "Listening": "#e5344a",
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
    from orb import Orb
    icons = {status: draw(status) for status in COLORS}

    def show(status):
        orb.show(status)
        icon.icon = icons[status]
        icon.title = f"Jarvis: tap {KEY} and talk" if status == "Ready" else f"Jarvis: {status.lower()}"

    def fail(message):
        print("Error:", message, flush=True)
        ctypes.windll.user32.MessageBoxW(None, message, "Jarvis", 0x10)
        icon.stop()

    def toggle_auto(*_):
        if AUTO_MODE.exists():
            AUTO_MODE.unlink()
        else:
            AUTO_MODE.touch()

    def voice_item(name):
        def pick(*_):
            VOICE.write_text(name, "utf-8")
            if brain.whisper:  # let you hear it
                turn, brain.send_now = brain.interrupt(), None
                threading.Thread(target=brain.say, daemon=True,
                                 args=(turn, "Hello, I'm Jarvis. This is how I sound now.")).start()
        return pystray.MenuItem(name, pick, radio=True, checked=lambda _item: chosen_voice() == name)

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
    orb = Orb(lambda: brain.level, brain.dismiss)
    icon = pystray.Icon("Jarvis", icons["Loading"], "Jarvis: loading", pystray.Menu(
        pystray.MenuItem(f"Tap {KEY} and talk", None, enabled=False),
        pystray.MenuItem("Voice", pystray.Menu(*map(voice_item, VOICES))),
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
    # A second copy would only fight over the key and wipe the first one's log.
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    only_copy = kernel32.CreateMutexW(None, False, "Jarvis1")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        ctypes.windll.user32.MessageBoxW(None, f"Jarvis is already running. Tap {KEY} and talk.", "Jarvis", 0x40)
        sys.exit()
    # pythonw has no console, so everything printed goes to the log.
    sys.stdout = sys.stderr = open(HOME / "jarvis.log", "w", buffering=1, encoding="utf-8")
    load_microsoft_dlls()
    main()
