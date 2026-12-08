"""The macro itself: cast, hook, play the dial minigame, collect. Runs in its own thread."""
import os
import random
import threading
import time
import traceback
from collections import deque

import mss
import numpy as np
import pydirectinput

from fishing.config import DEBUG_DIR
from fishing.debug import save_debug_image
from fishing.inventory import Inventory
from fishing.system import beep, foreground_title
from fishing.vision.dial import analyze_dial, dial_center, dial_visible, find_bite, key_boxes, key_lit, wrap180
from fishing.vision.locate import find_dial, locate_regions
from fishing.vision.names import extract_name, name_similarity
from fishing.vision.prompt import PROMPT_SCALES, find_prompt, load_collect_template, track_prompt


class Engine(threading.Thread):
    def __init__(self, s, inv=None):
        super().__init__(daemon=True)
        self.s = s
        self.inv = inv if inv is not None else Inventory(None, bool(s.get("skip_new")))
        self.end = None
        self.last_item = ""
        self.stop_reason = ""
        self.reel_now = threading.Event()      # set by the F10 hotkey (reel-only mode, "when I press F10")
        self.warning = ""
        self.real_pct = None           # last percentage read from the screen
        self.last_box = None           # (x, y, w, h, scale, time) of the last prompt found, for the F9 view
        self.stop = threading.Event()
        self.state = "Starting"
        self.est_pct = None
        self.t0 = time.time()
        self.mouse_down = False
        self.right_down = False
        self.last_progress = None      # 0..1 progress dots when the dial closed (1 = caught)
        self.key_taps = 0
        self.last_hook_click = 0.0
        self.template = load_collect_template()
        self.info = ""                 # live detail line shown in the overlay
        self.error = None
        self.last_exit_frac = 0.0
        self.false_start = False
        self.last_prompt_score = 0.0
        self.fg_title = ""
        self.debug_saved = 0
        self.last_debug = None
        self.relocated = 0
        self.reloc_note = ""
        self.swap_learned = None       # set when the macro finds the mouse buttons work the other way round
        self.dir_score = 0.0           # evidence that the buttons are right (+) or swapped (-), see check_direction
        self.dir_total = 0.0
        self.dir_moves = 0

    # session counters live in the inventory so they keep counting across F6 stop/start
    @property
    def cycles(self):
        return self.inv.catches()

    @property
    def fails(self):
        return self.inv.fails

    @fails.setter
    def fails(self, v):
        self.inv.fails = v

    @property
    def blind(self):
        return self.inv.misses

    @blind.setter
    def blind(self, v):
        self.inv.misses = v

    # --- input
    def set_mouse(self, down):
        """Left button (also used for casting / hooking)."""
        if down and not self.mouse_down:
            pydirectinput.mouseDown(button="left")
        elif not down and self.mouse_down:
            pydirectinput.mouseUp(button="left")
        self.mouse_down = down

    def set_right(self, down):
        if down and not self.right_down:
            pydirectinput.mouseDown(button="right")
        elif not down and self.right_down:
            pydirectinput.mouseUp(button="right")
        self.right_down = down

    def pull(self, direction):
        """direction: -1 = pull the needle left (counter-clockwise), +1 = right (clockwise), 0 = let go."""
        left_btn_pulls_left = not self.s.get("swap_buttons")
        want_left = (direction < 0) if left_btn_pulls_left else (direction > 0)
        want_right = (direction != 0) and not want_left
        if want_right and not self.s.get("use_m2", True):
            want_right = False
        # release first, then press: never both buttons at once
        if not want_left:
            self.set_mouse(False)
        if not want_right:
            self.set_right(False)
        if want_left:
            self.set_mouse(True)
        if want_right:
            self.set_right(True)

    def release_all(self):
        self.set_mouse(False)
        try:
            self.set_right(False)
        except Exception:
            pass
        for k in ("t", "a", "d"):
            try:
                pydirectinput.keyUp(k)
            except Exception:
                pass

    def wait(self, sec):
        return not self.stop.wait(max(0.0, sec))

    def jitter(self, base, pct=0.15):
        return base if self.s["error_level"] <= 0 else base * random.uniform(1 - pct, 1 + pct)

    # --- capture
    def grab(self, sct, region, dtype=np.int16):
        l, t, w, h = region
        a = np.asarray(sct.grab({"left": int(l), "top": int(t), "width": int(w), "height": int(h)}))
        return a[:, :, :3][:, :, ::-1].astype(dtype)

    def scan_prompt(self, sct):
        """Search the whole prompt area. Returns (score, (x, y, w, h) in SCREEN coords or None, scale)."""
        mon = sct.monitors[0]
        l, t, w, h = self.s["prompt_area"]
        r, b = min(l + w, mon["left"] + mon["width"]), min(t + h, mon["top"] + mon["height"])
        l, t = max(l, mon["left"]), max(t, mon["top"])
        w, h = r - l, b - t
        if w < 150 or h < 60:                    # search box is off-screen / too small
            self.last_prompt_score = 0.0
            return 0.0, None, 1.0
        k = float(self.s.get("ui_scale", 1.0) or 1.0)
        score, box, scale = find_prompt(self.grab(sct, (l, t, w, h), np.uint8), self.template,
                                        tuple(sc * k for sc in PROMPT_SCALES))
        self.last_prompt_score = score
        if box:
            box = (box[0] + l, box[1] + t, box[2], box[3])
            if score >= self.s["match_thresh"]:
                self.last_box = (box[0], box[1], box[2], box[3], scale, time.time())
        return score, box, scale

    def track(self, sct, last):
        """Re-check a known prompt position (screen coords). Returns (score, box or None, scale)."""
        _, (x, y, w, h), scale = last
        mon = sct.monitors[0]
        m = 60
        l, t = max(mon["left"], x - m), max(mon["top"], y - m)
        r = min(mon["left"] + mon["width"], x + w + m)
        b = min(mon["top"] + mon["height"], y + h + m)
        if r - l < w + 4 or b - t < h + 4:
            return 0.0, None, scale
        score, box, sc2 = track_prompt(self.grab(sct, (l, t, r - l, b - t), np.uint8), self.template,
                                       (0.0, (x - l, y - t, w, h), scale), margin=m)
        self.last_prompt_score = score
        if box:
            box = (box[0] + l, box[1] + t, box[2], box[3])
            if score >= self.s["track_thresh"]:
                self.last_box = (box[0], box[1], box[2], box[3], sc2, time.time())
        return score, box, sc2

    def focus_ok(self):
        if not self.s.get("require_focus"):
            return True
        title = foreground_title()
        if title is None:
            return True
        self.fg_title = title
        return self.s["focus_title"].lower() in title.lower()

    def wait_for_focus(self):
        """Pauses (no clicks) until the game window is in front. False if stopped."""
        while not self.stop.is_set():
            if self.focus_ok():
                return True
            self.set_mouse(False)
            self.state = "PAUSED - click on the game window"
            self.info = "Window in front is '%s' (needs to contain '%s')" % (self.fg_title, self.s["focus_title"])
            time.sleep(0.25)
        return False

    def check_scale(self, sct):
        """Once per session, at the first minigame: if the dial's size shows a different UI scale than the settings
        (other screen size / window size), re-anchor everything to it."""
        if getattr(self, "scale_checked", False):
            return
        self.scale_checked = True
        try:
            mon = sct.monitors[0]
            img = np.ascontiguousarray(np.asarray(sct.grab(mon))[:, :, :3][:, :, ::-1])
            fd = find_dial(img)
        except Exception:
            return
        if fd is None:
            return
        cx, cy, k = fd
        ocx, ocy = dial_center(self.s["bar"])
        if (abs(k - float(self.s.get("ui_scale", 1.0) or 1.0)) > 0.06 or
                abs(cx + mon["left"] - ocx) > 8 or abs(cy + mon["top"] - ocy) > 8):
            self.relocate(sct)

    REGION_KEYS = ("bar", "exit_btn", "prompt_area", "ui_scale")

    def regions_snapshot(self):
        return {k: (list(self.s[k]) if isinstance(self.s.get(k), list) else self.s.get(k)) for k in self.REGION_KEYS}

    def restore_regions(self, snap):
        for k, v in snap.items():
            self.s[k] = list(v) if isinstance(v, list) else v

    def relocate(self, sct, strict=False):
        """Search the whole screen for the reeling dial and re-anchor the dial / prompt regions to it.
        strict=True: only when the needle is really visible on it (used while waiting for a bite)."""
        try:
            mon = sct.monitors[0]
            img = np.ascontiguousarray(np.asarray(sct.grab(mon))[:, :, :3][:, :, ::-1])
            res, note = locate_regions(img, self.s, strict=strict)
        except Exception:
            return False
        if not res:
            self.reloc_note = note
            return False
        self.s["ui_scale"] = res.pop("ui_scale", self.s.get("ui_scale", 1.0))
        for k, (l, t, w, h) in res.items():
            self.s[k] = [int(l + mon["left"]), int(t + mon["top"]), w, h]
        self.relocated += 1
        self.reloc_note = note
        return True

    def debug(self, sct, tag):
        if self.debug_saved >= 10:
            return
        path = save_debug_image(sct, self.s, tag)
        if path:
            self.debug_saved += 1
            self.last_debug = path

    # --- item names / inventory
    def read_name(self, sct, box, scale):
        """Cut the item name out of the screen above the 'Collect' label. Returns a normalised crop or None."""
        x, y, w, h = box
        mon = sct.monitors[0]
        l = max(mon["left"], int(x - 20 * scale))
        t = max(mon["top"], int(y - 40 * scale))
        r = min(mon["left"] + mon["width"], int(x + 580 * scale) + 20)
        b = min(mon["top"] + mon["height"], int(y + h + 6))
        if r - l < 40 or b - t < 12:
            return None
        img = self.grab(sct, (l, t, r - l, b - t), np.uint8)
        return extract_name(img, (x - l, y - t, w, h), scale)

    def identify(self, sct, found):
        """Reads the item name of the prompt at `found`. Returns the item name, or None if it can't be read.
        Unknown names are added to the inventory as 'Unknown N' (needs two matching reads, so a half-faded-in
        frame can't create junk entries)."""
        s = self.s
        if not s.get("read_names", True):              # name reading switched off: just collect, no inventory entry
            return None
        reads = []
        last = found
        # the prompt pops in with a small zoom animation: wait until its size and position stop changing
        prev = None
        for _ in range(6):
            if self.stop.is_set():
                return None
            sc0, box0, scale0 = self.scan_prompt(sct)
            if box0 is None or sc0 < s["match_thresh"]:
                break
            last = (sc0, box0, scale0)
            if prev is not None and abs(box0[0] - prev[0][0]) <= 6 and abs(box0[1] - prev[0][1]) <= 6 \
                    and abs(scale0 - prev[1]) <= 0.04:
                break
            prev = (box0, scale0)
            self.wait(0.07)
        for i in range(5):
            if self.stop.is_set():
                return None
            crop = self.read_name(sct, last[1], last[2])
            if crop is not None:
                name, sc = self.inv.identify(crop, s["name_thresh"])
                if name:
                    if sc < 0.92:
                        self.inv.learn_variant(name, crop)
                    return name
                reads.append(crop)
                if len(reads) >= 2 and name_similarity(reads[-1], reads[-2]) >= 0.85:
                    return self.inv.add_unknown(reads[-1])
            self.wait(0.07)
            sc2, box2, scale2 = self.track(sct, last)
            if box2 is not None and sc2 >= s["track_thresh"]:
                last = (sc2, box2, scale2)
        return None

    def prompt_visible(self, sct, last):
        """Is the prompt still on screen? Returns (seen, new_last)."""
        s = self.s
        score, box, scale = self.track(sct, last)
        seen = box is not None and score >= s["track_thresh"]
        if not seen:
            score, box, scale = self.scan_prompt(sct)
            seen = box is not None and score >= s["match_thresh"]
        return seen, ((score, box, scale) if seen else last)

    def hold_off(self, sct, found, name, manual=False):
        """An item that is set to 'Don't collect' is on screen: do nothing (no casting) until it is gone, or until
        its checkbox is unticked. Returns "gone", "collect" (unticked) or "stop"."""
        s = self.s
        t0 = time.time()
        last_beep = t0
        gone_since = None
        last = found
        self.inv.record(name, "skipped")
        self.inv.save()
        while not self.stop.is_set():
            now = time.time()
            if (self.end and now >= self.end) or self.no_catch_timeout():
                return "stop"
            if not self.inv.is_skip(name):
                return "collect"
            seen, last = self.prompt_visible(sct, last)
            gone_since = None if seen else (gone_since or now)
            if gone_since and now - gone_since >= 1.0:
                return "gone"
            if manual:
                self.state = "DON'T PRESS T - %s" % name
                self.info = ("'%s' is set to Don't collect: don't hold T. Waiting for it to go away.  "
                             "(untick it in the Inventory tab if you want it)  (%ds)" % (name, now - t0))
            else:
                self.state = "PAUSED - %s still on screen" % name
                self.info = ("'%s' is set to Don't collect, so no casting until it is gone.  "
                             "Untick it in the Inventory tab to collect it.  (%ds)" % (name, now - t0))
            if s["skip_alert_s"] > 0 and now - last_beep >= s["skip_alert_s"]:
                last_beep = now
                beep(700, 150)
            time.sleep(0.12)
        return "stop"

    def hold_t(self, sct, found, blind, best=0.0):
        """Press and hold T until the prompt is gone (or a safety limit). Returns True if T was pressed."""
        s = self.s
        if not self.wait_for_focus():
            return False
        if s["error_level"] > 0:
            self.wait(random.uniform(0.08, 0.3))
        self.state = "Collecting (blind T hold)" if blind else "Collecting (holding T)"
        pydirectinput.keyDown("t")
        start = time.time()
        gone_since = None
        last = found
        try:
            while not self.stop.is_set():
                now = time.time()
                elapsed = now - start
                if elapsed >= s["hold_max"] or not self.focus_ok():
                    break
                if blind:
                    self.info = "Prompt not recognised (best %.2f): holding T for %.0fs anyway" % (best, s["blind_hold"])
                    if elapsed >= s["blind_hold"]:
                        break
                else:
                    seen, last = self.prompt_visible(sct, last)
                    if seen:
                        gone_since = None
                    else:
                        gone_since = gone_since or now
                    self.info = "Holding T %.1fs | prompt match %.2f" % (elapsed, self.last_prompt_score)
                    if elapsed >= s["min_hold"] and gone_since and now - gone_since >= s["prompt_gone"]:
                        break
                time.sleep(0.02)
        finally:
            pydirectinput.keyUp("t")
        return True

    def handle_prompt(self, sct, found, first_try=True):
        """A prompt was found: read the name, count it, then collect it - or wait if it's set to Don't collect.
        Returns True if the item was collected."""
        self.state = "Reading item name"
        name = self.identify(sct, found)
        names_off = not self.s.get("read_names", True)
        if name is None:
            if first_try:
                self.inv.unread += 1                       # still a catch, just without a name
            self.last_item = "(item)" if names_off else "(name unreadable)"
            self.info = "Collecting (name reading is off)" if names_off else "Couldn't read the item name - collecting it"
        else:
            self.last_item = name
            if first_try:
                self.inv.record(name, "caught")
        if name is not None and self.inv.is_skip(name):
            res = self.hold_off(sct, found, name)
            if res != "collect":
                return False
        ok = self.hold_t(sct, found, False)
        if ok and name is not None:
            self.inv.record(name, "collected")
        self.inv.save()
        return ok

    def collect_fish(self, sct):
        """Look for the T prompt after the minigame, identify the item and collect it (unless it is set to
        'Don't collect'). Never gets stuck: if the prompt can't be recognised, T is held blindly for a few
        seconds instead. Returns True if T was pressed."""
        s = self.s
        self.state = "Looking for T prompt"
        t0 = time.time()
        found, best = None, 0.0
        while not self.stop.is_set() and time.time() - t0 < s["prompt_timeout"]:
            score, box, scale = self.scan_prompt(sct)
            best = max(best, score)
            self.info = "Looking for the T prompt... best match %.2f (needs %.2f)" % (best, s["match_thresh"])
            if box and score >= s["match_thresh"]:
                found = (score, box, scale)
                break
        if self.stop.is_set():
            return False
        if found is not None:
            return self.handle_prompt(sct, found)
        self.debug(sct, "T_prompt_not_found_best_%.2f" % best)
        self.blind += 1                                   # minigame ended but no item came up = a miss
        if s["blind_hold"] <= 0 or not s.get("blind_t", True):
            self.last_item = "(prompt not recognised)"
            return False
        self.last_item = "(prompt not recognised)"
        return self.hold_t(sct, None, True, best)

    def ensure_clear(self, sct):
        """Before every cast: if an item prompt is still on screen, deal with it first. Items set to Don't collect
        pause the macro until they are gone; others are collected. A prompt whose name can't be read is ignored
        (so a false detection can never freeze the macro). Returns False if the macro was stopped."""
        for _ in range(3):
            if self.stop.is_set():
                return False
            score, box, scale = self.scan_prompt(sct)
            if not box or score < self.s["match_thresh"]:
                return True
            found = (score, box, scale)
            name = self.identify(sct, found)
            if name is None:
                if not self.s.get("read_names", True):  # names off: a leftover prompt is simply collected
                    self.state = "Collecting leftover item"
                    self.hold_t(sct, found, False)
                return True
            if self.inv.is_skip(name):
                if self.hold_off(sct, found, name) == "stop":
                    return False
            else:
                self.last_item = name
                self.state = "Collecting leftover %s" % name
                if self.hold_t(sct, found, False):
                    self.inv.record(name, "collected")
                    self.inv.save()
        return True

    def read_dial(self, sct):
        return analyze_dial(self.grab(sct, self.s["bar"]), self.s)

    def lit_keys(self, sct):
        """Which of A / D the game is asking for right now (key cap lit up beside the dial)."""
        out = []
        try:
            for key, box in key_boxes(self.s["bar"], self.s.get("ui_scale", 1.0)).items():
                if key_lit(self.grab(sct, box, np.uint8)):
                    out.append(key)
        except Exception:
            pass
        return out

    def no_catch_timeout(self):
        """True (and stops the macro) when nothing was caught for 'no_catch_minutes'. A catch = an item reeled up."""
        m = float(self.s.get("no_catch_minutes", 0) or 0)
        if m <= 0 or self.stop.is_set():
            return False
        now = time.time()
        c = self.inv.catches()
        if c != getattr(self, "_nc_count", None):
            self._nc_count, self._nc_since = c, now
        elif now - self._nc_since >= m * 60:
            self.stop_reason = ("No catch in the last %g minute(s), so the macro stopped. (Change or switch this off "
                                "with 'Stop if no catch for' on the Run tab.)" % m)
            self.state = "Stopped - no catch for %g min" % m
            beep(500, 400)
            self.stop.set()
            return True
        return False

    def confirm_minigame(self, sct):
        """A quick double-check before reeling: the dial (green zone + needle) must be seen in 2 of 3 looks."""
        hits = 0
        for i in range(3):
            if dial_visible(self.read_dial(sct)):
                hits += 1
                if hits >= 2:
                    return True
            elif i >= 1 and hits == 0:
                return False
            time.sleep(0.04)
        return False

    def check_bite(self, sct):
        """Looks for the yellow '!' bite icon in the prompt area. Returns its screen position or None."""
        mon = sct.monitors[0]
        l, t, w, h = self.s["prompt_area"]
        r, b = min(l + w, mon["left"] + mon["width"]), min(t + h, mon["top"] + mon["height"])
        l, t = max(l, mon["left"]), max(t, mon["top"])
        if r - l < 60 or b - t < 60:
            return None
        p = find_bite(self.grab(sct, (l, t, r - l, b - t), np.uint8), self.s.get("ui_scale", 1.0))
        return None if p is None else (p[0] + l, p[1] + t)

    def wait_for_bite(self, sct, end):
        """Waits for a bite: clicks when the yellow '!' shows (to hook the fish), then waits for the dial.
        Returns 'seen', 'timeout', 'end' or 'stop'."""
        s = self.s
        self.state = "Waiting for bite"
        t_wait = time.time()
        last_scan = last_bite = 0.0
        bite_seen = None
        clicks = 0
        while not self.stop.is_set() and time.time() - t_wait < s["bar_timeout"]:
            now = time.time()
            if end and now >= end:
                return "end"
            if self.no_catch_timeout():
                return "stop"
            if self.minigame_active(sct) and self.confirm_minigame(sct):
                return "seen"
            # the bite: a yellow '!' with a mouse under it -> click to hook the fish
            if s.get("click_bite", True) and now - last_bite >= (0.2 if s.get("low_power") else 0.08):
                last_bite = now
                pos = self.check_bite(sct)
                if pos is not None:
                    if bite_seen is None:
                        bite_seen = now
                        react = random.uniform(0.12, 0.3) if s["error_level"] > 0 else 0.05
                        self.state = "Bite! hooking"
                        self.wait(react)
                    if clicks < 3 and (clicks == 0 or now - self.last_hook_click > 0.8) and self.focus_ok():
                        pydirectinput.click()
                        self.last_hook_click = time.time()
                        clicks += 1
                        self.info = "Bite - clicked to hook the fish"
                        continue
                elif bite_seen is not None and now - bite_seen > 3.0:
                    bite_seen, clicks = None, 0             # it was something else / the fish got away
            # not at the saved position - look for the dial anywhere on screen
            if time.time() - last_scan > (1.2 if s.get("low_power") else 0.5):
                last_scan = time.time()
                snap = self.regions_snapshot()
                if self.relocate(sct, strict=True):
                    if self.confirm_minigame(sct):
                        return "seen"
                    self.restore_regions(snap)          # it was something else: keep the old regions
                    self.relocated = max(0, self.relocated - 1)
            self.info = "Waiting %ds for a bite (yellow '!')" % (time.time() - t_wait)
            time.sleep(0.02)
        return "stop" if self.stop.is_set() else "timeout"

    def minigame_active(self, sct):
        return dial_visible(self.read_dial(sct))

    # --- history helper: value from ~age seconds ago
    @staticmethod
    def past(hist, now, age):
        ref = None
        for t, v in hist:
            if t <= now - age:
                ref = (t, v)
            else:
                break
        return ref

    def tap_key(self, key):
        try:
            pydirectinput.keyDown(key)
            time.sleep(random.uniform(0.03, 0.06) if self.s["error_level"] > 0 else 0.03)
            pydirectinput.keyUp(key)
        except Exception:
            pass

    def swap_buttons(self, st, t):
        self.s["swap_buttons"] = not self.s.get("swap_buttons")
        self.swap_learned = self.s["swap_buttons"]
        self.warning = ("The mouse buttons work the other way in your game - swapped them "
                        "(Settings: 'Swap buttons' is now %s)" % ("on" if self.swap_learned else "off"))
        self.dir_score = self.dir_total = 0.0
        self.dir_moves = 0
        st["trace"].clear()
        st["win"], st["wrong_since"], st["judge_after"] = None, None, t + 0.6

    def check_direction(self, st, t, needle, held):
        """Finds out if the mouse buttons are swapped in this game. Called once per new frame while reeling.
        held: the way the macro is pulling now (-1 left, +1 right, 0 not pulling). Returns True if it swapped them.
        1) Each time the pull changes, the needle's speed should change the same way. This is summed up over
           the whole run (the fish's own pull mostly cancels out), and a clear 'wrong way' swaps the buttons.
        2) Before there's enough of 1): if a pull is held and the needle keeps moving the other way, swap.
           (A strong fish can do this too, so it's not used once 1) says the buttons are right.)"""
        W, LAG = 0.15, 0.05
        tr = st["trace"]
        tr.append((t, needle, held))
        while tr and tr[0][0] < t - 0.6:
            tr.popleft()

        # 1) speed change vs pull change, in 0.15 s windows (speed measured 0.05 s later than the pull)
        if t - st["win_t"] >= W:
            st["win_t"] = t
            ps = [p for (tt, _, p) in tr if t - W - LAG <= tt < t - LAG]
            ns = [(tt, n) for (tt, n, _) in tr if t - W <= tt <= t]
            win = None
            if len(ps) >= 2 and len(ns) >= 2 and all(abs(n) < 124 for _, n in ns):
                win = (sum(ps) / len(ps), (ns[-1][1] - ns[0][1]) / max(ns[-1][0] - ns[0][0], 1e-3), t)
            prev = st["win"]
            if win and prev and win[2] - prev[2] < 1.6 * W:
                dp, dv = win[0] - prev[0], win[1] - prev[1]
                self.dir_score += dp * dv
                self.dir_total += abs(dp * dv)
                self.dir_moves += abs(dp) > 0.3
            st["win"] = win
            if self.dir_moves >= 6 and self.dir_score < -400 and self.dir_score < -0.5 * self.dir_total:
                self.swap_buttons(st, t)
                return True

        # 2) a held pull that moves the needle the wrong way
        if self.dir_score > 300 or t < st["judge_after"] or st["flips"] >= 2:
            st["wrong_since"] = None
            return False
        recent = [x for x in tr if x[0] >= t - 0.3]
        steady = held != 0 and t - recent[0][0] >= 0.25 and all(x[2] == held for x in recent)
        if steady and (needle - recent[0][1]) * held < -12:
            st["wrong_since"] = st["wrong_since"] or t
            if t - st["wrong_since"] >= 0.15:
                st["flips"] += 1
                self.swap_buttons(st, t)
                return True
        else:
            st["wrong_since"] = None
        return False

    def minigame(self, sct):
        """Plays the reeling dial: keep the needle in the green arc (left-click pulls it left, right-click right)
        and tap A / D when the game shows that key."""
        s = self.s
        err = float(s["error_level"])
        hist = deque()
        start = time.time()
        offset, offset_until = 0.0, 0.0
        lapse_until = 0.0
        gone_since = None
        period_start, cur_period = start, s["pulse_period"]
        mg_log = []                    # one row per new frame, saved as a CSV in assets/debug
        self.real_pct = None
        self.est_pct = None
        self.last_progress = None
        self.warning = ""
        lp = bool(s.get("low_power"))
        loop_period = 1.0 / (35 if lp else 60)
        key_every = 0.1 if lp else 0.05
        key_t = 0.0
        key_seen = {}                  # key -> time it lit up
        key_tapped = {"a": 0.0, "d": 0.0}
        prev_img, d = None, None
        frame_t, frame_gap = start, 1 / 60.0
        self.game_fps = None
        seen_frames = 0
        last_reloc = 0.0
        duty, direction = 0.0, 0
        dirst = {"trace": deque(), "win": None, "win_t": start, "wrong_since": None, "flips": 0,
                 "judge_after": start + 0.3}

        self.check_scale(sct)
        self.false_start = False
        while not self.stop.is_set():
            now = time.time()
            if now - start > s["minigame_timeout"]:
                break
            if not self.focus_ok():
                self.pull(0)
                self.state = "PAUSED - click on the game window"
                self.info = "Window in front is '%s'" % self.fg_title
                time.sleep(0.1)
                continue
            self.state = "Reeling"
            next_edge = None

            img = self.grab(sct, s["bar"])
            fresh = prev_img is None or img.shape != prev_img.shape or not np.array_equal(img, prev_img)
            if fresh:
                if prev_img is not None:
                    frame_gap = 0.85 * frame_gap + 0.15 * min(now - frame_t, 0.5)
                    self.game_fps = 1.0 / max(frame_gap, 1e-3)
                frame_t, prev_img = now, img
                d = analyze_dial(img, s)
            if d is None or not dial_visible(d):
                # dial gone: the minigame is over (caught, or the line snapped) - or not shown yet
                self.pull(0)
                gone_since = gone_since or now
                if seen_frames == 0:
                    if now - start > 3.0:
                        self.false_start = True         # whatever we saw was not the minigame
                        break
                    if now - gone_since > 1.0 and now - last_reloc > 1.5:
                        last_reloc = now
                        self.relocate(sct)
                elif now - gone_since > s["bar_gone"]:
                    break
                self.info = "Dial not visible" if seen_frames else "Waiting for the dial"
                time.sleep(0.02)
                continue
            gone_since = None
            if fresh:
                seen_frames += 1

            needle = d["needle"]
            lo, hi = d["zone"]
            prog = d["progress"] or 0.0
            self.last_progress = prog
            self.real_pct = int(round(prog * 100))
            self.est_pct = self.real_pct
            zc = (lo + hi) / 2.0
            half = max((hi - lo) / 2.0, 4.0)
            e = wrap180(needle - zc)                    # + = needle is clockwise (right) of the zone centre

            if fresh:
                hist.append((frame_t, e))
            while hist and hist[0][0] < now - 0.6:
                hist.popleft()

            # --- button direction check (are the mouse buttons swapped in this game?)
            if fresh:
                held = direction if (self.mouse_down or self.right_down) else 0
                if self.check_direction(dirst, frame_t, needle, held):
                    self.pull(0)

            # --- A / D key prompts beside the dial: tap the lit key (several times while it stays lit)
            if s.get("tap_keys", True) and now - key_t >= key_every:
                key_t = now
                lit = self.lit_keys(sct)
                for k in ("a", "d"):
                    if k not in lit:
                        key_seen.pop(k, None)
                        continue
                    first = key_seen.setdefault(k, now)
                    react = random.uniform(0.08, 0.18) if err > 0 else 0.0
                    if now - first >= react and now - key_tapped[k] >= max(0.1, s["tap_interval"] * 2):
                        self.tap_key(k)
                        key_tapped[k] = time.time()
                        self.key_taps += 1

            if prog >= 0.999:                           # all dots full: caught - let go and wait for the dial to close
                self.pull(0)
                self.info = "Caught! waiting for the dial to close"
                time.sleep(0.03)
                continue

            # --- needle control
            react = max(0.0, random.gauss(0.03 + 0.01 * err, 0.012)) if err > 0 else 0.0
            old = self.past(hist, now, react)
            y = old[1] if old else e
            ph = self.past(hist, frame_t, 0.08)
            v = (e - ph[1]) / (frame_t - ph[0]) if ph and frame_t > ph[0] else 0.0       # deg/s, + = clockwise
            lead = s["lead"] + (now - frame_t) + 0.5 * max(0.0, frame_gap - 1 / 60.0)
            danger = abs(e) > 0.75 * half
            if err > 0 and now >= offset_until and not danger:          # aim point wanders inside the zone
                offset = max(-0.4 * half, min(0.4 * half, random.gauss(0, half * 0.05 * err)))
                offset_until = now + random.uniform(0.4, 1.2)
            if danger:
                offset = 0.0
                lapse_until = 0.0
            if err > 0 and now >= lapse_until and not danger and random.random() < (0.03 * err) * loop_period:
                lapse_until = now + random.uniform(0.08, 0.15 + 0.03 * err)
            predicted = y + v * lead - offset
            u = s["hover"] + s["kp"] * (1.5 if danger else 1.0) * predicted   # + = pull left, - = pull right

            if now < lapse_until:
                want_dir, duty = 0, 0.0
            elif s["mode"] == "pulse":
                duty = min(1.0, abs(u))
                want_dir = -1 if u > 0 else 1
                if now - period_start >= cur_period:
                    period_start = now
                    cur_period = s["pulse_period"] * (random.uniform(0.85, 1.2) if err > 0 else 1.0)
                on_time = duty * cur_period
                off_time = cur_period - on_time
                if on_time < 0.015:
                    want_dir = 0
                elif off_time >= 0.015 and (now - period_start) >= on_time:
                    want_dir = 0
                next_edge = period_start + (on_time if want_dir != 0 and off_time >= 0.015 else cur_period)
            else:                                       # hold (and tap): press while outside the deadband
                db = s["deadband"]
                if predicted > db:
                    want_dir = -1
                elif predicted < -db:
                    want_dir = 1
                else:
                    want_dir = -1 if s["hover"] >= 0.5 else 0
                duty = 1.0 if want_dir else 0.0
            direction = want_dir
            self.pull(direction)

            if fresh:
                mg_log.append((round(now - start, 3), round(needle, 1), lo, hi, round(prog, 3),
                               int(self.mouse_down), int(self.right_down), round(duty, 2)))
            fps_txt = ""
            if self.game_fps is not None and self.game_fps < 25:
                fps_txt = " | game lagging (~%d fps)" % self.game_fps
            side = "in zone" if lo <= needle <= hi else ("RIGHT of zone" if e > 0 else "LEFT of zone")
            self.info = "progress %d%% | needle %+.0f° %s | %s%s" % (
                self.real_pct, e, side,
                "left-click" if self.mouse_down else ("right-click" if self.right_down else "no click"), fps_txt)
            wait = loop_period - (time.time() - now)
            if next_edge is not None:
                wait = min(wait, next_edge - time.time())
            time.sleep(max(0.002, wait) + (random.uniform(0.0, 0.003) if err > 0 else 0.0))

        self.pull(0)
        self.est_pct = None
        self.save_minigame_log(mg_log)

    def save_minigame_log(self, rows):
        """Writes assets/debug/minigame_*.csv: time, needle angle, zone from/to (deg), progress, left, right, duty."""
        if len(rows) < 5:
            return
        try:
            os.makedirs(DEBUG_DIR, exist_ok=True)
            path = os.path.join(DEBUG_DIR, "minigame_" + time.strftime("%Y%m%d_%H%M%S") + ".csv")
            with open(path, "w") as f:
                f.write("t,needle_deg,zone_from,zone_to,progress,left_down,right_down,duty\n")
                for r in rows:
                    f.write(",".join("" if v is None else str(v) for v in r) + "\n")
            old = sorted(x for x in os.listdir(DEBUG_DIR) if x.startswith("minigame_"))[:-8]
            for x in old:                                # keep only the last 8 logs
                os.remove(os.path.join(DEBUG_DIR, x))
        except Exception:
            pass

    def after_minigame_manual(self, sct):
        """Reel-only mode: the minigame is over. Count the result, read the item name and watch what the player does."""
        s = self.s
        lp = self.real_pct
        low = lp is not None and lp < s["fail_pct"]
        t0 = time.time()
        found = None
        while not self.stop.is_set() and time.time() - t0 < (0.4 if low else s["prompt_timeout"]):
            self.state = "Checking the result"
            sc, box, scale = self.scan_prompt(sct)
            if box and sc >= s["match_thresh"]:
                found = (sc, box, scale)
                break
        if self.stop.is_set():
            return
        if found is None:
            if low:
                self.fails += 1
                self.last_item = "(minigame failed)"
                self.state, self.info = "Minigame failed", "The line snapped at %d%% progress - the fish got away" % lp
            else:
                self.blind += 1                                  # finished without an item = a miss
                self.last_item = "(no item - miss)"
            return
        name = self.identify(sct, found)
        if name is None:
            self.inv.unread += 1
            self.last_item = "(item)" if not s.get("read_names", True) else "(name unreadable)"
        else:
            self.last_item = name
            self.inv.record(name, "caught")
        if name is not None and self.inv.is_skip(name):
            if self.hold_off(sct, found, name, manual=True) != "collect":
                self.inv.save()
                return
        # wait for the player to collect it (the prompt disappears), then count it
        self.state = "Waiting for you to collect %s" % (name or "the item")
        last, gone_since, t1 = found, None, time.time()
        while not self.stop.is_set() and time.time() - t1 < 25:
            now = time.time()
            seen, last = self.prompt_visible(sct, last)
            gone_since = None if seen else (gone_since or now)
            if gone_since and now - gone_since >= s["prompt_gone"]:
                if name is not None:
                    self.inv.record(name, "collected")
                break
            self.info = "Hold T to collect %s" % (name or "it")
            time.sleep(0.1)
        self.inv.save()

    def reel_only_loop(self, sct, end):
        """I cast and hold T myself; the macro only plays the reeling minigame - as soon as it is detected, or when
        I press F10 (setting 'Start reeling')."""
        s = self.s
        by_key = s.get("reel_trigger") == "hotkey"
        last_scan = 0.0
        self.reel_now.clear()
        while not self.stop.is_set():
            if end and time.time() >= end:
                break
            if self.no_catch_timeout():
                break
            if by_key:
                self.state = "Reel-only: press F10 to start reeling"
                self.info = "Cast and hold T yourself. When the minigame is on screen, press F10 and I'll play it."
                if not self.reel_now.is_set():
                    time.sleep(0.05)
                    continue
                t_wait, ok = time.time(), False
                while not self.stop.is_set() and time.time() - t_wait < 10:
                    self.state = "Waiting for the minigame"
                    if ((self.minigame_active(sct) and self.confirm_minigame(sct)) or
                            (time.time() - last_scan > 0.4 and self.relocate(sct, strict=True) and self.confirm_minigame(sct))):
                        ok = True
                        break
                    last_scan = time.time()
                    time.sleep(0.03)
                self.reel_now.clear()
                if not ok:
                    self.info = "F10 pressed but no minigame was found on screen"
                    continue
            else:
                self.state = "Reel-only: waiting for a bite"
                self.info = "Cast and hold T yourself. I'll play the minigame as soon as it appears."
                if not self.minigame_active(sct):
                    if time.time() - last_scan > (1.5 if self.s.get("low_power") else 0.5):
                        last_scan = time.time()
                        if self.relocate(sct, strict=True):
                            pass
                        else:
                            time.sleep(0.03)
                            continue
                    else:
                        time.sleep(0.03)
                        continue
            if not self.wait_for_focus():
                break
            if not self.inv.use_one_bait():              # one bait per bite (casts are made by hand here)
                self.state = "Out of bait"
                self.stop_reason = "You ran out of bait. Enter a new amount in the Inventory tab, then press F6."
                beep(500, 400)
                break
            if not self.confirm_minigame(sct):           # something else is in the saved regions
                self.inv.bait_refund()
                time.sleep(0.1)
                continue
            self.state = "Reeling"
            self.minigame(sct)
            if self.stop.is_set():
                break
            if self.false_start:
                self.inv.bait_refund()
                continue
            self.after_minigame_manual(sct)

    def run(self):
        s = self.s
        try:
            # countdown so you have time to switch to the game window
            for i in range(int(s["start_delay"]), 0, -1):
                self.state = "Starting in %d" % i
                self.info = "Switch to the game window and put the mouse over it.  F6 = cancel"
                beep(880 if i > 3 else 1200, 100)
                if not self.wait(0.9):
                    return
            beep(1600, 250)
            self.t0 = time.time()
            self._nc_count, self._nc_since = self.inv.catches(), self.t0     # the no-catch clock starts now
            end = self.t0 + s["run_minutes"] * 60 if s["run_minutes"] > 0 else None
            self.end = end
            with mss.mss() as sct:
                if s.get("reel_only"):
                    self.reel_only_loop(sct, end)
                    return
                while not self.stop.is_set():
                    if end and time.time() >= end:
                        break
                    if self.no_catch_timeout():
                        break
                    if not self.wait_for_focus():
                        break
                    if not self.ensure_clear(sct):       # an item is still on screen: collect it / wait for it
                        break
                    if end and time.time() >= end:
                        break
                    if not self.wait_for_focus():
                        break
                    if not self.inv.use_one_bait():
                        self.state = "Out of bait"
                        self.info = "Bait ran out - stopped. Enter a new amount in the Inventory tab, then press F6."
                        self.stop_reason = "You ran out of bait. Enter a new amount in the Inventory tab, then press F6."
                        beep(500, 400)
                        break
                    self.state = "Casting"
                    self.info = ""
                    pydirectinput.click()
                    if not self.wait(self.jitter(s["cast_wait"])):
                        break

                    # the minigame pops up by itself when a fish bites
                    res = "timeout"
                    self.false_start = False
                    for _attempt in range(4):           # a false start goes back to waiting (the line is still out)
                        snap = self.regions_snapshot()
                        res = self.wait_for_bite(sct, end)
                        if res != "seen":
                            break
                        self.state = "Reeling"
                        self.minigame(sct)
                        if not self.false_start or self.stop.is_set():
                            break
                        self.restore_regions(snap)
                        self.info = "That wasn't the minigame - still waiting for a bite"
                    if self.stop.is_set():
                        break
                    if res != "seen" or self.false_start:
                        if res == "timeout" or self.false_start:
                            self.inv.nobite += 1
                            self.debug(sct, "no_minigame_detected")
                        continue

                    lp = self.real_pct                 # progress dots (%) when the dial closed
                    low = lp is not None and lp < s["fail_pct"]
                    if low:                            # dots not full: the line snapped, unless an item prompt shows up anyway
                        self.state = "Checking the result"
                        self.wait(0.4)
                        sc_, box_, _ = self.scan_prompt(sct)
                        low = not (box_ and sc_ >= s["match_thresh"])
                    if low:
                        self.fails += 1                # the line snapped: the fish got away, nothing to collect
                        self.last_item = "(line snapped)"
                        self.state = "Minigame failed"
                        self.info = "The line snapped at %d%% progress - the fish got away" % lp
                        self.wait(self.jitter(s["post_wait"]))
                        continue
                    self.collect_fish(sct)
                    if self.stop.is_set():
                        break

                    self.state = "Idle"
                    self.info = ""
                    extra = random.uniform(1, 4) if (s["error_level"] > 0 and random.random() < 0.04) else 0
                    self.wait(self.jitter(s["post_wait"]) + extra)
        except Exception:
            self.error = traceback.format_exc()
        finally:
            self.release_all()
            self.state = "Stopped"
