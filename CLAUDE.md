# Project Slayers 2 fishing macro

A Windows-only Python/tkinter macro for the fishing minigame in the Roblox game Project Slayers 2.
It casts, clicks the bite "!", plays the reeling dial (M1/M2 + A/D taps), and collects the catch with T.
It tracks the inventory and money.

## Requested updates / TODO (keep this list current)

When the user asks for a change, add it here, then tick it off with the date and commit when it's done.
Items marked *verify* need the live game and can only be checked by the user.

- [ ] *verify* After the button fix, check that fish get caught. The macro should swap the buttons by itself
  on the first fish (overlay warning, Settings "Swap buttons" turns on).
- [ ] The replay baseline video (`Roblox 2026-12-07 14-45-42.mp4`) is no longer on this PC. Record a new one.
- [ ] *verify* Tune `kp` / `hover` (reel PWM) on real fish. Check whether more fish get caught and fewer lines snap.
- [ ] Rebuild the exe with `build.bat`. The 19:57 build has the first (fooled) direction check.
- [ ] Old name pictures in `assets/item_names.json` were cut from the old prompt and won't match the new one.
  New ones are learned as "Unknown N"; rename them in the Inventory tab.
- [ ] In `tools/replay.py` the item name of the catch at ~36.5s comes out "name unreadable". This happened before
  the package split too. The static-frame test (`tools/testvis.py prompt`) reads it fine, so it's probably
  timing: the prompt fades or moves while it's read. Worth a look.
- [x] 2026-12-07 High fail rate: the live logs showed M2 held the whole time while the needle slid left until
  the line snapped (8 of 8 fish), so the buttons were reversed. The engine now checks the direction while
  reeling and swaps the buttons itself; the window saves it as `swap_buttons`.
- [x] 2026-12-07 The first direction check made wrong swaps when a strong fish overpowered the pull. It now
  mainly judges how the needle's speed changes when the pull changes (checked on the live logs: never swaps
  when right, fixes a wrong setting within 3 s).
- [x] 2026-12-07 Updated the macro for the Dec 2026 fishing minigame (dial, bite "!", Claim prompt).
- [x] 2026-12-07 Split the single 3300-line `fishingmacro.py` into the `fishing/` package. Added `tools/`,
  this file and the project skills.

## How to run

- `py fishingmacro.py`: the GUI. Hotkeys: F6 start/stop, F7 quit, F8 debug screenshot, F9 regions view,
  F10 reel now.
- `build.bat`: builds `dist\fishingmacro.exe` with PyInstaller. It's interactive (`pause`), so the user runs it
  themselves, or run `py -m PyInstaller --onefile --windowed --clean --uac-admin --name fishingmacro fishingmacro.py`.
- The libraries are mss, numpy, keyboard, pydirectinput, pillow. The tools also need opencv, installed into the
  gitignored `tools/.pylib`: `py -m pip install --target tools\.pylib -r tools\requirements.txt`.

## Module map (`fishing/`)

