"""
Spotify Voice — wake-word voice control for Spotify.

Listens offline for the wake word ("Claude" by default), then hears your
command, transcribes it locally with Whisper, and controls Spotify through
the official Web API. Audio never leaves your PC; only the Spotify commands do.

Run:  python spotify_voice.py
      python spotify_voice.py --list-mics
"""

import os
import re
import sys
import time
import queue
import random
import difflib
import threading

import numpy as np
import sounddevice as sd
from dotenv import load_dotenv

# Where settings, the Spotify login and hand-downloaded models live.
# The app sets SV_DATA_DIR (AppData); the run.bat version uses this folder.
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.getenv("SV_DATA_DIR") or HERE
os.makedirs(DATA_DIR, exist_ok=True)
_env = os.path.join(DATA_DIR, ".env")
load_dotenv(_env if os.path.exists(_env) else None, override=True)

STOP = threading.Event()        # set by the app's Stop button


INBOX = queue.Queue()           # typed commands and keybinds from the app


def submit(text):
    """Run a command as if it had been spoken (used by the type box and keybinds)."""
    text = (text or "").strip()
    if text:
        INBOX.put(text)


class Stopped(Exception):
    pass

# ---------------------------------------------------------------- settings
WAKE_WORD = os.getenv("WAKE_WORD", "claude").strip().lower()
WAKE_THRESHOLD = float(os.getenv("WAKE_THRESHOLD", "0.5"))
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base.en")
SPOTIFY_DEVICE_NAME = os.getenv("SPOTIFY_DEVICE_NAME", "").strip().lower()
MIC_INDEX = os.getenv("MIC_INDEX", "").strip()
DUCK_VOLUME = int(os.getenv("DUCK_VOLUME", "20"))
VOLUME_STEP = int(os.getenv("VOLUME_STEP", "15"))
SPEAK_REPLIES = os.getenv("SPEAK_REPLIES", "true").lower() == "true"
CHIME = os.getenv("CHIME", "true").lower() == "true"
LASTFM_API_KEY = os.getenv("LASTFM_API_KEY", "").strip()

SAMPLE_RATE = 16000
PC_WAKE = 0.1                # wake word score that counts as "the PC played it"
CHUNK = 1280                 # 80 ms frames, what openWakeWord expects
MAX_COMMAND_SECONDS = 9
NO_SPEECH_TIMEOUT = 4.0      # give up if you say nothing after the wake word
END_SILENCE = 1.3            # stop recording after this much quiet

SCOPES = " ".join([
    "user-modify-playback-state",
    "user-read-playback-state",
    "user-read-currently-playing",
    "playlist-read-private",
    "playlist-read-collaborative",
    "user-library-read",
    "user-library-modify",
    "user-read-recently-played",
    "user-top-read",
    "playlist-modify-private",
    "playlist-modify-public",
])


def log(msg):
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)


# ---------------------------------------------------------------- feedback
VOICE = os.getenv("VOICE", "jarvis").strip().lower()      # "jarvis" or "windows"
SAY_SIR = os.getenv("SAY_SIR", "true").lower() == "true"
# a voice name, or a blend like "bm_daniel:0.6,bm_george:0.4"
JARVIS_VOICE = os.getenv("JARVIS_VOICE", "bm_daniel:0.65,bm_fable:0.35")
JARVIS_SPEED = float(os.getenv("JARVIS_SPEED", "0.95"))
JARVIS_POLISH = os.getenv("JARVIS_POLISH", "true").lower() == "true"
KOKORO_MODEL = "kokoro-v1.0.onnx"                         # full-quality model
KOKORO_VOICES = "voices-v1.0.bin"
_tts_lock = threading.Lock()
try:
    import pyttsx3
except Exception:
    pyttsx3 = None

_kokoro = None
_kokoro_failed = False


def _kokoro_dir():
    for folder in (os.path.join(HERE, "models", "kokoro"), os.path.join(DATA_DIR, "models", "kokoro")):
        if os.path.isfile(os.path.join(folder, KOKORO_MODEL)) and os.path.isfile(os.path.join(folder, KOKORO_VOICES)):
            return folder
    return None


