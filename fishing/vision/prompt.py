"""Finding the T prompt: template matching of the word 'Claim' at several sizes."""
import base64
import io
import os

import numpy as np
from PIL import Image

from fishing.config import TEMPLATE_PATH


# Built-in template: the word "Claim" (small grey line under the item name on the T prompt) as a "whiteness" image
# (min of R, G, B), cut from a recording. (Before the Dec 2026 update this word was "Collect".)
# Matching is done at several sizes, so it works whatever the camera distance / scene. Optional: use the
# "Capture 'Claim' text" button to replace it with a crop from your own screen.
COLLECT_TEMPLATE_B64 = "iVBORw0KGgoAAAANSUhEUgAAAC8AAAASCAAAAADuqNgDAAAC0klEQVR42i3BXW8UVRgA4Pd9z5kzM/sx3W1lS0FbahGwSTUmJhIiiY1o4oUmhgsv/AvEv+O1V/wAlRA0gQuMxgTFtkmFIhAqa7bsdmd3ZnfOnI/3cIHPg+e0DlUdR4y4OJLBzWNrCZtFiwuMnWsEWaR1VCswkKJF0dWstMaSbd1x2+de5JYEBBLzcGlzWCW1hQCUAEeBkTxLDVFFq6fX5eDf5+GD7A9kxNQxcvPL5f7EZTNJ3nvvIoVQh1j6ZFZsfXKq50v9bR8FJ1TXJgmcmd8WRunUsVZErJwBksBSUl1vfL716Ga9fCE20w7WxJDJwrZHv0eDduwjLRVPkw6UFqUzkibJ5a2nPxz12yd3gLsxdt/sLtX9++XSlezHfvShGmZpfpBuqv5+TmSk5IU1e//JcVX+h62Glife/6jXNLm751bfuPu4dSnLeyfHe+3lxUfVbhBS5pFcdbvPAQAwIkRXPv5penH74z9TS1aK9to/N3rXetdvnf/qwV5sQabeZccOAIRfauQ9dDsHWmyMLiQuVhhgMt7ZOz2Y3evLuq0MS2k0RzJLIKaJJ7lg7OLZT5deaxnyrB06RQNb62pc5S6LLaGcGjHore9zw3TMlMYIX2/NbtIXHZFIL1sglV9MGRtOBDYoDSWt1g69+1Y8zdeaRSJU/M7Rdz8/sKTngbw22tpy5rzRnrwDZJkYfWdt4+qNaOWz298Xp143KyOzebaXBh2arFMVZc+6TeK5SpNGZVEabc2ty91rtjh+Wjx77+Iv17e/Gfcr3eRZKZLmfBgrVRaq4YZFZGolvZTqzuGZleZ4/wn9Ktj/xTw53F8v5d/lkRYPD0c83y0qNdx9OLMe8e0DoWqOGt55AAECEAAAOAAEAAAIAQCBCTkEAHHlxIupxFBSgtoEVbtXwv/BBwceAgVECIDCrp73ee3brnRJyjOFrxAiEhJIJCQitBCYOfiX0u+gZF9//QgAAAAASUVORK5CYII="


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
