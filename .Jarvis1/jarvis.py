"""Jarvis: hold a key, talk, let go, and Claude Code answers out loud."""
import ctypes
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

# The key you hold to talk. The video uses "f19", which most keyboards lack.
# Examples: "f19", "f13", "control+option+j", "command+shift+space".
KEY = "control+option+j"

HOME = Path(__file__).resolve().parent
MODEL = HOME / ".runtime" / "small.en"
AUTO_MODE = HOME / "auto-mode-on"  # exists while Auto mode is ticked in the menu
RATE = 16000
RELEASE_SECONDS = 0.3   # stop once the key has been up this long
LONGEST_SECONDS = 120   # stop no matter what after this long
STYLE = (
    "You are Jarvis, a voice assistant. Your reply is read aloud, so answer in one to "
    "three short plain sentences with no markdown, lists, code or links, unless asked "
    "for more. The request came through speech recognition and may contain small mistakes. "
    "If something was blocked, say what you could not do."
)

# Mac virtual key codes (positions on a US keyboard).
KEYCODES = {
    **dict(zip("asdfhgzxcv", range(10))), "b": 11, "q": 12, "w": 13, "e": 14, "r": 15,
    "y": 16, "t": 17, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "k": 40,
    "n": 45, "m": 46, "space": 49,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100,
    "f9": 101, "f10": 109, "f11": 103, "f12": 111, "f13": 105, "f14": 107, "f15": 113,
    "f16": 106, "f17": 64, "f18": 79, "f19": 80, "f20": 90,
}
MODIFIERS = {"command": 0x0100, "shift": 0x0200, "option": 0x0800, "control": 0x1000}


def parse_key(text):
    *mods, key = text.lower().replace(" ", "").split("+")
    if key not in KEYCODES or any(m not in MODIFIERS for m in mods):
        raise ValueError(f"KEY = {text!r} is not a key Jarvis knows.")
    return KEYCODES[key], sum(MODIFIERS[m] for m in set(mods))


class Hold:
    """Decides when the talk key has really been let go."""

    def __init__(self, now):
        self.started = now
        self.last_down = now
        self.seen_down = False
        self.released = False  # set by the hot key's own "released" event

    def finished(self, now, key_is_down):
        if key_is_down:
            self.seen_down = True
        # If macOS never reports the key as down, its "up" means nothing: rely on
        # the released event instead of cutting the recording short.
        if key_is_down or not (self.seen_down or self.released):
            self.last_down = now
        return (now - self.last_down >= RELEASE_SECONDS
                or now - self.started >= LONGEST_SECONDS)


def speakable(text):
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"[*_`#>|]", "", text).strip()


