"""
Spotify Voice - desktop app.

A small window around the voice engine (spotify_voice.py): sign in with
Spotify, see what it heard, change settings, start with Windows.
"""

import os
import re
import sys
import time
import queue
import threading
import subprocess
import webbrowser
import math
import tkinter as tk
from tkinter import messagebox
import customtkinter as ctk

APP_NAME = "Spotify Voice"

# Each person connects their own free Spotify developer key during setup,
# so nothing personal is built into the app.
DEFAULT_CLIENT_ID = ""
REDIRECT_URI = "http://127.0.0.1:8888/callback"

DATA_DIR = os.path.join(os.getenv("APPDATA") or os.path.expanduser("~"), APP_NAME)
os.makedirs(DATA_DIR, exist_ok=True)
os.environ["SV_DATA_DIR"] = DATA_DIR
ENV_PATH = os.path.join(DATA_DIR, ".env")

FROZEN = getattr(sys, "frozen", False)
RES_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def _read_res(name, default=""):
    for folder in (RES_DIR, os.path.dirname(os.path.abspath(__file__))):
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                return f.read().strip()
        except Exception:
            pass
    return default


APP_VERSION = _read_res("version.txt", "1.0")
GITHUB_REPO = _read_res("update_repo.txt", "")          # "username/spotify-voice"
SETUP_NAME = "Spotify Voice Setup.exe"

DEFAULTS = {
    "SPOTIPY_CLIENT_ID": DEFAULT_CLIENT_ID,
    "SPOTIPY_CLIENT_SECRET": "",
    "SPOTIPY_REDIRECT_URI": REDIRECT_URI,
    "WAKE_WORD": "hey_jarvis",
    "WAKE_THRESHOLD": "0.5",
    "WHISPER_MODEL": "base.en",
    "MIC_INDEX": "",
    "SPOTIFY_DEVICE_NAME": "",
    "DUCK_VOLUME": "20",
    "VOLUME_STEP": "15",
    "SPEAK_REPLIES": "false",
    "VOICE": "jarvis",
    "JARVIS_VOICE": "bm_daniel:0.65,bm_fable:0.35",
    "JARVIS_SPEED": "0.95",
    "JARVIS_POLISH": "true",
    "SAY_SIR": "true",
    "KEEP_RUNNING": "true",
    "START_HIDDEN": "true",
    "KEEP_STATS": "true",
    "SONG_CARD": "true",
    "APP_MUSIC": "true",
    "GLASS": "false",
    "GLASS_TINT": "0.5",
    "GLASS_STYLE": "dark",
    "DUCK_ON_COMMAND": "true",
    "DUCK_FOR_TALK": "true",
    "DUCK_TALK_LEVEL": "30",
    "CHIME": "true",
    "CHIME_VOLUME": "0.12",
    "LASTFM_API_KEY": "",
}

WAKE_WORDS = {"Hey Jarvis": "hey_jarvis"}

# colours
# Apple-style dark palette (iOS system colours)
BG = "#000000"
CARD = "#1c1c1e"
CARD2 = "#2c2c2e"
LINE = "#38383a"
FG = "#ffffff"
MUTED = "#8e8e93"
GREEN = "#30d158"
GREEN_DK = "#28b04b"
AMBER = "#ff9f0a"
RED = "#ff453a"
BLUE = "#0a84ff"
GREY = "#48484a"
FONT = "Segoe UI Variable Display"   # closest Windows match to Apple's SF Pro


# ------------------------------------------------------------------ Liquid Glass look (optional)
# Windows blurs whatever is behind the window and shows it wherever we paint pure black;
# lighter colors are laid over it like panes of glass. The slider works like Apple's:
# left is clear, right is tinted, and it changes live.
GLASS_ON = False
GLASS_LIGHT = False
GLASS_STATE = 4                 # Windows' blurred acrylic
RIM = 0                         # keeps divider lines off a glass card's bright edge
_glass_windows = []


def use_glass_colors(light=False):
    global GLASS_ON, GLASS_LIGHT, RIM, RIM_COLOR, BG, FG, CARD, CARD2, LINE, MUTED, GREY, BLUE, RED, GREEN, GREEN_DK, AMBER, KNOB, PICKED
    GLASS_ON, GLASS_LIGHT, RIM = True, light, 1
    if light:
        # Dark text can't be drawn over see-through black, so light glass works the other way round:
        # everything is solid except this one background color, which Windows cuts out.
        BG, FG, CARD, CARD2, LINE = "#eeeef3", "#101014", "#ffffff", "#e9e9ee", "#dcdce2"
        MUTED, GREY, RIM_COLOR = "#4c4c54", "#c9c9d0", "#d3d3db"
        BLUE, RED, GREEN, GREEN_DK, AMBER = "#0066e0", "#d3261c", "#1f9e46", "#1a873b", "#b86200"
        KNOB, PICKED = "#a3a3ae", "#b9d5ff"
        ctk.set_appearance_mode("light")
    else:
        CARD, CARD2, LINE, MUTED, GREY = "#232327", "#3a3a40", "#46464c", "#d0d0d6", "#6a6a70"
        # colors wash out over glass, so lift them a little
        BLUE, RED = "#6cbcff", "#ff7a72"
        PICKED = "#0f55a8"


RIM_COLOR = "#6c6c76"
KNOB = "#ffffff"                 # switch and slider knobs
PICKED = "#0a6fd6"               # the chosen half of a two-way button


def Card(parent):
    """A rounded group. In glass mode it gets a bright rim, like light catching the edge."""
    if GLASS_ON:
        return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=20, border_width=1, border_color=RIM_COLOR)
    return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14, border_width=0)


def GlassWindow(parent):
    w = ctk.CTkToplevel(parent, fg_color=BG)

    def icon():
        try:
            w.iconbitmap(os.path.join(RES_DIR, "app.ico"))
        except Exception:
            pass
    w.after(300, icon)                          # the toolkit sets its own icon at 200 ms
    add_glass_window(w)
    return w


def add_glass_window(w):
    _glass_windows.append(w)
    if GLASS_ON:
        for ms in (10, 350):                    # again once the window has settled
            w.after(ms, lambda: _paint_glass(w, _glass_level["on"], _glass_level["tint"]))


_glass_level = {"on": False, "tint": 0.5}


def set_glass(on, tint):
    """Turn the blur on or off for every open window. tint: 0 = clear ... 1 = tinted."""
    _glass_level.update(on=on, tint=max(0.0, min(1.0, tint)))
    for w in list(_glass_windows):
        try:
            if w.winfo_exists():
                _paint_glass(w, on, _glass_level["tint"])
            else:
                _glass_windows.remove(w)
        except Exception:
            pass


def _paint_glass(w, on, tint):
    if not sys.platform.startswith("win"):
        return
    import ctypes
    from ctypes import wintypes

    class Accent(ctypes.Structure):
        _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int),
                    ("color", ctypes.c_uint), ("animation", ctypes.c_int)]

    class Data(ctypes.Structure):
        _fields_ = [("attribute", ctypes.c_int), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]

    if GLASS_LIGHT:
        w.attributes("-transparentcolor", BG if on else "")
        _catch_clicks(w, on)
    u = ctypes.WinDLL("user32")
    u.GetAncestor.restype = wintypes.HWND
    u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    u.SetWindowCompositionAttribute.argtypes = [wintypes.HWND, ctypes.c_void_p]
    hwnd = u.GetAncestor(w.winfo_id(), 2)
    low, high = (0.66, 0.93) if GLASS_LIGHT else (0.42, 0.90)      # never so clear that text gets lost
    alpha = int(255 * (low + (high - low) * tint))
    accent = Accent(GLASS_STATE if on else 0, 2, (alpha << 24) | (0xFAF5F5 if GLASS_LIGHT else 0x140F0F) if on else 0, 0)
    data = Data(19, ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p), ctypes.sizeof(accent))
    u.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))


def _catch_clicks(w, on):
    """Clicks fall straight through a cut-out color to whatever is behind the window. An invisible
    sheet right underneath catches them, and passes scrolling on."""
    sheet = getattr(w, "_sheet", None)
    if not on:
        if sheet:
            sheet._follow()
        return
    if sheet:
        sheet._follow()
        return
    sheet = w._sheet = tk.Toplevel(w, bg="#808080")
    sheet.withdraw()
    sheet.overrideredirect(True)
    sheet.attributes("-alpha", 0.01)
    sheet.geometry("4x4+-3000+-3000")                   # opened off screen once, so its real window exists
    sheet.deiconify()
    sheet.update_idletasks()

    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32")
    u.GetAncestor.restype = u.GetWindow.restype = wintypes.HWND
    u.GetAncestor.argtypes = u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    under, over = u.GetAncestor(sheet.winfo_id(), 2), u.GetAncestor(w.winfo_id(), 2)
    seen = {"place": None, "due": False}

    def place():
        # Moving the sheet can itself cause window events, so it only acts when something is really
        # different, and never through calls that touch the main window. Otherwise it loops forever.
        seen["due"] = False
        try:
            if not w.winfo_exists():
                return
            if w.state() not in ("normal", "zoomed") or not _glass_level["on"]:
                if seen["place"]:
                    seen["place"] = None
                    u.ShowWindow(under, 0)
                return
            where = (w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height())
            if where != seen["place"] or u.GetWindow(over, 2) != under:
                seen["place"] = where
                u.SetWindowPos(under, over, *where, 0x10 | 0x40)      # right below, shown, no focus
        except Exception:
            pass

    def follow(e=None):
        if (e is None or e.widget is w) and not seen["due"]:
            seen["due"] = True
            w.after(30, place)

    def wheel(e):
        def find(c):
            for k in c.winfo_children():
                if isinstance(k, ctk.CTkScrollableFrame):
                    return k
                r = find(k) if not isinstance(k, tk.Toplevel) else None
                if r:
                    return r
        f = find(w)
        if f and f._parent_canvas.yview() != (0.0, 1.0):
            f._parent_canvas.yview("scroll", -int(e.delta / 6), "units")

    sheet.bind("<Button-1>", lambda e: (w.lift(), w.focus_force()))
    sheet.bind("<MouseWheel>", wheel)
    for ev in ("<Configure>", "<Map>", "<Unmap>", "<FocusIn>"):
        w.bind(ev, follow, add="+")
    sheet._follow = follow
    follow()


def windows_transparency_on():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "EnableTransparency")[0])
    except Exception:
        return True


def json_text(data):
    import json
    return json.dumps(data)


# ------------------------------------------------------------------ settings file
def read_env():
    cfg = dict(DEFAULTS)
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip()
    return cfg


def write_env(cfg):
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write("# Spotify Voice settings (edit in the app's Settings)\n")
        for k, v in cfg.items():
            f.write(f"{k}={v}\n")


# ------------------------------------------------------------------ start with Windows
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def launch_command(extra=""):
    if FROZEN:
        return f'"{sys.executable}" {extra}'.strip()
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    return f'"{pyw}" "{os.path.abspath(__file__)}" {extra}'.strip()


def startup_enabled():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except Exception:
        return False


def set_startup(on):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, launch_command("--minimized"))
            else:
                try:
                    winreg.DeleteValue(k, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


# ------------------------------------------------------------------ output capture
class QueueWriter:
    """Sends print() output from the engine into the app's activity log."""

    def __init__(self, q):
        self.q = q
        self.buf = ""

    def write(self, s):
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.q.put(line.rstrip())

    def flush(self):
        pass


# ------------------------------------------------------------------ status orb
class Orb:
    """Animated circle in the middle of the window that shows what the app is doing."""

    SIZE = 210

    def __init__(self, parent):
        self.c = tk.Canvas(parent, width=self.SIZE, height=self.SIZE, bg=BG,
                           highlightthickness=0, bd=0)
        self.state = "starting"
        self.t = 0.0
        self._tick()

    def set(self, state):
        self.state = state

    @staticmethod
    def _mix(c1, c2, a):
        a = max(0.0, min(1.0, a))
        h1 = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
        h2 = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
        return "#%02x%02x%02x" % tuple(int(x + (y - x) * a) for x, y in zip(h1, h2))

    def _tick(self):
        c, S = self.c, self.SIZE
        cx = cy = S / 2
        c.delete("all")
        color = {"listening": GREEN, "hearing": BLUE, "starting": AMBER, "loading": AMBER,
                 "stopped": GREY, "problem": RED}.get(self.state, GREY)
        speed = {"hearing": 2.2, "listening": 0.55}.get(self.state, 1.0)
        self.t += 0.033 * speed
        pulse = 0.5 + 0.5 * math.sin(self.t * 2 * math.pi)
        active = self.state in ("listening", "hearing")

        # soft glow: many faint circles, brightest in the middle
        glow = 40 + (18 * pulse if active else 6)
        steps = 18
        if GLASS_LIGHT:
            r = 54 + (8 * pulse if active else 2)
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=self._mix("#ffffff", color, 0.55), width=3)
            steps = 0
        for i in range(steps, 0, -1):
            f = i / steps
            r = 50 + glow * f
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="",
                          fill=self._mix(BG, color, (1 - f) ** 2.2 * (0.55 if active else 0.3)))
        if self.state == "hearing" and not GLASS_LIGHT:   # second hue swirling, Siri style
            ox, oy = 10 * math.cos(self.t * 5), 10 * math.sin(self.t * 5)
            for i in range(10, 0, -1):
                r = 30 + 34 * i / 10
                c.create_oval(cx + ox - r, cy + oy - r, cx + ox + r, cy + oy + r, outline="",
                              fill=self._mix(BG, GREEN, (1 - i / 10) ** 2 * 0.5))
        if self.state in ("starting", "loading"):
            start = (self.t * 300) % 360
            c.create_arc(cx - 62, cy - 62, cx + 62, cy + 62, start=start, extent=70,
                         style="arc", outline=color, width=3)

        # core with a subtle top highlight
        r = 46
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="", fill=color)
        c.create_oval(cx - r + 8, cy - r + 4, cx + r - 8, cy - 2, outline="",
                      fill=self._mix(color, "#ffffff", 0.12))
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=self._mix(color, "#ffffff", 0.25), width=1)

        # white microphone glyph
        ink = "#ffffff"
        c.create_rectangle(cx - 8, cy - 20, cx + 8, cy + 4, fill=ink, outline=ink)
        c.create_oval(cx - 8, cy - 28, cx + 8, cy - 12, fill=ink, outline=ink)
        c.create_oval(cx - 8, cy - 4, cx + 8, cy + 12, fill=ink, outline=ink)
        c.create_arc(cx - 16, cy - 13, cx + 16, cy + 17, start=180, extent=180,
                     style="arc", outline=ink, width=3)
        c.create_line(cx, cy + 17, cx, cy + 25, fill=ink, width=3)
        c.create_line(cx - 9, cy + 26, cx + 9, cy + 26, fill=ink, width=3, capstyle="round")
        if self.state == "stopped":
            c.create_line(cx - 20, cy - 26, cx + 20, cy + 30, fill=ink, width=4, capstyle="round")

        c.after(33, self._tick)


