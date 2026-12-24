"""Discord ducking logic with a pretend volume mixer (runs anywhere)."""
import os, sys, tempfile
os.environ["SV_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
import spotify_voice as sv


class Mixer:
    def __init__(s): s.vol, s.talk = 0.8, 0.0
    def voice_level(s): return s.talk
    def get_music(s): return s.vol
    def set_music(s, v): s.vol = v


def world(level=30):
    m, t = Mixer(), [0.0]
    d = sv.TalkDucker(level, m, lambda: t[0])
    def run(sec, talk):
        for _ in range(round(sec / d.TICK)):
            m.talk = talk; d.step(); t[0] += d.TICK
    return m, d, run


def near(a, b): assert abs(a - b) < 0.02, (a, b)


m, d, run = world(); run(1, .2); near(m.vol, .24); assert os.path.exists(d.note)
run(.8, 0); near(m.vol, .24)                                   # a pause between words
run(3, 0); near(m.vol, .8); assert not os.path.exists(d.note); print("down while talking, back up after")
m, d, run = world(); run(.1, .5); run(1, 0); near(m.vol, .8); print("short blip ignored")
m, d, run = world(); run(5, .01); near(m.vol, .8); print("open mic hiss ignored")
m, d, run = world(); run(1, .2); m.vol = .5; run(2, .2); near(m.vol, .5); run(3, 0); near(m.vol, .5)
run(1, .2); near(m.vol, .15); run(3, 0); near(m.vol, .5); print("your own volume change wins")
m, d, run = world(); run(1, .2); d2 = sv.TalkDucker(30, m); d2.recover(); near(m.vol, .8); print("volume recovered after a crash")
m, d, run = world(); d.paused = True; run(2, .3); near(m.vol, .8); d.paused = False; run(1, .3); near(m.vol, .24); print("waits for voice commands")
m, d, run = world(); run(1, .2); d.restore(); near(m.vol, .8); print("restores on close")
m, d, run = world(); m.vol = None; run(1, .3); m.vol = 0.0; run(1, .3); assert m.vol == 0; print("Spotify closed or muted is left alone")
print("ALL OK")
