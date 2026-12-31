"""Jarvis's screen: a turning web of neurons that moves with the sound. For Windows."""
import ctypes
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

FILL = 1.0   # height of the picture, as a share of the screen's height
DETAIL = 640  # pictures are drawn this big, then enlarged, to stay smooth
FPS = 30

# Color, turning speed, and how busy the signals between neurons are.
LOOKS = {
    "Listening": ((0.25, 0.80, 1.00), 0.35, 0.8),
    "Thinking": ((1.00, 0.50, 0.16), 1.30, 2.6),
    "Speaking": ((1.00, 0.66, 0.24), 0.55, 1.3),
}


class Brain3D:
    """Works out one picture at a time. Knows nothing about windows."""

    def __init__(self, size):  # size must divide by 4
        self.size = size
        self.zoom = zoom = size / 508  # the size the design was made at
        steps = round(12 * max(1, zoom))  # dots drawn along each link between two neurons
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
        self.along = np.linspace(0, 1, steps, endpoint=False, dtype="f4")[None, :]
        self.offset = rng.uniform(0, 4, (total, 1)).astype("f4")
        self.pace = rng.uniform(0.5, 1.4, (total, 1)).astype("f4")
        self.phase = rng.uniform(0, 2 * np.pi, len(self.nodes)).astype("f4")

        angle = rng.uniform(0, 2 * np.pi, 420)
        self.ring = np.stack([np.cos(angle), rng.normal(0, 0.012, 420), np.sin(angle)], 1).astype("f4")

        # Everything soft is worked out at a quarter of the size, then enlarged.
        axis = (np.arange(size // 4) - size / 8 + 0.5) / (size / 8)
        distance = np.hypot(*np.meshgrid(axis, axis)).astype("f4")
        self.core = np.exp(-(distance / 0.20) ** 2)
        self.haze = np.exp(-(distance / 0.42) ** 2)
        self.edge = np.clip((1 - distance) / 0.1, 0, 1)
        cells = np.arange(size // 4)
        blur = np.exp(-((cells[:, None] - cells[None]) / (size / 90)) ** 2)
        self.blur = (blur / blur.sum(1, keepdims=True)).astype("f4")
        self.spin = self.signal = self.clock = 0.0

    def splat(self, points, light):
        """Turn points into soft dots: which pixels they touch, and how brightly."""
        size = self.size
        depth = 1 / (1 - 0.22 * points[..., 2])
        px = (points[..., 0] * depth * 0.31 + 0.5).ravel() * size
        py = (0.5 - points[..., 1] * depth * 0.31).ravel() * size
        light = (light * np.clip(0.55 + 0.5 * points[..., 2], 0.12, 1.1)).ravel().astype("f4")
        ix, iy = px.astype("i4"), py.astype("i4")
        ok = (ix >= 0) & (iy >= 0) & (ix < size - 1) & (iy < size - 1)
        ix, iy, light = ix[ok], iy[ok], light[ok]
        fx, fy = (px[ok] - ix).astype("f4"), (py[ok] - iy).astype("f4")
        spot = iy * size + ix
        return (np.concatenate([spot, spot + 1, spot + size, spot + size + 1]),
                np.concatenate([light * (1 - fx) * (1 - fy), light * fx * (1 - fy),
                                light * (1 - fx) * fy, light * fx * fy]))

    def paint(self, light, color):
        """Give light its color. Returns premultiplied blue, green, red."""
        light = 1 - np.exp(-1.25 * light)
        white = light ** 3 * 0.75
        return np.stack([light * (amount + (1 - amount) * white) for amount in reversed(color)], -1)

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
        gain = 2.23
        dots = [self.splat(dots, gain * (0.10 + 0.10 * level + (0.75 + 0.8 * level) * pulse)),
                self.splat(nodes, gain * (0.45 + 1.1 * level * ripple))]
        for tilt, way, wide in ((0.5, 0.5, 1.26), (-0.75, -0.35, 1.36)):
            ring = rotate(self.ring * (wide + 0.08 * level), t * way, tilt)
            dots.append(self.splat(ring, np.full(len(ring), gain * 0.34)))
        spots, lights = (np.concatenate(part) for part in zip(*dots))

        size, quarter = self.size, self.size // 4
        small = np.bincount(spots // size // 4 * quarter + spots % size // 4, lights, quarter ** 2)
        small = small.reshape(quarter, quarter).astype("f4") / 16
        soft = (1.5 * max(1, self.zoom) * (self.blur @ small @ self.blur.T) + self.core * (0.45 + 1.5 * level)
                + self.haze * (0.10 + 0.35 * level))
        glow = self.paint(soft * self.edge, color)
        glow = np.dstack([glow, glow.max(2)])
        picture = np.array(Image.fromarray((glow * 255 + 0.5).astype("u1"), "RGBX").resize((size, size), Image.BILINEAR))

        # Only pixels touched by a dot need working out at full size.
        sharp = np.bincount(spots, lights, size ** 2)
        touched = np.flatnonzero(sharp)
        near = touched // size // 4 * quarter + touched % size // 4
        fine = self.paint((sharp[touched].astype("f4") + soft.ravel()[near]) * self.edge.ravel()[near], color)
        fine = np.column_stack([fine, fine.max(1)])
        picture.reshape(-1, 4)[touched] = (fine * 255 + 0.5).astype("u1")
        return picture


def enlarge(picture, size, pool=ThreadPoolExecutor(4)):
    """Smoothly stretch a picture, sharing the work between processor cores."""
    from PIL import Image
    # RGBX, not RGBA: the colors already allow for transparency, so Pillow must not adjust them.
    source, out = Image.fromarray(picture, "RGBX"), np.empty((size, size, 4), "u1")

    def strip(i):
        top, bottom = size * i // 4, size * (i + 1) // 4
        box = (0, top * source.height / size, source.width, bottom * source.height / size)
        out[top:bottom] = np.asarray(source.resize((size, bottom - top), Image.BILINEAR, box))

    list(pool.map(strip, range(4)))
    return out


def wallpaper(width, height):
    """Jarvis's own background: near-black blue with faint instrument rings."""
    middle = np.array([width / 2, height / 2], "f4")
    x = (np.arange(width, dtype="f4") - middle[0])[None, :]
    y = (np.arange(height, dtype="f4") - middle[1])[:, None]
    away = np.hypot(x, y) / (height / 2)
    angle = np.arctan2(y, x)
    line = 1.6 / (height / 2)
    marks = np.zeros((height, width), "f4")
    for radius, parts, share, strength in ((1.02, 6, 0.82, 0.5), (1.10, 90, 0.35, 0.35), (1.34, 4, 0.60, 0.4), (1.42, 180, 0.3, 0.25)):
        on = (angle / (2 * np.pi) * parts) % 1 < share
        marks += np.clip(1.5 - np.abs(away - radius) / line, 0, 1) * on * strength
    grid = height / 24
    dot = np.maximum(np.abs((x + grid / 2) % grid - grid / 2), np.abs((y + grid / 2) % grid - grid / 2)) < 1
    marks += dot * 0.35 * np.clip(away - 0.6, 0, 1)
    # Lighter near the middle, with a dark pool right behind the brain.
    shade = np.exp(-(away / 0.95) ** 2)
    pool = 1 - 0.62 * np.clip((0.96 - away / FILL) / 0.42, 0, 1) ** 1.5
    noise = np.random.default_rng(1).random((height, width), "f4")  # hides bands in the dark gradient
    picture = np.full((height, width, 4), 255, "u1")
    for channel, (dark, light, mark) in enumerate(((14, 26, 95), (8, 13, 66), (5, 7, 38))):
        picture[..., channel] = np.clip((dark + (light - dark) * shade) * pool + mark * marks + noise, 0, 255)
    return picture


class Orb:
    """Jarvis's full-screen window, shown while he is busy. A click hides it until the next time."""

    def __init__(self, get_level, on_click=lambda: None):
        self.get_level = get_level
        self.on_click = on_click
        self.status = "Ready"
        self.hidden = False
        self.wake = threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def show(self, status):
        if status in ("Ready", "Listening"):
            self.hidden = False
        self.status = status
        if status in LOOKS and not self.hidden:
            self.wake.set()

    def run(self):
        try:
            # Draw at the screen's real sharpness instead of being stretched by Windows.
            user32 = ctypes.WinDLL("user32")
            user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetThreadDpiAwarenessContext(-4)
            screen = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
            brain, size = Brain3D(DETAIL), int(min(screen[1] * FILL, screen[0]))
            background = wallpaper(*screen)
            while True:
                self.wake.wait()
                self.wake.clear()
                self.appear(brain, size, background)
        except Exception as error:
            print("Orb error:", repr(error), flush=True)  # Jarvis still works without it

    def appear(self, brain, size, background):
        height, width = background.shape[:2]
        back = Window(0, 0, width, height, clickable=True)
        window = None
        try:
            window = Window((width - size) // 2, (height - size) // 2, size, size, back.window)
            color, speed, activity = (np.array(v, "f4") for v in LOOKS.get(self.status, LOOKS["Thinking"]))
            fade = level = 0.0
            shown = None
            before = time.perf_counter()
            while True:
                now = time.perf_counter()
                seconds, before = min(now - before, 0.1), now
                look = None if self.hidden else LOOKS.get(self.status)
                fade = min(1, fade + seconds * 5) if look else fade - seconds * 3
                if fade <= 0 and not look:
                    return
                if look:
                    ease = min(1, seconds * 6)
                    color, speed, activity = (old + (np.array(new, "f4") - old) * ease
                                              for old, new in zip((color, speed, activity), look))
                heard = min(1.0, self.get_level()) if look else 0.0
                level += (heard - level) * min(1, seconds * (22 if heard > level else 7))
                if fade != shown:
                    back.draw(background if shown is None else None, max(fade, 0))
                    shown = fade
                window.draw(enlarge(brain.frame(seconds, level, color, speed, activity), size), max(fade, 0))
                if back.clicked() and look:
                    self.hidden = True
                    self.on_click()
                time.sleep(max(0.002, 1 / FPS - (time.perf_counter() - now)))
        finally:
            if window:
                window.close()
            back.close()


class Window:
    """A see-through, always-on-top window that never takes the keyboard."""

    def __init__(self, x, y, width, height, owner=None, clickable=False):
        from ctypes import wintypes as w
        self.size = width, height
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
                (user32.UpdateLayeredWindow, w.BOOL, [handle, handle, handle, handle, handle, handle, w.DWORD, handle, w.DWORD]),
                (gdi32.CreateCompatibleDC, handle, [handle]),
                (gdi32.CreateDIBSection, handle, [handle, handle, w.UINT, handle, handle, w.DWORD]),
                (gdi32.SelectObject, handle, [handle, handle]),
                (gdi32.DeleteObject, w.BOOL, [handle]),
                (gdi32.DeleteDC, w.BOOL, [handle])):
            function.restype, function.argtypes = result, arguments

        # Layered, always on top, hidden from Alt+Tab, never focused. Clicks pass through
        # unless it is clickable; an owned window always stays in front of its owner.
        self.window = user32.CreateWindowExW(0x80000 | 0x8 | 0x80 | 0x8000000 | (0 if clickable else 0x20),
                                             "Static", "Jarvis", 0x80000000 | (0x100 if clickable else 0),
                                             x, y, width, height, owner, None, None, None)
        if not self.window:
            raise ctypes.WinError(ctypes.get_last_error())
        self.canvas = gdi32.CreateCompatibleDC(None)
        header = (ctypes.c_uint32 * 11)(40, width, 2 ** 32 - height, 1 | 32 << 16)  # top row first, 32-bit
        self.pixels = ctypes.c_void_p()
        self.bitmap = gdi32.CreateDIBSection(self.canvas, header, 0, ctypes.byref(self.pixels), None, 0)
        self.old = gdi32.SelectObject(self.canvas, self.bitmap)
        user32.ShowWindow(self.window, 8)

    def draw(self, picture, fade):
        if picture is not None:
            ctypes.memmove(self.pixels, picture.ctypes.data, picture.nbytes)
        size, origin = self.w.SIZE(*self.size), self.w.POINT(0, 0)
        blend = (ctypes.c_ubyte * 4)(0, 0, int(255 * fade), 1)
        if not self.user32.UpdateLayeredWindow(self.window, None, None, ctypes.byref(size), self.canvas,
                                               ctypes.byref(origin), 0, blend, 2):
            raise ctypes.WinError(ctypes.get_last_error())

    def clicked(self):
        """Handle waiting window messages. True if someone clicked."""
        message, click = self.w.MSG(), False
        while self.user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            click = click or message.message in (0x201, 0x204)  # left or right button down
            self.user32.DispatchMessageW(ctypes.byref(message))
        return click

    def close(self):
        self.user32.DestroyWindow(self.window)
        self.gdi32.SelectObject(self.canvas, self.old)
        self.gdi32.DeleteObject(self.bitmap)
        self.gdi32.DeleteDC(self.canvas)