# ------------------------------------------------------------------ the app
class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.engine = None
        self.thread = None
        self.running = False
        self.user = ""
        self._revert_job = None
        self.log_visible = False

        sys.stdout = QueueWriter(self.q)
        sys.stderr = QueueWriter(self.q)

        self.first_run = not os.path.exists(ENV_PATH)
        self.cfg = read_env()
        if self.first_run:
            write_env(self.cfg)

        ctk.set_appearance_mode("dark")
        root.title(APP_NAME)
        root.configure(fg_color=BG)
        if self.cfg.get("GLASS") == "true":
            use_glass_colors(self.cfg.get("GLASS_STYLE") == "light")
            root.configure(fg_color=BG)
        self.apply_glass()
        add_glass_window(root)
        root.geometry("430x760")
        root.minsize(400, 640)
        try:
            root.iconbitmap(os.path.join(RES_DIR, "app.ico"))
        except Exception:
            pass
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.tray = None
        self._tray_tip_shown = False
        root.after(500, self._start_tray)
        root.after(600, self.apply_keybinds)
        root.after(100, self._pump)
        root.after(4000, self.check_updates)
        root.after(500, self._watch_show_request)
        root.after(1500, self._start_ducker)
        root.after(8000, self._mail)
        root.after(12000, self._check_wrapped)
        self.app_watch = AppWatcher(lambda name, music: self.q.put(f"__APP_OPENED__{name}|{music}"))
        if self.cfg.get("APP_MUSIC", "true") == "true":
            threading.Thread(target=self.app_watch.run, daemon=True).start()

        self.start_hidden = ("--minimized" in sys.argv and self.cfg.get("START_HIDDEN", "true") == "true"
                             and not self.first_run and self._has_key())
        if self.start_hidden:
            root.withdraw()                          # starting with Windows: no window, just the tray icon
        if self.first_run or not self._has_key():
            root.after(300, self._welcome)
        else:
            root.after(300, self.start)

    # ---------------------------------------------------------- layout
    def _build(self):
        r = self.root

        top = ctk.CTkFrame(r, fg_color="transparent")
        top.pack(fill="x", padx=24, pady=(26, 0))
        ctk.CTkLabel(top, text=APP_NAME, font=(FONT, 30, "bold"), text_color=FG,
                     anchor="w").pack(anchor="w")
        self.account = ctk.CTkLabel(top, text="Not signed in", font=(FONT, 13), text_color=MUTED,
                                    anchor="w")
        self.account.pack(anchor="w")

        # orb + status
        mid = ctk.CTkFrame(r, fg_color="transparent")
        mid.pack(fill="x", pady=(12, 0))
        self.orb = Orb(mid)
        self.orb.c.pack()
        self.status = ctk.CTkLabel(mid, text="Starting…", font=(FONT, 22, "bold"), text_color=FG)
        self.status.pack(pady=(2, 0))
        self.hint = ctk.CTkLabel(mid, text="", font=(FONT, 13), text_color=MUTED)
        self.hint.pack()
        self._update_hint()

        # last command card
        ctk.CTkLabel(r, text="LAST COMMAND", font=(FONT, 11), text_color=MUTED,
                     anchor="w").pack(anchor="w", padx=40, pady=(22, 4))
        card = Card(r)
        card.pack(fill="x", padx=24)
        ctk.CTkFrame(card, fg_color="transparent", height=8).pack(pady=(2, 0))
        self.heard = ctk.CTkLabel(card, text="Nothing yet", font=(FONT, 17, "bold"), text_color=FG,
                                  wraplength=360, justify="left", anchor="w")
        self.heard.pack(anchor="w", fill="x", padx=18, pady=(4, 0))
        self.action = ctk.CTkLabel(card, text="", font=(FONT, 13), text_color=GREEN,
                                   wraplength=360, justify="left", anchor="w")
        self.action.pack(anchor="w", fill="x", padx=18, pady=(2, 14))

        # type a command instead of saying it
        self.type_box = ctk.CTkEntry(r, placeholder_text="Type a command, then press Enter", height=42,
                                     corner_radius=12, border_width=0, fg_color=CARD, text_color=FG,
                                     placeholder_text_color=MUTED, font=(FONT, 14))
        self.type_box.pack(fill="x", padx=24, pady=(10, 0))
        self.type_box.bind("<Return>", lambda e: self._typed())

        # buttons
        row = ctk.CTkFrame(r, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=(20, 0))
        self.toggle_btn = ctk.CTkButton(row, text="Stop listening", height=50, corner_radius=14,
                                        font=(FONT, 16, "bold"), fg_color=CARD, hover_color=CARD2,
                                        text_color=RED, command=self.toggle)
        self.toggle_btn.pack(fill="x")
        row2 = ctk.CTkFrame(r, fg_color="transparent")
        row2.pack(fill="x", padx=24, pady=(10, 0))
        row2.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(row2, text="Settings", height=46, corner_radius=14, font=(FONT, 15),
                      fg_color=CARD, hover_color=CARD2, text_color=BLUE,
                      command=self.open_settings).grid(row=0, column=0, sticky="ew", padx=(0, 5))
        ctk.CTkButton(row2, text="Commands", height=46, corner_radius=14, font=(FONT, 15),
                      fg_color=CARD, hover_color=CARD2, text_color=BLUE,
                      command=self.open_commands).grid(row=0, column=1, sticky="ew", padx=(5, 0))

        # activity (hidden until asked for)
        self.log_btn = ctk.CTkButton(r, text="Show activity", fg_color="transparent", hover_color=BG,
                                     text_color=BLUE, font=(FONT, 13), height=28,
                                     command=self.toggle_log)
        self.log_btn.pack(pady=(14, 0))
        self.log = ctk.CTkTextbox(r, fg_color=CARD, text_color=MUTED, corner_radius=14,
                                  font=("Cascadia Mono", 11), height=150, border_width=0, wrap="word")
        self.log.configure(state="disabled")

    def toggle_log(self):
        self.log_visible = not self.log_visible
        if self.log_visible:
            self.log.pack(fill="both", expand=True, padx=24, pady=(4, 20))
            self.log_btn.configure(text="Hide activity")
            self.root.geometry(f"{self.root.winfo_width()}x{max(self.root.winfo_height(), 880)}")
        else:
            self.log.pack_forget()
            self.log_btn.configure(text="Show activity")

    def _update_hint(self):
        wake = next((k for k, v in WAKE_WORDS.items() if v == self.cfg.get("WAKE_WORD")),
                    self.cfg.get("WAKE_WORD", "").replace("_", " ").title())
        self.wake_name = wake
        self.hint.configure(text=f'Say "{wake}", then a command')

    def set_status(self, text, state):
        self.status.configure(text=text)
        self.orb.set(state)

    # ---------------------------------------------------------- log handling
    def _append(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 600:
            self.log.delete("1.0", "100.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _pump(self):
        try:
            while True:
                self._handle_line(self.q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(100, self._pump)

    def _revert_later(self, ms=2000):
        if self._revert_job:
            self.root.after_cancel(self._revert_job)
        self._revert_job = self.root.after(
            ms, lambda: self.running and self.set_status("Listening", "listening"))

    def _handle_line(self, line):
        if line.startswith("__ENGINE_EXIT__"):
            self._engine_ended(line[len("__ENGINE_EXIT__"):])
            return
        if line.startswith("__UPDATE__"):
            self._show_update(line[len("__UPDATE__"):])
            return
        if line.startswith("__UPDATE_READY__"):
            self._run_installer(line[len("__UPDATE_READY__"):])
            return
        if line.startswith("__WRAPPED__"):
            import json
            WrappedWindow(self, json.loads(line[len("__WRAPPED__"):]))
            return
        if line.startswith("__REPORTS__"):
            self._new_reports(int(line[len("__REPORTS__"):]))
            return
        if line.startswith("__APP_OPENED__"):
            name, music = line[len("__APP_OPENED__"):].split("|", 1)
            self._append(time.strftime("[%H:%M:%S] ") + f"{name} opened: playing {music}")
            if self.running and self.engine:
                self.engine.submit(music if re.match(r"(play|shuffle|put on)\b", music, re.I) else "play " + music)
            return
        if line.startswith("__SONG__"):
            import json
            SongCard.show(self.root, *json.loads(line[len("__SONG__"):]))
            return
        if line.startswith("__UPDATE_PROGRESS__"):
            self.update_bar.configure(text=f"Downloading update… {line[len('__UPDATE_PROGRESS__'):]}%")
            return
        if line.startswith("__UPDATE_FAILED__"):
            self.update_bar.configure(text="Update failed — tap to try again", state="normal")
            return
        self._append(line)
        if getattr(self, "onboard", None):
            self.onboard.on_line(re.sub(r"^\[\d\d:\d\d:\d\d\]\s*", "", line))
        msg = re.sub(r"^\[\d\d:\d\d:\d\d\]\s*", "", line)
        if msg.startswith("Connecting to Spotify"):
            self.set_status("Signing in to Spotify…", "starting")
        elif msg.startswith("Signed in to Spotify as"):
            self.user = msg.split(" as ", 1)[1]
            self.account.configure(text=f"Signed in as {self.user}")
        elif msg.startswith("Loading") or msg.startswith("Calibrating") or msg.startswith("Using mic"):
            self.set_status("Getting ready…", "loading")
        elif msg.startswith("Ready"):
            self.set_status("Listening", "listening")
        elif msg.startswith("Wake word"):
            self.set_status("I'm listening…", "hearing")
        elif msg.startswith("Heard:"):
            self.heard.configure(text=msg[6:].strip().strip('"').capitalize())
            self.action.configure(text="")
            self._revert_later()
        elif msg.startswith("No command heard"):
            self.heard.configure(text="Didn't catch that")
            self.action.configure(text="")
            self._revert_later()
        elif msg.startswith("»"):
            if not self.action.cget("text"):
                self.action.configure(text=msg[1:].strip())
        elif re.match(r"(Playing|Made and playing|Volume|Shuffle|Repeat|Looping|Saved)", msg):
            self.action.configure(text=msg)
        elif msg.startswith("Stopped"):
            self.set_status("Paused", "stopped")
        elif msg.startswith("Warning: the mic is sending pure silence"):
            self.action.configure(text="Your mic is silent — check Windows mic privacy, or pick your mic in Settings.",
                                  text_color=AMBER)

    # ---------------------------------------------------------- updates
    @staticmethod
    def _ver(t):
        return tuple(int(x) for x in re.findall(r"\d+", t)[:4]) or (0,)

    def check_updates(self):
        if not GITHUB_REPO or "/" not in GITHUB_REPO or "YOUR_" in GITHUB_REPO:
            return

        def run():
            try:
                import requests
                r = requests.get(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
                                 timeout=10, headers={"Accept": "application/vnd.github+json"})
                if not r.ok:
                    return
                data = r.json()
                tag = data.get("tag_name", "")
                asset = next((a for a in data.get("assets", []) if a.get("name", "").lower().endswith(".exe")), None)
                if asset and self._ver(tag) > self._ver(APP_VERSION):
                    self.q.put(f"__UPDATE__{tag}|{asset['browser_download_url']}")
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()
        # the app can sit in the tray for days, so keep looking
        self.root.after(3 * 60 * 60 * 1000, self.check_updates)

    def _watch_show_request(self):
        """Opening the app again while it's in the tray brings this window back."""
        if show_requested():
            self.show_window()
        self.root.after(400, self._watch_show_request)

    def _show_update(self, payload):
        tag, url = payload.split("|", 1)
        self._update_url = url
        if getattr(self, "update_bar", None):
            return
        self.update_bar = ctk.CTkButton(self.root, text=f"Update available ({tag}) — tap to install",
                                        height=38, corner_radius=12, fg_color=BLUE, hover_color="#0870d8",
                                        text_color="#ffffff", font=(FONT, 14, "bold"),
                                        command=self.install_update)
        self.update_bar.pack(fill="x", padx=24, pady=(12, 0), after=self.account.master)

    def install_update(self):
        self.update_bar.configure(text="Downloading update…", state="disabled")

        def run():
            try:
                import requests
                import tempfile
                dest = os.path.join(tempfile.gettempdir(), SETUP_NAME)
                with requests.get(self._update_url, stream=True, timeout=60) as r:
                    r.raise_for_status()
                    total = int(r.headers.get("content-length") or 0)
                    got, shown = 0, -1
                    with open(dest, "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                            got += len(chunk)
                            pct = got * 100 // total if total else 0
                            if pct != shown:
                                shown = pct
                                self.q.put(f"__UPDATE_PROGRESS__{pct}")
                    if total and got != total:
                        raise IOError("the download was cut off")
                self.q.put("__UPDATE_READY__" + dest)
            except Exception as e:
                self.q.put(f"Update download failed: {e}")
                self.q.put("__UPDATE_FAILED__")
        threading.Thread(target=run, daemon=True).start()

    def _run_installer(self, path):
        self.update_bar.configure(text="Installing… the app will reopen by itself")
        self.root.update_idletasks()
        try:
            if self.engine:
                self.engine.STOP.set()
        except Exception:
            pass
        env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI")}
        if sys.platform.startswith("win"):
            # any other copy still hiding in the tray would keep files locked and stop the install
            subprocess.run(["taskkill", "/F", "/IM", "Spotify Voice.exe", "/FI", f"PID ne {os.getpid()}"],
                           creationflags=0x08000000, capture_output=True)
            import ctypes
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        # /SILENT shows a progress window, so it's clear that it is still working
        try:
            subprocess.Popen([path, "/SILENT", "/NORESTART", "/CLOSEAPPLICATIONS", "/FORCECLOSEAPPLICATIONS",
                              "/LOG=" + os.path.join(DATA_DIR, "update.log")],
                             close_fds=True, env=env, cwd=os.path.dirname(path))
        except Exception as e:
            self._append(f"Couldn't start the installer: {e}")
            self.update_bar.configure(text="Update failed — tap to try again", state="normal")
            return
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        self._put_volume_back()
        self.root.destroy()
        os._exit(0)

    # ---------------------------------------------------------- engine
    def _start_ducker(self):
        # wait for start() to load the engine: it reads the settings once, after sign-up has saved them
        if self.engine is None:
            self.root.after(2000, self._start_ducker)
        else:
            self.engine.start_ducker()

    def _put_volume_back(self):
        try:
            if self.engine:
                self.engine.stop_ducker()
        except Exception:
            pass

    def _load_engine(self):
        if self.engine is None:
            import spotify_voice as sv
            self.engine = sv

            def gui_log(msg):
                self.q.put(time.strftime("[%H:%M:%S] ") + str(msg))
            sv.log = gui_log

            def card(title, artists, art, playing):
                import json
                self.q.put("__SONG__" + json.dumps([title, artists, art, playing]))
            sv.extras.on_wrapped = lambda r: self.q.put("__WRAPPED__" + json_text(r))
            sv.on_now_playing = card if self.cfg.get("SONG_CARD", "true") == "true" else None
        return self.engine

    def start(self):
        if self.running:
            return
        self.running = True
        self.toggle_btn.configure(text="Stop listening", fg_color=CARD, hover_color=CARD2, text_color=RED)
        self.set_status("Starting…", "starting")

        def run():
            reason = ""
            try:
                sv = self._load_engine()
                sv.STOP.clear()
                sv.main()
            except SystemExit:
                reason = "exit"
            except Exception as e:
                text = str(e)
                if "registered" in text.lower() or "403" in text:
                    reason = "notallowed"
                else:
                    reason = "error:" + text[:300]
                self.q.put(f"Error: {text[:500]}")
            self.q.put("__ENGINE_EXIT__" + reason)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def stop(self):
        if self.engine:
            self.engine.STOP.set()
        self.running = False
        self._show_start_button()
        self.set_status("Pausing…", "loading")

    def _show_start_button(self):
        self.toggle_btn.configure(text="Start listening", fg_color=GREEN, hover_color=GREEN_DK,
                                  text_color="#ffffff")

    def toggle(self):
        if self.running:
            self.stop()
        else:
            self.start()

    def _engine_ended(self, reason):
        was_running = self.running
        self.running = False
        self._show_start_button()
        if getattr(self, "onboard", None):
            self.onboard.on_exit(reason)
        if reason == "notallowed":
            self.set_status("Not allowed yet", "problem")
            messagebox.showwarning(
                APP_NAME,
                "Spotify says this account isn't allowed to use this key.\n\n"
                "Make sure you're signing in with the same Spotify account you used "
                "to create the key on developer.spotify.com.\n\n"
                "You can paste a different Client ID in Settings.")
        elif reason.startswith("error") or reason == "exit":
            if was_running:
                self.set_status("Something went wrong", "problem")
                self.heard.configure(text="Couldn't start")
                self.action.configure(text="Open “Show activity” below for details.", text_color=AMBER)
        else:
            self.set_status("Paused", "stopped")

    # ---------------------------------------------------------- dialogs
    def _has_key(self):
        cid = self.cfg.get("SPOTIPY_CLIENT_ID", "").strip()
        return bool(re.fullmatch(r"[0-9a-fA-F]{32}", cid))

    def _welcome(self):
        self.onboard = Onboarding(self)

    def open_commands(self):
        win = GlassWindow(self.root)
        win.title("Commands")
        win.geometry("430x700")
        win.after(200, win.lift)
        ctk.CTkLabel(win, text="Commands", font=(FONT, 30, "bold"), text_color=FG,
                     anchor="w").pack(anchor="w", padx=24, pady=(26, 0))
        ctk.CTkLabel(win, text=f'Start with "{self.wake_name}", then say…', font=(FONT, 13),
                     text_color=MUTED, anchor="w").pack(anchor="w", padx=24, pady=(0, 6))
        ctk.CTkButton(win, text="Make your own command", height=40, corner_radius=12, fg_color=CARD,
                      hover_color=CARD2, text_color=BLUE, font=(FONT, 14),
                      command=lambda: CustomCommandsWindow(self)).pack(fill="x", padx=24, pady=(0, 6))
        body = ctk.CTkScrollableFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=10, pady=(0, 14))
        groups = [
            ("PLAYBACK", [("Play & pause", "play · continue · pause · hold up"),
                          ("Skip", "skip · next · nah next"),
                          ("Go back", "previous · go back · run it back")]),
            ("VOLUME", [("Up & down", "louder · turn it up · quieter · too loud"),
                        ("Exact", "volume 40 · turn it up 10 percent · lower it by 20%"),
                        ("Mute", "mute · unmute")]),
            ("MUSIC", [("Songs", "play [song] · play [song] by [artist]"),
                       ("Albums & artists", "play the album [name] · play some [artist]"),
                       ("Your library", "play my [name] playlist · play my liked songs"),
                       ("Shuffle", "shuffle · mix it up · stop shuffling · add “on shuffle”"),
                       ("Loop", "loop this song · loop the album · stop looping")]),
            ("PLAYLISTS", [("Like this song", "make a playlist based on what I'm listening to"),
                           ("Your mix", "make me a playlist · make a playlist of my top songs"),
                           ("Name it", "add “called [name]”")]),
            ("OTHER", [("What's playing", "what's playing? · what song is this? (always answers out loud)"),
                       ("Save it", "save this · add this to my [name] playlist"), ("Queue", "queue [song]")]),
            ("REMEMBER", [("By the words", "play the one that goes [a bit you remember]"),
                          ("By the time", "what was the song an hour ago?"),
                          ("Your song", "make this my song · play my song"),
                          ("Wrapped", "give me my mini wrapped · show my year wrapped")]),
        ]
        mine = read_custom()
        if mine:
            nice = {"play": "Plays", "command": "Runs", "website": "Opens", "app": "Opens",
                    "say": "Says", "claude": "Claude:"}
            groups.insert(0, ("YOURS", [(f'"{i.get("phrase")}"',
                                         f'{nice.get(i.get("type"), "")} {os.path.basename(i.get("value", "")) if i.get("type") == "app" else (i.get("value") or "new chat")}'.strip())
                                        for i in mine]))
        for header, rows in groups:
            ctk.CTkLabel(body, text=header, font=(FONT, 11), text_color=MUTED,
                         anchor="w").pack(anchor="w", padx=30, pady=(16, 4))
            g = Card(body)
            g.pack(fill="x", padx=14)
            for i, (title, examples) in enumerate(rows):
                if i:
                    tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM))
                ctk.CTkLabel(g, text=title, font=(FONT, 15), text_color=FG,
                             anchor="w").pack(anchor="w", padx=16, pady=(10, 0))
                ctk.CTkLabel(g, text=examples, font=(FONT, 13), text_color=MUTED, anchor="w",
                             justify="left", wraplength=330).pack(anchor="w", padx=16, pady=(0, 10))

    def open_settings(self):
        SettingsWindow(self)

    # ---------------------------------------------------------- bug reports + yearly Wrapped
    def _mail(self):
        """Send reports that are waiting; in the maker's copy, also pick up new ones."""
        def run():
            try:
                extras.send_reports()
            except Exception:
                pass
            try:
                new = extras.collect_reports()
                if new:
                    self.q.put(f"__REPORTS__{len(new)}")
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()
        self.root.after(10 * 60 * 1000 if extras.is_maker() else 60 * 60 * 1000, self._mail)

    def _bar(self, text, command):
        bar = ctk.CTkButton(self.root, text=text, height=38, corner_radius=12, fg_color=BLUE, hover_color=BLUE,
                            text_color="#ffffff" if not GLASS_ON or GLASS_LIGHT else "#000000", font=(FONT, 14, "bold"))
        bar.configure(command=lambda: (bar.destroy(), command()))
        bar.pack(fill="x", padx=24, pady=(12, 0), after=self.account.master)
        return bar

    def _tell(self, text):
        try:
            if self.tray and self.root.state() == "withdrawn":
                self.tray.notify(text, APP_NAME)
        except Exception:
            pass

    def _new_reports(self, n):
        old = getattr(self, "report_bar", None)
        if old and old.winfo_exists():
            old.destroy()
        text = "New bug report" if n == 1 else f"{n} new bug reports"
        self.report_bar = self._bar(text + " — tap to read", lambda: ReportsWindow(self))
        self._tell(text + ". Open the app to read it.")

    def _check_wrapped(self):
        year = extras.wrapped_due()
        if year:
            extras.mark_wrapped(year)
            self._bar(f"Your {year} Voice Wrapped is here", lambda: WrappedWindow(self, period="year"))
            self._tell(f"Your {year} Voice Wrapped is here.")
        self.root.after(3 * 60 * 60 * 1000, self._check_wrapped)

    def apply_glass(self):
        try:
            tint = float(self.cfg.get("GLASS_TINT", "0.5"))
        except ValueError:
            tint = 0.5
        set_glass(self.cfg.get("GLASS") == "true", tint)

    # ---------------------------------------------------------- typed commands + keybinds
    def _typed(self):
        text = self.type_box.get().strip()
        if text:
            self.type_box.delete(0, "end")
            self.run_command(text)
            self.root.focus()

    def run_command(self, text):
        if not self.running or self.engine is None:
            self.heard.configure(text=text)
            self.action.configure(text="Start listening first, then try again.")
            return
        self.engine.submit(text)

    def apply_keybinds(self):
        if not hasattr(self, "hotkeys"):
            self.hotkeys = Hotkeys(lambda cmd: self.root.after(0, lambda: self.run_command(cmd)),
                                   lambda msg: self.q.put(time.strftime("[%H:%M:%S] ") + msg))
        self.hotkeys.apply(read_keybinds())

    # ---------------------------------------------------------- tray (keeps running when closed)
    def _start_tray(self):
        try:
            import pystray
            from PIL import Image
            img = Image.open(os.path.join(RES_DIR, "app.ico"))
        except Exception:
            if self.start_hidden:                    # no tray support in this build: start minimized
                self.root.deiconify()
                self.root.iconify()
            return
        call = lambda fn: (lambda icon=None, item=None: self.root.after(0, fn))
        menu = pystray.Menu(
            pystray.MenuItem("Open Spotify Voice", call(self.show_window), default=True),
            pystray.MenuItem(lambda item: "Stop listening" if self.running else "Start listening",
                             call(self.toggle)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", call(self.quit)),
        )
        self.tray = pystray.Icon("SpotifyVoice", img, APP_NAME, menu)
        self.tray.run_detached()

    def keep_running(self):
        return self.cfg.get("KEEP_RUNNING", "true") == "true"

    def on_close(self):
        if self.keep_running():
            self.hide_to_tray()
        else:
            self.quit()

    def hide_to_tray(self):
        if self.tray:
            self.root.withdraw()
            if not self._tray_tip_shown:
                self._tray_tip_shown = True
                try:
                    self.tray.notify("Still listening. Right-click the icon by the clock to open or quit.",
                                     APP_NAME)
                except Exception:
                    pass
        else:
            self.root.iconify()                     # fallback: keep running minimized

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def quit(self):
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        try:
            self.hotkeys.stop()
        except Exception:
            pass
        try:
            if self.engine:
                self.engine.STOP.set()
        except Exception:
            pass
        self._put_volume_back()
        self.root.destroy()
        os._exit(0)

    def restart_app(self):
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        try:
            if self.engine:
                self.engine.STOP.set()
        except Exception:
            pass
        args = [sys.executable] if FROZEN else [sys.executable, os.path.abspath(__file__)]
        args.append("--restarted")
        subprocess.Popen(args, close_fds=True)
        self._put_volume_back()
        self.root.destroy()
        os._exit(0)


CUSTOM_PATH = os.path.join(DATA_DIR, "custom_commands.json")
CUSTOM_KINDS = {
    "Play music": ("play", "e.g. my gym playlist on shuffle", "Plays"),
    "Run commands": ("command", "e.g. volume 30 then shuffle off", "Runs"),
    "Open a website": ("website", "e.g. youtube.com", "Opens"),
    "Open an app or file": ("app", "Click Browse to pick it", "Opens"),
    "Say something": ("say", "e.g. Good morning, sir", "Says"),
}


def read_custom():
    import json
    try:
        with open(CUSTOM_PATH, encoding="utf-8") as f:
            return [d for d in json.load(f) if isinstance(d, dict)]
    except Exception:
        return []


def write_custom(items):
    import json
    with open(CUSTOM_PATH, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2)


# ------------------------------------------------------------------ Voice Wrapped + bug reports
import extras


def section(parent, text):
    ctk.CTkLabel(parent, text=text, font=(FONT, 11), text_color=MUTED,
                 anchor="w").pack(anchor="w", padx=30, pady=(18, 4))


class WrappedWindow:
    """Your week or your year: music, what you said, and what got misheard."""

    def __init__(self, app, data=None, period="week"):
        self.app = app
        w = self.win = GlassWindow(app.root)
        w.title("Voice Wrapped")
        w.geometry("430x760")
        w.after(200, w.lift)
        top = ctk.CTkFrame(w, fg_color="transparent")
        top.pack(fill="x", padx=24, pady=(26, 4))
        ctk.CTkLabel(top, text="Voice Wrapped", font=(FONT, 30, "bold"), text_color=FG, anchor="w").pack(anchor="w")
        self.which = ctk.StringVar(value="Week")
        ctk.CTkSegmentedButton(top, values=["Week", "Year"], variable=self.which, fg_color=CARD2,
                               unselected_color=CARD2, selected_color=PICKED, selected_hover_color=PICKED,
                               unselected_hover_color=LINE, text_color="#101014" if GLASS_LIGHT else "#ffffff",
                               font=(FONT, 14), corner_radius=8,
                               command=lambda v: self.load(v.lower())).pack(fill="x", pady=(10, 0))
        self.body = ctk.CTkScrollableFrame(w, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=10, pady=(0, 14))
        self.asked = 0
        if data:
            self.which.set(data["period"].title())
            self.render(data)
        else:
            self.which.set(period.title())
            self.load(period)

    def load(self, period):
        for c in self.body.winfo_children():
            c.destroy()
        ctk.CTkLabel(self.body, text="Adding it up…", font=(FONT, 15), text_color=MUTED).pack(pady=60)
        self.asked += 1
        mine, box = self.asked, []
        spot = getattr(self.app.engine, "SPOT", None) if self.app.engine else None

        def work():
            try:
                box.append(extras.recap(period, spot.sp if spot else None))
            except Exception:
                box.append(extras.recap(period))

        def wait():
            if not self.win.winfo_exists() or mine != self.asked:
                return
            self.render(box[0]) if box else self.win.after(120, wait)
        threading.Thread(target=work, daemon=True).start()
        wait()

    def render(self, r):
        b = self.body
        for c in b.winfo_children():
            c.destroy()
        if not (r["songs"] or r["commands"]):
            ctk.CTkLabel(b, text="Nothing to show yet.\nIt starts counting today, so check back in a few days.",
                         font=(FONT, 15), text_color=MUTED, justify="center").pack(pady=60)
            return
        hero = Card(b)
        hero.pack(fill="x", padx=14, pady=(8, 0))
        ctk.CTkLabel(hero, text="YOUR WEEK" if r["period"] == "week" else f"YOUR {r['year']}", font=(FONT, 12, "bold"),
                     text_color=GREEN).pack(anchor="w", padx=18, pady=(16, 0))
        if r["songs"]:
            ctk.CTkLabel(hero, text=r["songs"][0]["name"], font=(FONT, 26, "bold"), text_color=FG, wraplength=330,
                         justify="left", anchor="w").pack(anchor="w", padx=18, pady=(2, 0))
            ctk.CTkLabel(hero, text="by " + r["songs"][0]["artist"] + " was your top song", font=(FONT, 13),
                         text_color=MUTED, wraplength=330, justify="left").pack(anchor="w", padx=18)
        nums = ctk.CTkFrame(hero, fg_color="transparent")
        nums.pack(fill="x", padx=18, pady=(12, 16))
        for value, label in ((r["minutes"], "minutes"), (r["plays"], "songs"), (r["commands"], "commands")):
            f = ctk.CTkFrame(nums, fg_color="transparent")
            f.pack(side="left", expand=True, fill="x")
            ctk.CTkLabel(f, text=f"{value:,}", font=(FONT, 24, "bold"), text_color=FG, anchor="w").pack(anchor="w")
            ctk.CTkLabel(f, text=label, font=(FONT, 12), text_color=MUTED, anchor="w").pack(anchor="w")
        n = lambda i: extras.times(i["n"]) if i["n"] else ""
        self.rows("TOP SONGS", [(i["name"], i["artist"], n(i)) for i in r["songs"]])
        self.rows("TOP ARTISTS", [(i["name"], "", f"{i['n']} plays" if i["n"] else "") for i in r["artists"]])
        self.rows("WHAT YOU SAID MOST", [(f"\u201c{i['text']}\u201d", "", n(i)) for i in r["phrases"]])
        self.rows("OPENED BY VOICE", [(i["name"], "", n(i)) for i in r["apps"]])
        self.rows("FUNNIEST MISHEARINGS", [(f"\u201c{i['text']}\u201d", f"You said \u201c{i['meant']}\u201d" if i["meant"] else
                                            "No idea what you really said", "") for i in r["misheard"]], number=False)
        foot = "Song counts from before today aren't included." if r["plays"] < 60 and not r["from_spotify"] else \
               "Top songs and artists come from Spotify, for about the last year." if r["from_spotify"] else ""
        if foot:
            ctk.CTkLabel(b, text=foot, font=(FONT, 12), text_color=MUTED, wraplength=340,
                         justify="left").pack(anchor="w", padx=30, pady=(14, 8))

    def rows(self, title, items, number=True):
        if not items:
            return
        section(self.body, title)
        g = Card(self.body)
        g.pack(fill="x", padx=14)
        for i, (big, small, right) in enumerate(items):
            if i:
                tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM))
            f = ctk.CTkFrame(g, fg_color="transparent")
            f.pack(fill="x", padx=16, pady=8)
            if number:
                ctk.CTkLabel(f, text=str(i + 1), font=(FONT, 16, "bold"), text_color=GREEN, width=22,
                             anchor="w").pack(side="left")
            if right:
                ctk.CTkLabel(f, text=right, font=(FONT, 13), text_color=MUTED).pack(side="right", padx=(8, 0))
            t = ctk.CTkFrame(f, fg_color="transparent")
            t.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(t, text=big, font=(FONT, 15), text_color=FG, wraplength=235, justify="left",
                         anchor="w").pack(anchor="w")
            if small:
                ctk.CTkLabel(t, text=small, font=(FONT, 12), text_color=MUTED, wraplength=235, justify="left",
                             anchor="w").pack(anchor="w")


