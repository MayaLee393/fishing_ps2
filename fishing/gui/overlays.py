"""The status box (top-left) and the F9 regions view."""
import ctypes
import time
import tkinter as tk

import mss
import numpy as np

from fishing.vision.dial import REF_R, analyze_dial, dial_center, key_boxes


class Overlay:
    """Small always-on-top, click-through status box in the top-left corner of the screen."""

    def __init__(self, root):
        self.win = tk.Toplevel(root)
        w = self.win
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        try:
            w.attributes("-alpha", 0.92)
        except Exception:
            pass
        w.configure(bg="#111111")
        w.geometry("+20+20")
        self.big = tk.Label(w, text="", font=("Segoe UI", 26, "bold"), fg="#ffd24a", bg="#111111",
                            padx=14, pady=4, anchor="w", justify="left")
        self.big.pack(fill="x")
        self.small = tk.Label(w, text="", font=("Segoe UI", 11), fg="#ffffff", bg="#111111",
                              padx=14, pady=2, anchor="w", justify="left", wraplength=560)
        self.small.pack(fill="x")
        self.foot = tk.Label(w, text="F6 = stop    F7 = quit    F8 = debug screenshot    F9 = show regions    F10 = reel now",
                             font=("Segoe UI", 9), fg="#999999", bg="#111111", padx=14, pady=4, anchor="w")
        self.foot.pack(fill="x")
        w.update_idletasks()
        self._click_through()

    def _click_through(self):
        """Make the overlay ignore the mouse and never take focus away from the game."""
        try:
            u = ctypes.windll.user32
            hwnd = u.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            style = u.GetWindowLongW(hwnd, -20)
            u.SetWindowLongW(hwnd, -20, style | 0x08000000 | 0x80 | 0x20 | 0x80000)
        except Exception:
            pass

    def set(self, big, small=""):
        if (big, small) == getattr(self, "_shown", None):
            return                               # unchanged: skip the redraw (cheaper on slow PCs)
        self._shown = (big, small)
        try:
            self.big.config(text=big)
            self.small.config(text=small)
        except tk.TclError:
            pass                                 # the box was already closed (e.g. while the program closes)

    def close(self):
        try:
            self.win.destroy()
        except Exception:
            pass


class RegionOverlay:
    """F9: full-screen, see-through, click-through view of where the macro is looking (dial, A/D keys, prompt
    search area, the prompt it found + the name band) and what it sees in the bar (zone / hook)."""

    def __init__(self, root):
        self.win = tk.Toplevel(root)
        w = self.win
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        self.W, self.H = root.winfo_screenwidth(), root.winfo_screenheight()
        w.geometry("%dx%d+0+0" % (self.W, self.H))
        w.configure(bg="black")
        try:
            w.attributes("-transparentcolor", "black")
        except Exception:
            try:
                w.attributes("-alpha", 0.4)
            except Exception:
                pass
        self.cv = tk.Canvas(w, bg="black", highlightthickness=0, width=self.W, height=self.H)
        self.cv.pack(fill="both", expand=True)
        w.update_idletasks()
        try:
            u = ctypes.windll.user32
            hwnd = u.GetParent(w.winfo_id()) or w.winfo_id()
            style = u.GetWindowLongW(hwnd, -20)
            u.SetWindowLongW(hwnd, -20, style | 0x08000000 | 0x80 | 0x20 | 0x80000)
        except Exception:
            pass

    def box(self, r, color, label, dash=None, width=2):
        x, y, w, h = [int(v) for v in r]
        self.cv.create_rectangle(x, y, x + w, y + h, outline=color, width=width, dash=dash)
        self.cv.create_text(x + 4, max(y - 10, 8), text=label, fill=color, anchor="w", font=("Segoe UI", 10, "bold"))

    def draw(self, s, engine=None):
        cv = self.cv
        cv.delete("all")
        self.box(s["prompt_area"], "#00e5ff", "PROMPT SEARCH AREA (looks for the bite '!' and 'Claim' here)", dash=(6, 4))
        k = float(s.get("ui_scale", 1.0) or 1.0)
        self.box(s["bar"], "#ff40ff", "DIAL AREA")
        cx, cy = dial_center(s["bar"])
        R = REF_R * k
        cv.create_oval(cx - R, cy - R, cx + R, cy + R, outline="#ff40ff", dash=(2, 4))
        for key, box in key_boxes(s["bar"], k).items():
            self.box(box, "#ffffff", key.upper(), dash=(2, 3), width=1)
        try:                                               # what the macro sees on the dial right now
            with mss.mss() as sct:
                l, t, w, h = s["bar"]
                a = np.asarray(sct.grab({"left": int(l), "top": int(t), "width": int(w), "height": int(h)}))
                img = np.ascontiguousarray(a[:, :, :3][:, :, ::-1]).astype(np.int16)
            d = analyze_dial(img, s)

            def ray(deg, color, label, r0=0.7, r1=1.25):
                rad_ = np.radians(deg)
                sx, sy = np.sin(rad_), -np.cos(rad_)
                cv.create_line(cx + sx * R * r0, cy + sy * R * r0, cx + sx * R * r1, cy + sy * R * r1, fill=color, width=3)
                cv.create_text(cx + sx * R * (r1 + 0.1), cy + sy * R * (r1 + 0.1), text=label, fill=color)
            if d["zone"]:
                ray(d["zone"][0], "#ffee00", "zone")
                ray(d["zone"][1], "#ffee00", "zone")
            if d["needle"] is not None:
                ray(d["needle"], "#40ff40", "needle", 0.5, 1.1)
            if d["progress"]:
                cv.create_text(cx, cy + R * 1.3, text="progress %d%%" % (d["progress"] * 100), fill="#ffee00")
        except Exception:
            pass
        lb = getattr(engine, "last_box", None) if engine else None
        if lb and time.time() - lb[5] < 4.0:
            x, y, w, h, sc = lb[:5]
            self.box((x, y, w, h), "#80ff00", "'Claim' found (size x%.2f)" % sc, width=3)
            self.box((x - 8 * sc, y - 26 * sc, 568 * sc, 26.5 * sc), "#ffa000", "ITEM NAME is read here", dash=(3, 3))
        cv.create_text(20, self.H - 30, anchor="w", fill="white", font=("Segoe UI", 12, "bold"),
                       text="Regions view - F9 to hide")

    def close(self):
        try:
            self.win.destroy()
        except Exception:
            pass
