"""What gets sent to Spotify for a spoken phrase, with a pretend Spotify (runs anywhere)."""
import os, sys, tempfile
os.environ["SV_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spotify_voice as sv
did = []
sv.speak = lambda *a, **k: None; sv.log = lambda m: None
sv.find_music = lambda sp, w: (did.append(("search", w)), (None, None))[1]
class SP:
    def __getattr__(s, n): return n
class Spot:
    sp = SP(); user_id = "me"
    def call(s, f, *a, **k): did.append((f,) + a)
    def volume(s): return 50
    def set_volume(s, v): did.append(("volume", v)); return v
    def playback(s): return None
    def find_my_playlist(s, *a, **k): return None
    def play(s, *a, **k): did.append(("play",) + a)
def run(c):
    did.clear(); sv.handle(c, Spot(), None); return did[0] if did else None

RESTART = """restart|restart the song|start over|start the song over|run it back|replay this song|from the top|from the beginning
play it from the beginning|play this from the beginning|play it from the start|play this song from the beginning|play from the beginning
play that from the top|play the song from the start|start from the top|start from the beginning|start it from the top|take it from the top
start this song from the beginning|go back to the start|go back to the beginning|take it back to the top|bring it back to the beginning
play this again|play it again|play that again|play this song again|play that song again|play it one more time|play this one again
Jarvis, play it from the beginning.|please play this again|play it again please|start it over|start this song over again|play it over again
play it back from the top|go to the beginning of the song|play it from the very beginning"""
SAME = {"play again": ("start_playback",), "play": ("start_playback",), "keep playing": ("start_playback",), "start again": ("start_playback",),
        "go back": ("previous_track",), "skip": ("next_track",), "stop": ("pause_playback",)}
SONGS = ["play start me up", "play from the start by laufey", "play the top", "play again by fetty wap", "play one more time by daft punk",
         "play back to black", "play straight to the top", "play this is america", "play it was a good day", "play that song from the beginning of the movie",
         "play the album octane from the start", "play over again by one direction", "play beginning by the lanterns", "play that's what i like"]
bad = []
for c in RESTART.replace("\n", "|").split("|"):
    if run(c) != ("seek_track", 0): bad.append((c, run(c)))
for c, want in SAME.items():
    if run(c) != want: bad.append((c, run(c)))
for c in SONGS:
    if not run(c) or run(c)[0] != "search": bad.append((c, run(c)))
print(f"{len(RESTART.replace(chr(10), '|').split('|'))} restart phrases, {len(SAME)} others, {len(SONGS)} songs")
assert not bad, bad
print("ALL OK")