class ReportWindow:
    """For everyone: tell the person who made the app that something's wrong."""

    def __init__(self, app):
        self.app = app
        w = self.win = GlassWindow(app.root)
        w.title("Report a Bug")
        w.geometry("430x600")
        w.after(200, w.lift)
        ctk.CTkLabel(w, text="Report a Bug", font=(FONT, 30, "bold"), text_color=FG,
                     anchor="w").pack(anchor="w", padx=24, pady=(26, 0))
        ctk.CTkLabel(w, text="Something broken, or got an idea? This goes straight to the person who made the app.",
                     font=(FONT, 13), text_color=MUTED, anchor="w", wraplength=380,
                     justify="left").pack(anchor="w", padx=24, pady=(0, 14))
        g = Card(w)
        g.pack(fill="x", padx=24)
        self.name = ctk.CTkEntry(g, placeholder_text="Your name (optional)", fg_color=CARD2, border_width=0,
                                 corner_radius=8, height=36, font=(FONT, 13), text_color=FG,
                                 placeholder_text_color=MUTED)
        self.name.pack(fill="x", padx=16, pady=(14, 8))
        self.text = ctk.CTkTextbox(g, height=170, fg_color=CARD2, border_width=0, corner_radius=8, font=(FONT, 14),
                                   text_color=FG, wrap="word")
        self.text.pack(fill="x", padx=16, pady=(0, 10))
        r = ctk.CTkFrame(g, fg_color="transparent")
        r.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkLabel(r, text="Include my last few commands", font=(FONT, 14), text_color=FG).pack(side="left")
        self.log = ctk.BooleanVar(value=True)
        ctk.CTkSwitch(r, text="", variable=self.log, progress_color=GREEN, fg_color=GREY, button_color=KNOB,
                      button_hover_color=KNOB, switch_width=46, switch_height=26, width=50).pack(side="right")
        self.msg = ctk.CTkLabel(w, text="Your app and Windows version are sent too, to help track it down.",
                                font=(FONT, 12), text_color=MUTED, wraplength=370, justify="left")
        self.msg.pack(anchor="w", padx=30, pady=(8, 0))
        self.btn = ctk.CTkButton(w, text="Send", height=50, corner_radius=14, font=(FONT, 16, "bold"), fg_color=GREEN,
                                 hover_color=GREEN_DK, text_color="#ffffff", command=self.send)
        self.btn.pack(fill="x", padx=24, pady=(14, 0))

    def send(self):
        text = self.text.get("1.0", "end").strip()
        if len(text) < 4:
            self.msg.configure(text="Write what happened first.", text_color=AMBER)
            return
        lines = self.app.log.get("1.0", "end").strip().splitlines()[-8:] if self.log.get() else []
        extras.queue_report(text, self.name.get(), APP_VERSION, lines)
        self.btn.configure(text="Sending…", state="disabled")
        box = []

        def work():
            try:
                box.append(extras.send_reports())
            except Exception:
                box.append(1)

        def wait():
            if not self.win.winfo_exists():
                return
            if not box:
                self.win.after(120, wait)
                return
            self.text.delete("1.0", "end")
            self.btn.configure(text="Send", state="normal")
            self.msg.configure(text="Sent. Thank you!" if not box[0] else
                               "Saved. It'll be sent by itself when you're back online.", text_color=GREEN)
        threading.Thread(target=work, daemon=True).start()
        wait()


