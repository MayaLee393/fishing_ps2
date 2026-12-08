"""Global hotkeys F6-F10."""
import ctypes
import threading
import time

try:
    import keyboard            # fallback only; on Windows the hotkeys are read with GetAsyncKeyState (see HotkeyPoller)
except Exception:
    keyboard = None


class HotkeyPoller(threading.Thread):
    """Global hotkeys that can't silently die.
    The 'keyboard' library uses a Windows keyboard hook; Windows removes such a hook without telling anyone if the
    program is busy for a moment, and after that no hotkey works any more. This thread instead asks Windows every
    10 ms whether F6..F10 are down (GetAsyncKeyState), which keeps working no matter what."""
    KEYS = {0x75: "toggle", 0x76: "quit", 0x77: "debug", 0x78: "regions", 0x79: "reel"}   # F6 F7 F8 F9 F10

    def __init__(self, put):
        super().__init__(daemon=True)
        self.put = put
        self.user32 = ctypes.windll.user32          # raises on non-Windows -> caller falls back to 'keyboard'
        self.user32.GetAsyncKeyState.restype = ctypes.c_short

    def run(self):
        down = {vk: False for vk in self.KEYS}
        while True:
            try:
                for vk, cmd in self.KEYS.items():
                    now = bool(self.user32.GetAsyncKeyState(vk) & 0x8000)
                    if now and not down[vk]:
                        self.put(cmd)
                    down[vk] = now
            except Exception:
                pass
            time.sleep(0.01)


def start_hotkeys(put):
    """Starts the global hotkeys. Returns a short description of the method used (or of the failure)."""
    try:
        HotkeyPoller(put).start()
        return "polling"
    except Exception:
        pass
    if keyboard is None:
        return "unavailable"
    try:
        for key, cmd in (("f6", "toggle"), ("f7", "quit"), ("f8", "debug"), ("f9", "regions"), ("f10", "reel")):
            keyboard.add_hotkey(key, lambda c=cmd: put(c))
        return "keyboard hook"
    except Exception:
        return "unavailable"
