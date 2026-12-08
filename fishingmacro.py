"""
Project Slayers 2: Fishing Macro (GUI) - tuned from gameplay video (1920x1020 capture).
Windows only.   pip install mss numpy keyboard pydirectinput pillow
Hotkeys: F6 = start/stop, F7 = quit, F8 = save a debug screenshot, F9 = show/hide the regions view,
         F10 = reel now (reel-only mode)
Any screen size: Auto-locate finds the reeling dial and scales every region (setting "ui_scale").

Measured from the video (Dec 2026 fishing update):
  * Bite: a yellow round "!" (with a small mouse icon) pops up above the player -> left-click to hook the fish.
  * Reeling: a round dial. A green arc of ticks at the top is the safe zone; a white needle moves along the ring.
    Hold left-click to pull the needle left (counter-clockwise), right-click to pull it right (clockwise).
    The fish mostly drags the needle to the right; at the right end of the ring the line snaps.
  * Progress: 24 yellow dots on an inner ring fill clockwise while the needle stays in the green. All dots = caught.
  * Key prompts: an A or D key cap lights up beside the dial -> tap that key right away.
  * After a catch a "T  Player's Fish, 2.07 kg / Claim" prompt appears at the end of the fishing rod. Its position
    and size change with the camera, so the macro searches a big area for the word "Claim" at several sizes, holds
    T, and releases it once the prompt is gone. If the prompt can't be recognised it holds T blindly for a few
    seconds (setting "Blind T hold") instead of getting stuck. The weight is cut off before the name is matched.
"""
import base64
import ctypes
import io
import json
import os
import queue
import random
import sys
import threading
import time
import traceback
import tkinter as tk
from collections import deque
from tkinter import ttk, messagebox, simpledialog

if sys.platform != "win32" and not os.environ.get("FISHING_MACRO_TEST"):
    # keyboard hotkeys, pydirectinput clicks and the window-title check are Windows APIs (see README: Platform support)
    _msg = ("Project Slayers 2: Fishing Macro runs on Windows only for now.\n\n"
            "It uses Windows input and window functions. See the README section 'Platform support'.")
    try:
        _r = tk.Tk()
        _r.withdraw()
        messagebox.showerror("Windows only", _msg)
    except Exception:
        print(_msg)
    sys.exit(1)

try:
    import keyboard            # fallback only; on Windows the hotkeys are read with GetAsyncKeyState (see HotkeyPoller)
except Exception:
    keyboard = None
import mss
import numpy as np
import pydirectinput
from PIL import Image, ImageDraw

try:
    import winsound
except ImportError:
    winsound = None

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

pydirectinput.PAUSE = 0

APP_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))


def find_assets_dir():
    """The 'assets' folder next to the program (or one level up, when the exe runs from a 'dist' folder)."""
    for d in (APP_DIR, os.path.dirname(APP_DIR)):
        if os.path.isdir(os.path.join(d, "assets")):
            return os.path.join(d, "assets")
    path = os.path.join(APP_DIR, "assets")
    try:
        os.makedirs(path, exist_ok=True)
    except Exception:
        pass
    return path


ASSETS_DIR = find_assets_dir()
CONFIG_PATH = os.path.join(ASSETS_DIR, "settings.json")                 # your settings
INVENTORY_PATH = os.path.join(ASSETS_DIR, "item_names.json")            # item list, Don't-collect ticks, name pictures
PRICES_PATH = os.path.join(ASSETS_DIR, "fishing_prices.json")           # catch prices + bait cost (you edit this)
TEMPLATE_PATH = os.path.join(ASSETS_DIR, "claim_template.png")          # optional own 'Claim' picture


def migrate_old_files():
    """Moves files from older versions (next to the program) into the assets folder."""
    for old, new in (("fishing_config_v2.json", CONFIG_PATH), ("fishing_inventory.json", INVENTORY_PATH),
                     ("fishing_prices.json", PRICES_PATH)):
        src = os.path.join(APP_DIR, old)
        if os.path.exists(src) and not os.path.exists(new):
            try:
                os.replace(src, new)
            except Exception:
                pass


migrate_old_files()
DEFAULT_PRICES = {"catch": {"Sea Horse": 33, "Zebra Fish": 66, "OuwFish": 33, "OuwFwesh": 33, "Coral": 33,
                            "Golden Fish": 66, "Clown Fish": 66, "Silk Thread": 0, "Scrap Metal": 0},
                  "bait": {"Bait": 0}}


def _num(v):
    v = float(v)
    return int(v) if v == int(v) else v


def write_price(section, name, value):
    """Adds/updates one entry of fishing_prices.json (section = "catch" or "bait"). The rest of the file, including
    anything you edited by hand, is kept. Returns the name as written (an existing spelling is reused)."""
    data = None
    try:
        with open(PRICES_PATH) as f:
            data = json.load(f)
    except Exception:
        pass
    if not isinstance(data, dict):
        data = json.loads(json.dumps(DEFAULT_PRICES))
    if not isinstance(data.get(section), dict):
        data[section] = {}
    for k in list(data[section]):
        if k.lower() == name.lower():
            name = k
    data[section][name] = _num(value)
    tmp = PRICES_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, PRICES_PATH)
    return name


def load_prices():
    """fishing_prices.json (next to the program) = {"catch": {item: price}, "bait": {name: cost per bait}}.
    It is created with your price list if it doesn't exist."""
    data = None
    try:
        data = json.load(open(PRICES_PATH))
    except Exception:
        try:
            with open(PRICES_PATH, "w") as f:
                json.dump(DEFAULT_PRICES, f, indent=2)
        except Exception:
            pass
    out = {"catch": dict(DEFAULT_PRICES["catch"]), "bait": dict(DEFAULT_PRICES["bait"])}
    if isinstance(data, dict):
        for sec in ("catch", "bait"):
            if isinstance(data.get(sec), dict):
                out[sec] = {str(k): float(v) for k, v in data[sec].items() if isinstance(v, (int, float))}
    return out
DEBUG_DIR = os.path.join(ASSETS_DIR, "debug")

# Built-in template: the word "Claim" (small grey line under the item name on the T prompt) as a "whiteness" image
# (min of R, G, B), cut from a recording. (Before the Dec 2026 update this word was "Collect".)
# Matching is done at several sizes, so it works whatever the camera distance / scene. Optional: use the
# "Capture 'Claim' text" button to replace it with a crop from your own screen.
COLLECT_TEMPLATE_B64 = "iVBORw0KGgoAAAANSUhEUgAAAC8AAAASCAAAAADuqNgDAAAC0klEQVR42i3BXW8UVRgA4Pd9z5kzM/sx3W1lS0FbahGwSTUmJhIiiY1o4oUmhgsv/AvEv+O1V/wAlRA0gQuMxgTFtkmFIhAqa7bsdmd3ZnfOnI/3cIHPg+e0DlUdR4y4OJLBzWNrCZtFiwuMnWsEWaR1VCswkKJF0dWstMaSbd1x2+de5JYEBBLzcGlzWCW1hQCUAEeBkTxLDVFFq6fX5eDf5+GD7A9kxNQxcvPL5f7EZTNJ3nvvIoVQh1j6ZFZsfXKq50v9bR8FJ1TXJgmcmd8WRunUsVZErJwBksBSUl1vfL716Ga9fCE20w7WxJDJwrZHv0eDduwjLRVPkw6UFqUzkibJ5a2nPxz12yd3gLsxdt/sLtX9++XSlezHfvShGmZpfpBuqv5+TmSk5IU1e//JcVX+h62Glife/6jXNLm751bfuPu4dSnLeyfHe+3lxUfVbhBS5pFcdbvPAQAwIkRXPv5penH74z9TS1aK9to/N3rXetdvnf/qwV5sQabeZccOAIRfauQ9dDsHWmyMLiQuVhhgMt7ZOz2Y3evLuq0MS2k0RzJLIKaJJ7lg7OLZT5deaxnyrB06RQNb62pc5S6LLaGcGjHore9zw3TMlMYIX2/NbtIXHZFIL1sglV9MGRtOBDYoDSWt1g69+1Y8zdeaRSJU/M7Rdz8/sKTngbw22tpy5rzRnrwDZJkYfWdt4+qNaOWz298Xp143KyOzebaXBh2arFMVZc+6TeK5SpNGZVEabc2ty91rtjh+Wjx77+Iv17e/Gfcr3eRZKZLmfBgrVRaq4YZFZGolvZTqzuGZleZ4/wn9Ktj/xTw53F8v5d/lkRYPD0c83y0qNdx9OLMe8e0DoWqOGt55AAECEAAAOAAEAAAIAQCBCTkEAHHlxIupxFBSgtoEVbtXwv/BBwceAgVECIDCrp73ee3brnRJyjOFrxAiEhJIJCQitBCYOfiX0u+gZF9//QgAAAAASUVORK5CYII="


