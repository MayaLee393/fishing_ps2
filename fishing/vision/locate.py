"""Auto-locate: find the dial anywhere on screen and place the other regions around it."""
from collections import deque

import numpy as np

from fishing.vision.dial import REF_DIAL, REF_R, analyze_dial, dial_region, dial_visible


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
