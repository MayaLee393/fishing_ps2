"""Cutting the item name out of the T prompt and comparing name pictures (no OCR)."""
import base64
import io
from collections import deque

import numpy as np
from PIL import Image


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
