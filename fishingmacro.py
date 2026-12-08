"""
Project Slayers 2: Fishing Macro (GUI) - tuned from gameplay video (1920x1020 capture).
Windows only.   pip install mss numpy keyboard pydirectinput pillow
Hotkeys: F6 = start/stop, F7 = quit, F8 = save a debug screenshot, F9 = show/hide the regions view,
         F10 = reel now (reel-only mode)
Any screen size: Auto-locate finds the reeling dial and scales every region (setting "ui_scale").

Measured from the video (Dec 2026 fishing update):
  * Bite: a yellow round "!" (with a small mouse icon) pops up above the player -> left-click to hook the fish.
  * Reeling: a round dial. A green arc of ticks at the top is the safe zone; a white needle moves along the ring.
    Hold left-click to pull the needle left (counter-clockwise), right-click to pull it right (clockwise).
    The fish mostly drags the needle to the right; at the right end of the ring the line snaps.
  * Progress: 24 yellow dots on an inner ring fill clockwise while the needle stays in the green. All dots = caught.
  * Key prompts: an A or D key cap lights up beside the dial -> tap that key right away.
  * After a catch a "T  Player's Fish, 2.07 kg / Claim" prompt appears at the end of the fishing rod. Its position
    and size change with the camera, so the macro searches a big area for the word "Claim" at several sizes, holds
    T, and releases it once the prompt is gone. If the prompt can't be recognised it holds T blindly for a few
    seconds (setting "Blind T hold") instead of getting stuck. The weight is cut off before the name is matched.

Run:  py fishingmacro.py      (the code lives in the 'fishing' package; see CLAUDE.md for the module map)
"""
import os
import sys

if sys.platform != "win32" and not os.environ.get("FISHING_MACRO_TEST"):
    # keyboard hotkeys, pydirectinput clicks and the window-title check are Windows APIs (see README: Platform support)
    _msg = ("Project Slayers 2: Fishing Macro runs on Windows only for now.\n\n"
            "It uses Windows input and window functions. See the README section 'Platform support'.")
    try:
        import tkinter as tk
        from tkinter import messagebox
        _r = tk.Tk()
        _r.withdraw()
        messagebox.showerror("Windows only", _msg)
    except Exception:
        print(_msg)
    sys.exit(1)

from fishing.gui.app import main

if __name__ == "__main__":
    main()
