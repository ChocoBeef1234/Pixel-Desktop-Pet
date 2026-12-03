"""
Meow Knight desktop pet.

A little character that lives on top of your taskbar.
  - Wanders, jumps, rolls and practises attacks on its own
  - Slimes drop in now and then; your character hunts them down
  - Left-click the character: it attacks (or wakes up if napping)
  - Left-click a slime: squish it yourself
  - Drag the character: pick it up; let go to drop / toss it
  - Right-click the character: menu (character, jump, nap, monsters, size, quit)
  - Falls asleep when you stop using the computer for a while
  - Hops onto and walks along the tops of your open windows

Characters live in the "characters" folder. See CHARACTERS.md to add your own.
Double-click this .pyw file to run without a console window.
"""
import array
import ctypes
import io
import json
import math
import os
import random
import re
import shutil
import sys
import time
import tkinter as tk
import traceback
import wave
import winreg
import winsound
from tkinter import filedialog, messagebox

try:
    from PIL import Image, ImageOps, ImageTk
except ImportError:      # pythonw has no console, so say it in a window
    tk.Tk().withdraw()
    messagebox.showerror("Pillow is missing",
                         "The desktop pet needs the Pillow library.\n\n"
                         "Open a terminal and run:\n\n    pip install pillow")
    raise SystemExit(1)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from character import (MANIFEST, Character, looks_like_character,  # noqa: E402
                       read_display_name)

CHAR_DIR = os.path.join(HERE, "characters")
SETTINGS_FILE = os.path.join(HERE, "settings.json")
ERROR_LOG = os.path.join(HERE, "error.log")
DEFAULT_CHARACTER = "meow_knight"
APP_ID = "MeowKnightPet"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

KEY = "#010203"          # transparent color key
KEY_RGB = (1, 2, 3)
TICK_MS = 30
AWAY_S = 180             # user inactivity that pauses monster spawns

# On-screen height of the idle pose for each size option.
SIZES = (("Small", 30), ("Medium", 45), ("Large", 60), ("Huge", 90))

FIRST_SPAWN_S = (10, 25)    # first monster arrives soon after launch
SPAWN_RATES = {"Rare": (90, 240), "Normal": (45, 150), "Often": (15, 45)}  # seconds between
NAP_CHOICES = (0, 1, 3, 5, 10)    # minutes away before it naps; 0 = never
ACTIVITY = {"Calm": 1.8, "Normal": 1.0, "Playful": 0.5}  # idle-time multiplier
BREAK_CHOICES = (0, 30, 45, 60, 90)  # minutes of use between break reminders; 0 = off
PET_HOVER_S = 1.0        # cursor resting on the pet this long counts as petting
PET_COOLDOWN_S = 10      # between petting rewards (hearts, +1 HP)
FOCUS_CHOICES = (15, 25, 50)   # focus timer lengths in minutes
FOCUS_BREAK_S = 5 * 60         # break countdown after a finished focus session
FOCUS_AWAY_S = 300             # away this long during focus pauses the timer


def mmss(seconds):
    """Countdown text: 1500 -> '25:00'; partial seconds round up so 0:00 means done."""
    return "%02d:%02d" % divmod(max(0, math.ceil(seconds)), 60)


assert [mmss(x) for x in (1500, 59.2, 0.4, 0, -3, 3000)] == \
    ["25:00", "01:00", "00:01", "00:00", "00:00", "50:00"], "mmss self-check"

# Things the pet says (speech bubbles)
QUIPS = {
    "kill": ["Take that!", "Squish!", "Too easy.", "Another one!", "For glory!"],
    "faint": ["Ugh...", "I'll be back...", "Just resting...", "Owie."],
    "wake": ["*yawn*", "Huh? I'm up!", "Nice nap.", "Morning!"],
    "pet": ["Purr...", "Hehe!", "More please!", "<3", "Mrrp!"],
    "chase": ["I'll get you!", "Mine!", "Come back!"],
    "welcome": ["Welcome back!", "You're back! Missed you.", "Yay, you're here!"],
    "lunch": ["Lunch time! Go eat something yummy.", "It's noon! Time for a food break."],
    "home": ["Home time! Great work today.", "Day's done! Time to log off?"],
    "weekend": ["It's the weekend! Great week!", "Friday done! Enjoy your weekend!"],
    "break_done": ["Feels better, right?", "Nice stretch!", "Good job looking after you!"],
    "break": ["Time for a break! Stretch a bit.", "Rest your eyes for a minute?",
              "Drink some water!", "Stand up and stretch!"],
}


def greeting(hour, wday=0):
    if 5 <= hour < 12 and wday in (0, 4):
        return "Happy Monday! You've got this." if wday == 0 else "Happy Friday! Almost there!"
    return ("Up late? Don't forget to sleep!" if hour < 5 else "Good morning!" if hour < 12
            else "Good afternoon!" if hour < 18 else "Good evening!")


HOME_TIMES = ("Off", "17:00", "17:30", "18:00", "18:30")
WELCOME_AWAY_S = 600     # away this long and it greets you when you're back


def workday_moment(t, home_time):
    """'lunch', 'home' or 'weekend' for a time.struct_time on a workday, else None."""
    if t.tm_wday >= 5:
        return None
    mins = t.tm_hour * 60 + t.tm_min
    if 12 * 60 <= mins < 12 * 60 + 30:
        return "lunch"
    if home_time != "Off":
        h, m = map(int, home_time.split(":"))
        if h * 60 + m <= mins < h * 60 + m + 30:
            return "weekend" if t.tm_wday == 4 else "home"
    return None


def _t(wday, h, m):
    return time.struct_time((2026, 1, 1, h, m, 0, wday, 1, -1))


assert [workday_moment(_t(1, 12, 10), "18:00"), workday_moment(_t(1, 18, 5), "18:00"),
        workday_moment(_t(4, 18, 5), "18:00"), workday_moment(_t(5, 12, 10), "18:00"),
        workday_moment(_t(1, 18, 5), "Off"), workday_moment(_t(1, 18, 30), "18:00")] == \
    ["lunch", "home", "weekend", None, None, None]
assert greeting(9, 0).startswith("Happy Monday") and greeting(9, 2) == "Good morning!"

# Sound effects: tiny chiptune WAVs built in memory at startup (no audio files).
SFX_VOLUMES = {"Low": 0.08, "Medium": 0.18, "High": 0.35}   # peak amplitude, 0..1
SFX_RATE = 11025
# Each sound is a list of notes: (start Hz, end Hz, ms, "sq" | "tri" | "noise").
SFX = {
    "swing": [(0, 0, 70, "noise")],
    "hit": [(220, 110, 70, "sq")],
    "pop": [(400, 900, 60, "sq"), (900, 1400, 60, "sq")],
    "hurt": [(300, 120, 150, "sq")],
    "faint": [(392, 392, 110, "tri"), (330, 330, 110, "tri"), (262, 200, 170, "tri")],
    "level": [(523, 523, 70, "sq"), (659, 659, 70, "sq"), (784, 784, 70, "sq"),
              (1047, 1047, 160, "sq")],
    "combo": [(660, 660, 50, "sq"), (990, 990, 70, "sq")],
    "slam": [(0, 0, 50, "noise"), (120, 50, 120, "tri")],
    "pet": [(880, 1100, 60, "tri")],
    "bubble": [(1200, 1500, 35, "tri")],
    "wake": [(392, 392, 70, "tri"), (523, 523, 70, "tri"), (659, 784, 120, "tri")],
}
SFX_SOFT = {"pet", "bubble"}     # these never cut off a sound that's still playing


def chip_wav(notes, volume, rate=SFX_RATE):
    """8-bit mono WAV bytes for a list of (start Hz, end Hz, ms, shape) notes."""
    buf = array.array("B")
    for f0, f1, ms, shape in notes:
        n, phase = int(rate * ms / 1000), 0.0
        for i in range(n):
            t = i / n
            phase = (phase + (f0 + (f1 - f0) * t) / rate) % 1.0
            if shape == "noise":
                s = random.uniform(-1, 1)
            elif not f0:
                s = 0.0                                     # rest
            elif shape == "sq":
                s = 1.0 if phase < 0.5 else -1.0
            else:
                s = 4 * abs(phase - 0.5) - 1
            env = min(1.0, i / 30) * (1 - t)                # no click, then fade out
            buf.append(int(128 + 127 * volume * env * s))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(rate)
        w.writeframes(buf.tobytes())
    return out.getvalue()


def sound_bank(volume):
    return {k: chip_wav(notes, SFX_VOLUMES[volume]) for k, notes in SFX.items()}


_wav = chip_wav([(440, 440, 100, "sq")], 0.5)
assert _wav[:4] == b"RIFF" and _wav[8:16] == b"WAVEfmt " and len(_wav) == 44 + 1102, \
    "chip_wav self-check"
assert all(sum(n[2] for n in v) < 400 for v in SFX.values()), "sounds stay short"


# Everything the Settings window can change (saved in settings.json).
DEFAULTS = {"character": DEFAULT_CHARACTER, "size": "Medium", "monsters": True,
            "fight_back": True, "kills": 0, "spawn_rate": "Normal", "max_monsters": 3,
            "pet_hp": 5, "nap_after_min": 3, "activity": "Normal", "hide_fullscreen": True,
            "xp": 0, "window_walk": True, "speech": True, "break_reminder": 0,
            "achievements": "", "pets": 0, "best_combo": 0, "sound": False, "volume": "Low",
            "boss_kills": 0, "home_time": "18:00", "breaks": 0, "meeting_mode": True,
            "focus_sessions": 0}
RANGES = {"max_monsters": (1, 6), "pet_hp": (3, 10), "kills": (0, 10 ** 9),
          "xp": (0, 10 ** 9), "pets": (0, 10 ** 9), "best_combo": (0, 10 ** 9),
          "boss_kills": (0, 10 ** 9), "breaks": (0, 10 ** 9), "focus_sessions": (0, 10 ** 9)}
CHOICES = {"size": [s for s, _ in SIZES], "spawn_rate": list(SPAWN_RATES),
           "nap_after_min": list(NAP_CHOICES), "activity": list(ACTIVITY),
           "break_reminder": list(BREAK_CHOICES), "volume": list(SFX_VOLUMES),
           "home_time": list(HOME_TIMES)}

# Saved progress, kept by "Reset all settings"
PROGRESS = ("kills", "xp", "achievements", "pets", "best_combo", "boss_kills", "breaks",
            "focus_sessions")

# Leveling: XP from kills, quick kills chain into combos for bonus XP
COMBO_S = 3.0            # a kill within this long of the last one extends the combo
LEVEL_CAP = 99


def xp_for_level(n):
    """Total XP needed to reach level n (1 -> 0, 2 -> 10, 3 -> 30, 4 -> 60...)."""
    return 5 * n * (n - 1)


def level_from_xp(xp):
    n = 1
    while n < LEVEL_CAP and xp >= xp_for_level(n + 1):
        n += 1
    return n


assert [level_from_xp(x) for x in (0, 9, 10, 29, 30, 60)] == [1, 1, 2, 2, 3, 4]
assert level_from_xp(10 ** 9) == LEVEL_CAP


