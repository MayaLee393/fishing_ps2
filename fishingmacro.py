"""
Project Slayers 2: Fishing Macro (GUI) - tuned from gameplay video (1920x1020 capture).
Windows only.   pip install mss numpy keyboard pydirectinput pillow
Hotkeys: F6 = start/stop, F7 = quit, F8 = save a debug screenshot, F9 = show/hide the regions view,
         F10 = reel now (reel-only mode)
Any screen size: Auto-locate measures the Exit button and scales every region (setting "ui_scale").

Measured from the video:
  * Zone: translucent rounded box ~40px tall. Outline goes green (in) <-> yellow (out).
  * Hook: white/grey rounded square ~23px tall (pale green while inside the zone).
  * Percentage: starts ~40%, +~10%/s while hook is in the zone, -~14%/s while out.
  * A red "Exit" button sits bottom-center for the whole minigame -> used to detect
    minigame start / end.
  * After the minigame a "T - Collect" prompt appears at the end of the fishing rod. Its position and size change
    with the camera, so the macro searches a big area for the word "Collect" at several sizes, holds T, and
    releases it once the prompt is gone. If the prompt can't be recognised it holds T blindly for a few seconds
    (setting "Blind T hold") instead of getting stuck.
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
TEMPLATE_PATH = os.path.join(ASSETS_DIR, "collect_template.png")        # optional own 'Collect' picture


def migrate_old_files():
    """Moves files from older versions (next to the program) into the assets folder."""
    for old, new in (("fishing_config_v2.json", CONFIG_PATH), ("fishing_inventory.json", INVENTORY_PATH),
                     ("fishing_prices.json", PRICES_PATH), ("collect_template_v3.png", TEMPLATE_PATH)):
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

# Built-in template: the word "Collect" as a "whiteness" image (min of R, G, B), cut from a day-time recording.
# Matching is done at several sizes, so it works whatever the camera distance / scene. Optional: use the
# "Capture 'Collect' text" button to replace it with a crop from your own screen.
COLLECT_TEMPLATE_B64 = "iVBORw0KGgoAAAANSUhEUgAAADgAAAAQCAAAAABmEuOZAAAC+0lEQVR4nAXB+1NUdRQA8HPO99x7d/cu++JhLLjx0M1ExGqoECWtmXTGqf/VfihnmpopJWwGkUQeQki8t0XZXRb27n18z/HzwWIHEJFijIVH1Rq1Yq0VFAIVRVYDKQB2CNQqsjWCZBSUyzsClKv0mbPto9AhVRGLrNO5F63rI0eLrOQgAmkC5GEMDvRfOThJADhX2cWP7kwMcGvn5+3+tKpVY5FuXN5sjM9tLSmRNUioiCCkRqVw/2kdSIhylH30oLSxcDzRp6cpVGL0AEoDBLlLvQZQHWJ22DCROGAgM+STKjDw0Njd819WgmJlVzvReDY5OwjUgAURUEQpDRa0WY8o8QeKeP7fzRmqZvZWLIv2zmUW5lvQrrVtaXYmnzRez5+icUHVImHhu2tF+//zFSp8fbVPT3+dqkJ1bGnNMofpyfarpmISJdl738BafHU2+B1VFRFF3KkvT5edT2Y35eY0bnaLwVLqi9XVmgJzhL2tZkJoDWYf+Y//Mbe/vzffjQSBHceWvsVnb9i9MVKfSf22HBePtPLZ7mKoxIaM9XJgwVinUNlb3Cmszwz1RCQiKupkyvb2BIzmBsLy3kYrCUCVxCABixOf+ON/d8V66lMQRM0wcT0iZEpEbNozk1atGNeTixhjEgsErAkrydZX16ur1h2+OA+8wcOu73fPRcUqqmoQXDyrA7g7XuiXGjZlQYDBknLM+OLj6g8974fvvpxfvXY/ken0WkeSdJaFs9na6yt+IypKM711+Y4bl9/W22Fl7PS9ZSE5fjp7a/zMpNc7T7KTw3Fx66+Amu7cv7Wg/+HjP0ufjyTO0dvwuT82ELm23tgvP9x+Atxxya7XRgeTd+srnVd6qx82X+7HuOBFsFy+5EYbP33ay8dvArsWVYuyf6hHf0xykABO9XgxtNx89O7wTL1s3qN2IwpL+RIfQr9vd00ul6HwPDDs5BwMWxbdPMcnij/ucQG67QvoHhCim8IoUejm0XgaoSFNWXbVCKtFQkVCQQCD+gEgL5+3AxYPwgAAAABJRU5ErkJggg=="


DEFAULTS = {
    # regions are [left, top, width, height] in screen pixels (from a 1920x1020 capture;
    # use the Select buttons to match your own screen)
    "bar": [1400, 258, 80, 444],
    "exit_btn": [920, 975, 80, 25],
    "prompt_area": [250, 80, 1450, 800],   # big search box: the T prompt follows the end of the fishing rod
    "ui_scale": 1.0,            # size of the game's UI compared with my 1920x1020 recording (set by Auto-locate)
    "zone_gb": 45,              # zone outline: green minus blue must exceed this
    "hook_min": 120,            # hook pixels: every channel brighter than this
    "mode": "pulse",            # pulse = rapid clicks whose length scales with error (recommended)
    "pulse_period": 0.10,       # seconds per click cycle in pulse mode
    "kp": 0.015,                # pulse: extra click duty per pixel of error
    "hover": 0.40,              # pulse: click duty that roughly holds the hook still
    "lead": 0.16,               # seconds of look-ahead for the hook
    "deadband": 4,              # px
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
    "fail_pct": 15,             # minigame ended with the percentage at or below this and no item = FAIL
    "start_pct": 40,            # assumed starting percentage
    "fill_rate": 10.0,          # %/s while in zone (measured)
    "drain_rate": 14.0,         # %/s while out of zone (measured)
}


# ============================ VISION ==================================
def runs_of(idx):
    if idx.size == 0:
        return []
    return [r for r in np.split(idx, np.where(np.diff(idx) > 2)[0] + 1) if r.size]


def analyze_bar(img, s):
    """img: HxWx3 int16 RGB of the bar region. Returns (zone_top, zone_bot, hook_center) in region px."""
    h, w, _ = img.shape
    r, g, b = img[..., 0], img[..., 1], img[..., 2]
    k = float(s.get("ui_scale", 1.0) or 1.0)       # UI size vs. the 1920x1020 reference

    # zone: saturated yellow/green outline + fill. Two stages:
    #  1) strict colour (r > 70 rejects green lily pads / grass behind the bar, which have almost no red)
    #  2) fallback for faint/hazy zones: a wide band (>= 55% of the bar width) of green-tinted pixels
    zlo, zhi = int(24 * k), int(round(60 * k))

    def _pick(rows, ideal, cnt=None):
        # prefer a band with a full-width outline edge at its top and bottom (the zone box), then the usual height
        ideal *= k
        best, bkey = None, None
        for run in runs_of(rows):
            n = run.size
            if not zlo <= n <= zhi:
                continue
            edges = 0
            if cnt is not None:
                a0, a1 = int(run.min()), int(run.max())
                edges = int(cnt[a0:a0 + 4].max() >= 0.45 * w) + int(cnt[max(a1 - 3, 0):a1 + 1].max() >= 0.45 * w)
            key = (-edges, abs(n - ideal))
            if bkey is None or key < bkey:
                best, bkey = run, key
        return best

    m = (g > 90) & (g - b > s["zone_gb"]) & (r > 70)
    cnt = m.sum(1)
    best = _pick(np.where(cnt >= 2)[0], 36, cnt)
    if best is None:
        m2 = (g > 70) & (g - b > 12) & (r > 40) & (g >= r - 10)
        best = _pick(np.where(m2.sum(1) >= 0.55 * w)[0], 38)
    zone = (int(best.min()), int(best.max())) if best is not None else None

    # hook: bright, low-saturation square in the middle of the track
    mn = np.minimum(np.minimum(r, g), b)
    mx = np.maximum(np.maximum(r, g), b)
    hm = (mn > s["hook_min"]) & (mx - mn < 90)
    x0, x1 = int(w * 0.30), int(w * 0.70)
    hc = hm[:, x0:x1].sum(1)
    need = max(6, int((x1 - x0) * 0.25))
    hrows = np.where(hc >= need)[0]
    hook = None
    cand = [r_ for r_ in runs_of(hrows) if int(14 * k) <= r_.size <= int(round(32 * k))]
    if cand:
        # the hook is a small square in the middle; bright haze/sky behind the bar also fills the outer columns
        ow = max(1, int(w * 0.18))
        outer = np.concatenate([hm[:, :ow], hm[:, w - ow:]], axis=1)
        run = min(cand, key=lambda q: (outer[q.min():q.max() + 1].mean() > 0.5, abs(q.size - 22 * k)))
        hook = float((run.min() + run.max()) / 2)
    return zone, hook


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
    x1 = int(round(x + 270 * scale))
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
        cruns = _runs(cols, max(5, int(round(8 * scale))))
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
        crop = crop.astype(np.float32)
        if text_like(crop):
            return crop
    return None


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


# ===================== PERCENTAGE READER (the "NN%" above the Exit button) ==================
# Digits are matched against pictures cut from your recordings (no OCR needed). Works at any screen size because
# every glyph is scaled to the same height first.
DIGIT_B64 = {
 "5": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAAAyUlEQVR42mNgwAkYYQx5a0nGv0wMv+d9wVCjfefnz+/ff3yQgitmgTEkBb6eeMjA9BehCS7Fy/ir5h7jf4bPGFKMfP8ZTcx+X7z/H24gM0zKyondwNeC+80DDCkGebX7919yevlv/fwHXerXv90rj/+1Y7t1/jdWX7Le/r9YDMZhgosyMDAwMHxhYMbwF3fWo31fBJU1/p7+jC4llvqO4ZFEINuPY//RbZGYc/r3//8/dqXBzYO78NudL1w/3lyZse8LlihgRI8LAG8qSB61P3kfAAAAAElFTkSuQmCC",
 "2": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAAAzklEQVR42mNgwAkYYfR/XUlVxhuPbzL/hUmxQOn/siE2JkxH9r7+gKFbcf6HC6s3/v1fLsOOrovz74WF+0XEzYPX/8fQxivEyMCQ+vGRFSu6LobPDAwMDEwM3z9jaGJiZGBgZN32fyIfpieYGBgY9X59seNjxNTGwBB68VY9IwOGFCMjo9zet9PVGBiYMcMlYPOzNbxMDEwM6C5klEk3f75LkfXv5/v/0PQYb/8PAY8Y0XWJMT1h+MvIxPD1OdNfdGewMTKxMDIwMrLAdQEAGCE8VcJXTFsAAAAASUVORK5CYII=",
 "%": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAABOElEQVR42lWQO0iCYRRAz/38zRcRDqY9CASTDKmhEHGKBmkKWgpaIghaanBoqqkgaIskGkpoqK0pmgp0azGCtmgREcqsQBFKI/sarN886+Hee7gWAAx/wGtUAXqGiiACIADML5WVTqZF5DASqX0Lml9sN7ehWP5UkODjmvodajJS34VMzS59Rxce0ygAH6/wYnUTmkjV+NtmALyLAxx82hP58wZaROs/lauEOmyBXDk6njCCzsZzEQALQNU36pj071Z2ssnF9Vh8rFBsdQxuZi5XPAv56EDhanCutPUvEUB1ZU+ds++rSCGvzMIm8d5j3S0l9Ju3VQhAeOMgoz5woWyful3NuE6UeqgPG27fXdsla//9NqDOrpf3s9PKjAeM8fDek6Bz3qnOVPpDm58HAS1aAKW1ki/gBz5xXkxN3UOTAAAAAElFTkSuQmCC",
 "4": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAAAxUlEQVR42mNgwAkYkTncavqMRx78xqZObsW372XsMB4TkgxbSSgTBzcnKxYp9cS3N/8z/fuPKaXV/mPG638MTP8wpJgCTW+sY2VEuIsFZg+zXhFrzUWm/z/+o+tiFMwS2HWEkZmJGSbDwAyleRPy/i1T0PUQ+fbv3i9ULwms/vn/748f/////m6MZtfPfT84GBkY3bluPXuPFhBsHGw8PNx8R//1y6K78Bcjwy8GBoY//969R5diYGD8z8DAcI/nCSMRMQEAQyc+jo/I2zkAAAAASUVORK5CYII=",
 "7": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAAAq0lEQVR42mNgwAkYobSAO8////+ZGP++2/UDTYnsu9+/fv/+8/vnQXaYEAuU/riN+R8jo7jl1/l/0A1mYufi5OSN/LRSmBmbvczKV+4qwm1nYEKW81fb8gwhhQzkb73TRlKKrMtc5v5jJE0sCBmOKI4jP/9h1cWiz3DjHwM2KUZpmT9XfmOV+q/A8O8NA1YpNnlmhvfIUiyIYP5++ed3HFHAxMDAwMDICHc9AKgOL9MjLfffAAAAAElFTkSuQmCC",
 "1": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAAAq0lEQVR42nVQQQ7BABCc3TYhIuFCwqGIB3hADx7kD34hnuDmG57g4FIHCQ4NJ6TdjlNpbO1pdmd2drLA3woqOI5Ht0edqDFZn/eDOkaWOzKZijS98+VFHscVKiyBbVvzyIzIvWO3s7IkEqjbwp1ZDiisHHw0oBAECL8FkqL27bVyjUCBOkoABoHAG/b6OoTM2uk1+82+IMmCz40Pnx6gFhbpSfwPRQAg1A/1BtLZOBB12H7WAAAAAElFTkSuQmCC",
 "6": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAAAxUlEQVR42mNgwAkYEUxxFRmWN49u/MdUJJi+8+3H850ymDKiTX9fblt7/lkIE4aU3dPv/ZqiIVP5GNFlmFb8W8ODKsQCc44pwx4JHsavz75gmMf683/rpq+/73SKYBjI++v/vesXbv34GYEhxfH971ozJumNv48LwK2H0n8+/N9x5d+LHQwSDOhSf7f+8ZJn4VFifv4HJsUMU/LfWe3nD8NirvnHf2F4LPP6h39/7q7iZ0DXxcBw+Svj34cb+l7+xxMDMAAAHIlLxBtAS8gAAAAASUVORK5CYII=",
 "0": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAAAw0lEQVR42mNgwAkY4SxuWVW2909vYlNkO/fF5yt9cpgSzEp3/h7cevfXfClmDKma/48tRDM+vPNiQpcSOP+7i4GBY93fxXDbYWq45P6fYWD4f55BE0NKhPPPcwbGfy+YJP6hSzH++/+fkZH5D5JvYFKffjELMPxjFPz7HsPAjx8Z5RgY/ikzPcLQ9fUgW4gwp47Lt90YXub0/f4vx33+98u6mGHJ3Hftz78vd0JZEaEAD+bz31jenZ2/8j+OKGBkQnI8ACklQnFscjtXAAAAAElFTkSuQmCC",
 "3": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAAAu0lEQVR42mNgwAkY4SwFKVGGd8/vYFGi2XDy88cLUwwwpVgnfrm0YcvL/wclGNGlWMK2BPIKT/z/yZwZUx83AzNfzp+XRixw1XCpb6oKChmvdtzF4la2qX///N2mhDAPwWLREPzEIvL01k9sfuRWb3z/OQJTnIOBgZlZ5MqPBQzozhD0vXv7PaM4AxMrhpRE/fv5l7gjlL4cwDBPZv6TL///fbzXzY0RvEy8KebSDHeOLP7zByN4GTGiAgAq4DvR2D3NdwAAAABJRU5ErkJggg==",
 "9": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAAAuklEQVR42mNgwAkY4Sw+dQHGd3c+YFHDn3bi8+cT2cKYMky5v17u3/fodyMrhhT3k79tokLF3z5pYUhp/f0rysDAfORfHcIgKP2XgUGBmVHsDYMhI7ou9uv/d4b7Tfjw7zCGFGPq3W9/vtw8+f8gXIgFSv+f89Jb4s0aD9PnWL3PxMhx+F8FpjiPAQ8Tn8evD0aYUsFnkxzTrv9ayowZlpMe/Pz74/FmGYQQTBHj4W//315Z3/ScgRgAAImMQ8eLgaahAAAAAElFTkSuQmCC",
 "8": "iVBORw0KGgoAAAANSUhEUgAAABoAAAAQCAAAAAAtujB0AAAAxklEQVR42mNgwAkY4SwOLVH2n4/u/8BUw+Kz7uHne/PtGDGlrJ59ObL1yO+bUphyNb8u6/GZ3P3rBZdigjE+///BzfLo2Y+v/2EizDDGD3M9VRatiNN9vzAtC/z+////F+4Iq+AGyrj8vPTgD5ejEKbbl/ybImY76c2/XFZ0Ka5v/5QZGDhX/N/Pim4gLwujggAT2ysGXmZ0F/72kFb8wG+dybd61190E032vfzz/++DrXIMGP56fZLl+/vrazse44wEpBAEAOq2R5nBbNIXAAAAAElFTkSuQmCC"
}
_DIGITS = {}
GLYPH_H, GLYPH_W = 16, 26


def _digit_templates():
    if not _DIGITS:
        for ch, b in DIGIT_B64.items():
            _DIGITS[ch] = np.asarray(Image.open(io.BytesIO(base64.b64decode(b))).convert("L")).astype(np.float32) / 255.0
    return _DIGITS


def pct_region(exit_btn, k=1.0):
    """Screen box where the percentage is printed: centred above the Exit button (k = UI scale)."""
    l, t, w, h = exit_btn
    k = float(k or 1.0)
    cx = l + w / 2.0
    return (int(cx - 60 * k), int(t - 70 * k), int(120 * k), int(58 * k))


def _norm_glyph(g):
    h, w = g.shape
    nw = max(2, int(round(w * GLYPH_H / float(h))))
    im = Image.fromarray((np.clip(g, 0, 1) * 255).astype(np.uint8)).resize((nw, GLYPH_H), Image.LANCZOS)
    a = np.asarray(im).astype(np.float32) / 255.0
    canvas = np.zeros((GLYPH_H, GLYPH_W), np.float32)
    nw = min(nw, GLYPH_W)
    x0 = (GLYPH_W - nw) // 2
    canvas[:, x0:x0 + nw] = a[:, :nw]
    return canvas


def _ncc(a, b):
    a0, b0 = a - a.mean(), b - b.mean()
    return float((a0 * b0).sum()) / (float(np.sqrt((a0 * a0).sum() * (b0 * b0).sum())) + 1e-6)


def read_percent(rgb, min_score=0.6):
    """rgb = picture of the area above the Exit button. Returns the percentage (0..100) or None if unreadable."""
    m = rgb.max(2).astype(np.float32)
    bg, pk = np.percentile(m, 20), np.percentile(m, 99.7)
    if pk - bg < 60:
        return None
    n = np.clip((m - bg) / (pk - bg), 0, 1)
    mask = n > 0.5
    rows = np.where(mask.sum(1) >= 2)[0]
    rr = _runs(rows, 0)
    if not rr:
        return None
    band = max(rr, key=lambda r: mask[r].sum())
    r0, r1 = int(band.min()), int(band.max())
    if not (7 <= r1 - r0 + 1 <= 45):
        return None
    cols = np.where(mask[r0:r1 + 1].sum(0) >= 1)[0]
    glyphs = []
    for c in _runs(cols, 0):
        c0, c1 = int(c.min()), int(c.max())
        if c1 - c0 + 1 >= 2:
            glyphs.append(n[max(r0 - 1, 0):r1 + 2, max(c0 - 1, 0):c1 + 2])
    if not 2 <= len(glyphs) <= 4:
        return None
    T = _digit_templates()
    chars = []
    for g in glyphs:
        ng = _norm_glyph(g)
        sc, ch = max((_ncc(ng, t), c) for c, t in T.items())
        if sc < min_score:
            return None
        chars.append(ch)
    if chars[-1] != "%" or "%" in chars[:-1]:
        return None
    v = int("".join(chars[:-1]))
    return v if 0 <= v <= 100 else None


def exit_fraction(img):
    """Share of red 'Exit button' pixels in the exit region (0..1)."""
    red = (img[..., 0] > 100) & (img[..., 1] < 60) & (img[..., 2] < 60)
    return float(red.mean())


def exit_visible(img):
    return exit_fraction(img) > 0.2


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
        for key, color in (("bar", (255, 0, 255)), ("exit_btn", (255, 60, 60)), ("prompt_area", (0, 255, 255))):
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


# ---- auto-locate: finds the Exit button, then places/verifies the other regions around it ----
REF_EXIT = (908, 970, 104, 35)          # Exit button in my 1920x1020 reference recording
REF_BAR = (1400, 258, 80, 444)
REF_PROMPT = (250, 80, 1450, 800)


def find_exit_button(img):
    """img: HxWx3 RGB full screenshot. Returns (l, t, w, h) of the red Exit button or None."""
    img = img.astype(np.int16)
    H, W, _ = img.shape
    y0 = int(H * 0.55)
    sub = img[y0:]
    red = (sub[..., 0] > 100) & (sub[..., 1] < 60) & (sub[..., 2] < 60) & (sub[..., 0] - sub[..., 1] > 70)
    B = 6
    h2, w2 = red.shape[0] // B, red.shape[1] // B
    blocks = red[:h2 * B, :w2 * B].reshape(h2, B, w2, B).sum(axis=(1, 3)) >= B * B * 0.35
    seen = np.zeros_like(blocks)
    best = None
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
        bw = (max(xs) - min(xs) + 1) * B
        bh = (max(ys) - min(ys) + 1) * B
        if 36 <= bw <= 260 and 14 <= bh <= 110 and 1.6 <= bw / bh <= 5.5 and len(cells) >= 6:
            if best is None or len(cells) > best[0]:
                best = (len(cells), min(xs) * B, min(ys) * B + y0, bw, bh)
    if best is None:
        return None
    _, l, t, w, h = best
    pad = B
    l0, t0 = max(l - pad, 0), max(t - pad, 0)
    r = img[t0:t + h + pad, l0:l + w + pad]
    m = (r[..., 0] > 100) & (r[..., 1] < 60) & (r[..., 2] < 60) & (r[..., 0] - r[..., 1] > 70)
    ys, xs = np.nonzero(m)
    return (int(l0 + xs.min()), int(t0 + ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))


def locate_regions(img, s, strict=True, wide=True):
    """Returns (regions_dict, note) or (None, reason). Coordinates are relative to img.
    Works at any screen size / UI scale: the Exit button's width gives the scale, the bar is then searched
    near its expected spot and, if needed (strict mode), across the whole screen.
    strict=False: if the zone cannot be verified, still place the regions from the Exit-button offset."""
    ex = find_exit_button(img)
    if ex is None:
        return None, "Exit button not found on screen yet (is the minigame showing?)"
    k = ex[2] / float(REF_EXIT[2])
    if not 0.4 <= k <= 2.6:
        return None, ("The red button found is %d px wide, which doesn't look like the Exit button. "
                      "Use the manual Select buttons." % ex[2])
    sk = dict(s)
    sk["ui_scale"] = k
    H, W = img.shape[:2]
    bw, bh = max(20, int(round(REF_BAR[2] * k))), max(60, int(round(REF_BAR[3] * k)))
    # expected bar position: the reference offset from the Exit button, scaled
    el = ex[0] + (REF_BAR[0] - REF_EXIT[0]) * k
    et = ex[1] + (REF_BAR[1] - REF_EXIT[1]) * k

    def search(xs, ys):
        best = None
        for t in ys:
            for l in xs:
                if l < 0 or t < 0 or l + bw > W or t + bh > H:
                    continue
                zone, hook = analyze_bar(img[t:t + bh, l:l + bw].astype(np.int16), sk)
                if zone is None:
                    continue
                score = (0 if hook is not None else 50) + (abs(l - el) + abs(t - et)) / max(k, 0.5)
                if best is None or score < best[0]:
                    best = (score, l, t, zone)
        return best

    st = max(3, int(6 * k))
    near = int(36 * k)
    best = search(range(int(el) - near, int(el) + near + 1, st), range(int(et) - near, int(et) + near + 1, st))
    if best is None and strict and wide:
        # the UI may not keep the same layout on this screen: look across the whole screen (takes ~1-2 s)
        step = max(4, int(8 * k))
        best = search(range(0, W - bw, step), range(max(0, int(et) - int(160 * k)), min(H - bh, int(et) + int(160 * k)) + 1,
                                                    max(6, int(12 * k))))
    if best is None and strict:
        return None, "Found the Exit button but could not see the colored zone where the bar should be"
    if best is None:
        l = int(max(0, min(el, W - bw)))
        t = int(max(0, min(et, H - bh)))
    else:
        _, l, t, zone = best
        x0 = max(l - int(20 * k), 0)
        crop = img[t + zone[0]:t + zone[1] + 1, x0:l + bw + int(20 * k)].astype(np.int16)
        m = (crop[..., 1] > 90) & (crop[..., 1] - crop[..., 2] > s["zone_gb"]) & (crop[..., 0] > 70)
        cols = np.nonzero(m.sum(axis=0) >= max(2, 0.4 * (zone[1] - zone[0] + 1)))[0]   # zone sides span its height
        if cols.size and cols.max() - cols.min() >= 0.5 * bw:      # only trust a clearly visible zone box
            l = int(round(x0 + (cols.min() + cols.max()) / 2 - bw / 2))
        l = max(0, min(l, W - bw))
    inner = [ex[0] + int(ex[2] * 0.15), ex[1] + int(ex[3] * 0.2), int(ex[2] * 0.7), int(ex[3] * 0.6)]
    # prompt search box: the reference box scaled around the Exit button, clipped to the screen
    pl = int(max(0, ex[0] + (REF_PROMPT[0] - REF_EXIT[0]) * k))
    pt = int(max(0, ex[1] + (REF_PROMPT[1] - REF_EXIT[1]) * k))
    prompt = [pl, pt, max(150, min(int(REF_PROMPT[2] * k), W - pl)), max(60, min(int(REF_PROMPT[3] * k), H - pt))]
    note = "Locked on (UI scale %.2f" % k + (", bar found by a wide search)" if best is not None and
                                             (abs(l - el) > near + 20 * k or abs(t - et) > near) else ")")
    return {"bar": [int(l), int(t), bw, bh], "exit_btn": inner, "prompt_area": prompt, "ui_scale": round(k, 3)}, note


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
        if down and not self.mouse_down:
            pydirectinput.mouseDown()
        elif not down and self.mouse_down:
            pydirectinput.mouseUp()
        self.mouse_down = down

    def release_all(self):
        self.set_mouse(False)
        try:
            pydirectinput.keyUp("t")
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
        """Once per session, at the first minigame: if the Exit button's size shows a different UI scale
        than the settings (other screen size / window size), re-anchor everything to it."""
        if getattr(self, "scale_checked", False):
            return
        self.scale_checked = True
        try:
            mon = sct.monitors[0]
            img = np.ascontiguousarray(np.asarray(sct.grab(mon))[:, :, :3][:, :, ::-1])
            ex = find_exit_button(img)
        except Exception:
            return
        if ex is None:
            return
        k = ex[2] / float(REF_EXIT[2])
        if abs(k - float(self.s.get("ui_scale", 1.0) or 1.0)) > 0.08 and 0.4 <= k <= 2.6:
            self.s["ui_scale"] = round(k, 3)           # sizes used by the bar / percentage / prompt readers
            self.relocated += 1                        # so the GUI saves the new scale after the session
            zone, hook = analyze_bar(self.grab(sct, self.s["bar"]), self.s)
            if zone is None and hook is None:          # the saved bar region doesn't fit this screen: re-anchor
                self.relocate(sct)

    REGION_KEYS = ("bar", "exit_btn", "prompt_area", "ui_scale")

    def regions_snapshot(self):
        return {k: (list(self.s[k]) if isinstance(self.s.get(k), list) else self.s.get(k)) for k in self.REGION_KEYS}

    def restore_regions(self, snap):
        for k, v in snap.items():
            self.s[k] = list(v) if isinstance(v, list) else v

    def relocate(self, sct, strict=False):
        """Search the whole screen for the Exit button and re-anchor bar/exit/prompt regions to it.
        strict=True: only when the bar's zone is really visible next to it (used while waiting for a bite, so a
        random red thing on screen is not taken for the Exit button)."""
        try:
            mon = sct.monitors[0]
            img = np.ascontiguousarray(np.asarray(sct.grab(mon))[:, :, :3][:, :, ::-1])
            res, note = locate_regions(img, self.s, strict=strict, wide=False)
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
        r = min(mon["left"] + mon["width"], int(x + 300 * scale) + 20)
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

    def read_pct(self, sct):
        """The real percentage the game shows above the Exit button (None if it can't be read right now)."""
        try:
            mon = sct.monitors[0]
            l, t, w, h = pct_region(self.s["exit_btn"], self.s.get("ui_scale", 1.0))
            r, b = min(l + w, mon["left"] + mon["width"]), min(t + h, mon["top"] + mon["height"])
            l, t = max(l, mon["left"]), max(t, mon["top"])
            if r - l < 40 or b - t < 12:
                return None
            return read_percent(self.grab(sct, (l, t, r - l, b - t), np.uint8))
        except Exception:
            return None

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
        """A quick double-check before reeling: the Exit button AND (the percentage or the bar) must be on screen in
        2 of 3 looks. Stops false starts when the camera has moved and something else sits in the saved regions."""
        hits = 0
        for i in range(3):
            ex = exit_fraction(self.grab(sct, self.s["exit_btn"])) > 0.2
            pct = self.read_pct(sct) is not None
            zone, hook = analyze_bar(self.grab(sct, self.s["bar"]), self.s)
            bar_ok = zone is not None and hook is not None
            if self.false_start:                       # just fooled once: now insist on the game's percentage
                ok = pct and (ex or bar_ok)
            else:
                ok = (pct and (ex or zone is not None or hook is not None)) or (ex and bar_ok)
            if ok:
                hits += 1
                if hits >= 2:
                    return True
            elif i >= 1 and hits == 0:
                return False
            time.sleep(0.05)
        return False

    def wait_for_bite(self, sct, end):
        """Waits for the minigame. Returns 'seen', 'timeout', 'end' or 'stop'."""
        s = self.s
        self.state = "Waiting for bite"
        t_wait = time.time()
        last_scan = 0.0
        while not self.stop.is_set() and time.time() - t_wait < s["bar_timeout"]:
            if end and time.time() >= end:
                return "end"
            if self.no_catch_timeout():
                return "stop"
            if self.minigame_active(sct) and self.confirm_minigame(sct):
                return "seen"
            # not at the saved position - look for the Exit button + bar anywhere on screen
            if time.time() - last_scan > (1.2 if s.get("low_power") else 0.4):
                last_scan = time.time()
                snap = self.regions_snapshot()
                if self.relocate(sct, strict=True):
                    if self.confirm_minigame(sct):
                        return "seen"
                    self.restore_regions(snap)          # it was something else: keep the old regions
                    self.relocated = max(0, self.relocated - 1)
            self.info = "Waiting %ds | scanning the whole screen for the minigame" % (time.time() - t_wait)
            time.sleep(0.03)
        return "stop" if self.stop.is_set() else "timeout"

    def minigame_active(self, sct):
        frac = exit_fraction(self.grab(sct, self.s["exit_btn"]))
        self.last_exit_frac = frac
        if frac > 0.2:
            return True
        # fallback: Exit button not recognised, but the bar's zone AND hook are visible
        zone, hook = analyze_bar(self.grab(sct, self.s["bar"]), self.s)
        return zone is not None and hook is not None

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

    def minigame(self, sct):
        s = self.s
        err = float(s["error_level"])
        hook_h, zone_h = deque(), deque()
        start = last = time.time()
        pct = float(s["start_pct"])
        miss_run = 0.0
        offset, offset_until = 0.0, 0.0
        lapse_until, lapse_up = 0.0, False
        gone_since = None
        last_tap = 0.0
        need_up = False
        period_start, cur_period = start, s["pulse_period"]
        fail_since, fail_saved, last_reloc = None, False, 0.0
        mg_log = []                    # one row per loop, saved as a CSV in assets/debug (to diagnose a lost minigame)
        real_h = deque()               # (time, real %, inside?) for the "detection disagrees with the game" check
        warned = False
        self.real_pct = None
        self.warning = ""
        stuck_t, stuck_y, stuck_n = None, 0.0, 0     # 'holding but the hook never rises' watchdog
        lp = bool(s.get("low_power"))
        loop_period = 1.0 / (35 if lp else 60)      # checks per second (the game rarely shows more new frames)
        exit_every, pct_every = (0.25, 0.2) if lp else (0.15, 0.1)
        exit_t = pct_t = 0.0
        exit_ok = True
        prev_img, last_zh = None, (None, None)
        frame_t, frame_gap = start, 1 / 60.0       # when the current bar picture appeared / avg time between new ones
        self.game_fps = None

        self.check_scale(sct)
        self.false_start = False
        ever_exit = ever_pct = False
        bar_frames = 0
        while not self.stop.is_set():
            now = time.time()
            dt = now - last
            last = now
            if now - start > s["minigame_timeout"]:
                break
            if not self.focus_ok():
                self.set_mouse(False)
                self.state = "PAUSED - click on the game window"
                self.info = "Window in front is '%s'" % self.fg_title
                time.sleep(0.1)
                continue
            self.state = "Reeling"
            next_edge = None

            # minigame over when the Exit button disappears (checked a few times per second, not every loop)
            if gone_since is not None or fail_since is not None or now - exit_t >= exit_every:
                exit_t = now
                exit_ok = self.minigame_active(sct)
            if not exit_ok:
                gone_since = gone_since or now
                if now - gone_since > s["bar_gone"]:
                    break
                time.sleep(0.02)
                continue
            gone_since = None

            # only analyse the bar when the game drew a new frame (a lagging game repeats the same picture;
            # treating repeats as "the hook stopped" would wreck the speed estimate)
            img = self.grab(sct, s["bar"])
            fresh = prev_img is None or img.shape != prev_img.shape or not np.array_equal(img, prev_img)
            if fresh:
                if prev_img is not None:
                    frame_gap = 0.85 * frame_gap + 0.15 * min(now - frame_t, 0.5)
                    self.game_fps = 1.0 / max(frame_gap, 1e-3)
                frame_t, prev_img = now, img
                last_zh = analyze_bar(img, s)
            zone, hook = last_zh
            if self.last_exit_frac > 0.2:
                ever_exit = True
            if self.real_pct is not None:
                ever_pct = True
            elif zone is None or hook is None:
                if now - pct_t >= pct_every:           # (the normal reading below is skipped while the bar is lost)
                    pct_t = now
                    v = self.read_pct(sct)
                    if v is not None:
                        ever_pct = True
                        self.real_pct = v
            if fresh and zone is not None and hook is not None:
                bar_frames += 1
            if now - start > 3.0 and not ever_pct and not (ever_exit and bar_frames >= 10):
                # no percentage for 3 s and no Exit button + bar either: whatever we saw was not the minigame
                self.false_start = True
                break
            if zone is None or hook is None:
                fail_since = fail_since or now
                bad = now - fail_since
                if bad > 1.2 and now - last_reloc > 1.5:
                    last_reloc = now
                    self.relocate(sct)           # the game may be somewhere else on screen (slow: full-screen search)
                # the hook starts at the bottom of the track. If only the hook is missing, lift it into view; if only
                # the zone is missing (it fades in while it already rushes upwards), start lifting right away
                blind = ((zone is not None and hook is None and now - start < 2.0) or
                         (hook is not None and zone is None and now - start < 1.5))
                self.set_mouse(blind)
                mg_log.append((round(now - start, 3), hook, None if zone is None else zone[0],
                               None if zone is None else zone[1], self.real_pct, int(self.mouse_down), "blind"))
                self.info = ("Hook not visible yet - holding the button to lift it" if blind else
                             "Can't see the %s - NOT clicking (check bar region / F8)" % (
                                 "zone and hook" if zone is None and hook is None else ("zone" if zone is None else "hook")))
                if not fail_saved and bad > 2.0:
                    self.debug(sct, "bar_not_detected")
                    fail_saved = True
                time.sleep(0.008)
                continue
            fail_since = None
            ztop, zbot = zone
            zc = (ztop + zbot) / 2
            half = max((zbot - ztop) / 2, 1)
            # the game's meter counts any overlap between hook (~23px tall) and zone
            k_ui = float(s.get("ui_scale", 1.0) or 1.0)
            inside = (hook + 11 * k_ui >= ztop) and (hook - 11 * k_ui <= zbot)

            # estimated percentage (pessimistic model of the game's meter)
            if inside:
                pct = min(100.0, pct + s["fill_rate"] * dt)
                miss_run = 0.0
            else:
                pct = max(0.0, pct - s["drain_rate"] * dt)
                miss_run += dt
            real = None
            if now - pct_t >= pct_every:
                pct_t = now
                real = self.read_pct(sct)
            if real is not None:                       # the game's own number beats the estimate
                pct = float(real)
                self.real_pct = real
                real_h.append((now, real, inside))
                while real_h and real_h[0][0] < now - 1.2:
                    real_h.popleft()
                if (not warned and len(real_h) >= 6 and now - real_h[0][0] > 1.0 and all(x[2] for x in real_h)
                        and real_h[-1][1] <= real_h[0][1] - 4):
                    warned = True                      # we think we're in the zone but the game says we are not
                    self.warning = ("The game's % is falling although the macro sees the hook inside the zone - "
                                    "the bar/zone detection is probably off. Press F9 to check the regions.")
                    self.debug(sct, "pct_falls_but_inside")
            self.est_pct = pct
            rescue = pct < s["safe_floor"] + 10        # low: stop all human-error behaviour, track as tightly as possible
            safe = pct >= s["safe_floor"] + 10 and miss_run == 0

            # histories (time the picture appeared, value) for velocity estimates - new frames only
            if fresh:
                hook_h.append((frame_t, hook))
                zone_h.append((frame_t, zc))
            while hook_h and hook_h[0][0] < now - 0.6:
                hook_h.popleft()
            while zone_h and zone_h[0][0] < now - 0.6:
                zone_h.popleft()

            # watchdog: the button is held, the hook is below the zone, yet it does not move -> the game is not
            # receiving the press (window lost the mouse after a menu/chat click, press eaten by a refocus ...). Re-press.
            if self.mouse_down and hook > zc + 10 * k_ui:
                if stuck_t is None or abs(hook - stuck_y) > 4 * k_ui:
                    stuck_t, stuck_y = now, hook
                elif now - stuck_t > 0.8:
                    try:
                        pydirectinput.mouseUp()
                        time.sleep(0.05)
                        pydirectinput.mouseDown()
                    except Exception:
                        pass
                    stuck_t = now
                    stuck_n += 1
                    if stuck_n >= 2:
                        self.warning = ("The hook is not rising although the macro holds the mouse button - the game is not "
                                        "receiving the click. Click once inside the game window (and close chat/menus), "
                                        "then check that the 'Only act while...' title matches.")
            else:
                stuck_t = None

            # simulated reaction delay: act on an older observation
            react = max(0.0, random.gauss(0.03 + 0.01 * err, 0.012)) if err > 0 else 0.0
            old = self.past(hook_h, now, react)
            y = old[1] if old else hook

            ph = self.past(hook_h, frame_t, 0.08)
            pz = self.past(zone_h, frame_t, 0.08)
            vh = (hook - ph[1]) / (frame_t - ph[0]) if ph and frame_t > ph[0] else 0.0   # px/s, + = moving down
            vz = (zc - pz[1]) / (frame_t - pz[0]) if pz and frame_t > pz[0] else 0.0
            # look further ahead when the game lags: the picture is older and the next one comes later
            lead = s["lead"] + (now - frame_t) + 0.5 * max(0.0, frame_gap - 1 / 60.0)

            # aim point wanders inside the zone
            if err > 0 and now >= offset_until and not rescue:
                offset = max(-0.55 * half, min(0.55 * half, random.gauss(0, half * 0.07 * err)))
                offset_until = now + random.uniform(0.4, 1.2)
            target = zc + vz * lead + (offset if (err > 0 and not rescue) else 0.0)

            # lapses: only while the estimated percentage is comfortably high
            if err > 0 and now >= lapse_until and safe and random.random() < (0.05 * err) * dt:
                lapse_until = now + random.uniform(0.15, 0.25 + 0.05 * err)
                lapse_up = random.random() < 0.5
            if rescue or miss_run > s["max_miss_run"] * 0.6:
                lapse_until = 0.0
                offset = 0.0

            predicted = y + vh * lead
            if now < lapse_until:
                need_up = lapse_up
                duty = 0.85 if lapse_up else 0.05
            else:
                need_up = predicted > target + s["deadband"] * k_ui
                duty = min(1.0, max(0.0, s["hover"] + s["kp"] / k_ui * (1.6 if rescue else 1.0) * (predicted - target)))

            if s["mode"] == "pulse":
                # PWM-style clicking: each cycle, press for `duty` of the period
                if now - period_start >= cur_period:
                    period_start = now
                    cur_period = s["pulse_period"] * (random.uniform(0.85, 1.2) if err > 0 else 1.0)
                on_time = duty * cur_period
                off_time = cur_period - on_time
                if on_time < 0.015:
                    want = False
                elif off_time < 0.015:
                    want = True
                else:
                    want = (now - period_start) < on_time
                self.set_mouse(want)
                # next moment the button must change (clicks stay precise even with fewer checks per second)
                next_edge = period_start + (on_time if want and off_time >= 0.015 else cur_period)
            elif s["mode"] == "hold":
                self.set_mouse(need_up)
            elif need_up and now - last_tap >= s["tap_interval"] * (random.uniform(0.9, 1.3) if err > 0 else 1):
                pydirectinput.click()
                last_tap = now

            if fresh:
                mg_log.append((round(now - start, 3), round(hook, 1), ztop, zbot, self.real_pct, int(self.mouse_down),
                               round(duty, 2)))
            fps_txt = ""
            if self.game_fps is not None and self.game_fps < 25:
                fps_txt = " | game lagging (~%d fps)" % self.game_fps
            self.info = "%s | zone OK, hook OK | %s %d%%" % (
                ("game %d%%" % self.real_pct) if self.real_pct is not None else "est %d%%" % pct,"click duty" if s["mode"] == "pulse" else "mouse",
                                                          int(duty * 100) if s["mode"] == "pulse" else (100 if need_up else 0))
            self.info += fps_txt
            # pace the loop: about loop_period per check, but wake up early for the next click edge
            wait = loop_period - (time.time() - now)
            if next_edge is not None:
                wait = min(wait, next_edge - time.time())
            time.sleep(max(0.002, wait) + (random.uniform(0.0, 0.003) if err > 0 else 0.0))

        self.set_mouse(False)
        self.est_pct = None
        self.save_minigame_log(mg_log)

    def save_minigame_log(self, rows):
        """Writes assets/debug/minigame_*.csv: time, hook y, zone top/bottom, real %, mouse down, duty."""
        if len(rows) < 5:
            return
        try:
            os.makedirs(DEBUG_DIR, exist_ok=True)
            path = os.path.join(DEBUG_DIR, "minigame_" + time.strftime("%Y%m%d_%H%M%S") + ".csv")
            with open(path, "w") as f:
                f.write("t,hook,zone_top,zone_bottom,game_pct,mouse_down,duty\n")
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
        low = lp is not None and lp <= s["fail_pct"]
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
                self.state, self.info = "Minigame failed", "The percentage dropped to %d%% - the fish got away" % lp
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
            if self.last_exit_frac <= 0.2:
                self.relocate(sct)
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
                        if self.last_exit_frac <= 0.2:
                            self.relocate(sct)           # seen only via the fallback: snap the regions to the real position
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

                    lp = self.real_pct                 # last percentage the game showed
                    low = lp is not None and lp <= s["fail_pct"]
                    if low:                            # low % at the end: a fail, unless an item prompt shows up anyway
                        self.state = "Checking the result"
                        self.wait(0.4)
                        sc_, box_, _ = self.scan_prompt(sct)
                        low = not (box_ and sc_ >= s["match_thresh"])
                    if low:
                        self.fails += 1                # the percentage ran out: the fish got away, nothing to collect
                        self.last_item = "(minigame failed)"
                        self.state = "Minigame failed"
                        self.info = "The percentage dropped to %d%% - the fish got away" % lp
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
    """F9: full-screen, see-through, click-through view of where the macro is looking (bar, Exit button, prompt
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
        self.box(s["prompt_area"], "#00e5ff", "PROMPT SEARCH AREA (looks for 'Collect' here)", dash=(6, 4))
        self.box(s["bar"], "#ff40ff", "BAR AREA")
        self.box(s["exit_btn"], "#ff3030", "EXIT BUTTON")
        shown = None
        try:
            with mss.mss() as sct:
                pl, pt, pw, ph = pct_region(s["exit_btn"], s.get("ui_scale", 1.0))
                a = np.asarray(sct.grab({"left": max(pl, 0), "top": max(pt, 0), "width": pw, "height": ph}))
                shown = read_percent(np.ascontiguousarray(a[:, :, :3][:, :, ::-1]))
        except Exception:
            pass
        self.box(pct_region(s["exit_btn"], s.get("ui_scale", 1.0)), "#ffffff", "PERCENTAGE read here: " + ("%d%%" % shown if shown is not None else "can't read"),
                 dash=(2, 3), width=1)
        try:                                               # what the macro sees inside the bar right now
            with mss.mss() as sct:
                l, t, w, h = s["bar"]
                a = np.asarray(sct.grab({"left": int(l), "top": int(t), "width": int(w), "height": int(h)}))
                img = np.ascontiguousarray(a[:, :, :3][:, :, ::-1]).astype(np.int16)
            zone, hook = analyze_bar(img, s)
            if zone:
                cv.create_rectangle(l, t + zone[0], l + w, t + zone[1], outline="#ffee00", width=2)
                cv.create_text(l + w + 6, t + (zone[0] + zone[1]) / 2, text="zone", fill="#ffee00", anchor="w")
            if hook is not None:
                cv.create_line(l, t + hook, l + w, t + hook, fill="#40ff40", width=3)
                cv.create_text(l + w + 6, t + hook, text="hook", fill="#40ff40", anchor="w")
        except Exception:
            pass
        lb = getattr(engine, "last_box", None) if engine else None
        if lb and time.time() - lb[5] < 4.0:
            x, y, w, h, sc = lb[:5]
            self.box((x, y, w, h), "#80ff00", "'Collect' found (size x%.2f)" % sc, width=3)
            self.box((x - 8 * sc, y - 26 * sc, 278 * sc, 26.5 * sc), "#ffa000", "ITEM NAME is read here", dash=(3, 3))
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
        "reel": ("Reeling minigame", [
            ("bar_gone", "Exit button gone after (s)"),
            ("fail_pct", "FAIL if last % was at or below"),
            ("lead", "Hook look-ahead (s)"),
            ("pulse_period", "Pulse period (s)"),
            ("kp", "Pulse gain per px"),
            ("hover", "Pulse hover duty (0-1)"),
            ("deadband", "Deadband (px, hold/tap)"),
            ("tap_interval", "Tap interval (s, tap)"),
            ("zone_gb", "Zone color threshold"),
            ("hook_min", "Hook brightness min"),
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
                self.cfg.update(json.load(open(CONFIG_PATH)))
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
        ttk.Button(d, text="Select bar region", command=lambda: self.select("bar")).grid(row=1, column=1, **pad)
        self.exit_lbl = ttk.Label(d)
        self.exit_lbl.grid(row=2, column=0, sticky="w", **pad)
        ttk.Button(d, text="Select Exit button", command=lambda: self.select("exit_btn")).grid(row=2, column=1, **pad)
        self.prompt_lbl = ttk.Label(d)
        self.prompt_lbl.grid(row=3, column=0, sticky="w", **pad)
        ttk.Button(d, text="Select prompt search area", command=lambda: self.select("prompt_area")).grid(
            row=3, column=1, **pad)
        ttk.Button(d, text="Capture 'Collect' text", command=lambda: self.select("collect_tpl")).grid(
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
        ttk.Combobox(fr, textvariable=self.vars["mode"], values=["pulse", "hold", "tap"], width=8,
                     state="readonly").grid(row=0, column=1, **pad)
        numeric(fr, fields, start=1)

        b = ttk.LabelFrame(right, text="Human error")
        b.pack(fill="x", **pad)
        ttk.Label(b, text="Error level (0 = perfect, 10 = sloppy)").grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        self.vars["error_level"] = tk.DoubleVar(value=self.cfg["error_level"])
        ttk.Scale(b, from_=0, to=10, variable=self.vars["error_level"], length=180).grid(row=1, column=0, **pad)
        self.err_lbl = ttk.Label(b, text=f"{self.cfg['error_level']:.1f}")
        self.err_lbl.grid(row=1, column=1, **pad)
        self.vars["error_level"].trace_add(
            "write", lambda *a: self.err_lbl.config(text=f"{self.vars['error_level'].get():.1f}"))
        for i, (key, name) in enumerate([
            ("safe_floor", "Keep est. percentage above (%)"),
            ("max_miss_run", "Max continuous miss (s)"),
            ("start_pct", "Assumed starting %"),
        ]):
            ttk.Label(b, text=name).grid(row=i + 2, column=0, sticky="w", **pad)
            self.vars[key] = tk.StringVar(value=str(self.cfg[key]))
            ttk.Entry(b, textvariable=self.vars[key], width=6).grid(row=i + 2, column=1, **pad)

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
        self.bar_lbl.config(text="Bar: x={} y={} w={} h={}".format(*self.cfg["bar"]))
        self.exit_lbl.config(text="Exit: x={} y={} w={} h={}".format(*self.cfg["exit_btn"]))
        self.prompt_lbl.config(text="Prompt area: x={} y={} w={} h={}".format(*self.cfg["prompt_area"]))

    def collect(self):
        s = dict(self.cfg)
        try:
            for key, _ in self.NUM_FIELDS:
                s[key] = float(self.vars[key].get())
            for key in ("run_minutes", "no_catch_minutes", "safe_floor", "max_miss_run", "start_pct", "start_delay"):
                s[key] = float(self.vars[key].get())
        except ValueError:
            messagebox.showerror("Invalid value", "One of the numeric fields isn't a number.")
            return None
        s["error_level"] = float(self.vars["error_level"].get())
        s["mode"] = self.vars["mode"].get()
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
        self.loc_msg = "Switch to the game, cast a line yourself, and wait for the minigame bar to appear."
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
                    self.loc_msg = "Cast a line and wait for the minigame bar  (%ds left)\n%s" % (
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
            "bar": "Drag a box around the vertical bar, centered, with a little margin (Esc = cancel)",
            "exit_btn": "Drag a small box INSIDE the red Exit button (Esc = cancel)",
            "prompt_area": "Drag a LARGE box around the whole area where the T prompt can appear (Esc = cancel)",
            "collect_tpl": "With the T prompt on screen, drag a tight box around the word 'Collect' (Esc = cancel)",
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
                    self.cfg[key] = [l, t, w, h]
                    if key in ("bar", "exit_btn"):
                        self.cfg["sel_" + key] = True
                        if self.cfg.get("sel_bar") and self.cfg.get("sel_exit_btn"):
                            self.cfg["calibrated"] = True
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
        messagebox.showinfo("Saved", "Saved your own 'Collect' template (it works at any size).\n"
                                     "It is used the next time you press Start.\n\n"
                                     "To go back to the built-in one, delete assets/collect_template.png "
                                     "next to the program.")

    def test_detection(self):
        s = self.collect()
        if not s:
            return
        e = Engine(s, self.inv)
        with mss.mss() as sct:
            img = e.grab(sct, s["bar"])
            exit_frac = exit_fraction(e.grab(sct, s["exit_btn"]))
            exit_ok = exit_frac > 0.2
            shot_path = save_debug_image(sct, s, "test")
        zone, hook = analyze_bar(img, s)
        with mss.mss() as sct:
            pscore, pbox, pscale = e.scan_prompt(sct)
            crop = e.read_name(sct, pbox, pscale) if (pbox and pscore >= s["match_thresh"]) else None
        ppos = None if pbox is None else (pbox[0], pbox[1])
        try:
            pl, pt, pw, ph = pct_region(s["exit_btn"], s.get("ui_scale", 1.0))
            with mss.mss() as sct2:
                pimg = e.grab(sct2, (max(pl, 0), max(pt, 0), pw, ph), np.uint8)
            pval = read_percent(pimg)
        except Exception:
            pval = None
        pct_line = "Percentage above Exit: " + ("%d%% (read OK)" % pval if pval is not None else
                                               "not readable (only visible during the minigame)")
        if crop is None:
            name_line = "Item name: (prompt not on screen or name not readable)"
        else:
            nm, nsc = self.inv.identify(crop, s["name_thresh"])
            name_line = ("Item name: %s (match %.2f)" % (nm, nsc)) if nm else (
                "Item name: not in your list yet (best match %.2f) - it would be added as Unknown" % nsc)
        dbg = Image.fromarray(img.astype(np.uint8))
        dr = ImageDraw.Draw(dbg)
        if zone:
            dr.rectangle([0, zone[0], dbg.width - 1, zone[1]], outline=(255, 0, 255))
        if hook is not None:
            dr.line([0, hook, dbg.width, hook], fill=(0, 255, 255))
        os.makedirs(DEBUG_DIR, exist_ok=True)
        path = os.path.join(DEBUG_DIR, "detection_test.png")
        dbg.resize((dbg.width * 2, dbg.height * 2)).save(path)
        messagebox.showinfo(
            "Detection test",
            f"Exit button: {'visible' if exit_ok else 'NOT visible'} (red level {exit_frac:.2f}, needs > 0.20)\n"
            f"Zone: {'NOT found' if not zone else f'found (y {zone[0]}-{zone[1]})'}\n"
            f"Hook: {'NOT found' if hook is None else f'found (y {hook:.0f})'}\n"
            f"T prompt 'Collect' best match: {pscore:.2f} at {ppos} "
            f"({'FOUND' if pscore >= s['match_thresh'] else 'not found'}; typical when the prompt is on screen: 0.75-0.95)\n\n"
            f"{pct_line}\n{name_line}\n\n"
            f"Saved {path}\nmagenta = zone, cyan line = hook.\n"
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
                    messagebox.showinfo("Locked on", note + "\n\nBar: %s\nExit: %s\nPrompt area: %s\n\n"
                                        "Settings saved. You can press Start now." % (
                                            res["bar"], res["exit_btn"], res["prompt_area"]))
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
                        self.cfg[k] = list(e.s[k])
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