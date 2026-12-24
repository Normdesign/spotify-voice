"""The memory, my-song, Wrapped and report features, with made-up songs and no internet."""
import base64, datetime as dt, json, os, sys, tempfile, time
os.environ["SV_DATA_DIR"] = tempfile.mkdtemp(); os.environ["CLAUDE_FALLBACK"] = "true"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extras as x, spotify_voice as sv
now = time.time(); iso = lambda ago: dt.datetime.fromtimestamp(now - ago, dt.timezone.utc).isoformat().replace("+00:00", "Z")
SONGS = {"a": ("Paper Boats", "The Lanterns", "paper boats are drifting under silver rain and nobody calls my name tonight"),
         "b": ("Concrete Summer", "Nova Kid", "we were running through the midnight traffic lights with nothing left to lose"),
         "c": ("Glass Garden", "Mira Vale", "meet me in the glass garden when the morning turns to gold"),
         "d": ("Slow Engine", "Nova Kid", "slow engine keep on humming while the city falls asleep")}
T = lambda k: {"uri": "spotify:track:" + k, "name": SONGS[k][0], "artists": [{"name": SONGS[k][1]}], "duration_ms": 200000}
played = [("d", 300), ("c", 1500), ("a", 3600), ("b", 7300), ("b", 7600), ("b", 90000), ("a", 9 * 86400)]
said, did, cards = [], [], []
sv.speak = lambda t, quiet_log=False, force=False: said.append(t); sv.log = lambda m: None
sv.claude_new_chat = lambda m="", question=False: did.append(("claude", m)); sv.load_custom = lambda: [{"phrase": "open rocket league", "type": "website", "value": "x://"}]
sv.on_now_playing = lambda *a: cards.append(a[0]); os.startfile = lambda v: did.append(("open", v))
sv.find_music = lambda sp, w: (did.append(("find", w)), (None, None))[1]
class SP:
    def current_user_recently_played(s, limit=50, **k): return {"items": [{"played_at": iso(a), "track": T(k_)} for k_, a in played]}
    def current_playback(s, **k): return {"item": T("d"), "is_playing": True}
    def track(s, u): return T(u[-1])
    def current_user_saved_tracks_contains(s, u): return [True]
    def __getattr__(s, n): return n
class Spot:
    sp = SP(); user_id = "me"
    def call(s, f, *a, **k): did.append((f, k.get("uris") or a))
    def find_my_playlist(s, *a, **k): return None
    def __getattr__(s, n): return lambda *a, **k: did.append((n, a))
x._fetch_words = lambda s: x._norm(SONGS[s["uri"][-1]][2]); x.find_by_words.__defaults__ = (x._fetch_words, 120)
def go(t, voice=True):
    said.clear(); did.clear(); cards.clear(); sv.BY_VOICE = voice
    sv.handle(sv.text_after_wake("Hey Jarvis, " + t, "hey jarvis"), Spot(), None); sv.BY_VOICE = False
    print(f"  {t:62} {did} {said}"); return did, said