# Achievements: (id, title, how to get it, test). test(pet) is checked once a second;
# None means the game unlocks it from an event (see unlock() calls).
ACHIEVEMENTS = [
    ("first_blood", "First Blood", "Defeat a slime", lambda p: p.v["kills"].get() >= 1),
    ("slayer", "Slime Slayer", "Defeat 100 slimes", lambda p: p.v["kills"].get() >= 100),
    ("legend", "Living Legend", "Defeat 1000 slimes", lambda p: p.v["kills"].get() >= 1000),
    ("level5", "Getting Strong", "Reach level 5", lambda p: p.level() >= 5),
    ("level10", "Veteran", "Reach level 10", lambda p: p.level() >= 10),
    ("level25", "Champion", "Reach level 25", lambda p: p.level() >= 25),
    ("combo3", "Triple Squish", "Get a 3-kill combo", lambda p: p.v["best_combo"].get() >= 3),
    ("combo5", "Unstoppable", "Get a 5-kill combo", lambda p: p.v["best_combo"].get() >= 5),
    ("pet1", "Head Pats", "Pet your pet", lambda p: p.v["pets"].get() >= 1),
    ("pet50", "Best Friends", "Pet it 50 times", lambda p: p.v["pets"].get() >= 50),
    ("climber", "Climber", "Stand on top of a window", lambda p: p.perch is not None),
    ("faint", "Tis But a Scratch", "Faint in battle", lambda p: p.state == "fainted"),
    ("night_owl", "Night Owl", "Keep it company after midnight",
     lambda p: time.localtime().tm_hour < 4),
    ("slam", "Air Mail", "Hurt a slime by throwing your pet at it", None),
    ("king", "Regicide", "Defeat a King Slime", lambda p: p.v["boss_kills"].get() >= 1),
    ("king10", "Kingslayer", "Defeat 10 King Slimes", lambda p: p.v["boss_kills"].get() >= 10),
    ("self_care", "Self Care", "Take 10 breaks when it reminds you",
     lambda p: p.v["breaks"].get() >= 10),
    ("focus1", "Deep Work", "Finish a focus session", lambda p: p.v["focus_sessions"].get() >= 1),
    ("focus10", "In the Zone", "Finish 10 focus sessions",
     lambda p: p.v["focus_sessions"].get() >= 10),
    ("focus50", "Focus Master", "Finish 50 focus sessions",
     lambda p: p.v["focus_sessions"].get() >= 50),
]
ACH_IDS = [a[0] for a in ACHIEVEMENTS]


def parse_achievements(text):
    """The saved comma list -> known ids in list order (unknown/duplicate ids dropped)."""
    got = set(text.split(","))
    return [i for i in ACH_IDS if i in got]


assert parse_achievements("slam,bogus,first_blood,slam") == ["first_blood", "slam"]
assert parse_achievements("") == []
assert len(set(ACH_IDS)) == len(ACH_IDS)


# Slimes fighting back
INVULN_S = 1.0           # safe time after taking a hit
FAINT_S = (6, 9)         # how long the pet stays knocked out
REGEN_EVERY_S = 20       # +1 HP this often when no slimes are around
DODGE_CHANCE = 0.35      # chance to roll away from an incoming lunge
LUNGE_CHANCE = 0.8       # chance a nearby slime's hop is an attack
GUARD_S = (0.5, 1.1)     # pet's pause between sword swings (gives slimes an opening)
LUNGE_RANGE = 70         # in movement units (* u)
GRAVITY = 2200           # px/s^2 for the falling pet
TOP_MARGIN = 40          # window tops closer than this to the screen top aren't platforms

# King Slime boss and loot
BOSS_EVERY = 25          # kills between automatic King Slime arrivals
LOOT_CHANCE = 0.2        # chance a slime drops a treat (the boss always does)
LOOT_LIFE_S = 20
LOOT_MAX = 4


def boss_hp(level):
    return 8 + 2 * level


assert [boss_hp(n) for n in (1, 10)] == [10, 28]

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


# --------------------------------------------------------------------------- #
# Windows helpers
# --------------------------------------------------------------------------- #
def make_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def work_area():
    """Primary monitor area excluding the taskbar."""
    r = _RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
    return r.left, r.top, r.right, r.bottom


_WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