class ReportsWindow:
    """Only in the maker's copy: what people have sent."""

    def __init__(self, app):
        self.app = app
        w = self.win = GlassWindow(app.root)
        w.title("Bug Reports")
        w.geometry("430x700")
        w.after(200, w.lift)
        ctk.CTkLabel(w, text="Bug Reports", font=(FONT, 30, "bold"), text_color=FG,
                     anchor="w").pack(anchor="w", padx=24, pady=(26, 0))
        self.sub = ctk.CTkLabel(w, text="From everyone using the app. New ones come in every few minutes.",
                                font=(FONT, 13), text_color=MUTED, anchor="w", wraplength=380, justify="left")
        self.sub.pack(anchor="w", padx=24)
        self.body = ctk.CTkScrollableFrame(w, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=10, pady=(0, 14))
        self.render()

    def render(self):
        b = self.body
        for c in b.winfo_children():
            c.destroy()
        reports = extras.read_reports()
        if not reports:
            ctk.CTkLabel(b, text="No reports. Either it's perfect, or nobody's told you yet.", font=(FONT, 14),
                         text_color=MUTED, wraplength=330).pack(pady=50)
        for r in reports:
            g = Card(b)
            g.pack(fill="x", padx=14, pady=(10, 0))
            h = ctk.CTkFrame(g, fg_color="transparent")
            h.pack(fill="x", padx=16, pady=(12, 0))
            ctk.CTkLabel(h, text=r["from"] or "Someone", font=(FONT, 15, "bold"), text_color=FG).pack(side="left")
            d = ctk.CTkLabel(h, text="Delete", font=(FONT, 14), text_color=RED, cursor="hand2")
            d.pack(side="right")
            d.bind("<Button-1>", lambda e, rid=r["id"]: (extras.delete_report(rid), self.render()))
            when = time.strftime("%b %d, %I:%M %p", time.localtime(r["t"])).replace(" 0", " ")
            ctk.CTkLabel(g, text=f"{when}  ·  version {r['version']}", font=(FONT, 12), text_color=MUTED,
                         anchor="w").pack(anchor="w", padx=16)
            ctk.CTkLabel(g, text=r["text"], font=(FONT, 14), text_color=FG, wraplength=330, justify="left",
                         anchor="w").pack(anchor="w", padx=16, pady=(6, 4 if r["log"] else 14))
            if r["log"]:
                ctk.CTkLabel(g, text="\n".join(r["log"]), font=("Cascadia Mono", 10), text_color=MUTED, wraplength=330,
                             justify="left", anchor="w").pack(anchor="w", padx=16, pady=(0, 14))


# ------------------------------------------------------------------ keybinds
KEYBINDS_PATH = os.path.join(DATA_DIR, "keybinds.json")
MOD_ALT, MOD_CTRL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000


def read_keybinds():
    import json
    try:
        with open(KEYBINDS_PATH, encoding="utf-8") as f:
            return [d for d in json.load(f) if isinstance(d, dict) and d.get("vk") and d.get("command")]
    except Exception:
        return []


def write_keybinds(items):
    import json
    with open(KEYBINDS_PATH, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2)


class Hotkeys:
    """System-wide keyboard shortcuts (work even when the app is hidden or you're in a game)."""

    def __init__(self, on_fire, on_log):
        self.on_fire, self.on_log = on_fire, on_log
        self.tid = None
        self.thread = None

    def stop(self):
        if self.thread and self.tid:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)    # WM_QUIT
            self.thread.join(timeout=2)
        self.thread = self.tid = None

    def apply(self, binds):
        self.stop()
        if not binds or not sys.platform.startswith("win"):
            return
        ready = threading.Event()

        def run():
            import ctypes
            from ctypes import wintypes
            u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
            self.tid = k32.GetCurrentThreadId()
            cmds = {}
            for i, b in enumerate(binds, start=1):
                if u32.RegisterHotKey(None, i, int(b.get("mods", 0)) | MOD_NOREPEAT, int(b["vk"])):
                    cmds[i] = b["command"]
                else:
                    self.on_log(f"Keybind {b.get('keys')} is already used by another app, so it won't work.")
            ready.set()
            msg = wintypes.MSG()
            while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312 and msg.wParam in cmds:        # WM_HOTKEY
                    self.on_fire(cmds[msg.wParam])
            for i in cmds:
                u32.UnregisterHotKey(None, i)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(2)


MOD_KEYS = {"Control_L": MOD_CTRL, "Control_R": MOD_CTRL, "Alt_L": MOD_ALT, "Alt_R": MOD_ALT,
            "Shift_L": MOD_SHIFT, "Shift_R": MOD_SHIFT, "Win_L": MOD_WIN, "Win_R": MOD_WIN,
            "Super_L": MOD_WIN, "Super_R": MOD_WIN}
