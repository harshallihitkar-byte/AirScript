"""AirScript: hold hotkey, speak, release -> text pasted at cursor.
Windows, offline, faster-whisper (small default), English.
Config: config.json beside this file. Log: airscript.log beside this file.
"""
import json, logging, math, os, queue, sys, threading, time, tkinter as tk
from tkinter import ttk

from core import (APP_BUILD, Config, clean_text, normalize_vocabulary,
                  parse_hotkey, transcribe_options, trim_silence, MODELS)
import updater

BASE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
CONFIG_PATH = os.path.join(BASE, "config.json")
LOG_PATH = os.path.join(BASE, "airscript.log")

logging.basicConfig(filename=LOG_PATH, level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("airscript")

# Themes: light White/Gold (default, preview B), dark Dark Glass Blue (preview C)
THEMES = {
    "light": dict(bg="#ffffff", card="#faf6ee", edge="#e8dec8", ink="#221e18",
                  sub="#706656", faint="#968c78", accent="#b08d2a",
                  accent_dark="#96741f", soft="#f4eacd", pill_edge="#d6be82",
                  pill_bg="#ffffff", pill_text="#282218", toggle_off="#ddd2ba",
                  transcribing="#c98a1b", tray_bg=(255,255,255),
                  tray_soft=(244,234,205), tray_accent=(176,141,42)),
    "dark": dict(bg="#0b1220", card="#121e33", edge="#24365a", ink="#eaf2ff",
                 sub="#a9bcd8", faint="#7d90b3", accent="#38bdf8",
                 accent_dark="#0284c7", soft="#16324f", pill_edge="#2b4a73",
                 pill_bg="#0e1930", pill_text="#eaf2ff", toggle_off="#2a3d5f",
                 transcribing="#fbbf24", tray_bg=(11,18,32),
                 tray_soft=(22,50,79), tray_accent=(56,189,248)),
}
SERIF = "Lora"          # bundled (fonts_data.py), Georgia fallback in main()
SANS = "Segoe UI"

def _register_bundled_fonts():
    """Register bundled Lora privately on Windows (no install needed).
    Fonts ship base64 in fonts_data.py; decoded once to a cache folder
    beside the app (or %LOCALAPPDATA% if that is read-only)."""
    if sys.platform != "win32":
        return
    try:
        import base64, ctypes
        from fonts_data import FONTS
        cache = os.path.join(BASE, "fonts")
        try:
            os.makedirs(cache, exist_ok=True)
            probe = os.path.join(cache, ".write-test")
            open(probe, "w").close(); os.remove(probe)
        except OSError:
            cache = os.path.join(os.environ.get("LOCALAPPDATA", BASE),
                                 "AirScript", "fonts")
            os.makedirs(cache, exist_ok=True)
        for name, data in FONTS.items():
            path = os.path.join(cache, name)
            raw = base64.b64decode(data)
            if not (os.path.exists(path) and os.path.getsize(path) == len(raw)):
                with open(path, "wb") as f:
                    f.write(raw)
            # FR_PRIVATE = 0x10: usable by this process only
            ctypes.windll.gdi32.AddFontResourceExW(path, 0x10, 0)
    except Exception:
        log.exception("bundled Lora registration failed; Georgia fallback")

def _load_theme():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            name = json.load(f).get("theme", "light")
        return name if name in THEMES else "light"
    except Exception:
        return "light"

# keyboard lib reports e.g. "left ctrl" / "right alt"; fold to plain names
_KEY_ALIASES = {
    "left ctrl": "ctrl", "right ctrl": "ctrl", "control": "ctrl",
    "left control": "ctrl", "right control": "ctrl",
    "left alt": "alt", "right alt": "alt", "alt gr": "alt",
    "left shift": "shift", "right shift": "shift",
    "left windows": "win", "right windows": "win", "windows": "win",
}

def _norm_key(name):
    n = (name or "").strip().lower()
    return _KEY_ALIASES.get(n, n)

HOTKEY_PRESETS = ("ctrl+alt", "ctrl+shift", "alt+shift",
                  "ctrl+alt+space", "ctrl+shift+space", "ctrl+alt+d")
_MOD_ORDER = ("ctrl", "alt", "shift", "win")
# combos that would break paste/copy/cut or close the window: never capture
_RESERVED_HOTKEYS = {"ctrl+v", "ctrl+c", "ctrl+x", "alt+f4"}

def _canonical_hotkey(keys):
    """Set of pressed key names -> canonical 'ctrl+alt+d' string, or None
    if it is not a usable hold-combo (needs 2+ keys incl. a modifier)."""
    keys = {_norm_key(k) for k in keys if _norm_key(k)}
    mods = [m for m in _MOD_ORDER if m in keys]
    rest = sorted(keys - set(_MOD_ORDER))
    if not mods or len(keys) < 2 or len(rest) > 1:
        return None
    hotkey = "+".join(mods + rest)
    if hotkey in _RESERVED_HOTKEYS:
        return None
    try:
        parse_hotkey(hotkey)
    except ValueError:
        return None
    return hotkey


_SINGLE_INSTANCE_HANDLE = None

def _acquire_single_instance():
    """Windows named mutex: second launch focuses the first window and
    exits instead of creating another tray icon / hotkey listener.
    Returns True if this process may run. Non-Windows always may."""
    global _SINGLE_INSTANCE_HANDLE
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, "Local\\AirScriptSingleInstance")
        if not handle:
            return True  # never block dictation on a mutex API failure
        _SINGLE_INSTANCE_HANDLE = handle
        if kernel32.GetLastError() != 183:  # ERROR_ALREADY_EXISTS
            return True
        # Already running: bring its window forward if we can find it.
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "AirScript")
            if hwnd:
                user32.ShowWindow(hwnd, 9)       # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
            else:
                user32.MessageBoxW(None, "AirScript is already running. "
                                   "Check the system tray near the clock.",
                                   "AirScript", 0x40)
        except Exception:
            pass
        return False
    except Exception:
        log.exception("single-instance check failed; continuing")
        return True


