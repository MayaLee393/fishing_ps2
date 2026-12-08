---
name: analyze-video
description: Dissect a Project Slayers 2 gameplay video/clip the user gives (an .mp4 path or @file) to find out how the fishing minigame looks and behaves now, compare it with what the macro expects, and update the macro and CLAUDE.md. Use whenever the user shares a recording or says the game changed.
---

# Analyze a gameplay video

The goal is to find out what changed in the game and fix the macro to match. Keep the measured numbers, because
the vision code depends on them.

## 1. Setup
- Check the tools work: `py tools\frames.py` needs opencv in `tools\.pylib`. If it's missing, run
  `py -m pip install --target tools\.pylib -r tools\requirements.txt`.
- Put all output under `tools\work\<clip-name>\`, which is gitignored. Don't copy the video into the repo.

## 2. Overview pass
```powershell
py tools\frames.py "<video>" tools\work\<clip>\full 0.5
py tools\sheet.py tools\work\<clip>\full tools\work\<clip>\overview.jpg 6 --width 320
```
- Look at the sheet with the Read tool. Note the time ranges of each phase: cast, waiting, bite, reeling,
  result, prompt/collect, recast.
- Note the capture size that `frames.py` prints. The constants in CLAUDE.md are for 1920x1020.

## 3. Detail passes (full resolution)
- Extract each interesting range at fine steps and scale 1: `py tools\frames.py "<video>" tools\work\<clip>\fine 0.1 T0 T1 1`.
- Zoom in on one UI element over time:
  `py tools\sheet.py tools\work\<clip>\fine out.jpg 8 --box x0,y0,x1,y1 --t T0 T1 --scale 1`.
- Dial numbers per frame: `py tools\track.py "<video>" T0 T1`. It prints needle angle, green/red arc,
  progress, mouse icon and A/D.
- Measure new pixel constants with small numpy scripts on the scale-1 frames, kept in the scratchpad.
  Examples: colours, radii, angles, box positions.

## 4. Compare with the macro
- Run the macro's own detectors on the frames:
  - `py tools\testvis.py dial tools\work\<clip>\fine`
  - `py tools\testvis.py prompt tools\work\<clip>\fine --out tools\work\<clip>\names`
- Compare with "Game mechanics" in CLAUDE.md and with the relevant module (see the module map):
  - `fishing/vision/dial.py`: dial, keys, bite
  - `fishing/vision/prompt.py` and `fishing/vision/names.py`: the Claim prompt and the item name
  - `fishing/engine.py`: the flow and control logic
- If the user described the mechanics in words, check what they said against the video and say where it
  disagrees.

## 5. Change the code
- Make the smallest changes that fit the new game.
- If the meaning of a saved setting changes, bump `settings_version` and add the key to `V2_RESET` (or a new
  reset list) in `fishing/config.py`.
- Run the replay-test skill on the clip and check that the inputs it logs make sense for what the video shows.
- Run pyflakes (see CLAUDE.md).

## 6. Record it
- In CLAUDE.md:
  - update "Game mechanics" with the new measurements and the date
  - add a change-log line
  - add *verify* items for anything that only the live game can confirm
- Tell the user:
  - what changed in the game
  - what you changed in the macro
  - what they should check in-game
- Offer to commit.
