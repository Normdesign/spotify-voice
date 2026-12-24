"""Discord ducking against the real Windows mixer: two stand-in programs named Discord.exe and
Spotify.exe play sound, and we check that only Spotify's level moves."""
import os, shutil, subprocess, sys, tempfile, threading, time
PLAYER = r'''
import sys, threading, numpy as np, sounddevice as sd
on = [sys.argv[1] == "on"]; n = [0]
def cb(out, frames, t, st):
    x = np.sin(2*np.pi*300*(np.arange(frames)+n[0])/44100)*0.3; n[0] += frames
    out[:] = (x if on[0] else x*0).reshape(-1, 1)
with sd.OutputStream(samplerate=44100, channels=1, callback=cb):
    print("ready", flush=True)
    for line in sys.stdin: on[0] = line.strip() == "on"
'''
if not getattr(sys, "frozen", False) and __name__ == "__main__":
    os.environ["SV_DATA_DIR"] = tempfile.mkdtemp()
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
    import spotify_voice as sv
    sv.log = lambda m: print("   log:", m)
    home, procs = os.path.dirname(sys.executable), {}
    for name, start in (("Discord", "off"), ("Spotify", "on")):
        exe = os.path.join(home, name + ".exe"); shutil.copy(sys.executable, exe)
        procs[name] = subprocess.Popen([exe, "-c", PLAYER, start], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        assert procs[name].stdout.readline().strip() == "ready", name
    def talk(v): procs["Discord"].stdin.write(v + "\n"); procs["Discord"].stdin.flush()
    time.sleep(2)
    look = sv._WinAudio(); look.refresh()
    print("found: discord", len(look.voice), "spotify", len(look.music)); assert look.voice and look.music
    from pycaw.pycaw import AudioUtilities
    dvol = [s for s in AudioUtilities.GetAllSessions() if s.Process and s.Process.name() == "Discord.exe"][0].SimpleAudioVolume
    look.set_music(0.8); time.sleep(.3)
    def check(what, want, tol=.04):
        v = look.get_music(); print(f"{what}: Spotify at {v:.2f} (want {want})"); assert abs(v - want) < tol
    d = sv.TalkDucker(30); threading.Thread(target=d.run, daemon=True).start(); time.sleep(1.5)
    check("nobody talking", .8)
    talk("on"); time.sleep(1.2); print(f"   discord meter {look.voice_level():.3f}"); check("someone talking", .24)
    assert dvol.GetMasterVolume() > .99, "Discord's own volume moved"
    talk("off"); time.sleep(3.5); check("quiet again", .8)
    talk("on"); time.sleep(1.2); check("talking again", .24)
    d.quit.set(); time.sleep(.5); check("app closed mid-sentence", .8)
    # a long evening in a minute: people talk on and off, sounds are looked up again and again, speech runs alongside
    from comtypes import client; import comtypes, gc
    busy = [True]
    def other():
        comtypes.CoInitialize()
        while busy[0]: AudioUtilities.GetAllSessions(); gc.collect(); time.sleep(.05)
    threading.Thread(target=other, daemon=True).start()
    d = sv.TalkDucker(30); real = sv._WinAudio(); real.refresh(); n = [0]
    d.audio = real; plain = d.step
    def step(): n[0] += 1; real.refresh(); plain()
    d.step = step; sv.DUCKER = d; threading.Thread(target=d.run, daemon=True).start(); threading.Thread(target=sv._watch_ducker, daemon=True).start()
    for i in range(15): talk("on"); time.sleep(1.5); talk("off"); time.sleep(2.5)
    time.sleep(3); assert sv.DUCKER is d, "it locked up"; print(f"{n[0]} rounds without locking up"); check("after a long evening", .8); busy[0] = False; d.quit.set()
    for p in procs.values(): p.kill()
    print("ALL OK"); os._exit(0)
