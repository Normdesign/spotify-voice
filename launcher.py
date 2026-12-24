"""
Spotify Voice launcher (the .exe's entry point).

If newer code has been dropped into  %APPDATA%\\Spotify Voice\\code\\  it runs
that instead of the built-in copy, so code-only updates don't need a rebuild:
just replace app.py / spotify_voice.py there and restart the app.
"""
import os
import sys
import runpy

CODE_DIR = os.path.join(os.getenv("APPDATA") or os.path.expanduser("~"), "Spotify Voice", "code")

if os.path.isfile(os.path.join(CODE_DIR, "app.py")) or os.path.isfile(os.path.join(CODE_DIR, "spotify_voice.py")):
    sys.path.insert(0, CODE_DIR)                 # updated files win over built-in ones

override_app = os.path.join(CODE_DIR, "app.py")
if os.path.isfile(override_app):
    runpy.run_path(override_app, run_name="__main__")
else:
    import app
    app.main()