DEFAULTS = {
    # regions are [left, top, width, height] in screen pixels (from a 1920x1020 capture;
    # use the Select buttons to match your own screen)
    "settings_version": 2,      # 2 = the round dial minigame (Dec 2026 update)
    "bar": [1330, 379, 344, 344],          # the reeling DIAL: a square centred on it (name kept for old settings)
    "exit_btn": [1658, 752, 30, 30],       # (no longer used: the old red Exit button is gone)
    "prompt_area": [250, 80, 1450, 800],   # big search box: the T prompt / bite '!' follow the fishing rod
    "ui_scale": 1.0,            # size of the game's UI compared with my 1920x1020 recording (set by Auto-locate)
    "zone_gb": 90,              # green zone ticks: green minus blue must exceed this
    "hook_min": 215,            # needle pixels: every channel brighter than this
    "mode": "pulse",            # pulse = rapid clicks whose length scales with error (recommended)
    "pulse_period": 0.08,       # seconds per click cycle in pulse mode
    "kp": 0.04,                 # pulse: extra click duty per degree the needle is off the zone centre
    "hover": 0.15,              # pulse: left-click duty that holds the needle still (the fish pulls right)
    "lead": 0.12,               # seconds of look-ahead for the needle
    "deadband": 3,              # degrees
    "use_m2": True,             # use right-click to pull the needle right (False = left-click only)
    "swap_buttons": False,      # True if in your game left-click pulls RIGHT (swaps the two buttons)
    "tap_keys": True,           # tap A / D when the game shows that key beside the dial
    "click_bite": True,         # click when the yellow '!' bite icon appears
    "tap_interval": 0.06,
    "cast_wait": 0.6,           # short pause after the cast click before watching for a bite
    "bar_timeout": 90.0,         # no bite after this long -> recast
    "bar_gone": 0.6,
    "prompt_timeout": 5.0,      # how long to look for the "T - Collect" prompt after the minigame
    "min_hold": 2.0,            # always hold T at least this long once it is pressed
    "hold_max": 8.0,            # safety cap on a single T hold
    "prompt_gone": 0.5,         # prompt must be gone this long before releasing T
    "blind_hold": 3.0,          # prompt never recognised -> hold T this long anyway (0 = don't)
    "match_thresh": 0.62,       # "Collect" text match score (0..1) that counts as FOUND (typical: 0.75-0.95)
    "track_thresh": 0.50,       # score that counts as still visible while holding T
    "post_wait": 1.0,
    "name_thresh": 0.82,        # item-name match score (0..1) needed to recognise a known item
    "reel_only": False,         # True = I cast and hold T myself; the macro only plays the reeling minigame
    "reel_trigger": "auto",     # reel-only: "auto" = when the minigame is detected, "hotkey" = when I press F10
    "pinned": False,            # keep the program window on top of other windows (pin button)
    "skip_new": False,          # True = newly discovered items start with "Don't collect" ticked
    "skip_alert_s": 20,         # beep every N seconds while paused on an item you don't collect (0 = silent)
    "start_delay": 10,          # countdown (s) after pressing Start so you can switch to the game
    "blind_t": True,            # prompt not recognised after the minigame -> hold T anyway (False = never hold T blindly)
    "read_names": True,         # read the item name on the prompt and count it in the inventory (False = just collect)
    "low_power": False,         # laggy laptop: fewer screen checks per second (click timing stays precise)
    "require_focus": True,      # only click/press keys while the game window is in front
    "focus_title": "Roblox",    # text the game window title must contain
    "calibrated": False,        # set by Auto-locate or by selecting the regions yourself
    "minigame_timeout": 120.0,
    "run_minutes": 0,
    "no_catch_minutes": 20,     # stop when nothing was caught for this long (0 = never)
    "error_level": 4,
    "safe_floor": 30,           # never let the ESTIMATED percentage drop below this (%)
    "max_miss_run": 0.7,        # never stay outside the zone longer than this (s)
    "fail_pct": 95,             # dial closed with the progress dots below this % and no item = FAIL (line snapped)
    "start_pct": 0,             # (old bar minigame, unused)
    "fill_rate": 10.0,          # (old bar minigame, unused)
    "drain_rate": 14.0,         # (old bar minigame, unused)
}
# settings that belonged to the old bar minigame: reset to the new defaults when an older settings.json is loaded
V2_RESET = ("bar", "exit_btn", "ui_scale", "zone_gb", "hook_min", "pulse_period", "kp", "hover", "lead", "deadband",
            "fail_pct", "start_pct", "safe_floor", "max_miss_run", "calibrated", "sel_bar", "sel_exit_btn")


def migrate_settings(cfg):
    """Older settings.json (vertical bar minigame) -> reset the reeling/detection values to the dial defaults."""
    if int(cfg.get("settings_version", 1) or 1) < 2:
        for k in V2_RESET:
            if k in DEFAULTS:
                cfg[k] = json.loads(json.dumps(DEFAULTS[k]))
            else:
                cfg.pop(k, None)
        cfg["settings_version"] = 2
    return cfg


# ============================ VISION ==================================
def runs_of(idx):
    if idx.size == 0:
        return []
    return [r for r in np.split(idx, np.where(np.diff(idx) > 2)[0] + 1) if r.size]


# ---- the reeling dial (measured from a 1920x1020 recording, UI scale 1) ----
# A round dial with a ring of ticks. A GREEN arc of ticks near the top is the safe zone; a white NEEDLE moves along
# the ring (the fish pulls it). Holding left-click pulls the needle counter-clockwise (left), right-click clockwise
# (right). Yellow dots on an inner ring fill up clockwise while the needle stays in the green: all dots = caught.
# Needle at the end of the ring = "The line snapped". Sometimes an A or D key cap lights up beside the dial: tap it.
REF_DIAL = (1502, 551)       # dial centre in the reference recording
REF_R = 147.0                # radius of the ring of ticks (middle of the ticks)
DIAL_HALF = 172              # the "bar" setting = a square of 2*DIAL_HALF around the dial centre
KEY_DX, KEY_DY = 256, -2     # A key cap left of the centre, D key cap right of it
_GEOM = {}


def dial_region(cx, cy, k=1.0):
    half = DIAL_HALF * float(k or 1.0)
    return [int(round(cx - half)), int(round(cy - half)), int(round(2 * half)), int(round(2 * half))]


def dial_center(region):
    l, t, w, h = region
    return l + w / 2.0, t + h / 2.0


def _geom(h, w):
    """Angle (deg, 0 = top, + = clockwise) and radius of every pixel around the centre of an h x w image."""
    key = (h, w)
    if key not in _GEOM:
        yy, xx = np.mgrid[0:h, 0:w]
        dx, dy = xx - (w - 1) / 2.0, yy - (h - 1) / 2.0
        if len(_GEOM) > 8:
            _GEOM.clear()
        _GEOM[key] = (np.degrees(np.arctan2(dx, -dy)), np.hypot(dx, dy))
    return _GEOM[key]


def wrap180(a):
    return (a + 180.0) % 360.0 - 180.0


def _arc_runs(angles, gap):
    """Groups of angles (deg) where neighbours are at most `gap` apart (handles the wrap at +-180)."""
    if angles.size == 0:
        return []
    a = np.sort(np.unique(np.round(angles).astype(int)))
    cuts = np.where(np.diff(a) > gap)[0] + 1
    runs = [(int(r[0]), int(r[-1])) for r in np.split(a, cuts)]
    if len(runs) > 1 and runs[0][0] - (runs[-1][1] - 360) <= gap:      # joined across +-180
        runs[0] = (runs[-1][0] - 360, runs[0][1])
        runs.pop()
    return runs


def analyze_dial(img, s):
    """img: HxWx3 int16 RGB of the dial region (square centred on the dial).
    Returns dict(needle=deg or None, zone=(lo, hi) deg or None, progress=0..1 or None, red=bool)."""
    h, w = img.shape[:2]
    k = float(s.get("ui_scale", 1.0) or 1.0)
    R = REF_R * k
    ang, rad = _geom(h, w)
    r, g, b = img[..., 0], img[..., 1], img[..., 2]
    ring = (rad > 0.85 * R) & (rad < 1.16 * R)
    mn = np.minimum(np.minimum(r, g), b)
    out = {"needle": None, "zone": None, "progress": None, "red": False}

    # needle: the white capsule on the ring
    wm = ring & (mn > s.get("hook_min", 215))
    n = int(wm.sum())
    if 20 * k * k <= n <= 1100 * k * k:
        a = np.radians(ang[wm])
        c, si = float(np.cos(a).mean()), float(np.sin(a).mean())
        if np.hypot(c, si) > 0.85:                              # one compact blob, not scattered bright pixels
            out["needle"] = float(np.degrees(np.arctan2(si, c)))

    # green zone: bright lime ticks (r > 50 rejects the dark-green lily pads)
    gm = ring & (g > 150) & (g - r > 50) & (g - b > s.get("zone_gb", 90)) & (r > 50)
    if gm.sum() > 30 * k * k:
        runs = [q for q in _arc_runs(ang[gm], 9) if q[1] - q[0] >= 12]
        if runs:
            best = max(runs, key=lambda q: q[1] - q[0])
            out["zone"] = (float(best[0]), float(best[1]))
    out["red"] = bool((ring & (r > 190) & (g < 120) & (r - g > 90)).sum() > 40 * k * k)

    # progress: yellow dots on the inner ring, 24 dots
    im = (rad > 0.50 * R) & (rad < 0.66 * R)
    ym = im & (r > 200) & (g > 150) & (b < 120) & (r - b > 110)
    if ym.any():
        sec = np.floor(((ang[ym] + 360.0 + 7.5) % 360.0) / 15.0).astype(int)
        cnt = np.bincount(sec, minlength=24)
        out["progress"] = float((cnt >= 3).sum()) / 24.0
    else:
        out["progress"] = 0.0
    return out


