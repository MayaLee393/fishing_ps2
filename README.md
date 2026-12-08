# Project Slayers 2 Fishing Macro — v2.0.0

A Windows macro for the fishing minigame in the Roblox game **Project Slayers 2**. It casts, hooks the fish when the
bite "!" shows, plays the reeling dial, and collects the catch with **T**. It also keeps an inventory of what you
caught and adds up your profit.

> **v2 is for the December 2026 fishing update** (the round reeling dial). The old vertical-bar minigame is
> v1 (git tag `v1.0.0`) and won't work with the current game.

## What it does

1. **Casts** with a left-click and waits for a bite.
2. **Hooks** the fish: when the yellow "!" appears, it clicks it.
3. **Reels**: keeps the needle in the green part of the dial until the 24 yellow dots are full.
   - Holding left-click moves the needle right; letting go, it falls back left. The macro holds the click in short
     pulses, longer the further left the needle is.
   - When the red-glowing **⌃⌃** arrow shows above the dial, the fish is about to surge right. The macro lets go
     straight away so the line doesn't snap.
   - When an **A** or **D** key lights up beside the dial, it taps that key.
4. **Collects**: reads the item name above the "Claim" prompt, adds it to the inventory, and holds **T**.
   Items you mark as "Don't collect" are left alone (the macro pauses and beeps).

## Getting started

### Option A: the exe

1. Double-click **`build.bat`**. It installs what it needs, builds `dist\fishingmacro.exe` and opens it.
   If the macro is already running, the build closes it first. Windows may ask for permission; click **Yes**.
2. The exe asks for administrator rights each time it starts. Click **Yes**, otherwise the game may ignore its
   clicks and key presses.

### Option B: run with Python

```
py -m pip install mss numpy keyboard pydirectinput pillow
py fishingmacro.py
```

### First time setup

1. Open the game and stand where you fish.
2. In the macro, go to **Detection → Auto-locate**, then cast and wait for the minigame. The macro finds the dial
   and saves where it is.
3. Press **F6** (or **Start**) and click into the game window before the countdown ends.

Press **F9** at any time to see where the macro is looking.

## Hotkeys

| Key | What it does |
|---|---|
| F6 | Start / stop |
| F7 | Quit |
| F8 | Save a debug screenshot |
| F9 | Show / hide where the macro looks |
| F10 | Reel now (reel-only mode) |

## The tabs

- **Run**: start/stop, how long to run, start delay, "stop if no catch for", and **reel-only mode** (you cast and
  hold T yourself; the macro only plays the dial).
- **Inventory**: everything you caught, with counts and prices, the "Don't collect" ticks, bait, and running profit.
  Unknown items show up as "Unknown 1", "Unknown 2"... — click **Rename** to name them.
- **Detection**: Auto-locate, manual region selection, and a detection test.
- **Settings**: timings, reeling tuning, and the "human error" level (0 = perfect, 10 = sloppy).

## Files

Everything is kept in the `assets` folder next to the program:

| File | What's in it |
|---|---|
| `settings.json` | Your settings. Delete it to go back to the defaults. |
| `item_names.json` | The inventory: items, counts, "Don't collect" ticks, name pictures. |
| `fishing_prices.json` | Prices of catches and bait (you can edit it). |
| `debug\` | Debug screenshots and a log of each reel (`minigame_*.csv`). Send these when something goes wrong. |

## Troubleshooting

- **Nothing happens in the game:** run the exe as administrator, and keep the game window in front
  (the macro pauses when another window is in front).
- **"Waiting for bite" forever / the dial isn't found:** run **Auto-locate** again. It's needed after changing the
  screen resolution, window size or the game's UI scale.
- **The build says the `dist` folder is in use:** close any Explorer window open in `dist`, then run `build.bat`
  again. Antivirus or OneDrive can also lock it; moving the project to `C:\fishing` helps.
- **Antivirus deletes the exe:** add the `dist` folder as an exception. Macro tools are often flagged by mistake.

## Versions

The version is shown in the window title and follows **MAJOR.MINOR.PATCH**:

- **MAJOR** goes up when the game's fishing UI changes and the macro has to be reworked for it
  (v1 = the old bar minigame, v2 = the December 2026 dial).
- **MINOR** goes up for a new feature or setting.
- **PATCH** goes up for a fix or tuning.

Each release is tagged in git (`v2.0.0`, ...). See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.
