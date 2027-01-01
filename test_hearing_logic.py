"""The parts of hearing the PC that run anywhere."""
import os, sys, tempfile, time
os.environ["SV_DATA_DIR"] = tempfile.mkdtemp(); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pcsound, spotify_voice as sv
class V:
    def __init__(s, v): s.v = v
    def GetMasterVolume(s): return s.v
    def SetMasterVolume(s, v, _): s.v = v
a, b = V(1.0), V(.5); d = sv.VoiceDip(lambda: [a, b]); d.down(); d.down(); assert round(a.v, 3) == .1 and round(b.v, 3) == .05 and os.path.exists(d.note)
d.up(); d.up(); assert (a.v, b.v) == (1.0, .5) and not os.path.exists(d.note)
d.down(); a.v = .1; sv.VoiceDip(lambda: [a]).recover(); assert a.v == 1.0 and not os.path.exists(d.note)      # crashed mid-command
d = sv.VoiceDip(lambda: []); d.down(); d.up()                                                            # Discord isn't open
pid = [7]; opened = []
def opener(p, m):
    opened.append(p); f = lambda: np.full(320, 8000, np.int16); f.close = lambda: opened.append("closed"); return f
t = pcsound.Tap(lambda: pid[0], pcsound.ONLY, opener); assert not t.working; t.start(); time.sleep(.4)
assert t.working and .2 < t.level() < .3 and len(t.recent()) > 1000
def broken(p, m): raise OSError("old Windows")
t2 = pcsound.Tap(lambda: 1, pcsound.ONLY, broken); t2.start(); time.sleep(.3); assert not t2.working             # falls back to the meter
t3 = pcsound.Tap(lambda: None, pcsound.ONLY, opener); t3.start(); time.sleep(.3); assert t3.working and t3.level() == 0
pid[0] = 9; time.sleep(3.3); assert opened == [7, "closed", 9], opened; t.quit.set()
print("ALL OK")
