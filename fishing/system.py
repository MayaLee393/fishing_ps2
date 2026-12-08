"""Windows helpers: DPI awareness, beeps, the title of the window in front."""
import ctypes

import pydirectinput


try:
    import winsound
except ImportError:
    winsound = None

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

pydirectinput.PAUSE = 0


def beep(freq, ms):
    try:
        if winsound:
            winsound.Beep(int(freq), int(ms))
    except Exception:
        pass


def foreground_title():
    """Title of the window currently in front, or None if it can't be read."""
    try:
        u = ctypes.windll.user32
        hwnd = u.GetForegroundWindow()
        n = u.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
    except Exception:
        return None
