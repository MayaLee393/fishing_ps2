"""Detection tab: auto-locate, manual region selection, the Claim template and the detection test."""
import os
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk, messagebox

import mss
import numpy as np
from PIL import Image, ImageDraw

from fishing.config import DEBUG_DIR, TEMPLATE_PATH
from fishing.debug import save_debug_image
from fishing.engine import Engine
from fishing.gui.overlays import Overlay, RegionOverlay
from fishing.vision.dial import REF_R, analyze_dial, dial_region, dial_visible
from fishing.vision.locate import locate_regions


class DetectionTab:
    """Mixin for App."""

    def build_detection(self, tab):
        pad = {"padx": 6, "pady": 3}
        d = ttk.LabelFrame(tab, text="Detection")
        d.pack(fill="x", **pad)
        ttk.Button(d, text="Auto-locate (recommended): press, then cast and wait for the minigame",
                   command=self.auto_locate).grid(row=0, column=0, columnspan=2, sticky="ew", **pad)
        self.bar_lbl = ttk.Label(d)
        self.bar_lbl.grid(row=1, column=0, sticky="w", **pad)
        ttk.Button(d, text="Select dial (drag around its ring)", command=lambda: self.select("bar")).grid(
            row=1, column=1, **pad)
        self.prompt_lbl = ttk.Label(d)
        self.prompt_lbl.grid(row=3, column=0, sticky="w", **pad)
        ttk.Button(d, text="Select prompt search area", command=lambda: self.select("prompt_area")).grid(
            row=3, column=1, **pad)
        ttk.Button(d, text="Capture 'Claim' text", command=lambda: self.select("collect_tpl")).grid(
            row=4, column=0, columnspan=2, **pad)
        ttk.Button(d, text="Test detection (saves debug image; also reads the item name)",
                   command=self.test_detection).grid(row=5, column=0, columnspan=2, **pad)
        ttk.Button(d, text="Show / hide where the macro looks (F9)", command=self.toggle_regions).grid(
            row=6, column=0, columnspan=2, **pad)

    def toggle_regions(self):
        if self.region_ov:
            self.region_ov.close()
            self.region_ov = None
            return
        # F9 only looks at the saved regions: it never validates the settings fields, so it can't pop up error boxes
        self.region_ov = RegionOverlay(self.root)
        self.update_regions()

    def update_regions(self):
        if not self.region_ov:
            return
        e = self.engine
        running = bool(e and e.is_alive())
        try:
            self.region_ov.draw(e.s if running else self.cfg, e if running else None)
        except Exception:
            pass

    def auto_locate(self):
        if self.engine and self.engine.is_alive():
            messagebox.showinfo("Busy", "Stop the macro first.")
            return
        if self.loc_thread and self.loc_thread.is_alive():
            return
        s = self.collect()
        if not s:
            return
        self.loc_cancel.clear()
        self.loc_result = None
        self.loc_msg = "Switch to the game, cast a line yourself, click on the '!' and wait for the reeling dial."
        self.loc_thread = threading.Thread(target=self._locate_worker, args=(s,), daemon=True)
        self.loc_thread.start()
        self.overlay = Overlay(self.root)
        if not self.vars["pinned"].get():            # a pinned window stays visible
            self.root.iconify()

    def _locate_worker(self, s):
        deadline = time.time() + 180
        last = ""
        try:
            with mss.mss() as sct:
                mon = sct.monitors[0]
                while time.time() < deadline and not self.loc_cancel.is_set():
                    shot = np.ascontiguousarray(np.asarray(sct.grab(mon))[:, :, :3][:, :, ::-1])
                    res, note = locate_regions(shot, s)
                    if res:
                        for k, (l, t, w, h) in res.items():
                            res[k] = [l + mon["left"], t + mon["top"], w, h]
                        self.loc_result = (res, note)
                        return
                    last = note
                    self.loc_msg = "Cast a line and wait for the reeling dial  (%ds left)\n%s" % (
                        deadline - time.time(), note)
                    time.sleep(0.4)
                if not self.loc_cancel.is_set():
                    save_debug_image(sct, s, "autolocate_failed")
            self.loc_result = (None, "Cancelled." if self.loc_cancel.is_set() else (last or "Timed out."))
        except Exception:
            self.loc_result = (None, traceback.format_exc())

    def select(self, key):
        self.root.withdraw()
        ov = tk.Toplevel()
        ov.attributes("-fullscreen", True)
        ov.attributes("-alpha", 0.3)
        ov.attributes("-topmost", True)
        ov.configure(bg="black", cursor="crosshair")
        cv = tk.Canvas(ov, bg="black", highlightthickness=0)
        cv.pack(fill="both", expand=True)
        msgs = {
            "bar": "Drag a box tightly around the dial's outer ring of ticks (Esc = cancel)",
            "prompt_area": "Drag a LARGE box around the whole area where the '!' and the T prompt can appear (Esc = cancel)",
            "collect_tpl": "With the T prompt on screen, drag a tight box around the small word 'Claim' (Esc = cancel)",
        }
        msg = msgs[key]
        cv.create_text(600, 40, text=msg, fill="white", font=("Segoe UI", 16))
        st = {}

        def down(e):
            st["x"], st["y"] = e.x_root, e.y_root
            st["r"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline="red", width=2)

        def move(e):
            if "r" in st:
                cv.coords(st["r"], st["x"] - ov.winfo_rootx(), st["y"] - ov.winfo_rooty(), e.x, e.y)

        def up(e):
            if "x" in st:
                l, t = min(st["x"], e.x_root), min(st["y"], e.y_root)
                w, h = abs(e.x_root - st["x"]), abs(e.y_root - st["y"])
                if w > 5 and h > 5:
                    if key == "collect_tpl":
                        ov.destroy()
                        ov.update()
                        time.sleep(0.2)
                        self.capture_template(l, t, w, h)
                        self.root.deiconify()
                        return
                    if key == "bar":                   # box around the ring -> centre + UI scale
                        k = (w + h) / 4.0 / (REF_R + 14)   # the ticks' outer edge is ~14 px outside REF_R
                        self.cfg["ui_scale"] = round(k, 3)
                        self.cfg["bar"] = dial_region(l + w / 2.0, t + h / 2.0, k)
                        self.cfg["calibrated"] = True
                    else:
                        self.cfg[key] = [l, t, w, h]
            ov.destroy()
            self.root.deiconify()
            self.refresh()

        def cancel(e):
            ov.destroy()
            self.root.deiconify()

        cv.bind("<ButtonPress-1>", down)
        cv.bind("<B1-Motion>", move)
        cv.bind("<ButtonRelease-1>", up)
        ov.bind("<Escape>", cancel)
        ov.focus_force()

    def capture_template(self, l, t, w, h):
        with mss.mss() as sct:
            a = np.asarray(sct.grab({"left": l, "top": t, "width": w, "height": h}))[:, :, :3][:, :, ::-1]
        Image.fromarray(np.ascontiguousarray(a).min(2)).save(TEMPLATE_PATH)
        messagebox.showinfo("Saved", "Saved your own 'Claim' template (it works at any size).\n"
                                     "It is used the next time you press Start.\n\n"
                                     "To go back to the built-in one, delete assets/claim_template.png "
                                     "next to the program.")

    def test_detection(self):
        s = self.collect()
        if not s:
            return
        e = Engine(s, self.inv)
        with mss.mss() as sct:
            img = e.grab(sct, s["bar"])
            keys = e.lit_keys(sct)
            bite = e.check_bite(sct)
            shot_path = save_debug_image(sct, s, "test")
        d = analyze_dial(img, s)
        with mss.mss() as sct:
            pscore, pbox, pscale = e.scan_prompt(sct)
            crop = e.read_name(sct, pbox, pscale) if (pbox and pscore >= s["match_thresh"]) else None
        ppos = None if pbox is None else (pbox[0], pbox[1])
        pct_line = ("Progress dots: %d%%" % (d["progress"] * 100) if dial_visible(d) else
                    "Progress dots: (only visible during the minigame)")
        pct_line += "\nKey prompt lit: %s\nBite '!' icon: %s" % (
            ", ".join(k.upper() for k in keys) or "none", "FOUND at %s" % (bite,) if bite else "not on screen")
        if crop is None:
            name_line = "Item name: (prompt not on screen or name not readable)"
        else:
            nm, nsc = self.inv.identify(crop, s["name_thresh"])
            name_line = ("Item name: %s (match %.2f)" % (nm, nsc)) if nm else (
                "Item name: not in your list yet (best match %.2f) - it would be added as Unknown" % nsc)
        dbg = Image.fromarray(img.astype(np.uint8))
        dr = ImageDraw.Draw(dbg)
        dcx, dcy = dbg.width / 2.0, dbg.height / 2.0
        R = REF_R * float(s.get("ui_scale", 1.0) or 1.0)

        def ray(deg, color):
            a = np.radians(deg)
            dr.line([dcx + np.sin(a) * R * 0.6, dcy - np.cos(a) * R * 0.6,
                     dcx + np.sin(a) * R * 1.15, dcy - np.cos(a) * R * 1.15], fill=color, width=2)
        if d["zone"]:
            ray(d["zone"][0], (255, 0, 255))
            ray(d["zone"][1], (255, 0, 255))
        if d["needle"] is not None:
            ray(d["needle"], (0, 255, 255))
        os.makedirs(DEBUG_DIR, exist_ok=True)
        path = os.path.join(DEBUG_DIR, "detection_test.png")
        dbg.resize((dbg.width * 2, dbg.height * 2)).save(path)
        zone, needle = d["zone"], d["needle"]
        messagebox.showinfo(
            "Detection test",
            f"Green zone: {'NOT found' if not zone else f'found ({zone[0]:.0f} to {zone[1]:.0f} degrees)'}\n"
            f"Needle: {'NOT found' if needle is None else f'found ({needle:.0f} degrees, 0 = top)'}\n"
            f"T prompt 'Claim' best match: {pscore:.2f} at {ppos} "
            f"({'FOUND' if pscore >= s['match_thresh'] else 'not found'}; typical when the prompt is on screen: 0.80-1.00)\n\n"
            f"{pct_line}\n{name_line}\n\n"
            f"Saved {path}\nmagenta lines = zone edges, cyan line = needle.\n"
            f"Full-screen screenshot with your regions drawn on it: {shot_path}\n"
            f"Run this while the minigame is on screen.")