class Overlay:
    """Always-on-top floating pill, bottom-centre: small solid 110x28
    capsule, waveform only (no text/time, no side circles, no
    transparency), both themes.
    All methods are safe to call from worker threads (marshalled to Tk)."""

    W, H = 110, 28
    _TRANSPARENT = "#010101"  # keyed out via -transparentcolor on Windows

    def __init__(self, root, theme="light"):
        self.root = root
        self.theme = theme if theme in THEMES else "light"
        self.t = THEMES[self.theme]
        self.state = None          # None (hidden) | ready | listening | transcribing
        self._phase = 0.0
        self._tick_id = None
        self._hide_id = None
        win = tk.Toplevel(root)
        self.win = win
        win.overrideredirect(True)             # no title bar / borders
        win.attributes("-topmost", True)       # always on top
        try:
            win.attributes("-transparentcolor", self._TRANSPARENT)
        except tk.TclError:
            pass                               # non-Windows: pill still shows
        try:
            win.attributes("-alpha", 1.0)  # solid pill, no transparency
        except tk.TclError:
            pass
        win.configure(bg=self._TRANSPARENT)
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        x = (sw - self.W) // 2
        y = sh - self.H - 90                  # bottom-centre, above taskbar
        win.geometry(f"{self.W}x{self.H}+{x}+{y}")
        self.canvas = tk.Canvas(win, width=self.W, height=self.H,
                                bg=self._TRANSPARENT, highlightthickness=0, bd=0)
        self.canvas.pack()
        self._draw_pill()
        self._started = None
        cy = self.H // 2
        # waveform only, centred: 5 clean bars, no text/time/dot/circles
        self.bars = [self.canvas.create_line(self._bar_x(i), cy, self._bar_x(i), cy,
                                             fill=self.t["accent"], width=3, capstyle="round")
                     for i in range(5)]
        win.withdraw()

    def _bar_x(self, i):
        return self.W // 2 + (i - 2) * 8

    def _draw_pill(self):
        # One proper capsule only -- semicircular ends, no side circles.
        c, w, h, r, t = self.canvas, self.W, self.H, self.H // 2, self.t
        pts = []
        for cx, start in ((w - r, -90), (r, 90)):   # right cap, then left cap
            for a in range(start, start + 181, 10):
                rad = math.radians(a)
                pts += [cx + (r - 1) * math.cos(rad), r + (r - 1) * math.sin(rad)]
        pill = c.create_polygon(pts, smooth=False,
                                fill=t["pill_bg"], outline=t["pill_edge"], width=1)
        self._pill_items = [pill]
        c.tag_lower(pill)

    def set_theme(self, theme):
        """Switch pill colours live (Tk thread)."""
        self.theme = theme if theme in THEMES else "light"
        self.t = THEMES[self.theme]
        for item in getattr(self, "_pill_items", []):
            self.canvas.delete(item)
        self._draw_pill()
        try:
            self.win.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        for bar in self.bars:
            self.canvas.itemconfigure(bar, fill=self.t["accent"])

    # ---- public, thread-safe ----
    def show_ready(self, hotkey):
        self.root.after(0, self._show, "ready", "", 2500)

    def show_listening(self):
        self.root.after(0, self._show, "listening", "", None)

    def show_transcribing(self, text=""):
        self.root.after(0, self._show, "transcribing", text, None)

    def hide(self):
        self.root.after(0, self._hide)

    # ---- Tk thread only ----
    def _show(self, state, text, auto_hide_ms):
        self.state = state
        self._started = time.monotonic()
        for bar in self.bars:
            self.canvas.itemconfigure(bar, state="normal")
        if self._hide_id:
            self.root.after_cancel(self._hide_id)
            self._hide_id = None
        self.win.deiconify()
        self.win.lift()
        self.win.attributes("-topmost", True)
        try:  # solid pill: keep alpha pinned at 1.0
            self.win.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        if self._tick_id is None:
            self._tick()
        if auto_hide_ms:
            self._hide_id = self.root.after(auto_hide_ms, self._hide)

    def _hide(self):
        self.state = None
        if self._hide_id:
            self.root.after_cancel(self._hide_id)
            self._hide_id = None
        if self._tick_id:
            self.root.after_cancel(self._tick_id)
            self._tick_id = None
        self.win.withdraw()

    def _tick(self):
        if self.state is None:
            self._tick_id = None
            return
        self._phase += 0.35
        cy = self.H // 2
        if self.state == "listening":
            fill, speed, maxamp = self.t["accent"], 1.6, 7
        elif self.state == "transcribing":
            fill, speed, maxamp = self.t["transcribing"], 0.8, 5
        else:  # ready: gentle waveform flash
            fill, speed, maxamp = self.t["accent"], 1.0, 4
        for i, bar in enumerate(self.bars):
            amp = 2 + (maxamp - 2) * abs(math.sin(self._phase * speed + i * 0.9))
            x = self._bar_x(i)
            self.canvas.coords(bar, x, cy - amp, x, cy + amp)
            self.canvas.itemconfigure(bar, fill=fill)
        self._tick_id = self.root.after(80, self._tick)


