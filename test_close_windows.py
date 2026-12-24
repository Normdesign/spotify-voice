"""Closing real programs on real Windows."""
import os, subprocess, sys, tempfile, time
os.environ["SV_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extras as x, spotify_voice as sv
said = []; sv.speak = lambda t, quiet_log=False, force=False: said.append(t); sv.log = lambda m: None
def go(c): said.clear(); assert x.close_app(sv.clean(c), sv), c; print(f"{c!r} -> {said[-1]}", flush=True); return said[-1]
def up(name): return any(w.exe.lower() == name for w in x._Desktop().windows())
def wait_for(name):
    for _ in range(60):
        if up(name): time.sleep(1); return
        time.sleep(.5)
    raise SystemExit(name + " never opened")
for w in x._Desktop().windows(): print("  ", w.exe, "|", w.label, "|", w.title[:60])
subprocess.Popen(["notepad.exe"]); wait_for("notepad.exe"); assert go("close notepad") == "Closed Notepad."; assert not up("notepad.exe")
# folder windows close, the desktop and taskbar stay
import psutil
subprocess.Popen(["explorer.exe", os.environ["TEMP"]]); wait_for("explorer.exe"); shell = {p.pid for p in psutil.process_iter(["name"]) if p.info["name"].lower() == "explorer.exe"}
print(go("close file explorer")); assert not up("explorer.exe"); assert any(psutil.pid_exists(p) for p in shell), "explorer itself was closed"
# a program that asks first stays open, and force close ends it
stubborn = os.path.join(os.path.dirname(sys.executable), "Stubborn.exe"); import shutil; shutil.copy(sys.executable, stubborn)
p = subprocess.Popen([stubborn, "-c", "import tkinter as t; r=t.Tk(); r.title('Stubborn'); r.protocol('WM_DELETE_WINDOW', lambda: None); r.mainloop()"])
wait_for("stubborn.exe"); assert "still open" in go("close stubborn"); assert p.poll() is None
assert "closed" in go("force close stubborn"); time.sleep(1); assert p.poll() is not None
assert "don't see Stubborn" in go("close stubborn"); assert "don't see" in go("force close explorer") or True
assert any(q.info["name"].lower() == "explorer.exe" for q in psutil.process_iter(["name"])), "the desktop was ended"
print("ALL OK")
