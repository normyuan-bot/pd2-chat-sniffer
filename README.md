# PD2 Chat Sniffer

A small Windows desktop companion for watching a text chat log, catching incoming trade whispers, and keeping a searchable local history. It does not inject into the game, read game memory, or inspect network traffic.

## Important: chat log format

The app watches a text file that you select. Public documentation confirms that PD2 keeps a recent in-game chat history, but does not establish that the game writes that history to a plain text file or document its format. v0.1 therefore accepts common text-log whisper lines; it does not create or extract a log from the game. If your PD2 installation or another permitted tool produces a text log, select that file in the app. The parser currently recognizes lines like:

```text
From TraderName: WTB Shako, game: shako1, password: trade
TraderName whispers: selling arach game: belt4 pw: 123
[Whisper] TraderName: WTS occy game: occy-2 / pw-2
```

It also recognizes `game/password` pairs. Buy/sell labels are keyword-based and may need adjustment for your community's phrasing. Messages that do not match one of the whisper line patterns are ignored.

## Run from source

1. Install Python 3.10 or newer on Windows.
2. In this folder, run `python -m pip install -r requirements.txt`.
3. Run `python app.py`.
4. Use **Browse…** to select the text log, then leave the app open while you play.

The watcher starts at the end of the selected file and processes new lines only. It follows truncation and detects replacement of the selected file where Windows exposes a file identity. History, including extracted game passwords, is stored unencrypted on this PC in `%LOCALAPPDATA%\PD2ChatSniffer\history.sqlite3`; the selected path is stored in `settings.json` in that same folder.

## Build a Windows executable

With Python installed, open PowerShell in this folder and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\build_windows.ps1
```

The executable is created at `dist\PD2 Chat Sniffer.exe`.

## v0.1 notes

- Notifications use Windows toast notifications through `winotify`.
- History search covers sender, message text, and game name, and displays up to 1,000 matching entries.
- Select a message and use **Copy game** or **Copy password**.
- Trade intent is a simple heuristic; review matches before acting on them.
- This is an early utility and has not yet been verified against a real PD2 chat-log sample. A real sample (with account names or other private details removed) is needed to confirm line formats and tune parsing.
