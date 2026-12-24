"""Song card and app-opened music on real Windows, in light mode."""
import ctypes, json, os, subprocess, sys, tempfile, threading, time, types
data = tempfile.mkdtemp(); os.environ["APPDATA"] = data; d = os.path.join(data, "Spotify Voice"); os.makedirs(d)
open(os.path.join(d, ".env"), "w").write(f"SPOTIPY_CLIENT_ID={'0' * 32}\nTHEME=light\n")
open(os.path.join(d, "app_music.json"), "w").write('[{"exe":"Notepad.exe","name":"Notepad","music":"the album Octane"}]')
ran = []
sv = types.ModuleType("spotify_voice"); sv.STOP = threading.Event(); sv.submit = ran.append; sv.start_ducker = sv.stop_ducker = lambda: None
sv.extras = types.SimpleNamespace()
def main(): sv.log("Signed in to Spotify as Norm"); sv.STOP.wait()
sv.main = main; sys.modules["spotify_voice"] = sv
import traceback
_exit = os._exit
def loud_exit(code):
    print(f"exiting with {code}", flush=True); traceback.print_stack(file=sys.stdout); sys.stdout.flush(); _exit(code)
os._exit = loud_exit
import faulthandler
faulthandler.enable()
faulthandler.dump_traceback_later(75, exit=True)          # say where it hung instead of hanging
import app
import tkinter as tk
u = ctypes.WinDLL("user32"); u.GetForegroundWindow.restype = u.WindowFromPoint.restype = u.GetAncestor.restype = ctypes.c_void_p
class P(ctypes.Structure): _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
u.WindowFromPoint.argtypes = [P]; u.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
def top(w): return u.GetAncestor(w.winfo_id(), 2)
print("starting", flush=True)
import atexit; atexit.register(lambda: print("python is closing", flush=True))
root = app.ctk.CTk(); print("window made", flush=True)
a = app.App(root); sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__     # the app takes these over for its log
print("app made", flush=True); root.geometry("430x700+30+0")
res = {}
def step1():
    print("step1()", flush=True)
    res["app list"] = app.open_apps()
    root.focus_force(); root.update(); time.sleep(.3)
    before = u.GetForegroundWindow(); a.q.put("__SONG__" + json.dumps(["Octane", "Don Toliver", "", True]))
    root.after(1500, lambda: step2(before))
def step2(before):
    print("step2(before)", flush=True)
    c = app.SongCard.current; assert c and c.w.winfo_viewable(), "card not shown"
    res["card alpha"] = round(float(c.w.attributes("-alpha")), 2); assert res["card alpha"] > .9
    assert u.GetForegroundWindow() == before, "card took focus"
    assert u.GetAncestor(u.WindowFromPoint(P(c.w.winfo_rootx() + 50, c.w.winfo_rooty() + 50)), 2) != top(c.w), "card blocks clicks"
    res["was open"] = "notepad.exe" in app.running_programs()
    print("watcher has looked:", a.app_watch.last_seen is not None, "| running:", a.running, "| notepad already open:", res["was open"], flush=True)
    assert a.running, "engine stopped: the stand-in engine is missing something the app uses"
    res["proc"] = subprocess.Popen(["notepad.exe"]); res["t"] = time.time(); wait_open()
def wait_open():
    t = time.time() - res["t"]
    if ran or t > 30:
        s = time.time(); names = app.running_programs()
        print(f"reacted after {t:.1f}s: {ran} | notepad running: {'notepad.exe' in names} | exit code: {res['proc'].poll()} | one scan takes {time.time() - s:.2f}s", flush=True)
        root.after(6000, step3)
    else:
        root.after(500, wait_open)
def step3():
    print("step3()", flush=True)
    n = [0]; root.bind("<Configure>", lambda e: n.__setitem__(0, n[0] + 1), add="+"); root.geometry("+60+10")
    root.after(1500, lambda: step4(n))
def step4(n):
    res["events after one move"] = n[0]; assert n[0] < 60, "event storm"
    assert ran == ["play the album Octane"], ran
    assert app.SongCard.current is None, "card never went away"
    res["app list with notepad"] = app.open_apps(); res["proc"].kill()
    print({k: v for k, v in res.items() if k != "proc"}); print("ran:", ran); print("ALL OK", flush=True); os._exit(0)
def boom(*e):
    import traceback; traceback.print_exception(*e); sys.stderr.flush(); os._exit(1)
root.report_callback_exception = boom
root.after(5000, step1); root.after(70000, lambda: os._exit(3)); 
try:
    root.mainloop(); print("window closed by itself", flush=True)
except BaseException:
    traceback.print_exc(file=sys.stdout); sys.stdout.flush()
_exit(4)

