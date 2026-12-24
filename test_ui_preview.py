"""Takes pictures of the app on a real Windows desktop, in front of a colorful background."""
import os, subprocess, sys, tempfile, threading, time, types
BACK = r'''
import tkinter as tk, math
r = tk.Tk(); r.overrideredirect(True); W, H = r.winfo_screenwidth(), r.winfo_screenheight(); r.geometry(f"{W}x{H}+0+0")
c = tk.Canvas(r, width=W, height=H, highlightthickness=0); c.pack()
for x in range(0, W, 4):
    t = x / W
    c.create_rectangle(x, 0, x + 4, H, outline="", fill="#%02x%02x%02x" % (int(255*abs(math.sin(3*t+.4))), int(200*abs(math.sin(3*t+2))), int(255*abs(math.cos(2.4*t)))))
for i in range(14):
    x, y = (i * 211) % W, (i * 137) % H
    c.create_oval(x, y, x + 150, y + 150, outline="", fill=["#ffffff", "#ffd60a", "#101018", "#ff375f"][i % 4])
for y in range(20, H, 60): c.create_text(W / 2, y, text="The quick brown fox jumps over the lazy dog   " * 4, font=("Segoe UI", 20, "bold"), fill="#ffffff")
r.mainloop()
'''
out = os.path.abspath("shots"); os.makedirs(out, exist_ok=True)
data = tempfile.mkdtemp(); os.environ["APPDATA"] = data
os.makedirs(os.path.join(data, "Spotify Voice"))
level = sys.argv[1]
state = int(sys.argv[2]) if len(sys.argv) > 2 else 4      # 4 needs a graphics card; 2 and 3 don't
with open(os.path.join(data, "Spotify Voice", ".env"), "w") as f:
    f.write(f"SPOTIPY_CLIENT_ID={'0' * 32}\nGLASS={'false' if level == 'off' else 'true'}\nGLASS_TINT={level if level != 'off' else 0.5}\n")
sv = types.ModuleType("spotify_voice"); sv.STOP = threading.Event(); sv.submit = sv.start_ducker = sv.stop_ducker = lambda *a: None
def main():
    for m in ("Signed in to Spotify as Norm", 'Ready. Say "Hey Jarvis" then your command.', 'Heard: "play octane by don toliver"', "Playing album: OCTANE by Don Toliver"):
        sv.log(m); time.sleep(.2)
    sv.STOP.wait()
sv.main = main; sys.modules["spotify_voice"] = sv
back = subprocess.Popen([sys.executable, "-c", BACK]); time.sleep(3)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app
app.GLASS_STATE = state
from PIL import ImageGrab
root = app.ctk.CTk(); a = app.App(root); root.geometry("+30+0"); root.attributes("-topmost", True)
def settings():
    a.open_settings(); w = app._glass_windows[-1]; w.geometry("+500+0"); w.attributes("-topmost", True); w.after(2500, shot)
def shot():
    ImageGrab.grab(bbox=(0, 0, 980, 740)).save(os.path.join(out, f"glass_{level}_{state}.png")); back.kill(); os._exit(0)
root.after(3500, settings); root.mainloop()