def plays(t, k): d, _ = go(t); assert d == [("start_playback", ["spotify:track:" + k])], t
def tells(t, k): d, s = go(t); assert not d and SONGS[k][0] in s[-1] and cards, t
def leaves(t): d, s = go(t); assert not any("Found it" in q or "That was" in q or "couldn't find that in" in q for q in s), t
print("BY WORDS"); plays("play the one that goes running through the midnight traffic", "b"); plays("Play the song that goes something something midnight traffic lights", "b")
plays("play that song from earlier with glass garden in it", "c"); tells("What was that song that goes nobody calls my name?", "a"); tells("what's the song that went the city falls asleep", "d")
plays("play the one that says meet me in the glass gardens when the mornin", "c"); d, s = go("play the one that goes purple elephants dancing slowly"); assert "couldn't find" in s[-1]
print("BY TIME"); tells("What was the song an hour ago?", "a"); plays("play the song from about two hours ago", "b"); tells("what was playing 25 minutes ago", "c"); tells("what was the last song", "c"); d, s = go("what was the song 12 hours ago"); assert "couldn't" in s[0]
print("LEFT ALONE"); [leaves(t) for t in ["play the one by nova kid", "play the last song", "play Wrapped Around Your Finger", "play my gym playlist", "what's playing", "what's the capital of France", "skip", "play that goes hard", "play my songs", "save this song"]]
print("MY SONG"); d, s = go("play my song"); assert "haven't picked" in s[0]; go("make this my song"); plays("play my song", "d"); plays("play my hype song", "d"); x.set_my_song(query="Octane by Don Toliver"); d, s = go("play my song"); assert d[0][0] == "find"
print("COUNTING"); [go("skip") for _ in range(4)]; go("open a new chat with quad"); go("flurb the wombat"); go("open rocket league"); go("open rocket league"); go("skip", voice=False)
st = [l for l in x._lines("stats.jsonl")]; assert sum(s.get("text") == "skip" for s in st) == 5 , "typed commands must not count"
assert not any("france" in json.dumps(l) for l in st), "questions for Claude must not be written down"
print("WRAPPED"); d, s = go("give me my mini wrapped"); w = x.recap("week", SP()); print("  ", w); assert w["songs"][0]["name"] == "Concrete Summer" and w["songs"][0]["n"] == 3 and w["plays"] == 6
assert w["phrases"][0]["text"] == "skip" and w["apps"][0]["name"] == "Rocket League" and w["misheard"][0]["text"] == "open a new chat with quad"
for t in ["what did I play the most this week", "mini rap", "how was my week"]: _, s = go(t); assert "This week you played" in s[0], t
for t in ["show me my voice wrapped", "my year wrapped", "wrapped"]: _, s = go(t); assert "This year" in s[0] or "top song" in s[0], t
assert [x.wrapped_day(y) for y in (2021, 2022, 2023, 2024, 2025, 2026)] == [dt.date(2021, 12, 1), dt.date(2022, 11, 30), dt.date(2023, 11, 29), dt.date(2024, 12, 4), dt.date(2025, 12, 3), dt.date(2026, 12, 2)]
assert x.wrapped_due(dt.date(2027, 12, 1)) == 2027 and x.wrapped_due(dt.date(2027, 11, 30)) is None and x.wrapped_due(dt.date.today()) is None; x.mark_wrapped(2027); assert x.wrapped_due(dt.date(2027, 12, 2)) is None
print("REPORTS")
from nacl.public import PrivateKey
key = PrivateKey.generate(); x.MAKER_KEY = base64.b64encode(bytes(key.public_key)).decode(); net = {}; online = [False]
class R:
    ok = True
    def __init__(s, t=""): s.text = t
    def raise_for_status(s): pass
import requests
def post(u, data=b"", timeout=0):
    if not online[0]: raise OSError("offline")
    net.setdefault(u, []).append(data.decode()); assert len(data) <= 4096; return R()
def get(u, timeout=0): return R("\n".join(json.dumps({"event": "message", "message": m}) for m in net.get(u.split("/json")[0], [])))
requests.post, requests.get = post, get
x.queue_report("The skip button " + "broke " * 400, "Sam", "1.9", ["line \u2028 " + "z" * 300] * 30); assert x.send_reports() == 1, "offline: stays waiting"
online[0] = True; assert x.send_reports() == 0; assert "skip button" not in net[x.MAILBOX][0]; assert x.collect_reports() == [], "a friend's copy can't read it"
open(x._path("reports_key.txt"), "w").write(base64.b64encode(bytes(key)).decode()); net[x.MAILBOX] += ["junk", "aGVsbG8="]
new = x.collect_reports(); assert len(new) == 1 and new[0]["from"] == "Sam" and new[0]["text"].startswith("The skip button"); assert x.collect_reports() == []
x.delete_report(new[0]["id"]); assert x.collect_reports() == [] and x.read_reports() == [], "deleted ones must stay gone"
x.send_reports(); assert x._load("reports_out.json", 1) == [], "receipt should clear it"; print("ALL OK")
