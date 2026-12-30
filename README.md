# AirScript — offline dictation for Windows

Hold **Ctrl+Alt**, speak English, release — text is pasted at your cursor.
No account, no cloud, no word limit. Local Whisper (faster-whisper, **small** default).

## Run it (Windows)
1. Install Python 3.11+ from python.org (tick **"Add to PATH"**).
2. Double-click **`install.bat`** (one time).
3. Double-click **`run.bat`**.
4. Click where you want text, hold **Ctrl+Alt** (either order), speak, release
   either key. A small clear-glass pill with a flowing ribbon animation at the exact bottom centre confirms
   it while held / transcribing, then hides and text is pasted.
   First dictation downloads the model (~500 MB for small), then fully offline.
   ~1–3 s wait for 10 s speech on CPU; RAM ~1–2 GB.

## Build AirScript.exe (on Windows)
Double-click **`build_exe.bat`** → `dist\AirScript\AirScript.exe`
(onedir build; keep the whole folder together, `config.json` sits beside the exe).
The exe cannot be built on Linux — PyInstaller does not cross-compile.

## Settings — in-app picker, or `config.json` (beside app.py / exe)
| Key | Default | Meaning |
|---|---|---|
| `hotkey` | `ctrl+alt` | Hold combo; e.g. `ctrl+shift+space`, `ctrl+alt+d` |
| `model` | `small` | `tiny` (Swift Mini) / `base` (Swift) faster+weaker, `small` (Prime) recommended |
| `language` | `en` | Whisper language code; `""` = auto-detect |
| `cleanup` | `true` | Remove um/uh, fix capitals/punctuation (local rules) |
| `symbol_commands` | `true` | Spoken symbols: at sign → @, hash tag → #, new line/paragraph, full stop, question mark, comma, colon, slash, underscore, brackets, dollar/rupee/percent/plus signs |
| `grammar_fix` | `true` | Fix basic grammar with local rules (a/an, subject-verb, auxiliary patterns like does it does -> does it do and does he has -> does he have, contractions, doubled words) -- instant, offline, no AI |
| `restore_clipboard` | `true` | Put your old clipboard back after pasting |
| `min_seconds` | `0.3` | Ignore taps shorter than this |
| `custom_vocabulary` | `""` | Names/terms to prefer, comma separated (also editable in app) |

Home has a **Custom Vocabulary** quick-add card (type a word, press
**Add**; the confirmation names the word, and adding it again says it
is already added -- saved words are not listed, and Custom Vocabulary
lives only on Home, not in Settings). Settings has
Cleanup / Grammar Fix / Symbol Commands / Restore Clipboard toggles, a
LIGHT / DARK serif theme toggle at the top right, a model picker
(Swift Mini / Swift / Prime only, with size and speed notes) and a
**Record Shortcut** button to capture a new hotkey -- all applied
live and saved to config, no restart needed. Leading/trailing silence is
trimmed before transcription, English is locked, beam size 3 + VAD filter
keep it fast; opening AirScript twice focuses the running copy instead of
creating a second tray icon.
Closing the window minimises to the system tray (no Quit/Hide buttons in
the window); tray icon shows status, right-click to show/quit. Errors go to **`airscript.log`**.

## Tests
```
python -m unittest test_core -v
```
Cleanup + config/hotkey logic, pure stdlib, runs anywhere.

## Limits
- English-first; names/technical words may mishear; Prime (Large) is the most accurate of the three models.
- Cleanup is rules-based, not AI rewriting.
- Hotkey is global; some apps may also react to the combo. Change it with
  **Record Shortcut** in the app if so.
- Needs microphone permission. Pasting into admin (elevated) apps may be blocked
  unless AirScript also runs as admin.
- Clipboard restore is best-effort (0.35 s delay); very slow apps could paste the old text.
- Not yet tested on Harshal's PC: mic, global hotkey, tray, paste need the Windows check.

Font: Lora (SIL OFL 1.1, licence in `fonts/OFL.txt`), bundled subset in `fonts_data.py`, registered privately at startup — no install needed. Floating pill: clear-glass 92x24 capsule (see-through fill, bright glass edge, top sheen), placed at the exact bottom centre of the Windows work area on every show, Flowing Ribbon animation only (three layered tapered strands, gold in Light / blue-violet in Dark, eased amplitude, ~30fps), bottom-centre.

