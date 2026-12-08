---
name: log-update
description: Record a change the user wants (or one just finished) in CLAUDE.md's "Requested updates / TODO" list and change log, and commit. Use when the user asks for a feature/fix to be tracked, asks what's left to do, or after finishing a requested change.
---

# Track a requested update

- **New request:** add `- [ ] <what>` to "Requested updates / TODO" in CLAUDE.md, in the user's own words,
  shortened. Mark it *verify* if only the live game can confirm it.
- **Done:** change it to `- [x] YYYY-MM-DD <what>` and add a change-log line. Use today's date and say what
  changed and in which module.
- **Version:** every finished change bumps `VERSION` in `fishing/__init__.py` (MAJOR.MINOR.PATCH):
  MAJOR = the game's fishing UI changed and the macro was reworked, MINOR = new feature or setting,
  PATCH = fix or tuning. Several changes released together get one bump (the biggest kind).
  Add a `## X.Y.Z — YYYY-MM-DD` section at the top of `CHANGELOG.md` (player-facing wording) and update the
  version in the `README.md` heading.
- **"What's left?":** list the open `[ ]` items, with the *verify* ones separate (those need the user in-game).
- **Commit:** only when the user asks or agrees.
  - Use `& "C:\Program Files\Git\cmd\git.exe"`.
  - Stage the specific files, never `assets/settings.json`, `assets/debug/` or `assets/item_names.json`.
  - Run the sensitive-information scan from CLAUDE.md ("Privacy") on the staged diff first. If it finds
    anything, unstage or fix it and tell the user. The repo is public.
  - Use one short line that states the point of the change. No "Co-Authored-By" or other author lines.
- **Push** only when the user asks or agrees: tag the release commit `vX.Y.Z` and push the branch and the tag
  (`git push origin main` then `git push origin vX.Y.Z`).
