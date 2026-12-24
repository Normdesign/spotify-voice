"""The lyrics lookup and the bug report mailbox against the real services. Prints results, never lyrics."""
import base64, os, sys, tempfile, time, uuid
os.environ["SV_DATA_DIR"] = tempfile.mkdtemp(); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extras as x
songs = [{"uri": str(i), "name": n, "artist": a, "t": 0} for i, (n, a) in enumerate([
    ("Blinding Lights", "The Weeknd"), ("No Idea", "Don Toliver"), ("After Party", "Don Toliver"), ("Mr. Brightside", "The Killers"),
    ("Bohemian Rhapsody - Remastered 2011", "Queen"), ("SICKO MODE", "Travis Scott, Drake"), ("Levitating (feat. DaBaby)", "Dua Lipa"), ("Heat Waves", "Glass Animals")])]
t = time.time(); found = {s["name"]: len(x._fetch_words(s)) for s in songs}
print("words found per song:", found, f"in {time.time() - t:.1f}s"); assert sum(n > 50 for n in found.values()) >= 6
right = tried = 0
for s in songs:
    w = x._fetch_words(s)
    for at in (len(w) // 3, len(w) // 2):
        if len(w) > 60:
            said = w[at:at + 7]; said[3] = "something"                     # a half remembered line
            hit = x.find_by_words(" ".join(said), songs); tried += 1; right += bool(hit and hit["uri"] == s["uri"])
print(f"half-remembered lines matched to the right song: {right} of {tried}"); assert right >= tried - 1
x._words_of.clear(); t = time.time(); x.find_by_words("purple elephants dancing slowly", songs * 1); print(f"fresh search over {len(songs)} songs took {time.time() - t:.1f}s")
from nacl.public import PrivateKey
key = PrivateKey.generate(); x.MAKER_KEY = base64.b64encode(bytes(key.public_key)).decode(); x.MAILBOX = "https://ntfy.sh/svtest-" + uuid.uuid4().hex
x.queue_report("Test report: skip stopped working \u2764", "Sam", "1.9", ["line one", "line two"]); assert x.send_reports() == 0, "didn't send"
open(x._path("reports_key.txt"), "w").write(base64.b64encode(bytes(key)).decode()); time.sleep(3)
new = x.collect_reports(); print("report arrived:", ascii(new and {k: new[0][k] for k in ("from", "text", "version", "log")})); assert len(new) == 1
time.sleep(3); x.send_reports(); assert x._load("reports_out.json", 1) == [], "receipt never came back"; print("receipt came back\nALL OK")
