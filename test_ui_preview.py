"""Takes pictures of the app on a real Windows desktop, in front of a blurred wallpaper."""
import os, subprocess, sys, tempfile, threading, time, types
import numpy as np
from PIL import Image, ImageFilter, ImageGrab
out = os.path.abspath("shots"); os.makedirs(out, exist_ok=True)
H, W = 768, 1024
y, x = np.mgrid[0:H, 0:W].astype(float); t = y / H
im = np.stack([70 + 185 * t, 90 + 90 * t, 150 + 70 * (1 - t)], -1) + np.exp(-((x - 700) ** 2 + (y - 250) ** 2) / 9000)[..., None] * [200, 170, 90]
for base, amp, f, c in ((430, 70, .011, (95, 70, 120)), (520, 60, .017, (62, 48, 85)), (620, 45, .023, (34, 28, 48))):
    k = np.clip((y - base - amp * np.sin(x * f + base) - amp * .45 * np.sin(x * f * 2.7 + 1)) / 2, 0, 1)[..., None]
    im = im * (1 - k) + np.array(c) * k
wall = Image.fromarray(np.clip(im, 0, 255).astype("uint8")); wall.save(os.path.join(out, "wall.png"))
wall.filter(ImageFilter.GaussianBlur(26)).save("blur.png")
BACK = '''
import tkinter as tk
r = tk.Tk(); r.overrideredirect(True); r.geometry("1024x768+0+0"); p = tk.PhotoImage(file="blur.png")
tk.Label(r, image=p, bd=0).pack(); r.mainloop()
'''
style, level, view = sys.argv[1:4]
data = tempfile.mkdtemp(); os.environ["APPDATA"] = data; d = os.path.join(data, "Spotify Voice"); os.makedirs(d)
open(os.path.join(d, ".env"), "w").write(f"SPOTIPY_CLIENT_ID={'0' * 32}\nGLASS={'false' if style == 'off' else 'true'}\nGLASS_STYLE={style}\nGLASS_TINT={level}\n")
open(os.path.join(d, "app_music.json"), "w").write('[{"exe":"RocketLeague.exe","name":"Rocket League","music":"the album Octane by Don Toliver"}]')
sv = types.ModuleType("spotify_voice"); sv.STOP = threading.Event(); sv.submit = sv.start_ducker = sv.stop_ducker = lambda *a: None
def main():
    for m in ("Signed in to Spotify as Norm", 'Ready. Say "Hey Jarvis" then your command.', 'Heard: "play octane by don toliver"', "Playing album: OCTANE by Don Toliver"):
        sv.log(m); time.sleep(.2)
    sv.STOP.wait()
sv.main = main; sys.modules["spotify_voice"] = sv
back = subprocess.Popen([sys.executable, "-c", BACK]); time.sleep(3)
import faulthandler; faulthandler.dump_traceback_later(45, exit=True)
import app
app.GLASS_STATE = 2                                # see-through without blur: the test machine has no graphics card
root = app.ctk.CTk(); a = app.App(root); root.geometry("+30+0"); root.attributes("-topmost", True)
def second():
    a.open_settings() if view == "settings" else app.AppMusicWindow(a)
    w = app._glass_windows[-1]; w.geometry("+500+0"); w.attributes("-topmost", True)
    if view == "extras":
        cover = Image.new("RGB", (300, 300), (214, 74, 52)); cover.save("cover.png")
        app.SongCard._load = lambda self, u, n: setattr(self, "image", cover.resize((n, n)))
        root.after(1200, lambda: app.SongCard.show(root, "OCTANE", "Don Toliver", "x", True))
    root.after(3000, shot)
def shot():
    ImageGrab.grab(bbox=(0, 0, 1024, 768)).save(os.path.join(out, f"{style}_{level}_{view}.png")); back.kill(); os._exit(0)
root.after(3500, second); root.mainloop()
