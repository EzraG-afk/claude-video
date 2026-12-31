"""The floating AI brain: a turning web of neurons that moves with the sound. For Windows."""
import ctypes
import threading
import time

import numpy as np

SIZE = 340   # width and height on screen, before Windows display scaling
FPS = 30

# Color, turning speed, and how busy the signals between neurons are.
LOOKS = {
    "Listening": ((0.25, 0.80, 1.00), 0.35, 0.8),
    "Thinking": ((1.00, 0.50, 0.16), 1.30, 2.6),
    "Speaking": ((1.00, 0.66, 0.24), 0.55, 1.3),
}


class Brain3D:
    """Works out one picture at a time. Knows nothing about windows."""

    STEPS = 12  # dots drawn along each link between two neurons

    def __init__(self, size):  # size must divide by 4
        self.size = size
        rng = np.random.default_rng(3)
        count = 620
        i = np.arange(count) + 0.5
        up = 1 - 2 * i / count
        turn = i * np.pi * (3 - 5 ** 0.5)
        flat = np.sqrt(1 - up ** 2)
        shell = np.stack([flat * np.cos(turn), up, flat * np.sin(turn)], 1)
        x, y, z = shell.T
        # Wavy folds, plus the groove between the two halves of a brain.
        folds = np.abs(np.sin(5 * x + 2.5 * np.sin(4 * z)) * np.cos(4.5 * y + 2 * np.sin(5 * z)))
        groove = np.exp(-(x / 0.13) ** 2) * np.clip(y + 0.45, 0, 1)
        radius = 0.90 + 0.13 * folds - 0.24 * groove
        shell = shell * radius[:, None] * [0.86, 0.80, 1.0]
        inside = rng.normal(size=(130, 3))
        inside *= (rng.uniform(0.15, 0.62, 130) / np.linalg.norm(inside, axis=1))[:, None]
        self.nodes = np.concatenate([shell, inside]).astype("f4")

        gaps = np.linalg.norm(self.nodes[:, None] - self.nodes[None], axis=2)
        near = np.argsort(gaps, axis=1)[:, 1:5]
        pairs = np.stack([np.repeat(np.arange(len(near)), near.shape[1]), near.ravel()], 1)
        self.links = np.unique(np.sort(pairs, 1), axis=0)
        total = len(self.links)
        self.along = np.linspace(0, 1, self.STEPS, endpoint=False, dtype="f4")[None, :]
        self.offset = rng.uniform(0, 4, (total, 1)).astype("f4")
        self.pace = rng.uniform(0.5, 1.4, (total, 1)).astype("f4")
        self.phase = rng.uniform(0, 2 * np.pi, len(self.nodes)).astype("f4")

        angle = rng.uniform(0, 2 * np.pi, 420)
        self.ring = np.stack([np.cos(angle), rng.normal(0, 0.012, 420), np.sin(angle)], 1).astype("f4")

        axis = (np.arange(size) - size / 2 + 0.5) / (size / 2)
        distance = np.hypot(*np.meshgrid(axis, axis)).astype("f4")
        self.core = np.exp(-(distance / 0.20) ** 2)
        self.haze = np.exp(-(distance / 0.42) ** 2)
        self.backing = 0.62 * np.clip((0.96 - distance) / 0.42, 0, 1) ** 1.5
        self.edge = np.clip((1 - distance) / 0.1, 0, 1)
        cells = np.arange(size // 4)
        blur = np.exp(-((cells[:, None] - cells[None]) / (size / 90)) ** 2)
        self.blur = (blur / blur.sum(1, keepdims=True)).astype("f4")
        self.spin = self.signal = self.clock = 0.0

    def splat(self, points, light, canvas):
        """Add soft dots of light to the canvas."""
        size = self.size
        depth = 1 / (1 - 0.22 * points[..., 2])
        px = (points[..., 0] * depth * 0.31 + 0.5).ravel() * size
        py = (0.5 - points[..., 1] * depth * 0.31).ravel() * size
        light = (light * np.clip(0.55 + 0.5 * points[..., 2], 0.12, 1.1)).ravel()
        ix, iy = px.astype("i4"), py.astype("i4")
        ok = (ix >= 0) & (iy >= 0) & (ix < size - 1) & (iy < size - 1)
        ix, iy, light = ix[ok], iy[ok], light[ok]
        fx, fy = px[ok] - ix, py[ok] - iy
        spot = iy * size + ix
        for step, share in ((0, (1 - fx) * (1 - fy)), (1, fx * (1 - fy)),
                            (size, (1 - fx) * fy), (size + 1, fx * fy)):
            canvas += np.bincount(spot + step, light * share, canvas.size)

    def frame(self, seconds, level, color, speed, activity):
        """Return the next picture as premultiplied blue, green, red, alpha bytes."""
        from PIL import Image
        self.clock += seconds
        self.spin += seconds * speed * (1 + level)
        self.signal += seconds * activity * (1 + 1.5 * level)
        t = self.clock

        def rotate(points, a, b):
            ca, sa, cb, sb = np.cos(a), np.sin(a), np.cos(b), np.sin(b)
            return points @ np.array([[ca, sa * sb, -sa * cb], [0, cb, sb],
                                      [sa, -ca * sb, ca * cb]], "f4")

        # Sound pushes every neuron outward by its own changing amount.
        ripple = np.sin(self.phase + t * 7) * 0.5 + 0.5
        swell = 1 + 0.02 * np.sin(t * 1.7) + level * (0.07 + 0.26 * ripple)
        nodes = rotate(self.nodes * swell[:, None], self.spin, 0.38 + 0.1 * np.sin(t * 0.5))

        start, end = nodes[self.links[:, 0]], nodes[self.links[:, 1]]
        dots = start[:, None] + (end - start)[:, None] * self.along[..., None]
        # A signal is a bright bump that runs along a link, rests, and runs again.
        where = (self.signal * self.pace + self.offset) % 4
        pulse = np.exp(-((self.along - where) / 0.16) ** 2)
        canvas = np.zeros(self.size ** 2)
        gain = (self.size / 340) ** 2
        self.splat(dots, gain * (0.10 + 0.10 * level + (0.75 + 0.8 * level) * pulse), canvas)
        self.splat(nodes, gain * (0.45 + 1.1 * level * ripple), canvas)
        for tilt, way, wide in ((0.5, 0.5, 1.26), (-0.75, -0.35, 1.36)):
            ring = rotate(self.ring * (wide + 0.08 * level), t * way, tilt)
            self.splat(ring, np.full(len(ring), gain * 0.34), canvas)

        sharp = canvas.reshape(self.size, self.size).astype("f4")
        small = sharp.reshape(self.size // 4, 4, self.size // 4, 4).mean((1, 3))
        glow = np.asarray(Image.fromarray(self.blur @ small @ self.blur.T)
                          .resize((self.size, self.size), Image.BILINEAR))
        light = (sharp + 1.5 * glow + self.core * (0.45 + 1.5 * level)
                 + self.haze * (0.10 + 0.35 * level)) * self.edge
        light = 1 - np.exp(-1.25 * light)
        white = light ** 3 * 0.75
        picture = np.empty((self.size, self.size, 4), "f4")
        for channel, amount in enumerate(reversed(color)):
            picture[..., channel] = light * (amount + (1 - amount) * white)
        # A dark backing keeps the brain readable on a bright desktop.
        bright = picture[..., :3].max(2)
        picture[..., 3] = bright + (1 - bright) * self.backing
        return (picture * 255).astype("u1")


class Orb:
    """Shows the brain above the taskbar while Jarvis is busy. Clicks pass through it."""

    def __init__(self, get_level):
        self.get_level = get_level
        self.status = "Ready"
        self.wake = threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def show(self, status):
        self.status = status
        if status in LOOKS:
            self.wake.set()

    def run(self):
        try:
            # Draw at the screen's real sharpness instead of being stretched by Windows.
            user32 = ctypes.WinDLL("user32")
            user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetThreadDpiAwarenessContext(-4)
            size = min(SIZE * user32.GetDpiForSystem() // 96, 600) // 4 * 4
            brain = Brain3D(size)
            while True:
                self.wake.wait()
                self.wake.clear()
                self.appear(brain)
        except Exception as error:
            print("Orb error:", repr(error), flush=True)  # Jarvis still works without it

    def appear(self, brain):
        window = Window(brain.size)
        try:
            color, speed, activity = (np.array(v, "f4") for v in LOOKS.get(self.status, LOOKS["Thinking"]))
            fade = level = 0.0
            before = time.perf_counter()
            while True:
                now = time.perf_counter()
                seconds, before = min(now - before, 0.1), now
                look = LOOKS.get(self.status)
                fade = min(1, fade + seconds * 5) if look else fade - seconds * 3
                if fade <= 0 and not look:
                    return
                if look:
                    ease = min(1, seconds * 6)
                    color, speed, activity = (old + (np.array(new, "f4") - old) * ease
                                              for old, new in zip((color, speed, activity), look))
                heard = min(1.0, self.get_level()) if look else 0.0
                level += (heard - level) * min(1, seconds * (22 if heard > level else 7))
                window.draw(brain.frame(seconds, level, color, speed, activity), max(fade, 0))
                time.sleep(max(0.002, 1 / FPS - (time.perf_counter() - now)))
        finally:
            window.close()


class Window:
    """A see-through, always-on-top window that never takes the keyboard or mouse."""

    def __init__(self, size):
        from ctypes import wintypes as w
        self.size = size
        self.user32 = user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self.w = w
        handle = ctypes.c_void_p
        for function, result, arguments in (
                (user32.CreateWindowExW, handle, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 + [handle] * 4),
                (user32.ShowWindow, w.BOOL, [handle, ctypes.c_int]),
                (user32.DestroyWindow, w.BOOL, [handle]),
                (user32.PeekMessageW, w.BOOL, [handle, handle, w.UINT, w.UINT, w.UINT]),
                (user32.DispatchMessageW, handle, [handle]),
                (user32.SystemParametersInfoW, w.BOOL, [w.UINT, w.UINT, handle, w.UINT]),
                (user32.UpdateLayeredWindow, w.BOOL, [handle, handle, handle, handle, handle, handle, w.DWORD, handle, w.DWORD]),
                (gdi32.CreateCompatibleDC, handle, [handle]),
                (gdi32.CreateDIBSection, handle, [handle, handle, w.UINT, handle, handle, w.DWORD]),
                (gdi32.SelectObject, handle, [handle, handle]),
                (gdi32.DeleteObject, w.BOOL, [handle]),
                (gdi32.DeleteDC, w.BOOL, [handle])):
            function.restype, function.argtypes = result, arguments

        area = w.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)  # the desktop minus the taskbar
        x = (area.left + area.right - size) // 2
        y = area.bottom - size
        # Layered, click-through, always on top, hidden from Alt+Tab, never focused.
        self.window = user32.CreateWindowExW(0x80000 | 0x20 | 0x8 | 0x80 | 0x8000000, "Static",
                                             "Jarvis orb", 0x80000000, x, y, size, size,
                                             None, None, None, None)
        if not self.window:
            raise ctypes.WinError(ctypes.get_last_error())
        self.canvas = gdi32.CreateCompatibleDC(None)
        header = (ctypes.c_uint32 * 11)(40, size, 2 ** 32 - size, 1 | 32 << 16)  # top row first, 32-bit
        self.pixels = ctypes.c_void_p()
        self.bitmap = gdi32.CreateDIBSection(self.canvas, header, 0, ctypes.byref(self.pixels), None, 0)
        self.old = gdi32.SelectObject(self.canvas, self.bitmap)
        user32.ShowWindow(self.window, 8)

    def draw(self, picture, fade):
        ctypes.memmove(self.pixels, picture.ctypes.data, picture.nbytes)
        size, origin = self.w.SIZE(self.size, self.size), self.w.POINT(0, 0)
        blend = (ctypes.c_ubyte * 4)(0, 0, int(255 * fade), 1)
        if not self.user32.UpdateLayeredWindow(self.window, None, None, ctypes.byref(size), self.canvas,
                                               ctypes.byref(origin), 0, blend, 2):
            raise ctypes.WinError(ctypes.get_last_error())
        message = self.w.MSG()
        while self.user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            self.user32.DispatchMessageW(ctypes.byref(message))

    def close(self):
        self.user32.DestroyWindow(self.window)
        self.gdi32.SelectObject(self.canvas, self.old)
        self.gdi32.DeleteObject(self.bitmap)
        self.gdi32.DeleteDC(self.canvas)