def dial_visible(d):
    return d["zone"] is not None and d["needle"] is not None


def key_boxes(region, k=1.0):
    """Screen boxes of the A and D key caps beside the dial."""
    cx, cy = dial_center(region)
    k = float(k or 1.0)
    half = 15 * k
    return {key: (int(round(cx + sgn * KEY_DX * k - half)), int(round(cy + KEY_DY * k - half)),
                  int(round(2 * half)), int(round(2 * half))) for key, sgn in (("a", -1), ("d", 1))}


def key_lit(img):
    """img: RGB of a key-cap box. A lit (white, filled) key cap = the game wants that key tapped now."""
    return float((img.min(2) > 215).mean()) > 0.35


def find_bite(img, k=1.0):
    """The bite signal: a yellow round '!' icon (with a little mouse under it) above the player = click now.
    img: HxWx3 RGB. Returns (x, y) of its centre or None."""
    k = float(k or 1.0)
    a = img.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    yel = (r > 215) & (g > 160) & (g < 240) & (b < 125) & (r - b > 110)
    B = 4
    H, W = yel.shape
    h2, w2 = H // B, W // B
    if h2 < 3 or w2 < 3:
        return None
    blocks = yel[:h2 * B, :w2 * B].reshape(h2, B, w2, B).mean(axis=(1, 3)) >= 0.5
    seen = np.zeros_like(blocks)
    for sy, sx in zip(*np.nonzero(blocks)):
        if seen[sy, sx]:
            continue
        q = deque([(sy, sx)])
        seen[sy, sx] = True
        cells = []
        while q:
            y, x = q.popleft()
            cells.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h2 and 0 <= nx < w2 and blocks[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
        ys = [c[0] for c in cells]
        xs = [c[1] for c in cells]
        bw, bh = (max(xs) - min(xs) + 1) * B, (max(ys) - min(ys) + 1) * B
        if not (24 * k <= bw <= 72 * k and 24 * k <= bh <= 72 * k and 0.7 <= bw / float(bh) <= 1.4):
            continue
        if len(cells) < 0.45 * (bw / B) * (bh / B):
            continue
        x0, y0 = min(xs) * B, min(ys) * B
        core = a[y0 + int(bh * 0.2):y0 + int(bh * 0.8), x0 + int(bw * 0.35):x0 + int(bw * 0.65)]
        dark = (core.max(2) < 120).sum() if core.size else 0
        if dark >= 10 * k * k:                                      # the dark '!' in the middle
            return (x0 + bw // 2, y0 + bh // 2)
    return None


def fast_len(n):
    """Next size >= n that the FFT handles quickly (only factors 2, 3, 5)."""
    while True:
        m = n
        for p in (2, 3, 5):
            while m % p == 0:
                m //= p
        if m == 1:
            return n
        n += 1


def ncc_map(region, tmpl):
    """Normalized cross-correlation of tmpl over region (both 2D). Returns a score map in [-1, 1]."""
    region = np.asarray(region, np.float32)
    t = np.asarray(tmpl, np.float32)
    th, tw = t.shape
    H, W = region.shape
    if H < th or W < tw:
        return np.zeros((1, 1), dtype=np.float32)
    t0 = t - t.mean()
    tn = float(np.sqrt((t0 * t0).sum())) + 1e-6
    sh = (fast_len(H + th), fast_len(W + tw))
    cc = np.fft.irfft2(np.fft.rfft2(region, sh) * np.fft.rfft2(t0[::-1, ::-1], sh), sh)[th - 1:H, tw - 1:W]
    r64 = region.astype(np.float64)
    ii = np.pad(r64, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    ii2 = np.pad(r64 ** 2, ((1, 0), (1, 0))).cumsum(0).cumsum(1)

    def box(I):
        return I[th:, tw:] - I[:-th, tw:] - I[th:, :-tw] + I[:-th, :-tw]

    n = th * tw
    ssd = np.maximum(box(ii2) - box(ii) ** 2 / n, 0)
    score = cc / (np.sqrt(np.maximum(ssd, 1e-3)) * tn)
    score[ssd < n * 4.0] = 0.0          # flat patches can't be text
    return score


def load_collect_template():
    """'Collect' text as a whiteness image. A template captured by the user wins over the built-in one."""
    try:
        if os.path.exists(TEMPLATE_PATH):
            return np.asarray(Image.open(TEMPLATE_PATH).convert("L")).astype(np.float32)
    except Exception:
        pass
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(COLLECT_TEMPLATE_B64))).convert("L")).astype(np.float32)


def resize_template(t, scale):
    im = Image.fromarray(np.clip(t, 0, 255).astype(np.uint8))
    w, h = max(6, int(round(im.width * scale))), max(4, int(round(im.height * scale)))
    return np.asarray(im.resize((w, h), Image.LANCZOS)).astype(np.float32)


PROMPT_SCALES = (0.6, 0.7, 0.8, 0.9, 1.0, 1.15, 1.3, 1.5)


def find_prompt(rgb, tmpl, scales=PROMPT_SCALES):
    """Search a whole image for the 'Collect' label at several sizes (the prompt's size changes with the camera).
    rgb: HxWx3. Returns (score, (x, y, w, h) or None, scale). Whiteness = min(R, G, B): blue water and dark
    panels have a low minimum, white text a high one, so the result does not depend on the scene."""
    g = rgb.min(2).astype(np.float32)
    H, W = g.shape
    H2, W2 = H // 2, W // 2
    g2 = g[:H2 * 2, :W2 * 2].reshape(H2, 2, W2, 2).mean((1, 3))           # coarse pass at half resolution
    cands = []
    for sc in scales:
        mp = ncc_map(g2, resize_template(tmpl, sc * 0.5))
        y, x = np.unravel_index(int(mp.argmax()), mp.shape)
        cands.append((float(mp.max()), sc, int(x) * 2, int(y) * 2))
    cands.sort(reverse=True)
    best = (0.0, None, 1.0)
    for _, sc, x0, y0 in cands[:2]:                                        # refine the two best at full resolution
        for sc2 in (sc * 0.94, sc, sc * 1.06):
            tt = resize_template(tmpl, sc2)
            th, tw = tt.shape
            xa, ya = max(x0 - 10, 0), max(y0 - 10, 0)
            mp = ncc_map(g[ya:ya + th + 20, xa:xa + tw + 20], tt)
            y, x = np.unravel_index(int(mp.argmax()), mp.shape)
            if float(mp.max()) > best[0]:
                best = (float(mp.max()), (xa + int(x), ya + int(y), tw, th), sc2)
    return best


def track_prompt(rgb, tmpl, last, margin=50):
    """Cheap re-check around a previous find (last = (score, (x, y, w, h), scale), coordinates inside rgb)."""
    _, (x0, y0, _, _), sc = last
    g = rgb.min(2).astype(np.float32)
    best = (0.0, None, sc)
    for sc2 in (sc * 0.93, sc, sc * 1.07):
        tt = resize_template(tmpl, sc2)
        th, tw = tt.shape
        xa, ya = max(x0 - margin, 0), max(y0 - margin, 0)
        mp = ncc_map(g[ya:ya + th + 2 * margin, xa:xa + tw + 2 * margin], tt)
        y, x = np.unravel_index(int(mp.argmax()), mp.shape)
        if float(mp.max()) > best[0]:
            best = (float(mp.max()), (xa + int(x), ya + int(y), tw, th), sc2)
    return best


# ======================= ITEM NAMES / INVENTORY ==========================
# The item name is printed right above the word "Collect". It is cut out, normalised to the reference size and compared
# with the saved name pictures of every known item (no OCR needed). Unknown names are saved as "Unknown 1", "Unknown 2"...
# and you rename them in the Inventory tab (the picture of the name is shown there).


def _runs(idx, gap):
    """Split sorted indices into runs where consecutive indices differ by <= gap+1."""
    if len(idx) == 0:
        return []
    cuts = np.where(np.diff(idx) > gap + 1)[0] + 1
    return [r for r in np.split(idx, cuts) if len(r)]


