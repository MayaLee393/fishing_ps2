"""Run the macro's own detectors on a folder of full-size frames (made with frames.py ... SCALE=1).

usage: py tools/testvis.py dial|prompt FRAME_DIR [--out NAME_DIR]
  dial    needle / zone / progress / lit A-D keys / bite "!" per frame, "VISIBLE" when the dial counts as shown
  prompt  'Claim' prompt score, position and scale; with --out the cut-out item names are saved as PNGs
Uses the default regions (1920x1020 screen, ui_scale 1).
"""
import argparse
import glob
import os

import numpy as np
from PIL import Image

import _common
from fishing.config import DEFAULTS
from fishing.vision.dial import analyze_dial, dial_visible, find_bite, key_boxes, key_lit
from fishing.vision.names import extract_name
from fishing.vision.prompt import find_prompt, load_collect_template

ap = argparse.ArgumentParser()
ap.add_argument("mode", choices=["dial", "prompt"])
ap.add_argument("dir")
ap.add_argument("--out")
a = ap.parse_args()
print("project:", _common.ROOT)

s = dict(DEFAULTS)
region = s["bar"]
pa = s["prompt_area"]
kb = key_boxes(region, 1.0)
tmpl = load_collect_template()
if a.out:
    os.makedirs(a.out, exist_ok=True)
for f in sorted(glob.glob(os.path.join(a.dir, "t*.jpg"))):
    t = os.path.basename(f)[1:-4]
    img = np.asarray(Image.open(f).convert("RGB"))
    sub = img[pa[1]:pa[1] + pa[3], pa[0]:pa[0] + pa[2]]
    if a.mode == "dial":
        l, tp, w, h = region
        res = analyze_dial(img[tp:tp + h, l:l + w].astype(np.int16), s)
        keys = [k for k, (x, y, w2, h2) in kb.items() if key_lit(img[y:y + h2, x:x + w2])]
        print(t, "needle", None if res["needle"] is None else round(res["needle"]), "zone", res["zone"],
              "prog %.2f" % res["progress"], "red" if res["red"] else "", "keys", keys, "bite", find_bite(sub),
              "VISIBLE" if dial_visible(res) else "")
    else:
        sc, box, scale = find_prompt(sub, tmpl)
        name = None
        if box and sc >= s["match_thresh"]:
            crop = extract_name(sub, box, scale)
            name = None if crop is None else crop.shape
            if crop is not None and a.out:
                Image.fromarray((crop * 255).astype(np.uint8)).save(os.path.join(a.out, "name_%s.png" % t))
        print(t, "score %.2f" % sc, box and (box[0] + pa[0], box[1] + pa[1]), "scale %.2f" % scale, "name", name)