class Brain:
    """Turns a recording into a spoken reply. Runs on a background thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.turn = 0
        self.process = None
        self.session = None
        self.whisper = None
        self.status = "Loading"

    def load(self):
        from faster_whisper import WhisperModel
        self.whisper = WhisperModel(str(MODEL), device="cpu", compute_type="int8")
        self.status = "Ready"

    def interrupt(self):
        """Drop whatever is in progress and return the new turn's number."""
        with self.lock:
            self.turn += 1
            if self.process and self.process.poll() is None:
                os.killpg(self.process.pid, signal.SIGTERM)
            self.process = None
            return self.turn

    def run(self, turn, command, text):
        with self.lock:
            if turn != self.turn:
                return None
            self.process = process = subprocess.Popen(
                command, cwd=HOME, text=True, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        out, err = process.communicate(text)
        return (out, err) if turn == self.turn else None

    def show(self, turn, status):
        if turn == self.turn:
            self.status = status

    def answer(self, turn, audio):
        try:
            self.show(turn, "Thinking")
            segments, _ = self.whisper.transcribe(audio, language="en", vad_filter=True)
            text = " ".join(s.text.strip() for s in segments).strip()
            if text:
                print("You:", text, flush=True)
                reply = self.ask(turn, text)
            else:
                reply = "I didn't catch that."
            if reply:
                print("Jarvis:", reply, flush=True)
                self.show(turn, "Speaking")
                self.run(turn, ["/usr/bin/say"], speakable(reply))
        except Exception as error:
            print("Error:", repr(error), flush=True)
            self.run(turn, ["/usr/bin/say"], "Something went wrong. The details are in jarvis dot log.")
        finally:
            self.show(turn, "Ready")

    def ask(self, turn, text):
        command = ["claude", "-p", "--output-format", "json", "--append-system-prompt", STYLE]
        if AUTO_MODE.exists():
            command += ["--permission-mode", "auto"]
        if self.session:  # remember the conversation until Jarvis quits
            command += ["--resume", self.session]
        try:
            result = self.run(turn, command, text)
        except FileNotFoundError:
            return "I can't find Claude Code. Please install it, then try again."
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


class HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class EventType(ctypes.Structure):
    _fields_ = [("event_class", ctypes.c_uint32), ("kind", ctypes.c_uint32)]


class HotKey:
    """A system hot key through Carbon, which needs no extra permission."""

    def __init__(self, on_press, on_release):
        self.code, modifiers = parse_key(KEY)
        ptr, u32 = ctypes.c_void_p, ctypes.c_uint32
        carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        self.graphics = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        self.graphics.CGEventSourceKeyState.argtypes = [ctypes.c_int32, ctypes.c_uint16]
        self.graphics.CGEventSourceKeyState.restype = ctypes.c_bool
        handler_type = ctypes.CFUNCTYPE(ctypes.c_int32, ptr, ptr, ptr)
        carbon.GetApplicationEventTarget.restype = ptr
        carbon.GetEventKind.argtypes = [ptr]
        carbon.GetEventKind.restype = u32
        carbon.InstallEventHandler.argtypes = [
            ptr, handler_type, ctypes.c_ulong, ctypes.POINTER(EventType), ptr, ptr]
        carbon.RegisterEventHotKey.argtypes = [u32, u32, HotKeyID, ptr, u32, ptr]

        def handle(_call, event, _data):
            (on_press if carbon.GetEventKind(event) == 5 else on_release)()
            return 0

        self.handler = handler_type(handle)  # must stay referenced
        keyboard = int.from_bytes(b"keyb", "big")
        kinds = (EventType * 2)(EventType(keyboard, 5), EventType(keyboard, 6))
        self.refs = ptr(), ptr()
        target = carbon.GetApplicationEventTarget()
        error = carbon.InstallEventHandler(
            target, self.handler, 2, kinds, None, ctypes.byref(self.refs[0]))
        error = error or carbon.RegisterEventHotKey(
            self.code, modifiers, HotKeyID(int.from_bytes(b"JRVS", "big"), 1),
            target, 0, ctypes.byref(self.refs[1]))
        if error:
            raise OSError(f"macOS refused the key {KEY} (error {error}). Another app may use it.")

    def is_down(self):
        return self.graphics.CGEventSourceKeyState(1, self.code)  # 1 = the real keyboard


def main():
    import AVFoundation
    import numpy
    import objc
    import sounddevice
    from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSMenu,
                        NSMenuItem, NSStatusBar, NSVariableStatusItemLength)
    from Foundation import NSObject, NSRunLoop, NSRunLoopCommonModes, NSTimer

    icons = {"Loading": "⏳", "Ready": "🎙", "Recording": "🔴", "Thinking": "💭", "Speaking": "🔊"}
    audio_type = AVFoundation.AVMediaTypeAudio
    device = AVFoundation.AVCaptureDevice
    brain = Brain()

    class App(NSObject):
        def applicationDidFinishLaunching_(self, _note):
            self.hold = self.stream = None
            self.problem = ""
            self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
            menu = NSMenu.alloc().init()
            menu.setAutoenablesItems_(False)
            self.line = menu.addItemWithTitle_action_keyEquivalent_("Loading", None, "")
            self.line.setEnabled_(False)
            self.auto = menu.addItemWithTitle_action_keyEquivalent_("Auto mode", "toggleAuto:", "")
            self.auto.setTarget_(self)
            self.auto.setState_(int(AUTO_MODE.exists()))
            menu.addItemWithTitle_action_keyEquivalent_("Quit Jarvis", "terminate:", "q")
            self.item.setMenu_(menu)
            device.requestAccessForMediaType_completionHandler_(audio_type, lambda allowed: None)
            threading.Thread(target=self.load_model, daemon=True).start()
            try:
                self.key = HotKey(self.pressed, self.released)
            except (OSError, ValueError) as error:
                self.problem = str(error)
                print("Error:", error, flush=True)
            timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
                0.05, self, "tick:", None, True)
            # Common modes keep the release check running while a menu is open.
            NSRunLoop.currentRunLoop().addTimer_forMode_(timer, NSRunLoopCommonModes)

        def toggleAuto_(self, _sender):
            if AUTO_MODE.exists():
                AUTO_MODE.unlink()
            else:
                AUTO_MODE.touch()
            self.auto.setState_(int(AUTO_MODE.exists()))

        def applicationWillTerminate_(self, _note):
            brain.interrupt()

        def tick_(self, _timer):
            if self.hold and self.hold.finished(time.monotonic(), self.key.is_down()):
                self.stop()
            status = "Recording" if self.hold else brain.status
            icon = "⚠️" if self.problem else icons[status]
            if self.item.button().title() != icon:
                self.item.button().setTitle_(icon)
                hint = f"Hold {KEY} and talk" if status == "Ready" else status
                self.line.setTitle_(self.problem or hint)

        @objc.python_method
        def load_model(self):
            try:
                brain.load()
            except Exception as error:
                self.problem = "Speech model missing. Run setup.sh again."
                print("Error:", repr(error), flush=True)

        @objc.python_method
        def pressed(self):
            if self.hold or not brain.whisper:
                return
            turn = brain.interrupt()  # pressing the key also stops Jarvis talking
            brain.status = "Ready"
            if device.authorizationStatusForMediaType_(audio_type) != 3:  # 3 = allowed
                message = ("I need the microphone. Allow Jarvis in System Settings, "
                           "Privacy and Security, Microphone.")
                threading.Thread(target=brain.run, daemon=True,
                                 args=(turn, ["/usr/bin/say"], message)).start()
                return
            self.chunks = chunks = []
            try:
                self.stream = sounddevice.InputStream(
                    samplerate=RATE, channels=1, dtype="float32",
                    callback=lambda data, *_: chunks.append(data[:, 0].copy()))
                self.stream.start()
            except Exception as error:
                print("Error:", repr(error), flush=True)
                self.close()
                threading.Thread(target=brain.run, daemon=True, args=(
                    turn, ["/usr/bin/say"], "I couldn't open the microphone.")).start()
                return
            self.turn = turn
            self.hold = Hold(time.monotonic())

        @objc.python_method
        def released(self):
            if self.hold:
                self.hold.released = True

        @objc.python_method
        def close(self):
            stream, self.stream = self.stream, None
            if stream:
                stream.close()

        @objc.python_method
        def stop(self):
            self.hold = None
            self.close()
            audio = numpy.concatenate(self.chunks) if self.chunks else numpy.zeros(RATE, "float32")
            threading.Thread(target=brain.answer, args=(self.turn, audio), daemon=True).start()

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    delegate = App.alloc().init()
    app.setDelegate_(delegate)
    app.run()


def prepare_environment():
    # The launcher sets these for Jarvis's own Python; programs it starts must not see them.
    for name in ("PYTHONHOME", "PYTHONPATH"):
        os.environ.pop(name, None)
    # Apps opened from the Dock or Finder do not get Terminal's PATH.
    extra = [str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"]
    os.environ["PATH"] = os.pathsep.join(extra + [os.environ.get("PATH", "/usr/bin:/bin")])


if __name__ == "__main__":
    prepare_environment()
    log = open(HOME / "jarvis.log", "w", buffering=1, encoding="utf-8")
    os.dup2(log.fileno(), 1)
    os.dup2(log.fileno(), 2)
    main()
