# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is
A Windows-only desktop pet (Python 3.10+, tkinter, Pillow). A pixel character walks on top of
the taskbar and on window tops, fights slimes, levels up, naps, chases the cursor, can be
petted, talks in speech bubbles, and can be dragged/thrown. Public repo:
`ChocoBeef1234/Pixel-Desktop-Pet`. There is no build step, no test suite and no linter config.

## Rules for every change
- Build on the existing codebase: extend the current modules, helpers and patterns
  (e.g. `pet.v` settings, `Character` loading, `boxed()` widgets) instead of writing parallel
  versions.
- Stay within Python's standard library, tkinter and Pillow. Do not add a new dependency to
  `requirements.txt`, a new framework, or code in another language unless the user asks for it.
- Windows features go through `ctypes` / `winreg`, as the existing helpers do.

## Commands
```bash
pip install -r requirements.txt          # Pillow is the only dependency
pythonw meow_knight_pet.pyw               # run without a console (normal use)
python meow_knight_pet.pyw                # run with a console to see tracebacks
python character.py                       # sprite-slicing self-check (asserts)
```
- Importing `meow_knight_pet.pyw` runs assert-based self-checks (`clean_settings`,
  `level_from_xp`, `landing_surface`).
  To test helpers without starting the pet, load it with
  `importlib.machinery.SourceFileLoader("pet", "meow_knight_pet.pyw")`. The pet only
  starts under `__main__`.
- Only one pet can run at a time (named mutex). Launching again while it runs does not start
  a second pet. It signals the running one to open the Settings window. Kill the running
  `pythonw.exe` before testing startup changes.
- With `pythonw`, crashes are written to `error.log` (gitignored) and shown in a message box.

## Architecture
Three modules:

- **`meow_knight_pet.pyw`**: everything at runtime.
  - Win32 helpers through `ctypes`: work area, user idle time, fullscreen detection via
    `SHQueryUserNotificationState`, mutex, named event, Run-key autostart through `winreg`,
    cursor position, and visible top-level window rects (`visible_windows`, `window_rect`).
  - `Slime`, `Popup` (floating text) and `Bubble` (speech bubble) objects.
  - `DesktopPet`, the main state machine.
- **`character.py`**: loads a character folder into frames.
  - Reads `character.json`, or auto-detects animation roles from file names (`KEYWORDS`).
  - Slices sheets: strips, transparent gaps, auto-detected grids, GIF/WebP, folders of frames.
  - Normalizes frames, finds the body anchor, and builds fallbacks for missing animations.
- **`settings_window.py`**: the pixel-art Settings `Toplevel`.
  - Uses the bundled Silkscreen font from `fonts/`, loaded privately with
    `AddFontResourceExW(FR_PRIVATE)`.

Key ideas that span files:
- **Every sprite, slime and popup is its own overrideredirect, topmost Tk window.** Transparency
  comes from a color key (`KEY = "#010203"`). `key_photo()` hard-thresholds alpha, so edges
  stay crisp. Positions are set by changing each window's geometry every tick.
- **Main loop**: `DesktopPet.tick()` runs every `TICK_MS` (30 ms), then calls `update(dt)`
  (state machine) and `render()`.
  - Once a second it also checks three things: fullscreen apps (which hide and pause
    everything), calls (`call_active()`: mic/webcam in use per the `CapabilityAccessManager`
    registry keys) and the second-launch event (which opens Settings).
  - **Meeting mode**: `quiet()` is true in a call (if `meeting_mode` is on) or while the
    menu's "Do not disturb" is ticked. It silences `sfx()` and `say()` (break reminder
    waits), blocks `spawn_monster()`, limits `choose_action()` to walk/idle/nap, and
    `update_quiet()` poofs slimes on entry and hops on exit. New noisy features must
    respect it.
  - States are strings in `self.state`: idle, walk, chase, hunt, attack, guard, jump, dodge,
    fall, land, held, hurt, fainted, sleep, wake.
  - `update_social(dt)` handles petting, speech and the break reminder every tick.
  - Focus timer: `start_focus(seconds)` / `stop_focus()`, ticked by `update_focus()`.
    `self.focus_mode` is None, "focus" or "break". During "focus" there are no spawns,
    no `choose_action()` (it just idles) and `say()` stays quiet. A `Clock` overlay shows
    mm:ss. Away > `FOCUS_AWAY_S` pushes `focus_end` back. Finished sessions count in
    `focus_sessions`.
  - Animations run through `play()` / `advance()` using per-frame `ms`.