KEY_NAMES = {"Prior": "Page Up", "Next": "Page Down", "Return": "Enter", "Escape": "Esc",
             "space": "Space", "BackSpace": "Backspace", "grave": "`", "minus": "-", "equal": "=",
             "bracketleft": "[", "bracketright": "]", "semicolon": ";", "apostrophe": "'",
             "comma": ",", "period": ".", "slash": "/", "backslash": "\\"}


def keys_label(mods, keysym):
    parts = [n for bit, n in ((MOD_CTRL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift"), (MOD_WIN, "Win"))
             if mods & bit]
    name = KEY_NAMES.get(keysym, keysym)
    parts.append(name.upper() if len(name) == 1 else name)
    return " + ".join(parts)


class KeybindsWindow:
    """Press a key combo anywhere on the PC to run a command."""

    def __init__(self, app):
        self.app = app
        self.capture = None        # (mods, vk, label) while recording
        self.held = 0
        w = self.win = GlassWindow(app.root)
        w.title("Keybinds")
        w.geometry("430x700")
        w.after(200, w.lift)
        ctk.CTkLabel(w, text="Keybinds", font=(FONT, 30, "bold"), text_color=FG,
                     anchor="w").pack(anchor="w", padx=24, pady=(26, 0))
        ctk.CTkLabel(w, text="Press the keys anywhere, even in a game, to run a command. "
                             "Works with any command you can say, including your custom ones.",
                     font=(FONT, 13), text_color=MUTED, anchor="w", wraplength=380,
                     justify="left").pack(anchor="w", padx=24, pady=(0, 4))
        self.body = ctk.CTkScrollableFrame(w, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=10, pady=(0, 14))
        w.bind("<KeyPress>", self._key_down)
        w.bind("<KeyRelease>", self._key_up)
        self.render()

    def render(self):
        for c in self.body.winfo_children():
            c.destroy()
        b = self.body
        items = read_keybinds()
        ctk.CTkLabel(b, text="YOUR KEYBINDS", font=(FONT, 11), text_color=MUTED,
                     anchor="w").pack(anchor="w", padx=30, pady=(14, 4))
        g = Card(b)
        g.pack(fill="x", padx=14)
        if not items:
            ctk.CTkLabel(g, text="None yet. Make one below.", font=(FONT, 14), text_color=MUTED,
                         anchor="w").pack(anchor="w", padx=16, pady=14)
        for i, item in enumerate(items):
            if i:
                tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM))
            f = ctk.CTkFrame(g, fg_color="transparent")
            f.pack(fill="x", padx=16, pady=9)
            t = ctk.CTkFrame(f, fg_color="transparent")
            t.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(t, text=item.get("keys", ""), font=(FONT, 15, "bold"), text_color=FG,
                         anchor="w").pack(anchor="w")
            ctk.CTkLabel(t, text=f'Runs "{item["command"]}"', font=(FONT, 12), text_color=MUTED,
                         anchor="w", wraplength=270, justify="left").pack(anchor="w")
            d = ctk.CTkLabel(f, text="Delete", font=(FONT, 14), text_color=RED, cursor="hand2")
            d.pack(side="right")
            d.bind("<Button-1>", lambda e, idx=i: self.delete(idx))

        ctk.CTkLabel(b, text="NEW KEYBIND", font=(FONT, 11), text_color=MUTED,
                     anchor="w").pack(anchor="w", padx=30, pady=(22, 4))
        g = Card(b)
        g.pack(fill="x", padx=14)
        row = ctk.CTkFrame(g, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(12, 4))
        ctk.CTkLabel(row, text="Keys", font=(FONT, 15), text_color=FG).pack(side="left")
        self.keys_btn = ctk.CTkButton(row, text="Click, then press keys", width=200, height=34,
                                      corner_radius=8, fg_color=CARD2, hover_color=LINE, text_color=BLUE,
                                      font=(FONT, 13), command=self._record)
        self.keys_btn.pack(side="right")
        tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM), pady=(8, 0))
        ctk.CTkLabel(g, text="Runs this command", font=(FONT, 15), text_color=FG,
                     anchor="w").pack(anchor="w", padx=16, pady=(10, 4))
        self.cmd_entry = ctk.CTkEntry(g, placeholder_text="e.g. skip, volume up 10, play my gym playlist",
                                      fg_color=CARD2, border_width=0, corner_radius=8, height=36,
                                      font=(FONT, 13), text_color=FG, placeholder_text_color=MUTED)
        self.cmd_entry.pack(fill="x", padx=16, pady=(0, 14))
        self.msg = ctk.CTkLabel(b, text="", font=(FONT, 13), text_color=AMBER, wraplength=360, justify="left")
        self.msg.pack(anchor="w", padx=30, pady=(8, 0))
        ctk.CTkButton(b, text="Add keybind", height=46, corner_radius=14, font=(FONT, 15, "bold"),
                      fg_color=GREEN, hover_color=GREEN_DK, text_color="#ffffff",
                      command=self.add).pack(fill="x", padx=14, pady=(8, 10))
        ctk.CTkLabel(b, text="Tip: use a combo with Ctrl, Alt or Win (like Ctrl + Alt + Right) "
                             "so it doesn't clash with your game.", font=(FONT, 12), text_color=MUTED,
                     wraplength=330, justify="left").pack(anchor="w", padx=30)

    def _record(self):
        self.capture = None
        self.recording = True
        self.held = 0
        self.keys_btn.configure(text="Press your keys…", text_color=AMBER)
        self.win.focus_force()

    def _key_down(self, e):
        if not getattr(self, "recording", False):
            return
        if e.keysym in MOD_KEYS:
            self.held |= MOD_KEYS[e.keysym]
            return "break"
        vk = e.keycode if sys.platform.startswith("win") else 0
        if not vk:
            return
        self.capture = (self.held, vk, keys_label(self.held, e.keysym))
        self.recording = False
        self.keys_btn.configure(text=self.capture[2], text_color=FG)
        return "break"

    def _key_up(self, e):
        if e.keysym in MOD_KEYS:
            self.held &= ~MOD_KEYS[e.keysym]

    def add(self):
        cmd = self.cmd_entry.get().strip()
        if not self.capture:
            self.msg.configure(text="Click the keys button, then press your key combo.")
            return
        if not cmd:
            self.msg.configure(text="Type the command it should run.")
            return
        items = [i for i in read_keybinds() if not (i["vk"] == self.capture[1] and
                                                    i.get("mods", 0) == self.capture[0])]
        items.append({"keys": self.capture[2], "mods": self.capture[0], "vk": self.capture[1],
                      "command": cmd})
        write_keybinds(items)
        self.app.apply_keybinds()
        self.capture = None
        self.render()

    def delete(self, idx):
        items = read_keybinds()
        if 0 <= idx < len(items):
            items.pop(idx)
            write_keybinds(items)
            self.app.apply_keybinds()
        self.render()


# ------------------------------------------------------------------ the "what's playing" card
class SongCard:
    """A small card in the top right corner: cover, title, artist. Fades out by itself."""
    current = None
    W, H, STAY = 340, 92, 5000

    @classmethod
    def show(cls, root, title, artists, art, playing):
        if cls.current:
            cls.current.close()
        cls.current = cls(root, title, artists, art, playing)

    def __init__(self, root, title, artists, art, playing):
        w = self.w = tk.Toplevel(root, bg="#1c1c1e")
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.attributes("-alpha", 0.0)
        self.scale = ctk.ScalingTracker.get_window_scaling(root)
        px = lambda v: int(v * self.scale)
        W, H = px(self.W), px(self.H)
        w.geometry(f"{W}x{H}+{w.winfo_screenwidth() - W - px(20)}+{px(20)}")
        self.cover = tk.Label(w, bg="#2c2c2e", bd=0)
        self.cover.place(x=px(12), y=px(12), width=px(68), height=px(68))
        cut = lambda t, n: t if len(t) <= n else t[:n - 1].rstrip() + "\u2026"
        for text, y, size, weight, color in ((cut(title, 30), 16, 15, "bold", "#ffffff"),
                                             (cut(artists, 36), 40, 13, "normal", "#c2c2c8"),
                                             ("Now playing" if playing else "Paused", 62, 11, "normal", "#30d158")):
            tk.Label(w, text=text, bg="#1c1c1e", fg=color, font=(FONT, -px(size), weight), anchor="w",
                     bd=0, pady=0).place(x=px(94), y=px(y), width=W - px(106), height=px(20))
        self.alive = True
        self._no_focus()
        self._fade(0.0, 0.97, lambda: w.after(self.STAY, lambda: self.alive and self._fade(0.97, 0.0, self.close)))
        if art:
            threading.Thread(target=self._load, args=(art, px(68)), daemon=True).start()
            self._wait_cover()

    def _no_focus(self):
        """Shown without taking the keyboard or mouse away from a game."""
        if not sys.platform.startswith("win"):
            self.w.deiconify()
            self.w.lift()
            return
        import ctypes
        from ctypes import wintypes
        self.w.update_idletasks()
        u = ctypes.WinDLL("user32")
        u.GetAncestor.restype = wintypes.HWND
        u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        h = u.GetAncestor(self.w.winfo_id(), 2)
        # no activation, not in the taskbar, clicks go through
        u.SetWindowLongW(h, -20, u.GetWindowLongW(h, -20) | 0x08000000 | 0x80 | 0x20 | 0x80000)
        try:
            rounded = ctypes.c_int(2)
            ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(wintypes.HWND(h), 33, ctypes.byref(rounded), 4)
        except Exception:
            pass
        before = u.GetForegroundWindow
        before.restype = wintypes.HWND
        was = before()
        self.w.deiconify()
        self.w.update_idletasks()
        if was and before() != was:
            u.SetForegroundWindow.argtypes = [wintypes.HWND]
            u.SetForegroundWindow(was)

    def _load(self, url, size):
        try:
            import io
            import requests
            from PIL import Image
            r = requests.get(url, timeout=6)
            r.raise_for_status()
            self.image = Image.open(io.BytesIO(r.content)).convert("RGB").resize((size, size), Image.LANCZOS)
        except Exception:
            self.image = None

    def _wait_cover(self, tries=0):
        if not self.alive or tries > 60:
            return
        if not hasattr(self, "image"):
            self.w.after(100, lambda: self._wait_cover(tries + 1))
        elif self.image:
            from PIL import ImageTk
            self.photo = ImageTk.PhotoImage(self.image, master=self.w)
            self.cover.configure(image=self.photo)

    def _fade(self, a, b, done, step=0):
        if not self.alive:
            return
        self.w.attributes("-alpha", a + (b - a) * step / 10)
        if step < 10:
            self.w.after(25, lambda: self._fade(a, b, done, step + 1))
        else:
            done()

    def close(self):
        if self.alive:
            self.alive = False
            self.w.destroy()
            if SongCard.current is self:
                SongCard.current = None


# ------------------------------------------------------------------ music when an app opens
APP_MUSIC_PATH = os.path.join(DATA_DIR, "app_music.json")


def read_app_music():
    import json
    try:
        with open(APP_MUSIC_PATH, encoding="utf-8") as f:
            return [d for d in json.load(f) if isinstance(d, dict) and d.get("exe") and d.get("music")]
    except Exception:
        return []


def write_app_music(items):
    import json
    with open(APP_MUSIC_PATH, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2)


def running_programs():
    import psutil
    names = set()
    for p in psutil.process_iter(["name"]):
        n = (p.info.get("name") or "").lower()
        if n:
            names.add(n)
    return names


class AppWatcher:
    """Notices when one of the chosen apps opens. Apps that were already open don't count."""
    EVERY = 3
    GONE = 15          # closed this long before opening again counts as a new launch

    def __init__(self, on_open, programs=running_programs, rules=None, clock=time.monotonic):
        self.on_open, self.programs, self.rules, self.clock = on_open, programs, rules or read_app_music, clock
        self.last_seen = None

    def step(self):
        now, open_now = self.clock(), self.programs()
        first = self.last_seen is None
        if first:
            self.last_seen = {}
        for r in self.rules():
            exe = r["exe"].lower()
            if exe in open_now and not first and now - self.last_seen.get(exe, -1e9) > self.GONE:
                self.on_open(r.get("name") or r["exe"], r["music"])
        for n in open_now:
            self.last_seen[n] = now

    def run(self):
        while True:
            try:
                self.step()
            except Exception:
                pass
            time.sleep(self.EVERY)


def open_apps():
    """[(window title or app name, exe name)] for programs with a window open right now."""
    if not sys.platform.startswith("win"):
        return []
    import ctypes
    import psutil
    from ctypes import wintypes
    u = ctypes.WinDLL("user32")
    found = {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        try:
            if u.IsWindowVisible(wintypes.HWND(h)) and u.GetWindowTextLengthW(wintypes.HWND(h)):
                pid = wintypes.DWORD()
                u.GetWindowThreadProcessId(wintypes.HWND(h), ctypes.byref(pid))
                exe = psutil.Process(pid.value).name()
                if exe.lower() not in ("explorer.exe", "textinputhost.exe", "applicationframehost.exe",
                                       "systemsettings.exe", "spotify voice.exe", "spotify.exe"):
                    found.setdefault(exe.lower(), exe)
        except Exception:
            pass
        return True
    u.EnumWindows(each, 0)
    return sorted(found.values(), key=str.lower)


def app_label(exe):
    name = re.sub(r"\.exe$", "", exe, flags=re.I)
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)           # RocketLeague -> Rocket League


