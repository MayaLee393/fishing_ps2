"""Replay a recording through the real Engine: the 'screen' is the video (synced to the clock), and every click and
key press is logged instead of sent. Nothing touches the real mouse/keyboard or your saved inventory.

usage: py tools/replay.py VIDEO [--start T0] [--end T1] [--error LEVEL]
  --start  video second to start at (default 0)
  --end    stop when the video reaches this second (default: end of the video)
  --error  the 'error_level' setting (default 4)
The video must be a full-screen capture at the size the default regions expect (1920x1020), or set ui_scale.
Prints state changes, catches/fails, each click/key event and how long M1 was held per video second (M2 should stay 0).
"""
import argparse
import collections
import threading
import time

import numpy as np

import _common

cv2 = _common.need_cv2()
import fishing.engine as eng                       # noqa: E402
from fishing.config import DEFAULTS, migrate_settings   # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("video")
ap.add_argument("--start", type=float, default=0.0)
ap.add_argument("--end", type=float)
ap.add_argument("--error", type=float, default=4)
a = ap.parse_args()
T0 = a.start
log = []
clock0 = None


def vt():
    return T0 + (time.time() - clock0)


class FakeInput:
    def __getattr__(self, name):
        def f(*args, **kw):
            log.append((round(vt(), 2), name, args, kw.get("button", "")))
        return f


class Video:
    def __init__(self, src):
        self.cap = cv2.VideoCapture(src)
        self.fps = self.cap.get(cv2.CAP_PROP_FPS)
        self.duration = self.cap.get(cv2.CAP_PROP_FRAME_COUNT) / self.fps
        self.w, self.h = int(self.cap.get(3)), int(self.cap.get(4))
        self.idx = -1
        self.frame = None
        self.lock = threading.Lock()

    def at(self, t):
        want = int(t * self.fps)
        with self.lock:
            if want < self.idx or self.frame is None:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, want)
                self.idx = want - 1
            while self.idx < want:
                ok, f = self.cap.read()
                if not ok:
                    return self.frame if self.frame is not None else np.zeros((self.h, self.w, 3), np.uint8)
                self.idx += 1
                self.frame = f
            return self.frame


V = Video(a.video)


class FakeSct:
    monitors = [{"left": 0, "top": 0, "width": V.w, "height": V.h}]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def grab(self, r):
        f = V.at(vt())
        l, t, w, h = r["left"], r["top"], r["width"], r["height"]
        sub = f[t:t + h, l:l + w]
        return np.concatenate([sub, np.full(sub.shape[:2] + (1,), 255, np.uint8)], axis=2)


class FakeMss:
    @staticmethod
    def mss():
        return FakeSct()


eng.pydirectinput = FakeInput()
eng.mss = FakeMss
eng.beep = lambda *args: None
eng.save_debug_image = lambda *args, **kw: None

end = min(a.end or V.duration, V.duration) - 1.0
s = migrate_settings(dict(DEFAULTS))
s.update(start_delay=0, require_focus=False, run_minutes=max(0.05, (end - T0) / 60.0), error_level=a.error)
e = eng.Engine(s)
clock0 = time.time()
e.start()
last = None
while e.is_alive():
    st = (e.state, e.last_item)
    if st != last:
        print("%6.2f STATE %-40s last=%s" % (vt(), e.state, e.last_item))
        last = st
    time.sleep(0.05)
print("error:", e.error)
print("catches", e.inv.catches(), "fails", e.inv.fails, "misses", e.inv.misses, "nobite", e.inv.nobite,
      "unread", e.inv.unread, "key taps", e.key_taps)
print("items", [(n, v["caught"]) for n, v in e.inv.items.items() if v["caught"]])
ev = collections.Counter()
for t, name, args, b in log:
    if name in ("click", "keyDown", "keyUp", "press"):
        print("  %6.2f %s %s %s" % (t, name, args, b))
    ev[(name, b)] += 1
print(dict(ev))
dn, spans = {}, collections.defaultdict(float)
for t, name, args, b in log:
    if name == "mouseDown":
        dn[b] = t
    elif name == "mouseUp" and b in dn:
        spans[(b, int(t))] += t - dn.pop(b)
print("held seconds per video second:", sorted((k, round(v, 2)) for k, v in spans.items()))
