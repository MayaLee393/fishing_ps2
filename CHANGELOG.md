# Changelog

Versions follow MAJOR.MINOR.PATCH (see "Versions" in [README.md](README.md)).

## 2.0.1 — 2026-12-07

- Fixed: catches were often counted as "line snapped" and not collected. After a catch the dial freezes for about
  2 s and its last frame can be misread (about 1 in 2 catches showed this). Those frames are now ignored.
- Fixed: a Claim prompt left on screen could be skipped when its item name couldn't be read, and the macro then
  waited for a bite forever. A clear Claim prompt is now always collected, and the macro checks for one every
  2 s while waiting for a bite.

## 2.0.0 — 2026-12-07

For the December 2026 fishing update of Project Slayers 2 (the round reeling dial).

- Plays the new reeling dial: hold left-click to move the needle right, let go to let it fall left. Right-click is
  not used.
- Lets go of the click as soon as the red-glowing "⌃⌃" surge arrow shows above the dial, so the fish can't snap
  the line. A resting fish ("Zz", green glow) doesn't trigger it.
- Clicks the yellow bite "!" to hook the fish, and taps A / D when those keys light up beside the dial.
- Finds the new "Claim" prompt, reads the item name above it, and holds T to collect.
- A reel that ends with 22 or more of the 24 dots full counts as a catch (the dial closes while the last dots
  fill). Below that, the macro looks for the Claim prompt for up to 1.5 s before counting a snapped line.
- Auto-locate finds the dial and scales every region to the game's UI size.
- Each reel is logged to `assets\debug\minigame_*.csv` (needle, green zone, progress, click, surge).
- Removed settings that no longer do anything: right-click, swap buttons, hold mode, deadband, the A/D and bite
  on/off switches, the FAIL % threshold, the old exit button and the old bar-minigame values. Your settings file
  is cleaned up automatically.
- `build.bat` closes a running macro by itself (asking for administrator rights if needed), retries the locked
  `dist` folder, and opens the new exe when the build is done.
- The code is split into the `fishing` package; the window title shows the version.

## 1.0.0

The original macro for the old vertical-bar fishing minigame (before the December 2026 update).
