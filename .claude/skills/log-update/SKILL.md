---
name: log-update
description: Record a change the user wants (or one just finished) in CLAUDE.md's "Requested updates / TODO" list and change log, and commit. Use when the user asks for a feature/fix to be tracked, asks what's left to do, or after finishing a requested change.
---

# Track a requested update

- **New request:** add `- [ ] <what>` to "Requested updates / TODO" in CLAUDE.md, in the user's own words,
  shortened. Mark it *verify* if only the live game can confirm it.
- **Done:** change it to `- [x] YYYY-MM-DD <what>` and add a change-log line. Use today's date and say what
  changed and in which module.
- **"What's left?":** list the open `[ ]` items, with the *verify* ones separate (those need the user in-game).
- **Commit:** only when the user asks or agrees.
  - Use `& "C:\Program Files\Git\cmd\git.exe"`.
  - Stage the specific files, never `assets/settings.json`.
  - Use a short message that says what changed for the player.
- Don't push. There's no remote, and pushing needs the user's OK.