- **Window platforms**: the window list (`self.platforms`) refreshes on the once-a-second
  check. `self.ground` is the taskbar floor and `self.floor` is the surface the pet stands on
  now; `self.perch` is the window handle it stands on (or None). `track_perch()` rides along
  or calls `drop()`. Slimes stay on `self.ground`; the pet hops down to hunt them.
- **Sound**: `chip_wav()` renders the `SFX` note lists into 8-bit WAV bytes at startup
  (`sound_bank()`, rebuilt when `volume` changes). `DesktopPet.sfx(name)` plays one with
  `winsound` (async, from memory). It stays silent while hidden, muted or asleep (except
  `wake`), and soft sounds (`SFX_SOFT`) don't cut off one still playing. Call `self.sfx()`
  at the event site to add a sound.
- **Leveling**: XP lives in the `xp` setting. `level_from_xp()` derives the level, which adds
  max HP (`max_hp()`) and sword damage (`sword_damage()`). Kills within `COMBO_S` chain
  combos for bonus XP.
- **Achievements**: `ACHIEVEMENTS` holds (id, title, how, test). `check_achievements()`
  runs the tests on the once-a-second check; event-only ones (test None) call
  `self.unlock(id)` at the event site. Unlocked ids are a comma list in the `achievements`
  setting, read through `parse_achievements()`. Progress keys listed in `PROGRESS` survive
  "Reset all settings".
- **Workday moments**: `workday_moment()` (pure, self-checked) picks lunch / home / weekend
  from the clock and the `home_time` setting. `check_workday()` runs on the once-a-second
  check and fires each once a day, only while the user is active and not in a call or focus.
  `update_social()` also greets the user after `WELCOME_AWAY_S` away and runs the break
  reminder, whose bubble is clickable (`say(..., on_click=)` -> `break_done()`).
- **Office first**: the pet is for office workers. New features must stay quiet in calls
  (`quiet()`), during focus, and while hidden; sound stays off by default.
- **Scaling**: `build_frames()` scales the character so its idle height matches the Size
  setting. Pixel art gets whole-number scaling. `self.u` is the movement unit (1.0 is about a
  15 px sprite), and speeds, ranges and slime sizes are multiplied by it.
- **Settings model**:
  - `DEFAULTS`, `RANGES` and `CHOICES` define every setting.
  - `clean_settings()` validates the hand-editable `settings.json`, a trust boundary.
  - Values live in `pet.v` (a dict of tk Variables) shared by the right-click menu and the
    Settings window. Traces auto-save (an atomic write through `.tmp` + `os.replace`) and
    apply side effects, such as Size triggering `build_frames()`.
  - To add a setting: add it to `DEFAULTS` (plus `RANGES`/`CHOICES`), read it with
    `self.v[key].get()`, and add a control in `settings_window.py`.
- **Settings window rule**: register any trace on a pet variable with `self.watch()` so it's
  removed on close. Otherwise traces fire into destroyed widgets and trigger the crash
  handler.
- **Error handling**:
  - Errors in Tk callbacks go to `report_callback_exception`, which logs them and keeps the
    pet running.
  - An exception inside `tick()` is fatal: it logs, then destroys the root.

## Characters
- `characters/<name>/` holds sprite files plus an optional `character.json`.
- Animation roles: `idle` (required), `run`, `jump`, `dodge`, `attack` (a list),
  `hurt`, `sleep`.
- **Only `characters/slime_buddy/` is tracked by git.** Every other character folder
  (meow_knight, orc, soldier, crocodile) is gitignored and stays on the user's machine.
  `DEFAULT_CHARACTER` is `meow_knight`, but a fresh clone falls back to Slime Buddy.
- The full manifest format and troubleshooting are in `CHARACTERS.md`. Update it, and the
  README's "Add your own character" section, when slicing or manifest behavior changes.
- Slimes are drawn in code (`SLIME_ART` + `SLIME_VARIANTS`) and need no image files. The same
  palette sets the Settings window colors.
- The King Slime boss (`Slime(boss=True)`, `summon_boss()`, every `BOSS_EVERY` kills) adds
  `CROWN_ART` on top; loot treats (`Loot`, `LOOT_ART`) drop in `on_monster_killed(m)`.
  `boss_kills` counts boss wins.
