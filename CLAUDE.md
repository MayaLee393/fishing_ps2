# Project Slayers 2 fishing macro

A Windows-only Python/tkinter macro for the fishing minigame in the Roblox game Project Slayers 2.
It casts, clicks the bite "!", plays the reeling dial (hold/release M1 + A/D taps), and collects the catch with T.
It tracks the inventory and money.

## Requested updates / TODO (keep this list current)

When the user asks for a change, add it here, then tick it off with the date and commit when it's done.
Items marked *verify* need the live game and can only be checked by the user.

- [ ] *verify* Check the one-button reeling and the early let-go on surges in the live game (fewer snaps to the right).
  The CSV logs now have a `surge` column.
- [ ] The replay baseline video (`Roblox 2026-12-07 14-45-42.mp4`) is no longer on this PC. Record a new one.
- [ ] *verify* Tune `kp` / `hover` (reel PWM) on real fish. Check whether more fish get caught and fewer lines snap.
- [ ] Rebuild the exe with `build.bat`. The 19:57 build still has the swap-buttons logic, which makes wrong swaps.
- [ ] Old name pictures in `assets/item_names.json` were cut from the old prompt and won't match the new one.
  New ones are learned as "Unknown N"; rename them in the Inventory tab.
- [ ] In `tools/replay.py` the item name of the catch at ~36.5s comes out "name unreadable". This happened before
  the package split too. The static-frame test (`tools/testvis.py prompt`) reads it fine, so it's probably
  timing: the prompt fades or moves while it's read. Worth a look.
- [x] 2026-12-07 v2.0.1: a catch was often judged "line snapped": after it, the dial freezes ~2 s and the last
  frame misreads (zone 12-15° wide, progress 17-21%; 4 of 8 reels). The engine now ignores frames whose zone
  width is >40% off the reel's usual width (accepted after 4 in a row) and only trusts progress after 2 frames in a
  row. A leftover Claim prompt with an unreadable name is collected when the match is >= `SURE_PROMPT` (0.75), and
  `wait_for_bite` scans for a prompt every 2 s (returns "prompt" -> next round collects it).
- [x] 2026-12-07 Catches that ended at 22/24 dots (92%) were below `fail_pct` 95, so they went down the "line
  snapped?" path with one prompt look after 0.4 s. Now `CATCH_PCT` = 85 in engine.py (setting removed), and below
  it the prompt is looked for up to 1.5 s. Live check after the surge fix: 8/8 reels caught, surges peaked at +71°.
- [x] 2026-12-07 The surge let-go fired on the green "Zz" resting-fish glow and dropped a fish off the left end.
  It now needs a red glow and an up-pointing arrow.
- [x] 2026-12-07 `build.bat` closes a running fishingmacro.exe by itself (asks for admin if needed), retries the
  locked `dist` folder, and opens the exe after a successful build.
- [x] 2026-12-07 Play the dial as the game shows it: M1 only (hold = needle right, let go = it falls left).
  Removed right-click, swap buttons and the self-learning direction check: right-click does nothing, the swap
  only "worked" because it meant releasing M1, and the check made wrong swaps on strong fish (snaps to the right).
  Let go early when the red "^^" surge arrow shows. Removed unused settings (settings_version 3).
- [x] 2026-12-07 Updated the macro for the Dec 2026 fishing minigame (dial, bite "!", Claim prompt).
- [x] 2026-12-07 Split the single 3300-line `fishingmacro.py` into the `fishing/` package. Added `tools/`,
  this file and the project skills.

## How to run

- `py fishingmacro.py`: the GUI. Hotkeys: F6 start/stop, F7 quit, F8 debug screenshot, F9 regions view,
  F10 reel now.
- `build.bat`: builds `dist\fishingmacro.exe` with PyInstaller. It first closes a running fishingmacro.exe (a normal
  close, then forced; because the exe runs as admin it may need a UAC Yes), retries deleting `dist` for ~10 s, and
  opens the new exe when done. It's interactive (`pause`), so the user runs it themselves, or run `py -m PyInstaller --onefile --windowed --clean --uac-admin --name fishingmacro fishingmacro.py`.
