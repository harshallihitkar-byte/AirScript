# AirScript — offline dictation for Windows

Hold **Ctrl+Alt**, speak English, release — text is pasted at your cursor.
No account, no cloud, no word limit. Local Whisper (faster-whisper, **small** default).

## Run it (Windows)
1. Install Python 3.11+ from python.org (tick **"Add to PATH"**).
2. Double-click **`install.bat`** (one time).
3. Double-click **`run.bat`**.
4. Click where you want text, hold **Ctrl+Alt** (either order), speak, release
   either key. A floating pill at the bottom of the screen confirms it:
   **Ready** flash on start, pulsing red dot + **Listening...** while held,
   **Transcribing...** after release, then it hides and text is pasted.
   First dictation downloads the model (~500 MB for small), then fully offline.
   ~1–3 s wait for 10 s speech on CPU; RAM ~1–2 GB.

## Build AirScript.exe (on Windows)
Double-click **`build_exe.bat`** → `dist\AirScript\AirScript.exe`
(onedir build; keep the whole folder together, `config.json` sits beside the exe).
The exe cannot be built on Linux — PyInstaller does not cross-compile.

## Settings — `config.json` (beside app.py / exe, restart to apply hotkey)
| Key | Default | Meaning |
|---|---|---|
| `hotkey` | `ctrl+alt` | Hold combo; e.g. `ctrl+shift+space`, `ctrl+alt+d` |
| `model` | `small` | `tiny`/`base` faster+weaker, `medium`/`large-v3` slower+better |
| `language` | `en` | Whisper language code; `""` = auto-detect |
| `cleanup` | `true` | Remove um/uh, fix capitals/punctuation (local rules) |
| `restore_clipboard` | `true` | Put your old clipboard back after pasting |
| `min_seconds` | `0.3` | Ignore taps shorter than this |

Window also has Cleanup / Restore toggles and a model picker (saved to config).
**Hide to tray** / closing the window minimises to the system tray; tray icon
shows status, right-click to show/quit. Errors go to **`airscript.log`**.

## Tests
```
python -m unittest test_core -v
```
Cleanup + config/hotkey logic, pure stdlib, runs anywhere.

## Limits
- English-first; names/technical words may mishear on small (try `medium` if PC allows).
- Cleanup is rules-based, not AI rewriting.
- Hotkey is global; some apps may also react to the combo. Change it in config if so.
- Needs microphone permission. Pasting into admin (elevated) apps may be blocked
  unless AirScript also runs as admin.
- Clipboard restore is best-effort (0.35 s delay); very slow apps could paste the old text.
- Not yet tested on Harshal's PC: mic, global hotkey, tray, paste need the Windows check.