## Updates
The Settings tab shows **Version YYYY.NN** (year-based: 2026.01, 2026.02,
... resetting to 2027.01 in the new year; GitHub release tags use the
same YYYY.NN name from 2026.16 on, so the version in the app is the
tag to look for on GitHub) and a **Check for Updates** button
(also checked silently on start); clicking it shows whether AirScript
is up to date or an update is available, right there in Settings.
Home has no version/update footer. A newer GitHub release turns it into
**Download & install**: the zip downloads, AirScript quits, a script
copies the new build over (your `config.json` and log are excluded
from the copy, so they are never overwritten), then restarts
AirScript. No backup folder is created -- every version is on
GitHub -- and leftover `<folder>.backup-buildN` folders from older
installers are deleted automatically. The installer is a batch file
(`airscript-updater.bat`) logging to `airscript-update.log` in the
app folder -- no PowerShell, so execution policy cannot block it --
and since 2026.19 it runs with no command-prompt window at all
(CREATE_NO_WINDOW + SW_HIDE; the log still records every step).
Note the update that installs 2026.19 itself is launched by the
older version, so that one may still show its minimised prompt;
updates after it are hidden.

The repo is public, so no token is needed for updates. Manual
unzip-and-replace always still works.


Build 9: fixed auto-update install loop (force-copy with capped robocopy retries, kill leftover AirScript processes at the install path, verify installed exe hash against the staged exe, log to %TEMP%\airscript-update.log, hard-exit before install so exe/DLLs unlock). Note: build-7/8 installs have the old installer, so updating TO build-9 may need one manual unzip-replace; build-9 onward auto-updates with the fixed installer.

Build 10: symbol voice commands (at sign, hash tag, new line, new paragraph, full stop, question mark, comma and more) with an in-app toggle, on by default. First feature delivered as an auto-update test from build-9.

Build 11: Title Case options, cooler model names (Swift/Swift Plus/Prime/Ultra/Ultra Max), Quit and Hide to Tray buttons removed (close hides to tray, tray Quit remains), hotkey dropdown removed in favour of Record Shortcut only.

Build 12: model names locked as Swift Mini (Tiny, Fastest, 75MB), Swift (Base, Fast, 145MB), Prime (Small, Recommended, 500MB), Prime Max (Medium, More Accurate, 1.5GB), Ultra (Large-v3, Best, 3GB). Config values unchanged.

