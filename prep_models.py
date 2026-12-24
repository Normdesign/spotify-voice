"""Downloads the voice models into ./models so the built app works offline."""
import os, shutil, glob
from pathlib import Path

os.makedirs("models", exist_ok=True)

print("Wake word models...")
import openwakeword.utils as u
u.download_models(["hey_jarvis"])

print("Speech model...")
from faster_whisper.utils import download_model
download_model("base.en", output_dir="models/base.en")

print("Custom wake word model...")
import vosk
vosk.Model(lang="en-us")
found = sorted(glob.glob(str(Path.home() / ".cache" / "vosk" / "vosk-model-small-en-us*")))
found = [f for f in found if os.path.isdir(f)]
if found:
    shutil.copytree(found[-1], "models/vosk-en", dirs_exist_ok=True)
print("Jarvis voice (high quality, about 350 MB)...")
import requests
os.makedirs("models/kokoro", exist_ok=True)
base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
for fn in ("voices-v1.0.bin", "kokoro-v1.0.onnx"):
    dest = os.path.join("models/kokoro", fn)
    if os.path.isfile(dest):
        continue
    with requests.get(base + fn, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(dest + ".part", "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    os.replace(dest + ".part", dest)
print("Models ready.")
