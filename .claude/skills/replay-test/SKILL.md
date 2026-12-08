---
name: replay-test
description: Test the fishing macro without the game by replaying a recorded gameplay video through the real Engine (fake screen + logged inputs). Use after changing engine or vision code, or when the user asks to test/verify the macro on a clip.
---

# Replay test

```powershell
py tools\replay.py "<video>" --start <T0> [--end <T1>] [--error 4]
```

- The video must be a full-screen capture at 1920x1020 to match the default regions.
- `--start` should be just before a cast.
- It runs in real time, so a 60 s range takes about 60 s. Use a timeout of 200000 ms or run it in the background.
- Nothing is sent to the real mouse or keyboard, and the saved inventory is not touched (it uses `Inventory(None)`).

## Reading the output
- `STATE` lines show the engine's flow: Casting → Waiting for bite → Bite! hooking → Reeling →
  Checking the result → Minigame failed / Looking for T prompt → Reading item name → Collecting.
- The `catches`/`fails` summary should match what happens in the video.
- `click` should come right after the bite "!" appears. `keyDown 'a'/'d'` should come while that key cap is lit.
  `keyDown 't'` … `keyUp 't'` should happen while the Claim prompt is shown.
- `held seconds per video second` gives the M1 hold time per second (M2 should always be 0).
  Compare it with the mouse icon in `py tools\track.py`.

## Baseline (Roblox 2026-12-07 14-45-42.mp4, `--start 9 --end 70`)
- 3 snaps, 1 catch at ~36 s, 12 key taps (A at 11.8–14.0 s), T held 38.6–41.1 s, no error.
- The name is "unreadable", which is a known open item in CLAUDE.md.
- If a change makes this worse without a reason, say so.

To compare with an older version, run the scratch copy of the old single-file replay against
`git show <commit>:fishingmacro.py` (only commits up to a0d06cd are single-file).