- The libraries are mss, numpy, keyboard, pydirectinput, pillow. The tools also need opencv, installed into the
  gitignored `tools/.pylib`: `py -m pip install --target tools\.pylib -r tools\requirements.txt`.

## Module map (`fishing/`)

| Module | What's in it |
|---|---|
| `__init__.py` | `VERSION` (MAJOR.MINOR.PATCH). |
| `fishingmacro.py` | A thin launcher: the Windows-only check, then `fishing.gui.app.main()`. `FISHING_MACRO_TEST=1` skips the Windows check. |
| `system.py` | DPI awareness, `pydirectinput.PAUSE = 0`, `beep`, `foreground_title`. |
| `config.py` | `APP_DIR` (the project root, or the exe's folder when frozen), the asset paths, `DEFAULTS`, `V2_RESET`, `migrate_settings`, the price file. |
| `vision/dial.py` | The reeling dial: `analyze_dial`, `dial_visible`, `key_boxes`/`key_lit` (A/D), `arrow_box`/`surge_glow` (the "^^" surge arrow), `find_bite` (yellow "!"). Constants `REF_DIAL`, `REF_R`. |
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
  - The dial closes while the last dots fill, so the last reading of a catch is often 22 or 23 of 24 (92–96%).
    Then the dial often freezes ~2 s and one last frame misreads (zone 12-15° wide, progress ~0.2): ignore it.
  - Between fish (~10 s): Claim prompt ~3.3 s while T is held, catch splash, ~2.5 s macro waits (prompt_gone 0.5,
    post_wait 1.0, a leftover-prompt scan ~0.36 s), cast, then ~3 s until the bite "!".
- **Controls:** one button. Holding M1 moves the needle clockwise (right), about +110°/s with no fish; letting
  go, it falls back counter-clockwise (left), about -50°/s. Right-click does nothing (the mouse icon under the
  dial only ever lights its left half). At the start of a reel the needle sits still for about 0.9 s.
  - Chevrons beside the needle show which way it's being moved (green = M1 held, red = outside the green).
  - **Fish icon** above the dial at (0, -312) from the centre (`ARROW_DY`), 120x90 box (`arrow_box`):
    - white "vv" (sometimes with a pale glow) = the fish pulls left, about -40°/s net even with M1 held.
    - red-glowing "^^" = it surges right, +100..150°/s with M1 released, for about 1 s. The glow fades in about
      0.4 s before the needle moves.
    - a green-glowing fish with "Zz" = the fish is resting.
    - `surge_glow` = share of red pixels (R-B > 10 and R-G > 30; the green "Zz" glow must not count): 0 normally,
      ~0.006 fading in, ~0.38 full; `SURGE_MIN` = 0.004. `arrow_dir` reads the chevrons (white, min > 170): in a
      "^" the middle is higher than the ends. `Engine.surge_shown` = red glow + up arrow in most of the last 3
      looks. While it's true the engine lets go of M1 (unless the needle is already left of -90°).
    - The first version only checked "redder than blue": the green "Zz" glow triggered it, the macro let go and
      the needle fell off the left end (log 203711).
  - A/D key caps light up at center ±256px x, y -2. Tap the lit key.
- **Claim prompt:** "T  <Item>, 2.07 kg / Claim" at the rod tip. Its position and size move with the camera.
  - The template comes from frame 36.0, box (1097,361) 47x18. Match scores are 0.81–1.00 when it's shown and
    ≤ 0.55 when it isn't. The threshold is 0.62.
  - The name sits about 19px above the prompt. `drop_weight` removes the "2.07 kg" part.
- **Settings:** `settings_version` is 3. Files older than 2 get the `V2_RESET` keys reset to the defaults;
  the `REMOVED` keys are dropped from every file.

## Conventions

- Windows 10 and PowerShell 5.1. Python runs through `py` (3.13).
- Git isn't on PATH, so call it by full path: `& "C:\Program Files\Git\cmd\git.exe" ...`.
- GitHub: `origin` = https://github.com/MayaLee393/fishing_ps2 (public), branch `main`. The GitHub CLI is logged in;
  call it as `& "C:\Program Files\GitHub CLI\gh.exe"` if `gh` isn't on PATH. Push only when the user asks or agrees.
- Write files with LF line endings (`core.autocrlf=true` converts them).
- **Commit messages:** one short line that states the point of the change. No "Co-Authored-By" or other
  author/sign-off lines, and no long body unless the user asks (decided 2026-12-07).
- **Versions:** MAJOR.MINOR.PATCH in `fishing/__init__.py` (`VERSION`, shown in the window title). MAJOR = the
  game's fishing UI changed and the macro was reworked (v1 = bar minigame, v2 = Dec 2026 dial), MINOR = new feature
  or setting, PATCH = fix or tuning (docs-only or dev-tool-only changes don't bump it). Each release: bump `VERSION`, add a section to `CHANGELOG.md`, update the
  `README.md` heading, and tag the commit `vX.Y.Z` when pushing. `README.md` is for the player: keep it plain.
- Don't commit `assets/settings.json`, `assets/debug/`, `build/`, `dist/`, `tools/.pylib/`, `tools/work/` or videos.
  `.gitignore` covers these.
- Before running the GUI for a test, back up and then restore `assets/settings.json` and `assets/item_names.json`.
- Comments and UI text are short, plain English for a non-programmer user.
- After a change, run `tools/replay.py` on a recording if the engine or vision code changed (skill
  `replay-test`). Run pyflakes: `$env:PYTHONPATH="tools\.pylib"; py -m pyflakes fishingmacro.py fishing (Get-ChildItem tools\*.py)`
  (don't point it at `tools\` itself — it would scan `.pylib`).

## Privacy: no sensitive information in the repo

The GitHub repo is **public**. Nothing personal or secret may go into any committed file, commit message, tag or
PR text — including this file.

- **Never commit:** email addresses, real names other than the git author, Windows user names or `C:\Users\...`
  paths, passwords, API keys, tokens, webhook URLs, IP addresses, Roblox usernames, chat text, or screenshots/videos
  of the game (they can show the player's name, chat or other players).
- **Keep out of git** (already in `.gitignore`): `assets/settings.json`, `assets/debug/` (screenshots and reel logs),
  `build/`, `dist/`, `tools/work/`, videos. Don't commit `assets/item_names.json` changes either: it's the player's
  own inventory. If it ever must be updated, check its name pictures first (they must show item names only).
- **In docs and code** use relative paths (`assets\debug`) or placeholders (`<video>`), never a real user path.
- **Before every commit and push**, scan what's staged and stop if anything matches (the repo URL and generic
  "OneDrive" tips are fine):
  ```powershell
  & "C:\Program Files\Git\cmd\git.exe" diff --cached | Select-String -Pattern 'C:\\Users|@[A-Za-z0-9-]+\.(com|net|org)|password|token|api[_-]?key|secret|ghp_|github_pat|webhook|\b\d{1,3}(\.\d{1,3}){3}\b' | Where-Object { $_ -notmatch 'noreply@anthropic\.com' }
  ```
  Also check that no image, video or `assets/` data file is staged unless it was meant to be.
- **Commit author email:** the history uses the user's personal email (visible on GitHub). Switching to the GitHub
  noreply address was offered on 2026-12-07; until the user decides, don't change git config or rewrite history.
- Audited 2026-12-07 (all commits, files and messages): nothing sensitive in file contents; the author email above
  is the only exposure.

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
- 2026-12-07 v2.0.0: version numbers, README.md and CHANGELOG.md added. Tags `v1.0.0` (`b373569`) and `v2.0.0`.
