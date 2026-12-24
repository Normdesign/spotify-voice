"""Closing apps by voice, with made-up windows (runs anywhere)."""
import os, sys, tempfile
os.environ["SV_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extras as x, spotify_voice as sv
W = x.Win
OPEN = [W(1, 10, "chrome.exe", "Discord - Google Chrome", "Google Chrome"), W(2, 10, "chrome.exe", "Inbox - Google Chrome", "Google Chrome"),
        W(3, 11, "Discord.exe", "#general | Norm's server - Discord", "Discord"), W(4, 12, "RocketLeague.exe", "Rocket League (64-bit, DX11, Cooked)", ""),
        W(5, 13, "WINWORD.EXE", "Essay - Word", "Microsoft Word"), W(6, 14, "Code.exe", "app.py - Visual Studio Code", "Visual Studio Code"),
        W(7, 15, "ApplicationFrameHost.exe", "Calculator", "Application Frame Host"), W(8, 15, "ApplicationFrameHost.exe", "Settings", "Application Frame Host"),
        W(9, 16, "steamwebhelper.exe", "Steam", "Steam Client WebHelper"), W(10, 17, "Spotify.exe", "Don Toliver - ATM", "Spotify"),
        W(11, 18, "explorer.exe", "Discord", "File Explorer"), W(12, 19, "obs64.exe", "OBS 31.0 - Profile", "OBS Studio"),
        W(13, 20, "claude.exe", "Claude", "Claude"), W(14, 21, "EpicGamesLauncher.exe", "Epic Games Launcher", "UnrealEngine"),
        W(15, 22, "Notepad.exe", "close chrome - Notepad", "Notepad"), W(16, 23, "FortniteClient-Win64-Shipping.exe", "Fortnite  ", "Fortnite")]
class Desk:
    def __init__(s, stay=(), admin=()): s.gone, s.stay, s.admin, s.ended = [], stay, admin, []
    def windows(s): return [w for w in OPEN if w.h not in s.gone]
    def front(s): return OPEN[3]
    def ask_to_close(s, w):
        if w.h in s.admin: return False
        if w.h not in s.stay: s.gone.append(w.h)
        return True
    def showing(s, w): return w.h not in s.gone
    def running(s): return {w.exe: [w.pid] for w in OPEN} | {"Medal.exe": [99]}
    def end(s, p): s.ended += p; return True
said = []; sv.speak = lambda t, quiet_log=False, force=False: said.append(t); sv.log = lambda m: None
def go(c, **k):
    d = Desk(**k); said.clear(); c = sv.clean(c); used = x.close_app(sv.fix_claude(c), sv, d, wait=.2); return used, sorted(d.gone), sorted(set(d.ended)), (said or [""])[-1]
bad = []
def want(c, *exp, **k):
    r = go(c, **k)
    if r[:3] != exp: bad.append((c, r, exp))
for c, h in {"close discord": [3], "close this cord": [3], "Close Discord.": [3], "close chrome": [1, 2], "close google chrome": [1, 2], "quit chrome": [1, 2],
             "close rocket league": [4], "exit out of rocket league": [4], "close out of rocket league please": [4], "close the game": [4], "close this window": [4],
             "close word": [5], "close vs code": [6], "close calculator": [7], "close the calculator app": [7], "close settings": [8], "close steam": [9],
             "close spotify": [10], "close file explorer": [11], "close obs": [12], "close claude": [13], "close quad": [13], "close epic games": [14], "close epic": [14],
             "close notepad": [15], "close fortnite": [16], "shut down discord": [3], "can you close discord for me": [3], "close photoshop": [], "close valorant": [],
             "close everything": [], "close all my apps": [], "shut down the computer": [], "shut down my pc": [], "close minecraft": []}.items():
    want(c, True, h, [])
for c in ["close it", "kill the music", "kill it", "shut it down", "close the song", "stop", "play closer by the chainsmokers", "play close to you", "close",
          "quit playing", "skip", "exit", "close to you", "exit shuffle"]:
    want(c, False, [], [])
want("force close discord", True, [], [11]); want("force quit chrome", True, [], [10]); want("force close medal", True, [], [99])
want("kill rocket league", True, [], [12]); want("force close photoshop", True, [], [])
assert "still open" in go("close word", stay=(5,))[3]; assert "administrator" in go("close obs", admin=(12,))[3]; assert "I don't see Photoshop open" in go("close photoshop")[3]
sv.load_custom = lambda: [{"phrase": "open rocket league", "type": "website", "value": "x"}, {"phrase": "close up shop", "type": "say", "value": "bye"}]
assert sv._match_custom("close rocket league")[0] is None and sv._match_custom("open rocket league")[0] and sv._match_custom("close up shop")[0]
assert not bad, "\n".join(map(str, bad))
print("ALL OK")
