"""Per-frame readout of the reeling dial straight from a video, independent of the macro's own vision code:
needle angle, green/red arc ranges, progress (yellow dots), the mouse icon and the A/D key caps.

usage: py tools/track.py VIDEO T0 T1 [--center X,Y] [--r R]
Angles: 0 = top, + = clockwise. Defaults are the Dec 2026 recording at 1920x1020 (dial center 1502,551, R=147).
"""
import argparse

import numpy as np

import _common

cv2 = _common.need_cv2()
ap = argparse.ArgumentParser()
ap.add_argument("video")
ap.add_argument("t0", type=float)
ap.add_argument("t1", type=float)
ap.add_argument("--center", default="1502,551")
ap.add_argument("--r", type=float, default=147)
a = ap.parse_args()
CX, CY = (int(v) for v in a.center.split(","))
R = a.r

cap = cv2.VideoCapture(a.video)
cap.set(cv2.CAP_PROP_POS_MSEC, a.t0 * 1000)
H, W = int(cap.get(4)), int(cap.get(3))
yy, xx = np.mgrid[0:H, 0:W]
dx, dy = xx - CX, yy - CY
rad = np.hypot(dx, dy)
ang = np.degrees(np.arctan2(dx, -dy))
ring = (rad > 0.87 * R) & (rad < 1.14 * R)
inner = (rad > 0.48 * R) & (rad < 0.63 * R)


def arc_range(mask):
    v = ang[mask]
    return None if v.size < 20 else (int(np.percentile(v, 2)), int(np.percentile(v, 98)))


def frac(box, cond):
    x0, y0, x1, y1 = box
    return cond(f[y0:y1, x0:x1]).mean()


while True:
    t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
    ok, f = cap.read()
    if not ok or t > a.t1:
        break
    f = f[..., ::-1].astype(np.int16)
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    white = ring & (f.min(2) > 220)
    needle = None if white.sum() <= 40 else float(np.degrees(np.arctan2(dx[white].mean(), -dy[white].mean())))
    green = ring & (g > 150) & (g - r > 50) & (g - b > 90)
    red = ring & (r > 190) & (g < 120) & (b < 150) & (r - g > 90)
    yel = inner & (r > 200) & (g > 150) & (b < 120)
    ya = ang[yel]
    prog = None if ya.size <= 10 else (int(ya.max()) if ya.min() > -10 else "full")
    lime = lambda p: (p[..., 1] > 180) & (p[..., 1] - p[..., 0] > 60)
    m1 = frac((CX - 17, CY + 194, CX - 2, CY + 224), lime)          # mouse icon left / right half lit
    m2 = frac((CX + 4, CY + 194, CX + 19, CY + 224), lime)
    ka = frac((CX - 270, CY - 16, CX - 240, CY + 14), lambda p: p.min(2) > 220)   # A key cap
    kd = frac((CX + 243, CY - 16, CX + 273, CY + 14), lambda p: p.min(2) > 200)   # D key cap
    print("%.2f needle=%s green=%s red=%s prog=%s mouse=L%.2f/R%.2f A=%.2f D=%.2f" % (
        t, None if needle is None else "%.0f" % needle, arc_range(green), arc_range(red), prog, m1, m2, ka, kd))
