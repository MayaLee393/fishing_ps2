"""Extract frames from a video as JPGs named t<seconds>.jpg.

usage: py tools/frames.py VIDEO OUT_DIR STEP [START END SCALE]
  STEP   seconds between frames (e.g. 0.5; 0.1 for fine detail)
  SCALE  resize factor (default 0.5; use 1 when the pixels are measured against the code's constants)
Prints fps, frame count, duration and size first.
"""
import os
import sys

import _common

cv2 = _common.need_cv2()
src, out, step = sys.argv[1], sys.argv[2], float(sys.argv[3])
start = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0
end = float(sys.argv[5]) if len(sys.argv) > 5 else 1e9
scale = float(sys.argv[6]) if len(sys.argv) > 6 else 0.5
os.makedirs(out, exist_ok=True)
cap = cv2.VideoCapture(src)
fps = cap.get(cv2.CAP_PROP_FPS)
n = cap.get(cv2.CAP_PROP_FRAME_COUNT)
print("fps", fps, "frames", n, "dur %.2f" % (n / fps), "size", cap.get(3), cap.get(4))
t, count = start, 0
while t <= min(end, n / fps):
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, f = cap.read()
    if not ok:
        break
    if scale != 1:
        f = cv2.resize(f, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    cv2.imwrite(os.path.join(out, "t%07.2f.jpg" % t), f, [cv2.IMWRITE_JPEG_QUALITY, 80])
    count += 1
    t += step
print("wrote", count, "frames to", out)
