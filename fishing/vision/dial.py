"""The reeling dial: needle, green zone, progress dots, A/D key prompts and the bite '!' icon."""
from collections import deque

import numpy as np


def runs_of(idx):
    if idx.size == 0:
        return []
    return [r for r in np.split(idx, np.where(np.diff(idx) > 2)[0] + 1) if r.size]


# ---- the reeling dial (measured from a 1920x1020 recording, UI scale 1) ----
# A round dial with a ring of ticks. A GREEN arc of ticks near the top is the safe zone; a white NEEDLE moves along
# the ring. Holding left-click moves the needle clockwise (right); letting go, it falls back counter-clockwise (left).
# Yellow dots on an inner ring fill up clockwise while the needle stays in the green: all dots = caught.
# Needle at the end of the ring = "The line snapped". Sometimes an A or D key cap lights up beside the dial: tap it.
# An arrow above the dial shows what the fish does: white "vv" = pulling left, red-glowing "^^" = surging right fast.
REF_DIAL = (1502, 551)       # dial centre in the reference recording
REF_R = 147.0                # radius of the ring of ticks (middle of the ticks)
DIAL_HALF = 172              # the "bar" setting = a square of 2*DIAL_HALF around the dial centre
KEY_DX, KEY_DY = 256, -2     # A key cap left of the centre, D key cap right of it
ARROW_DY = -312              # the fish arrow above the dial (centre of it, from the dial centre)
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


def arrow_box(region, k=1.0):
    """Screen box around the fish arrow above the dial."""
    cx, cy = dial_center(region)
    k = float(k or 1.0)
    return (int(round(cx - 60 * k)), int(round(cy + (ARROW_DY - 45) * k)), int(round(120 * k)), int(round(90 * k)))


def surge_glow(img):
    """img: RGB of the arrow box. Share of red pixels (the red glow behind the "^^" surge arrow).
    The water is blue, so red = redder than blue AND than green (a resting fish "Zz" has a GREEN glow)."""
    img = img.astype(np.int16)
    if img.size == 0:
        return 0.0
    r, g, b = img[:, :, 0], img[:, :, 1], img[:, :, 2]
    return float(((r - b > 10) & (r - g > 30)).mean())


def arrow_dir(img):
    """img: RGB of the arrow box. +1 = the arrow points up ("^^"), -1 = down ("vv"), 0 = no arrow seen.
    Uses the shape of the white chevrons: in a "^" the middle is higher than the two ends."""
    img = img.astype(np.int16)
    if img.size == 0:
        return 0
    white = img.min(2) > ARROW_WHITE
    ys, xs = np.nonzero(white)
    if xs.size < 12:
        return 0
    dx = xs - xs.mean()
    spread = max(np.abs(dx).max(), 1.0)
    mid, ends = ys[np.abs(dx) < 0.25 * spread], ys[np.abs(dx) > 0.6 * spread]
    if mid.size < 3 or ends.size < 3:
        return 0
    diff = ends.mean() - mid.mean()                  # + = the middle is higher = "^"
    if abs(diff) < 0.08 * spread:
        return 0
    return 1 if diff > 0 else -1


ARROW_WHITE = 170            # chevron pixels: every channel above this (they fade in, so not too strict)
SURGE_MIN = 0.004            # surge_glow above this = the fish is surging right (fading in: ~0.006, full: ~0.38)
