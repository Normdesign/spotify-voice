"""Extras for Spotify Voice: finding a song you half remember, "play my song", Voice Wrapped and bug reports.

Everything about your listening and commands stays in this PC's app folder. The two things that leave it:
  - finding a song by its words looks up your recent songs' titles on lrclib.net, only when you ask
  - a bug report, only when someone presses Send. It's locked so that only the app's maker can read it.
"""
import base64
import collections
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import threading
import time
import uuid

DATA_DIR = os.getenv("SV_DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
_path = lambda n: os.path.join(DATA_DIR, n)
_lock = threading.Lock()
AGENT = {"User-Agent": "SpotifyVoice (https://github.com/Normdesign/spotify-voice)"}


def _load(name, default):
    try:
        with open(_path(name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save(name, data):
    with _lock:
        tmp = _path(name + ".new")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, _path(name))


# ------------------------------------------------------------------ keeping count
def keeping_stats():
    return os.getenv("KEEP_STATS", "true").lower() == "true"


def note(kind, **info):
    """One line per thing you said to the app. Only what came after the wake word, never background talk."""
    if not keeping_stats():
        return
    try:
        with _lock, open(_path("stats.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(time.time()), "k": kind, **info}) + "\n")
    except Exception:
        pass


def _lines(name, since=0):
    out = []
    try:
        with open(_path(name), encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                    if d.get("t", 0) >= since:
                        out.append(d)
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def _when(stamp):
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def _play(item):
    t = item["track"]
    return {"t": int(_when(item["played_at"])), "uri": t["uri"], "name": t["name"],
            "artist": ", ".join(a["name"] for a in t.get("artists") or []), "ms": t.get("duration_ms") or 0}


def recent_plays(sp):
    """Newest first: Spotify's last 50, plus what this app has noted before that."""
    plays = {p["t"]: p for p in _lines("plays.jsonl")}
    try:
        for i in sp.current_user_recently_played(limit=50)["items"]:
            if i.get("track"):
                p = _play(i)
                plays[p["t"]] = p
    except Exception:
        if not plays:
            raise
    return [plays[t] for t in sorted(plays, reverse=True)]


def save_plays(sp):
    known = {p["t"] for p in _lines("plays.jsonl", time.time() - 30 * 86400)}
    new = [_play(i) for i in sp.current_user_recently_played(limit=50)["items"] if i.get("track")]
    new = sorted((p for p in new if p["t"] not in known), key=lambda p: p["t"])
    if new:
        with _lock, open(_path("plays.jsonl"), "a", encoding="utf-8") as f:
            f.writelines(json.dumps(p) + "\n" for p in new)
    return len(new)


def keep_plays(sp, stop):
    """Spotify only remembers your last 50 songs, so write them down now and then."""
    while not stop.is_set():
        if keeping_stats():
            try:
                save_plays(sp)
            except Exception:
                pass
        stop.wait(20 * 60)


# ------------------------------------------------------------------ "play the one that goes ..."
_WHAT = r"(?P<do>play|put on|find)(?: me)?|what(?:'s| is| was|s)|which(?: is| was)?"
_THE = r"(?:the |that |this )?(?:song|one|track)"
_EARLIER = r"(?: (?:from )?(?:earlier|before|today|yesterday|a while ago)| i (?:heard|played|was playing)(?: earlier| before)?)?"
BY_WORDS = [
    re.compile(rf"(?:{_WHAT}) {_THE}{_EARLIER}(?: (?:where|that|which))?(?: (?:he|she|they|it|the guy|the girl))?"
               r" (?:goes|go|went|says|said|say|sings|sang|singing|is like|was like)(?: like)? (?P<words>.+)"),
    re.compile(rf"(?:{_WHAT}) {_THE}{_EARLIER} with (?:the )?(?:words?|lyrics?|line|part) (?P<words>.+)"),
    re.compile(rf"(?:{_WHAT}) {_THE}{_EARLIER}(?: that has| that had| with| that says) (?P<words>.+?) in it"),
]
_AMOUNT = r"(?P<n>half an|an?|a couple(?: of)?|a few|\d+|one|two|three|four|five|six|ten|fifteen|twenty|thirty|forty five)"
BY_TIME = re.compile(rf"(?:{_WHAT}) (?:{_THE}|playing|on)(?: that was)?(?: playing| on)?(?: i (?:heard|played|was playing))?"
                     rf"(?: from)?(?: about| around| like)? {_AMOUNT} (?P<unit>minute|min|hour|day)s? ago")
JUST_BEFORE = re.compile(rf"what(?:'s| is| was|s) (?:the )?(?:(?:last|previous) (?:song|one|track)|{_THE} (?:right )?before (?:this|that)(?: one)?)")
_NUM = {"half an": .5, "a": 1, "an": 1, "a couple": 2, "a couple of": 2, "a few": 3, "one": 1, "two": 2, "three": 3,
        "four": 4, "five": 5, "six": 6, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty five": 45}
_BLANKS = {"something", "somethin", "blah", "la", "da", "na", "uh", "um", "hmm", "like", "dot"}

_words_of = {}                     # song -> its words, kept in memory only while the app runs


def _norm(text):
    return re.sub(r"[^a-z0-9 ]", "", text.lower().replace("\u2019", "'").replace("'", "").replace("\n", " ").replace("-", " ")).split()


def _fetch_words(song):
    if song["uri"] in _words_of:
        return _words_of[song["uri"]]
    import requests
    title = re.sub(r"\s*[(\[](?:feat|ft|with)[^)\]]*[)\]]|\s+-\s+.*$", "", song["name"], flags=re.I)
    artist = song["artist"].split(",")[0]
    words = []
    try:
        r = requests.get("https://lrclib.net/api/search", params={"track_name": title, "artist_name": artist},
                         headers=AGENT, timeout=8)
        if r.ok:
            for hit in r.json()[:5]:
                if hit.get("plainLyrics"):
                    words = _norm(hit["plainLyrics"])
                    break
            _words_of[song["uri"]] = words
    except Exception:
        pass
    return words


def _alike(a, b):
    return a == b or (len(a) > 3 and len(b) > 3 and a[0] == b[0] and difflib.SequenceMatcher(None, a, b).ratio() >= 0.8)


def match_score(said, words):
    """0 to 1: how much of what was said shows up, in order and close together."""
    if not said or not words:
        return 0.0
    span, best = len(said) * 2 + 2, 0.0
    starts = [i for i, w in enumerate(words) if any(_alike(s, w) for s in said[:2])]
    for i in starts:
        at, hit, near = i, 0, words[i:i + span]
        pos = 0
        for s in said:
            j = next((k for k in range(pos, len(near)) if _alike(s, near[k])), None)
            if j is not None:
                hit, pos = hit + 1, j + 1
        best = max(best, hit / len(said))
        if best == 1.0:
            break
    return best


def find_by_words(said, songs, fetch=_fetch_words, limit=120):
    said = [w for w in _norm(said) if w not in _BLANKS]
    if not said or (len(said) == 1 and len(said[0]) < 4):
        return None
    unique = list({s["uri"]: s for s in reversed(songs)}.values())[::-1][:limit]       # newest first
    found = [0.0] * len(unique)
    todo, stop_at = collections.deque(range(len(unique))), time.time() + 20

    def work():
        while time.time() < stop_at:
            try:
                i = todo.popleft()
            except IndexError:
                return
            title = _norm(unique[i]["name"])
            found[i] = max(match_score(said, fetch(unique[i])), match_score(said, title) * 0.95)
            if found[i] > 0.99:                       # an exact hit: only newer songs could still beat it
                for j in [j for j in list(todo) if j > i]:
                    try:
                        todo.remove(j)
                    except ValueError:
                        pass
    crew = [threading.Thread(target=work, daemon=True) for _ in range(8)]
    [c.start() for c in crew]
    [c.join(max(0.1, stop_at - time.time() + 9)) for c in crew]
    if not found or max(found) < (0.99 if len(said) < 3 else 0.7):
        return None
    return unique[found.index(max(found))]                                              # a tie goes to the newer one


def find_by_time(seconds_ago, songs, now=None):
    if not songs:
        return None
    at = (now or time.time()) - seconds_ago
    s = min(songs, key=lambda p: abs(p["t"] - at))
    return s if abs(s["t"] - at) <= max(20 * 60, seconds_ago * 0.35) else None


# ------------------------------------------------------------------ "play my song"
_MINE = r"(?:my|the) (?:hype |theme |walk ?up |entrance )?song"
PLAY_MINE = re.compile(rf"(?:(?:play|put on|hit|drop|cue|start) )?my (?:hype |theme |walk ?up |entrance )?song")
SET_MINE = re.compile(rf"(?:(?:make|set|save) (?:this|that)(?: song| one)? (?:as |to )?(?:be )?{_MINE}|this is (?:my|the new) (?:hype |theme )?song)")


def my_song():
    return _load("my_song.json", {})


def my_song_text():
    s = my_song()
    return s.get("query") or (f"{s['name']} by {s['artist']}" if s.get("name") else "")


def set_my_song(**song):
    _save("my_song.json", song)


# ------------------------------------------------------------------ Voice Wrapped
_RAP = r"(?:wrapped|rapped|wrap|rap)"
_SHOW = r"(?:(?:show|give|play|read|tell|open)(?: me)? )?(?:what's |what is )?(?:my |the |a )?"
YEAR = re.compile(rf"{_SHOW}(?:(?:year(?:ly)?|voice|spotify|20\d\d)(?: voice| in)? (?:{_RAP}|review)|{_RAP}(?: (?:for|of) (?:the|this) year)?)")
WEEK = re.compile(rf"{_SHOW}(?:(?:mini|weekly|week|week's|weeks) (?:{_RAP}|recap)|recap(?: of (?:my|the|this) week)?|top songs (?:this|of the|for the) week)"
                  r"|what (?:did i|have i been) (?:play|playing|listen to|listening to)(?: (?:the )?most)?(?: this week| lately| recently)?"
                  r"|how was my week")
QUESTION = re.compile(r"(what|who|when|where|why|how|is|are|was|can|do|does|did|should|could|would|will|tell|explain|which)\b")


def wrapped_day(year):
    """Spotify has dropped Wrapped on the Wednesday after Thanksgiving every year since 2021."""
    first = dt.date(year, 11, 1)
    thanksgiving = first + dt.timedelta(days=(3 - first.weekday()) % 7 + 21)
    return thanksgiving + dt.timedelta(days=6)


def wrapped_due(today=None):
    """The year to announce, once, or None. Needs two weeks of stats to be worth showing."""
    today = today or dt.date.today()
    if not wrapped_day(today.year) <= today <= dt.date(today.year, 12, 31):
        return None
    if _load("wrapped_shown.json", 0) == today.year:
        return None
    first = next(iter(_lines("stats.jsonl")), None)
    if not first or (today - dt.date.fromtimestamp(first["t"])).days < 14:
        return None
    return today.year


def mark_wrapped(year):
    _save("wrapped_shown.json", year)


def funniest(misses, n=3):
    """The best mishearings: names it mangled first, then the strangest things it thought you said."""
    seen, out = set(), []
    for m in sorted(misses, key=lambda m: (not m.get("meant"), -min(len(m["text"].split()), 9))):
        if m["text"] not in seen:
            seen.add(m["text"])
            out.append({"text": m["text"], "meant": m.get("meant", "")})
    return out[:n]


def recap(period, sp=None, now=None):
    now = now or time.time()
    today = dt.datetime.fromtimestamp(now)
    since = now - 7 * 86400 if period == "week" else dt.datetime(today.year, 1, 1).timestamp()
    if sp:
        try:
            save_plays(sp) if keeping_stats() else None
        except Exception:
            pass
    plays, stats = _lines("plays.jsonl", since), _lines("stats.jsonl", since)
    said = [s["text"] for s in stats if s["k"] == "say"]
    apps = collections.Counter(s["name"] for s in stats if s["k"] == "app")
    top = collections.Counter(p["uri"] for p in plays)
    info = {p["uri"]: p for p in plays}
    artists = collections.Counter(p["artist"].split(",")[0] for p in plays if p["artist"])
    r = {"period": period, "year": today.year, "plays": len(plays), "minutes": sum(p["ms"] for p in plays) // 60000,
         "songs": [{"name": info[u]["name"], "artist": info[u]["artist"], "n": n} for u, n in top.most_common(5)],
         "artists": [{"name": a, "n": n} for a, n in artists.most_common(5)],
         "commands": sum(s["k"] in ("say", "claude") for s in stats),
         "phrases": [{"text": t, "n": n} for t, n in collections.Counter(said).most_common(3)],
         "apps": [{"name": a, "n": n} for a, n in apps.most_common(3)],
         "misheard": funniest([s for s in stats if s["k"] == "miss"]), "from_spotify": False}
    if period == "year" and sp and (not plays or now - plays[0]["t"] < 60 * 86400):
        try:                       # not enough of our own yet: Spotify's list covers about the last year
            songs = sp.current_user_top_tracks(limit=5, time_range="long_term")["items"]
            stars = sp.current_user_top_artists(limit=5, time_range="long_term")["items"]
            r["songs"] = [{"name": s["name"], "artist": ", ".join(a["name"] for a in s["artists"]), "n": 0} for s in songs]
            r["artists"] = [{"name": a["name"], "n": 0} for a in stars]
            r["from_spotify"] = True
        except Exception:
            pass
    return r


def times(n):
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def recap_speech(r, title=lambda t: t):
    week, bits = r["period"] == "week", []
    if not r["songs"] and not r["commands"]:
        return "I don't have enough to go on yet. Ask me again in a few days."
    if r["plays"] and not r["from_spotify"]:
        h = r["minutes"] / 60
        long = f"about {round(h)} hours" if h >= 1.5 else f"about {max(1, r['minutes'])} minutes"
        bits.append(f"{'This week' if week else 'This year'} you played {r['plays']} songs, {long} of music.")
    if r["songs"]:
        s = r["songs"][0]
        bits.append(f"Your top song was {title(s['name'])} by {s['artist'].split(',')[0]}" + (f", {times(s['n'])}." if s["n"] else "."))
    if r["phrases"]:
        bits.append(f"You talked to me {times(r['commands'])}, and your favorite thing to say was \u201c{r['phrases'][0]['text']}\u201d.")
    if r["apps"]:
        bits.append(f"You had me open {r['apps'][0]['name']} the most.")
    if r["misheard"]:
        m = r["misheard"][0]
        bits.append(f"And the funniest thing I misheard was \u201c{m['text']}\u201d" + (f" when you said \u201c{m['meant']}\u201d." if m["meant"] else "."))
    return " ".join(bits)


# ------------------------------------------------------------------ the voice commands for all of the above
on_wrapped = None                  # the app sets this to open the Wrapped window


def handle(c, spot, sv):
    """Returns True if the command was one of these."""
    sp = spot.sp
    if SET_MINE.fullmatch(c):
        item = (sp.current_playback() or {}).get("item")
        if not item or not item["uri"].startswith("spotify:track:"):
            sv.speak("There's no song playing.")
            return True
        set_my_song(uri=item["uri"], name=item["name"], artist=", ".join(a["name"] for a in item["artists"]))
        sv.speak(f"Done. {sv._spoken_title(item['name'])} is your song now.")
        return True
    if PLAY_MINE.fullmatch(c):
        s = my_song()
        if s.get("uri"):
            spot.call(sp.start_playback, uris=[s["uri"]])
            sv.log(f"Playing your song: {s['name']}")
        elif s.get("query"):
            sv.handle("play " + s["query"], spot, None, depth=1)
        else:
            sv.speak("You haven't picked your song yet. Play it, then say, make this my song.", force=True)
        return True
    for period, rx in (("week", WEEK), ("year", YEAR)):
        if rx.fullmatch(c):
            r = recap(period, sp)
            if on_wrapped:
                on_wrapped(r)
            sv.speak(recap_speech(r, sv._spoken_title), force=True)
            return True
    m, song, looked = None, None, False
    for rx in BY_WORDS:
        m = rx.fullmatch(c)
        if m:
            sv.log(f"Looking for a recent song with \u201c{m.group('words')}\u201d\u2026")
            sv.speak("One second.")
            song, looked = find_by_words(m.group("words"), recent_plays(sp)), True
            break
    if not looked:
        m = BY_TIME.fullmatch(c)
        if m:
            n = _NUM.get(m.group("n")) or float(m.group("n"))
            secs = n * {"min": 60, "minute": 60, "hour": 3600, "day": 86400}[m.group("unit")]
            song, looked = find_by_time(secs, recent_plays(sp)), True
    if not looked and JUST_BEFORE.fullmatch(c):
        m, now = None, ((sp.current_playback() or {}).get("item") or {}).get("uri")
        song, looked = next((p for p in recent_plays(sp) if p["uri"] != now), None), True
    if not looked:
        return False
    if not song:
        sv.speak("I couldn't find that in the songs you've played lately.", force=True)
        return True
    title = sv._spoken_title(song["name"])
    sv.log(f"Found: {song['name']} \u2014 {song['artist']}")
    if m and m.group("do") in ("play", "put on"):
        spot.call(sp.start_playback, uris=[song["uri"]])
        sv.speak(f"Found it. {title}, by {song['artist'].split(',')[0]}.")
    else:
        try:
            sv._show_card(sp.track(song["uri"]), True)
        except Exception:
            pass
        sv.speak(f"That was {title}, by {song['artist'].split(',')[0]}.", force=True)
    return True


# ------------------------------------------------------------------ bug reports
# A report is locked with the maker's public key and left at a free message service (ntfy.sh), which only
# keeps things for 12 hours. So it's sent again until the maker's copy confirms it arrived.
MAKER_KEY = "eS2VHJLVyHrnk4YVZhZZX09S59IgkcrJHYV76ZJm/QI="
MAILBOX = "https://ntfy.sh/spotify-voice-47ae9035e713bd4c179e"
RESEND, GIVE_UP = 11 * 3600, 45 * 86400


def _receipt(rid):
    return hashlib.sha256(rid.encode()).hexdigest()[:20]


def _lock_up(report):
    from nacl.public import PublicKey, SealedBox
    box = SealedBox(PublicKey(base64.b64decode(MAKER_KEY)))
    r = dict(report)
    while True:
        text = base64.b64encode(box.encrypt(json.dumps(r).encode())).decode()
        if len(text) <= 3900:
            return text
        if r.get("log"):
            r["log"] = r["log"][1:]
        else:
            r["text"] = r["text"][:-200]


def queue_report(text, name="", version="", log=()):
    import platform
    box = _load("reports_out.json", [])
    box.append({"id": uuid.uuid4().hex, "t": int(time.time()), "from": name.strip()[:40], "text": text.strip()[:1500],
                "version": version, "windows": platform.platform()[:60], "log": [l[:160] for l in log][-8:], "sent": 0})
    _save("reports_out.json", box[-20:])


def send_reports(now=None):
    """Send what's waiting. Returns how many are still unsent (never made it out)."""
    import requests
    now, box = now or time.time(), _load("reports_out.json", [])
    if not box:
        return 0
    arrived = set()
    if any(r["sent"] for r in box):
        try:
            for line in requests.get(MAILBOX + "ok/json?poll=1&since=12h", timeout=15).text.splitlines():
                arrived.add(json.loads(line).get("message", ""))
        except Exception:
            pass
    left = []
    for r in box:
        if _receipt(r["id"]) in arrived or now - r["t"] > GIVE_UP:
            continue
        if now - r["sent"] > RESEND:
            try:
                body = {k: r[k] for k in ("id", "t", "from", "text", "version", "windows", "log")}
                requests.post(MAILBOX, data=_lock_up(body).encode(), timeout=15).raise_for_status()
                r["sent"] = int(now)
            except Exception:
                pass
        left.append(r)
    _save("reports_out.json", left)
    return sum(not r["sent"] for r in left)


def is_maker():
    return os.path.isfile(_path("reports_key.txt"))


def read_reports():
    return _load("reports.json", [])


def collect_reports():
    """Only does anything in the maker's copy, the one with the private key. Returns the new ones."""
    if not is_maker():
        return []
    import requests
    from nacl.public import PrivateKey, SealedBox
    with open(_path("reports_key.txt")) as f:
        box = SealedBox(PrivateKey(base64.b64decode(f.read().strip())))
    r = requests.get(MAILBOX + "/json?poll=1&since=12h", timeout=20)
    r.raise_for_status()
    have, told = read_reports(), _load("reports_told.json", {})
    known, new = {x["id"] for x in have} | set(_load("reports_gone.json", [])), []
    for line in r.text.splitlines():
        try:
            m = json.loads(line)
            if m.get("event") != "message":
                continue
            rep = json.loads(box.decrypt(base64.b64decode(m["message"], validate=True)))
            rid = str(rep["id"])[:64]
        except Exception:
            continue                                   # junk, or not locked for us
        if rid not in known:
            known.add(rid)
            new.append({"id": rid, "t": int(rep.get("t") or 0), "from": str(rep.get("from") or "")[:40],
                        "text": str(rep.get("text") or "")[:1500], "version": str(rep.get("version") or "")[:12],
                        "windows": str(rep.get("windows") or "")[:60], "log": [str(l)[:160] for l in rep.get("log") or []][:8]})
        if time.time() - told.get(rid, 0) > 6 * 3600:
            requests.post(MAILBOX + "ok", data=_receipt(rid).encode(), timeout=15)
            told[rid] = int(time.time())
    if new:
        _save("reports.json", (new + have)[:200])
    _save("reports_told.json", {k: v for k, v in told.items() if time.time() - v < 3 * 86400})
    return new


def delete_report(rid):
    _save("reports.json", [r for r in read_reports() if r["id"] != rid])
    _save("reports_gone.json", (_load("reports_gone.json", []) + [rid])[-500:])