def _blobs(b):
    """Connected groups of True pixels (8-neighbour). Returns [(pixels, y0, y1, x0, x1)]."""
    H, W = b.shape
    seen = np.zeros_like(b, dtype=bool)
    out = []
    for y, x in zip(*np.nonzero(b)):
        if seen[y, x]:
            continue
        q = deque([(y, x)])
        seen[y, x] = True
        n, y0, y1, x0, x1 = 0, y, y, x, x
        while q:
            cy, cx = q.popleft()
            n += 1
            y0, y1, x0, x1 = min(y0, cy), max(y1, cy), min(x0, cx), max(x1, cx)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < H and 0 <= nx < W and b[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
        out.append((n, int(y0), int(y1), int(x0), int(x1)))
    return out


def text_like(crop):
    """True if a name picture (normalised to UI scale 1) looks like a line of letters - not a curved line, the
    prompt bubble's edge, the fishing line or a glow. Real names: ~18-19 px tall, several separate letters."""
    if crop is None or crop.ndim != 2:
        return False
    h, w = crop.shape
    if not (10 <= h <= 32) or w < 1.2 * h:
        return False
    bm = crop > 0.5
    fill = float(bm.mean())
    if not 0.10 <= fill <= 0.65:
        return False
    blobs = [q for q in _blobs(bm) if q[0] >= 4]
    if len(blobs) < max(2, int(round(0.45 * w / h))):
        return False
    widest = max(q[4] - q[3] + 1 for q in blobs)
    if widest > max(0.6 * w, 1.6 * h):          # one long stroke across the picture: a line or an arc, not letters
        return False
    tall = sum(1 for q in blobs if q[2] - q[1] + 1 >= 0.45 * h)
    return tall >= 2                             # at least two letter-sized shapes


def extract_name(rgb, box, scale):
    """rgb: HxWx3 image, box = (x, y, w, h) of the 'Collect' label in rgb coords, scale = label scale (1.0 = reference).
    Returns a float32 array (0..1, bright text = 1) normalised to scale 1.0, tight around the name text, or None
    (also None when what is there does not look like text)."""
    x, y, w, h = box
    H, W = rgb.shape[:2]
    x0 = int(round(x - 8 * scale))
    x1 = int(round(x + 560 * scale))                    # "Player's Fish Name, 12.34 kg" can be long
    y0 = int(round(y - 26 * scale))
    y1 = int(round(y + 0.5 * scale))
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, W), min(y1, H)
    if x1 - x0 < 20 or y1 - y0 < 8:
        return None
    g = rgb[y0:y1, x0:x1].min(2).astype(np.float32)
    bg = np.percentile(g, 25)
    pk = np.percentile(g, 99.5)
    if pk - bg < 40:
        return None
    n = np.clip((g - bg) / (pk - bg), 0, 1)
    txt = n > 0.55
    thick = txt[:-1, :-1] & txt[1:, :-1] & txt[:-1, 1:] & txt[1:, 1:]       # 2x2 erosion: drops 1px border lines
    thick[:, :int(round(2.5 * scale))] = False         # nothing that belongs to the name starts left of the label
    rws = np.where(thick.sum(1) >= 1)[0]
    rruns = _runs(rws, 2)
    if not rruns:
        return None
    label_top = y - y0                                  # the name sits right above the 'Collect' label
    # try the row bands from most to least likely: ink first (as before), then closeness to the label
    order = sorted(rruns, key=lambda r: (-int(thick[r].sum()), abs(label_top - int(r.max()))))
    for rr in order[:4]:
        r0, r1 = int(rr.min()), int(rr.max())
        cols = np.where(thick[r0:r1 + 1].sum(0) >= 1)[0]
        cruns = _runs(cols, max(5, int(round(14 * scale))))     # bridge the spaces between words
        if not cruns:
            continue
        # the name starts right at the label's left edge: take the run that starts closest to that spot
        cr = min(cruns, key=lambda r: abs(float(r.min()) - 6.0 * scale))
        c0, c1 = int(cr.min()), int(cr.max())
        a0, a1 = max(r0 - 1, 0), min(r1 + 2, n.shape[0] - 1)
        c0, c1 = max(c0 - 1, 0), min(c1 + 2, n.shape[1] - 1)
        crop = n[a0:a1 + 1, c0:c1 + 1]
        if crop.shape[0] < 5 or crop.shape[1] < 8:
            continue
        if scale != 1.0:
            im = Image.fromarray((crop * 255).astype(np.uint8))
            nw, nh = max(4, int(round(im.width / scale))), max(4, int(round(im.height / scale)))
            crop = np.asarray(im.resize((nw, nh), Image.LANCZOS)).astype(np.float32) / 255.0
        crop = drop_weight(crop.astype(np.float32))
        if text_like(crop):
            return crop
    return None


def word_spans(crop):
    """Column ranges of the words in a name picture (scale 1): gaps of >= 5 empty columns separate words."""
    ink = (crop > 0.5).any(0)
    cols = np.where(ink)[0]
    if cols.size == 0:
        return []
    cuts = np.where(np.diff(cols) > 5)[0] + 1
    return [(int(r[0]), int(r[-1])) for r in np.split(cols, cuts)]


def drop_weight(crop):
    """The prompt now reads "Player's Fish Name, 2.07 kg". The weight changes every catch, so cut off the last two
    words ("2.07" and "kg") - what is left identifies the item."""
    ws = word_spans(crop)
    if len(ws) >= 4:
        last = ws[-1]
        if last[1] - last[0] <= 26:                        # "kg" is short
            end = ws[-3][1] + 2
            return crop[:, :min(end, crop.shape[1])].copy()
    return crop


def _resize01(a, k):
    im = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))
    return np.asarray(im.resize((max(3, int(round(im.width * k))), max(3, int(round(im.height * k)))),
                                Image.LANCZOS)).astype(np.float32) / 255.0


def name_similarity(a, b):
    """Similarity of two name crops (both normalised to scale 1.0): 0..1, 1 = same text.
    Same name scores >= ~0.85, different names <= ~0.75."""
    best = -1.0
    for k in (0.93, 0.97, 1.0, 1.03, 1.07):
        b2 = _resize01(b, k)
        ratio = b2.shape[1] / a.shape[1]
        if ratio < 0.85 or ratio > 1.18:           # very different text width = different name
            continue
        Hc = max(a.shape[0], b2.shape[0]) + 6
        Wc = max(a.shape[1], b2.shape[1]) + 6
        A = np.zeros((Hc, Wc), np.float32)
        A[3:3 + a.shape[0], 3:3 + a.shape[1]] = a
        a0 = A - A.mean()
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                B = np.zeros((Hc, Wc), np.float32)
                yy, xx = 3 + dy, 3 + dx
                B[yy:yy + b2.shape[0], xx:xx + b2.shape[1]] = b2[:Hc - yy, :Wc - xx]
                b0 = B - B.mean()
                d = float(np.sqrt((a0 * a0).sum() * (b0 * b0).sum())) + 1e-6
                sc = float((a0 * b0).sum()) / d
                if sc > best:
                    best = sc
    return max(best, 0.0)


def crop_to_b64(a):
    bio = io.BytesIO()
    Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8)).save(bio, "PNG", optimize=True)
    return base64.b64encode(bio.getvalue()).decode()


def b64_to_crop(s):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(s))).convert("L")).astype(np.float32) / 255.0