class AppMusicWindow:
    """Open an app, get its music: 'when Rocket League opens, play the album Octane'."""

    def __init__(self, app):
        self.app, self.exe = app, None
        w = self.win = GlassWindow(app.root)
        w.title("Music for Apps")
        w.geometry("430x700")
        w.after(200, w.lift)
        ctk.CTkLabel(w, text="Music for Apps", font=(FONT, 30, "bold"), text_color=FG,
                     anchor="w").pack(anchor="w", padx=24, pady=(26, 0))
        ctk.CTkLabel(w, text="Pick an app and what to play when it opens. Changes work right away.",
                     font=(FONT, 13), text_color=MUTED, anchor="w", wraplength=380,
                     justify="left").pack(anchor="w", padx=24, pady=(0, 4))
        self.body = ctk.CTkScrollableFrame(w, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=10, pady=(0, 14))
        self.render()

    def render(self):
        for c in self.body.winfo_children():
            c.destroy()
        b, items = self.body, read_app_music()
        ctk.CTkLabel(b, text="YOUR APPS", font=(FONT, 11), text_color=MUTED,
                     anchor="w").pack(anchor="w", padx=30, pady=(14, 4))
        g = Card(b)
        g.pack(fill="x", padx=14)
        if not items:
            ctk.CTkLabel(g, text="None yet. Add one below.", font=(FONT, 14), text_color=MUTED,
                         anchor="w").pack(anchor="w", padx=16, pady=14)
        for i, item in enumerate(items):
            if i:
                tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM))
            f = ctk.CTkFrame(g, fg_color="transparent")
            f.pack(fill="x", padx=16, pady=9)
            t = ctk.CTkFrame(f, fg_color="transparent")
            t.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(t, text=item.get("name") or item["exe"], font=(FONT, 15, "bold"), text_color=FG,
                         anchor="w").pack(anchor="w")
            ctk.CTkLabel(t, text=f"Plays {item['music']}", font=(FONT, 12), text_color=MUTED, anchor="w",
                         wraplength=260, justify="left").pack(anchor="w")
            d = ctk.CTkLabel(f, text="Delete", font=(FONT, 14), text_color=RED, cursor="hand2")
            d.pack(side="right")
            d.bind("<Button-1>", lambda e, idx=i: self.delete(idx))

        ctk.CTkLabel(b, text="ADD AN APP", font=(FONT, 11), text_color=MUTED,
                     anchor="w").pack(anchor="w", padx=30, pady=(22, 4))
        g = Card(b)
        g.pack(fill="x", padx=14)
        r = ctk.CTkFrame(g, fg_color="transparent")
        r.pack(fill="x", padx=16, pady=(12, 4))
        ctk.CTkLabel(r, text="When I open", font=(FONT, 15), text_color=FG).pack(side="left")
        self.choices = {app_label(e): e for e in open_apps()}
        self.pick = ctk.StringVar(value="Choose an app")
        ctk.CTkOptionMenu(r, variable=self.pick, values=list(self.choices) + ["Browse…"], width=190,
                          dynamic_resizing=False, command=self._picked, fg_color=CARD2, button_color=CARD2,
                          button_hover_color=LINE, text_color=FG, dropdown_fg_color=CARD2,
                          dropdown_hover_color=LINE, corner_radius=8, font=(FONT, 13),
                          dropdown_font=(FONT, 13), height=32).pack(side="right")
        tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM), pady=(8, 0))
        ctk.CTkLabel(g, text="Play", font=(FONT, 15), text_color=FG,
                     anchor="w").pack(anchor="w", padx=16, pady=(10, 4))
        self.music = ctk.CTkEntry(g, placeholder_text="e.g. the album Octane by Don Toliver", fg_color=CARD2,
                                  border_width=0, corner_radius=8, height=36, font=(FONT, 13), text_color=FG,
                                  placeholder_text_color=MUTED)
        self.music.pack(fill="x", padx=16, pady=(0, 14))
        self.msg = ctk.CTkLabel(b, text="", font=(FONT, 13), text_color=AMBER, wraplength=360, justify="left")
        self.msg.pack(anchor="w", padx=30, pady=(8, 0))
        ctk.CTkButton(b, text="Add app", height=46, corner_radius=14, font=(FONT, 15, "bold"),
                      fg_color=GREEN, hover_color=GREEN_DK, text_color="#ffffff",
                      command=self.add).pack(fill="x", padx=14, pady=(8, 10))
        ctk.CTkLabel(b, text="Tip: the list shows apps that are open right now, so open your game first. "
                             "Albums, playlists, artists and \u201cmy gym playlist on shuffle\u201d all work.",
                     font=(FONT, 12), text_color=MUTED, wraplength=340, justify="left").pack(anchor="w", padx=30)

    def _picked(self, label):
        if label in self.choices:
            self.exe = self.choices[label]
            return
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=self.win, title="Pick the app",
                                          filetypes=[("Apps", "*.exe")])
        self.exe = os.path.basename(path) if path else None
        self.pick.set(app_label(self.exe) if self.exe else "Choose an app")

    def add(self):
        music = re.sub(r"\s+", " ", self.music.get().replace("|", " ")).strip()
        if not self.exe:
            self.msg.configure(text="Choose an app first.")
        elif not music:
            self.msg.configure(text="Type what it should play.")
        else:
            items = [i for i in read_app_music() if i["exe"].lower() != self.exe.lower()]
            items.append({"exe": self.exe, "name": app_label(self.exe), "music": music})
            write_app_music(items)
            self.exe = None
            self.render()

    def delete(self, idx):
        items = read_app_music()
        if 0 <= idx < len(items):
            items.pop(idx)
            write_app_music(items)
        self.render()


class CustomCommandsWindow:
    """Make your own voice commands: 'when I say X, do Y'."""

    def __init__(self, app):
        self.app = app
        w = self.win = GlassWindow(app.root)
        w.title("Custom Commands")
        w.geometry("430x760")
        w.after(200, w.lift)
        ctk.CTkLabel(w, text="Custom Commands", font=(FONT, 30, "bold"), text_color=FG,
                     anchor="w").pack(anchor="w", padx=24, pady=(26, 0))
        ctk.CTkLabel(w, text=f'Say "{app.wake_name}", then your phrase. Changes work right away.',
                     font=(FONT, 13), text_color=MUTED, anchor="w", wraplength=380,
                     justify="left").pack(anchor="w", padx=24, pady=(0, 4))
        self.body = ctk.CTkScrollableFrame(w, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=10, pady=(0, 14))
        self.render()

    def render(self):
        for c in self.body.winfo_children():
            c.destroy()
        b = self.body
        items = read_custom()

        ctk.CTkLabel(b, text="YOUR COMMANDS", font=(FONT, 11), text_color=MUTED,
                     anchor="w").pack(anchor="w", padx=30, pady=(14, 4))
        g = Card(b)
        g.pack(fill="x", padx=14)
        if not items:
            ctk.CTkLabel(g, text="None yet. Make one below.", font=(FONT, 14), text_color=MUTED,
                         anchor="w").pack(anchor="w", padx=16, pady=14)
        verbs = {v[0]: (k, v[2]) for k, v in CUSTOM_KINDS.items()}
        for i, item in enumerate(items):
            if i:
                tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM))
            f = ctk.CTkFrame(g, fg_color="transparent")
            f.pack(fill="x", padx=16, pady=9)
            t = ctk.CTkFrame(f, fg_color="transparent")
            t.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(t, text=f'"{item.get("phrase", "")}"', font=(FONT, 15), text_color=FG,
                         anchor="w").pack(anchor="w")
            verb = verbs.get(item.get("type"), ("", "Does"))[1]
            val = item.get("value", "")
            if item.get("type") == "app":
                val = os.path.basename(val) or val
            ctk.CTkLabel(t, text=f"{verb} {val}", font=(FONT, 12), text_color=MUTED, anchor="w",
                         wraplength=270, justify="left").pack(anchor="w")
            d = ctk.CTkLabel(f, text="Delete", font=(FONT, 14), text_color=RED, cursor="hand2")
            d.pack(side="right")
            d.bind("<Button-1>", lambda e, idx=i: self.delete(idx))

        # new command form
        ctk.CTkLabel(b, text="NEW COMMAND", font=(FONT, 11), text_color=MUTED,
                     anchor="w").pack(anchor="w", padx=30, pady=(22, 4))
        g = Card(b)
        g.pack(fill="x", padx=14)
        entry = dict(fg_color=CARD2, border_width=0, corner_radius=8, height=36, font=(FONT, 13),
                     text_color=FG, placeholder_text_color=MUTED)
        ctk.CTkLabel(g, text="When I say", font=(FONT, 15), text_color=FG,
                     anchor="w").pack(anchor="w", padx=16, pady=(12, 4))
        self.phrase_entry = ctk.CTkEntry(g, placeholder_text="e.g. gym time", **entry)
        self.phrase_entry.pack(fill="x", padx=16)
        tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM), pady=(12, 0))
        row = ctk.CTkFrame(g, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(10, 4))
        ctk.CTkLabel(row, text="Do this", font=(FONT, 15), text_color=FG).pack(side="left")
        self.kind = ctk.StringVar(value="Play music")
        ctk.CTkOptionMenu(row, variable=self.kind, values=list(CUSTOM_KINDS), width=190,
                          dynamic_resizing=False, command=lambda _: self._kind_changed(),
                          fg_color=CARD2, button_color=CARD2, button_hover_color=LINE, text_color=FG,
                          dropdown_fg_color=CARD2, dropdown_hover_color=LINE, corner_radius=8,
                          font=(FONT, 13), dropdown_font=(FONT, 13), height=30).pack(side="right")
        vrow = ctk.CTkFrame(g, fg_color="transparent")
        vrow.pack(fill="x", padx=16, pady=(4, 14))
        self.value_entry = ctk.CTkEntry(vrow, placeholder_text=CUSTOM_KINDS["Play music"][1], **entry)
        self.value_entry.pack(side="left", fill="x", expand=True)
        self.browse = ctk.CTkButton(vrow, text="Browse", width=80, height=36, corner_radius=8,
                                    fg_color=CARD2, hover_color=LINE, text_color=BLUE, font=(FONT, 13),
                                    command=self._browse)
        self.err = ctk.CTkLabel(b, text="", font=(FONT, 12), text_color=RED, anchor="w")
        self.err.pack(anchor="w", padx=30, pady=(4, 0))
        ctk.CTkButton(b, text="Add command", height=46, corner_radius=14, fg_color=GREEN,
                      hover_color=GREEN_DK, text_color="#ffffff", font=(FONT, 15, "bold"),
                      command=self.add).pack(fill="x", padx=14, pady=(8, 10))
        self._kind_changed()

    def _kind_changed(self):
        kind, hint, _ = CUSTOM_KINDS[self.kind.get()]
        self.value_entry.configure(placeholder_text=hint)
        if kind == "app":
            self.browse.pack(side="right", padx=(8, 0))
        else:
            self.browse.pack_forget()

    def _browse(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=self.win, title="Pick an app or file")
        if path:
            self.value_entry.delete(0, "end")
            self.value_entry.insert(0, os.path.normpath(path))

    def add(self):
        phrase = re.sub(r"\s+", " ", self.phrase_entry.get().strip().lower())
        value = self.value_entry.get().strip()
        kind = CUSTOM_KINDS[self.kind.get()][0]
        if not phrase:
            self.err.configure(text="Type what you want to say.")
            return
        if not value:
            self.err.configure(text="Fill in what it should do.")
            return
        items = [i for i in read_custom() if i.get("phrase") != phrase]
        items.append({"phrase": phrase, "type": kind, "value": value})
        write_custom(items)
        self.render()

    def delete(self, idx):
        items = read_custom()
        if 0 <= idx < len(items):
            items.pop(idx)
            write_custom(items)
        self.render()


