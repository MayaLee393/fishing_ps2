"""The main window."""
import json
import os
import queue
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk, messagebox

import mss

from fishing.config import CONFIG_PATH, DEBUG_DIR, DEFAULTS, INVENTORY_PATH, load_prices, migrate_settings
from fishing.debug import save_debug_image
from fishing.engine import Engine
from fishing.gui.detection_tab import DetectionTab
from fishing.gui.inventory_tab import InventoryTab
from fishing.gui.overlays import Overlay
from fishing.gui.settings_tab import SettingsTab
from fishing.gui.widgets import UndoHelper
from fishing.hotkeys import start_hotkeys
from fishing.inventory import Inventory
from fishing.system import beep
from fishing.vision.dial import dial_center


class App(InventoryTab, DetectionTab, SettingsTab):
    # settings, grouped for the Settings tab: (title, [(config key, label), ...])
    GROUPS = {
        "cast": ("Casting & bites", [
            ("cast_wait", "Pause after cast (s)"),
            ("bar_timeout", "Bite timeout, then recast (s)"),
            ("post_wait", "Wait after collect (s)"),
        ]),
        "reel": ("Reeling dial", [
            ("bar_gone", "Dial gone after (s)"),
            ("fail_pct", "FAIL if progress dots below (%)"),
            ("lead", "Needle look-ahead (s)"),
            ("pulse_period", "Pulse period (s)"),
            ("kp", "Pulse gain per degree"),
            ("hover", "Left-click bias (-1..1)"),
            ("deadband", "Deadband (deg, hold mode)"),
            ("tap_interval", "A/D tap interval (s)"),
            ("zone_gb", "Green zone color threshold"),
            ("hook_min", "Needle brightness min"),
        ]),
        "collect": ("Collecting (T)", [
            ("prompt_timeout", "Look for T prompt for (s)"),
            ("min_hold", "Min T hold (s)"),
            ("hold_max", "Max T hold (s)"),
            ("prompt_gone", "Prompt gone after (s)"),
            ("blind_hold", "Blind T hold if unseen (s, 0=off)"),
            ("match_thresh", "Prompt found threshold"),
            ("track_thresh", "Prompt still-there threshold"),
            ("name_thresh", "Item name match threshold"),
            ("skip_alert_s", "Beep while paused every (s, 0=off)"),
        ]),
    }
    NUM_FIELDS = [f for _, fields in GROUPS.values() for f in fields]
    NEW_ITEM = "+ New item..."
    REEL_TRIGGERS = {"auto": "when the minigame is detected", "hotkey": "when I press F10"}

    def __init__(self, root):
        self.root = root
        root.title("Project Slayers 2: Fishing Macro")
        root.resizable(True, True)
        self.cfg = dict(DEFAULTS)
        if os.path.exists(CONFIG_PATH):
            try:
                saved = json.load(open(CONFIG_PATH))
                if isinstance(saved, dict):
                    saved.setdefault("settings_version", 1)       # files without a version are from the bar era
                    self.cfg.update(migrate_settings(saved))
            except Exception:
                pass
        self.inv = Inventory(INVENTORY_PATH, bool(self.cfg.get("skip_new")), load_prices())
        self.bait_shown = "unset"
        self.region_ov = None
        self.inv_sig = None
        self.inv_widgets = {}
        self.inv_imgs = []
        self.engine = None
        self.overlay = None
        self.finished_reported = True
        self.flash, self.flash_until = "", 0.0
        self.loc_thread = None
        self.loc_cancel = threading.Event()
        self.loc_msg = ""
        self.loc_result = None
        self.cmds = queue.Queue()
        self.vars = {}
        self.build()
        self.undo_helpers = []
        self.install_undo(self.root)
        self.hotkeys = start_hotkeys(self.cmds.put)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.poll()

    # ------------------------------------------------------------ layout
    def build(self):
        top = ttk.Frame(self.root)
        top.pack(fill="x", padx=4, pady=(4, 0))
        self.vars["pinned"] = tk.BooleanVar(value=bool(self.cfg.get("pinned", False)))
        ttk.Checkbutton(top, text="\U0001F4CC Pin on top", variable=self.vars["pinned"], style="Toolbutton",
                        command=self.apply_pin).pack(side="right")
        nb = self.nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=4, pady=4)
        tabs = {}
        for key, title in (("run", "Run"), ("inv", "Inventory"), ("det", "Detection"), ("set", "Settings")):
            tabs[key] = ttk.Frame(nb)
            nb.add(tabs[key], text=title)
        self.build_run(tabs["run"])
        self.build_inventory(tabs["inv"])
        self.build_detection(tabs["det"])
        self.build_settings(tabs["set"])
        self.refresh()
        self.apply_pin()
        self.fit_window()

    def install_undo(self, widget):
        """Gives every text field Ctrl+Z / Ctrl+Y."""
        try:
            by_name = {str(v): v for v in self.vars.values()}
            for w in widget.winfo_children():
                try:
                    if w.winfo_class() == "TEntry":
                        var = by_name.get(str(w.cget("textvariable")))
                        if var is not None:
                            self.undo_helpers.append(UndoHelper(var, w))
                except Exception:
                    pass
                self.install_undo(w)
        except Exception:
            pass

    def apply_pin(self):
        """Pin button: keep this window above all other windows."""
        pinned = bool(self.vars["pinned"].get())
        self.cfg["pinned"] = pinned
        try:
            self.root.attributes("-topmost", pinned)
        except Exception:
            pass

    def fit_window(self):
        """Open at a size that fits every tab but never taller/wider than the screen (the lists scroll)."""
        try:
            r = self.root
            r.update_idletasks()
            w = min(r.winfo_reqwidth() + 10, r.winfo_screenwidth() - 60)
            h = min(r.winfo_reqheight() + 10, r.winfo_screenheight() - 120)
            r.geometry("%dx%d+40+20" % (w, h))
            r.minsize(560, 420)
        except Exception:
            pass

    def build_run(self, tab):
        pad = {"padx": 6, "pady": 3}
        f = ttk.LabelFrame(tab, text="Control")
        f.pack(fill="x", **pad)
        self.btn = ttk.Button(f, text="Start (F6)", command=self.toggle, width=14)
        self.btn.grid(row=0, column=0, **pad)
        ttk.Label(f, text="Run for (min, 0 = forever):").grid(row=0, column=1, **pad)
        self.vars["run_minutes"] = tk.StringVar(value=str(self.cfg["run_minutes"]))
        ttk.Entry(f, textvariable=self.vars["run_minutes"], width=7).grid(row=0, column=2, **pad)
        ttk.Label(f, text="Start delay (s):").grid(row=1, column=1, **pad)
        self.vars["start_delay"] = tk.StringVar(value=str(self.cfg["start_delay"]))
        ttk.Entry(f, textvariable=self.vars["start_delay"], width=7).grid(row=1, column=2, **pad)
        self.vars["require_focus"] = tk.BooleanVar(value=bool(self.cfg["require_focus"]))
        ttk.Checkbutton(f, text="Only act while this window is in front:", variable=self.vars["require_focus"]).grid(
            row=2, column=0, columnspan=2, sticky="w", **pad)
        self.vars["focus_title"] = tk.StringVar(value=str(self.cfg["focus_title"]))
        ttk.Entry(f, textvariable=self.vars["focus_title"], width=10).grid(row=2, column=2, **pad)
        self.vars["low_power"] = tk.BooleanVar(value=bool(self.cfg.get("low_power")))
        ttk.Checkbutton(f, text="Low-power mode (laggy laptop: fewer checks, lighter window updates)",
                        variable=self.vars["low_power"]).grid(row=3, column=0, columnspan=3, sticky="w", **pad)
        self.vars["read_names"] = tk.BooleanVar(value=bool(self.cfg.get("read_names", True)))
        ttk.Checkbutton(f, text="Read item names and add them to the inventory "
                                "(off = collect everything, Don't-collect ticks are ignored)",
                        variable=self.vars["read_names"]).grid(row=4, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(f, text="Stop if no catch for (min, 0 = never):").grid(row=6, column=1, **pad)
        self.vars["no_catch_minutes"] = tk.StringVar(value=str(self.cfg.get("no_catch_minutes", 20)))
        ttk.Entry(f, textvariable=self.vars["no_catch_minutes"], width=7).grid(row=6, column=2, **pad)
        self.vars["blind_t"] = tk.BooleanVar(value=bool(self.cfg.get("blind_t", True)))
        ttk.Checkbutton(f, text="Hold T anyway when the item prompt isn't recognised (blind T hold)",
                        variable=self.vars["blind_t"]).grid(row=5, column=0, columnspan=3, sticky="w", **pad)

        rf = ttk.LabelFrame(tab, text="Reel-only mode (you cast and hold T yourself)")
        rf.pack(fill="x", **pad)
        self.vars["reel_only"] = tk.BooleanVar(value=bool(self.cfg.get("reel_only")))
        ttk.Checkbutton(rf, text="The macro only plays the reeling minigame", variable=self.vars["reel_only"]).grid(
            row=0, column=0, columnspan=2, sticky="w", **pad)
        ttk.Label(rf, text="Start reeling:").grid(row=1, column=0, sticky="w", **pad)
        self.vars["reel_trigger"] = tk.StringVar(
            value=self.REEL_TRIGGERS["hotkey" if self.cfg.get("reel_trigger") == "hotkey" else "auto"])
        ttk.Combobox(rf, textvariable=self.vars["reel_trigger"], values=list(self.REEL_TRIGGERS.values()), width=26,
                     state="readonly").grid(row=1, column=1, sticky="w", **pad)

        st = ttk.LabelFrame(tab, text="Status")
        st.pack(fill="x", **pad)
        self.status = ttk.Label(st, text="Stopped | Catches: 0 | Misses: 0 | Fails: 0")
        self.status.grid(row=0, column=0, sticky="w", **pad)
        self.last_lbl = ttk.Label(st, text="Last item: -")
        self.last_lbl.grid(row=1, column=0, sticky="w", **pad)
        self.profit_lbl = ttk.Label(st, text="Profit: 0")
        self.profit_lbl.grid(row=2, column=0, sticky="w", **pad)
        self.unk_run_lbl = ttk.Label(st, text="", foreground="#c62828")
        self.unk_run_lbl.grid(row=3, column=0, sticky="w", **pad)
        ttk.Label(tab, justify="left", foreground="#555555", text=(
            "F6 start/stop   F7 quit   F8 debug screenshot   F9 show/hide where the macro looks   F10 reel now\n"
            "First time: Detection tab > Auto-locate.  Items you don't want: Inventory tab > tick \"Don't collect\".\n"
            "While such an item is still on screen the macro pauses (no casting) until it is gone.")).pack(
            fill="x", padx=10, pady=6)

    def refresh(self):
        cx, cy = dial_center(self.cfg["bar"])
        self.bar_lbl.config(text="Dial: centre x={:.0f} y={:.0f}, UI scale {:.2f}".format(
            cx, cy, float(self.cfg.get("ui_scale", 1.0) or 1.0)))
        self.prompt_lbl.config(text="Prompt area: x={} y={} w={} h={}".format(*self.cfg["prompt_area"]))

    def collect(self):
        s = dict(self.cfg)
        try:
            for key, _ in self.NUM_FIELDS:
                s[key] = float(self.vars[key].get())
            for key in ("run_minutes", "no_catch_minutes", "start_delay"):
                s[key] = float(self.vars[key].get())
        except ValueError:
            messagebox.showerror("Invalid value", "One of the numeric fields isn't a number.")
            return None
        s["error_level"] = float(self.vars["error_level"].get())
        s["mode"] = self.vars["mode"].get()
        for key in ("use_m2", "swap_buttons", "tap_keys", "click_bite"):
            s[key] = bool(self.vars[key].get())
        s["require_focus"] = bool(self.vars["require_focus"].get())
        s["low_power"] = bool(self.vars["low_power"].get())
        s["read_names"] = bool(self.vars["read_names"].get())
        s["blind_t"] = bool(self.vars["blind_t"].get())
        s["skip_new"] = bool(self.vars["skip_new"].get())
        s["pinned"] = bool(self.vars["pinned"].get())
        s["reel_only"] = bool(self.vars["reel_only"].get())
        s["reel_trigger"] = "hotkey" if self.vars["reel_trigger"].get() == self.REEL_TRIGGERS["hotkey"] else "auto"
        s["focus_title"] = self.vars["focus_title"].get().strip() or "Roblox"
        self.cfg.update(s)
        return s

    def save(self):
        try:
            json.dump(self.cfg, open(CONFIG_PATH, "w"), indent=2)
        except Exception:
            pass

    def toggle(self):
        if self.loc_thread and self.loc_thread.is_alive():
            self.loc_cancel.set()                      # F6 cancels Auto-locate
            return
        if self.engine and self.engine.is_alive():
            self.engine.stop.set()
            return
        s = self.collect()
        if not s:
            return
        self.save()
        self.finished_reported = False
        self.inv.skip_new = s["skip_new"]
        if not self.apply_bait():
            return
        self.engine = Engine(s, self.inv)
        self.engine.start()
        self.overlay = Overlay(self.root)
        if not self.vars["pinned"].get():            # a pinned window stays visible
            self.root.iconify()

    def poll(self):
        """Runs ~7x a second: handles the hotkeys and refreshes the window. It always reschedules itself, even after
        an error (an error here used to stop this loop - and with it every hotkey)."""
        alive = True
        try:
            alive = self._poll() is not False
        except Exception:
            self.gui_error(traceback.format_exc())
        if alive:
            self.root.after(300 if self.cfg.get("low_power") else 150, self.poll)

    def gui_error(self, tb):
        """Logs a window-side error to assets/debug/gui_errors.txt and shows a short note instead of freezing."""
        try:
            os.makedirs(DEBUG_DIR, exist_ok=True)
            with open(os.path.join(DEBUG_DIR, "gui_errors.txt"), "a") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + tb + "\n")
        except Exception:
            pass
        self.flash = "A window error was logged in assets\\debug\\gui_errors.txt - hotkeys still work"
        self.flash_until = time.time() + 8
        try:
            self.status.config(text=self.flash)
        except Exception:
            pass

    def handle_cmd(self, c):
        if c == "toggle":
            self.toggle()
        elif c == "reel":
            if self.engine and self.engine.is_alive():
                self.engine.reel_now.set()
                beep(1100, 60)
        elif c == "regions":
            try:
                self.toggle_regions()
            except Exception:                       # never let the F9 view break the main loop
                self.region_ov = None
        elif c == "debug":
            with mss.mss() as sct:
                path = save_debug_image(sct, self.cfg, "manual")
            self.flash = ("Saved " + path) if path else "Could not save screenshot"
            self.flash_until = time.time() + 5
            beep(1000, 80)

    def _poll(self):
        try:
            while True:
                c = self.cmds.get_nowait()
                if c == "quit":
                    self.close()
                    return False
                try:
                    self.handle_cmd(c)
                except Exception:
                    self.gui_error(traceback.format_exc())
        except queue.Empty:
            pass

        # ---- Auto-locate progress / result
        lt = self.loc_thread
        if lt is not None:
            if lt.is_alive():
                if self.overlay:
                    self.overlay.set("Auto-locating...", self.loc_msg)
            elif self.loc_result is not None:
                res, note = self.loc_result
                self.loc_thread, self.loc_result = None, None
                if self.overlay:
                    self.overlay.close()
                    self.overlay = None
                self.root.deiconify()
                if res:
                    self.cfg.update(res)
                    self.cfg["calibrated"] = True
                    self.save()
                    self.refresh()
                    beep(1500, 200)
                    messagebox.showinfo("Locked on", note + "\n\nDial area: %s\nPrompt area: %s\n\n"
                                        "Settings saved. You can press Start now." % (
                                            res["bar"], res["prompt_area"]))
                else:
                    messagebox.showwarning("Auto-locate failed", note +
                                           "\n\nA screenshot was saved in assets\\debug.")

        self.refresh_inventory()
        self.show_unidentified()
        self.update_regions()

        # ---- macro status
        e = self.engine
        if e and e.swap_learned is not None and bool(self.cfg.get("swap_buttons")) != e.swap_learned:
            self.cfg["swap_buttons"] = e.swap_learned          # the macro found the buttons work the other way
            self.vars["swap_buttons"].set(e.swap_learned)
            self.save()
        if e and e.is_alive():
            el = int(time.time() - e.t0) if e.state and not e.state.startswith("Starting") else 0
            pct = (f" | {'game' if e.real_pct is not None else 'est'} {e.est_pct:.0f}%") if e.est_pct is not None else ""
            self.last_lbl.config(text="Last item: " + (e.last_item or "-"))
            stats = (f"Catches: {self.inv.catches()}   Misses: {self.inv.misses}   Fails: {self.inv.fails}   "
                     f"{el//3600:02d}:{el%3600//60:02d}:{el%60:02d}")
            self.status.config(text=f"{e.state}{pct} | {stats}")
            self.btn.config(text="Stop (F6)")
            if self.overlay:
                info = e.info
                if e.warning:
                    info = "WARNING: " + e.warning
                if time.time() < self.flash_until:
                    info = self.flash
                self.overlay.set(e.state + pct, (info + "\n" if info else "") + stats)
        else:
            self.btn.config(text="Start (F6)")
            if e and not self.finished_reported:
                self.finished_reported = True
                if self.overlay:
                    self.overlay.close()
                    self.overlay = None
                self.root.deiconify()
                if e.relocated:
                    for k in ("bar", "exit_btn", "prompt_area", "ui_scale"):
                        self.cfg[k] = list(e.s[k]) if isinstance(e.s[k], (list, tuple)) else e.s[k]
                    self.cfg["calibrated"] = True
                    self.save()
                    self.refresh()
                self.status.config(text=f"Stopped | Catches: {self.inv.catches()} | Misses: {self.inv.misses} | Fails: {self.inv.fails}")
                if e.stop_reason:
                    messagebox.showinfo("Stopped", e.stop_reason)
                self.show_unidentified()
                if e.error:
                    messagebox.showerror("The macro stopped because of an error",
                                         e.error[-1500:] + "\n\nPlease send me this text.")
                elif e.last_debug:
                    self.status.config(text=self.status.cget("text") + "  | debug screenshots in assets\\debug")

    def close(self):
        if self.engine:
            self.engine.stop.set()
        if self.loc_thread and self.loc_thread.is_alive():
            self.loc_cancel.set()
        if self.overlay:
            self.overlay.close()
        if self.region_ov:
            self.region_ov.close()
        self.collect()
        self.save()
        self.inv.save()
        self.root.destroy()
        os._exit(0)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()