class Dictation:
    def __init__(self, root, cfg):
        self.root, self.cfg = root, cfg
        self.mods, self.trigger = parse_hotkey(cfg.hotkey)
        self.cleanup = tk.BooleanVar(value=cfg.cleanup)
        self.restore = tk.BooleanVar(value=cfg.restore_clipboard)
        self.model_var = tk.StringVar(value=cfg.model)
        self.theme = _load_theme()
        self.t = THEMES[self.theme]
        self.dark = tk.BooleanVar(value=self.theme == "dark")
        self.status = tk.StringVar(value=f"Hold {cfg.hotkey}, speak, release. Model loads on first use.")
        self.frames, self.recording, self.model, self.busy = [], False, None, False
        self.combo = set(self.mods) | {self.trigger}
        self._pressed = set()
        self._capturing = False
        self._capture_pressed, self._capture_peak = set(), set()
        self._capture_timeout_id = None
        self._capture_btn = None
        self.hotkey_var = tk.StringVar(value=cfg.hotkey)
        self.vocab_var = tk.StringVar(value=getattr(cfg, "custom_vocabulary", ""))
        self.token_var = tk.StringVar(value=getattr(cfg, "github_token", ""))
        self._update_info = None
        self._update_btn = None
        self._updating = False
        self.tray = None
        self.overlay = Overlay(root, self.theme)
        self._build_ui()
        self.overlay.show_ready(cfg.hotkey)  # visible proof it is running
        self._start_tray()
        threading.Thread(target=self._hotkey_listener, daemon=True).start()
        threading.Thread(target=self._check_updates,
                         kwargs={"silent": True}, daemon=True).start()
        log.info("started hotkey=%s model=%s", cfg.hotkey, cfg.model)

    # ---------- UI ----------
    def _build_ui(self):
        r = self.root
        for child in r.winfo_children():
            if child is not self.overlay.win:  # keep floating pill alive
                child.destroy()
        t = self.t
        r.configure(bg=t["bg"])
        # gold mic medallion
        logo = tk.Canvas(r, width=84, height=84, bg=t["bg"],
                         highlightthickness=0, bd=0)
        logo.pack(pady=(26, 4))
        logo.create_oval(4, 4, 80, 80, fill=t["soft"], outline=t["accent"], width=1)
        logo.create_oval(34, 18, 50, 44, fill=self.t["accent"], outline="")          # mic head
        logo.create_arc(27, 30, 57, 58, start=180, extent=180,
                        style="arc", outline=t["accent"], width=3)               # cradle
        logo.create_line(42, 58, 42, 66, fill=self.t["accent"], width=3)
        logo.create_line(33, 66, 51, 66, fill=self.t["accent"], width=3)
        tk.Label(r, text="AirScript", font=(SERIF, 32),
                 bg=t["bg"], fg=t["ink"]).pack(pady=(2, 2))
        tk.Label(r, text="Offline dictation  —  hold, speak, release",
                 font=(SANS, 11), bg=t["bg"], fg=t["sub"]).pack()
        # hotkey chips, e.g. [Ctrl] + [Alt]  hold to talk
        chips = tk.Frame(r, bg=t["bg"]); chips.pack(pady=(14, 16))
        parts = [p.strip() for p in self.cfg.hotkey.split("+") if p.strip()]
        for i, part in enumerate(parts):
            if i:
                tk.Label(chips, text="+", font=(SERIF, 12, "bold"),
                         bg=t["bg"], fg=t["faint"]).pack(side="left", padx=5)
            chip = tk.Frame(chips, bg=t["card"], highlightbackground=t["edge"],
                            highlightthickness=1)
            chip.pack(side="left")
            tk.Label(chip, text=part.title(), font=(SERIF, 12, "bold"),
                     bg=t["card"], fg=t["ink"], padx=12, pady=5).pack()
        tk.Label(chips, text="  hold to talk", font=(SANS, 11),
                 bg=t["bg"], fg=t["sub"]).pack(side="left", padx=6)
        style = ttk.Style(r)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("AirScript.TCombobox", fieldbackground=t["card"], background=t["soft"],
                        foreground=t["ink"], bordercolor=t["edge"], arrowcolor=t["accent"],
                        lightcolor=t["card"], darkcolor=t["card"], padding=4)
        style.map("AirScript.TCombobox",
                  fieldbackground=[("readonly", t["card"])],
                  foreground=[("readonly", t["ink"])])
        # hotkey picker: preset dropdown + press-keys capture, applied live
        hk = tk.Frame(r, bg=t["bg"]); hk.pack(pady=(0, 14))
        tk.Label(hk, text="Hotkey", font=(SERIF, 12, "bold"),
                 bg=t["bg"], fg=t["sub"]).pack(side="left", padx=(0, 8))
        values = list(HOTKEY_PRESETS)
        if self.cfg.hotkey not in values:
            values.insert(0, self.cfg.hotkey)
        self.hotkey_var.set(self.cfg.hotkey)
        hk_box = ttk.Combobox(hk, textvariable=self.hotkey_var, values=values,
                              state="readonly", width=16,
                              style="AirScript.TCombobox", font=(SANS, 11))
        hk_box.pack(side="left")
        hk_box.bind("<<ComboboxSelected>>", lambda e: self._hotkey_picked())
        self._capture_btn = tk.Button(
            hk, text="Press keys\u2026" if not self._capturing else "Press keys now\u2026",
            command=self._start_capture, font=(SERIF, 12, "bold"),
            bg=t["card"], fg=t["ink"], activebackground=t["soft"],
            activeforeground=t["ink"], relief="flat", bd=0,
            highlightbackground=t["edge"], highlightthickness=1,
            padx=12, pady=5, cursor="hand2")
        self._capture_btn.pack(side="left", padx=(10, 0))
        # settings card with gold toggle switches
        card = tk.Frame(r, bg=t["card"], highlightbackground=t["edge"],
                        highlightthickness=1)
        card.pack(fill="x", padx=28, pady=(0, 14))
        self._toggle_row(card, "Cleanup", "Remove um / uh, fix punctuation",
                         self.cleanup)
        tk.Frame(card, bg=t["edge"], height=1).pack(fill="x", padx=18)
        self._toggle_row(card, "Restore clipboard",
                         "Put your old clipboard back after paste", self.restore)
        tk.Frame(card, bg=t["edge"], height=1).pack(fill="x", padx=18)
        self._toggle_row(card, "Dark mode", "Dark Glass Blue theme", self.dark,
                         on_flip=self._theme_changed)
        # model + actions
        row = tk.Frame(r, bg=t["bg"]); row.pack(fill="x", padx=28)
        tk.Label(row, text="Model", font=(SERIF, 12, "bold"),
                 bg=t["bg"], fg=t["sub"]).pack(side="left", padx=(0, 8))
        box = ttk.Combobox(row, textvariable=self.model_var, values=MODELS,
                           state="readonly", width=11, style="AirScript.TCombobox",
                           font=(SANS, 11))
        box.pack(side="left")
        box.bind("<<ComboboxSelected>>", lambda e: self._model_changed())
        tk.Button(row, text="Quit", command=self._quit, font=(SERIF, 12, "bold"),
                  bg=t["accent"], fg="#ffffff", activebackground=t["accent_dark"],
                  activeforeground="#ffffff", relief="flat", bd=0,
                  padx=22, pady=7, cursor="hand2").pack(side="right")
        tk.Button(row, text="Hide to tray", command=self._hide,
                  font=(SERIF, 12, "bold"), bg=t["card"], fg=t["ink"],
                  activebackground=t["soft"], activeforeground=t["ink"],
                  relief="flat", bd=0, highlightbackground=t["edge"],
                  highlightthickness=1, padx=14, pady=7,
                  cursor="hand2").pack(side="right", padx=(0, 10))
        # custom vocabulary: names/terms Whisper should prefer
        vocab = tk.Frame(r, bg=t["bg"]); vocab.pack(fill="x", padx=28, pady=(16, 0))
        tk.Label(vocab, text="Custom vocabulary", font=(SERIF, 12, "bold"),
                 bg=t["bg"], fg=t["sub"], anchor="w").pack(fill="x")
        tk.Label(vocab, text="Names and terms, comma separated — e.g. Harshal, FrameVerse911, Power Automate",
                 font=(SANS, 9), bg=t["bg"], fg=t["faint"], anchor="w",
                 wraplength=400, justify="left").pack(fill="x", pady=(2, 6))
        vocab_row = tk.Frame(vocab, bg=t["bg"]); vocab_row.pack(fill="x")
        entry = tk.Entry(vocab_row, textvariable=self.vocab_var, font=(SANS, 11),
                         bg=t["card"], fg=t["ink"], insertbackground=t["ink"],
                         relief="flat", bd=0, highlightbackground=t["edge"],
                         highlightthickness=1)
        entry.pack(side="left", fill="x", expand=True, ipady=6)
        entry.bind("<Return>", lambda e: self._vocab_saved())
        entry.bind("<FocusOut>", lambda e: self._vocab_saved(quiet=True))
        tk.Button(vocab_row, text="Save", command=self._vocab_saved,
                  font=(SERIF, 12, "bold"), bg=t["card"], fg=t["ink"],
                  activebackground=t["soft"], activeforeground=t["ink"],
                  relief="flat", bd=0, highlightbackground=t["edge"],
                  highlightthickness=1, padx=14, pady=5,
                  cursor="hand2").pack(side="left", padx=(10, 0))
        # updates: version, check/install button, optional read-only token
        # (repo is private, so GitHub needs the token to show releases)
        upd = tk.Frame(r, bg=t["bg"]); upd.pack(fill="x", padx=28, pady=(16, 0))
        tk.Label(upd, text=f"Version build-{APP_BUILD}", font=(SERIF, 12, "bold"),
                 bg=t["bg"], fg=t["sub"]).pack(side="left")
        self._update_btn = tk.Button(
            upd, text="Check for updates", command=self._update_clicked,
            font=(SERIF, 12, "bold"), bg=t["card"], fg=t["ink"],
            activebackground=t["soft"], activeforeground=t["ink"],
            relief="flat", bd=0, highlightbackground=t["edge"],
            highlightthickness=1, padx=14, pady=5, cursor="hand2")
        self._update_btn.pack(side="right")
        tok = tk.Frame(r, bg=t["bg"]); tok.pack(fill="x", padx=28, pady=(8, 0))
        tk.Entry(tok, textvariable=self.token_var, show="\u2022",
                 font=(SANS, 10), bg=t["card"], fg=t["ink"],
                 insertbackground=t["ink"], relief="flat", bd=0,
                 highlightbackground=t["edge"], highlightthickness=1
                 ).pack(side="left", fill="x", expand=True, ipady=5)
        tk.Button(tok, text="Save token", command=self._token_saved,
                  font=(SERIF, 11, "bold"), bg=t["card"], fg=t["ink"],
                  activebackground=t["soft"], activeforeground=t["ink"],
                  relief="flat", bd=0, highlightbackground=t["edge"],
                  highlightthickness=1, padx=12, pady=4,
                  cursor="hand2").pack(side="right", padx=(10, 0))
        tk.Label(r, text="Update token: fine-grained GitHub token, AirScript repo only, "
                         "Contents read-only. Stored only in config.json on this PC.",
                 font=(SANS, 9), bg=t["bg"], fg=t["faint"], wraplength=400,
                 justify="left", anchor="w").pack(fill="x", padx=28, pady=(4, 0))
        tk.Label(r, textvariable=self.status, wraplength=390,
                 font=(SANS, 10), bg=t["bg"], fg=t["sub"]).pack(pady=(16, 10), padx=28)
        r.protocol("WM_DELETE_WINDOW", self._hide)

    def _toggle_row(self, parent, title, desc, var, on_flip=None):
        row = tk.Frame(parent, bg=self.t["card"])
        row.pack(fill="x", padx=18, pady=12)
        text = tk.Frame(row, bg=self.t["card"]); text.pack(side="left", fill="x", expand=True)
        tk.Label(text, text=title, font=(SERIF, 13, "bold"),
                 bg=self.t["card"], fg=self.t["ink"], anchor="w").pack(fill="x")
        tk.Label(text, text=desc, font=(SANS, 10), wraplength=275,
                 justify="left", bg=self.t["card"], fg=self.t["faint"],
                 anchor="w").pack(fill="x")
        switch = tk.Canvas(row, width=52, height=28, bg=self.t["card"],
                           highlightthickness=0, bd=0, cursor="hand2")
        switch.pack(side="right")
        def draw():
            switch.delete("all")
            on = var.get()
            track = self.t["accent"] if on else self.t["toggle_off"]
            switch.create_oval(1, 1, 27, 27, fill=track, outline="")
            switch.create_oval(25, 1, 51, 27, fill=track, outline="")
            switch.create_rectangle(14, 1, 38, 27, fill=track, outline="")
            kx = 38 if on else 14
            switch.create_oval(kx - 10, 4, kx + 10, 24, fill="#ffffff", outline="")
        def flip(_event=None):
            var.set(not var.get())
            draw()
            if on_flip:
                on_flip()
            else:
                self._save_cfg()
        switch.bind("<Button-1>", flip)
        draw()

    def _set(self, msg):
        log.info(msg)
        self.root.after(0, self.status.set, msg)
        if self.tray:
            try: self.tray.title = f"AirScript — {msg[:60]}"
            except Exception: pass

    def _hotkey_picked(self):
        self._apply_hotkey(self.hotkey_var.get())

    def _apply_hotkey(self, hotkey):
        """Apply a new hold-combo live (no restart) and save it. Tk thread."""
        hotkey = (hotkey or "").strip().lower()
        if hotkey == self.cfg.hotkey:
            self.hotkey_var.set(hotkey)
            return
        try:
            mods, trigger = parse_hotkey(hotkey)
        except ValueError:
            self._set(f"Hotkey '{hotkey}' is not usable; keeping {self.cfg.hotkey}.")
            self.hotkey_var.set(self.cfg.hotkey)
            return
        self.cfg.hotkey = hotkey
        self.mods, self.trigger = mods, trigger
        self.combo = set(mods) | {trigger}
        self._pressed = set()
        self.hotkey_var.set(hotkey)
        self._save_cfg()
        self._build_ui()  # refresh chips + picker
        self._set(f"Hotkey set to {hotkey} \u2014 hold it, speak, release.")
        self.overlay.show_ready(hotkey)
        log.info("hotkey changed to %s", hotkey)

    def _start_capture(self):
        if self._capturing or self.recording or self.busy:
            return
        self._capturing = True
        self._capture_pressed, self._capture_peak = set(), set()
        if self._capture_btn is not None:
            try: self._capture_btn.configure(text="Press keys now\u2026")
            except tk.TclError: pass
        self._set("Press the new hotkey combo, then release. Esc cancels.")
        self._capture_timeout_id = self.root.after(10000, self._capture_timeout)

    def _capture_timeout(self):
        self._capture_timeout_id = None
        if self._capturing:
            self._finish_capture(None, "Hotkey capture timed out; keeping "
                                         f"{self.cfg.hotkey}.")

    def _finish_capture(self, hotkey, message=None):
        """End capture (Tk thread). hotkey=None means cancelled/failed."""
        self._capturing = False
        self._capture_pressed, self._capture_peak = set(), set()
        if self._capture_timeout_id:
            self.root.after_cancel(self._capture_timeout_id)
            self._capture_timeout_id = None
        if hotkey:
            self._apply_hotkey(hotkey)
        else:
            self._build_ui()  # restore button label
            if message:
                self._set(message)

    def _theme_changed(self):
        self.theme = "dark" if self.dark.get() else "light"
        self.t = THEMES[self.theme]
        self._save_cfg()
        self.overlay.set_theme(self.theme)
        self._build_ui()  # repaint window in new theme
        if self.tray:
            try: self.tray.icon = self._tray_image()
            except Exception: log.exception("tray theme update failed")
        log.info("theme=%s", self.theme)

    def _save_cfg(self):
        self.cfg.cleanup, self.cfg.restore_clipboard = self.cleanup.get(), self.restore.get()
        try:
            self.cfg.save(CONFIG_PATH)
            # theme lives in config.json too (core Config ignores unknown keys)
            with open(CONFIG_PATH, encoding="utf-8") as f:
                data = json.load(f)
            data["theme"] = self.theme
            tmp = CONFIG_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, CONFIG_PATH)
        except Exception: log.exception("config save failed")

    def _model_changed(self):
        self.cfg.model, self.model = self.model_var.get(), None
        self._save_cfg(); self._set(f"Model set to {self.cfg.model} (loads on next dictation).")

    def _vocab_saved(self, quiet=False):
        terms = normalize_vocabulary(self.vocab_var.get())
        value = ", ".join(terms)
        changed = value != getattr(self.cfg, "custom_vocabulary", "")
        self.cfg.custom_vocabulary = value
        self.vocab_var.set(value)
        if changed:
            self._save_cfg()
            log.info("custom vocabulary saved (%d terms)", len(terms))
        if not quiet:
            self._set(f"Custom vocabulary saved ({len(terms)} terms)." if terms
                      else "Custom vocabulary cleared.")

    # ---------- updates ----------
    def _token_saved(self):
        self.cfg.github_token = self.token_var.get().strip()
        self.token_var.set(self.cfg.github_token)
        self._save_cfg()
        self._set("Update token saved." if self.cfg.github_token
                  else "Update token cleared.")
        if self.cfg.github_token:
            threading.Thread(target=self._check_updates, daemon=True).start()

    def _update_clicked(self):
        if self._updating:
            return
        if self._update_info and self._update_info.get("newer"):
            threading.Thread(target=self._install_update, daemon=True).start()
        else:
            threading.Thread(target=self._check_updates, daemon=True).start()

    def _check_updates(self, silent=False):
        token = getattr(self.cfg, "github_token", "") or os.environ.get(
            "AIRSCRIPT_GITHUB_TOKEN", "")
        try:
            info = updater.check_latest(APP_BUILD, token)
        except updater.UpdateError as e:
            log.info("update check: %s", e)
            if not silent:
                self._set(str(e))
            return
        self._update_info = info
        if info["newer"]:
            self._set(f"Update available: build-{info['build']} "
                      f"(you have build-{APP_BUILD}).")
            self.root.after(0, self._refresh_update_btn)
        elif not silent:
            self._set(f"AirScript is up to date (build-{APP_BUILD}).")

    def _refresh_update_btn(self):
        if self._update_btn is not None and self._update_info:
            try:
                self._update_btn.configure(
                    text=f"Download & install build-{self._update_info['build']}")
            except tk.TclError:
                pass

    def _install_update(self):
        import tempfile
        info = self._update_info
        if not info or self.recording or self.busy:
            self._set("Finish dictating first, then update.")
            return
        self._updating = True
        token = getattr(self.cfg, "github_token", "") or os.environ.get(
            "AIRSCRIPT_GITHUB_TOKEN", "")
        try:
            self._save_cfg()  # config is preserved across the update
            work = tempfile.mkdtemp(prefix="airscript-update-")
            zip_path = os.path.join(work, updater.ASSET_NAME)
            self._set(f"Downloading build-{info['build']}...")
            updater.download_asset(
                info, token, zip_path,
                progress=lambda pct: self._set(
                    f"Downloading build-{info['build']}... {pct}%"))
            staging = updater.stage_zip(zip_path, os.path.join(work, "new"))
            backup = updater.launch_installer(BASE, staging, APP_BUILD)
            self._set(f"Installing build-{info['build']}; AirScript will "
                      f"restart. Backup: {backup}")
            log.info("update installer launched, backup=%s", backup)
            self.root.after(800, self._quit)  # script waits for exit
        except updater.UpdateError as e:
            log.exception("update failed")
            self._set(str(e))
            self._updating = False
        except Exception:
            log.exception("update failed")
            self._set("Update failed — see airscript.log. "
                      "Manual unzip-replace still works.")
            self._updating = False

    def _hide(self):
        if self.tray: self.root.withdraw()
        else: self._set("Tray unavailable; window stays open.")

    def _quit(self):
        log.info("quit")
        if self.tray:
            try: self.tray.stop()
            except Exception: pass
        self.root.destroy()

    def _tray_image(self):
        from PIL import Image, ImageDraw
        t = self.t
        img = Image.new("RGB", (64, 64), t["tray_bg"])
        d = ImageDraw.Draw(img)
        d.ellipse((8, 8, 56, 56), fill=t["tray_soft"], outline=t["tray_accent"], width=2)
        d.rounded_rectangle((27, 16, 37, 38), radius=5, fill=t["tray_accent"])
        d.arc((21, 26, 43, 48), start=0, end=180, fill=t["tray_accent"], width=3)
        d.line((32, 48, 32, 53), fill=t["tray_accent"], width=3)
        return img

    def _start_tray(self):
        try:
            import pystray
            menu = pystray.Menu(
                pystray.MenuItem("Show AirScript", lambda: self.root.after(0, self.root.deiconify), default=True),
                pystray.MenuItem("Quit", lambda: self.root.after(0, self._quit)))
            self.tray = pystray.Icon("AirScript", self._tray_image(), "AirScript", menu)
            threading.Thread(target=self.tray.run, daemon=True).start()
        except Exception:
            log.exception("tray unavailable, window-only mode")
            self.tray = None

    # ---------- hotkey / recording ----------
    def _hotkey_listener(self):
        try:
            import keyboard
        except Exception:
            log.exception("keyboard module missing"); self._set("Error: 'keyboard' not installed. Run install.bat."); return
        # Whole combo must be held, in ANY press order (ctrl+alt or alt+ctrl);
        # releasing ANY combo key stops. self.combo is read live so the
        # in-app hotkey picker takes effect without a restart.
        def on_event(e):
            name = _norm_key(e.name)
            if self._capturing:
                self._capture_event(name, e.event_type)
                return
            if name not in self.combo:
                return
            if e.event_type == "down":
                self._pressed.add(name)
                if self.combo <= self._pressed and not self.recording and not self.busy:
                    self._start_recording()
            elif e.event_type == "up":
                self._pressed.discard(name)
                if self.recording:
                    self._stop_recording()
        try:
            keyboard.hook(on_event); keyboard.wait()
        except Exception:
            log.exception("hotkey listener failed"); self._set("Hotkey error — see airscript.log")

    def _capture_event(self, name, event_type):
        """Keyboard thread: collect the combo being pressed for the picker.
        Finalises on first key release once a valid combo was held."""
        if name == "esc" and event_type == "down":
            self.root.after(0, self._finish_capture, None,
                            f"Hotkey unchanged ({self.cfg.hotkey}).")
            return
        if event_type == "down":
            self._capture_pressed.add(name)
            if len(self._capture_pressed) > len(self._capture_peak):
                self._capture_peak = set(self._capture_pressed)
        elif event_type == "up":
            self._capture_pressed.discard(name)
            hotkey = _canonical_hotkey(self._capture_peak)
            if hotkey:
                self.root.after(0, self._finish_capture, hotkey)
            elif not self._capture_pressed:
                # released everything without a valid combo: keep waiting
                self._capture_peak = set()
                self._set("That combo will not work \u2014 hold 2+ keys "
                          "including Ctrl/Alt/Shift, or press Esc.")

    def _start_recording(self):
        self.recording, self.frames = True, []
        self.overlay.show_listening()
        self._set("● Recording... release to transcribe")
        threading.Thread(target=self._record, daemon=True).start()

    def _record(self):
        try:
            import sounddevice as sd
            def cb(indata, frames, t, status):
                if status: log.warning("audio status: %s", status)
                if self.recording: self.frames.append(indata.copy())
            with sd.InputStream(samplerate=self.cfg.sample_rate, channels=1,
                                dtype="float32", callback=cb):
                while self.recording: sd.sleep(50)
        except Exception:
            log.exception("recording failed"); self.recording = False
            self.overlay.hide()
            self._set("Microphone error — check mic permission, see airscript.log")

    def _stop_recording(self):
        self.recording = False
        self.overlay.show_transcribing()
        threading.Thread(target=self._transcribe, daemon=True).start()

    # ---------- transcribe / paste ----------
    def _load_model(self):
        if self.model is None:
            self.overlay.show_transcribing("Loading model...")
            self._set(f"Loading Whisper {self.cfg.model} (first run downloads model)...")
            from faster_whisper import WhisperModel
            self.model = WhisperModel(self.cfg.model, device="cpu", compute_type="int8")
        return self.model

    def _transcribe(self):
        self.busy = True
        try:
            if not self.frames:
                self._set("No audio captured."); return
            import numpy as np
            audio = np.concatenate(self.frames).flatten().astype(np.float32)
            if len(audio) < self.cfg.sample_rate * self.cfg.min_seconds:
                self._set("Too short, try again."); return
            trimmed = trim_silence(audio, self.cfg.sample_rate)
            if len(trimmed) < len(audio):
                log.info("silence trim %.2fs -> %.2fs",
                         len(audio) / self.cfg.sample_rate,
                         len(trimmed) / self.cfg.sample_rate)
            audio = trimmed
            self.overlay.show_transcribing()
            self._set("Transcribing locally...")
            model = self._load_model()
            # hotwords only when this faster-whisper build supports it;
            # initial_prompt carries the vocabulary either way.
            import inspect
            supports_hotwords = "hotwords" in inspect.signature(model.transcribe).parameters
            options = transcribe_options(
                getattr(self.cfg, "custom_vocabulary", ""), supports_hotwords)
            segments, _ = model.transcribe(audio, **options)
            text = " ".join(s.text.strip() for s in segments).strip()
            if self.cleanup.get(): text = clean_text(text)
            if not text:
                self._set("Heard nothing, try again."); return
            self._paste(text)
            self._set(f"Pasted: {text[:80]}")
        except Exception:
            log.exception("transcribe/paste failed")
            self._set("Error — see airscript.log")
        finally:
            self.frames, self.busy = [], False
            self.overlay.hide()

    def _paste(self, text):
        import pyperclip, keyboard
        old = None
        if self.restore.get():
            try: old = pyperclip.paste()
            except Exception: old = None
        pyperclip.copy(text + " ")
        time.sleep(0.05)
        keyboard.send("ctrl+v")
        if old is not None:
            time.sleep(0.35)  # let target app read clipboard before restoring
            try: pyperclip.copy(old)
            except Exception: log.exception("clipboard restore failed")

def main():
    global SERIF
    if not _acquire_single_instance():
        return
    cfg = Config.load(CONFIG_PATH)
    if not os.path.exists(CONFIG_PATH):
        try: cfg.save(CONFIG_PATH)
        except Exception: log.exception("could not write default config")
    _register_bundled_fonts()
    root = tk.Tk(); root.title("AirScript"); root.geometry("460x940")
    try:
        from tkinter import font as tkfont
        if "Lora" not in tkfont.families(root):
            SERIF = "Georgia"
    except Exception:
        pass
    root.minsize(440, 900)
    Dictation(root, cfg); root.mainloop()

if __name__ == "__main__":
    main()