class Onboarding:
    """First-run setup: welcome, sign in to Spotify, try a command."""

    def __init__(self, app):
        self.app = app
        w = self.win = GlassWindow(app.root)
        w.title("Set up Spotify Voice")
        w.geometry("430x660")
        w.resizable(False, False)
        w.transient(app.root)
        w.after(200, w.lift)
        w.protocol("WM_DELETE_WINDOW", self.finish)
        self.page = 0
        self.signed_in = False
        self.body = ctk.CTkFrame(w, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=28, pady=(28, 0))
        self.dots = ctk.CTkLabel(w, text="", font=(FONT, 18), text_color=MUTED)
        self.dots.pack(pady=(0, 6))
        self.btn = ctk.CTkButton(w, text="", height=50, corner_radius=14, fg_color=GREEN,
                                 hover_color=GREEN_DK, text_color="#ffffff", font=(FONT, 16, "bold"),
                                 command=self.next)
        self.btn.pack(fill="x", padx=28, pady=(0, 24))
        self.show(0)

    def _clear(self):
        for c in self.body.winfo_children():
            c.destroy()

    def _title(self, text, sub):
        ctk.CTkLabel(self.body, text=text, font=(FONT, 28, "bold"), text_color=FG, anchor="w",
                     justify="left", wraplength=370).pack(anchor="w")
        ctk.CTkLabel(self.body, text=sub, font=(FONT, 14), text_color=MUTED, anchor="w",
                     justify="left", wraplength=370).pack(anchor="w", pady=(6, 18))

    def _list(self, rows):
        g = Card(self.body)
        g.pack(fill="x")
        for i, (icon, title, text) in enumerate(rows):
            if i:
                tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(56, 0))
            f = ctk.CTkFrame(g, fg_color="transparent")
            f.pack(fill="x", padx=14, pady=10)
            ctk.CTkLabel(f, text=icon, font=(FONT, 20), width=30).pack(side="left", padx=(0, 12))
            t = ctk.CTkFrame(f, fg_color="transparent")
            t.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(t, text=title, font=(FONT, 15), text_color=FG, anchor="w").pack(anchor="w")
            ctk.CTkLabel(t, text=text, font=(FONT, 12), text_color=MUTED, anchor="w", justify="left",
                         wraplength=290).pack(anchor="w")
        return g

    def show(self, n):
        self.page = n
        self._clear()
        self.dots.configure(text="  ".join("●" if i == n else "○" for i in range(4)))
        if n == 0:
            self._title("Welcome to\nSpotify Voice", "Control Spotify with your voice. Setup takes about a minute.")
            self._list([
                ("🎧", "Spotify Premium", "Voice control needs a Premium account."),
                ("💻", "The Spotify app open", "It controls the Spotify desktop app on this PC."),
                ("🎙️", "A microphone", "Any headset or desk mic works."),
            ])
            self.btn.configure(text="Get started", state="normal")
        elif n == 1:
            self._title("Connect your Spotify", "Spotify needs a free key so the app can control "
                                                "your account. It takes about two minutes.")
            steps = Card(self.body)
            steps.pack(fill="x")
            def step(num, text, widget=None):
                f = ctk.CTkFrame(steps, fg_color="transparent")
                f.pack(fill="x", padx=14, pady=(10, 0))
                ctk.CTkLabel(f, text=str(num), width=24, height=24, corner_radius=12, fg_color=GREEN,
                             text_color="#ffffff", font=(FONT, 12, "bold")).pack(side="left", anchor="n")
                ctk.CTkLabel(f, text=text, font=(FONT, 13), text_color=FG, anchor="w", justify="left",
                             wraplength=300).pack(side="left", padx=10, fill="x")
                if widget:
                    widget(steps).pack(anchor="w", padx=48, pady=(4, 0))
            small = dict(height=30, corner_radius=8, font=(FONT, 13), fg_color=CARD2, hover_color=LINE,
                         text_color=BLUE)
            step(1, "Open the Spotify developer site and log in with your Spotify account. "
                    "Accept the terms if asked.",
                 lambda p: ctk.CTkButton(p, text="Open developer.spotify.com ↗", width=230, **small,
                                         command=lambda: webbrowser.open("https://developer.spotify.com/dashboard")))
            step(2, "Click Create app. Name and description can be anything.")
            step(3, "Under Redirect URI, paste this and click Add:",
                 lambda p: ctk.CTkButton(p, text=f"Copy  {REDIRECT_URI}", width=300, **small,
                                         command=self._copy_uri))
            step(4, "Tick the terms box and click Save. Then copy the Client ID from the app's page "
                    "and paste it here:")
            self.cid = ctk.StringVar(value=self.app.cfg.get("SPOTIPY_CLIENT_ID", ""))
            ctk.CTkEntry(steps, textvariable=self.cid, placeholder_text="Client ID", height=36,
                         fg_color=CARD2, border_width=0, corner_radius=8, font=(FONT, 13), text_color=FG,
                         placeholder_text_color=MUTED).pack(fill="x", padx=(48, 14), pady=(6, 14))
            self.err = ctk.CTkLabel(self.body, text="", font=(FONT, 12), text_color=RED, anchor="w",
                                    wraplength=370, justify="left")
            self.err.pack(anchor="w", pady=(6, 0))
            self.btn.configure(text="Continue", state="normal")
        elif n == 2:
            self._title("Sign in to Spotify", "A Spotify page will open in your browser. Log in with the same "
                                          "account and click Agree, then come back here.")
            self.status = ctk.CTkLabel(self.body, text="", font=(FONT, 15), text_color=MUTED,
                                       anchor="w", justify="left", wraplength=370)
            self.status.pack(anchor="w", pady=(6, 0))
            if self.signed_in:
                self._signed_in_ui()
            else:
                self.btn.configure(text="Sign in with Spotify", state="normal")
        else:
            self._title("Try it out", f'Wait until it says Listening, then say "{self.app.wake_name}, skip". '
                                      "Change the wake word any time in Settings.")
            card = Card(self.body)
            card.pack(fill="x")
            self.live = ctk.CTkLabel(card, text="Getting ready…", font=(FONT, 17, "bold"),
                                     text_color=FG, anchor="w")
            self.live.pack(anchor="w", padx=16, pady=(14, 2))
            self.live_sub = ctk.CTkLabel(card, text="The first start can take a minute.", font=(FONT, 13),
                                         text_color=MUTED, anchor="w", wraplength=340, justify="left")
            self.live_sub.pack(anchor="w", padx=16, pady=(0, 14))
            self.btn.configure(text="Done", state="normal")

    def _signed_in_ui(self):
        self.status.configure(text=f"✓  Signed in as {self.app.user or 'you'}", text_color=GREEN)
        self.btn.configure(text="Continue", state="normal")

    def _copy_uri(self):
        self.win.clipboard_clear()
        self.win.clipboard_append(REDIRECT_URI)

    def next(self):
        if self.page == 0:
            self.show(1)
        elif self.page == 1:
            cid = self.cid.get().strip()
            if not re.fullmatch(r"[0-9a-fA-F]{32}", cid):
                self.err.configure(text="That doesn't look like a Client ID. It's 32 letters and numbers, "
                                        "shown on your app's page under Basic Information.")
                return
            self.app.cfg["SPOTIPY_CLIENT_ID"] = cid
            self.app.cfg["SPOTIPY_CLIENT_SECRET"] = ""
            write_env(self.app.cfg)
            os.environ["SPOTIPY_CLIENT_ID"] = cid
            os.environ["SPOTIPY_CLIENT_SECRET"] = ""
            self.show(2)
        elif self.page == 2:
            if self.signed_in:
                self.show(3)
            else:
                self.status.configure(text="Waiting for you to sign in in your browser…", text_color=MUTED)
                self.btn.configure(text="Waiting…", state="disabled")
                self.app.start()
        else:
            self.finish()

    def finish(self):
        self.app.onboard = None
        self.win.destroy()
        if not self.app.running and self.app._has_key():
            self.app.start()

    def on_line(self, msg):
        if msg.startswith("Signed in to Spotify as"):
            self.signed_in = True
            self.app.user = msg.split(" as ", 1)[1]
            if self.page == 2:
                self._signed_in_ui()
        if self.page == 3:
            if msg.startswith("Ready"):
                self.live.configure(text="Listening")
                self.live_sub.configure(text=f'Say "{self.app.wake_name}, skip" now.')
            elif msg.startswith("Wake word"):
                self.live.configure(text="I heard you…")
            elif msg.startswith("Heard:"):
                self.live.configure(text="It works! 🎉")
                self.live_sub.configure(text=f"You said: {msg[6:].strip()}")
            elif msg.startswith("Warning: the mic is sending pure silence"):
                self.live_sub.configure(text="Your mic is silent. Check Windows mic privacy settings, "
                                             "or pick your mic in Settings.")

    def on_exit(self, reason):
        if self.page == 2 and not self.signed_in:
            if reason == "notallowed":
                self.status.configure(text="Spotify says this account can't use that key. Sign in with the "
                                           "same account you made the key with, or go back and check the "
                                           "Client ID.", text_color=RED)
            else:
                self.status.configure(text="Sign-in didn't finish. Try again.", text_color=AMBER)
            self.btn.configure(text="Try again", state="normal")