class Inventory:
    """Everything that was caught: counts, a 'don't collect' flag and the name pictures. Thread safe; saved as JSON."""
    MAX_TEMPLATES = 6

    def __init__(self, path=None, skip_new=False, prices=None):
        self.path = path
        self.prices = prices if prices is not None else {"catch": {}, "bait": {}}
        self.casts = 0                  # session stats (kept while the program is open, even across F6 stop/start)
        self.use_bait = False
        self.bait_left = None           # None = unlimited
        self.bait_used = 0
        self.misses = 0                 # minigame finished but no item came up (blind T hold)
        self.fails = 0                  # minigame failed (percentage ran out, the fish got away)
        self.nobite = 0                 # cast but the minigame never appeared
        self.unread = 0                 # catches whose name could not be read
        self.bait_spent = 0.0           # money spent on bait (cost is added at the time each bait is used)
        self.bait_name = None           # which bait from the price file is in use (None = the first one)
        self.lock = threading.RLock()
        self.items = {}                 # name -> {"caught","collected","skipped","skip","tmpl":[b64...]}  (insertion order)
        self.arrs = {}                  # name -> [np arrays]
        self.skip_new = skip_new
        loaded = False
        if path and os.path.exists(path):
            try:
                data = json.load(open(path))
                for name, it in data.get("items", {}).items():
                    it = dict(it, caught=0, collected=0, skipped=0)       # counts are per program run, not saved
                    self._put(name, it)
                loaded = True
            except Exception:
                self.items, self.arrs = {}, {}
        self.purge_junk()
        # (no built-in items: the list comes from item_names.json and from the catch prices in fishing_prices.json)
        for n in self.prices.get("catch", {}):          # every item in the price list is shown in the inventory
            if not self.find(n):
                self._put(n, {})

    def purge_junk(self):
        """Older versions could save pictures that are not text (a curved line, the bubble edge). Remove them, and
        remove 'Unknown N' entries that have no real picture left. Returns how many pictures were removed."""
        removed = 0
        with self.lock:
            for name in list(self.items):
                it, arrs = self.items[name], self.arrs.get(name, [])
                keep_t, keep_a = [], []
                for t, a in zip(it.get("tmpl", []), arrs):
                    if text_like(a):
                        keep_t.append(t)
                        keep_a.append(a)
                    else:
                        removed += 1
                it["tmpl"], self.arrs[name] = keep_t, keep_a
                if name.startswith("Unknown ") and not keep_a:
                    del self.items[name]
                    self.arrs.pop(name, None)
            if removed:
                self.save()
        return removed

    def _put(self, name, it):
        d = {"caught": int(it.get("caught", 0)), "collected": int(it.get("collected", 0)),
             "skipped": int(it.get("skipped", 0)), "skip": bool(it.get("skip", False)),
             "tmpl": [t for t in it.get("tmpl", [])][:self.MAX_TEMPLATES]}
        arrs = []
        for t in list(d["tmpl"]):
            try:
                arrs.append(b64_to_crop(t))
            except Exception:
                d["tmpl"].remove(t)
        self.items[name] = d
        self.arrs[name] = arrs

    def save(self):
        if not self.path:
            return
        with self.lock:
            tmp = self.path + ".tmp"
            try:
                with open(tmp, "w") as f:
                    json.dump({"items": self.items}, f, indent=1)
                os.replace(tmp, self.path)
            except Exception:
                pass

    # --- lookup
    def find(self, name):
        low = name.strip().lower()
        with self.lock:
            for n in self.items:
                if n.lower() == low:
                    return n
        return None

    def identify(self, crop, thresh):
        """Returns (name or None, best score)."""
        best, best_name = 0.0, None
        with self.lock:
            snap = [(n, list(a)) for n, a in self.arrs.items()]
        for n, arrs in snap:
            for t in arrs:
                sc = name_similarity(crop, t)
                if sc > best:
                    best, best_name = sc, n
        if best_name is not None and best >= thresh:
            return best_name, best
        return None, best

    def learn_variant(self, name, crop):
        with self.lock:
            if name in self.items and len(self.arrs[name]) < self.MAX_TEMPLATES:
                self.arrs[name].append(crop)
                self.items[name]["tmpl"].append(crop_to_b64(crop))

    def add_unknown(self, crop):
        with self.lock:
            k = 1
            while ("Unknown %d" % k) in self.items:
                k += 1
            name = "Unknown %d" % k
            self.items[name] = {"caught": 0, "collected": 0, "skipped": 0, "skip": bool(self.skip_new),
                                "tmpl": [crop_to_b64(crop)]}
            self.arrs[name] = [crop]
            return name

    def add_name(self, name):
        name = name.strip()
        with self.lock:
            if not name or self.find(name):
                return False
            self.items[name] = {"caught": 0, "collected": 0, "skipped": 0, "skip": False, "tmpl": []}
            self.arrs[name] = []
            return True

    def record(self, name, field):
        with self.lock:
            if name in self.items:
                self.items[name][field] += 1

    def is_skip(self, name):
        with self.lock:
            return bool(self.items.get(name, {}).get("skip", False))

    def set_skip(self, name, value):
        with self.lock:
            if name in self.items:
                self.items[name]["skip"] = bool(value)

    def rename(self, old, new):
        """Renames an item. If `new` already exists the two are merged (counts and name pictures are combined)."""
        new = new.strip()
        with self.lock:
            if old not in self.items or not new:
                return False
            tgt = self.find(new)
            if tgt == old:
                return True
            if tgt is None:
                self.items = {(new if n == old else n): v for n, v in self.items.items()}
                self.arrs = {(new if n == old else n): v for n, v in self.arrs.items()}
                return True
            a, b = self.items.pop(old), self.items[tgt]
            for k in ("caught", "collected", "skipped"):
                b[k] += a[k]
            for t, arr in zip(a["tmpl"], self.arrs.pop(old)):
                if len(b["tmpl"]) < self.MAX_TEMPLATES:
                    b["tmpl"].append(t)
                    self.arrs[tgt].append(arr)
            return True

    def delete(self, name):
        with self.lock:
            self.items.pop(name, None)
            self.arrs.pop(name, None)

    def reset_counts(self):
        with self.lock:
            for it in self.items.values():
                it["caught"] = it["collected"] = it["skipped"] = 0
            self.casts = 0
            self.bait_used = 0
            self.bait_spent = 0.0
            self.misses = self.fails = self.nobite = self.unread = 0

    def catches(self):
        """Items reeled up this session (collected or not) = the 'Catches' number everywhere."""
        with self.lock:
            return sum(v["caught"] for v in self.items.values()) + self.unread

    def set_price(self, section, name, value):
        with self.lock:
            sec = self.prices.setdefault(section, {})
            for k in list(sec):
                if k.lower() == name.lower():
                    name = k
            sec[name] = float(value)

    # --- money
    def price(self, name):
        with self.lock:
            low = name.lower()
            for k, v in self.prices.get("catch", {}).items():
                if k.lower() == low:
                    return v
        return 0.0

    def bait_cost(self):
        with self.lock:
            b = self.prices.get("bait", {})
            if self.bait_name in b:
                return float(b[self.bait_name])
            return float(next(iter(b.values()))) if b else 0.0

    def bait_refund(self):
        """Undo use_one_bait() (reel-only false start: there was no bite after all)."""
        with self.lock:
            self.casts = max(0, self.casts - 1)
            if not self.use_bait or self.bait_used <= 0:
                return
            self.bait_used -= 1
            self.bait_spent = max(0.0, self.bait_spent - self.bait_cost())
            if self.bait_left is not None:
                self.bait_left += 1

    def use_one_bait(self):
        """Called for every cast. Returns False if bait is ticked and has run out."""
        with self.lock:
            self.casts += 1
            if not self.use_bait:
                return True
            if self.bait_left is not None and self.bait_left <= 0:
                self.casts -= 1
                return False
            self.bait_used += 1
            self.bait_spent += self.bait_cost()
            if self.bait_left is not None:
                self.bait_left -= 1
            return True

    def money(self):
        """(revenue, bait cost, profit)"""
        with self.lock:
            rev = sum(v["collected"] * self.price(n) for n, v in self.items.items())
            cost = self.bait_spent
        return rev, cost, rev - cost

    def snapshot(self):
        with self.lock:
            return [(n, v["caught"], v["collected"], v["skipped"], v["skip"], bool(v["tmpl"]))
                    for n, v in self.items.items()]

    def prices_for_ui(self):
        with self.lock:
            return {n: self.price(n) for n in self.items}

    def preview(self, name):
        with self.lock:
            t = self.items.get(name, {}).get("tmpl")
            return t[0] if t else None


def beep(freq, ms):
    try:
        if winsound:
            winsound.Beep(int(freq), int(ms))
    except Exception:
        pass


def foreground_title():
    """Title of the window currently in front, or None if it can't be read."""
    try:
        u = ctypes.windll.user32
        hwnd = u.GetForegroundWindow()
        n = u.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
    except Exception:
        return None


def save_debug_image(sct, cfg, tag):
    """Save a full-screen screenshot with the configured regions drawn on it. Returns the path or None."""
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        mon = sct.monitors[0]
        shot = np.asarray(sct.grab(mon))[:, :, :3][:, :, ::-1]
        im = Image.fromarray(np.ascontiguousarray(shot))
        dr = ImageDraw.Draw(im)
        for key, color in (("bar", (255, 0, 255)), ("prompt_area", (0, 255, 255))):
            l, t, w, h = cfg[key]
            l -= mon["left"]
            t -= mon["top"]
            dr.rectangle([l, t, l + w, t + h], outline=color, width=3)
            dr.text((l + 4, t + 4), key, fill=color)
        path = os.path.join(DEBUG_DIR, time.strftime("%Y%m%d_%H%M%S") + "_" + tag + ".png")
        im.save(path)
        for old in sorted(x for x in os.listdir(DEBUG_DIR) if x.lower().endswith(".png"))[:-12]:      # keep the folder small
            try:
                os.remove(os.path.join(DEBUG_DIR, old))
            except Exception:
                pass
        return path
    except Exception:
        return None


# ---- auto-locate: finds the reeling dial (its green zone arc), then places the other regions around it ----
REF_PROMPT = (250, 80, 1450, 800)
REF_XBTN = (1658, 752, 30, 30)          # the small X (close) button below-right of the dial (only drawn, not used)


def _lime(img):
    a = img if img.dtype == np.int16 else img.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return (g > 150) & (g - r > 50) & (g - b > 90) & (r > 50)


