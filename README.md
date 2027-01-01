# Spotify Voice

Control Spotify on your Windows PC with your voice. Say **"Hey Jarvis"**, then a command.

**Requires Spotify Premium.** On a Free account? See [what works on Free](#does-it-work-with-spotify-free).

> "Hey Jarvis, play Octane by Don Toliver" · "Hey Jarvis, skip" · "Hey Jarvis, turn it up 10 percent" · "Hey Jarvis, make a playlist based on what I'm listening to"

The wake word and speech recognition run **offline on your PC**. Your voice never leaves it. To tell you apart from your speakers, it also keeps the last few seconds of the PC's own sound in memory, and never saves or sends it. The app goes online to control Spotify, find similar songs (Deezer), look up lyrics (LRCLIB), check for updates, and send a bug report if you write one.

## Download

Grab **Spotify Voice Setup.exe** from the [latest release](../../releases/latest), run it, and follow the setup steps. The app updates itself when a new version comes out.

**You need:** Windows 10 or 11, Spotify Premium, the Spotify desktop app open, and a microphone.

> Windows may say it "protected your PC" because the app isn't signed. Click **More info**, then **Run anyway**.

## Does it work with Spotify Free?

**On your own, no. You need Premium.** Setup has you make your own Spotify key, and Spotify only lets keys work if the person who made them has Premium.

**With a friend's key, partly.** Someone with Premium can add up to five people to their key on developer.spotify.com (under **User Management**). If they add your Free account, you can paste in their Client ID and sign in as yourself:

| Should work on Free | Needs Premium |
|---|---|
| "What's playing?" and the song card | Play, pause, skip, go back, restart |
| "Save this" and adding songs to your playlists | Playing a song, album, artist or playlist |
| Making a new playlist (it won't start playing by itself) | Volume by voice |
| Finding a song you half remember (it tells you the name) | Shuffle, loop and queue |
| Voice Wrapped | "Play my song" |
| Opening apps and websites by voice | Music when an app opens |
| Turning the music down while people talk in Discord | |

This is based on Spotify's rules and hasn't been tested on a Free account yet. If something behaves differently, tell us with **Settings > Report a bug**.

## Setup (about 2 minutes, built into the app)

1. Open developer.spotify.com, log in, and click **Create app** (any name and description).
2. Add the Redirect URI `http://127.0.0.1:8888/callback` and save.
3. Paste your app's **Client ID** into Spotify Voice and sign in.

The key is yours and tied to your own Spotify account. Nothing is shared with anyone else.

## What you can say

| | |
|---|---|
| **Play / pause** | play, continue, keep playing · pause, stop, hold up |
| **Skip** | skip, next, nah next · go back, previous |
| **Start over** | restart · from the top · play it from the beginning · play this again · run it back |
| **Volume** | louder, turn it up, way louder · quieter, too loud · volume 40 · turn it up 10 percent |
| **Music** | play [song] · play [song] by [artist] · play the album [name] · play some [artist] · play my [name] playlist · play my liked songs · add "on shuffle" |
| **Playlists** | make a playlist based on what I'm listening to · make me a playlist · make a playlist of my top songs · add "called [name]" |
| **Loop / shuffle** | loop this song · loop the album · stop looping · shuffle · stop shuffling |
| **Save** | save this · like this song · add this to my [name] playlist |
| **Find a song** | what's playing · what was that song that goes [some lyrics] · what was that song I heard 20 minutes ago (looks through songs you've played lately) |
| **Your song** | make this my song · play my song |
| **Wrapped** | how was my week · show my Voice Wrapped |
| **Queue** | queue [song] |
| **Close apps** | close [app] · close this window · force close [app] (for one that's stuck; it won't ask about unsaved work) |
| **Your own** | Make custom commands in Settings: play something, run several commands, open a website or app, or have Jarvis say something |

## Features

- Wake word: "Hey Jarvis", or type your own
- Type commands instead of saying them, or put them on keybinds
- Custom commands that play something, open an app or website, or run several commands at once
- Music for apps: pick what plays when an app opens
- Turns the music down while you give a command, and while people talk in Discord
- Ignores the wake word when it comes out of your speakers or an open-back headset, so friends can't set yours off
- A small song card when you ask what's playing
- Voice Wrapped: a weekly recap any time, and a yearly one around when Spotify's comes out. Your stats stay on your PC
- Optional spoken replies in a British "Jarvis"-style voice (offline)
- Dark and light mode
- Runs quietly by the clock, and can start with Windows
- Updates itself, and has a built-in bug report

Most of these can be changed or turned off in Settings.

## Build it yourself

On Windows, double-click `build.bat`. It sets up Python 3.12, downloads the voice models, packages the app and makes `Spotify Voice Setup.exe` (it installs the free Inno Setup tool the first time).

## Releasing an update

Change the code, raise the number in `version.txt`, and commit to `main`. GitHub builds the installer, tests updating over a running copy, and posts the release. Everyone's app then offers a one-tap update.
