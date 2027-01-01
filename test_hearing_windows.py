"""Hearing the PC's own sound, on real Windows: which program is playing, and was it the wake word."""
import os, shutil, subprocess, sys, tempfile, threading, time
os.environ["SV_DATA_DIR"] = tempfile.mkdtemp()
here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
import numpy as np, spotify_voice as sv, pcsound
import openwakeword; openwakeword.utils.download_models(["hey_jarvis"])
sv.log = lambda m: print("   log:", m, flush=True)
PLAYER = r'''
import sys, wave, numpy as np, sounddevice as sd
w = wave.open(sys.argv[1]); clip = np.frombuffer(w.readframes(w.getnframes()), np.int16) / 32768
clip = np.interp(np.arange(len(clip) * 3) / 3, np.arange(len(clip)), clip); tone = np.sin(2*np.pi*300*np.arange(480000)/48000)*.3
now = [np.zeros(0)]
def cb(out, n, t, st):
    x, now[0] = now[0][:n], now[0][n:]; out[:] = 0; out[:len(x), 0] = x
with sd.OutputStream(samplerate=48000, channels=1, callback=cb):
    print("ready", flush=True)
    for l in sys.stdin: now[0] = {"wake": clip, "tone": tone}.get(l.strip(), np.zeros(0))
'''
procs = {}
for n in ("Discord", "Spotify"):
    exe = os.path.join(os.path.dirname(sys.executable), n + ".exe"); shutil.copy(sys.executable, exe)
    procs[n] = subprocess.Popen([exe, "-c", PLAYER, os.path.join(here, "test_hey_jarvis.wav")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert procs[n].stdout.readline().strip() == "ready"
def do(n, what): procs[n].stdin.write(what + "\n"); procs[n].stdin.flush()
audio = sv._WinAudio(); pc = pcsound.everything_else(print).start(); wake = sv.WakeDetector("hey_jarvis"); time.sleep(4)
assert audio.tap.working and audio.tap.pid, "can't listen to one program"; assert pc.working, "can't listen to the PC"
def look(what, discord, everything):
    d, p = audio.voice_level(), pc.level(); print(f"{what}: Discord {d:.3f}, whole PC {p:.3f}", flush=True)
    assert (d > .05) == discord and (p > .05) == everything, what
look("silence", False, False)
do("Spotify", "tone"); time.sleep(1); look("only music playing", False, True)
do("Discord", "tone"); time.sleep(1); look("Discord too", True, True)
do("Spotify", "stop"); do("Discord", "stop"); time.sleep(5); look("silence again", False, False)
assert not wake.in_clip(pc.recent()), "heard the wake word in silence"
do("Spotify", "tone"); do("Discord", "wake"); time.sleep(2.2); t = time.time()
assert wake.in_clip(pc.recent()), "a friend's wake word over music was missed"; print(f"friend's wake word noticed, check took {time.time()-t:.2f}s")
do("Discord", "stop"); time.sleep(5); assert not wake.in_clip(pc.recent()), "music counted as the wake word"
dip = sv.VoiceDip(); vols = lambda: [round(v.GetMasterVolume(), 2) for v in dip.sessions()]
before = vols(); dip.down(); low = vols(); dip.up(); after = vols(); print("Discord volume", before, low, after)
assert before and max(low) < .15 and after == before and not os.path.exists(dip.note)
procs["Discord"].kill(); time.sleep(4.5); assert audio.voice_level() == 0 and audio.tap.working; print("fine with Discord closed")
procs["Spotify"].kill(); print("ALL OK", flush=True); os._exit(0)