def _download_kokoro():
    """Fetch the voice once (about 350 MB) if it isn't bundled with the app."""
    import requests
    folder = os.path.join(DATA_DIR, "models", "kokoro")
    os.makedirs(folder, exist_ok=True)
    base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
    for fn in (KOKORO_VOICES, KOKORO_MODEL):
        dest = os.path.join(folder, fn)
        if os.path.isfile(dest):
            continue
        with requests.get(base + fn, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(dest + ".part", "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        os.replace(dest + ".part", dest)
    return folder


def _load_kokoro():
    global _kokoro, _kokoro_failed
    if _kokoro or _kokoro_failed:
        return _kokoro
    try:
        from kokoro_onnx import Kokoro
        folder = _kokoro_dir()
        if not folder:
            log("Downloading the Jarvis voice (one time, about 350 MB)…")
            folder = _download_kokoro()
        _kokoro = Kokoro(os.path.join(folder, KOKORO_MODEL), os.path.join(folder, KOKORO_VOICES))
    except Exception as e:
        _kokoro_failed = True
        log(f"Jarvis voice unavailable ({e.__class__.__name__}: {e}), using the Windows voice")
    return _kokoro


def warm_up_voice():
    """Load the voice in the background at startup so the first reply isn't slow."""
    if SPEAK_REPLIES and VOICE == "jarvis":
        threading.Thread(target=_load_kokoro, daemon=True).start()


def _voice_style(k):
    """Turn JARVIS_VOICE into something Kokoro can use (supports blends)."""
    if ":" not in JARVIS_VOICE and "," not in JARVIS_VOICE:
        return JARVIS_VOICE
    style, total = None, 0.0
    for part in JARVIS_VOICE.split(","):
        name, _, w = part.strip().partition(":")
        w = float(w or 1)
        v = k.get_voice_style(name.strip()) * w
        style = v if style is None else style + v
        total += w
    return style / (total or 1)


def _polish(a, sr):
    """Smooth the voice: a little warmth, softer highs, even level, soft room."""
    a = np.asarray(a, dtype=np.float64)
    n = len(a)
    X = np.fft.rfft(a)
    f = np.fft.rfftfreq(n, 1 / sr)
    gain = (1 + 0.25 * np.exp(-((f - 220) / 140) ** 2)) \
        * np.where(f > 5500, 10 ** (-4.5 / 20), 1.0) \
        * (1 - 0.35 * np.exp(-((f - 3200) / 700) ** 2))
    a = np.fft.irfft(X * gain, n)
    env = np.convolve(np.abs(a), np.ones(240) / 240, mode="same")
    thr = 0.12
    a = a * np.where(env > thr, (thr + (env - thr) * 0.5) / np.maximum(env, 1e-9), 1.0)
    rng = np.random.default_rng(1)
    L = int(sr * 0.25)
    ir = rng.standard_normal(L) * np.exp(-np.arange(L) / (sr * 0.05))
    ir /= np.abs(ir).sum()
    a = a * 0.9 + np.convolve(a, ir)[:n] * 0.35
    return a.astype(np.float32)


def _jarvis_say(text):
    k = _load_kokoro()
    if not k:
        return False
    audio, rate = k.create(text, voice=_voice_style(k), speed=JARVIS_SPEED, lang="en-gb")
    audio = np.asarray(audio, dtype=np.float32)
    if not len(audio):
        return False
    if JARVIS_POLISH:
        audio = _polish(audio, rate)
    peak = float(np.abs(audio).max()) or 1.0
    sd.play(audio / peak * 0.85, rate)
    sd.wait()
    return True


def _windows_say(text):
    if not pyttsx3:
        return
    engine = pyttsx3.init()
    engine.setProperty("rate", 180)
    if VOICE == "jarvis":                                # prefer a British voice if installed
        for v in engine.getProperty("voices"):
            vid = (v.id + " " + (v.name or "")).lower()
            if "en-gb" in vid or "george" in vid or "ryan" in vid or "en_gb" in vid:
                engine.setProperty("voice", v.id)
                break
    engine.say(text)
    engine.runAndWait()


def _style(text):
    """Butler-style phrasing for the Jarvis voice."""
    if VOICE != "jarvis":
        return text
    t = text.strip()
    if SAY_SIR and not t.endswith("?") and "sir" not in t.lower():
        t = t.rstrip(".!") + ", sir."
    return t


ACKS = {
    "pause": ["Pausing.", "Paused.", "Holding the music."],
    "play": ["Resuming.", "Right away.", "Back on."],
    "next": ["Skipping.", "Next track.", "Moving on."],
    "previous": ["Going back.", "Previous track."],
    "restart": ["From the top.", "Starting it over."],
}


def ack(action):
    """Short spoken confirmation for commands that otherwise stay silent."""
    if SPEAK_REPLIES and action in ACKS:
        speak(random.choice(ACKS[action]), quiet_log=True)


def speak(text, quiet_log=False, force=False):
    text = _style(text)
    if not quiet_log:
        log("» " + text)
    if not (SPEAK_REPLIES or force):
        return
    with _tts_lock:
        try:
            if VOICE == "jarvis" and _jarvis_say(text):
                return
            _windows_say(text)
        except Exception:
            pass


CHIME_VOLUME = float(os.getenv("CHIME_VOLUME", "0.12"))


def _make_chime(rate=44100):
    """A soft 'bubble' pop: a quick upward pitch glide with a fast fade."""
    t = np.arange(int(rate * 0.16)) / rate
    freq = 500 + 700 * (1 - np.exp(-t * 30))
    wave = np.sin(2 * np.pi * np.cumsum(freq) / rate)
    out = wave * np.minimum(1, t / 0.004) * np.exp(-t * 28)
    out /= np.abs(out).max()
    return (out * CHIME_VOLUME).astype(np.float32), rate


_CHIME = None


def chime():
    global _CHIME
    if not CHIME or CHIME_VOLUME <= 0:
        return
    try:
        if _CHIME is None:
            _CHIME = _make_chime()
        sd.play(*_CHIME)          # non-blocking
    except Exception:
        pass


# ---------------------------------------------------------------- spotify
class SpotifyControl:
    def __init__(self):
        import spotipy
        from spotipy.oauth2 import SpotifyOAuth, SpotifyPKCE
        self.spotipy = spotipy
        common = dict(
            client_id=os.getenv("SPOTIPY_CLIENT_ID"),
            scope=SCOPES,
            redirect_uri=os.getenv("SPOTIPY_REDIRECT_URI", "http://127.0.0.1:8888/callback"),
            cache_path=os.path.join(DATA_DIR, ".spotify_cache"),
            open_browser=True,
        )
        secret = os.getenv("SPOTIPY_CLIENT_SECRET", "").strip()
        if secret and not secret.startswith("paste_"):
            auth = SpotifyOAuth(client_secret=secret, **common)
        else:
            auth = SpotifyPKCE(**common)          # sign-in only, no secret needed
        self.sp = spotipy.Spotify(auth_manager=auth)
        self._device = None
        self._device_time = 0
        self._playlists = None
        self._playlists_time = 0
        me = self.sp.current_user()
        self.user_id = me["id"]
        log(f"Signed in to Spotify as {me.get('display_name') or me['id']}")

    # --- devices
    def device_id(self, force=False):
        if not force and self._device and time.time() - self._device_time < 60:
            return self._device
        devices = self.sp.devices().get("devices", [])
        if not devices:
            self._device = None
            return None
        pick = next((d for d in devices if d["is_active"]), None)
        if SPOTIFY_DEVICE_NAME:
            pick = next((d for d in devices if SPOTIFY_DEVICE_NAME in d["name"].lower()), pick)
        if not pick:
            pick = next((d for d in devices if d["type"] == "Computer"), devices[0])
        self._device, self._device_time = pick["id"], time.time()
        return self._device

    def call(self, fn, *args, **kwargs):
        """Run a playback call, retrying once on 'no active device'."""
        try:
            return fn(*args, device_id=self.device_id(), **kwargs)
        except self.spotipy.SpotifyException as e:
            if e.http_status == 404:
                dev = self.device_id(force=True)
                if not dev:
                    speak("I can't find Spotify. Open the Spotify app first.")
                    return None
                return fn(*args, device_id=dev, **kwargs)
            raise

    def playback(self):
        try:
            return self.sp.current_playback()
        except Exception:
            return None

    # --- volume
    def volume(self):
        pb = self.playback()
        if pb and pb.get("device"):
            return pb["device"].get("volume_percent")
        return None

    def set_volume(self, v):
        v = max(0, min(100, int(v)))
        self.call(self.sp.volume, v)
        return v

    # --- lookup
    def my_playlists(self):
        if self._playlists is not None and time.time() - self._playlists_time < 600:
            return self._playlists
        items, results = [], self.sp.current_user_playlists(limit=50)
        while results:
            items += [p for p in results["items"] if p]
            results = self.sp.next(results) if results.get("next") else None
        self._playlists, self._playlists_time = items, time.time()
        return items

    def find_my_playlist(self, name, cutoff=0.6):
        playlists = self.my_playlists()
        names = [p["name"].lower() for p in playlists]
        name = name.lower()
        for p, n in zip(playlists, names):          # substring match first
            if name and (name == n or name in n):
                return p
        best = difflib.get_close_matches(name, names, n=1, cutoff=cutoff)
        return playlists[names.index(best[0])] if best else None

    def search_one(self, q, kind):
        res = self.sp.search(q=q, type=kind, limit=1)
        items = res[kind + "s"]["items"]
        return items[0] if items else None


# ---------------------------------------------------------------- commands
NUMBER_WORDS = {
    "zero": 0, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
    "one hundred": 100, "max": 100, "full": 100, "half": 50,
}


def clean(text):
    text = text.lower().strip()
    text = re.sub(r"[^\w\s%']", " ", text)
    text = re.sub(r"^(hey |ok |okay )?(claude|clyde|claud|jarvis)\b", "", text).strip()  # in case it leaks in
    text = re.sub(r"^(please|can you|could you|uh|um)\s+", "", text.strip())
    text = re.sub(r"\blike songs\b", "liked songs", text)      # "play like songs" -> Liked Songs
    return re.sub(r"\s+", " ", text).strip()



# ---------------------------------------------------------------- synonyms
# Commands are matched after dropping filler words ("the", "song", "please"...),
# so "skip this song please" and "skip" are the same thing.
FILLER = {
    "please", "the", "this", "that", "song", "songs", "track", "tracks", "tune", "music",
    "it", "for", "me", "now", "right", "just", "a", "bit", "little", "can", "you", "could",
    "would", "go", "ahead", "and", "yo", "hey", "okay", "ok", "uh", "um", "like", "one",
    "real", "quick", "thanks", "thank", "spotify", "some", "my", "already",
}

SYNONYMS = {
    "pause": [
        "pause", "stop", "hold", "hold on", "hold up", "wait", "freeze", "halt", "quiet",
        "shut up", "be quiet", "silence", "pause playing", "stop playing", "stop playback",
        "pause playback", "kill", "cut", "cut off", "turn off", "shut off", "enough",
        "stop there", "pause there", "hang on", "give me a sec", "give me a second",
        "chill", "break", "take a break",
    ],
    "play": [
        "play", "resume", "unpause", "continue", "keep going", "start", "carry on",
        "continue playing", "keep playing", "resume playing", "start playing", "start again",
        "start back up", "play again", "back on", "turn back on", "turn on", "put back on",
        "bring back", "let's go", "lets go", "go on", "on", "unfreeze", "proceed",
        "keep rolling", "roll", "hit play", "press play", "resume playback", "start playback",
        "continue playback", "un pause", "play on", "music on",
    ],
    "next": [
        "skip", "next", "skip to next", "go to next", "play next", "next up", "skip ahead",
        "skip over", "pass", "nah", "nope", "change", "change up", "switch", "switch up",
        "different", "something else", "another", "new", "move on", "forward", "skip forward",
        "i don't like", "don't like", "hate", "boring", "not feeling", "not vibing", "get rid of",
        "bring next", "next please", "skip skip", "skip next",
    ],
    "previous": [
        "previous", "back", "go back", "last", "play last", "go to last", "previous one",
        "back one", "rewind", "before", "one before", "play previous", "skip back",
        "go back one", "bring back last", "last one", "earlier", "play before",
    ],
    "restart": [
        "restart", "start over", "from top", "from beginning", "replay", "play again from start",
        "run back", "run it back", "again", "one more time", "redo", "take from top",
        "back to beginning", "back to start", "from start",
    ],
    "vol_up": [
        "louder", "volume up", "turn up", "up", "raise volume", "increase volume", "volume higher",
        "higher", "crank", "crank up", "pump up", "pump", "boost", "boost volume", "bump up",
        "bump", "more volume", "more", "make louder", "can't hear", "cant hear", "i can't hear",
        "too quiet", "too soft", "too low", "blast", "blast up", "raise", "loud", "turn volume up",
        "up volume", "volume", "bring up",
    ],
    "vol_up_big": [
        "way louder", "much louder", "lot louder", "a lot louder", "crank all way", "max out",
        "blast all way", "turn way up", "really loud", "super loud",
    ],
    "vol_down": [
        "quieter", "softer", "volume down", "turn down", "down", "lower", "lower volume",
        "decrease volume", "reduce volume", "less volume", "less", "make quieter", "make softer",
        "too loud", "bring down", "tone down", "calm down", "drop volume", "drop", "lower down",
        "turn volume down", "down volume", "not so loud", "keep down",
    ],
    "vol_down_big": [
        "way quieter", "much quieter", "lot quieter", "way softer", "much softer", "way down",
        "turn way down", "really quiet", "barely",
    ],
    "mute": ["mute", "muted", "mute volume", "volume zero", "no sound", "zero volume"],
    "unmute": ["unmute", "un mute", "sound back", "sound on", "volume back"],
}

def normalize(text):
    words = [w for w in text.replace("'s ", " ").split() if w not in FILLER]
    return " ".join(words)

# Fallback for short mixed phrases like "nah next" or "stop it right there":
# one clear keyword is enough.
KEYWORDS = [
    ("vol_up_big", {"way louder", "much louder"}), ("vol_down_big", {"way quieter", "much quieter"}),
    ("vol_up", {"louder", "volume up", "turn up"}), ("vol_down", {"quieter", "softer", "volume down", "turn down"}),
    ("unmute", {"unmute"}), ("mute", {"mute"}),
    ("next", {"skip", "next"}), ("previous", {"previous", "rewind", "go back"}),
    ("pause", {"pause", "stop"}), ("play", {"resume", "unpause", "continue", "keep playing"}),
]

# "play it from the beginning", "start from the top", "play this again": the song that's on, not a search.
# Bare "play again" stays "keep playing".
_THIS = r"(?:it|this|that|(?:the|this|that) (?:song|track|tune|one))"
RESTART = re.compile(
    rf"(?:(?:play|start|restart|begin|take|run|bring|put|go) )?(?:{_THIS} )?(?:(?:back|over|again) )?"
    rf"(?:from|to) (?:the )?(?:very )?(?:top|beginning|start)(?: of (?:the |this |that )(?:song|track|tune))?(?: again)?(?: please)?"
    rf"|(?:play|start|run) {_THIS} (?:again|over|over again|back again|one more time|once more|from scratch)(?: please)?")


def match_action(text):
    if RESTART.fullmatch(text):
        return "restart"
    n = normalize(text)
    for action, phrases in SYNONYMS.items():
        if n and n in {normalize(p) for p in phrases}:
            return action
    words = text.split()
    if len(words) <= 6 and not text.startswith(("play ", "put on ", "queue ")):
        padded = f" {text} "
        for action, keys in KEYWORDS:
            if any(f" {k} " in padded for k in keys):
                return action
    return None


_ONES = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
         "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
         "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}
_NUM = (r"(\d{1,3}|(?:" + "|".join(_TENS) + r")(?:[ -](?:" + "|".join(k for k in _ONES if _ONES[k] < 10) +
        r"))?|" + "|".join(sorted(_ONES, key=len, reverse=True)) + r"|a hundred|one hundred|hundred|half|max|full)")


def _to_int(t):
    t = t.strip()
    if t.isdigit():
        return int(t)
    if t in ("half",):
        return 50
    if t in ("max", "full", "hundred", "a hundred", "one hundred"):
        return 100
    parts = re.split(r"[ -]", t)
    total = 0
    for w in parts:
        total += _TENS.get(w, 0) + _ONES.get(w, 0)
    return total


def parse_volume_command(c):
    """'volume 40', 'set volume to 40 percent', '40% volume', 'half volume'      -> ('set', 40)
       'turn it up 10 percent', 'volume up by 20', 'raise the volume 15%'          -> ('up', n)
       'turn it down 10%', 'lower the volume by twenty percent', 'quieter by 5'    -> ('down', n)"""
    if c.startswith(("play ", "queue ", "put on ", "throw on ")):
        return None                    # song names like "turn down for what" or "50 cent"
    pct = r"(?: ?%| percent| per cent)?"
    up = r"(?:up|louder|raise|increase|boost|bump|crank|higher)"
    down = r"(?:down|quieter|softer|lower|decrease|reduce|drop|lower)"
    m = re.search(up + r"\b.*?\b(?:by )?" + _NUM + pct + r"\b", c)
    if m and not re.search(r"\bto " + _NUM, c):
        return ("up", _to_int(m.group(1)))
    m = re.search(down + r"\b.*?\b(?:by )?" + _NUM + pct + r"\b", c)
    if m and not re.search(r"\bto " + _NUM, c):
        return ("down", _to_int(m.group(1)))
    m = (re.search(r"volume (?:to |at |is )?" + _NUM + pct, c)
         or re.search(r"\b(?:set|put|turn|change|make)\b.*?\bto " + _NUM + pct, c)
         or re.search(_NUM + r"(?: ?%| percent| per cent) ?(?:volume)?$", c)
         or re.search(_NUM + r" volume$", c))
    if m:
        return ("set", _to_int(m.group(1)))
    return None


# ---------------------------------------------------------------- custom commands
CUSTOM_PATH = os.path.join(DATA_DIR, "custom_commands.json")
CUSTOM_TYPES = ("play", "command", "website", "app", "say", "claude")


def load_custom():
    """[{"phrase": "gym time", "type": "play", "value": "my gym playlist on shuffle"}, ...]"""
    import json
    try:
        with open(CUSTOM_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return [d for d in data if isinstance(d, dict) and d.get("phrase") and d.get("type") in CUSTOM_TYPES]
    except Exception:
        return []


def _match_custom(c):
    """Returns (item, rest): rest is whatever was said after the phrase."""
    best, best_score, best_rest = None, 0.0, ""
    closing = re.compile(r"(?:force )?(?:close|quit|exit|kill|shut down|stop)\b")
    for item in load_custom():
        p = clean(item["phrase"])
        if not p or bool(closing.match(p)) != bool(closing.match(c)):    # "close rocket league" isn't "open rocket league"
            continue
        if c == p:
            return item, ""
        score = difflib.SequenceMatcher(None, c, p).ratio()
        rest = ""
        if c.startswith(p + " "):
            score, rest = max(score, 0.9), c[len(p):].strip()
        elif c.endswith(" " + p):
            score = max(score, 0.9)
        if score > best_score:
            best, best_score, best_rest = item, score, rest
    return (best, best_rest) if best_score >= 0.85 else (None, "")


# ---- Windows helpers for the "claude" action (open the Claude app, new chat, type)
def _win_keys(*combo):
    import ctypes
    VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "enter": 0x0D, "n": 0x4E, "o": 0x4F}
    codes = [VK[k] for k in combo]
    u = ctypes.windll.user32
    for c in codes:
        u.keybd_event(c, 0, 0, 0)
    for c in reversed(codes):
        u.keybd_event(c, 0, 2, 0)


def _win_type(text):
    """Type text into the focused window (works with any characters)."""
    import ctypes
    from ctypes import wintypes
    PUL = ctypes.POINTER(ctypes.c_ulong)

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", PUL)]

    class INPUT(ctypes.Structure):
        class _I(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("i",)
        _fields_ = [("type", wintypes.DWORD), ("i", _I)]

    for ch in text:
        for flags in (0x0004, 0x0004 | 0x0002):            # KEYEVENTF_UNICODE, + KEYUP
            inp = INPUT(type=1)
            inp.ki = KEYBDINPUT(0, ord(ch), flags, 0, None)
            ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
        time.sleep(0.004)


def _focus_window(title_part, timeout=12):
    """Bring the first visible window whose title contains title_part to the front."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if u.IsWindowVisible(hwnd):
            n = u.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hwnd, buf, n + 1)
                if title_part.lower() in buf.value.lower() and "spotify voice" not in buf.value.lower():
                    found.append(hwnd)
        return True

    end = time.time() + timeout
    while time.time() < end:
        found.clear()
        u.EnumWindows(cb, 0)
        if found:
            h = found[0]
            u.ShowWindow(h, 9)                              # restore if minimized
            u.keybd_event(0x12, 0, 0, 0)                     # Alt tap lets us take focus
            u.SetForegroundWindow(h)
            u.keybd_event(0x12, 0, 2, 0)
            return True
        time.sleep(0.4)
    return False


def _open_claude_app():
    import glob
    roots = [os.path.join(os.getenv("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
             os.path.join(os.getenv("PROGRAMDATA", ""), r"Microsoft\Windows\Start Menu\Programs")]
    for r in roots:
        for lnk in glob.glob(os.path.join(r, "**", "Claude*.lnk"), recursive=True):
            os.startfile(lnk)
            return True
    for exe in (os.path.join(os.getenv("LOCALAPPDATA", ""), r"AnthropicClaude\claude.exe"),
                os.path.join(os.getenv("LOCALAPPDATA", ""), r"Programs\Claude\Claude.exe")):
        if os.path.isfile(exe):
            os.startfile(exe)
            return True
    os.startfile("claude://")                               # fall back to the app's link handler
    return True


def _find_window(title_part):
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if u.IsWindowVisible(hwnd):
            n = u.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hwnd, buf, n + 1)
                if title_part.lower() in buf.value.lower() and "spotify voice" not in buf.value.lower():
                    found.append(hwnd)
        return True
    u.EnumWindows(cb, 0)
    return found[0] if found else None


class _UIA:
    """Reads and clicks things inside another app's window (Windows UI Automation)."""

    def __init__(self):
        import comtypes
        import comtypes.client
        try:
            comtypes.CoInitialize()
        except Exception:
            pass
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        self.U = U
        self.uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)

    def items(self, hwnd):
        U = self.U
        root = self.uia.ElementFromHandle(hwnd)
        arr = root.FindAll(U.TreeScope_Descendants, self.uia.CreateTrueCondition())
        out = []
        for i in range(arr.Length):
            try:
                e = arr.GetElement(i)
                out.append((e.CurrentControlType, (e.CurrentName or "").strip(), e))
            except Exception:
                pass
        return out

    def click(self, hwnd, words):
        U = self.U
        for ct, name, e in self.items(hwnd):
            if ct == U.UIA_ButtonControlTypeId and any(w in name.lower() for w in words):
                try:
                    pat = e.GetCurrentPattern(U.UIA_InvokePatternId)
                    pat.QueryInterface(U.IUIAutomationInvokePattern).Invoke()
                    return name
                except Exception:
                    continue
        return None

    def texts(self, hwnd):
        U = self.U
        return [n for ct, n, _ in self.items(hwnd) if ct == U.UIA_TextControlTypeId and n]


_CHROME_STOP = ("claude can make mistakes", "reply to claude", "how can i help", "copy", "retry")


def _answer_after(texts, question):
    q = re.sub(r"\W+", " ", question.lower()).strip()[:40]
    start = None
    for i, t in enumerate(texts):
        if q and q in re.sub(r"\W+", " ", t.lower()):
            start = i
    if start is None:
        return ""
    parts = []
    for t in texts[start + 1:]:
        low = t.lower()
        if any(low.startswith(w) for w in _CHROME_STOP):
            break
        parts.append(t)
    text = " ".join(parts)
    text = re.sub(r"\s+([.,!?;:])", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _read_claude_answer(question, timeout=90):
    """Wait for Claude's reply in the app window, then say it in the Jarvis voice."""
    try:
        ui = _UIA()
    except Exception as e:
        log(f"Can't read the Claude window ({e.__class__.__name__})")
        return
    end = time.time() + timeout
    last, same = "", 0
    time.sleep(3)
    while time.time() < end and not STOP.is_set():
        hwnd = _find_window("Claude")
        if not hwnd:
            break
        try:
            ans = _answer_after(ui.texts(hwnd), question)
        except Exception:
            ans = ""
        if ans and ans == last:
            same += 1
            if same >= 3:                                   # stopped changing: Claude is done
                break
        else:
            same = 0
        last = ans
        time.sleep(1.2)
    if not last:
        log("Couldn't read Claude's answer from the app")
        return
    if len(last) > 900:
        cut = last[:900]
        last = cut[:cut.rfind(". ") + 1] or cut
    log(f"Claude: {last}")
    speak(last, quiet_log=True, force=True)


def claude_new_chat(message="", question=False):
    """Open the Claude desktop app, start a new chat, and optionally send a message.
    question=True: use a temporary chat and read the answer aloud (if those are switched on)."""
    _open_claude_app()
    if not _focus_window("Claude"):
        log("Couldn't find the Claude window")
        return
    time.sleep(0.8)
    _win_keys("ctrl", "n")                                  # New chat in Claude for Windows
    if message:
        time.sleep(1.2)
        if question and os.getenv("CLAUDE_TEMP_CHAT", "false").lower() == "true":
            try:
                hwnd = _find_window("Claude")
                hit = _UIA().click(hwnd, ("incognito", "temporary")) if hwnd else None
                log("Temporary chat" if hit else "Couldn't find the temporary chat button")
                time.sleep(0.6)
                _focus_window("Claude", timeout=2)
            except Exception as e:
                log(f"Couldn't switch to a temporary chat ({e.__class__.__name__})")
        _win_type(message[0].upper() + message[1:])
        time.sleep(0.2)
        _win_keys("enter")
        if question and os.getenv("CLAUDE_READ_ALOUD", "false").lower() == "true":
            threading.Thread(target=_read_claude_answer, args=(message,), daemon=True).start()


def run_custom(c, spot, ducked_from):
    """Run a user-made command. Returns None if nothing matched, else like handle()."""
    item, rest = _match_custom(c)
    if not item:
        return None
    kind, value = item["type"], (item.get("value") or "").strip()
    value = value.replace("{rest}", rest).strip()
    log(f"Custom command: {item['phrase']}")
    if kind == "claude" and value:
        count("claude")                    # what you ask Claude isn't written down, only that you did
    else:
        count("say", text=c)
    if kind in ("app", "website", "claude"):
        name = "Claude" if kind == "claude" else re.sub(r"^(open|launch|start|run) (up )?", "", item["phrase"].lower()).title()
        count("app", name=name)
    set_vol = False
    try:
        if kind == "play":
            set_vol = handle("play " + value, spot, ducked_from, depth=1)
        elif kind == "command":
            for part in re.split(r"\s*(?:;|\bthen\b|\band then\b)\s*", value):
                if part.strip():
                    set_vol = handle(part, spot, ducked_from, depth=1) or set_vol
                    time.sleep(0.3)
        elif kind == "website":
            import webbrowser
            if re.match(r"^[a-z][a-z0-9+.-]*://", value, re.I):
                if value.lower().startswith(("http://", "https://")):
                    webbrowser.open(value)
                else:                                        # game and app links: steam://, com.epicgames.launcher://
                    os.startfile(value)
            else:
                webbrowser.open("https://" + value)
        elif kind == "app":
            os.startfile(os.path.expandvars(value))
        elif kind == "say":
            speak(value, force=True)
        elif kind == "claude":
            speak("Opening Claude." if not value else "Asking Claude.")
            # "ask claude ..." (uses what you said after the phrase) counts as a question;
            # "new claude chat" opens a normal, saved chat
            claude_new_chat(value, question="{rest}" in item.get("value", ""))
    except Exception as e:
        log(f"Custom command failed: {e}")
    return set_vol


import extras
import pcsound

BY_VOICE = False                 # is the command being run one that was spoken?
SPOT = None                      # the signed-in Spotify, for the Wrapped window


def count(kind, **info):
    if BY_VOICE:
        extras.note(kind, **info)


# ------------------------------------------------- turn the music down while people talk in Discord
VOICE_APPS = {"discord.exe", "discordptb.exe", "discordcanary.exe"}
MUSIC_APPS = {"spotify.exe"}


class _WinAudio:
    """Per-app sound levels from Windows' volume mixer, across every output device
    (Discord and Spotify are often sent to different ones)."""

    def __init__(self):
        import comtypes
        comtypes.CoInitialize()
        self.voice, self.music = [], []
        # Discord's own meter in Windows also picks up the game and everything else while you're in a call,
        # so its sound is listened to directly. The meter is only for older Windows.
        self.tap = pcsound.Tap(lambda: pcsound.top_process(VOICE_APPS), pcsound.ONLY).start()

    def close(self):
        self.tap.quit.set()

    def refresh(self):
        import comtypes
        import psutil
        from pycaw.pycaw import AudioUtilities, IAudioSessionManager2, IAudioSessionControl2
        from pycaw.api.audioclient import ISimpleAudioVolume
        from pycaw.api.endpointvolume import IAudioMeterInformation
        voice, music = [], []
        devices = AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(0, 1)     # outputs, active
        for i in range(devices.GetCount()):
            try:
                mgr = devices.Item(i).Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None)
                sessions = mgr.QueryInterface(IAudioSessionManager2).GetSessionEnumerator()
                for j in range(sessions.GetCount()):
                    try:
                        ctl = sessions.GetSession(j).QueryInterface(IAudioSessionControl2)
                        pid = ctl.GetProcessId()
                        name = psutil.Process(pid).name().lower() if pid else ""
                        if name in VOICE_APPS:
                            voice.append(ctl.QueryInterface(IAudioMeterInformation))
                        elif name in MUSIC_APPS:
                            music.append(ctl.QueryInterface(ISimpleAudioVolume))
                    except Exception:
                        continue
            except Exception:
                continue
        self.voice, self.music = voice, music

    def voice_level(self):
        if self.tap.working:
            return self.tap.level()
        return max((self._try(m.GetPeakValue, 0.0) for m in self.voice), default=0.0)

    def get_music(self):
        return next((v for v in (self._try(m.GetMasterVolume, None) for m in self.music) if v is not None), None)

    def set_music(self, v):
        for m in self.music:
            self._try(lambda: m.SetMasterVolume(max(0.0, min(1.0, v)), None), None)

    @staticmethod
    def _try(fn, default):
        try:
            return fn()
        except Exception:
            return default


class TalkDucker:
    """Lowers Spotify (and only Spotify) while someone is talking in Discord."""
    TICK = 0.05
    LOUD = 0.015            # quieter than this is just an open mic's hiss
    START = 0.15            # this much talking before it reacts, so blips and pings don't count
    HOLD = 1.2              # stay down through the short gaps between words

    def __init__(self, level=30, audio=None, clock=time.monotonic):
        self.level = max(0.0, min(1.0, level / 100))
        self.audio, self.clock = audio, clock
        self.base = None                  # Spotify's own volume while it's turned down, else None
        self.last_set = None
        self.loud_for, self.last_loud = 0.0, -99.0
        self.ignore_until_quiet = False
        self._paused_until = -99.0        # see paused
        self.beat = time.monotonic() + 30 # last sign of life, for the watchdog (starting up can be slow)
        self.restore_now = False          # ask the thread to put the volume straight back
        self.quit = threading.Event()
        self.note = os.path.join(DATA_DIR, "music_volume.txt")

    # True while a voice command is running, so the volume is left alone. It runs out by itself: a command
    # that never finishes must not leave the music stuck.
    PAUSE_LIMIT = 20

    @property
    def paused(self):
        return self.clock() < self._paused_until

    @paused.setter
    def paused(self, on):
        self._paused_until = self.clock() + self.PAUSE_LIMIT if on else -99.0

    # Windows remembers each app's volume, so if this app is closed mid-sentence Spotify would stay
    # quiet. The real volume is written down while it's lowered, and put back on the next start.
    def _remember(self, v):
        try:
            if v is None:
                os.path.exists(self.note) and os.remove(self.note)
            else:
                with open(self.note, "w") as f:
                    f.write(f"{v:.4f}")
        except Exception:
            pass

    def recover(self):
        try:
            with open(self.note) as f:
                v = float(f.read())
        except Exception:
            return
        if self.audio.get_music() is not None:
            self.audio.set_music(v)
            self._remember(None)

    def _set(self, v):
        self.audio.set_music(v)
        self.last_set = v

    def step(self):
        now, cur = self.clock(), self.audio.get_music()
        if cur is None:                                       # Spotify isn't open
            self.base = None
            return
        if self.audio.voice_level() > self.LOUD:
            self.loud_for += self.TICK
            self.last_loud = now
        elif now - self.last_loud > 0.25:
            self.loud_for = 0.0
        talking = (now - self.last_loud < self.HOLD) and (self.base is not None or self.loud_for >= self.START)
        if now - self.last_loud >= self.HOLD:
            self.ignore_until_quiet = False
        if self.paused:
            return
        if self.base is not None and self.last_set is not None and abs(cur - self.last_set) > 0.05:
            # you (or a voice command) changed the volume meanwhile: that wins
            self.base = self.last_set = None
            self._remember(None)
            self.ignore_until_quiet = True
            return
        if talking and not self.ignore_until_quiet:
            if self.base is None:
                if cur < 0.02:
                    return                                    # muted anyway
                self.base = cur
                self._remember(cur)
            low = self.base * self.level
            if cur > low + 0.005:
                self._set(max(low, cur - self.base * 0.2))     # down in about a fifth of a second
        elif self.base is not None:
            if cur < self.base - 0.005:
                self._set(min(self.base, cur + self.base * 0.05))   # and gently back up
            else:
                self.base = self.last_set = None
                self._remember(None)

    def restore(self):
        """Back to normal right away."""
        self.restore_now = False
        if self.base is not None and self.audio:
            self.audio.set_music(self.base)
            self.base = self.last_set = None
            self._remember(None)

    def run(self):
        self.thread_id = threading.get_ident()
        try:
            self.audio = self.audio or _WinAudio()
            self.audio.refresh()
        except Exception as e:
            log(f"Lowering music while people talk isn't available ({e.__class__.__name__}: {e})")
            self.beat = None
            return
        self.recover()
        refreshed, told = time.monotonic(), False
        while not self.quit.wait(self.TICK):
            self.beat = time.monotonic()
            try:
                if time.monotonic() - refreshed > 3:           # apps open and close, calls start and end
                    self.audio.refresh()
                    refreshed = time.monotonic()
                    if self.base is None:
                        self.recover()
                if self.restore_now:
                    self.restore()
                self.step()
            except Exception as e:
                if not told:
                    log(f"Lowering music hit a problem, trying again ({e.__class__.__name__}: {e})")
                    told = True
                self.quit.wait(1)
        self.beat = None                                      # ended on purpose
        self.restore()
        if hasattr(self.audio, "close"):
            self.audio.close()


DUCKER = None


class VoiceDip:
    """Turns Discord down for the few seconds you're giving a command, so friends' words coming out of
    speakers or an open-back headset don't end up in it."""
    LEVEL = 0.1

    def __init__(self, sessions=None):
        self.sessions = sessions or self._sessions
        self.held, self.note = [], os.path.join(DATA_DIR, "discord_volume.txt")
        self.lock = threading.Lock()

    @staticmethod
    def _sessions():
        import comtypes
        import psutil
        from pycaw.pycaw import AudioUtilities, IAudioSessionManager2, IAudioSessionControl2
        from pycaw.api.audioclient import ISimpleAudioVolume
        comtypes.CoInitialize()
        out, devices = [], AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(0, 1)
        for i in range(devices.GetCount()):
            try:
                ss = devices.Item(i).Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None
                                              ).QueryInterface(IAudioSessionManager2).GetSessionEnumerator()
                for j in range(ss.GetCount()):
                    try:
                        c = ss.GetSession(j).QueryInterface(IAudioSessionControl2)
                        if c.GetProcessId() and psutil.Process(c.GetProcessId()).name().lower() in VOICE_APPS:
                            out.append(c.QueryInterface(ISimpleAudioVolume))
                    except Exception:
                        continue
            except Exception:
                continue
        return out

    def down(self):
        with self.lock:
            if self.held:
                return
            try:
                held = [(v, v.GetMasterVolume()) for v in self.sessions()]
                held = [(v, was) for v, was in held if was > self.LEVEL]
                if not held:
                    return
                with open(self.note, "w") as f:             # so a crash right now can't leave Discord quiet
                    f.write(f"{max(was for _, was in held):.4f}")
                self.held = held
                for v, was in held:
                    v.SetMasterVolume(was * self.LEVEL, None)
            except Exception:
                pass

    def up(self):
        with self.lock:
            for v, was in self.held:
                try:
                    v.SetMasterVolume(was, None)
                except Exception:
                    pass
            if self.held:
                self.held = []
                self._forget()

    def _forget(self):
        try:
            os.remove(self.note)
        except OSError:
            pass

    def recover(self):
        """Discord was left turned down by a crash: put it back. Kept until Discord is there to fix."""
        try:
            with open(self.note) as f:
                was = float(f.read())
            vols = self.sessions()
            for v in vols:
                if v.GetMasterVolume() <= was * self.LEVEL + 0.02:
                    v.SetMasterVolume(min(1.0, was), None)
            if vols:
                self._forget()
        except Exception:
            pass


def _note_stuck(d):
    """Write down where it got stuck, so the cause can be found."""
    try:
        import traceback
        frame = sys._current_frames().get(getattr(d, "thread_id", None))
        with open(os.path.join(DATA_DIR, "lowering_stuck.txt"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S\n") + "".join(traceback.format_stack(frame) if frame else ["thread ended\n"]) + "\n")
    except Exception:
        pass


def _watch_ducker(every=2.0, make=None, limit=5):
    """If the part that lowers the music locks up, start a fresh one. The volume to go back to is in
    music_volume.txt, so the new one puts it right."""
    global DUCKER
    stale = replaced = 0
    while replaced < limit:
        time.sleep(every)
        d = DUCKER
        if d is None or d.quit.is_set() or d.beat is None:
            return
        # counted over several looks, so waking the PC from sleep doesn't trip it
        stale = stale + 1 if time.monotonic() - d.beat > every * 3 else 0
        if stale < 3:
            continue
        log("Lowering music got stuck, so it was started again.")
        _note_stuck(d)
        d.base = None                                         # if it ever wakes up, it leaves the volume alone
        d.quit.set()
        if hasattr(d.audio, "close"):
            d.audio.close()
        stale, replaced = 0, replaced + 1
        DUCKER = make() if make else TalkDucker(round(d.level * 100))
        threading.Thread(target=DUCKER.run, daemon=True).start()


def start_ducker():
    """Started with the app, so it works whether or not voice commands are listening."""
    global DUCKER
    if DUCKER is None and sys.platform.startswith("win") and os.getenv("DUCK_FOR_TALK", "true").lower() == "true":
        DUCKER = TalkDucker(int(float(os.getenv("DUCK_TALK_LEVEL", "30"))))
        threading.Thread(target=DUCKER.run, daemon=True).start()
        threading.Thread(target=_watch_ducker, daemon=True).start()


def stop_ducker():
    """Called right before the app closes. Waits for the volume to be put back."""
    if DUCKER:
        DUCKER.quit.set()
        end = time.time() + 1.5
        while DUCKER.base is not None and time.time() < end:
            time.sleep(0.02)


_VOLUME_WORDS = re.compile(r"vol|loud|quiet|soft|turn|crank|mute|percent|%|higher|lower|blast|boost|bump")


def before_command(text):
    """A volume command needs the real volume, not the turned-down one."""
    if DUCKER and DUCKER.base is not None and _VOLUME_WORDS.search(text.lower()):
        DUCKER.paused = True
        end = time.time() + 0.5
        DUCKER.restore_now = True
        while time.time() < end and DUCKER.base is not None:
            time.sleep(0.02)
        time.sleep(0.8)                                       # Spotify takes a moment to report it


_SONG = r"(?:song|track|tune|music|one)"
_WHEN = r"(?: (?:right now|now|currently|at the moment))?"
NOW_PLAYING = re.compile(
    rf"(?:(?:tell me |do you know )?(?:what|whats|who|whos|which)(?: s| is)?(?: the)?(?: name of)?(?: {_SONG})?"
    rf"(?: (?:is|s))?(?: currently)? (?:playing|this(?: {_SONG})?(?: called)?|singing(?: this(?: {_SONG})?)?|"
    rf"sings this(?: {_SONG})?|this by|on)"
    rf"|(?:what|whats|which)(?: {_SONG})? am i listening to"
    rf"|(?:what|whats)(?: s| is)? (?:the )?(?:name of (?:this|the) {_SONG}|{_SONG} name|this {_SONG} called|the {_SONG} called)"
    rf"|name (?:this|that) {_SONG}|now playing|who (?:made|is) this(?: {_SONG})?(?: by)?){_WHEN}")
SAVE_THIS = re.compile(
    rf"(?:i )?(?:save|like|love|favou?rite|heart)(?: (?:this|that|it|the))(?: {_SONG})?"
    r"(?: (?:to|in|into) (?:my |the )?(?:liked(?: songs)?|likes|library|favou?rites|songs))?"
    rf"|(?:save|add|put) (?:this|that|it|the)(?: {_SONG})? (?:to|in|into|on) (?:my |the )?"
    r"(?:liked(?: songs)?|likes|library|favou?rites)|save|save (?:song|track)|like (?:song|track)")


def _spoken_title(name):
    """Drop the clutter nobody says out loud: '- Remastered 2011', '(feat. ...)'."""
    short = re.sub(r"\s+[-\u2013]\s+[^-]*\b(remaster(ed)?|version|mono|stereo|mix|edit)\b.*$", "", name, flags=re.I)
    short = re.sub(r"\s*[(\[](feat|ft|with|featuring|\d{4} remaster|remaster)[^)\]]*[)\]]", "", short, flags=re.I)
    return short.strip() or name


def _join_names(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _current_item(spot):
    """The song or podcast that's loaded right now, or None. Errors are raised, not hidden."""
    pb = spot.sp.current_playback(additional_types="track,episode")
    return (pb or {}).get("item"), pb or {}


on_now_playing = None            # the app sets this to show a little card with the song


def _show_card(item, playing):
    if not on_now_playing:
        return
    try:
        images = (item.get("album") or {}).get("images") or item.get("images") or []
        art = min(images, key=lambda i: abs((i.get("width") or 640) - 300))["url"] if images else ""
        who = ", ".join(a["name"] for a in item.get("artists") or []) or (item.get("show") or {}).get("name") or ""
        on_now_playing(item["name"], who, art, playing)
    except Exception as e:
        log(f"Couldn't show the song card ({e.__class__.__name__})")


def now_playing(spot):
    """Always answered out loud, even with Talk back off: you asked, probably from inside a game."""
    item, pb = _current_item(spot)
    if not item:
        speak("That's an ad." if pb.get("currently_playing_type") == "ad" else "Nothing's playing.", force=True)
        return
    who = [a["name"] for a in item.get("artists") or []] or [(item.get("show") or {}).get("name") or ""]
    log(f"Now playing: {item['name']} \u2014 {', '.join(who)}")
    _show_card(item, bool(pb.get("is_playing")))
    lead = "This is" if pb.get("is_playing") else "Paused on"
    speak(f"{lead} {_spoken_title(item['name'])}" + (f", by {_join_names(who)}." if who[0] else "."),
          quiet_log=True, force=True)


def save_current(spot):
    item, _ = _current_item(spot)
    if not item or not (item.get("uri") or "").startswith("spotify:track:"):
        speak("There's no song playing to save.")
        return
    title = _spoken_title(item["name"])
    try:
        if spot.sp.current_user_saved_tracks_contains([item["uri"]])[0]:
            speak(f"{title} is already in your Liked Songs.")
            return
    except Exception:
        pass                                                 # can't check: saving again does no harm
    spot.sp.current_user_saved_tracks_add([item["uri"]])
    speak(f"Saved {title} to your Liked Songs.")


ADD_TO = re.compile(rf"(?:add|save|put|throw|drop|stick) (?:this|that|it|the)(?: {_SONG})? (?:to|in|into|on|onto) "
                    r"(?:my |the |a )?(.+?)(?: playlist)?")


def add_to_playlist(spot, name):
    """'add this to my gaming playlist'"""
    item, _ = _current_item(spot)
    if not item or not (item.get("uri") or "").startswith("spotify:track:"):
        speak("There's no song playing to add.")
        return
    mine = [p for p in spot.my_playlists()
            if (p.get("owner") or {}).get("id") == spot.user_id or p.get("collaborative")]
    names = [p["name"].lower() for p in mine]
    name = name.lower().strip()
    pl = next((p for p, n in zip(mine, names) if n == name), None)
    if not pl:                                      # closest name; a wrong guess would mess up a playlist
        part = [p for p, n in zip(mine, names) if re.search(rf"\b{re.escape(name)}\b", n)]
        close = difflib.get_close_matches(name, names, n=1, cutoff=0.75)
        pl = min(part, key=lambda p: len(p["name"])) if part else (mine[names.index(close[0])] if close else None)
    if not pl:
        log(f"No playlist of yours is called \"{name}\"")
        speak(f"I couldn't find a playlist of yours called {name}.")
        return
    title = _spoken_title(item["name"])
    try:
        page, seen = spot.sp._get(f"playlists/{pl['id']}/items", limit=50), 0
        while page and seen < 500:
            for row in page.get("items") or []:
                if ((row.get("item") or row.get("track") or {}).get("uri")) == item["uri"]:
                    speak(f"{title} is already in {pl['name']}.")
                    return
            seen += 50
            page = spot.sp.next(page) if page.get("next") else None
    except Exception:
        pass                                        # couldn't check for a double: add it anyway
    spot.sp._post(f"playlists/{pl['id']}/items", payload={"uris": [item["uri"]]})
    speak(f"Added {title} to {pl['name']}.")


def _understood(c):
    """Would handle() do something with this, rather than say it's not sure?"""
    return bool(NOW_PLAYING.fullmatch(c.replace("'", " ")) or SAVE_THIS.fullmatch(c) or ADD_TO.fullmatch(c)
                or parse_volume_command(c) or match_action(c)
                or re.search(r"\bshuffl|\bloop|\brepeat|\bplaylist\b|\bmix (it|this|them)|\bqueue\b|random order", c)
                or re.match(r"(?:play|put on|throw on|start) .+", c))


def handle(cmd, spot, ducked_from, depth=0):
    """Run one command. Returns True if it set the volume itself."""
    sp = spot.sp
    c = clean(cmd)
    if not c:
        speak("Didn't catch that.")
        return False
    if depth == 0 and claude_enabled():
        fixed = fix_claude(c)
        if fixed != c:
            count("miss", text=c, meant=fixed)
        c = fixed
        cmd = c                                             # a question goes to Claude with the name fixed too
        if _NEW_CHAT.fullmatch(c):                           # a normal, saved chat (not a question)
            log(f"Heard: \"{c}\"")
            count("app", name="Claude")
            count("claude")
            speak("Opening Claude.")
            claude_new_chat()
            return False
    log(f"Heard: \"{c}\"")
    if depth == 0:
        res = run_custom(c, spot, ducked_from)
        if res is not None:
            return res
    if extras.handle(c, spot, sys.modules[__name__]):
        if depth == 0:
            count("say", text=c)
        return False

    known = len(c.split()) <= 1 or not extras.QUESTION.match(c)
    if depth == 0 and _understood(c):
        count("say", text=c)
    elif depth == 0 and known:
        count("miss", text=c)

    # --- what's playing / save this (checked early so other words in the phrase can't grab them)
    if NOW_PLAYING.fullmatch(c.replace("'", " ")):
        now_playing(spot)
        return False
    if SAVE_THIS.fullmatch(c):
        save_current(spot)
        return False

    m = ADD_TO.fullmatch(c)
    if m and m.group(1) not in ("queue", "line") and not m.group(1).startswith("repeat"):
        add_to_playlist(spot, m.group(1))
        return False

    # --- volume by numbers / percent
    vol = parse_volume_command(c)
    if vol:
        mode, n = vol
        if mode == "set":
            v = spot.set_volume(n)
        else:
            base = ducked_from if ducked_from is not None else (spot.volume() or 50)
            v = spot.set_volume(base + (n if mode == "up" else -n))
        log(f"Volume {v}%")
        speak(f"Volume {v}.")
        return True
    # --- shuffle
    # "play my gym playlist on shuffle" -> shuffle on, then play
    m = re.match(r"(play|put on|throw on) (.+?) (?:on shuffle|shuffled|in shuffle|and shuffle(?: it)?)$", c)
    if m:
        spot.call(sp.shuffle, True)
        log("Shuffle on")
        c = f"{m.group(1)} {m.group(2)}"
    elif re.search(r"\b(stop|turn off|no|cancel|disable|un) ?shuffl(e|ing)\b|\bshuffle off\b|"
                   r"\bin order\b|\bdon't shuffle\b|\bnot shuffled\b", c):
        spot.call(sp.shuffle, False)
        log("Shuffle off")
        return False
    elif re.search(r"\bshuffl(e|ing)\b|\bmix (it|this|them|everything|the (songs|album|playlist)) up\b|"
                   r"\brandom order\b|\brandomi[sz]e\b", c):
        spot.call(sp.shuffle, True)
        log("Shuffle on")
        return False

    # --- loop / repeat
    if re.search(r"\b(stop|turn off|no|cancel|disable|un) ?(the )?(loop|looping|repeat|repeating)\b|"
                 r"\b(loop|repeat)(ing)? off\b|\bunloop\b|\bdon't (loop|repeat)\b", c):
        spot.call(sp.repeat, "off")
        log("Repeat off")
        return False
    if re.search(r"\b(loop|repeat)(ing)? (the )?(album|playlist|all|everything|whole thing|queue)\b", c):
        spot.call(sp.repeat, "context")
        log("Repeating the album/playlist")
        return False
    if re.search(r"\bloop\b|\blooping\b|\bon repeat\b|\brepeat (this|it|song|track|one|that)\b|^repeat( on)?$", c):
        spot.call(sp.repeat, "track")
        log("Looping this song")
        return False

    action = match_action(c)
    if action:
        if action.startswith("vol") or action in ("mute", "unmute"):
            base = ducked_from if ducked_from is not None else (spot.volume() or 50)
            if action == "mute":
                spot._unmute_to = base
                spot.set_volume(0)
            elif action == "unmute":
                v = spot.set_volume(getattr(spot, "_unmute_to", None) or 50)
                speak(f"Volume {v}.")
            else:
                step = VOLUME_STEP * (2 if action.endswith("_big") else 1)
                sign = 1 if action.startswith("vol_up") else -1
                speak(f"Volume {spot.set_volume(base + sign * step)}.")
            return True
        if action == "pause":
            spot.call(sp.pause_playback)
            ack("pause")
        elif action == "play":
            spot.call(sp.start_playback)
            ack("play")
        elif action == "next":
            spot.call(sp.next_track)
            ack("next")
        elif action == "previous":
            spot.call(sp.previous_track)
            ack("previous")
        elif action == "restart":
            spot.call(sp.seek_track, 0)
            ack("restart")
        return False

    # --- modes
    m = re.fullmatch(r"(?:turn )?repeat(?: (on|off|this song|this|one))?", c)
    if m:
        st = m.group(1)
        mode = "off" if st == "off" else ("track" if st in ("this song", "this", "one") else "context")
        spot.call(sp.repeat, mode)
        speak("Repeat " + {"off": "off.", "track": "this song.", "context": "on."}[mode])
        return False

    # --- make a playlist from your listening
    m = re.search(r"\b(make|create|build|generate|put together)\b.*\bplaylist\b(?:.*\b(?:called|named) (.+))?", c)
    if m:
        name = (m.group(2) or "").strip().title() or None
        if re.search(r"\b(been|lately|recently|this week|today)\b", c):
            mode = "mix"                      # "based on what I've been listening to"
        elif re.search(r"\b(like this|like this song|like this artist|similar|"
                       r"(i'm|i am|im) listening to|playing (now|right now)|this song|current)\b", c):
            mode = "like_this"                # "based on what I'm listening to"
        elif re.search(r"\btop\b|\bfavorite|\bfavourite|\bmost played\b", c):
            mode = "top"
        else:
            mode = "mix"
        make_playlist(spot, mode, name)
        return False

    # --- info / library
    # --- queue
    m = re.fullmatch(r"(?:queue|add) (.+?)(?: to (?:the )?queue)?", c)
    if m and (c.startswith("queue") or "queue" in c):
        q = m.group(1)
        q = re.sub(r" by ", " artist:", q, count=1) if " by " in q else q
        track = spot.search_one(q, "track")
        if track:
            spot.call(sp.add_to_queue, track["uri"])
            speak(f"Queued {track['name']}.")
        else:
            speak("Couldn't find that one.")
        return False

    # --- play something specific
    m = re.match(r"(?:play|put on|throw on|start) (.+)", c)
    if not m:
        if os.getenv("CLAUDE_FALLBACK", "false").lower() == "true":
            # anything it can't do goes to Claude as a new chat (only on when CLAUDE_FALLBACK=true)
            log(f"Asking Claude: {cmd}")
            speak("Asking Claude.")
            count("claude")
            claude_new_chat(cmd.strip(), question=True)
            return False
        speak("Not sure what to do with that.")
        return False
    what = m.group(1).strip()

    if re.fullmatch(r"(my |the )?(liked songs|liked|likes|like songs|liked music|favorites|favourites|saved songs|my music)( playlist)?", what):
        try:
            spot.call(sp.start_playback, context_uri=f"spotify:user:{spot.user_id}:collection")
        except Exception:
            # fallback: queue up the most recent 50 liked songs
            saved = sp.current_user_saved_tracks(limit=50)["items"]
            uris = [i["track"]["uri"] for i in saved if i.get("track")]
            if uris:
                spot.call(sp.start_playback, uris=uris)
        log("Playing your Liked Songs")
        speak("Playing your liked songs.")
        return False

    m = re.fullmatch(r"(?:my |the )?(.+?) playlist|(?:the )?playlist (.+)|my (.+)", what)
    if m:
        name = next(g for g in m.groups() if g)
        pl = spot.find_my_playlist(name)
        if not pl and "playlist" in what:
            pl = spot.search_one(name, "playlist")
        if pl:
            spot.call(sp.start_playback, context_uri=pl["uri"])
            speak(f"Playing {pl['name']}.")
            return False

    # an exact-ish match to one of your own playlists wins over a catalog search
    pl = spot.find_my_playlist(what, cutoff=0.85)
    if pl:
        spot.call(sp.start_playback, context_uri=pl["uri"])
        speak(f"Playing {pl['name']}.")
        return False

    item, kind = find_music(sp, what)
    if not item:
        speak("Couldn't find that.")
        return False
    if kind == "track":
        spot.call(sp.start_playback, uris=[item["uri"]])
    else:
        spot.call(sp.start_playback, context_uri=item["uri"])
    who = ", ".join(a["name"] for a in item.get("artists", [])) or (item.get("owner") or {}).get("display_name", "")
    log(f"Playing {kind}: {item['name']}" + (f" by {who}" if who and kind != "artist" else ""))
    speak(f"Playing {item['name']}.")
    return False


def _norm(t):
    t = re.sub(r"\(.*?\)|\[.*?\]| - .*$", "", t.lower())      # drop (feat. ...), [Deluxe], - Remastered
    return re.sub(r"[^a-z0-9 ]", "", t).strip()


def _sim(a, b):
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    r = difflib.SequenceMatcher(None, a, b).ratio()
    return max(r, 0.9 if (a in b or b in a) and min(len(a), len(b)) >= 4 else 0)


def _artist_tracks(sp, artist_name, limit=10):
    try:
        res = sp.search(q=f'artist:"{artist_name}"', type="track", limit=limit)
        return [t for t in res["tracks"]["items"] if t
                and any(_sim(a["name"], artist_name) > 0.85 for a in t["artists"])]
    except Exception:
        return []


def lastfm(method, **params):
    """Call Last.fm's free API. Returns parsed JSON or {}."""
    if not LASTFM_API_KEY:
        return {}
    import requests
    try:
        r = requests.get("https://ws.audioscrobbler.com/2.0/", timeout=8, params=dict(
            method=method, api_key=LASTFM_API_KEY, format="json", autocorrect=1, **params))
        return r.json() if r.ok else {}
    except Exception:
        return {}


def deezer(path, **params):
    """Deezer's public catalog API: free, no key or account needed."""
    import requests
    try:
        r = requests.get("https://api.deezer.com/" + path, params=params, timeout=8)
        data = r.json() if r.ok else {}
        return {} if "error" in data else data
    except Exception:
        return {}


def _deezer_artist_id(name):
    for a in deezer("search/artist", q=name, limit=5).get("data", []):
        if _sim(name, a.get("name", "")) >= 0.85:
            return a["id"]
    return None


def similar_tracks(artist, title, limit=50):
    """[(title, artist), ...] of songs like this one.
    Uses Last.fm if you have a key, otherwise Deezer's artist radio (free)."""
    if LASTFM_API_KEY:
        data = lastfm("track.getsimilar", artist=artist, track=title, limit=limit)
        out = [(t["name"], t["artist"]["name"]) for t in (data.get("similartracks") or {}).get("track", [])
               if isinstance(t, dict) and t.get("artist")]
        if out:
            return out
    aid = _deezer_artist_id(artist)
    if not aid:
        return []
    radio = deezer(f"artist/{aid}/radio", limit=limit).get("data", [])
    out = [(t.get("title_short") or t["title"], t["artist"]["name"]) for t in radio if t.get("artist")]
    # Deezer's radio leans on the seed artist; keep a few of theirs, mostly others
    same = [x for x in out if _sim(x[1], artist) >= 0.85][:4]
    other = [x for x in out if _sim(x[1], artist) < 0.85]
    return other + same


def similar_artists(artist, limit=10):
    if LASTFM_API_KEY:
        data = lastfm("artist.getsimilar", artist=artist, limit=limit)
        out = [a["name"] for a in (data.get("similarartists") or {}).get("artist", []) if isinstance(a, dict)]
        if out:
            return out
    aid = _deezer_artist_id(artist)
    if not aid:
        return []
    return [a["name"] for a in deezer(f"artist/{aid}/related", limit=limit).get("data", [])]


def spotify_find_track(sp, title, artist):
    """Find a specific song on Spotify, tolerant of small naming differences."""
    try:
        res = sp.search(q=f"{title} {artist}", type="track", limit=5)
    except Exception:
        return None
    for t in res["tracks"]["items"]:
        if t and _sim(title, t["name"]) >= 0.7 and any(_sim(artist, a["name"]) >= 0.8 for a in t["artists"]):
            return t
    return None


def add_similar(sp, add, seeds, want, have_fn):
    """Fill up with songs Last.fm says are similar to the seed songs."""
    found = 0
    per_seed = max(10, want // max(1, len(seeds)) * 2)
    candidates = []
    for title, artist in seeds:
        candidates.append(similar_tracks(artist, title, limit=per_seed))
    # interleave so one seed doesn't dominate
    order = [c for group in zip(*[c + [None] * (per_seed - len(c)) for c in candidates]) for c in group if c]
    for title, artist in order:
        if have_fn() >= want:
            break
        t = spotify_find_track(sp, title, artist)
        if t:
            add(t); found += 1
    if have_fn() < want:                      # top up with songs by similar artists
        artists = []
        for _, artist in seeds[:3]:
            artists += similar_artists(artist, 8)
        for a in artists:
            if have_fn() >= want:
                break
            for t in _artist_tracks(sp, a, 5)[:2]:
                add(t); found += 1
    return found


def make_playlist(spot, mode, name=None):
    """Build a playlist from your own listening and start playing it.
    mode: 'mix' (recent + top + more from those artists), 'top' (your top songs),
          'like_this' (more from the artist playing now and your related favorites)."""
    sp = spot.sp
    tracks, seen = [], set()

    def add(t):
        if t and t.get("uri") and t["uri"] not in seen and not t.get("is_local"):
            seen.add(t["uri"]); tracks.append(t)

    def recent():
        try:
            return [i["track"] for i in sp.current_user_recently_played(limit=50)["items"]]
        except Exception:
            return []

    def top(term):
        try:
            return sp.current_user_top_tracks(limit=50, time_range=term)["items"]
        except Exception:
            return []

    if mode == "top":
        for t in top("short_term") + top("medium_term"):
            add(t)
        tracks = tracks[:50]
        default = "My Top Songs"
    elif mode == "like_this":
        pb = spot.playback()
        item = pb and pb.get("item")
        if not item:
            speak("Nothing's playing to base it on.")
            log("Nothing playing to base the playlist on")
            return
        add(item)
        main = item["artists"][0]["name"]
        log(f"Finding songs like {item['name']} by {main}…")
        add_similar(sp, add, [(item["name"], main)], 40, lambda: len(tracks))
        if len(tracks) < 15:
            for t in _artist_tracks(sp, main, 10):
                add(t)
            for t in recent() + top("short_term"):
                if len(tracks) >= 30:
                    break
                add(t)
        default = f"Like {item['name']}"
    else:
        own = recent() + top("short_term")
        if True:
            # half your own favourites, half new songs similar to them
            counts = {}
            for t in own:
                key = (t["name"], t["artists"][0]["name"])
                counts[key] = counts.get(key, 0) + 1
            seeds = sorted(counts, key=counts.get, reverse=True)[:5]
            for t in own[:25]:
                add(t)
            log("Finding similar songs…")
            add_similar(sp, add, seeds, 50, lambda: len(tracks))
        else:
            for t in own:
                add(t)
            counts = {}
            for t in list(tracks):
                for a in t["artists"][:1]:
                    counts[a["name"]] = counts.get(a["name"], 0) + 1
            for artist in sorted(counts, key=counts.get, reverse=True)[:6]:
                for t in _artist_tracks(sp, artist, 10)[:4]:
                    add(t)
        default = "Jarvis Mix"

    if not tracks:
        speak("I couldn't find enough of your listening to make one.")
        log("Not enough listening history to build a playlist")
        return
    if mode != "top":
        random.shuffle(tracks)
    tracks = tracks[:100]
    title = name or f"{default} {time.strftime('%b %d')}"
    try:
        pl = sp._post("me/playlists", payload={
            "name": title, "public": False,
            "description": "Made by voice with Spotify Voice"})
        uris = [t["uri"] for t in tracks]
        for i in range(0, len(uris), 100):
            try:
                sp._post(f"playlists/{pl['id']}/items", payload={"uris": uris[i:i + 100]})
            except Exception:
                sp._post(f"playlists/{pl['id']}/tracks", payload={"uris": uris[i:i + 100]})
    except Exception as e:
        log(f"Couldn't create the playlist: {e}")
        speak("Spotify wouldn't let me make the playlist.")
        return
    spot._playlists = None                       # refresh the cached list
    time.sleep(0.5)
    spot.call(sp.start_playback, context_uri=pl["uri"])
    log(f"Made and playing playlist '{title}' ({len(tracks)} songs)")
    speak(f"Made {title}.")


def find_music(sp, what):
    """Work out whether 'what' is a song, album, artist or playlist and find
    the best match. Handles 'octane by don toliver', 'the album octane',
    'some drake', and misspelled names (Spotify's search is fuzzy; we avoid
    strict field filters that fail on a single wrong letter)."""
    hint = None
    w = what.strip()
    for pattern, k in [(r"^(?:the )?albums? (.+)", "album"), (r"^(.+?) (?:the )?album$", "album"),
                       (r"^(?:the )?(?:song|track) (.+)", "track"), (r"^(.+?) (?:the )?(?:song|track)$", "track"),
                       (r"^(?:some |songs by |music by |stuff by |the artist |artist )(.+)", "artist"),
                       (r"^(?:the )?playlist (.+)", "playlist"), (r"^(.+?) playlist$", "playlist")]:
        m = re.match(pattern, w)
        if m:
            w, hint = m.group(1).strip(), k
            break
    title, artist = (w.rsplit(" by ", 1) + [""])[:2] if " by " in w else (w, "")
    title, artist = title.strip(), artist.strip()
    if hint == "artist":
        title, artist = "", w

    query = f"{title} {artist}".strip()
    res = sp.search(q=query, type="track,album,artist,playlist", limit=8)

    best, best_kind, best_score = None, None, 0.0
    for kind in ("track", "album", "artist", "playlist"):
        for i, item in enumerate((res.get(kind + "s") or {}).get("items") or []):
            if not item:
                continue
            rank_bonus = 0.04 * (8 - i) / 8            # Spotify's own ranking as a tie-breaker
            if kind == "artist":
                score = _sim(artist or title, item["name"])
                if title and artist:                     # "X by Y" is a song/album, not an artist
                    score *= 0.6
            else:
                name_score = _sim(title, item["name"]) if title else 0.5
                if artist:
                    if kind == "playlist":
                        art_score = 0.3
                    else:
                        art_score = max((_sim(artist, a["name"]) for a in item.get("artists", [])), default=0)
                    score = 0.6 * name_score + 0.4 * art_score
                else:
                    score = name_score
                if kind == "playlist":
                    score *= 0.85                        # prefer real releases over random playlists
            if hint == kind:
                score += 0.25
            elif hint and kind != hint:
                score -= 0.15
            score += rank_bonus
            if score > best_score:
                best, best_kind, best_score = item, kind, score
    return (best, best_kind) if best_score >= 0.45 else (None, None)


# ---------------------------------------------------------------- audio
class Listener:
    """Mic input. Opens the mic at its own sample rate and converts to 16 kHz,
    and if a mic sends no audio it tries the next one automatically."""

    HOSTAPI_ORDER = ["MME", "Windows WASAPI", "Windows DirectSound"]
    SKIP_NAMES = ("stereo mix", "sound mapper", "primary sound capture", "what u hear", "loopback")

    def __init__(self):
        self.q = queue.Queue()
        self.stream = None
        for dev in self._candidates():
            if self._try(dev):
                return
        print("\nNo microphone sent any audio.\n"
              "  1. Windows Settings > Privacy & security > Microphone: turn on\n"
              "     'Microphone access' and 'Let desktop apps access your microphone'.\n"
              "  2. Run:  run.bat --list-mics  and put your mic's number in .env as MIC_INDEX=\n")
        raise SystemExit(1)

    def _candidates(self):
        devices = sd.query_devices()
        apis = [h["name"] for h in sd.query_hostapis()]
        if MIC_INDEX.isdigit():
            return [int(MIC_INDEX)]
        out = []
        try:
            d = sd.default.device[0]
            if d is not None and d >= 0:
                out.append(int(d))
        except Exception:
            pass
        ranked = []
        for i, d in enumerate(devices):
            if d["max_input_channels"] < 1 or any(x in d["name"].lower() for x in self.SKIP_NAMES):
                continue
            api = apis[d["hostapi"]]
            if api not in self.HOSTAPI_ORDER:
                continue
            ranked.append((self.HOSTAPI_ORDER.index(api), i))
        out += [i for _, i in sorted(ranked) if i not in out]
        return out

    def _try(self, dev):
        info = sd.query_devices(dev)
        rate = int(info["default_samplerate"]) or SAMPLE_RATE
        block = int(round(rate * CHUNK / SAMPLE_RATE))
        src = np.linspace(0, block - 1, CHUNK)
        idx = np.arange(block)

        def cb(indata, frames, t, status):
            mono = indata[:, 0]
            if len(mono) != block:
                return
            res = np.interp(src, idx, mono) if rate != SAMPLE_RATE else mono
            self.q.put(np.clip(res * 32767, -32768, 32767).astype(np.int16))

        try:
            stream = sd.InputStream(samplerate=rate, channels=1, dtype="float32",
                                    blocksize=block, device=dev, callback=cb)
            stream.start()
        except Exception as e:
            log(f"Mic '{info['name']}' wouldn't open ({e.__class__.__name__}), trying the next one")
            return False
        try:
            self.q.get(timeout=2.5)
        except queue.Empty:
            log(f"Mic '{info['name']}' sent no audio, trying the next one")
            stream.stop(); stream.close()
            return False
        self.stream = stream
        log(f"Using mic: {info['name']}")
        return True

    def frame(self):
        while True:
            if STOP.is_set():
                raise Stopped()
            try:
                return self.q.get(timeout=0.5)
            except queue.Empty:
                continue

    def flush(self):
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except queue.Empty:
                break

    def calibrate(self, seconds=1.0):
        frames = [self.frame() for _ in range(int(seconds * SAMPLE_RATE / CHUNK))]
        noise = float(np.sqrt(np.mean(np.concatenate(frames).astype(np.float32) ** 2)))
        if noise < 1:
            log("Warning: the mic is sending pure silence. Check Windows mic privacy settings, "
                "or set MIC_INDEX in .env (run.bat --list-mics).")
        self.speech_threshold = min(max(350.0, noise * 2.5), 1200.0)
        log(f"Mic noise floor {noise:.0f}, speech threshold {self.speech_threshold:.0f}")

    def record_command(self, already_talking=False):
        """Record until you stop talking. Returns float32 audio or None."""
        chunks, started, quiet, t0 = [], already_talking, 0.0, time.time()
        frame_s = CHUNK / SAMPLE_RATE
        while True:
            f = self.frame()
            chunks.append(f)
            rms = float(np.sqrt(np.mean(f.astype(np.float32) ** 2)))
            if rms > self.speech_threshold:
                started, quiet = True, 0.0
            elif started:
                quiet += frame_s
            elapsed = time.time() - t0
            if started and quiet >= END_SILENCE:
                break
            if not started and elapsed >= NO_SPEECH_TIMEOUT:
                return None
            if elapsed >= MAX_COMMAND_SECONDS:
                break
        return np.concatenate(chunks).astype(np.float32) / 32768.0


# ---------------------------------------------------------------- wake word
OWW_BUILTINS = {"hey_jarvis", "alexa", "hey_mycroft", "hey_rhasspy"}


class WakeDetector:
    """Built-in openWakeWord models, a custom .onnx, or any phrase via Vosk."""

    def __init__(self, word):
        self.word = word
        if word in OWW_BUILTINS or word.endswith(".onnx"):
            import openwakeword
            from openwakeword.model import Model
            self.kind = "oww"
            try:                                   # already downloaded / bundled with the app
                self.model = Model(wakeword_models=[word], inference_framework="onnx")
            except Exception:
                if word in OWW_BUILTINS:
                    openwakeword.utils.download_models([word])
                self.model = Model(wakeword_models=[word], inference_framework="onnx")
        else:
            # Any phrase, e.g. "hey spotify". Vosk only listens for that
            # phrase (plus "unknown"), which keeps it light and offline.
            from vosk import Model, KaldiRecognizer, SetLogLevel
            import json
            SetLogLevel(-1)
            self.json = json
            self.kind = "vosk"
            bundled = os.path.join(HERE, "models", "vosk-en")
            mine = os.path.join(DATA_DIR, "models", "vosk-en")
            path = next((x for x in (bundled, mine) if os.path.isdir(x)), None)
            self.model = Model(model_path=path) if path else Model(lang="en-us")   # downloads once
            self.variants = self._variants(word.replace("_", " ").split())
            log(f"Listening for: {', '.join(self.variants)}")
            grammar = json.dumps(self.variants + ["[unk]"])
            self.rec = KaldiRecognizer(self.model, SAMPLE_RATE, grammar)
            self.rec.SetWords(True)

    SOUNDALIKES = {"spotify": ["spot if i", "spot a fly", "spot of i", "spot ify"],
                   "claude": ["clyde", "clod"]}

    def _known(self, w):
        try:
            return self.model.find_word(w) != -1
        except Exception:
            return True

    def _variants(self, words):
        # each word -> itself if the model knows it, else known sound-alikes
        options = []
        for w in words:
            alts = [w] if self._known(w) else []
            if not alts:
                alts = [a for a in self.SOUNDALIKES.get(w, []) if all(self._known(x) for x in a.split())]
            if not alts:
                log(f"Warning: the speech model doesn't know the word '{w}'. Pick another wake word.")
                alts = [w]
            options.append(alts)
        phrases = [""]
        for alts in options:
            phrases = [(p + " " + a).strip() for p in phrases for a in alts]
        return phrases

    def heard(self, frame):
        if self.kind == "oww":
            return max(self.model.predict(frame).values()) >= WAKE_THRESHOLD
        if self.rec.AcceptWaveform(frame.tobytes()):
            text = self.json.loads(self.rec.Result()).get("text", "")
        else:
            text = self.json.loads(self.rec.PartialResult()).get("partial", "")
        # Vosk is only the fast first pass; Whisper double-checks every hit.
        padded = f" {text} "
        return any(f" {v} " in padded for v in self.variants)

    def in_clip(self, clip, whisper=None):
        """Is the wake word anywhere in this sound? Leaves the live listening alone."""
        if len(clip) < SAMPLE_RATE // 3 or np.abs(clip.astype(np.int32)).max() < 60:
            return False
        if self.kind != "oww":
            return whisper is not None and confirm_wake(whisper, clip, quiet=True)
        if self.second is None:
            from openwakeword.model import Model
            self.second = Model(wakeword_models=[self.word], inference_framework="onnx")
        self.second.reset()
        loudest = np.abs(clip.astype(np.int32)).max()
        clip = np.clip(clip * min(8.0, 16000 / loudest), -32768, 32767).astype(np.int16)    # quiet PC volume counts too
        x = np.concatenate([np.zeros(SAMPLE_RATE * 2, np.int16), clip, np.zeros(SAMPLE_RATE // 2, np.int16)])
        best = 0.0
        for i in range(0, len(x) - CHUNK + 1, CHUNK):
            best = max(best, max(self.second.predict(x[i:i + CHUNK]).values()))
        return best >= PC_WAKE
    second = None

    def reset(self):
        if self.kind == "oww":
            self.model.reset()
        else:
            self.rec.Reset()


def confirm_wake(whisper, audio_int16, quiet=False):
    """Second opinion from Whisper so humming, singing or random noise
    doesn't count as the wake word."""
    audio = audio_int16.astype(np.float32) / 32768.0
    try:
        segs, _ = transcribe(whisper, audio, beam_size=3)
        text = clean_wake_text(" ".join(x.text for x in segs))
    except Exception:
        return not quiet
    phrase = WAKE_WORD.replace("_", " ").lower()
    ok = wake_text_matches(text, phrase)
    if not ok and not quiet:
        log(f"(ignored: sounded like \"{text or '...'}\")")
    return ok


HOTWORDS = ("Spotify, skip, next, pause, play, resume, continue, volume, louder, quieter, "
            "playlist, shuffle, previous, back, what's playing, save this, "
            "my song, Wrapped, the one that goes, close Discord, close Chrome")


def claude_enabled():
    """True only when this copy has Claude commands set up."""
    return (os.getenv("CLAUDE_FALLBACK", "false").lower() == "true"
            or any(d["type"] == "claude" for d in load_custom()))


# what speech recognition tends to write when someone says "Claude"
_CLAUDE_ALIKE = (r"(?:claude'?s?|claud|clawed|claw|clod|clawd|cloud|clout|clyde|klaud|klaude|klod|"
                 r"quad|quod|quads|squad|clot|clause|claus|cod|plaud|applaud)")
_NEW_CHAT = re.compile(r"(?:(?:open|start|make|create|begin|give|get)(?: up)?(?: me)? )?(?:a |the )?"
                       r"(?:brand )?new (?:claude )?(?:chat|conversation)"
                       r"(?: (?:with|in|on|for|to) (?:claude|you))?(?: app)?")


def fix_claude(c):
    """'open a new chat with quad' -> 'open a new chat with claude'. Only touches spots where
    the name makes sense, so songs like 'play cloud nine' are left alone."""
    c = re.sub(rf"^((?:open|launch|ask|tell|close|quit|exit|force close|force quit)(?: up)?) {_CLAUDE_ALIKE}\b", r"\1 claude", c)
    c = re.sub(rf"\bnew {_CLAUDE_ALIKE} (chat|conversation)\b", r"new claude \1", c)
    return re.sub(rf"\b(chat|conversation) (with|in|on) {_CLAUDE_ALIKE}(?= app$|$)", r"\1 \2 claude", c)


def transcribe(model, audio, beam_size=5):
    """Whisper with a nudge toward the words this app cares about.
    Hotwords bias spelling (Spotify, skip...) without making it invent them."""
    kw = dict(language="en", beam_size=beam_size, vad_filter=True,
              condition_on_previous_text=False, no_speech_threshold=0.5)
    try:
        words = HOTWORDS + (", Claude, new Claude chat, ask Claude" if claude_enabled() else "")
        segs, info = model.transcribe(audio, hotwords=words, **kw)
    except TypeError:                       # older faster-whisper without hotwords
        segs, info = model.transcribe(audio, **kw)
    # drop segments Whisper itself thinks are probably not speech (music, noise)
    return [x for x in segs if getattr(x, "no_speech_prob", 0) < 0.6], info


def wake_text_matches(text, phrase):
    """Fuzzy check: Whisper often writes 'hey spotify' as 'hey spot a f',
    'hey spotif', 'hey spotty five' and so on."""
    squashed = text.replace(" ", "")
    target = phrase.split()[-1]
    if target in squashed:
        return True
    if target == "spotify" and re.search(r"hey ?sp[aeo]", squashed):
        return True
    p = phrase.replace(" ", "")
    words = text.split()
    best = 0.0
    for i in range(len(words)):                 # every run of words, squashed together
        for j in range(i + 1, min(len(words), i + 5) + 1):
            chunk = "".join(words[i:j])
            best = max(best, difflib.SequenceMatcher(None, chunk, p).ratio())
    return best >= 0.72


def text_after_wake(text, phrase):
    """Return what was said after the wake phrase ('hey spotify skip' -> 'skip')."""
    # keep numbers, % and apostrophes: "volume to 30%", "what's 25 times 4"
    words = re.sub(r"[^a-z0-9%' ]", " ", text.lower().replace("\u2019", "'")).split()
    p = phrase.replace(" ", "")
    best, end = 0.0, 0
    for i in range(len(words)):
        for j in range(i + 1, min(len(words), i + 5) + 1):
            r = difflib.SequenceMatcher(None, "".join(words[i:j]), p).ratio()
            if r > best or (r == best and j < end):
                best, end = r, j
    rest = words[end:] if best >= 0.6 else words
    return " ".join(rest)


def clean_wake_text(t):
    return re.sub(r"[^a-z ]", "", t.lower()).strip()


def raise_priority():
    """Ask Windows to give this a bit more CPU priority than normal apps,
    so a game in the foreground doesn't make it fall behind."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ABOVE_NORMAL = 0x00008000
        k32 = ctypes.windll.kernel32
        k32.SetPriorityClass(k32.GetCurrentProcess(), ABOVE_NORMAL)
    except Exception:
        pass


# ---------------------------------------------------------------- main
def main():
    if "--list-mics" in sys.argv:
        print(sd.query_devices())
        print("\nPut the number of your mic in .env as MIC_INDEX=<number>")
        return

    cid = os.getenv("SPOTIPY_CLIENT_ID", "")
    if not cid or cid.startswith("paste_"):
        print("Missing SPOTIPY_CLIENT_ID. Put your Spotify keys in .env.")
        return

    raise_priority()
    log("Connecting to Spotify…")
    global BY_VOICE, SPOT
    spot = SPOT = SpotifyControl()
    threading.Thread(target=extras.keep_plays, args=(spot.sp, STOP), daemon=True).start()

    warm_up_voice()
    log("Loading wake word model…")
    wake = WakeDetector(WAKE_WORD)

    log(f"Loading speech model ({WHISPER_MODEL})… first run downloads it")
    from faster_whisper import WhisperModel
    # CPU is plenty fast for short commands and avoids needing NVIDIA's CUDA libraries
    # If the model files were downloaded by hand into models\<name>\, use them
    # (for PCs where antivirus blocks Python from downloading).
    local_model = os.path.join(DATA_DIR, "models", WHISPER_MODEL)
    for cand in (local_model, os.path.join(HERE, "models", WHISPER_MODEL)):
        if os.path.isfile(os.path.join(cand, "model.bin")):
            local_model = cand
            break
    source = local_model if os.path.isfile(os.path.join(local_model, "model.bin")) else WHISPER_MODEL
    try:
        whisper = WhisperModel(source, device=os.getenv("WHISPER_DEVICE", "cpu"), compute_type="int8")
    except Exception as e:
        repo = f"https://huggingface.co/Systran/faster-whisper-{WHISPER_MODEL}/tree/main"
        print(f"\nCouldn't download the speech model ({e.__class__.__name__}).\n"
              f"Something (often antivirus) is blocking Python from reaching Hugging Face.\n"
              f"Fix: download these 4 files in your browser from\n  {repo}\n"
              f"  config.json, model.bin, tokenizer.json, vocabulary.txt\n"
              f"and put them in this folder:\n  {local_model}\n"
              f"Then start it again.\n")
        raise SystemExit(1)
    # a tiny, very fast model just for double-checking the wake word
    checker = whisper   # same model double-checks the wake word (tiny.en misheard it too often)

    mic = Listener()
    log("Calibrating mic, stay quiet for a second…")
    mic.calibrate()
    pretty = WAKE_WORD.replace("_", " ").title()
    import collections
    recent = collections.deque(maxlen=int(2.5 * SAMPLE_RATE / CHUNK))   # last 2.5 s of audio
    pc = pcsound.everything_else(log).start() if sys.platform.startswith("win") else None
    dip = VoiceDip()
    if os.path.exists(dip.note):
        threading.Thread(target=dip.recover, daemon=True).start()
    log(f"Ready. Say \"{pretty}\" then your command.")

    def run_typed(text):
        try:
            before_command(text)
            handle(text, spot, None)
        except Exception as e:
            log(f"Error: {e}")
        finally:
            if DUCKER:
                DUCKER.paused = False

    try:
        while True:
            f = mic.frame()
            while not INBOX.empty():
                try:
                    run_typed(INBOX.get_nowait())
                except queue.Empty:
                    break
            recent.append(f)
            if not wake.heard(f):
                continue
            if wake.kind == "vosk" and not confirm_wake(checker, np.concatenate(recent)):
                wake.reset()
                mic.flush()          # drop any backlog so it stays real-time
                continue

            if pc and pc.working and wake.in_clip(pc.recent(), checker):
                log("(ignored: that came out of your speakers or headset, not you)")
                wake.reset()
                mic.flush()
                continue

            log("Wake word!")
            chime()
            ducked_from = None

            def duck():
                nonlocal ducked_from
                if DUCKER:
                    DUCKER.paused = True
                lower = os.getenv("DUCK_ON_COMMAND", "true").lower() == "true"
                if lower and sys.platform.startswith("win"):
                    dip.down()
                if not lower or (DUCKER and DUCKER.base is not None):     # already turned down: people are talking
                    return
                pb = spot.playback()
                if pb and pb.get("is_playing") and pb.get("device"):
                    v = pb["device"].get("volume_percent")
                    if v and v > DUCK_VOLUME:
                        ducked_from = v
                        try:
                            spot.set_volume(DUCK_VOLUME)
                        except Exception:
                            ducked_from = None
            duck_thread = threading.Thread(target=duck, daemon=True)
            duck_thread.start()

            tail = list(recent)[-int(1.2 * SAMPLE_RATE / CHUNK):]     # the "hey spotify" part
            last_rms = float(np.sqrt(np.mean(tail[-1].astype(np.float32) ** 2))) if tail else 0
            try:
                audio = mic.record_command(already_talking=last_rms > mic.speech_threshold)
            finally:
                duck_thread.join()
                dip.up()
            set_vol = False
            try:
                parts = [np.concatenate(tail).astype(np.float32) / 32768.0] if tail else []
                if audio is not None:
                    parts.append(audio)
                segments, _ = transcribe(whisper, np.concatenate(parts), beam_size=5)
                heard = " ".join(s.text for s in segments).strip()
                text = text_after_wake(heard, WAKE_WORD.replace("_", " ").lower())
                if not text:
                    log(f"No command heard. (heard: \"{heard}\")")
                else:
                    before_command(text)
                    BY_VOICE = True
                    try:
                        set_vol = handle(text, spot, ducked_from)
                    finally:
                        BY_VOICE = False
            except Exception as e:
                log(f"Error: {e}")
                speak("Something went wrong with Spotify.")
            finally:
                if ducked_from is not None and not set_vol:
                    try:
                        spot.set_volume(ducked_from)
                    except Exception:
                        pass
                if DUCKER:
                    DUCKER.paused = False

            wake.reset()
            mic.flush()
    except (KeyboardInterrupt, Stopped):
        log("Stopped.")
    finally:
        if pc:
            pc.quit.set()
        try:
            mic.stream.stop(); mic.stream.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
