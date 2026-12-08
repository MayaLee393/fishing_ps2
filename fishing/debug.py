"""Debug screenshots with the regions drawn on them."""
import os
import time

import numpy as np
from PIL import Image, ImageDraw

from fishing.config import DEBUG_DIR


def save_debug_image(sct, cfg, tag):
    """Save a full-screen screenshot with the configured regions drawn on it. Returns the path or None."""
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        mon = sct.monitors[0]
        shot = np.asarray(sct.grab(mon))[:, :, :3][:, :, ::-1]
        im = Image.fromarray(np.ascontiguousarray(shot))
        dr = ImageDraw.Draw(im)
        for key, color in (("bar", (255, 0, 255)), ("prompt_area", (0, 255, 255))):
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
