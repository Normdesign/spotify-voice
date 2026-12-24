"""Song card, app-opened music and light-glass clicks on real Windows."""
import ctypes, json, os, subprocess, sys, tempfile, threading, time, types
data = tempfile.mkdtemp(); os.environ["APPDATA"] = data; d = os.path.join(data, "Spotify Voice"); os.makedirs(d)
open(os.path.join(d, ".env"), "w").write(f"SPOTIPY_CLIENT_ID={'0' * 32}\nGLASS=true\nGLASS_STYLE=light\n")
open(os.path.join(d, "app_music.json"), "w").write('[{"exe":"Notepad.exe","name":"Notepad","music":"the album Octane"}]')
ran = []
sv = types.ModuleType("spotify_voice"); sv.STOP = threading.Event(); sv.submit = ran.append; sv.start_ducker = sv.stop_ducker = lambda: None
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
app.GLASS_STATE = 2
print("starting", flush=True)
import atexit; atexit.register(lambda: print("python is closing", flush=True))
def beat(n=0): print("beat", n, root.state(), flush=True); root.after(500, lambda: beat(n + 1))
root = app.ctk.CTk(); print("window made", flush=True)
_app_file, _last = app.__file__, [""]
_trail = open(os.path.join("shots", "trail.txt"), "w", buffering=1)
def tracer(f, ev, arg):
    if f.f_code.co_filename != _app_file: return None if ev != "call" else (tracer if False else None)
    _trail.write(f"{ev} {f.f_code.co_name}:{f.f_lineno}\n"); return tracer
sys.settrace(tracer); a = app.App(root); sys.settrace(None); print("app made", flush=True); beat(); root.geometry("430x700+30+0")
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
    # a gap between things in the light glass: must land on our own sheet, not the desktop
    hit = u.GetAncestor(u.WindowFromPoint(P(root.winfo_rootx() + 8, root.winfo_rooty() + 300)), 2)
    res["glass gap hits"] = "sheet" if hit == top(root._sheet) else "window" if hit == top(root) else "SOMETHING BEHIND"
    assert res["glass gap hits"] != "SOMETHING BEHIND"
    sheet = top(root._sheet)
    assert u.IsWindowVisible(ctypes.c_void_p(sheet)), "sheet not shown"
    root.withdraw(); root.after(400, lambda: step2b(sheet))
def step2b(sheet):
    print("step2b(sheet)", flush=True)
    assert not u.IsWindowVisible(ctypes.c_void_p(sheet)), "sheet left behind in tray"; root.deiconify()
    res["proc"] = subprocess.Popen(["notepad.exe"]); root.after(7000, step3)
def step3():
    print("step3()", flush=True)
    n = [0]; root.bind("<Configure>", lambda e: n.__setitem__(0, n[0] + 1), add="+"); root.geometry("+60+10")
    root.after(1500, lambda: step4(n))
def step4(n):
    print("step4(n)", flush=True)
    res["events after one move"] = n[0]
    r = (root.winfo_rootx(), root.winfo_rooty()); s = (root._sheet.winfo_rootx(), root._sheet.winfo_rooty())
    assert n[0] < 60, "event storm"; assert abs(r[0] - s[0]) < 3 and abs(r[1] - s[1]) < 3, (r, s)
    assert ran == ["play the album Octane"], ran
    assert app.SongCard.current is None, "card never went away"
    res["app list with notepad"] = app.open_apps(); res["proc"].kill()
    print({k: v for k, v in res.items() if k != "proc"}); print("ran:", ran); print("ALL OK", flush=True); os._exit(0)
def boom(*e):
    import traceback; traceback.print_exception(*e); sys.stderr.flush(); os._exit(1)
root.report_callback_exception = boom
root.after(5000, step1); root.after(60000, lambda: os._exit(3)); 
try:
    root.mainloop(); print("window closed by itself", flush=True)
except BaseException:
    traceback.print_exc(file=sys.stdout); sys.stdout.flush()
_exit(4)

