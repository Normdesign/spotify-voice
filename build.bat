@echo off
setlocal
cd /d "%~dp0"
title Building Spotify Voice
echo.
echo  Building the Spotify Voice app.
echo  This takes about 5-10 minutes the first time. Leave this window open.
echo.
py -V:3.12 --version >nul 2>&1 || py install 3.12
if not exist .buildenv\Scripts\python.exe (
    py -V:3.12 -m venv .buildenv || goto fail
)
call .buildenv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
pip install -r requirements.txt pyinstaller "customtkinter==5.2.2" "kokoro-onnx==0.6.1" pystray pillow || goto fail

echo.
echo  Downloading the voice models so the app works offline...
python prep_models.py || goto fail

echo.
echo  Packaging the app...
if exist "dist\Spotify Voice" rmdir /s /q "dist\Spotify Voice"
pyinstaller --noconfirm --clean --windowed --name "Spotify Voice" --icon app.ico ^
  --add-data "app.ico;." --add-data "models;models" --add-data "version.txt;." --add-data "update_repo.txt;." ^
  --hidden-import app --hidden-import spotify_voice --hidden-import pyttsx3.drivers.sapi5 ^
  --collect-all faster_whisper --collect-all ctranslate2 --collect-all openwakeword ^
  --collect-all onnxruntime --collect-all tokenizers --collect-all av ^
  --collect-all _sounddevice_data --collect-all vosk --collect-submodules comtypes --collect-all customtkinter --collect-all kokoro_onnx --collect-all espeakng_loader --collect-all phonemizer --hidden-import pystray._win32 --collect-submodules pystray --collect-submodules pycaw --hidden-import extras --hidden-import pcsound --collect-all nacl --hidden-import _cffi_backend --hidden-import psutil ^
  launcher.py || goto fail

echo.
echo  Making the installer...
rem a fresh build includes the latest code, so drop any quick-update copies
if exist "%APPDATA%\Spotify Voice\code" rmdir /s /q "%APPDATA%\Spotify Voice\code"
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
    echo  Installing Inno Setup, the free tool that makes the installer...
    winget install -e --id JRSoftware.InnoSetup --scope user --accept-package-agreements --accept-source-agreements
    set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
)
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" goto noinno
"%ISCC%" /Q installer.iss || goto fail

echo.
echo  ==========================================================
echo   Done!  Send "Spotify Voice Setup.exe" to people.
echo   (Run it yourself too, to install the app like they will.)
echo  ==========================================================
explorer /select,"%~dp0Spotify Voice Setup.exe"
pause
exit /b

:noinno
echo.
echo  Couldn't get Inno Setup, so making a zip instead.
if exist "Spotify Voice App.zip" del "Spotify Voice App.zip"
powershell -NoProfile -Command "Compress-Archive -Path 'dist\Spotify Voice' -DestinationPath 'Spotify Voice App.zip'" || goto fail
echo  Done! Send "Spotify Voice App.zip" to people.
explorer /select,"%~dp0Spotify Voice App.zip"
pause
exit /b

:fail
echo.
echo  Build failed. Scroll up to see the error, or send a screenshot.
pause