class SettingsWindow:
    def __init__(self, app):
        self.app = app
        cfg = app.cfg
        w = self.win = GlassWindow(app.root)
        w.title("Settings")
        w.geometry("430x760")
        w.after(200, w.lift)

        ctk.CTkLabel(w, text="Settings", font=(FONT, 30, "bold"), text_color=FG,
                     anchor="w").pack(anchor="w", padx=24, pady=(26, 4))
        body = ctk.CTkScrollableFrame(w, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=10)

        drop = dict(fg_color=CARD2, button_color=CARD2, button_hover_color=LINE, text_color=FG,
                    dropdown_fg_color=CARD2, dropdown_hover_color=LINE, corner_radius=8,
                    font=(FONT, 13), dropdown_font=(FONT, 13), height=30)
        slider = dict(progress_color=GREEN, button_color=KNOB, button_hover_color=KNOB,
                      fg_color=GREY, height=18)
        switch = dict(text="", progress_color=GREEN, fg_color=GREY, button_color=KNOB,
                      button_hover_color=KNOB, switch_width=46, switch_height=26, width=50)

        def group(header, footer=None):
            ctk.CTkLabel(body, text=header, font=(FONT, 11), text_color=MUTED,
                         anchor="w").pack(anchor="w", padx=30, pady=(18, 4))
            g = Card(body)
            g.pack(fill="x", padx=14)
            g._rows = 0
            g._footer = footer
            return g

        def footer(g):
            if g._footer:
                ctk.CTkLabel(body, text=g._footer, font=(FONT, 12), text_color=MUTED, anchor="w",
                             justify="left", wraplength=310).pack(anchor="w", padx=30, pady=(4, 0))

        def row(g, title, make=None):
            if g._rows:
                tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM))
            g._rows += 1
            f = ctk.CTkFrame(g, fg_color="transparent")
            f.pack(fill="x", padx=16, pady=9)
            ctk.CTkLabel(f, text=title, font=(FONT, 15), text_color=FG, anchor="w").pack(side="left")
            if make:
                make(f).pack(side="right")
            return f

        def slider_row(g, left, right, var, lo, hi, command=None):
            if g._rows:
                tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM))
            g._rows += 1
            f = ctk.CTkFrame(g, fg_color="transparent")
            f.pack(fill="x", padx=16, pady=10)
            ctk.CTkLabel(f, text=left, font=(FONT, 12), text_color=MUTED).pack(side="left")
            ctk.CTkLabel(f, text=right, font=(FONT, 12), text_color=MUTED).pack(side="right")
            ctk.CTkSlider(f, from_=lo, to=hi, variable=var, command=command, **slider).pack(side="left", fill="x",
                                                                            expand=True, padx=10)

        # look
        g = group("LOOK", "See-through, blurred windows. Drag left for clearer glass, right for more tint. "
                          "Dark or light changes when you save."
                  if windows_transparency_on() else
                  "Windows has its own transparency turned off, so the glass will look solid. Turn on "
                  "Transparency effects in Windows Settings, under Personalization, then Colors.")
        self.glass = ctk.BooleanVar(value=cfg.get("GLASS") == "true")
        self.glass_tint = ctk.DoubleVar(value=float(cfg.get("GLASS_TINT", "0.5")))
        preview = lambda *_: set_glass(self.glass.get(), self.glass_tint.get())
        row(g, "Liquid Glass", lambda f: ctk.CTkSwitch(f, variable=self.glass, command=preview, **switch))
        self.glass_style = ctk.StringVar(value="Light" if cfg.get("GLASS_STYLE") == "light" else "Dark")
        row(g, "Glass color", lambda f: ctk.CTkSegmentedButton(
            f, values=["Dark", "Light"], variable=self.glass_style, fg_color=CARD2, unselected_color=CARD2,
            selected_color=PICKED, selected_hover_color=PICKED, unselected_hover_color=LINE,
            text_color="#ffffff" if not GLASS_LIGHT else "#101014", font=(FONT, 13), corner_radius=8))
        slider_row(g, "Clear", "Tinted", self.glass_tint, 0.0, 1.0, preview)
        footer(g)
        # closing without saving puts the old look back
        w.bind("<Destroy>", lambda e: e.widget is w and app.apply_glass())

        # wake word
        g = group("WAKE WORD", "Use Hey Jarvis, or type your own (like \"hey buddy\"). Hey Jarvis is "
                               "the most reliable. Lower sensitivity if it goes off by accident; "
                               "raise it if it misses you.")
        current = cfg.get("WAKE_WORD", "hey_jarvis")
        self.wake = ctk.StringVar(value=next((k for k, v in WAKE_WORDS.items() if v == current),
                                             current.replace("_", " ").title()))
        combo = dict(fg_color=CARD2, border_width=0, button_color=CARD2, button_hover_color=LINE,
                     dropdown_fg_color=CARD2, dropdown_hover_color=LINE, corner_radius=8,
                     font=(FONT, 13), dropdown_font=(FONT, 13), height=30, text_color=FG)
        row(g, "Wake word", lambda f: ctk.CTkComboBox(f, variable=self.wake, values=list(WAKE_WORDS),
                                                       width=170, **combo))
        self.sens = ctk.DoubleVar(value=1.0 - float(cfg.get("WAKE_THRESHOLD", "0.5")))
        slider_row(g, "Less", "More", self.sens, 0.2, 0.7)
        footer(g)

        # microphone
        g = group("MICROPHONE")
        self.mics = self._mic_list()
        names = ["Automatic"] + [n for _, n in self.mics]
        cur = cfg.get("MIC_INDEX", "")
        self.mic = ctk.StringVar(value=next((n for i, n in self.mics if str(i) == cur), "Automatic"))
        row(g, "Input", lambda f: ctk.CTkOptionMenu(f, variable=self.mic, values=names, width=220,
                                                     dynamic_resizing=False, **drop))

        # sounds
        g = group("SOUNDS")
        self.chime = ctk.BooleanVar(value=cfg.get("CHIME", "true") == "true")
        row(g, "Wake chime", lambda f: ctk.CTkSwitch(f, variable=self.chime, **switch))
        self.chime_vol = ctk.DoubleVar(value=float(cfg.get("CHIME_VOLUME", "0.12")))
        slider_row(g, "🔈", "🔊", self.chime_vol, 0.02, 0.5)
        self.speak = ctk.BooleanVar(value=cfg.get("SPEAK_REPLIES", "false") == "true")
        row(g, "Talk back", lambda f: ctk.CTkSwitch(f, variable=self.speak, **switch))
        voices = {
            "Jarvis (Daniel + Fable)": ("jarvis", "bm_daniel:0.65,bm_fable:0.35", "0.95", "true"),
            "Daniel (smooth)": ("jarvis", "bm_daniel", "0.93", "true"),
            "Daniel + George": ("jarvis", "bm_daniel:0.6,bm_george:0.4", "0.95", "true"),
            "Daniel + Lewis": ("jarvis", "bm_daniel:0.6,bm_lewis:0.4", "0.95", "true"),
            "Daniel": ("jarvis", "bm_daniel", "1.0", "false"),
            "George": ("jarvis", "bm_george", "1.0", "false"),
            "Lewis": ("jarvis", "bm_lewis", "1.0", "false"),
            "Fable": ("jarvis", "bm_fable", "1.0", "false"),
            "Windows voice": ("windows", "", "1.0", "false"),
        }
        self.voices = voices
        cur = (cfg.get("VOICE", "jarvis"), cfg.get("JARVIS_VOICE", "bm_daniel:0.65,bm_fable:0.35"),
               cfg.get("JARVIS_SPEED", "0.95"), cfg.get("JARVIS_POLISH", "true"))
        self.voice = ctk.StringVar(value=next((k for k, v in voices.items()
                                               if v == cur or (v[0] == "windows" == cur[0])), "Jarvis (Daniel + Fable)"))
        row(g, "Voice", lambda f: ctk.CTkOptionMenu(f, variable=self.voice, values=list(voices),
                                                     width=200, dynamic_resizing=False, **drop))
        self.sir = ctk.BooleanVar(value=cfg.get("SAY_SIR", "true") == "true")
        row(g, "Call me \"sir\"", lambda f: ctk.CTkSwitch(f, variable=self.sir, **switch))

        # spotify
        g = group("SPOTIFY")
        row(g, "Account", lambda f: ctk.CTkLabel(f, text=app.user or "Not signed in",
                                                  font=(FONT, 15), text_color=MUTED))
        entry = dict(fg_color=CARD2, border_width=0, corner_radius=8, height=34, font=(FONT, 13),
                     text_color=FG, placeholder_text_color=MUTED)
        kf = ctk.CTkFrame(g, fg_color="transparent")
        tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM))
        kf.pack(fill="x")
        ctk.CTkLabel(kf, text="Client ID", font=(FONT, 15), text_color=FG, anchor="w").pack(anchor="w", padx=16, pady=(9, 4))
        self.cid = ctk.StringVar(value=cfg.get("SPOTIPY_CLIENT_ID", ""))
        ctk.CTkEntry(kf, textvariable=self.cid, placeholder_text="From developer.spotify.com",
                     **entry).pack(fill="x", padx=16)
        link = ctk.CTkLabel(kf, text="Open developer dashboard", font=(FONT, 13),
                            text_color=BLUE, cursor="hand2", anchor="w")
        link.pack(anchor="w", padx=16, pady=(8, 0))
        link.bind("<Button-1>", lambda e: webbrowser.open("https://developer.spotify.com/dashboard"))
        ctk.CTkLabel(kf, text=f"Redirect URI: {REDIRECT_URI}", font=(FONT, 12),
                     text_color=MUTED, anchor="w").pack(anchor="w", padx=16, pady=(0, 10))
        g._rows += 1
        so = row(g, "")
        b2 = ctk.CTkLabel(so, text="Sign Out", font=(FONT, 15), text_color=RED, cursor="hand2")
        b2.pack(side="left")
        b2.bind("<Button-1>", lambda e: self._sign_out())

        # custom commands
        g = group("COMMANDS")
        cr = row(g, "Custom commands")
        arrow = ctk.CTkLabel(cr, text=f"{len(read_custom())}  ›", font=(FONT, 15), text_color=MUTED,
                             cursor="hand2")
        arrow.pack(side="right")
        for wdg in (cr, arrow) + tuple(cr.winfo_children()):
            wdg.bind("<Button-1>", lambda e: CustomCommandsWindow(app))
        tk.Frame(g, bg=LINE, height=1).pack(fill="x", padx=(16, RIM))
        kr = row(g, "Keybinds")
        karrow = ctk.CTkLabel(kr, text=f"{len(read_keybinds())}  ›", font=(FONT, 15), text_color=MUTED,
                              cursor="hand2")
        karrow.pack(side="right")
        for wdg in (kr, karrow) + tuple(kr.winfo_children()):
            wdg.bind("<Button-1>", lambda e: KeybindsWindow(app))

        # extras
        g = group("EXTRAS", "The song card shows for a few seconds when you ask what's playing.")
        self.card = ctk.BooleanVar(value=cfg.get("SONG_CARD", "true") == "true")
        row(g, "Song card", lambda f: ctk.CTkSwitch(f, variable=self.card, **switch))
        self.app_music = ctk.BooleanVar(value=cfg.get("APP_MUSIC", "true") == "true")
        row(g, "Play music when apps open", lambda f: ctk.CTkSwitch(f, variable=self.app_music, **switch))
        ar = row(g, "Music for apps")
        aarrow = ctk.CTkLabel(ar, text=f"{len(read_app_music())}  ›", font=(FONT, 15), text_color=MUTED,
                              cursor="hand2")
        aarrow.pack(side="right")
        for wdg in (ar, aarrow) + tuple(ar.winfo_children()):
            wdg.bind("<Button-1>", lambda e: AppMusicWindow(app))
        footer(g)

        def opens(g, title, right, make):
            f = row(g, title)
            a = ctk.CTkLabel(f, text=f"{right}  ›" if right else "›", font=(FONT, 15), text_color=MUTED, cursor="hand2")
            a.pack(side="right")
            for wdg in (f, a) + tuple(f.winfo_children()):
                wdg.bind("<Button-1>", lambda e: make(app))

        # my song + wrapped
        g = group("YOU", "Your song plays when you say “play my song.” Stats stay on this PC and only count what you say "
                         "after the wake word. Ask for your “mini wrapped” any time.")
        self.my_song = ctk.StringVar(value=extras.my_song_text())
        self.my_song_was = self.my_song.get()
        row(g, "My song", lambda f: ctk.CTkEntry(f, textvariable=self.my_song, width=210, height=32, corner_radius=8,
                                                 border_width=0, fg_color=CARD2, text_color=FG, font=(FONT, 13)))
        opens(g, "Voice Wrapped", "", WrappedWindow)
        self.stats = ctk.BooleanVar(value=cfg.get("KEEP_STATS", "true") == "true")
        row(g, "Keep stats for Wrapped", lambda f: ctk.CTkSwitch(f, variable=self.stats, **switch))
        footer(g)

        g = group("HELP")
        if extras.is_maker():
            opens(g, "Bug reports", str(len(extras.read_reports())), ReportsWindow)
        opens(g, "Report a bug", "", ReportWindow)

        # startup
        g = group("LOWER THE MUSIC", "Turns down Spotify, then brings it back up. Your game and Discord stay as "
                                     "they are. The amount is for Discord.")
        self.duck_cmd = ctk.BooleanVar(value=cfg.get("DUCK_ON_COMMAND", "true") == "true")
        row(g, "While I give a command", lambda f: ctk.CTkSwitch(f, variable=self.duck_cmd, **switch))
        self.duck = ctk.BooleanVar(value=cfg.get("DUCK_FOR_TALK", "true") == "true")
        row(g, "When people talk in Discord", lambda f: ctk.CTkSwitch(f, variable=self.duck, **switch))
        amounts = {"A little": "60", "Medium": "30", "A lot": "12"}
        self.duck_amounts = amounts
        now = cfg.get("DUCK_TALK_LEVEL", "30")
        self.duck_amount = ctk.StringVar(value=next((k for k, v in amounts.items() if v == now), "Medium"))
        row(g, "How much", lambda f: ctk.CTkOptionMenu(
            f, variable=self.duck_amount, values=list(amounts), width=130, fg_color=CARD2, button_color=CARD2,
            button_hover_color=LINE, text_color=FG, dropdown_fg_color=CARD2, dropdown_hover_color=LINE,
            corner_radius=8, font=(FONT, 13), dropdown_font=(FONT, 13), height=30))
        footer(g)

        g = group("GENERAL", f"Keep running: closing the window hides it by the clock and it keeps listening. "
                             f"Start hidden: when Windows starts, no window opens, just the icon by the clock. "
                             f"Right-click that icon to open or quit.  ·  Version {APP_VERSION}")
        self.keep = ctk.BooleanVar(value=cfg.get("KEEP_RUNNING", "true") == "true")
        row(g, "Keep running when closed", lambda f: ctk.CTkSwitch(f, variable=self.keep, **switch))
        self.startup = ctk.BooleanVar(value=startup_enabled())
        row(g, "Start with Windows", lambda f: ctk.CTkSwitch(f, variable=self.startup, **switch))
        self.hidden = ctk.BooleanVar(value=cfg.get("START_HIDDEN", "true") == "true")
        row(g, "Start hidden (tray only)", lambda f: ctk.CTkSwitch(f, variable=self.hidden, **switch))
        footer(g)
        ctk.CTkFrame(body, fg_color="transparent", height=12).pack()

        bar = ctk.CTkFrame(w, fg_color="transparent")
        bar.pack(fill="x", padx=24, pady=16)
        ctk.CTkButton(bar, text="Save", height=50, corner_radius=14, fg_color=GREEN,
                      hover_color=GREEN_DK, text_color="#ffffff", font=(FONT, 16, "bold"),
                      command=self.save).pack(side="left", expand=True, fill="x", padx=(0, 5))
        ctk.CTkButton(bar, text="Cancel", height=50, corner_radius=14, fg_color=CARD, hover_color=CARD2,
                      text_color=BLUE, font=(FONT, 16), command=w.destroy).pack(side="left", expand=True,
                                                                               fill="x", padx=(5, 0))

    def _mic_list(self):
        try:
            import sounddevice as sd
            apis = [h["name"] for h in sd.query_hostapis()]
            out, seen = [], set()
            for i, d in enumerate(sd.query_devices()):
                if d["max_input_channels"] < 1 or apis[d["hostapi"]] != "MME":
                    continue
                name = d["name"]
                if any(x in name.lower() for x in ("sound mapper", "stereo mix", "primary sound")):
                    continue
                if name in seen:
                    continue
                seen.add(name)
                out.append((i, name))
            return out
        except Exception:
            return []

    def _sign_out(self):
        try:
            os.remove(os.path.join(DATA_DIR, ".spotify_cache"))
        except FileNotFoundError:
            pass
        messagebox.showinfo(APP_NAME, "Signed out. Restart the app to sign in again.", parent=self.win)

    def save(self):
        cfg = self.app.cfg
        typed = self.wake.get().strip()
        if typed in WAKE_WORDS:
            cfg["WAKE_WORD"] = WAKE_WORDS[typed]
        else:
            custom = re.sub(r"[^a-z' ]", "", typed.lower()).strip()
            custom = re.sub(r"\s+", " ", custom)
            cfg["WAKE_WORD"] = custom or "hey_jarvis"
        cfg["WAKE_THRESHOLD"] = f"{1.0 - self.sens.get():.2f}"
        mic_name = self.mic.get()
        cfg["MIC_INDEX"] = next((str(i) for i, n in self.mics if n == mic_name), "")
        cfg["CHIME"] = "true" if self.chime.get() else "false"
        cfg["CHIME_VOLUME"] = f"{self.chime_vol.get():.2f}"
        cfg["SPEAK_REPLIES"] = "true" if self.speak.get() else "false"
        kind, name, speed, polish = self.voices.get(self.voice.get(), self.voices["Jarvis (Daniel + Fable)"])
        cfg["VOICE"] = kind
        if name:
            cfg["JARVIS_VOICE"], cfg["JARVIS_SPEED"], cfg["JARVIS_POLISH"] = name, speed, polish
        cfg["SAY_SIR"] = "true" if self.sir.get() else "false"
        cfg["KEEP_RUNNING"] = "true" if self.keep.get() else "false"
        cfg["START_HIDDEN"] = "true" if self.hidden.get() else "false"
        cfg["KEEP_STATS"] = "true" if self.stats.get() else "false"
        mine = self.my_song.get().strip()
        if mine != self.my_song_was:
            extras.set_my_song(**({"query": mine} if mine else {}))
        cfg["SONG_CARD"] = "true" if self.card.get() else "false"
        cfg["APP_MUSIC"] = "true" if self.app_music.get() else "false"
        cfg["GLASS"] = "true" if self.glass.get() else "false"
        cfg["GLASS_STYLE"] = self.glass_style.get().lower()
        cfg["GLASS_TINT"] = f"{self.glass_tint.get():.2f}"
        cfg["DUCK_ON_COMMAND"] = "true" if self.duck_cmd.get() else "false"
        cfg["DUCK_FOR_TALK"] = "true" if self.duck.get() else "false"
        cfg["DUCK_TALK_LEVEL"] = self.duck_amounts.get(self.duck_amount.get(), "30")
        old_id = cfg.get("SPOTIPY_CLIENT_ID")
        cfg["SPOTIPY_CLIENT_ID"] = self.cid.get().strip()
        cfg["SPOTIPY_CLIENT_SECRET"] = ""
        if cfg["SPOTIPY_CLIENT_ID"] != old_id:
            try:
                os.remove(os.path.join(DATA_DIR, ".spotify_cache"))
            except FileNotFoundError:
                pass
        write_env(cfg)
        set_startup(self.startup.get())
        self.app.restart_app()


# ------------------------------------------------------------------ only one copy at a time
_instance = {}


def claim_single_instance():
    """True if this is the only copy. Otherwise asks the running copy to show itself."""
    if not sys.platform.startswith("win"):
        return True
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = k.CreateEventW.restype = wintypes.HANDLE
    k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k.SetEvent.argtypes = k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD
    show = k.CreateEventW(None, False, False, "SpotifyVoiceShowWindow")
    # after a settings restart the old copy may need a moment to finish closing
    end = time.time() + (10 if "--restarted" in sys.argv else 0)
    while True:
        m = k.CreateMutexW(None, False, "SpotifyVoiceRunning")
        if ctypes.get_last_error() != 183:                  # ERROR_ALREADY_EXISTS
            _instance.update(k=k, mutex=m, show=show)
            return True
        k.CloseHandle(m)
        if time.time() >= end:
            break
        time.sleep(0.2)
    if "--minimized" not in sys.argv:
        k.SetEvent(show)
    return False


def show_requested():
    return bool(_instance) and _instance["k"].WaitForSingleObject(_instance["show"], 0) == 0


def check_audio():
    """Used by the build test: can the packaged app talk to Windows' volume mixer?"""
    try:
        import spotify_voice as sv
        w = sv._WinAudio()
        w.refresh()
        extras._lock_up({"text": "x"})                       # and are the parts for bug reports there?
        result = f"ok: {len(w.voice)} voice, {len(w.music)} music"
    except Exception as e:
        result = f"{e.__class__.__name__}: {e}"
    with open(os.path.join(DATA_DIR, "audio_check.txt"), "w", encoding="utf-8") as f:
        f.write(result)


def main():
    if "--check-audio" in sys.argv:
        return check_audio()
    if not claim_single_instance():
        return
    root = ctk.CTk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
