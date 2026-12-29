"""AirScript: hold hotkey, speak, release -> text pasted at cursor.
Windows, offline, faster-whisper (small default), English.
Config: config.json beside this file. Log: airscript.log beside this file.
"""
import json, logging, math, os, queue, sys, threading, time, tkinter as tk
from tkinter import ttk

from core import Config, clean_text, parse_hotkey, MODELS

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
SERIF = "Georgia"
SANS = "Segoe UI"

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


class Overlay:
    """Always-on-top floating pill, bottom-centre. White/gold: shows Ready
    on start, pulsing gold dot + waveform + timer + Listening... while the
    hotkey is held, Transcribing... while Whisper runs, then hides.
    All methods are safe to call from worker threads (marshalled to Tk)."""

    W, H = 400, 64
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
            pass                               # non-Windows: dark pill still shows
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
        self.ring = self.canvas.create_oval(18, cy - 16, 50, cy + 16,
                                            outline=self.t["pill_edge"], width=1)
        self.dot = self.canvas.create_oval(0, 0, 0, 0, fill=self.t["accent"], outline="")
        self.label = self.canvas.create_text(
            62, cy, anchor="w", fill=self.t["pill_text"],
            font=(SERIF, 14, "bold"), text="")
        # gold waveform bars + elapsed timer, Listening only (preview B)
        self.bars = [self.canvas.create_line(232 + i * 9, cy, 232 + i * 9, cy,
                                             fill=self.t["accent"], width=3, capstyle="round",
                                             state="hidden")
                     for i in range(12)]
        self.timer = self.canvas.create_text(
            self.W - 24, cy, anchor="e", fill=self.t["sub"],
            font=(SANS, 12, "bold"), text="", state="hidden")
        win.withdraw()

    def _draw_pill(self):
        c, w, h, r, t = self.canvas, self.W, self.H, self.H // 2, self.t
        self._pill_items = [
            c.create_oval(1, 1, h - 1, h - 1, fill=t["pill_bg"], outline=t["pill_edge"], width=1),
            c.create_oval(w - h + 1, 1, w - 1, h - 1, fill=t["pill_bg"], outline=t["pill_edge"], width=1),
            c.create_rectangle(r, 1, w - r, h - 1, fill=t["pill_bg"], outline=""),
            c.create_line(r, 1, w - r, 1, fill=t["pill_edge"]),
            c.create_line(r, h - 1, w - r, h - 1, fill=t["pill_edge"]),
        ]
        for item in self._pill_items:
            c.tag_lower(item)

    def set_theme(self, theme):
        """Switch pill colours live (Tk thread)."""
        self.theme = theme if theme in THEMES else "light"
        self.t = THEMES[self.theme]
        for item in getattr(self, "_pill_items", []):
            self.canvas.delete(item)
        self._draw_pill()
        self.canvas.itemconfigure(self.ring, outline=self.t["pill_edge"])
        self.canvas.itemconfigure(self.dot, fill=self.t["accent"])
        self.canvas.itemconfigure(self.label, fill=self.t["pill_text"])
        for bar in self.bars:
            self.canvas.itemconfigure(bar, fill=self.t["accent"])
        self.canvas.itemconfigure(self.timer, fill=self.t["sub"])

    # ---- public, thread-safe ----
    def show_ready(self, hotkey):
        self.root.after(0, self._show, "ready", f"AirScript ready — hold {hotkey}", 2500)

    def show_listening(self):
        self.root.after(0, self._show, "listening", "Listening...", None)

    def show_transcribing(self, text="Transcribing..."):
        self.root.after(0, self._show, "transcribing", text, None)

    def hide(self):
        self.root.after(0, self._hide)

    # ---- Tk thread only ----
    def _show(self, state, text, auto_hide_ms):
        self.state = state
        self._base_text = text.rstrip(".")
        self._started = time.monotonic()
        self.canvas.itemconfigure(self.label, text=text)
        listening = state == "listening"
        for bar in self.bars:
            self.canvas.itemconfigure(bar, state="normal" if listening else "hidden")
        self.canvas.itemconfigure(self.timer, text="0:00" if listening else "",
                                  state="normal" if listening else "hidden")
        if self._hide_id:
            self.root.after_cancel(self._hide_id)
            self._hide_id = None
        self.win.deiconify()
        self.win.lift()
        self.win.attributes("-topmost", True)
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
        pulse = (math.sin(self._phase) + 1) / 2          # 0..1
        cx, cy = 34, self.H // 2
        if self.state == "listening":
            r = 7 + 3 * pulse                            # pulsing gold dot
            fill = self.t["accent"] if pulse > 0.5 else self.t["accent_dark"]
            for i, bar in enumerate(self.bars):          # animated waveform
                amp = 4 + 9 * abs(math.sin(self._phase * 1.6 + i * 0.7))
                x = 232 + i * 9
                self.canvas.coords(bar, x, cy - amp, x, cy + amp)
            secs = int(time.monotonic() - self._started)
            self.canvas.itemconfigure(self.timer, text=f"{secs // 60}:{secs % 60:02d}")
        elif self.state == "transcribing":
            r = 7 + 3 * pulse                            # pulsing amber-gold dot
            fill = self.t["transcribing"]
            dots = "." * (1 + int(self._phase / 2) % 3)  # animated ellipsis
            self.canvas.itemconfigure(self.label, text=self._base_text + dots)
        else:                                            # ready
            r, fill = 8, self.t["accent"]
        self.canvas.coords(self.dot, cx - r, cy - r, cx + r, cy + r)
        self.canvas.itemconfigure(self.dot, fill=fill)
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
        self.tray = None
        self.overlay = Overlay(root, self.theme)
        self._build_ui()
        self.overlay.show_ready(cfg.hotkey)  # visible proof it is running
        self._start_tray()
        threading.Thread(target=self._hotkey_listener, daemon=True).start()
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
        tk.Label(r, text="AirScript", font=(SERIF, 30, "bold"),
                 bg=t["bg"], fg=t["ink"]).pack(pady=(2, 2))
        tk.Label(r, text="Offline dictation  —  hold, speak, release",
                 font=(SANS, 11), bg=t["bg"], fg=t["sub"]).pack()
        # hotkey chips, e.g. [Ctrl] + [Alt]  hold to talk
        chips = tk.Frame(r, bg=t["bg"]); chips.pack(pady=(14, 16))
        parts = [p.strip() for p in self.cfg.hotkey.split("+") if p.strip()]
        for i, part in enumerate(parts):
            if i:
                tk.Label(chips, text="+", font=(SANS, 11, "bold"),
                         bg=t["bg"], fg=t["faint"]).pack(side="left", padx=5)
            chip = tk.Frame(chips, bg=t["card"], highlightbackground=t["edge"],
                            highlightthickness=1)
            chip.pack(side="left")
            tk.Label(chip, text=part.title(), font=(SANS, 11, "bold"),
                     bg=t["card"], fg=t["ink"], padx=12, pady=5).pack()
        tk.Label(chips, text="  hold to talk", font=(SANS, 11),
                 bg=t["bg"], fg=t["sub"]).pack(side="left", padx=6)
        # settings card with gold toggle switches
        card = tk.Frame(r, bg=t["card"], highlightbackground=t["edge"],
                        highlightthickness=1)
        card.pack(fill="x", padx=34, pady=(0, 14))
        self._toggle_row(card, "Cleanup", "Remove um / uh, fix punctuation",
                         self.cleanup)
        tk.Frame(card, bg=t["edge"], height=1).pack(fill="x", padx=18)
        self._toggle_row(card, "Restore clipboard",
                         "Put your old clipboard back after paste", self.restore)
        tk.Frame(card, bg=t["edge"], height=1).pack(fill="x", padx=18)
        self._toggle_row(card, "Dark mode", "Dark Glass Blue theme", self.dark,
                         on_flip=self._theme_changed)
        # model + actions
        row = tk.Frame(r, bg=t["bg"]); row.pack(fill="x", padx=34)
        tk.Label(row, text="Model", font=(SANS, 11, "bold"),
                 bg=t["bg"], fg=t["sub"]).pack(side="left", padx=(0, 8))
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
        box = ttk.Combobox(row, textvariable=self.model_var, values=MODELS,
                           state="readonly", width=11, style="AirScript.TCombobox",
                           font=(SANS, 11))
        box.pack(side="left")
        box.bind("<<ComboboxSelected>>", lambda e: self._model_changed())
        tk.Button(row, text="Quit", command=self._quit, font=(SANS, 11, "bold"),
                  bg=t["accent"], fg="#ffffff", activebackground=t["accent_dark"],
                  activeforeground="#ffffff", relief="flat", bd=0,
                  padx=22, pady=7, cursor="hand2").pack(side="right")
        tk.Button(row, text="Hide to tray", command=self._hide,
                  font=(SANS, 11, "bold"), bg=t["card"], fg=t["ink"],
                  activebackground=t["soft"], activeforeground=t["ink"],
                  relief="flat", bd=0, highlightbackground=t["edge"],
                  highlightthickness=1, padx=14, pady=7,
                  cursor="hand2").pack(side="right", padx=(0, 10))
        tk.Label(r, textvariable=self.status, wraplength=390,
                 font=(SANS, 10), bg=t["bg"], fg=t["sub"]).pack(pady=(16, 10), padx=34)
        r.protocol("WM_DELETE_WINDOW", self._hide)

    def _toggle_row(self, parent, title, desc, var, on_flip=None):
        row = tk.Frame(parent, bg=self.t["card"])
        row.pack(fill="x", padx=18, pady=12)
        text = tk.Frame(row, bg=self.t["card"]); text.pack(side="left", fill="x", expand=True)
        tk.Label(text, text=title, font=(SANS, 12, "bold"),
                 bg=self.t["card"], fg=self.t["ink"], anchor="w").pack(fill="x")
        tk.Label(text, text=desc, font=(SANS, 10),
                 bg=self.t["card"], fg=self.t["faint"], anchor="w").pack(fill="x")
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
        # releasing ANY combo key stops. Track pressed keys ourselves instead
        # of trigger-only checks, which missed alt-then-ctrl entirely.
        combo = set(self.mods) | {self.trigger}
        pressed = set()
        def on_event(e):
            name = _norm_key(e.name)
            if name not in combo:
                return
            if e.event_type == "down":
                pressed.add(name)
                if combo <= pressed and not self.recording and not self.busy:
                    self._start_recording()
            elif e.event_type == "up":
                pressed.discard(name)
                if self.recording:
                    self._stop_recording()
        try:
            keyboard.hook(on_event); keyboard.wait()
        except Exception:
            log.exception("hotkey listener failed"); self._set("Hotkey error — see airscript.log")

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
            self.overlay.show_transcribing()
            self._set("Transcribing locally...")
            segments, _ = self._load_model().transcribe(
                audio, language=self.cfg.language or None, vad_filter=True)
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
    cfg = Config.load(CONFIG_PATH)
    if not os.path.exists(CONFIG_PATH):
        try: cfg.save(CONFIG_PATH)
        except Exception: log.exception("could not write default config")
    root = tk.Tk(); root.title("AirScript"); root.geometry("460x650")
    root.minsize(440, 620)
    Dictation(root, cfg); root.mainloop()

if __name__ == "__main__":
    main()