def find_dial(img):
    """img: HxWx3 RGB full screenshot. Returns (cx, cy, k) of the reeling dial (k = UI scale) or None.
    The green zone ticks form an arc at the top of the dial; the ticks lie between radius 133k and 161k around the
    centre, so the centre is where their distances are most alike."""
    m = _lime(img)
    B = 6
    H, W = m.shape
    h2, w2 = H // B, W // B
    blocks = m[:h2 * B, :w2 * B].reshape(h2, B, w2, B).sum(axis=(1, 3)) >= 3
    # join neighbouring ticks: dilate the block grid by one
    grow = blocks.copy()
    grow[1:] |= blocks[:-1]
    grow[:-1] |= blocks[1:]
    grow[:, 1:] |= blocks[:, :-1]
    grow[:, :-1] |= blocks[:, 1:]
    seen = np.zeros_like(grow)
    cands = []
    for sy, sx in zip(*np.nonzero(blocks)):
        if seen[sy, sx]:
            continue
        q = deque([(sy, sx)])
        seen[sy, sx] = True
        cells = []
        while q:
            y, x = q.popleft()
            cells.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h2 and 0 <= nx < w2 and grow[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
        ys = [c[0] for c in cells]
        xs = [c[1] for c in cells]
        bw, bh = (max(xs) - min(xs) + 1) * B, (max(ys) - min(ys) + 1) * B
        if 60 <= bw <= 700 and 15 <= bh <= 300 and bw > bh:          # a wide, flat arc
            cands.append((len(cells), min(xs) * B, min(ys) * B, bw, bh))
    cands.sort(reverse=True)
    for _, x0, y0, bw, bh in cands[:4]:
        res = _radial_center(m[y0:y0 + bh, x0:x0 + bw])
        if res is None:
            continue
        cx, cy, rad = res
        k = rad / REF_R
        if 0.4 <= k <= 2.6:
            return float(cx + x0), float(cy + y0), float(k)
    return None


def _radial_center(m):
    """m: mask of the green zone ticks. Every tick is a short bar pointing at the dial centre: returns the point
    closest to all tick lines (x, y) and the ticks' median distance from it, or None."""
    H, W = m.shape
    seen = np.zeros_like(m)
    rows, rhs, pts = [], [], []
    for sy, sx in zip(*np.nonzero(m)):
        if seen[sy, sx]:
            continue
        q = deque([(sy, sx)])
        seen[sy, sx] = True
        px = []
        while q:
            y, x = q.popleft()
            px.append((x, y))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
        if not 12 <= len(px) <= 600:
            continue
        p = np.asarray(px, np.float64)
        c = p.mean(0)
        ev, evec = np.linalg.eigh(np.cov((p - c).T))
        if ev[1] < 4 * max(ev[0], 0.25):             # not an elongated bar
            continue
        u = evec[:, 1]
        n = np.array([-u[1], u[0]])
        rows.append(n)
        rhs.append(float(n @ c))
        pts.append(p)
    if len(rows) < 5:
        return None
    A, b = np.asarray(rows), np.asarray(rhs)
    keep = np.ones(len(rows), bool)
    for _ in range(3):                               # drop lines that miss (arrows, the needle's glow)
        cen = np.linalg.lstsq(A[keep], b[keep], rcond=None)[0]
        res = np.abs(A @ cen - b)
        lim = max(6.0, 2.5 * float(np.median(res[keep])))
        nk = res <= lim
        if nk.sum() < 5 or (nk == keep).all():
            break
        keep = nk
    cen = np.linalg.lstsq(A[keep], b[keep], rcond=None)[0]
    allp = np.concatenate([pts[i] for i in np.nonzero(keep)[0]])
    rad = float(np.median(np.hypot(allp[:, 0] - cen[0], allp[:, 1] - cen[1])))
    if cen[1] <= allp[:, 1].max():                   # the centre must be below the arc
        return None
    return float(cen[0]), float(cen[1]), rad


def locate_regions(img, s, strict=True, wide=True):
    """Returns (regions_dict, note) or (None, reason). Coordinates are relative to img.
    Finds the dial anywhere on screen (any screen size / UI scale) and checks that the needle is on it."""
    fd = find_dial(img)
    if fd is None:
        return None, "Reeling dial not found on screen yet (is the minigame showing?)"
    cx, cy, k = fd
    H, W = img.shape[:2]
    reg = dial_region(cx, cy, k)
    l, t, w, h = reg
    if l < 0 or t < 0 or l + w > W or t + h > H:
        return None, "The dial is partly off-screen"
    sk = dict(s)
    sk["ui_scale"] = k
    d = analyze_dial(img[t:t + h, l:l + w].astype(np.int16), sk)
    if strict and not dial_visible(d):
        return None, "Found a green arc but no needle on it - waiting for the dial"
    pl = int(max(0, cx + (REF_PROMPT[0] - REF_DIAL[0]) * k))
    pt = int(max(0, cy + (REF_PROMPT[1] - REF_DIAL[1]) * k))
    prompt = [pl, pt, max(150, min(int(REF_PROMPT[2] * k), W - pl)), max(60, min(int(REF_PROMPT[3] * k), H - pt))]
    xb = [int(cx + (REF_XBTN[0] - REF_DIAL[0]) * k), int(cy + (REF_XBTN[1] - REF_DIAL[1]) * k),
          int(REF_XBTN[2] * k), int(REF_XBTN[3] * k)]
    note = "Locked on the dial (UI scale %.2f)" % k
    return {"bar": reg, "exit_btn": xb, "prompt_area": prompt, "ui_scale": round(k, 3)}, note


# ============================ ENGINE ==================================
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


# ============================== HOTKEYS ===============================
class HotkeyPoller(threading.Thread):
    """Global hotkeys that can't silently die.
    The 'keyboard' library uses a Windows keyboard hook; Windows removes such a hook without telling anyone if the
    program is busy for a moment, and after that no hotkey works any more. This thread instead asks Windows every
    10 ms whether F6..F10 are down (GetAsyncKeyState), which keeps working no matter what."""
    KEYS = {0x75: "toggle", 0x76: "quit", 0x77: "debug", 0x78: "regions", 0x79: "reel"}   # F6 F7 F8 F9 F10

    def __init__(self, put):
        super().__init__(daemon=True)
        self.put = put
        self.user32 = ctypes.windll.user32          # raises on non-Windows -> caller falls back to 'keyboard'
        self.user32.GetAsyncKeyState.restype = ctypes.c_short

    def run(self):
        down = {vk: False for vk in self.KEYS}
        while True:
            try:
                for vk, cmd in self.KEYS.items():
                    now = bool(self.user32.GetAsyncKeyState(vk) & 0x8000)
                    if now and not down[vk]:
                        self.put(cmd)
                    down[vk] = now
            except Exception:
                pass
            time.sleep(0.01)


def start_hotkeys(put):
    """Starts the global hotkeys. Returns a short description of the method used (or of the failure)."""
    try:
        HotkeyPoller(put).start()
        return "polling"
    except Exception:
        pass
    if keyboard is None:
        return "unavailable"
    try:
        for key, cmd in (("f6", "toggle"), ("f7", "quit"), ("f8", "debug"), ("f9", "regions"), ("f10", "reel")):
            keyboard.add_hotkey(key, lambda c=cmd: put(c))
        return "keyboard hook"
    except Exception:
        return "unavailable"


# =============================== GUI ==================================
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
        self.big.config(text=big)
        self.small.config(text=small)

    def close(self):
        try:
            self.win.destroy()
        except Exception:
            pass


class UndoHelper:
    """Ctrl+Z / Ctrl+Y (Ctrl+Shift+Z) for a text field. Typing within 0.7 s counts as one step."""

    def __init__(self, var, widget):
        self.var, self.w = var, widget
        self.undo = [var.get()]               # states, the last one is the current text
        self.redo = []
        self.last = 0.0
        self.busy = False
        var.trace_add("write", self.changed)
        for seq in ("<Control-z>", "<Control-Z>"):
            widget.bind(seq, self.do_undo)
        for seq in ("<Control-y>", "<Control-Y>", "<Control-Shift-z>", "<Control-Shift-Z>"):
            widget.bind(seq, self.do_redo)

    def changed(self, *a):
        if self.busy:
            return
        v, now = self.var.get(), time.time()
        if v == self.undo[-1]:
            return
        if now - self.last < 0.7 and len(self.undo) > 1:
            self.undo[-1] = v                 # still the same typing burst
        else:
            self.undo.append(v)
        self.last = now
        self.redo.clear()

    def _apply(self, v):
        self.busy = True
        try:
            self.var.set(v)
            try:
                self.w.icursor("end")
            except Exception:
                pass
        finally:
            self.busy = False
        self.last = 0.0

    def do_undo(self, e=None):
        if len(self.undo) > 1:
            self.redo.append(self.undo.pop())
            self._apply(self.undo[-1])
        return "break"

    def do_redo(self, e=None):
        if self.redo:
            v = self.redo.pop()
            self.undo.append(v)
            self._apply(v)
        return "break"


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


class App:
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

    def build_inventory(self, tab):
        pad = {"padx": 6, "pady": 3}
        ttk.Label(tab, justify="left", wraplength=620, text=(
            "Everything you catch is counted here. Tick the Skip box (= Don't collect) and the macro won't press T "
            "for that item, and won't cast again while it is still on screen. New items appear as \"Unknown N\": "
            "pick what it really is from the dropdown next to it (or \"+ New item...\" if it isn't in the list)."
        )).pack(fill="x", **pad)
        self.inv_total = ttk.Label(tab, text="")
        self.inv_total.pack(anchor="w", **pad)
        self.unk_inv_lbl = ttk.Label(tab, text="", foreground="#c62828", justify="left", wraplength=620)
        self.unk_inv_lbl.pack(anchor="w", **pad)
        # bottom sections are packed first (side=bottom) so they are never pushed off-screen; the list takes the rest
        self.inv_bottom = ttk.Frame(tab)
        self.inv_bottom.pack(side="bottom", fill="x")
        box = self.inv_box = ttk.Frame(tab)
        box.pack(fill="both", expand=True, **pad)
        box.grid_rowconfigure(0, weight=1)
        box.grid_columnconfigure(0, weight=1)
        self.inv_canvas = tk.Canvas(box, width=520, height=150, highlightthickness=0)
        vsb = ttk.Scrollbar(box, orient="vertical", command=self.inv_canvas.yview)
        hsb = ttk.Scrollbar(box, orient="horizontal", command=self.inv_canvas.xview)
        self.inv_canvas.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.inv_canvas.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        self.inv_frame = ttk.Frame(self.inv_canvas)
        self.inv_canvas.create_window((0, 0), window=self.inv_frame, anchor="nw")
        self.inv_frame.bind("<Configure>",
                            lambda e: self.inv_canvas.configure(scrollregion=self.inv_canvas.bbox("all")))
        # mouse wheel works anywhere over the list (also over the checkboxes / labels inside it)
        self.root.bind_all("<MouseWheel>", self.on_wheel, add="+")
        self.root.bind_all("<Shift-MouseWheel>", lambda e: self.on_wheel(e, horizontal=True), add="+")
        pf = ttk.LabelFrame(self.inv_bottom, text="Running profit (wen)")
        pf.pack(fill="x", **pad)
        for c, h in enumerate(("", "How many", "Wen")):
            ttk.Label(pf, text=h, font=("Segoe UI", 9, "bold"), anchor="e").grid(row=0, column=c, sticky="e", padx=10)
        self.profit_cells = {}
        for r, (key, title) in enumerate((("fish", "Fish collected (sold value)"), ("bait", "Bait used (cost)"),
                                          ("net", "Difference = profit")), start=1):
            bold = ("Segoe UI", 10, "bold") if key == "net" else ("Segoe UI", 10)
            ttk.Label(pf, text=title, font=bold).grid(row=r, column=0, sticky="w", padx=10)
            cnt = ttk.Label(pf, text="0", font=bold, anchor="e", width=10)
            cnt.grid(row=r, column=1, sticky="e", padx=10)
            wen = ttk.Label(pf, text="0", font=bold, anchor="e", width=14)
            wen.grid(row=r, column=2, sticky="e", padx=10)
            self.profit_cells[key] = (cnt, wen)
        pf.grid_columnconfigure(0, weight=1)
        bt = ttk.Frame(self.inv_bottom)
        bt.pack(fill="x", **pad)
        ttk.Button(bt, text="Reset counts", command=self.reset_counts).grid(row=0, column=0, **pad)
        self.vars["skip_new"] = tk.BooleanVar(value=bool(self.cfg["skip_new"]))
        ttk.Checkbutton(bt, text="New items start as \"Don't collect\"", variable=self.vars["skip_new"],
                        command=self.apply_skip_new).grid(row=0, column=1, sticky="w", **pad)

        af = ttk.LabelFrame(self.inv_bottom, text="Add an item to the price list (saved in assets/fishing_prices.json)")
        af.pack(fill="x", **pad)
        ttk.Label(af, text="Name").grid(row=0, column=0, **pad)
        self.vars["new_item"] = tk.StringVar(value="")
        ttk.Entry(af, textvariable=self.vars["new_item"], width=18).grid(row=0, column=1, **pad)
        ttk.Label(af, text="Price").grid(row=0, column=2, **pad)
        self.vars["new_item_price"] = tk.StringVar(value="")
        ttk.Entry(af, textvariable=self.vars["new_item_price"], width=8).grid(row=0, column=3, **pad)
        ttk.Button(af, text="Add item", command=self.add_item).grid(row=0, column=4, **pad)

        bf = ttk.LabelFrame(self.inv_bottom, text="Bait (every cast uses one)")
        bf.pack(fill="x", **pad)
        self.vars["use_bait"] = tk.BooleanVar(value=False)
        ttk.Checkbutton(bf, text="I'm using bait", variable=self.vars["use_bait"], command=self.apply_bait).grid(
            row=0, column=0, sticky="w", **pad)
        ttk.Label(bf, text="Bait left (empty = never runs out):").grid(row=0, column=1, **pad)
        self.vars["bait_amt"] = tk.StringVar(value="")
        ttk.Entry(bf, textvariable=self.vars["bait_amt"], width=7).grid(row=0, column=2, **pad)
        ttk.Button(bf, text="Set", width=5, command=self.apply_bait).grid(row=0, column=3, **pad)
        ttk.Label(bf, text="Bait used:").grid(row=1, column=0, sticky="e", **pad)
        self.vars["bait_name"] = tk.StringVar(value="")
        self.bait_combo = ttk.Combobox(bf, textvariable=self.vars["bait_name"], values=[], width=18, state="readonly")
        self.bait_combo.grid(row=1, column=1, **pad)
        self.bait_combo.bind("<<ComboboxSelected>>", lambda e: self.apply_bait())
        ttk.Label(bf, text="Add bait:  name").grid(row=2, column=0, sticky="e", **pad)
        self.vars["new_bait"] = tk.StringVar(value="")
        ttk.Entry(bf, textvariable=self.vars["new_bait"], width=18).grid(row=2, column=1, **pad)
        ttk.Label(bf, text="price each").grid(row=2, column=2, **pad)
        self.vars["new_bait_price"] = tk.StringVar(value="")
        ttk.Entry(bf, textvariable=self.vars["new_bait_price"], width=8).grid(row=2, column=3, **pad)
        ttk.Button(bf, text="Add bait", command=self.add_bait).grid(row=2, column=4, **pad)
        self.update_bait_choices()
        self.refresh_inventory()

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

    def build_settings(self, tab):
        pad = {"padx": 6, "pady": 3}
        left = ttk.Frame(tab)
        left.grid(row=0, column=0, sticky="n")
        right = ttk.Frame(tab)
        right.grid(row=0, column=1, sticky="n")

        def group(parent, key):
            title, fields = self.GROUPS[key]
            fr = ttk.LabelFrame(parent, text=title)
            fr.pack(fill="x", **pad)
            return fr, fields

        def numeric(fr, fields, start=0):
            for i, (key, name) in enumerate(fields):
                ttk.Label(fr, text=name).grid(row=start + i, column=0, sticky="w", **pad)
                self.vars[key] = tk.StringVar(value=str(self.cfg[key]))
                ttk.Entry(fr, textvariable=self.vars[key], width=7).grid(row=start + i, column=1, **pad)

        fr, fields = group(left, "cast")
        numeric(fr, fields)
        fr, fields = group(left, "collect")
        numeric(fr, fields)

        fr, fields = group(right, "reel")
        ttk.Label(fr, text="Mode").grid(row=0, column=0, sticky="w", **pad)
        self.vars["mode"] = tk.StringVar(value=self.cfg["mode"])
        ttk.Combobox(fr, textvariable=self.vars["mode"], values=["pulse", "hold"], width=8,
                     state="readonly").grid(row=0, column=1, **pad)
        numeric(fr, fields, start=1)
        row = len(fields) + 1
        for key, text in (("use_m2", "Use right-click to pull the needle right"),
                          ("swap_buttons", "Swap buttons (left-click pulls RIGHT in my game)"),
                          ("tap_keys", "Tap A / D when the game shows that key"),
                          ("click_bite", "Click when the yellow '!' bite icon appears")):
            self.vars[key] = tk.BooleanVar(value=bool(self.cfg.get(key, DEFAULTS[key])))
            ttk.Checkbutton(fr, text=text, variable=self.vars[key]).grid(row=row, column=0, columnspan=2,
                                                                         sticky="w", **pad)
            row += 1

        b = ttk.LabelFrame(right, text="Human error")
        b.pack(fill="x", **pad)
        ttk.Label(b, text="Error level (0 = perfect, 10 = sloppy)").grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        self.vars["error_level"] = tk.DoubleVar(value=self.cfg["error_level"])
        ttk.Scale(b, from_=0, to=10, variable=self.vars["error_level"], length=180).grid(row=1, column=0, **pad)
        self.err_lbl = ttk.Label(b, text=f"{self.cfg['error_level']:.1f}")
        self.err_lbl.grid(row=1, column=1, **pad)
        self.vars["error_level"].trace_add(
            "write", lambda *a: self.err_lbl.config(text=f"{self.vars['error_level'].get():.1f}"))

    # ------------------------------------------------------------ inventory tab
    def apply_skip_new(self):
        self.inv.skip_new = bool(self.vars["skip_new"].get())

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

    def show_unidentified(self):
        """Unrecognised items are shown as a line of text on the Run and Inventory tabs (no pop-up)."""
        unk = any(x[0].startswith("Unknown ") for x in self.inv.snapshot())
        run_txt = inv_txt = "There are unidentified items in the inventory" if unk else ""
        if run_txt != getattr(self, "_unk_shown", None):
            self._unk_shown = run_txt
            for lbl, txt in ((getattr(self, "unk_run_lbl", None), run_txt), (getattr(self, "unk_inv_lbl", None), inv_txt)):
                if lbl is not None:
                    try:
                        lbl.config(text=txt)
                    except Exception:
                        pass

    def on_wheel(self, e, horizontal=False):
        """Scroll the inventory list when the mouse is over it (only if the Inventory tab is showing)."""
        try:
            w = self.root.winfo_containing(e.x_root, e.y_root)
            if w is None or not str(w).startswith(str(self.inv_box)):
                return
            step = -1 if e.delta > 0 else 1
            (self.inv_canvas.xview_scroll if horizontal else self.inv_canvas.yview_scroll)(step * 2, "units")
        except Exception:
            pass

    def update_bait_choices(self):
        names = list(self.inv.prices.get("bait", {}))
        try:
            self.bait_combo.config(values=names)
        except Exception:
            pass
        cur = self.vars["bait_name"].get()
        if cur not in names:
            self.vars["bait_name"].set(names[0] if names else "")

    def apply_bait(self):
        """Reads the bait checkbox + amount + chosen bait into the inventory (empty amount = unlimited bait)."""
        txt = str(self.vars["bait_amt"].get()).strip()
        amt = None
        if txt:
            try:
                amt = max(0, int(float(txt)))
            except ValueError:
                messagebox.showerror("Invalid value", "Bait left must be a whole number (or empty).")
                return False
        with self.inv.lock:
            self.inv.use_bait = bool(self.vars["use_bait"].get())
            self.inv.bait_left = amt
            self.inv.bait_name = self.vars["bait_name"].get() or None
        self.bait_shown = amt
        return True

    def _read_price(self, key, what):
        txt = str(self.vars[key].get()).strip().replace(",", ".")
        if not txt:
            return 0.0
        try:
            v = float(txt)
            if v < 0:
                raise ValueError
            return v
        except ValueError:
            messagebox.showerror("Invalid value", "%s must be a number (0 or more)." % what)
            return None

    def add_catch(self, name, price):
        """Adds an item (or updates its price) in the price file and in the inventory. Returns the final name."""
        try:
            name = write_price("catch", name, price)
        except Exception as ex:
            messagebox.showerror("Could not save", "Could not write %s:\n%s" % (PRICES_PATH, ex))
            return None
        self.inv.set_price("catch", name, price)
        self.inv.add_name(name)
        self.inv.save()
        return name

    def add_item(self):
        name = self.vars["new_item"].get().strip()
        if not name:
            messagebox.showinfo("Name needed", "Type the item's name first.")
            return
        price = self._read_price("new_item_price", "Price")
        if price is None:
            return
        existed = bool(self.inv.find(name))
        name = self.add_catch(name, price)
        if name is None:
            return
        self.vars["new_item"].set("")
        self.vars["new_item_price"].set("")
        if existed:
            messagebox.showinfo("Updated", "'%s' was already in the list - its price is now %g." % (name, price))
        self.refresh_inventory()

    def add_bait(self):
        name = self.vars["new_bait"].get().strip()
        if not name:
            messagebox.showinfo("Name needed", "Type the bait's name first.")
            return
        price = self._read_price("new_bait_price", "Price")
        if price is None:
            return
        try:
            name = write_price("bait", name, price)
        except Exception as ex:
            messagebox.showerror("Could not save", "Could not write %s:\n%s" % (PRICES_PATH, ex))
            return
        self.inv.set_price("bait", name, price)
        self.vars["new_bait"].set("")
        self.vars["new_bait_price"].set("")
        self.update_bait_choices()
        self.vars["bait_name"].set(name)
        self.apply_bait()

    def pick_item(self, unknown, choice):
        """Dropdown next to an 'Unknown N' item: choose what it really is, or add a brand new item."""
        if choice == self.NEW_ITEM:
            name = simpledialog.askstring("New item", "Name of the new item:", parent=self.root)
            if not name or not name.strip():
                self.refresh_inventory()
                return
            name = name.strip()
            if self.inv.find(name):
                choice = self.inv.find(name)                  # it exists after all: just merge
            else:
                price = simpledialog.askfloat("New item", "Price of '%s' (0 if unknown):" % name,
                                              initialvalue=0, minvalue=0, parent=self.root)
                name = self.add_catch(name, price or 0)
                if name is None:
                    return
                choice = name
        if choice and self.inv.rename(unknown, choice):
            self.inv.save()
        self.refresh_inventory()

    def reset_counts(self):
        if messagebox.askyesno("Reset counts", "Set every Caught / Collected / Skipped count back to 0?"):
            self.inv.reset_counts()
            self.inv.save()
            self.refresh_inventory()

    def toggle_skip(self, name):
        w = self.inv_widgets.get(name)
        if not w:
            return
        self.inv.set_skip(name, bool(w["var"].get()))
        self.inv.save()

    def rename_item(self, name):
        new = simpledialog.askstring("Rename item", "Name of this item (an existing name merges them):",
                                     initialvalue=name, parent=self.root)
        if new and new.strip() and self.inv.rename(name, new.strip()):
            self.inv.save()
            self.refresh_inventory()

    def delete_item(self, name):
        if messagebox.askyesno("Delete", "Remove '%s' from the list? Its counts are lost; if it is caught again "
                                         "it will come back as an Unknown item." % name):
            self.inv.delete(name)
            self.inv.save()
            self.refresh_inventory()

    def refresh_inventory(self):
        """Keeps the item list in sync with the Inventory (rebuilds the rows only when items changed)."""
        snap = self.inv.snapshot()
        prices = self.inv.prices_for_ui()
        sig = tuple((n, has, prices.get(n, 0)) for n, _, _, _, _, has in snap)
        if sig != self.inv_sig:
            self.inv_sig = sig
            for w in self.inv_frame.winfo_children():
                w.destroy()
            self.inv_widgets, self.inv_imgs = {}, []
            known = [x[0] for x in snap if not x[0].startswith("Unknown ")]
            for c, h in enumerate(("Skip", "Picture", "Item", "Price", "Caught", "Got", "Skipped", "", "")):
                ttk.Label(self.inv_frame, text=h, font=("Segoe UI", 9, "bold")).grid(row=0, column=c, padx=3, pady=2)
            for r, (name, caught, coll, skp, skip, has) in enumerate(snap, start=1):
                var = tk.BooleanVar(value=skip)
                ttk.Checkbutton(self.inv_frame, variable=var, command=lambda n=name: self.toggle_skip(n)).grid(
                    row=r, column=0, padx=3)
                b64 = self.inv.preview(name)
                if b64:
                    try:
                        img = tk.PhotoImage(data=b64)
                        if img.width() <= 56:
                            img = img.zoom(2)          # short names are enlarged, long ones stay small
                        self.inv_imgs.append(img)
                        ttk.Label(self.inv_frame, image=img).grid(row=r, column=1, padx=3, pady=1)
                    except Exception:
                        ttk.Label(self.inv_frame, text="(picture)").grid(row=r, column=1, padx=5)
                else:
                    ttk.Label(self.inv_frame, text="-").grid(row=r, column=1, padx=5)
                unk = name.startswith("Unknown ")
                ttk.Label(self.inv_frame, text=name,
                          foreground="#c62828" if unk else "").grid(row=r, column=2, sticky="w", padx=3)
                price = prices.get(name, 0)
                ttk.Label(self.inv_frame, text=("%g" % price), width=5, anchor="center").grid(row=r, column=3)
                labels = []
                for c in (4, 5, 6):
                    lb = ttk.Label(self.inv_frame, text="0", width=6, anchor="center")
                    lb.grid(row=r, column=c)
                    labels.append(lb)
                if unk:
                    cb = ttk.Combobox(self.inv_frame, values=known + [self.NEW_ITEM], width=15, state="readonly")
                    try:
                        cb.set("Pick item...")
                    except Exception:
                        pass
                    cb.grid(row=r, column=7, padx=2)
                    cb.bind("<<ComboboxSelected>>", lambda e, n=name, c=cb: self.pick_item(n, c.get()))
                else:
                    ttk.Button(self.inv_frame, text="Rename", width=7,
                               command=lambda n=name: self.rename_item(n)).grid(row=r, column=7, padx=2)
                ttk.Button(self.inv_frame, text="Delete", width=6,
                           command=lambda n=name: self.delete_item(n)).grid(row=r, column=8, padx=2)
                self.inv_widgets[name] = {"var": var, "labels": labels}
            try:
                self.inv_frame.update_idletasks()
                self.inv_canvas.configure(width=min(self.inv_frame.winfo_reqwidth(), self.root.winfo_screenwidth() - 120))
            except Exception:
                pass
        tc = tk_ = ts = 0
        for name, caught, coll, skp, skip, has in snap:
            w = self.inv_widgets.get(name)
            if w:
                for lb, v in zip(w["labels"], (caught, coll, skp)):
                    if lb.cget("text") != str(v):
                        lb.config(text=str(v))
                if bool(w["var"].get()) != skip:
                    w["var"].set(skip)
            tc += caught
            tk_ += coll
            ts += skp
        rev, cost, profit = self.inv.money()
        money = "%g wen from fish - %g wen bait = %g wen profit" % (rev, cost, profit)
        self.inv_total.config(text="Catches: %d (%d collected, %d skipped) | Misses: %d | Fails: %d | Casts: %d" % (
            self.inv.catches(), tk_, ts, self.inv.misses, self.inv.fails, self.inv.casts))
        self.profit_lbl.config(text="Profit: %g wen   (%s)" % (profit, money))
        try:
            fish_cnt, bait_cnt = tk_, self.inv.bait_used
            self.profit_cells["fish"][0].config(text="%d" % fish_cnt)
            self.profit_cells["fish"][1].config(text="+ %g" % rev)
            self.profit_cells["bait"][0].config(text="%d" % bait_cnt)
            self.profit_cells["bait"][1].config(text="- %g" % cost)
            self.profit_cells["net"][1].config(text="%s%g" % ("+ " if profit >= 0 else "- ", abs(profit)),
                                               foreground="#2e7d32" if profit >= 0 else "#c62828")
        except Exception:
            pass
        if self.inv.bait_left != self.bait_shown:         # keep the amount box in sync while the macro uses bait
            self.bait_shown = self.inv.bait_left
            self.vars["bait_amt"].set("" if self.inv.bait_left is None else str(self.inv.bait_left))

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


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()