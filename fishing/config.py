"""Paths, default settings, settings migration and the price file."""
import json
import os
import sys

# Folder of the exe when built, otherwise the project folder (the parent of this 'fishing' package).
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_assets_dir():
    """The 'assets' folder next to the program (or one level up, when the exe runs from a 'dist' folder)."""
    for d in (APP_DIR, os.path.dirname(APP_DIR)):
        if os.path.isdir(os.path.join(d, "assets")):
            return os.path.join(d, "assets")
    path = os.path.join(APP_DIR, "assets")
    try:
        os.makedirs(path, exist_ok=True)
    except Exception:
        pass
    return path


ASSETS_DIR = find_assets_dir()
CONFIG_PATH = os.path.join(ASSETS_DIR, "settings.json")                 # your settings
INVENTORY_PATH = os.path.join(ASSETS_DIR, "item_names.json")            # item list, Don't-collect ticks, name pictures
PRICES_PATH = os.path.join(ASSETS_DIR, "fishing_prices.json")           # catch prices + bait cost (you edit this)
TEMPLATE_PATH = os.path.join(ASSETS_DIR, "claim_template.png")          # optional own 'Claim' picture


def migrate_old_files():
    """Moves files from older versions (next to the program) into the assets folder."""
    for old, new in (("fishing_config_v2.json", CONFIG_PATH), ("fishing_inventory.json", INVENTORY_PATH),
                     ("fishing_prices.json", PRICES_PATH)):
        src = os.path.join(APP_DIR, old)
        if os.path.exists(src) and not os.path.exists(new):
            try:
                os.replace(src, new)
            except Exception:
                pass


migrate_old_files()
DEFAULT_PRICES = {"catch": {"Sea Horse": 33, "Zebra Fish": 66, "OuwFish": 33, "OuwFwesh": 33, "Coral": 33,
                            "Golden Fish": 66, "Clown Fish": 66, "Silk Thread": 0, "Scrap Metal": 0},
                  "bait": {"Bait": 0}}


def _num(v):
    v = float(v)
    return int(v) if v == int(v) else v


def write_price(section, name, value):
    """Adds/updates one entry of fishing_prices.json (section = "catch" or "bait"). The rest of the file, including
    anything you edited by hand, is kept. Returns the name as written (an existing spelling is reused)."""
    data = None
    try:
        with open(PRICES_PATH) as f:
            data = json.load(f)
    except Exception:
        pass
    if not isinstance(data, dict):
        data = json.loads(json.dumps(DEFAULT_PRICES))
    if not isinstance(data.get(section), dict):
        data[section] = {}
    for k in list(data[section]):
        if k.lower() == name.lower():
            name = k
    data[section][name] = _num(value)
    tmp = PRICES_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, PRICES_PATH)
    return name


def load_prices():
    """fishing_prices.json (next to the program) = {"catch": {item: price}, "bait": {name: cost per bait}}.
    It is created with your price list if it doesn't exist."""
    data = None
    try:
        data = json.load(open(PRICES_PATH))
    except Exception:
        try:
            with open(PRICES_PATH, "w") as f:
                json.dump(DEFAULT_PRICES, f, indent=2)
        except Exception:
            pass
    out = {"catch": dict(DEFAULT_PRICES["catch"]), "bait": dict(DEFAULT_PRICES["bait"])}
    if isinstance(data, dict):
        for sec in ("catch", "bait"):
            if isinstance(data.get(sec), dict):
                out[sec] = {str(k): float(v) for k, v in data[sec].items() if isinstance(v, (int, float))}
    return out
DEBUG_DIR = os.path.join(ASSETS_DIR, "debug")