Build 13: updater rewritten as cmd/batch with visible log in the app folder (hidden PowerShell installer was silently blocked on Harshal's PC -- no log, update looped). NOTE: build-9..12 installs still carry the PowerShell installer, so updating TO build-13 needs one manual unzip-replace; build-13 onward auto-updates via batch.

Build 14: selecting a model no longer downloads it automatically. If the selected model is not on disk, a **Download Model** button appears under the model picker; clicking it downloads with a progress bar showing percent and MB/GB done. Models download into a `models` folder beside the exe (models already in the Hugging Face cache from earlier builds are detected and reused). Dictating with a model that is not downloaded prompts to press Download Model instead of downloading silently. Dropdown arrow is now a proper square button.

Build 15: model dropdown fixed width (sized to the longest option, no
stretch on window resize), smaller dropdown triangle in a square button.

Build 16: theme toggle moved to the top right; Dark Mode row removed
from the settings card.

Build 17: theme toggle is design I, Serif Words -- letter-spaced
LIGHT / DARK in serif small caps at the top right, selected side
underlined in the accent colour, no "Theme" word and no sun/moon icons.

Build 18: Home / Settings tabs (settings-tab preview). Home is clean
-- medallion, hotkey chips, Record Shortcut, Ready status, version +
Check for Updates footer. Settings groups the Cleanup / Symbol
Commands / Restore Clipboard toggles in a card, then Model (fixed-width
dropdown, Download Model + progress) and Custom Vocabulary. LIGHT/DARK
serif toggle stays top right on both tabs; dictating with a model that
is not downloaded opens Settings at the Download Model button.

Build 19: UI rebuilt at the exact coordinates of the approved
settings-tab preview (fixed 710x760 window, so alignment cannot drift
on resize) -- same spacing, rounded shapes, Lora SemiBold headings and
Segoe UI Semibold labels in both White/Gold and Dark Glass Blue.
LIGHT/DARK words are measured and right-aligned (no clipping/overlap),
underline matches the selected word. Model picker matches the preview
(full-width field, square arrow segment, small triangle) with a styled
option list; selecting still never downloads.

Build 20: window can be resized and maximised. The 710x760 design
stays fixed and centred, with plain theme background filling the
extra space -- nothing stretches, so the sample alignment is kept
at any window size (minimum size is the design size). Tab/theme
switches no longer snap the window back, and the model option list
anchors to the picker wherever the centred design sits.

Version 2026.01 (internal build 21): version naming is now
year-based in the app (2026.01, 2026.02, ...; 2027.01 next year)
instead of build-19/build-20. Internally the build number keeps
counting up and GitHub release tags stay build-<n> (build-21 =
2026.01, build-22 = 2026.02), so the auto-updater comparison is
unchanged and older installs still see the update. At a year
change, update VERSION_YEAR / VERSION_FIRST_BUILD in core.py.

Version 2026.02 (internal build 22): Custom Vocabulary quick-add on
Home (type a word, press Add; confirmation names the word, e.g.
"AirScript" added, and adding the same word again says it is already
added; no saved-word list on Home, Settings keeps the full editable
field). Updater no longer creates backup folders -- all versions are
on GitHub -- config/log are preserved by excluding them from the
install copy, and leftover .backup-buildN folders from older
installers are cleaned up automatically on startup/install.

Version 2026.03 (internal build 23): the Windows title bar now
matches the theme -- dark (Dark Glass Blue) in Dark mode instead of
staying white, ivory in Light mode, via DWM caption colours -- and
the window icon (title bar top-left, taskbar, Alt-Tab, tray) is the
same mic medallion as the Home tab, recoloured per theme. The exe
file icon is generated from the same medallion at build time in
AirScript.spec.

Version 2026.04 (internal build 24): the top-left window / tray / exe
logo ring is now one continuous circle at every size (it looked
dotted at 16px title-bar size because the hairline ring downscaled
to a fraction of a pixel; each icon size is now drawn with a
size-aware ring, matching the Home medallion). Custom Vocabulary was
removed from the Settings tab -- it lives only on Home.

Version 2026.05 (internal build 25): home-settings-v2 preview --
Version and Check for Updates moved from Home into Settings only,
where clicking shows "AirScript is up to date" or "Update
available" (then Download & install) right there in Settings.
Home has no version/update footer; the Custom Vocabulary card
(same size) sits lower, with clear breathing room around the
green-dot Ready status.

Version 2026.06 (internal build 26): the hotkey row on Home
(Ctrl + Win, hold to talk) is centred exactly on the window's
central vertical line as one group.

Version 2026.07 (internal build 27): centred headings --
Settings A design (centred Settings heading + subtitle, Model
heading, picker label and downloaded note, and the Version /
update status / Check for Updates stack; toggle rows stay
left-text / right-toggle) and centred Custom Vocabulary
headings + confirmation on Home.

Version 2026.08 (internal build 28): Settings vertical spacing
(settings-spacing preview) -- balanced rhythm with equal section
gaps: centred heading/subtitle, evenly spaced toggle rows in the
card, Model heading/picker/downloaded note, and the Version /
update status / Check for Updates stack, with balanced top and
bottom margins. Toggle rows stay left-text / right-toggle.

Version 2026.09 (internal build 29): Home spacing -- the whole
Home content block (medallion, title, hotkey chips, Record
Shortcut, Ready status and Custom Vocabulary card) sits 10px
lower, for balanced spacing below the top divider.

Version 2026.10 (internal build 30): Grammar Fix toggle in Settings,
on by default -- basic grammar fixed with local rules only (a/an,
subject-verb agreement, contractions, doubled words), instant and
offline, no AI and no speed loss.

Version 2026.11 (internal build 31): Flowing Ribbon pill animation
(preview B) replaces the five waveform bars -- three layered,
tapered ribbon strands flowing left-to-right in a frosted-glass
110x28 capsule (translucent fill, bright glass edge, inner hairline
and top sheen; gold in White/Gold, blue-violet in Dark Glass Blue,
amber while transcribing), with eased amplitude between ready /
listening / transcribing and elapsed-time ~30fps timing for a
cleaner, more premium glide. The Symbol Commands example now reads
"at sign AirScript" -> @AirScript.

Version 2026.12 (internal build 32): pill refined -- smaller
clear-glass 92x24 capsule (more see-through than the frosted
2026.11 pill, brighter edge/sheen, ribbon colours deepened so it
stays readable) placed at the exact bottom centre of the Windows
work area (taskbar excluded) and re-placed on every show, so it
can no longer sit left of centre after resolution/scaling/taskbar
changes. Flowing Ribbon effect unchanged, scaled to the new size.

Version 2026.13 (internal build 33): model picker trimmed to three
models only -- Swift Mini (Tiny), Swift (Base) and Prime (Small,
recommended). Prime Max (Medium) and Ultra (Large-v3) removed; a
saved config naming a removed model migrates to Prime, keeping all
other settings.

Version 2026.14 (internal build 34): model dropdown toggle fixed --
clicking the picker opens it, clicking again closes it (the
focus-out close no longer lets the same click reopen it), Escape /
clicking away / selecting still close it, and the arrow triangle
points up while open, down while closed.

Version 2026.15 (internal build 35): Prime display label changed
from Small to Large, since Prime is now the largest of the three
models. Internal model id stays `small`, so no re-download.

Version 2026.16 (internal build 36): GitHub release tags and titles
now use the display version (2026.16, 2026.17, ...) instead of
build-<n>, matching the version shown in Settings. The workflow
reads the version from core.py; the updater still understands the
old build-<n> tags (build-21..build-35 = 2026.01..2026.15), so
older installs update normally. Settings heading line spacing
fixed so the Lora 'g' descender is no longer cut.

Version 2026.17 (internal build 37): Symbol Commands now also
accept misheard variants of "at sign" -- "add sign", "at sine",
"add sine", "ad sign" and "add symbol" all give @, since Whisper
often hears "add sign".

Version 2026.18 (internal build 38): "at rate" also gives @
(alongside "at the rate").

Version 2026.19 (internal build 39): Grammar Fix patterns expanded --
auxiliary + wrong verb form now fixes ("what does it does" -> "what
does it do", "does he has" -> "does he have", "she does has",
"they have does" -> "they have done", "have you have a car?" ->
"do you have a car?", can/will/should/to + goes/has/went, question
agreement do she -> does she, there is two files -> there are,
their is -> there is, comparative then -> than, since two days ->
for two days, yesterday night -> last night, double negatives,
your welcome, its a -> it's a, and more), with inverted subjects
guarded so correct "Does she have / Can he go / What does it do"
stay untouched. Updater command prompt hidden: the batch installer
runs with CREATE_NO_WINDOW + SW_HIDE and no visible/minimised
console (log in airscript-update.log unchanged; the update TO
2026.19 is launched by the old version and may still show its
prompt, later updates are hidden). Settings heading 'g' descender
fix, second attempt: explicit 62px heading box with the subtitle
lowered clear of the descender tail, plus descender padding on the
toggle-row / Custom Vocabulary / Home headings.

Version 2026.20 (internal build 40): pill border cleaned up, keeping
the same clear-glass transparency, 92x24 size, bottom-centre
position and Flowing Ribbon animation. The border stacked four
lines (outer edge, inner hairline, top sheen, bottom shade) which
merged into a fuzzy/glitchy edge at that size; now it is one single
clean border line (deeper gold/blue so it reads through the glass)
on a finer capsule curve.

Version 2026.21 (internal build 41): ribbon amplitude now follows
the real microphone level while listening -- almost flat in silence
and pauses, taller on louder words (log-scaled RMS from each audio
block, fast attack / smooth release) -- instead of a continuous
fixed-height wave. Ready/transcribing animation unchanged.
