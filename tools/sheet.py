"""Contact sheet: many frames (or one cropped area of them) in a grid, each labelled with its time.

usage: py tools/sheet.py FRAME_DIR OUT.jpg COLS [--box x0,y0,x1,y1] [--t T0 T1] [--width W] [--scale S]
  --box    crop this area of every frame first (in the frame's own pixels)
  --t      only frames between T0 and T1 seconds
  --width  width of each tile when no box is given (default 320)
  --scale  resize factor for cropped tiles (default 1)
"""
import argparse
import glob
import os

from PIL import Image, ImageDraw

ap = argparse.ArgumentParser()
ap.add_argument("dir")
ap.add_argument("out")
ap.add_argument("cols", type=int)
ap.add_argument("--box")
ap.add_argument("--t", nargs=2, type=float)
ap.add_argument("--width", type=int, default=320)
ap.add_argument("--scale", type=float, default=1.0)
a = ap.parse_args()

fs = sorted(glob.glob(os.path.join(a.dir, "t*.jpg")))
if a.t:
    fs = [f for f in fs if a.t[0] <= float(os.path.basename(f)[1:-4]) <= a.t[1]]
if not fs:
    raise SystemExit("no frames")
tiles = []
for f in fs:
    im = Image.open(f).convert("RGB")
    if a.box:
        im = im.crop(tuple(int(v) for v in a.box.split(",")))
        im = im.resize((max(1, int(im.width * a.scale)), max(1, int(im.height * a.scale))))
    else:
        im = im.resize((a.width, int(im.height * a.width / im.width)))
    ImageDraw.Draw(im).text((4, 4), os.path.basename(f)[1:-4], fill=(255, 0, 255))
    tiles.append(im)
w, h = tiles[0].size
rows = (len(tiles) + a.cols - 1) // a.cols
S = Image.new("RGB", (a.cols * w, rows * h))
for i, im in enumerate(tiles):
    S.paste(im, ((i % a.cols) * w, (i // a.cols) * h))
S.save(a.out, quality=88)
print(len(tiles), "tiles", S.size, "->", a.out)