| Module | What's in it |
|---|---|
| `fishingmacro.py` | A thin launcher: the Windows-only check, then `fishing.gui.app.main()`. `FISHING_MACRO_TEST=1` skips the Windows check. |
| `system.py` | DPI awareness, `pydirectinput.PAUSE = 0`, `beep`, `foreground_title`. |
| `config.py` | `APP_DIR` (the project root, or the exe's folder when frozen), the asset paths, `DEFAULTS`, `V2_RESET`, `migrate_settings`, the price file. |
| `vision/dial.py` | The reeling dial: `analyze_dial`, `dial_visible`, `key_boxes`/`key_lit` (A/D), `find_bite` (yellow "!"). Constants `REF_DIAL`, `REF_R`. |
| `vision/prompt.py` | The "Claim" template (base64), `find_prompt`/`track_prompt` (multi-scale NCC). |
| `vision/names.py` | Item-name crop above the prompt: `extract_name`, `drop_weight`, `name_similarity`. |
| `vision/locate.py` | Auto-locate: `find_dial` (`_radial_center`, the tick-axis intersection), `locate_regions` (scales every region by `ui_scale`). |
| `inventory.py` | `Inventory`: counts, Don't-collect flags, name pictures, money. Saved to `assets/item_names.json`. |
| `engine.py` | `Engine` thread: cast → wait for bite → `minigame` (PWM control) → read the name → hold T. |
| `debug.py` | `save_debug_image` (into `assets/debug/`). |
| `hotkeys.py` | F6–F10 through GetAsyncKeyState polling, with the `keyboard` library as a fallback. |
| `gui/app.py` | `App` window (run tab, polling, commands, close). Mixes in the tab classes below. |
| `gui/inventory_tab.py`, `gui/detection_tab.py`, `gui/settings_tab.py` | One mixin class per tab. |
| `gui/overlays.py`, `gui/widgets.py` | The always-on-top status/regions overlays, and the undo helper. |

Cross-module imports are explicit (`from fishing.x import y`). Test code that fakes input or the screen must patch
the names **in the module that uses them**, e.g. `fishing.engine.pydirectinput` and `fishing.engine.mss`.

## Game mechanics (measured Dec 2026, 1920x1020 capture, ui_scale 1)

- **Bite:** a yellow disc about 42px across with a dark "!" appears above the player. Left-click it to hook.
- **Dial:** center `REF_DIAL=(1502,551)`. The tick ring is r 133–161 and `REF_R=147`.
  - The green zone is about -34..35°. 0° is the top and + is clockwise.
  - The ring ends at about ±130°, and the line snaps when the needle reaches about 126°.
  - The needle is the white pixels (min > 215) in 0.85–1.16R.
  - Progress is 24 yellow dots at r≈86 (0.50–0.66R) that fill clockwise while the needle is in the green.
- **Controls:** in the user's live game M2 pulls the needle left (CCW) at about 90°/s, so `swap_buttons` is on
  (the video had suggested the opposite). `Engine.check_direction` re-checks this while reeling:
  1) over the whole run it sums (change in pull) x (change in needle speed) in 0.15 s windows; clearly negative
  (≥6 pull changes, score < -400 and < -0.5 x total) means swapped. 2) Only while that score is ≤ 300: a pull
  held 0.25 s that moves the needle >12° the wrong way also swaps (max 2 per fish). A strong fish can drag the
  needle ~160°/s against a full pull, which is why 2) alone was not safe (it caused wrong swaps).
  At the start of a reel the needle sits still for about 0.9 s.
  - A/D key caps light up at center ±256px x, y -2. Tap the lit key.
  - The mouse icon under the dial shows the player's input.
- **Claim prompt:** "T  <Item>, 2.07 kg / Claim" at the rod tip. Its position and size move with the camera.
  - The template comes from frame 36.0, box (1097,361) 47x18. Match scores are 0.81–1.00 when it's shown and
    ≤ 0.55 when it isn't. The threshold is 0.62.
  - The name sits about 19px above the prompt. `drop_weight` removes the "2.07 kg" part.
- **Settings:** `settings_version` is 2. Older files get the `V2_RESET` keys reset to the defaults.

## Conventions

- Windows 10 and PowerShell 5.1. Python runs through `py` (3.13).
- Git isn't on PATH, so call it by full path: `& "C:\Program Files\Git\cmd\git.exe" ...`.
- GitHub: `origin` = https://github.com/MayaLee393/fishing_ps2 (public), branch `main`. The GitHub CLI is logged in;
  call it as `& "C:\Program Files\GitHub CLI\gh.exe"` if `gh` isn't on PATH. Push only when the user asks or agrees.
- Write files with LF line endings (`core.autocrlf=true` converts them).
- Don't commit `assets/settings.json`, `assets/debug/`, `build/`, `dist/`, `tools/.pylib/`, `tools/work/` or videos.
  `.gitignore` covers these.
- Before running the GUI for a test, back up and then restore `assets/settings.json` and `assets/item_names.json`.
- Comments and UI text are short, plain English for a non-programmer user.
- After a change, run `tools/replay.py` on a recording if the engine or vision code changed (skill
  `replay-test`). Run pyflakes: `$env:PYTHONPATH="tools\.pylib"; py -m pyflakes fishingmacro.py fishing (Get-ChildItem tools\*.py)`
  (don't point it at `tools\` itself — it would scan `.pylib`).

## Skills (`.claude/skills/`)

- `analyze-video`: dissect a gameplay clip and update the macro and this file.
- `replay-test`: run a recording through the real Engine with fake input.
- `rebuild-exe`: build `dist\fishingmacro.exe`.
- `log-update`: record a requested change in the TODO list / change log and commit it.

## Change log

- 2026-12-07 `b373569`: the original single-file macro (before the fishing update).
- 2026-12-07 `a0d06cd`: the macro adapted to the new dial minigame, bite "!" and Claim prompt.
  Settings v2 migration.
- 2026-12-07: split into the `fishing/` package. Added `tools/` (frames, sheet, track, testvis, replay),
  CLAUDE.md and skills. The replay result is identical before and after the split.
