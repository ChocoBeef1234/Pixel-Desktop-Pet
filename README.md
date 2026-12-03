# Pixel Desktop Pet

A small character that lives on top of your Windows taskbar. It wanders, jumps,
rolls, naps, climbs onto your windows, plays with your cursor, levels up, and
hunts down slimes that drop in from time to time.
**Bring your own character:** any sprite set can be the pet.

## Features
- Idle wandering, jumps, dodge rolls and attack practice
- Slimes spawn randomly (4 colors, occasional big ones) and your character hunts them
- Click the character to make it attack; click a slime to squish it yourself
- Drag the character to pick it up, release to drop or toss it
- Throw the character at slimes: a hard landing next to one deals damage
- Big slimes split into two small slimes when they're down to half health
- Every 25 kills a crowned **King Slime** drops in: tons of HP (more at higher levels),
  its own health bar, harder lunges, and it spits out two slimes at half health.
  Beat it for big XP. Summon one any time from the right-click menu or Settings
- Slimes sometimes drop treats (a heart heals 1 HP, a star gives XP; the King always
  drops a golden star). Your character walks over to grab them, or click one
- Floating damage numbers on every hit and a "+1" on every kill
- Levels up from slime kills: quick kills chain into combos for bonus XP, and
  every level-up heals it fully. Higher levels add max HP and sword damage
- 19 trophies to unlock (kill milestones, levels, combos, petting, climbing, King
  Slimes, focus sessions and a few secret-ish ones). Each unlock pops up over your pet, and the
  **Trophies** tab in Settings shows them all
- Slimes fight back: they lunge at your character, which takes a hit or rolls
  out of the way. Run out of HP and it faints, then gets back up a bit later.
  Turn this off with **Slimes fight back** in the right-click menu.
- Walks on your windows: now and then it leaps onto the top edge of an open
  window, rides along when you move it, and drops down when you close or
  minimize it (or when it walks off the edge). Toggle with **Walk on windows**.
- Falls asleep when you're away from the computer, wakes when you return
- Pet it: rest the cursor on your character for a second to get hearts (and +1 HP if hurt)
- Plays with your cursor: now and then it chases the mouse along the taskbar and
  pounces when it's right above
- Talks in little pixel speech bubbles: greets you, cheers kills, grumbles when it
  faints. Optional break reminder every 30-90 minutes of computer use: click the
  bubble when you've had your break for hearts and a little XP
- Made for the workday: it welcomes you back after you've been away, cheers you
  on Monday and Friday mornings, reminds you about lunch, and tells you when it's
  home time (or the weekend). Pick your home time in Settings, or turn it off
- Focus timer: start a 15/25/50 minute session from the right-click menu or
  Settings. A pixel countdown floats over your pet, slimes stay away and it sits
  quietly with you (it pauses if you're away 5+ minutes). When time's up it
  celebrates, gives XP, and counts down a 5-minute break
- Retro sound effects, off by default so it's office-safe (sword swings, hits, slime pops, combos, level ups,
  petting...), generated in code with no audio files. Low/Medium/High volume or off
- Gets out of the way: hides and pauses while a game, video or slideshow is
  fullscreen, and comes back when you leave it
- Meeting mode: while your microphone or webcam is in use (a call), or while
  "Do not disturb" is ticked in the right-click menu, it goes quiet: no sounds,
  no bubbles, slimes poof away and none appear, and it just strolls or naps.
  It does a little hop when the meeting is over
- Pixel-art **Settings** window for everything: character, size, nap timer,
  activity, window walking, speech bubbles, break reminder, spawn rate, max
  slimes, pet HP, start with Windows and more
- Right-click menu for quick actions: settings, slimes defeated, level, trophies, jump,
  nap, focus timer, spawn monster, summon King Slime, quick toggles, quit
- Remembers all your settings and progress: slimes and King Slimes defeated, level, trophies
- Only one pet runs at a time; if something goes wrong, details go to `error.log`

## Requirements
- Windows
- Python 3.10+ with tkinter
- Pillow: `pip install -r requirements.txt`

## Run
Double-click `meow_knight_pet.pyw`, or:

```
pythonw meow_knight_pet.pyw
```

Right-click the character and choose **Goodbye** to quit.

## Settings
Open the Settings window from the right-click menu, or just open
`meow_knight_pet.pyw` again while the pet is running. Changes apply and save
right away.

| Tab | What you can change |
|---|---|
| Pet | Character (with live preview), import or open the characters folder, size, nap when you're away, activity, walk on windows, speech bubbles, focus timer, break reminder, home time cheer |
| Monsters | Monsters on/off, spawn rate, max at once, spawn one now, summon King Slime, slimes fight back, pet HP, slimes defeated (with reset), King Slimes defeated, level and XP |
| Trophies | Every achievement (unlocked ones in gold; point at one to see how to get it), best combo, times petted, breaks taken and focus sessions |
| System | Start with Windows, hide in fullscreen apps, quiet during calls, sound effects and volume, reset all settings (keeps your character and all progress: kills, level, trophies) |

## Credits
The Settings window uses the [Silkscreen](https://github.com/googlefonts/silkscreen)
font by Jason Kottke, under the SIL Open Font License (`fonts/OFL.txt`).

## Add your own character
The pet comes with **Slime Buddy**, but any sprite set can be the pet.

1. **Put your sprites in a folder**, one file per animation, named by what it does:

   ```
   my_hero/
     idle.png      <- the only required one
     run.png
     jump.png
     attack.png    (or attack_1.png, attack_2.png ... for several attacks)
     hurt.png
     sleep.png
     dodge.png
   ```

   Names like `Hero_Walk.gif` or `knightAttack2.png` are recognised too.

2. **Check the sprites meet these requirements:**
   - Transparent background (PNG, GIF or WebP)
   - Drawn facing right, or set `"facing": "left"` in `character.json`
   - Each file is a strip of frames, an animated GIF, or a folder of numbered frames.
     Strips of square frames, frames separated by transparent gaps, and grid sheets
     (rows × columns of frames) are sliced automatically.

3. **Import it:** right-click the pet → **Character → Import character folder...**
   and pick your folder. The pet shows which animations it found and switches to
   your character. Anything missing falls back to another animation, so even a
   single idle image works.

4. **Fine-tune (optional):** the import creates a `character.json` in
   `characters/<your_character>/`. Edit it to change speed, facing, attack range
   or frame sizes, then pick the character again from the menu.

You can also copy a folder straight into `characters/` and it will appear in the
**Character** menu. Switch characters any time from the same menu.

See [CHARACTERS.md](CHARACTERS.md) for every option and troubleshooting tips.
`characters/slime_buddy/` is a minimal example with no config file at all.

The slime monsters are drawn in code, so they need no image files.