def window_rect(hwnd):
    """Visible frame (l, t, r, b) of a normal app window, or None if it is hidden,
    minimized, cloaked (other virtual desktop), untitled, a tool/overlay window or tiny."""
    h = ctypes.c_void_p(hwnd)
    if not user32.IsWindowVisible(h) or user32.IsIconic(h) or \
            not user32.GetWindowTextLengthW(h):
        return None
    if user32.GetWindowLongW(h, -20) & 0xA0:     # WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT
        return None
    dwm = ctypes.windll.dwmapi
    cloaked = ctypes.c_int()
    if dwm.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4) == 0 and cloaked.value:
        return None
    r = _RECT()          # DWMWA_EXTENDED_FRAME_BOUNDS skips the invisible resize border
    if dwm.DwmGetWindowAttribute(h, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0 and \
            not user32.GetWindowRect(h, ctypes.byref(r)):
        return None
    if r.right - r.left < 120 or r.bottom - r.top < 60:
        return None
    return r.left, r.top, r.right, r.bottom


def visible_windows():
    """[(hwnd, l, t, r, b)] of other apps' windows, front to back (Z order)."""
    out, me = [], os.getpid()

    def each(hwnd, _):
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        rect = pid.value != me and window_rect(hwnd)
        if rect:
            out.append((hwnd,) + rect)
        return True

    user32.EnumWindows(_WNDENUMPROC(each), 0)
    return out


def landing_surface(wins, x, y0, y1, skip=None, top_min=-math.inf, top_max=math.inf):
    """Highest window top that feet moving from y0 down to y1 at x cross, and that no
    window in front covers there. wins is front to back. Returns (hwnd, top) or None."""
    best = None
    for i, (h, l, t, r, _b) in enumerate(wins):
        if h == skip or not (l <= x <= r and y0 <= t <= y1 and top_min < t < top_max):
            continue
        if any(l2 <= x <= r2 and t2 < t <= b2 for _, l2, t2, r2, b2 in wins[:i]):
            continue                                  # hidden behind a window in front
        if best is None or t < best[1]:
            best = (h, t)
    return best


_W = [(1, 0, 100, 200, 300), (2, 150, 50, 400, 500), (3, 0, 400, 400, 600)]
assert landing_surface(_W, 50, 90, 110) == (1, 100)
assert landing_surface(_W, 180, 40, 110) == (2, 50)      # both crossed: higher wins
assert landing_surface(_W, 300, 0, 450) == (2, 50)
assert landing_surface(_W, 300, 60, 450) is None         # 3's top is behind 2
assert landing_surface(_W, 100, 350, 450) == (3, 400)
assert landing_surface(_W, 50, 90, 110, skip=1) is None
assert landing_surface(_W, 50, 90, 110, top_min=100) is None


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def cursor_pos():
    p = _POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def user_idle_seconds():
    lii = _LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(lii)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    return ((kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0


def fullscreen_app_active():
    """True while a game, video or slideshow is fullscreen (same check Windows
    uses to hold back notifications)."""
    state = ctypes.c_int()
    try:
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return False
    except Exception:
        return False
    return state.value in (2, 3, 4)  # QUNS_BUSY, RUNNING_D3D_FULL_SCREEN, PRESENTATION_MODE


CALL_MAX_H = 12          # older "still in use" entries are stale (app crashed or updated)


def device_in_use(pairs, now):
    """(LastUsedTimeStart, LastUsedTimeStop) FILETIMEs per app: started recently and
    not stopped = in use now."""
    oldest = max(0, now - CALL_MAX_H * 3600 * 10 ** 7)
    return any(start > oldest and not stop for start, stop in pairs)


_h = 3600 * 10 ** 7
assert device_in_use([(5 * _h, 9 * _h), (7 * _h, 0)], 8 * _h), "device_in_use self-check"
assert not device_in_use([(5 * _h, 9 * _h), (0, 0)], 8 * _h)
assert not device_in_use([(1 * _h, 0)], 20 * _h), "stale entries ignored"

CONSENT_STORE = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"


def _usage_times(key):
    """Yield (start, stop) for every app under a ConsentStore device key."""
    i = 0
    while True:
        try:
            name = winreg.EnumKey(key, i)
        except OSError:
            return
        i += 1
        try:
            with winreg.OpenKey(key, name) as sub:
                if name == "NonPackaged":           # desktop apps live one level down
                    yield from _usage_times(sub)
                    continue
                yield (winreg.QueryValueEx(sub, "LastUsedTimeStart")[0],
                       winreg.QueryValueEx(sub, "LastUsedTimeStop")[0])
        except OSError:
            continue                                # missing value or no permission


def call_active():
    """True while any app is using the microphone or webcam (a call or meeting)."""
    for device in ("microphone", "webcam"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                CONSENT_STORE + "\\" + device) as key:
                now = int((time.time() + 11644473600) * 10 ** 7)   # as a FILETIME
                if device_in_use(list(_usage_times(key)), now):
                    return True
        except OSError:
            continue
    return False


def already_running():
    """Holds a named mutex for the life of the process; True if another pet has it."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # reliable GetLastError
    k32.CreateMutexW.restype = ctypes.c_void_p
    already_running.handle = k32.CreateMutexW(None, False, "Local\\" + APP_ID)
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def startup_command():
    if getattr(sys, "frozen", False):          # packaged .exe
        return '"%s"' % sys.executable
    exe = sys.executable
    windowless = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(windowless):
        exe = windowless
    return '"%s" "%s"' % (exe, os.path.abspath(__file__))


def startup_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_ID)
        return True
    except OSError:
        return False


def set_startup(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(k, APP_ID)
            except FileNotFoundError:
                pass


def log_crash(fatal=True):
    try:
        with open(ERROR_LOG, "w", encoding="utf-8") as fh:
            traceback.print_exc(file=fh)
    except OSError:
        pass
    messagebox.showerror("Desktop Pet stopped" if fatal else "Desktop Pet",
                         ("Something went wrong and the pet had to stop."
                          if fatal else "Something went wrong with that action.") +
                         "\n\nDetails were saved to:\n%s" % ERROR_LOG)


SETTINGS_EVENT = "Local\\%s.Settings" % APP_ID


def create_settings_event():
    """A second launch sets this event to ask the running pet to open Settings."""
    kernel32.CreateEventW.restype = ctypes.c_void_p
    return kernel32.CreateEventW(None, False, False, SETTINGS_EVENT)


def signal_settings_event():
    kernel32.OpenEventW.restype = ctypes.c_void_p
    h = kernel32.OpenEventW(0x0002, False, SETTINGS_EVENT)  # EVENT_MODIFY_STATE
    return bool(h) and bool(kernel32.SetEvent(ctypes.c_void_p(h)))


def make_overlay(window):
    window.overrideredirect(True)
    window.attributes("-topmost", True)
    window.attributes("-transparentcolor", KEY)
    window.config(bg=KEY)


def key_photo(img):
    """RGBA image -> PhotoImage on the transparent key color (hard edges)."""
    bg = Image.new("RGB", img.size, KEY_RGB)
    mask = img.getchannel("A").point(lambda v: 255 if v >= 128 else 0)
    bg.paste(img.convert("RGB"), (0, 0), mask)
    return ImageTk.PhotoImage(bg)


def list_characters():
    if not os.path.isdir(CHAR_DIR):
        return []
    return sorted(d for d in os.listdir(CHAR_DIR)
                  if looks_like_character(os.path.join(CHAR_DIR, d)))


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as fh:
            return clean_settings(json.load(fh))
    except Exception:
        return dict(DEFAULTS)


def clean_settings(raw):
    """settings.json is hand-editable: keep only known keys with sane values."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for k, d in DEFAULTS.items():
        v = raw.get(k, d)
        if type(v) is not type(d):          # also stops True sneaking in as 1
            v = d
        elif k in RANGES:
            v = min(RANGES[k][1], max(RANGES[k][0], v))
        elif k in CHOICES and v not in CHOICES[k]:
            v = d
        out[k] = v
    return out


assert clean_settings({"pet_hp": 99, "size": "Giant", "monsters": "yes",
                       "nap_after_min": True, "x": 1, "kills": 7,
                       "break_reminder": 20}) == dict(
    DEFAULTS, pet_hp=10, kills=7), "clean_settings self-check"
assert clean_settings(None) == DEFAULTS


# --------------------------------------------------------------------------- #
# Slime monster
# --------------------------------------------------------------------------- #
SLIME_ART = [
    "....oooooo....",
    "..oobbbbbboo..",
    ".obbhhbbbbbbo.",
    ".obhhbbbbbbbo.",
    "obbbwkbbbwkbbo",
    "obbbkkbbbkkbbo",
    "obbbbbbbbbbbbo",
    "obllbbbbbbbllo",
    ".ollllllllllo.",
    "..oooooooooo..",
]
# (outline, body, shade, highlight)
SLIME_VARIANTS = [
    ("#2a1838", "#7b4fc0", "#5a3596", "#d9c2ff"),  # purple
    ("#13301c", "#4fb36a", "#2f7f46", "#c9f5d3"),  # green
    ("#3a1420", "#d25a6e", "#9a3348", "#ffd0d8"),  # red
    ("#10283a", "#3fa7c9", "#2a7393", "#c8f0ff"),  # blue
]


# King Slime's crown, stacked on top of SLIME_ART (same width)
CROWN_ART = [
    "...y..yy..y...",
    "...yy.yy.yy...",
    "...yyyyyyyy...",
    "...yryyyyryd..",
    "...dddddddd...",
]
GOLD = {"y": "#ffd84a", "d": "#b8861a", "r": "#e0304a", "w": "#ffffff"}
# Loot treats: (art, palette)
LOOT_ART = {
    "heart": ([".rr.rr.",
               "rwrrrrr",
               "rrrrrrr",
               ".rrrrr.",
               "..rrr..",
               "...r..."], {"r": "#ff5a7a", "w": "#ffd0d8"}),
    "star": (["...y...",
              "..yyy..",
              "yyywyyy",
              ".yyyyy.",
              "..yyy..",
              ".yy.yy.",
              ".y...y."], {"y": "#8fd8ff", "w": "#ffffff"}),
    "gold": (["...y...",
              "..yyy..",
              "yyywyyy",
              ".yyyyy.",
              "..ydy..",
              ".yd.dy.",
              ".y...y."], GOLD),
}
assert {len(r) for r in CROWN_ART} == {len(SLIME_ART[0])}
assert all(len({len(r) for r in art}) == 1 for art, _ in LOOT_ART.values())


def _hex(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def pixel_image(art, pal):
    """Rows of palette letters -> RGBA image ('.' or unknown letters are clear)."""
    w, h = len(art[0]), len(art)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = img.load()
    for y, row in enumerate(art):
        for x, ch in enumerate(row.ljust(w, ".")):
            if ch in pal:
                px[x, y] = _hex(pal[ch]) + (255,)
    return img


def slime_image(colors, crown=False):
    outline, body, shade, hi = colors
    pal = {"o": outline, "b": body, "l": shade, "h": hi,
           "w": "#ffffff", "k": "#1a1020"}
    if crown:
        return pixel_image(CROWN_ART + SLIME_ART, dict(pal, **GOLD))
    return pixel_image(SLIME_ART, pal)


class Popup:
    """Floating text (damage numbers, +1, SPLIT!) that rises and fades."""
    LIFE = 0.8

    def __init__(self, pet, x, y, text, color, size=1.0, rise=28):
        self.pet = pet
        u = pet.u
        self.x = x + random.uniform(-4, 4) * u
        self.y0 = y
        self.rise = rise * u
        self.drift = random.uniform(-6, 6) * u
        self.t = 0.0
        self.gone = False
        pt = max(9, int((6 + 2.2 * u) * size))
        font = ("Consolas", pt, "bold")
        self.w = int(pt * (len(text) + 1) * 1.0) + 8
        self.h = int(pt * 2.0)
        self.win = tk.Toplevel(pet.root)
        make_overlay(self.win)
        c = tk.Canvas(self.win, width=self.w, height=self.h, bg=KEY,
                      highlightthickness=0, bd=0)
        c.pack()
        cx, cy = self.w / 2, self.h / 2
        c.create_text(cx + 1, cy + 1, text=text, fill="#140c1c", font=font)
        c.create_text(cx, cy, text=text, fill=color, font=font)
        self.last_alpha = None
        self.update(0)

    def update(self, dt):
        self.t += dt
        p = self.t / self.LIFE
        if p >= 1:
            self.destroy()
            return
        ease = 1 - (1 - p) ** 2
        x = self.x + self.drift * p
        y = self.y0 - self.rise * ease
        self.win.geometry("%dx%d+%d+%d" % (self.w, self.h, int(x - self.w / 2),
                                           int(y - self.h / 2)))
        alpha = round(1.0 if p < 0.55 else max(0.0, 1 - (p - 0.55) / 0.45), 2)
        if alpha != self.last_alpha:
            self.win.attributes("-alpha", alpha)
            self.last_alpha = alpha

    def destroy(self):
        self.gone = True
        try:
            self.win.destroy()
        except tk.TclError:
            pass


class Bubble:
    """Pixel speech bubble that floats above the pet's head for a few seconds."""
    PAPER, INK = "#f0e8ff", "#1a1020"

    def __init__(self, pet, text, life, on_click=None):
        self.pet, self.life, self.t, self.gone = pet, life, 0.0, False
        self.win = tk.Toplevel(pet.root)
        make_overlay(self.win)
        c = tk.Canvas(self.win, bg=KEY, highlightthickness=0, bd=0)
        c.pack()
        font = (pet.pixel_font, -16) if pet.pixel_font else ("Consolas", -13, "bold")
        tid = c.create_text(8, 7, text=text, anchor="nw", font=font, fill=self.INK,
                            width=220, justify="center")
        _, _, x1, y1 = c.bbox(tid)
        w, h = x1 + 8, y1 + 7
        cx = w // 2
        for x0, y0, x1, y1, col in ((2, 0, w - 2, h, self.INK), (0, 2, w, h - 2, self.INK),
                                    (2, 2, w - 2, h - 2, self.PAPER),       # notched box
                                    (cx - 5, h - 2, cx + 5, h + 3, self.INK),  # tail
                                    (cx - 3, h - 2, cx + 3, h + 1, self.PAPER),
                                    (cx - 2, h + 3, cx + 2, h + 6, self.INK)):
            c.create_rectangle(x0, y0, x1, y1, fill=col, width=0)
        c.tag_raise(tid)
        if on_click:
            c.config(cursor="hand2")
            c.bind("<Button-1>", lambda _e: (self.destroy(), on_click()))
        self.w, self.h = w, h + 6
        c.config(width=self.w, height=self.h)
        self.last_geom = None
        self.update(0)

    def update(self, dt):
        self.t += dt
        if self.gone or self.t >= self.life:   # gone: destroyed early (focus start, hidden)
            self.destroy()
            return
        p = self.pet
        left, _, right, _ = work_area()
        x = min(max(p.x - self.w / 2, left), right - self.w)
        y = p.feet_y - p.idle_h - 6 * p.u - self.h
        geom = "%dx%d+%d+%d" % (self.w, self.h, int(x), int(y))
        if geom != self.last_geom:
            self.win.geometry(geom)
            self.last_geom = geom

    def destroy(self):
        self.gone = True
        try:
            self.win.destroy()
        except tk.TclError:
            pass


class Clock:
    """Small pixel countdown (mm:ss) floating above the pet's head during focus/break."""

    def __init__(self, pet):
        self.pet = pet
        self.win = tk.Toplevel(pet.root)
        make_overlay(self.win)
        self.c = tk.Canvas(self.win, bg=KEY, highlightthickness=0, bd=0)
        self.c.pack()
        font = (pet.pixel_font, -16) if pet.pixel_font else ("Consolas", -14, "bold")
        self.shadow = self.c.create_text(3, 3, text="00:00", anchor="nw", font=font,
                                         fill="#140c1c")
        self.tid = self.c.create_text(2, 2, text="00:00", anchor="nw", font=font)
        _, _, x1, y1 = self.c.bbox(self.tid)
        self.w, self.h = x1 + 4, y1 + 3
        self.c.config(width=self.w, height=self.h)
        self.last = self.last_geom = None

    def update(self, text, color):
        if (text, color) != self.last:
            self.last = (text, color)
            self.c.itemconfig(self.shadow, text=text)
            self.c.itemconfig(self.tid, text=text, fill=color)
        p = self.pet
        left, _, right, _ = work_area()
        x = min(max(p.x - self.w / 2, left), right - self.w)
        y = p.feet_y - p.idle_h - 8 * p.u - self.h - (p.bubble.h if p.bubble else 0)
        geom = "%dx%d+%d+%d" % (self.w, self.h, int(x), int(y))
        if geom != self.last_geom:
            self.win.geometry(geom)
            self.last_geom = geom

    def destroy(self):
        try:
            self.win.destroy()
        except tk.TclError:
            pass


class Slime:
    def __init__(self, pet, x, big=None, colors=None, hp=None, feet_y=None, boss=False):
        self.pet = pet
        self.colors = colors or random.choice(SLIME_VARIANTS)
        self.boss = boss                   # King Slime: huge, crowned, own HP bar
        self.spat = False                  # boss already spat out its minions
        self.big = (random.random() < 0.25) if big is None and not boss else bool(big)
        self.hp = hp if hp is not None else (boss_hp(pet.level()) if boss
                                             else 4 if self.big else 2)
        self.max_hp = self.hp
        self.x = float(x)
        # Normal spawns drop in from above; split children start where told.
        self.feet_y = feet_y if feet_y is not None else pet.ground - random.uniform(220, 380)
        self.vx = self.vy = 0.0
        self.airborne = True
        self.landed = feet_y is not None   # split children are targetable at once
        self.attacking = False             # mid-lunge at the pet
        self.lunge_planned = False
        self.revenge = False               # was knocked back: lunge right after landing
        self.crouch = 0.0
        self.squash = 0.0
        self.flash = 0.0
        self.hop_timer = random.uniform(0.8, 2.0)
        self.t = random.uniform(0, 3)
        self.dead = False
        self.gone = False
        self.dead_t = 0.0
        self.particles = []
        self.last_geom = None

        self.win = tk.Toplevel(pet.root)
        make_overlay(self.win)
        self.canvas = tk.Canvas(self.win, bg=KEY, highlightthickness=0, bd=0)
        self.canvas.pack()
        self.img_id = self.canvas.create_image(0, 0, anchor="nw")
        if boss:
            self.bar_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#140c1c",
                                                       outline="#cfc6e0", tags="bar")
            self.bar_fg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#ff5a5a", width=0,
                                                       tags="bar")
        self.canvas.bind("<Button-1>", self.on_click)
        self.build()

    def build(self):
        s = max(1, round(self.pet.u * (2.2 if self.boss else 1.5 if self.big else 1.0)))
        base = slime_image(self.colors, crown=self.boss)
        w, h = base.size
        white = Image.new("RGBA", base.size, (255, 255, 255, 255))
        white.putalpha(base.getchannel("A"))

        def mk(img, sx, sy):
            size = (max(1, round(w * s * sx)), max(1, round(h * s * sy)))
            return key_photo(img.resize(size, Image.NEAREST)), size

        self.frames = {
            "normal": mk(base, 1.0, 1.0),
            "breathe": mk(base, 1.06, 0.92),
            "squash": mk(base, 1.25, 0.72),
            "stretch": mk(base, 0.82, 1.22),
            "flash": mk(white, 1.1, 0.9),
        }
        self.half_w = w * s / 2.0
        self.body_h = h * s
        self.px_scale = s
        self.cw = int(w * s * 3.2)
        self.ch = int(h * s * 3.0)
        self.canvas.config(width=self.cw, height=self.ch)
        self.last_geom = None

    # ---- interaction ----------------------------------------------------- #
    def on_click(self, _e):
        self.hit(1 if self.x >= self.pet.x else -1)

    def top_y(self):
        return self.feet_y - self.body_h

    def lunge(self, dist):
        """Jump so as to land right on the pet's current spot."""
        u = self.pet.u
        vy = (140 if self.boss else 110) * u
        flight = 2 * vy / 1500.0
        self.vy = -vy
        self.vx = dist / flight
        self.airborne = True
        self.attacking = True
        self.pet.incoming_lunge(self)

    def bounce_off(self, direction):
        u = self.pet.u
        self.vx = direction * 40 * u
        self.vy = -60 * u
        self.airborne = True

    def hit(self, direction, damage=1, color="#ffffff"):
        if self.dead:
            return
        self.hp -= damage
        self.flash = 0.16
        u = self.pet.u
        self.pet.sfx("hit")
        self.pet.popup(self.x, self.top_y(), str(damage), color,
                       size=1.0 + 0.25 * (damage - 1))
        winding_up = self.lunge_planned and self.crouch > 0 and not self.airborne
        if winding_up and self.hp > 0:
            return          # committed to its lunge: takes the hit without flinching
        push = (1.0 + 0.4 * (damage - 1)) * (0.4 if self.boss else 1.0)
        self.vx = direction * 55 * u * push
        self.vy = -55 * u * push
        self.airborne = True
        self.crouch = 0.0
        self.attacking = self.lunge_planned = False   # knocked out of its attack
        self.revenge = True
        if self.hp <= 0:
            self.die()
        elif self.boss and not self.spat and self.hp <= self.max_hp / 2:
            self.spat = True
            self.spawn_children()
            self.pet.popup(self.x, self.top_y() - 4 * u, "BLEGH!", "#8fd8ff", size=0.9)
        elif self.big and self.hp <= 2:
            self.split()

    def die(self):
        self.dead = True
        self.pet.on_monster_killed(self)
        self.pet.popup(self.x, self.top_y() - 6 * self.pet.u, "+1", "#7dff8a", rise=40)
        self.burst(24 if self.boss else 14 if self.big else 10)

    def split(self):
        """Big slime pops into two small 1-HP slimes that jump apart."""
        self.dead = True
        self.spawn_children()
        self.pet.popup(self.x, self.top_y() - 4 * self.pet.u, "SPLIT!", "#8fd8ff", size=0.9)
        self.burst(8)

    def spawn_children(self):
        u = self.pet.u
        for direction in (-1, 1):
            child = Slime(self.pet, self.x + direction * self.half_w * 0.5,
                          big=False, colors=self.colors, hp=1,
                          feet_y=min(self.feet_y, self.pet.ground) - 1)
            child.vx = direction * random.uniform(70, 95) * u
            child.vy = -random.uniform(110, 140) * u
            child.flash = 0.1
            self.pet.add_monster(child)

    def burst(self, count):
        self.canvas.itemconfig(self.img_id, state="hidden")
        self.canvas.delete("bar")
        cx, cy = self.cw / 2, self.ch - self.body_h / 2
        colors = [self.colors[1], self.colors[2], self.colors[3], "#ffffff"]
        for _ in range(count):
            size = random.choice((1, 1, 2)) * self.px_scale
            ang = random.uniform(math.pi * 1.05, math.pi * 1.95)
            spd = random.uniform(80, 200) * self.pet.u / 3
            rid = self.canvas.create_rectangle(cx, cy, cx + size, cy + size,
                                               fill=random.choice(colors), width=0)
            self.particles.append([rid, cx, cy, math.cos(ang) * spd,
                                   math.sin(ang) * spd, size])

    def destroy(self):
        self.gone = True
        try:
            self.win.destroy()
        except tk.TclError:
            pass

    # ---- simulation ------------------------------------------------------ #
    def update(self, dt):
        if self.dead:
            self.dead_t += dt
            for p in self.particles:
                p[4] += 500 * dt
                p[1] += p[3] * dt
                p[2] = min(p[2] + p[4] * dt, self.ch - p[5])
                shrink = max(0.0, 1 - self.dead_t / 0.9) * p[5]
                self.canvas.coords(p[0], p[1], p[2], p[1] + shrink, p[2] + shrink)
            if self.dead_t > 0.9:
                self.destroy()
            return

        u = self.pet.u
        ground = self.pet.ground
        self.t += dt
        self.flash = max(0.0, self.flash - dt)
        self.squash = max(0.0, self.squash - dt)

        if self.airborne:
            self.vy += 1500 * dt
            self.x += self.vx * dt
            self.feet_y += self.vy * dt
            if self.feet_y >= ground:
                self.feet_y = ground
                self.airborne = False
                self.landed = True
                self.vx = self.vy = 0.0
                self.squash = 0.3 if self.boss else 0.14   # the King lands heavy
                if self.attacking:
                    self.attacking = False
                    self.pet.slime_landed(self)
                elif self.revenge:          # shake it off and come right back
                    self.revenge = False
                    self.hop_timer = random.uniform(0.2, 0.45)
        elif self.crouch > 0:
            self.crouch -= dt
            if self.crouch <= 0:
                dist = self.pet.x - self.x
                if self.lunge_planned and abs(dist) < LUNGE_RANGE * u * 1.3:
                    self.lunge(dist)
                else:
                    if abs(dist) < 700 and random.random() < 0.7:
                        direction = 1 if dist > 0 else -1     # creep toward the hero
                    else:
                        direction = random.choice((-1, 1))
                    self.vx = direction * random.uniform(25, 45) * u * (0.6 if self.boss else 1)
                    self.vy = -random.uniform(90, 130) * u
                    self.airborne = True
                self.lunge_planned = False
        else:
            self.hop_timer -= dt
            if self.hop_timer <= 0:
                near = abs(self.pet.x - self.x) < LUNGE_RANGE * u and not self.pet.perch
                self.lunge_planned = (self.pet.fight_back.get() and near
                                      and random.random() < LUNGE_CHANCE)
                self.crouch = 0.32 if self.lunge_planned else 0.18  # longer wind-up = tell
                fighting = near and self.pet.fight_back.get()
                self.hop_timer = random.uniform(0.4, 0.9) if fighting else random.uniform(0.9, 2.4)

        left, _, right, _ = work_area()
        lo, hi = left + self.half_w, right - self.half_w
        if self.x < lo:
            self.x, self.vx = lo, abs(self.vx)
        elif self.x > hi:
            self.x, self.vx = hi, -abs(self.vx)

    def render(self):
        if self.dead:
            return
        if self.flash > 0:
            key = "flash"
        elif self.crouch > 0 or self.squash > 0:
            key = "squash"
        elif self.airborne:
            key = "stretch" if self.vy < 0 else "normal"
        else:
            key = "breathe" if int(self.t / 0.45) % 2 else "normal"
        photo, (w, h) = self.frames[key]
        self.canvas.itemconfig(self.img_id, image=photo)
        self.canvas.coords(self.img_id, (self.cw - w) / 2, self.ch - h)
        if self.boss:
            bw, bh = self.half_w * 1.6, max(3, self.px_scale)
            x0, y0 = (self.cw - bw) / 2, self.ch - self.body_h * 1.3 - bh
            self.canvas.coords(self.bar_bg, x0 - 1, y0 - 1, x0 + bw + 1, y0 + bh + 1)
            self.canvas.coords(self.bar_fg, x0, y0, x0 + bw * max(0, self.hp) / self.max_hp,
                               y0 + bh)
        geom = "%dx%d+%d+%d" % (self.cw, self.ch, int(self.x - self.cw / 2),
                                int(self.feet_y - self.ch))
        if geom != self.last_geom:
            self.win.geometry(geom)
            self.last_geom = geom


class Loot:
    """A treat a slime dropped: pops out, falls to the taskbar and bobs until the
    pet walks over it (or it's clicked). Vanishes after LOOT_LIFE_S."""

    def __init__(self, pet, x, y, kind):
        self.pet, self.kind = pet, kind
        self.x, self.y = float(x), float(y)
        self.vx, self.vy = random.uniform(-40, 40) * pet.u, -90 * pet.u
        self.t, self.landed, self.gone = 0.0, False, False
        art, pal = LOOT_ART[kind]
        s = max(1, round(pet.u))
        img = pixel_image(art, pal)
        self.photo = key_photo(img.resize((img.width * s, img.height * s), Image.NEAREST))
        self.w, self.h = img.width * s, img.height * s
        self.half_w = self.w / 2
        self.win = tk.Toplevel(pet.root)
        make_overlay(self.win)
        c = tk.Canvas(self.win, width=self.w, height=self.h, bg=KEY,
                      highlightthickness=0, bd=0, cursor="hand2")
        c.pack()
        c.create_image(0, 0, image=self.photo, anchor="nw")
        c.bind("<Button-1>", lambda _e: pet.collect(self))
        if pet.hidden:
            self.win.withdraw()
        self.update(0)

    def update(self, dt):
        self.t += dt
        if self.t >= LOOT_LIFE_S:
            self.destroy()
            return
        ground = self.pet.ground
        if not self.landed:
            self.vy += 1500 * dt
            self.x += self.vx * dt
            self.y += self.vy * dt
            if self.y >= ground:
                self.y, self.landed = ground, True
        left, _, right, _ = work_area()
        self.x = min(max(self.x, left + self.pet.half_w), right - self.pet.half_w)
        bob = math.sin(self.t * 4) * 2 * self.pet.u if self.landed else 0
        y = min(self.y, ground) - self.h - 2 * self.pet.u + bob
        self.win.geometry("%dx%d+%d+%d" % (self.w, self.h, int(self.x - self.half_w), int(y)))

    def destroy(self):
        self.gone = True
        try:
            self.win.destroy()
        except tk.TclError:
            pass


# --------------------------------------------------------------------------- #
# The pet
# --------------------------------------------------------------------------- #
class DesktopPet:
    def __init__(self):
        make_dpi_aware()
        self.root = tk.Tk()
        self.root.title("Desktop Pet")
        self.root.report_callback_exception = self.on_crash
        make_overlay(self.root)

        self.canvas = tk.Canvas(self.root, bg=KEY, highlightthickness=0, bd=0)
        self.canvas.pack()
        self.img_id = self.canvas.create_image(0, 0, anchor="nw")
        self.z_id = self.canvas.create_text(0, 0, text="", fill="#dfe9ff",
                                            font=("Consolas", 11, "bold"))
        self.bar_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#140c1c",
                                                   outline="#cfc6e0", state="hidden")
        self.bar_fg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#5be36b",
                                                   width=0, state="hidden")

        # One tk variable per setting, shared by the menu and the Settings window.
        var_type = {bool: tk.BooleanVar, int: tk.IntVar, str: tk.StringVar}
        self.v = {k: var_type[type(val)](value=val) for k, val in load_settings().items()}
        self.settings_win = None
        self.hp = self.max_hp()
        self.invuln = 0.0
        self.regen_t = 0.0
        self.hp_show_until = 0.0
        self.faint_until = 0.0
        self.char = None
        self.char_key = None
        self.char_var = self.v["character"]
        self.fight_back = self.v["fight_back"]
        self.monsters_on = self.v["monsters"]
        if not self.load_initial_character(self.char_var.get()):
            self.root.destroy()
            raise SystemExit(1)

        left, top, right, bottom = work_area()
        self.ground = bottom
        self.x = random.uniform(left + 150, right - 150)
        self.feet_y = float(bottom)
        self.floor = float(bottom)   # y of the surface the pet stands on
        self.perch = None            # hwnd of the window it stands on, None = taskbar
        self.perch_left = 0
        self.drop_from = None        # window it just hopped off (don't land on it again)
        self.platforms = []
        self.facing = random.choice((-1, 1))
        self.vx = self.vy = 0.0

        self.anim = None
        self.state = None
        self.state_t = 0.0
        self.timer = 0.0
        self.target_x = self.x
        self.nap_until = None
        self.last_time = time.perf_counter()

        self.press = None
        self.dragging = False
        self.grab_off = (0, 0)
        self.drag_hist = []

        self.monsters = []
        self.popups = []
        self.loot = []
        from settings_window import pixel_font_family
        self.pixel_font = pixel_font_family()
        self.bubble = None
        self.hover_t = 0.0
        self.pet_ready_at = 0.0
        self.active_s = 0.0
        self.was_away = False
        self.welcome_next = False
        self.moments_done = set()
        self.hit_done = True
        self.spawn_timer = random.uniform(*FIRST_SPAWN_S)
        self.combo = 0
        self.last_kill = -COMBO_S
        self.startup_on = tk.BooleanVar(value=startup_enabled())
        if self.startup_on.get():
            self.toggle_startup()      # refresh the path in case the folder moved
        self.hidden = False
        self.in_meeting = self.was_quiet = False
        self.dnd = tk.BooleanVar(value=False)   # manual "Do not disturb", not saved
        self.next_fullscreen_check = 0.0
        self.settings_event = create_settings_event()
        self.sounds = sound_bank(self.v["volume"].get())
        self.sfx_bytes, self.sfx_end = b"", 0.0
        self.focus_mode = None           # None, "focus" or "break"
        self.focus_end = self.focus_seen = 0.0
        self.focus_len = 0
        self.clock = None
        self.cheer = 0                   # happy jumps left after a finished session
        self.focus_label = tk.StringVar(value="Focus 25 min")   # menu + Settings button

        self.build_menu()
        self.build_frames()
        for var in self.v.values():
            var.trace_add("write", lambda *_: self.save_settings())
        self.v["size"].trace_add("write", lambda *_: self.build_frames())
        self.v["volume"].trace_add("write", lambda *_: setattr(
            self, "sounds", sound_bank(self.v["volume"].get())))
        self.v["kills"].trace_add("write", lambda *_: self.menu.entryconfig(
            self.kills_index, label="Slimes defeated: %d" % self.v["kills"].get()))
        self.v["achievements"].trace_add("write", lambda *_: self.menu.entryconfig(
            self.ach_index, label=self.ach_label()))
        self.v["xp"].trace_add("write", lambda *_: self.menu.entryconfig(
            self.level_index, label=self.level_label()))

        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Button-3>", self.on_menu)

        self.enter_idle()
        self.root.after(TICK_MS, self.tick)
        now = time.localtime()
        self.root.after(1200, lambda: self.say(greeting(now.tm_hour, now.tm_wday)))

    # ---- characters ------------------------------------------------------ #
    def load_initial_character(self, wanted):
        keys = list_characters()
        order = [k for k in (wanted, DEFAULT_CHARACTER) if k in keys]
        order += [k for k in keys if k not in order]
        errors = []
        for key in order:
            try:
                self.char = Character(os.path.join(CHAR_DIR, key))
                self.char_key = key
                self.char_var.set(key)
                return True
            except Exception as e:
                errors.append("%s: %s" % (key, e))
        os.makedirs(CHAR_DIR, exist_ok=True)
        messagebox.showerror(
            "No character",
            "No usable character was found in:\n%s\n\n%s\n\nAdd a character folder "
            "(see CHARACTERS.md) and start again." % (CHAR_DIR, "\n".join(errors)))
        try:
            os.startfile(CHAR_DIR)
        except Exception:
            pass
        return False

    def switch_character(self, key):
        try:
            char = Character(os.path.join(CHAR_DIR, key))
        except Exception as e:
            messagebox.showerror("Can't load character", "%s\n\n%s" % (key, e),
                                 parent=self.root)
            self.char_var.set(self.char_key)
            return
        self.char = char
        self.char_key = key
        self.char_var.set(key)
        self.build_frames()
        self.enter_idle()

    def import_character(self):
        src = filedialog.askdirectory(parent=self.root,
                                      title="Choose the folder with your character's sprites")
        if not src:
            return
        try:
            char = Character(src)
        except Exception as e:
            messagebox.showerror(
                "Can't use that folder",
                "%s\n\nRequirements:\n- At least an idle animation (e.g. idle.png)\n"
                "- PNG/GIF/WebP sprite sheets, animated GIFs, or folders of frames\n"
                "- Transparent background\n\nSee CHARACTERS.md for details." % e,
                parent=self.root)
            return
        base = re.sub(r"[^A-Za-z0-9_-]+", "_",
                      os.path.basename(os.path.normpath(src))).strip("_").lower() or "character"
        dest, i = os.path.join(CHAR_DIR, base), 2
        while os.path.exists(dest):
            dest, i = os.path.join(CHAR_DIR, "%s_%d" % (base, i)), i + 1
        os.makedirs(dest)
        for rel in set(char.files_used()):
            s, d = os.path.join(src, rel), os.path.join(dest, rel)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            if os.path.isdir(s):
                shutil.copytree(s, d)
            else:
                shutil.copy2(s, d)
        mpath = os.path.join(dest, MANIFEST)
        if char.detected:
            with open(mpath, "w", encoding="utf-8") as fh:
                json.dump(char.manifest, fh, indent=2)
        else:
            shutil.copy2(os.path.join(src, MANIFEST), mpath)
        messagebox.showinfo(
            "Character imported",
            "%s\n\nTo fine-tune it (speed, facing, frame sizes), edit:\n%s"
            % (char.summary(), mpath), parent=self.root)
        self.switch_character(os.path.basename(dest))

    def save_settings(self):
        try:
            tmp = SETTINGS_FILE + ".tmp"   # write then swap, so a power cut can't blank it
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({k: v.get() for k, v in self.v.items()}, fh, indent=2)
            os.replace(tmp, SETTINGS_FILE)
        except Exception:
            pass

    def level(self):
        return level_from_xp(self.v["xp"].get())

    def max_hp(self):
        return self.v["pet_hp"].get() + (self.level() - 1) // 3   # +1 HP every 3 levels

    def sword_damage(self):
        return 1 + (self.level() - 1) // 5

    def reset_settings(self):
        """Back to defaults; keeps the chosen character and all progress."""
        for k, d in DEFAULTS.items():
            if k not in ("character",) + PROGRESS:
                self.v[k].set(d)

    def open_settings(self):
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.deiconify()
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        from settings_window import SettingsWindow
        self.settings_win = SettingsWindow(self, [slime_image(c) for c in SLIME_VARIANTS])

    def toggle_startup(self):
        try:
            set_startup(self.startup_on.get())
        except OSError as e:
            self.startup_on.set(startup_enabled())
            messagebox.showerror("Start with Windows",
                                 "Couldn't change the startup setting:\n%s" % e,
                                 parent=self.root)

    def on_crash(self, *_exc):
        log_crash(fatal=False)   # a failed click or menu action: report it, keep running

    def set_hidden(self, hide):
        if hide == self.hidden:
            return
        self.hidden = hide
        if hide:
            winsound.PlaySound(None, 0)          # stop whatever is playing
        if self.bubble:
            self.bubble.destroy()
        for w in [self.root] + [o.win for o in self.monsters + self.popups + self.loot
                                + ([self.clock] if self.clock else [])]:
            try:
                w.withdraw() if hide else w.deiconify()
            except tk.TclError:
                pass

    # ---- menu ------------------------------------------------------------ #
    def build_menu(self):
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Settings...", command=self.open_settings)
        self.menu.add_command(label="Slimes defeated: %d" % self.v["kills"].get(),
                              state="disabled")
        self.kills_index = self.menu.index("end")
        self.menu.add_command(label=self.level_label(), state="disabled")
        self.level_index = self.menu.index("end")
        self.menu.add_command(label=self.ach_label(), state="disabled")
        self.ach_index = self.menu.index("end")
        self.menu.add_separator()
        self.char_menu = tk.Menu(self.menu, tearoff=0, postcommand=self.fill_char_menu)
        self.menu.add_cascade(label="Character", menu=self.char_menu)
        self.menu.add_command(label="Jump!", command=lambda: self.start_jump(0))
        self.menu.add_command(label="Take a nap", command=self.start_nap)
        self.menu.add_command(label=self.focus_label.get(), command=self.toggle_focus)
        self.focus_index = self.menu.index("end")
        focus = tk.Menu(self.menu, tearoff=0)
        for m in FOCUS_CHOICES:
            focus.add_command(label="%d min" % m, command=lambda m=m: self.start_focus(m * 60))
        self.menu.add_cascade(label="Focus...", menu=focus)
        self.focus_menu_index = self.menu.index("end")
        self.menu.add_command(label="Spawn a monster", command=self.spawn_monster)
        self.menu.add_command(label="Summon King Slime", command=self.summon_boss)
        self.menu.add_checkbutton(label="Monsters appear", variable=self.v["monsters"])
        self.menu.add_checkbutton(label="Slimes fight back", variable=self.v["fight_back"])
        self.menu.add_checkbutton(label="Walk on windows", variable=self.v["window_walk"])
        self.menu.add_checkbutton(label="Sound", variable=self.v["sound"])
        self.menu.add_checkbutton(label="Do not disturb", variable=self.dnd)
        size = tk.Menu(self.menu, tearoff=0)
        for label, _ in SIZES:
            size.add_radiobutton(label=label, variable=self.v["size"], value=label)
        self.menu.add_cascade(label="Size", menu=size)
        self.menu.add_checkbutton(label="Start with Windows", variable=self.startup_on,
                                  command=self.toggle_startup)
        self.menu.add_separator()
        self.menu.add_command(label="Goodbye", command=self.root.destroy)

    def level_label(self):
        lv, xp = self.level(), self.v["xp"].get()
        if lv >= LEVEL_CAP:
            return "Level %d (max)" % lv
        return "Level %d  (%d/%d XP)" % (lv, xp - xp_for_level(lv),
                                         xp_for_level(lv + 1) - xp_for_level(lv))

    def ach_label(self):
        return "Trophies: %d/%d" % (len(parse_achievements(self.v["achievements"].get())),
                                    len(ACHIEVEMENTS))

    # ---- achievements ---------------------------------------------------- #
    def unlock(self, ach_id):
        got = parse_achievements(self.v["achievements"].get())
        if ach_id in got:
            return
        self.v["achievements"].set(",".join(parse_achievements(",".join(got + [ach_id]))))
        title = next(a[1] for a in ACHIEVEMENTS if a[0] == ach_id)
        self.popup(self.x, self.feet_y - self.idle_h - 30 * self.u, "TROPHY: " + title,
                   "#ffd84a", size=1.1, rise=60)
        self.say("Trophy unlocked: %s!" % title, life=4.5)
        self.sfx("level")

    def trophies(self):
        """[(title, how to get it, unlocked)] for the Settings window."""
        got = set(parse_achievements(self.v["achievements"].get()))
        return [(t, d, i in got) for i, t, d, _ in ACHIEVEMENTS]

    def check_achievements(self):
        got = set(parse_achievements(self.v["achievements"].get()))
        for ach_id, _t, _d, test in ACHIEVEMENTS:
            if ach_id not in got and test and test(self):
                self.unlock(ach_id)
                return      # one per check, so popups don't pile up

    def characters(self):
        """[(folder key, display name)] for menus and the Settings window."""
        return [(k, read_display_name(os.path.join(CHAR_DIR, k))) for k in list_characters()]

    def fill_char_menu(self):
        m = self.char_menu
        m.delete(0, "end")
        for key, name in self.characters():
            m.add_radiobutton(label=name, variable=self.char_var, value=key,
                              command=lambda k=key: self.switch_character(k))
        m.add_separator()
        m.add_command(label="Import character folder...", command=self.import_character)
        m.add_command(label="Open characters folder", command=self.open_char_dir)

    def open_char_dir(self):
        os.makedirs(CHAR_DIR, exist_ok=True)
        os.startfile(CHAR_DIR)

    # ---- frames ---------------------------------------------------------- #
    def build_frames(self):
        c = self.char
        target = dict(SIZES)[self.v["size"].get()]
        s = target / float(c.body_h)
        if c.pixel_art and s >= 1:
            s = max(1, round(s))           # whole-number scaling keeps pixels crisp
        self.s = s
        self.u = c.body_h * s / 15.0       # movement unit (1.0 ~ a 15px sprite at 1x)
        resample = Image.NEAREST if c.pixel_art else Image.LANCZOS
        src_left = c.facing == "left"

        cache, self.frames = {}, {}
        half_w, max_h = 0, 0
        for name, a in c.anims.items():
            out = []
            for f in a["frames"]:
                if id(f) not in cache:
                    size = (max(1, round(f.width * s)), max(1, round(f.height * s)))
                    img = f.resize(size, resample)
                    mir = ImageOps.mirror(img)
                    cache[id(f)] = (key_photo(mir if src_left else img),
                                    key_photo(img if src_left else mir), size)
                right, left, (w, h) = cache[id(f)]
                anchor = a["anchor"] * w / f.width
                ar = (w - anchor) if src_left else anchor
                out.append({"r": right, "l": left, "h": h, "ar": ar, "al": w - ar})
                half_w = max(half_w, ar, w - ar)
                max_h = max(max_h, h)
            self.frames[name] = out
        self.half_w = int(math.ceil(half_w)) + 2
        self.cw = self.half_w * 2
        self.ch = int(max_h + 18 * self.u)
        idle_h = max(f["h"] for f in self.frames["idle"])
        self.idle_h = idle_h
        self.bar_w = max(16, 14 * self.u)
        self.bar_h = max(3, round(2 * self.u))
        self.bar_y = self.ch - idle_h - 5 * self.u
        self.canvas.config(width=self.cw, height=self.ch)
        self.last_geom = None
        for m in getattr(self, "monsters", []):
            if not m.dead:
                m.build()

    # ---- animation ------------------------------------------------------- #
    def play(self, name, loop=False, seq=None):
        n = len(self.frames[name])
        self.anim = {
            "name": name,
            "seq": list(seq) if seq is not None else list(range(n)),
            "pos": 0,
            "t": 0.0,
            "loop": loop,
            "done": False,
            "ms": self.char.anims[name]["ms"],
        }

    def advance(self, dt):
        a = self.anim
        if a["done"]:
            return
        a["t"] += dt * 1000
        while True:
            ms = max(10.0, a["ms"][a["seq"][a["pos"]]])
            if a["t"] < ms:
                break
            a["t"] -= ms
            if a["pos"] + 1 < len(a["seq"]):
                a["pos"] += 1
            elif a["loop"]:
                a["pos"] = 0
            else:
                a["done"] = True
                break

    def frame_index(self):
        return self.anim["seq"][self.anim["pos"]]

    # ---- monsters -------------------------------------------------------- #
    def live_monsters(self):
        return [m for m in self.monsters if not m.dead and m.landed]

    def nearest_monster(self):
        live = self.live_monsters()
        return min(live, key=lambda m: abs(m.x - self.x)) if live else None

    def spawn_monster(self, boss=False):
        if self.quiet():
            return
        left, _, right, _ = work_area()
        x = random.uniform(left + 80, right - 80)
        for _ in range(12):  # prefer somewhere not right on top of the hero
            if abs(x - self.x) > 250:
                break
            x = random.uniform(left + 80, right - 80)
        self.add_monster(Slime(self, x, boss=boss))
        if boss:
            self.popup(x, self.ground - 60 * self.u, "KING SLIME!", "#ffd84a", size=1.5, rise=40)
        if self.state == "sleep" and self.nap_until:   # casual nap -> wake up
            self.start_wake()

    def summon_boss(self):
        if not any(m.boss and not m.dead for m in self.monsters):   # one King at a time
            self.spawn_monster(boss=True)

    def drop_loot(self, x, y, kind):
        while len(self.loot) >= LOOT_MAX:
            self.loot.pop(0).destroy()
        self.loot.append(Loot(self, x, y, kind))

    def collect(self, item):
        if item.gone:
            return
        item.destroy()
        head = self.feet_y - self.idle_h - 8 * self.u
        if item.kind == "heart":
            self.hp = min(self.max_hp(), self.hp + 1)
            self.hp_show_until = time.monotonic() + 3
            self.popup(self.x, head, "+1 HP", "#ff7ab0")
        else:
            xp = 10 if item.kind == "gold" else 3
            self.popup(self.x, head, "+%d XP" % xp, "#ffd84a")
            self.gain_xp(xp)

    def add_monster(self, m):
        self.monsters.append(m)

    def popup(self, x, y, text, color, size=1.0, rise=28):
        while len(self.popups) >= 15:
            self.popups.pop(0).destroy()
        self.popups.append(Popup(self, x, y, text, color, size, rise))

    def sfx(self, name):
        """Play a sound effect (never while hidden, muted, or asleep unless waking)."""
        now = time.monotonic()
        if self.hidden or self.quiet() or not self.v["sound"].get() or \
                (self.state == "sleep" and name != "wake") or \
                (name in SFX_SOFT and now < self.sfx_end):
            return
        # shortcut: winsound plays one sound at a time, so a new one cuts off the last;
        # mix into a single stream if overlapping sounds ever matter.
        self.sfx_bytes = self.sounds[name]   # SND_ASYNC reads this memory while it plays
        self.sfx_end = now + (len(self.sfx_bytes) - 44) / SFX_RATE
        try:
            winsound.PlaySound(self.sfx_bytes, winsound.SND_MEMORY | winsound.SND_ASYNC
                               | winsound.SND_NODEFAULT)
        except RuntimeError:
            pass                             # no audio device: stay silent

    def say(self, text, life=3.5, force=False, on_click=None):
        """Speech bubble above the pet (force: show even with speech turned off).
        Quiet in calls and while a focus session runs."""
        if self.hidden or self.quiet() or self.focus_mode == "focus" or \
                not (force or self.v["speech"].get()):
            return
        if text in QUIPS:
            text = random.choice(QUIPS[text])
        if self.bubble:
            self.bubble.destroy()
        self.bubble = Bubble(self, text, life, on_click)
        self.sfx("bubble")

    def update_social(self, dt):
        """Petting by resting the cursor on the pet, and break reminders."""
        cx, cy = cursor_pos()
        on_pet = (abs(cx - self.x) <= self.char.body_w * self.s * 0.6
                  and self.feet_y - self.idle_h <= cy <= self.feet_y)
        if on_pet and not self.press and self.state in ("idle", "walk", "sleep", "chase"):
            self.hover_t += dt
        else:
            self.hover_t = 0.0
        if self.hover_t >= PET_HOVER_S and time.monotonic() >= self.pet_ready_at:
            self.hover_t = 0.0
            self.pet_ready_at = time.monotonic() + PET_COOLDOWN_S
            self.v["pets"].set(self.v["pets"].get() + 1)
            top = self.feet_y - self.idle_h
            for rise in (26, 36, 46):
                self.popup(self.x, top, "\u2665", "#ff7ab0", rise=rise)
            self.sfx("pet")
            if self.hp < self.max_hp():
                self.hp += 1
                self.hp_show_until = time.monotonic() + 3
            if self.state != "sleep":              # sleeping pets just enjoy it
                self.enter_idle(2.0, 4.0)
                self.say("pet")

        idle = user_idle_seconds()
        if idle >= WELCOME_AWAY_S:
            self.was_away = True
        elif idle < 2 and self.was_away:
            self.was_away = False
            if self.state == "sleep":              # a napping pet greets you as it wakes
                self.welcome_next = True
            else:
                self.say("welcome")
                if self.state in ("idle", "walk"):
                    self.start_jump(0)
        if idle > 300:                             # five minutes away counts as a break
            self.active_s = 0.0
        elif idle < 60:
            self.active_s += dt
        every = self.v["break_reminder"].get() * 60
        if every and self.active_s >= every and not self.quiet():   # postponed in calls
            self.active_s = 0.0
            self.say(random.choice(QUIPS["break"]) + "\n(click me when done)", life=30,
                     force=True, on_click=self.break_done)

    def break_done(self):
        """The user clicked the break reminder: thank them for looking after themselves."""
        self.v["breaks"].set(self.v["breaks"].get() + 1)
        for rise in (26, 36, 46):
            self.popup(self.x, self.feet_y - self.idle_h, "\u2665", "#ff7ab0", rise=rise)
        self.sfx("pet")
        self.gain_xp(2)
        self.say("break_done")

    def check_workday(self):
        """Lunch, home-time and weekend cheers, once each per day, only when you're here."""
        t = time.localtime()
        moment = workday_moment(t, self.v["home_time"].get())
        key = (t.tm_yday, moment)
        if moment and key not in self.moments_done and user_idle_seconds() < 60 \
                and not self.quiet() and self.focus_mode != "focus":  # cheer after
            self.moments_done.add(key)
            self.say(moment, life=6)
            if self.state in ("idle", "walk"):
                self.start_jump(0)

    # ---- focus timer ----------------------------------------------------- #
    def toggle_focus(self):
        if self.focus_mode:
            self.stop_focus()
        else:
            self.start_focus(25 * 60)

    def sync_focus_menu(self):
        label = {"focus": "Stop focus", "break": "Skip break"}.get(self.focus_mode,
                                                                   "Focus 25 min")
        self.focus_label.set(label)
        self.menu.entryconfig(self.focus_index, label=label)
        self.menu.entryconfig(self.focus_menu_index,
                              state="disabled" if self.focus_mode else "normal")

    def start_focus(self, seconds, mode="focus"):
        self.focus_mode, self.focus_len = mode, seconds
        self.focus_seen = time.monotonic()
        self.focus_end = self.focus_seen + seconds
        if not self.clock:
            self.clock = Clock(self)
        if mode == "focus":
            if self.bubble:
                self.bubble.destroy()
            for m in self.monsters:                # slimes poof away (no kill credit)
                if not m.dead:
                    m.dead = True
                    m.burst(8)
            if self.state in ("walk", "chase", "hunt", "guard", "attack"):
                self.enter_idle()
        self.sync_focus_menu()

    def stop_focus(self):
        self.focus_mode = None
        if self.clock:
            self.clock.destroy()
            self.clock = None
        self.sync_focus_menu()

    def finish_focus(self):
        self.v["focus_sessions"].set(self.v["focus_sessions"].get() + 1)
        self.gain_xp(max(1, round(5 * self.focus_len / 1500)))   # 5 XP per 25 min
        self.start_focus(FOCUS_BREAK_S, "break")
        self.popup(self.x, self.feet_y - self.idle_h - 14 * self.u, "FOCUS DONE!", "#7dff8a",
                   size=1.4, rise=50)
        if self.state == "sleep":
            self.start_wake()
        self.cheer = 3
        self.sfx("level")
        self.say("Focus done! Take a 5-minute break?", life=7, force=True)

    def update_focus(self):
        if not self.focus_mode:
            return
        now = time.monotonic()
        away = self.focus_mode == "focus" and user_idle_seconds() > FOCUS_AWAY_S
        if away:                                   # paused: push the end back
            self.focus_end += now - self.focus_seen
        self.focus_seen = now
        left = self.focus_end - now
        if left <= 0:
            if self.focus_mode == "focus":
                self.finish_focus()
            else:
                self.stop_focus()
                self.say("Back to it?", life=6, force=True)
            return
        color = "#a99cc0" if away else "#7dff8a" if self.focus_mode == "break" else "#f0e8ff"
        self.clock.update(mmss(left), color)

    # ---- getting hurt ---------------------------------------------------- #
    def incoming_lunge(self, m):
        if self.state in ("idle", "walk", "chase", "hunt", "guard") and \
                random.random() < DODGE_CHANCE:
            self.facing = -1 if m.x > self.x else 1     # roll away from it
            self.set_state("dodge")
            self.play("dodge")

    def slime_landed(self, m):
        dx = m.x - self.x
        overlap = abs(dx) <= m.half_w + self.char.body_w * self.s * 0.5
        on_ground = self.feet_y >= self.ground - 2
        vulnerable = self.state in ("idle", "walk", "chase", "hunt", "attack", "land", "guard")
        if overlap and on_ground and vulnerable and self.invuln <= 0 \
                and self.fight_back.get():
            direction = -1 if dx > 0 else 1
            m.bounce_off(-direction)
            self.take_hit(direction, 2 if m.boss else 1)

    def take_hit(self, direction, damage=1):
        self.hp -= damage
        self.invuln = INVULN_S
        self.hp_show_until = time.monotonic() + 3
        self.popup(self.x, self.feet_y - self.idle_h - 8 * self.u, "-%d" % damage, "#ff5a5a")
        self.canvas.itemconfig(self.z_id, text="")
        if self.hp <= 0:
            self.hp = 0
            self.faint()
            self.sfx("faint")
            self.say("faint")
            return
        self.facing = -direction                       # look at the attacker
        self.vx = direction * 90 * self.u
        self.sfx("hurt")
        self.set_state("hurt")
        self.play("hurt")

    def faint(self):
        self.vx = 0.0
        self.feet_y = self.floor
        self.set_state("fainted")
        self.play("sleep", loop=self.char.sleep_loops)
        self.faint_until = time.monotonic() + random.uniform(*FAINT_S)

    def revive(self):
        self.hp = self.max_hp()
        self.hp_show_until = time.monotonic() + 3
        self.invuln = INVULN_S
        self.popup(self.x, self.feet_y - self.idle_h - 8 * self.u, "+HP", "#7dff8a")
        self.start_wake()

    def toss_impact(self, speed):
        """Pet landed after being thrown: hurt slimes near the landing spot."""
        if speed < 500:
            return
        damage = 2 if speed > 1400 else 1
        hit_any = False
        for m in [m for m in self.monsters if not m.dead]:
            dx = m.x - self.x
            if abs(dx) - m.half_w <= 14 * self.u:
                m.hit(1 if dx >= 0 else -1, damage, color="#ffb347")
                hit_any = True
        if hit_any:
            self.popup(self.x, self.ground - 26 * self.u, "SLAM", "#ffb347", size=0.9)
            self.unlock("slam")
            self.sfx("slam")

    def on_monster_killed(self, m):
        kills = self.v["kills"].get() + 1
        self.v["kills"].set(kills)                        # traces update menu + save
        if m.boss or random.random() < LOOT_CHANCE:
            self.drop_loot(m.x, m.top_y(), "gold" if m.boss else
                           random.choice(("heart", "star")))
        if m.boss:
            self.v["boss_kills"].set(self.v["boss_kills"].get() + 1)
            self.popup(m.x, m.top_y() - 20 * self.u, "VICTORY!", "#ffd84a", size=1.6, rise=50)
            self.gain_xp(15 + self.level())
        elif kills % BOSS_EVERY == 0 and self.monsters_on.get():
            self.root.after(1500, self.summon_boss)
        now = time.monotonic()
        self.combo = self.combo + 1 if now - self.last_kill <= COMBO_S else 1
        self.last_kill = now
        if self.combo > self.v["best_combo"].get():
            self.v["best_combo"].set(self.combo)
        head = self.feet_y - self.idle_h - 14 * self.u
        self.sfx("combo" if self.combo >= 2 else "pop")
        if self.combo >= 2:
            self.popup(self.x, head, "COMBO x%d" % self.combo, "#ffd84a",
                       size=min(1.6, 0.9 + 0.1 * self.combo), rise=36)
        self.gain_xp(min(self.combo, 5))

    def gain_xp(self, amount):
        before = self.level()
        self.v["xp"].set(min(RANGES["xp"][1], self.v["xp"].get() + amount))
        if self.level() > before:
            self.hp = self.max_hp()                       # level up heals fully
            self.hp_show_until = time.monotonic() + 3
            self.popup(self.x, self.feet_y - self.idle_h - 22 * self.u,
                       "LEVEL %d!" % self.level(), "#ffd84a", size=1.4, rise=50)
            self.sfx("level")
        if random.random() < 0.4:
            self.say("kill")

    def update_monsters(self, dt):
        if self.monsters_on.get() and self.focus_mode != "focus" and \
                user_idle_seconds() < AWAY_S:
            self.spawn_timer -= dt
            if self.spawn_timer <= 0:
                self.spawn_timer = random.uniform(*SPAWN_RATES[self.v["spawn_rate"].get()])
                if sum(not m.dead for m in self.monsters) < self.v["max_monsters"].get():
                    self.spawn_monster()
        for m in list(self.monsters):
            m.update(dt)
            if not m.gone:
                m.render()
        self.monsters = [m for m in self.monsters if not m.gone]
        for p in self.popups:
            p.update(dt)
        self.popups = [p for p in self.popups if not p.gone]
        on_ground = self.feet_y >= self.ground - 2 and not self.perch and             self.state not in ("held", "fainted", "sleep")
        for item in self.loot:
            item.update(dt)
            if on_ground and item.landed and not item.gone and                     abs(item.x - self.x) <= self.half_w + item.half_w:
                self.collect(item)
        self.loot = [item for item in self.loot if not item.gone]
        if self.bubble:
            self.bubble.update(dt)
            if self.bubble.gone:
                self.bubble = None

    def reach(self):
        return self.char.attack_reach * self.s

    def check_hit(self):
        a = self.anim
        if self.hit_done or a["name"] not in self.char.attacks:
            return
        if a["pos"] < self.char.anims[a["name"]].get("hit_frame", 0) and not a["done"]:
            return
        self.hit_done = True
        if self.perch:
            return              # up on a window: the slimes are far below
        for m in self.live_monsters():
            if m.attacking and m.feet_y < self.ground - 8 * self.u:
                continue        # sword passes under a slime that's high mid-lunge
            dx = m.x - self.x
            if abs(dx) - m.half_w <= self.reach() and dx * self.facing >= -m.half_w:
                dmg = self.sword_damage()
                m.hit(self.facing, dmg, color="#ffffff" if dmg == 1 else "#ffd84a")

    # ---- states ---------------------------------------------------------- #
    def set_state(self, st):
        self.state = st
        self.state_t = 0.0

    def enter_idle(self, min_s=2.5, max_s=7.0):
        self.set_state("idle")
        self.play("idle", loop=True)
        self.timer = random.uniform(min_s, max_s) * ACTIVITY[self.v["activity"].get()]
        self.feet_y = self.floor
        self.vx = 0.0
        self.canvas.itemconfig(self.z_id, text="")

    def enter_hunt(self):
        self.set_state("hunt")
        self.play("run", loop=True)

    def choose_action(self):
        left, _, right, _ = work_area()
        actions = [("walk", 45), ("idle", 22), ("jump", 10), ("dodge", 8),
                   ("attack", 12), ("nap", 3)]
        spot = self.v["window_walk"].get() and self.climb_target()
        if spot:
            actions.append(("climb", 5))
        cx, cy = cursor_pos()
        if self.perch is None and left <= cx <= right and \
                self.ground - 160 * self.u / 3 <= cy <= self.ground + 60:
            actions.append(("chase", 6))   # cursor is down by the taskbar: play with it
        if self.quiet():
            actions = [a for a in actions if a[0] in ("walk", "idle", "nap")]
        pick = random.choices([a for a, _ in actions],
                              weights=[w for _, w in actions])[0]
        if pick == "walk":
            dist = random.uniform(120, 500) * random.choice((-1, 1))
            self.target_x = min(max(self.x + dist, left + self.half_w),
                                right - self.half_w)
            if abs(self.target_x - self.x) < 30:
                self.enter_idle()
                return
            self.facing = 1 if self.target_x > self.x else -1
            self.set_state("walk")
            self.play("run", loop=True)
        elif pick == "jump":
            self.start_jump(random.choice((0, 0, 1)) * self.facing)
        elif pick == "dodge":
            if random.random() < 0.4:
                self.facing *= -1
            self.set_state("dodge")
            self.play("dodge")
        elif pick == "attack":
            self.start_attack()
        elif pick == "chase":
            self.set_state("chase")
            self.play("run", loop=True)
            self.timer = random.uniform(3, 6)
            if random.random() < 0.5:
                self.say("chase")
        elif pick == "nap":
            self.start_nap(random.uniform(20, 45))
        elif pick == "climb":
            self.climb(*spot)
        else:
            if random.random() < 0.3:
                self.facing *= -1
            self.enter_idle()

    def start_jump(self, direction):
        self.set_state("jump")
        self.play("jump")
        self.vx = direction * 70 * self.u

    def drop(self, vx=0.0, vy=0.0):
        """Leave the current surface and fall (or hop, with vy < 0)."""
        self.drop_from, self.perch = self.perch, None
        self.floor = self.ground
        if self.state == "fainted":
            # shortcut: a knocked-out pet snaps to the taskbar; add a limp tumble if wanted
            self.feet_y = self.ground
            return
        self.vx, self.vy = vx, vy
        self.set_state("fall")
        self.play("jump", seq=[self.char.fall_frame])

    def climb_target(self):
        """(x, top) of a window top within jumping reach, or None."""
        top_min = work_area()[1] + TOP_MARGIN
        edge = self.half_w * 2
        spots = []
        for h, l, t, r, _b in self.platforms:
            x = min(max(self.x, l + edge), r - edge)
            if h != self.perch and l + edge < r - edge and abs(x - self.x) < 400 and \
                    top_min < t < self.floor - 25 * self.u and self.floor - t < 200 * self.u \
                    and landing_surface(self.platforms, x, t, t) == (h, t):
                spots.append((x, t))
        return random.choice(spots) if spots else None

    def climb(self, x, top):
        """Leap so as to come down just onto the window top at (x, top)."""
        over = 12 * self.u                       # peak a little above the edge
        vy = math.sqrt(2 * GRAVITY * (self.floor - top + over))
        flight = (vy + math.sqrt(2 * GRAVITY * over)) / GRAVITY
        dx = x - self.x
        self.facing = 1 if dx >= 0 else -1
        self.drop(dx * 0.8 / (1 - math.exp(-0.8 * flight)), -vy)   # undo the air drag

    def track_perch(self):
        """Ride along with the window the pet stands on; fall when it moves away,
        closes, minimizes or the pet steps off its edge."""
        if self.perch is None:
            self.floor = self.ground
            return
        if self.state in ("held", "fall"):
            self.perch = None
            return
        r = self.v["window_walk"].get() and window_rect(self.perch)
        if r:
            if self.perch_left is not None:
                self.x += r[0] - self.perch_left
            self.feet_y += r[1] - self.floor
            self.perch_left, self.floor = r[0], r[1]
            if r[0] <= self.x <= r[2] and work_area()[1] + TOP_MARGIN < r[1] < self.ground:
                return  # shortcut: a window moved in front of the perch is ignored
        walking = self.state in ("walk", "hunt", "dodge")
        self.drop(self.facing * 28 * self.u if walking else 0.0)

    def start_attack(self):
        self.set_state("attack")
        self.play(random.choice(self.char.attacks))
        self.hit_done = False
        self.sfx("swing")

    def start_nap(self, seconds=None):
        if seconds is None:          # user went away: a proper rest heals fully
            self.hp = self.max_hp()
        self.feet_y = self.floor
        self.set_state("sleep")
        self.play("sleep", loop=self.char.sleep_loops)
        self.nap_until = (time.monotonic() + seconds) if seconds else None

    def start_wake(self):
        self.canvas.itemconfig(self.z_id, text="")
        self.sfx("wake")
        if self.state == "sleep":
            self.say("welcome" if self.welcome_next else "wake")
            self.welcome_next = False
        if self.char.sleep_loops:
            self.enter_idle()
            return
        self.set_state("wake")
        n = len(self.frames["sleep"])
        self.play("sleep", seq=range(n - 1, -1, -1))

    # ---- input ----------------------------------------------------------- #
    def on_press(self, e):
        self.press = (e.x_root, e.y_root)
        self.dragging = False
        self.grab_off = (e.x_root - self.x, e.y_root - self.feet_y)
        self.drag_hist = [(time.perf_counter(), e.x_root, e.y_root)]

    def on_drag(self, e):
        if not self.press or self.state == "fainted":
            return
        if not self.dragging:
            if abs(e.x_root - self.press[0]) + abs(e.y_root - self.press[1]) < 6:
                return
            self.dragging = True
            self.perch = None
            self.canvas.itemconfig(self.z_id, text="")
            self.set_state("held")
            self.play("hurt")
        self.x = e.x_root - self.grab_off[0]
        self.feet_y = e.y_root - self.grab_off[1]
        now = time.perf_counter()
        self.drag_hist.append((now, e.x_root, e.y_root))
        self.drag_hist = [p for p in self.drag_hist if now - p[0] < 0.1]

    def on_release(self, e):
        if self.dragging:
            vx = vy = 0.0
            if len(self.drag_hist) >= 2:
                (t0, x0, y0), (t1, x1, y1) = self.drag_hist[0], self.drag_hist[-1]
                if t1 - t0 > 0.005:
                    vx = (x1 - x0) / (t1 - t0)
                    vy = (y1 - y0) / (t1 - t0)
            lim = 1500
            self.vx = max(-lim, min(lim, vx))
            self.vy = max(-lim, min(lim, vy))
            self.set_state("fall")
            self.play("jump", seq=[self.char.fall_frame])
        else:
            if self.state == "sleep":
                self.start_wake()
            elif self.state in ("idle", "walk", "chase", "hunt", "guard"):
                self.start_attack()
        self.press = None
        self.dragging = False

    def on_menu(self, e):
        try:
            self.menu.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu.grab_release()

    # ---- main loop ------------------------------------------------------- #
    def quiet(self):
        """In a call or Do not disturb: no sounds, bubbles, slimes or rowdy moves."""
        return self.in_meeting or self.dnd.get()

    def update_quiet(self):
        was, now = self.was_quiet, self.quiet()
        self.was_quiet = now
        if now and not was:
            for m in self.monsters:
                if not m.dead:                     # poof away, no kill credit
                    m.dead = True
                    m.burst(6)
            if self.bubble:
                self.bubble.destroy()
                self.bubble = None
            if self.state in ("chase", "hunt", "attack", "guard", "dodge"):
                self.enter_idle()
        elif was and not now:
            if self.state in ("idle", "walk"):
                self.start_jump(0)                 # small happy hop
            self.say("Meeting over!")

    def tick(self):
        now = time.perf_counter()
        dt = min(now - self.last_time, 0.1)
        self.last_time = now
        if now >= self.next_fullscreen_check:
            self.next_fullscreen_check = now + 1.0
            self.set_hidden(self.v["hide_fullscreen"].get() and fullscreen_app_active())
            self.in_meeting = self.v["meeting_mode"].get() and call_active()
            self.update_quiet()
            self.platforms = visible_windows() if self.v["window_walk"].get() else []
            if not self.hidden:
                self.check_achievements()
                self.check_workday()
            if kernel32.WaitForSingleObject(ctypes.c_void_p(self.settings_event), 0) == 0:
                self.open_settings()       # someone opened the app again
        try:
            if not self.hidden:          # paused while a fullscreen app is up
                self.update(dt)
                self.render()
        except tk.TclError:
            return
        except Exception:    # the main loop is broken: the pet would freeze, so stop
            log_crash()
            self.root.destroy()
            return
        self.root.after(TICK_MS, self.tick)

    def update(self, dt):
        left, _, right, bottom = work_area()
        self.ground = bottom
        self.state_t += dt
        self.advance(dt)
        self.update_monsters(dt)
        self.track_perch()
        self.update_social(dt)
        self.update_focus()
        if self.cheer and self.state == "idle":    # focus done: happy jumps
            self.cheer -= 1
            self.start_jump(0)
        u = self.u
        st = self.state

        self.invuln = max(0.0, self.invuln - dt)
        self.hp = min(self.hp, self.max_hp())          # max HP may have been lowered
        if self.live_monsters() or st == "fainted" or self.hp >= self.max_hp():
            self.regen_t = 0.0
        else:
            self.regen_t += dt
            if self.regen_t >= REGEN_EVERY_S:
                self.regen_t = 0.0
                self.hp += 1
                self.hp_show_until = time.monotonic() + 3

        nap_after = self.v["nap_after_min"].get() * 60
        if nap_after and st not in ("sleep", "wake", "held", "fall", "hurt", "fainted") and \
                user_idle_seconds() > nap_after:
            self.start_nap()
            return

        if st in ("idle", "walk", "chase") and self.live_monsters():
            self.enter_hunt()
            st = self.state
        elif st in ("idle", "walk") and not self.perch:
            treat = min((i for i in self.loot if i.landed),
                        key=lambda i: abs(i.x - self.x), default=None)
            if treat and (st == "idle" or self.target_x != treat.x):   # go pick it up
                self.target_x = treat.x
                self.facing = 1 if treat.x > self.x else -1
                self.set_state("walk")
                self.play("run", loop=True)
                st = self.state

        if st == "idle":
            self.timer -= dt
            if self.timer <= 0 and self.focus_mode == "focus":
                if random.random() < 0.3:          # sit calmly, now and then look around
                    self.facing *= -1
                self.enter_idle(4.0, 9.0)
            elif self.timer <= 0:
                self.choose_action()

        elif st == "walk":
            step = 28 * u * dt
            if abs(self.target_x - self.x) <= step:
                self.x = self.target_x
                self.enter_idle()
            else:
                self.x += step * self.facing

        elif st == "chase":
            cx, cy = cursor_pos()
            dx = cx - self.x
            self.timer -= dt
            if self.timer <= 0 or cy < self.ground - 160 * u / 3 * 1.5:
                self.enter_idle()                  # bored, or the cursor got away
            elif abs(dx) < 12 * u and self.ground - 40 * u < cy < self.ground - self.idle_h:
                self.start_jump(0)                 # it's right above: pounce!
            elif abs(dx) > 6 * u:
                self.facing = 1 if dx > 0 else -1
                self.x += self.facing * min(52 * u * dt, abs(dx))

        elif st == "hunt":
            m = self.nearest_monster()
            if m is None:
                self.enter_idle(1.0, 3.0)
            elif self.perch:                         # hop down to the slimes first
                self.facing = 1 if m.x > self.x else -1
                self.drop(self.facing * 60 * u, -50 * u)
            else:
                dx = m.x - self.x
                if dx:
                    self.facing = 1 if dx > 0 else -1
                if abs(dx) - m.half_w <= self.reach() * 0.45:
                    self.start_attack()
                else:
                    self.x += self.facing * min(48 * u * dt, abs(dx))

        elif st == "jump":
            ms = self.char.anims["jump"]["ms"]
            a, b = self.char.air_frames
            air_start = sum(ms[:a]) / 1000.0
            air_len = max(0.05, sum(ms[a:b + 1]) / 1000.0)
            p = (self.state_t - air_start) / air_len
            if 0 <= p <= 1:
                self.feet_y = self.floor - 4 * 22 * u * p * (1 - p)
                self.x += self.vx * dt
            else:
                self.feet_y = self.floor
            if self.anim["done"]:
                self.enter_idle()

        elif st == "dodge":
            if not self.anim["done"]:
                self.x += self.facing * 55 * u * dt
            else:
                self.enter_idle()

        elif st == "attack":
            self.check_hit()
            if self.anim["done"]:
                if self.live_monsters():
                    self.set_state("guard")          # brief stance before the next swing
                    self.play("idle", loop=True)
                    self.timer = random.uniform(*GUARD_S)
                else:
                    self.enter_idle(1.5, 4.0)

        elif st == "guard":
            m = self.nearest_monster()
            if m is None:
                self.enter_idle(1.0, 3.0)
            else:
                if m.x != self.x:
                    self.facing = 1 if m.x > self.x else -1
                self.timer -= dt
                if self.timer <= 0:
                    self.enter_hunt()

        elif st == "fall":
            self.vy += GRAVITY * dt
            self.vx *= (1 - 0.8 * dt)
            self.x += self.vx * dt
            prev = self.feet_y
            self.feet_y += self.vy * dt
            if self.vx:
                self.facing = 1 if self.vx > 0 else -1
            spot = landing_surface(self.platforms, self.x, prev, self.feet_y, self.drop_from,
                                   work_area()[1] + TOP_MARGIN, self.ground)
            if spot or self.feet_y >= self.ground:
                if spot:
                    self.perch, self.floor = spot
                    self.perch_left = None       # track_perch reads the live position
                else:
                    self.floor = self.ground
                    self.toss_impact(math.hypot(self.vx, self.vy))
                self.feet_y = self.floor
                self.drop_from = None
                self.vx = self.vy = 0
                self.set_state("land")
                n = len(self.frames["jump"])
                self.play("jump", seq=range(max(0, n - 3), n))

        elif st == "land":
            if self.anim["done"]:
                self.enter_idle()

        elif st == "hurt":
            self.vx *= max(0.0, 1 - 6 * dt)
            self.x += self.vx * dt
            if self.anim["done"]:
                self.vx = 0.0
                if self.live_monsters():
                    self.enter_hunt()
                else:
                    self.enter_idle(1.0, 3.0)

        elif st == "fainted":
            if time.monotonic() > self.faint_until:
                self.revive()

        elif st == "sleep":
            if self.anim["done"] or (self.char.sleep_loops and self.state_t > 0.8):
                phase = self.state_t * 1.2
                zs = "z" * (1 + int(phase) % 3)
                self.canvas.itemconfig(self.z_id, text=zs)
            woke_by_timer = self.nap_until and time.monotonic() > self.nap_until
            woke_by_user = (self.nap_until is None and self.state_t > 3
                            and user_idle_seconds() < 1.0)
            if woke_by_timer or woke_by_user:
                self.start_wake()

        elif st == "wake":
            if self.anim["done"]:
                self.enter_idle()

        # Keep on screen; bounce off edges.
        lo, hi = left + self.half_w * 0.5, right - self.half_w * 0.5
        if self.x < lo:
            self.x = lo
            self.vx = abs(self.vx) * 0.5
            if st in ("walk", "chase"):
                self.enter_idle()
        elif self.x > hi:
            self.x = hi
            self.vx = -abs(self.vx) * 0.5
            if st in ("walk", "chase"):
                self.enter_idle()
        if st == "held":
            self.feet_y = min(self.feet_y, self.ground)

    def render(self):
        f = self.frames[self.anim["name"]][self.frame_index()]
        if self.facing >= 0:
            img, anchor = f["r"], f["ar"]
        else:
            img, anchor = f["l"], f["al"]
        self.canvas.itemconfig(self.img_id, image=img)
        self.canvas.coords(self.img_id, self.half_w - anchor, self.ch - f["h"])

        if self.canvas.itemcget(self.z_id, "text"):
            bob = math.sin(self.state_t * 2.0) * self.u
            zx = self.half_w + 8 * self.u * self.facing
            self.canvas.coords(self.z_id, zx, self.ch - f["h"] - 6 * self.u + bob)

        self.render_hp_bar()

        geom = "%dx%d+%d+%d" % (self.cw, self.ch,
                                int(self.x - self.half_w), int(self.feet_y - self.ch))
        if geom != self.last_geom:
            self.root.geometry(geom)
            self.last_geom = geom
        if self.monsters:
            self.root.lift()   # stay above slime windows

    def render_hp_bar(self):
        show = self.fight_back.get() and (
            self.hp < self.max_hp() or self.state == "fainted" or bool(self.live_monsters())
            or time.monotonic() < self.hp_show_until)
        if not show:
            self.canvas.itemconfig(self.bar_bg, state="hidden")
            self.canvas.itemconfig(self.bar_fg, state="hidden")
            return
        x0 = self.half_w - self.bar_w / 2
        y0 = self.bar_y
        self.canvas.coords(self.bar_bg, x0 - 1, y0 - 1, x0 + self.bar_w + 1, y0 + self.bar_h + 1)
        frac = self.hp / float(self.max_hp())
        color = "#5be36b" if frac > 0.6 else "#f2d548" if frac > 0.3 else "#ff5a5a"
        self.canvas.itemconfig(self.bar_bg, state="normal")
        if frac > 0:
            self.canvas.coords(self.bar_fg, x0, y0, x0 + self.bar_w * frac, y0 + self.bar_h)
            self.canvas.itemconfig(self.bar_fg, fill=color, state="normal")
        else:
            self.canvas.itemconfig(self.bar_fg, state="hidden")

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    if already_running():
        if not signal_settings_event():    # running pet opens its Settings window
            tk.Tk().withdraw()
            messagebox.showinfo("Desktop Pet", "Your pet is already running.\n\n"
                                "Right-click it and choose Goodbye to close it.")
        raise SystemExit(0)
    try:
        DesktopPet().run()
    except Exception:
        log_crash()