DEFAULTS = {
    # regions are [left, top, width, height] in screen pixels (from a 1920x1020 capture;
    # use the Select buttons to match your own screen)
    "settings_version": 2,      # 2 = the round dial minigame (Dec 2026 update)
    "bar": [1330, 379, 344, 344],          # the reeling DIAL: a square centred on it (name kept for old settings)
    "exit_btn": [1658, 752, 30, 30],       # (no longer used: the old red Exit button is gone)
    "prompt_area": [250, 80, 1450, 800],   # big search box: the T prompt / bite '!' follow the fishing rod
    "ui_scale": 1.0,            # size of the game's UI compared with my 1920x1020 recording (set by Auto-locate)
    "zone_gb": 90,              # green zone ticks: green minus blue must exceed this
    "hook_min": 215,            # needle pixels: every channel brighter than this
    "mode": "pulse",            # pulse = rapid clicks whose length scales with error (recommended)
    "pulse_period": 0.08,       # seconds per click cycle in pulse mode
    "kp": 0.04,                 # pulse: extra click duty per degree the needle is off the zone centre
    "hover": 0.15,              # pulse: left-click duty that holds the needle still (the fish pulls right)
    "lead": 0.12,               # seconds of look-ahead for the needle
    "deadband": 3,              # degrees
    "use_m2": True,             # use right-click to pull the needle right (False = left-click only)
    "swap_buttons": False,      # True if in your game left-click pulls RIGHT (swaps the two buttons)
    "tap_keys": True,           # tap A / D when the game shows that key beside the dial
    "click_bite": True,         # click when the yellow '!' bite icon appears
    "tap_interval": 0.06,
    "cast_wait": 0.6,           # short pause after the cast click before watching for a bite
    "bar_timeout": 90.0,         # no bite after this long -> recast
    "bar_gone": 0.6,
    "prompt_timeout": 5.0,      # how long to look for the "T - Collect" prompt after the minigame
    "min_hold": 2.0,            # always hold T at least this long once it is pressed
    "hold_max": 8.0,            # safety cap on a single T hold
    "prompt_gone": 0.5,         # prompt must be gone this long before releasing T
    "blind_hold": 3.0,          # prompt never recognised -> hold T this long anyway (0 = don't)
    "match_thresh": 0.62,       # "Collect" text match score (0..1) that counts as FOUND (typical: 0.75-0.95)
    "track_thresh": 0.50,       # score that counts as still visible while holding T
    "post_wait": 1.0,
    "name_thresh": 0.82,        # item-name match score (0..1) needed to recognise a known item
    "reel_only": False,         # True = I cast and hold T myself; the macro only plays the reeling minigame
    "reel_trigger": "auto",     # reel-only: "auto" = when the minigame is detected, "hotkey" = when I press F10
    "pinned": False,            # keep the program window on top of other windows (pin button)
    "skip_new": False,          # True = newly discovered items start with "Don't collect" ticked
    "skip_alert_s": 20,         # beep every N seconds while paused on an item you don't collect (0 = silent)
    "start_delay": 10,          # countdown (s) after pressing Start so you can switch to the game
    "blind_t": True,            # prompt not recognised after the minigame -> hold T anyway (False = never hold T blindly)
    "read_names": True,         # read the item name on the prompt and count it in the inventory (False = just collect)
    "low_power": False,         # laggy laptop: fewer screen checks per second (click timing stays precise)
    "require_focus": True,      # only click/press keys while the game window is in front
    "focus_title": "Roblox",    # text the game window title must contain
    "calibrated": False,        # set by Auto-locate or by selecting the regions yourself
    "minigame_timeout": 120.0,
    "run_minutes": 0,
    "no_catch_minutes": 20,     # stop when nothing was caught for this long (0 = never)
    "error_level": 4,
    "safe_floor": 30,           # never let the ESTIMATED percentage drop below this (%)
    "max_miss_run": 0.7,        # never stay outside the zone longer than this (s)
    "fail_pct": 95,             # dial closed with the progress dots below this % and no item = FAIL (line snapped)
    "start_pct": 0,             # (old bar minigame, unused)
    "fill_rate": 10.0,          # (old bar minigame, unused)
    "drain_rate": 14.0,         # (old bar minigame, unused)
}
# settings that belonged to the old bar minigame: reset to the new defaults when an older settings.json is loaded
V2_RESET = ("bar", "exit_btn", "ui_scale", "zone_gb", "hook_min", "pulse_period", "kp", "hover", "lead", "deadband",
            "fail_pct", "start_pct", "safe_floor", "max_miss_run", "calibrated", "sel_bar", "sel_exit_btn")


def migrate_settings(cfg):
    """Older settings.json (vertical bar minigame) -> reset the reeling/detection values to the dial defaults."""
    if int(cfg.get("settings_version", 1) or 1) < 2:
        for k in V2_RESET:
            if k in DEFAULTS:
                cfg[k] = json.loads(json.dumps(DEFAULTS[k]))
            else:
                cfg.pop(k, None)
        cfg["settings_version"] = 2
    return cfg
