---
name: rebuild-exe
description: Rebuild dist\fishingmacro.exe from the current code with PyInstaller. Use when the user asks for a new exe/build, or after code changes they want to use as the exe.
---

# Rebuild the exe

`build.bat` is interactive (it ends with `pause`) and reinstalls libraries, so don't run it yourself. Run the
build step directly:

1. Check first:
   - `py -m compileall -q fishing fishingmacro.py`
   - pyflakes (see CLAUDE.md)
2. Close any running copy: `Stop-Process -Name fishingmacro -ErrorAction SilentlyContinue`.
   This needs the user's OK if it's running, because their macro would stop.
3. Build. Run it in the background; it takes about 1–2 min:
   ```powershell
   py -m PyInstaller --onefile --windowed --clean --uac-admin --name fishingmacro --noconfirm fishingmacro.py
   ```
   PyInstaller follows `from fishing.gui.app import main`, so the whole `fishing` package is bundled.
   No hidden imports are needed.
4. Check that `dist\fishingmacro.exe` exists and has a new timestamp.
   - The exe asks for admin rights, so don't launch it yourself.
   - The exe reads `assets\` next to itself or one folder up. `dist\` is one level below the project, so it
     finds the project's `assets\`.
5. Tick "Rebuild the exe" in CLAUDE.md's TODO list if it's there.
6. Tell the user where the exe is and that antivirus may flag it.
