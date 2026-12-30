"""AirScript: hold hotkey, speak, release -> text pasted at cursor.
Windows, offline, faster-whisper (small default), English.
Config: config.json beside this file. Log: airscript.log beside this file.
"""
import json, logging, math, os, queue, sys, threading, time, tkinter as tk
from tkinter import ttk, font as tkfont

from core import (APP_BUILD, APP_VERSION, Config, MODEL_FILES,
                  add_vocabulary_terms, apply_symbol_commands,
                  clean_text, fix_grammar, download_percent, downloaded_model_path,
                  format_bytes, is_model_downloaded, local_model_dir,
                  model_from_label, model_label, model_repo_id,
                  dropdown_toggle_action, mic_level_amplitude,
                  normalize_vocabulary, parse_hotkey,
                  pill_position, ribbon_points,
                  transcribe_options, trim_silence, version_label,
                  MODELS, MODEL_LABELS)
import updater

BASE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
CONFIG_PATH = os.path.join(BASE, "config.json")
LOG_PATH = os.path.join(BASE, "airscript.log")

logging.basicConfig(filename=LOG_PATH, level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("airscript")

# Themes: light White/Gold (default, preview B), dark Dark Glass Blue (preview C)
THEMES = {
    "light": dict(bg="#fffdf8", card="#faf6ec", edge="#decdaa", ink="#2b2620",
                  sub="#7a6e5c", faint="#b0a28a", accent="#b08d2a",
                  accent_dark="#96741f", soft="#f4eacd", pill_edge="#d6be82",
                  pill_bg="#fffdf8", pill_text="#2b2620", toggle_off="#d8cebc",
                  ribbon="#e59a00", ribbon_echo="#ffd166",
                  ribbon_shadow="#9a6a00", glass_bg="#ffffff",
                  glass_sheen="#ffffff", glass_shade="#b98f2e",
                  glass_edge="#b08d2a", glass_alpha=0.58,
                  transcribing="#c98a1b", tray_bg=(255,253,248),
                  tray_soft=(244,234,205), tray_accent=(176,141,42)),
    "dark": dict(bg="#0b1220", card="#121e33", edge="#24365a", ink="#eaf2ff",
                 sub="#a9bcd8", faint="#7d90b3", accent="#38bdf8",
                 accent_dark="#0284c7", soft="#16324f", pill_edge="#2b4a73",
                 pill_bg="#0e1930", pill_text="#eaf2ff", toggle_off="#2a3d5f",
                 ribbon="#4cc9ff", ribbon_echo="#a5b4fc",
                 ribbon_shadow="#2563eb", glass_bg="#10233f",
                 glass_sheen="#bfe3ff", glass_shade="#071426",
                 glass_edge="#38bdf8", glass_alpha=0.62,
                 transcribing="#fbbf24", tray_bg=(11,18,32),
                 tray_soft=(22,50,79), tray_accent=(56,189,248)),
}
SERIF = "Lora"          # bundled (fonts_data.py), Georgia fallback in main()
SANS = "Segoe UI"
SANS_MED = "Segoe UI Semibold"  # medium weight, as in the preview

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

def _hex_rgb(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i+2], 16) for i in (0, 2, 4))

def _logo_image(theme="dark", size=256):
    """The Home mic medallion as an image (window / tray / exe icon).

    Same drawing as the Home tab logo, in the theme's colours:
    soft disc, accent ring, filled mic capsule, arc, stem and base.
    Rendered at 8x with a size-aware ring so the circle stays
    continuous (not dotted) even at 16px title-bar size.
    """
    from PIL import Image, ImageDraw
    t = THEMES[theme if theme in THEMES else "dark"]
    ss = 8
    img = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    k = size * ss / 100.0  # Home logo canvas is 100x100
    def box(x0, y0, x1, y1):
        return [x0 * k, y0 * k, x1 * k, y1 * k]
    soft = _hex_rgb(t["soft"]) + (255,)
    accent = _hex_rgb(t["accent"]) + (255,)
    # The Home ring is 1 unit on a 100-unit canvas. At title-bar size
    # (16px) that is a fraction of a pixel and downscaling breaks it
    # into dots, so icon renders use a size-aware ring: at least
    # ~1px at the final size, always one continuous circle.
    ring = max(2.0, 96.0 / size)
    stroke = max(4.0, 72.0 / size)
    inset = ring / 2
    d.ellipse(box(1, 1, 99, 99), fill=soft)
    d.ellipse(box(1 + inset, 1 + inset, 99 - inset, 99 - inset),
              outline=accent, width=max(1, round(ring * k)))
    d.rounded_rectangle(box(40, 20, 60, 56), radius=10 * k, fill=accent)
    d.arc(box(29, 34, 71, 76), start=0, end=180, fill=accent,
          width=max(1, round(stroke * k)))
    d.line(box(50, 76, 50, 88), fill=accent,
           width=max(1, round(stroke * k)))
    d.line(box(36, 88, 64, 88), fill=accent,
           width=max(1, round(stroke * k)))
    return img.resize((size, size), Image.LANCZOS)

def _apply_titlebar_theme(root, theme):
    """Match the Windows title bar to the app theme (dark in Dark mode).

    Tk has no title-bar colour API, so use DWM: immersive dark mode
    (attribute 20, 19 on older Windows 10) plus, on Windows 11, the
    caption / caption-text / border colours (35 / 36 / 34) set to the
    theme background / ink / edge. No-op off Windows; never fatal.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes
        root.update_idletasks()
        user32 = ctypes.windll.user32
        # Tk's winfo_id is the client window; its parent is the frame
        # that owns the title bar.
        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
        dwm = ctypes.windll.dwmapi
        t = THEMES[theme if theme in THEMES else "light"]
        def set_attr(attr, value):
            v = ctypes.c_int(value)
            return dwm.DwmSetWindowAttribute(
                wintypes.HWND(hwnd), ctypes.c_uint(attr),
                ctypes.byref(v), ctypes.sizeof(v))
        dark = 1 if theme == "dark" else 0
        if set_attr(20, dark) != 0:      # DWMWA_USE_IMMERSIVE_DARK_MODE
            set_attr(19, dark)           # pre-20H1 Windows 10
        def colorref(hex_value):         # COLORREF is 0x00BBGGRR
            r, g, b = _hex_rgb(hex_value)
            return (b << 16) | (g << 8) | r
        set_attr(35, colorref(t["bg"]))    # caption colour (Win 11)
        set_attr(36, colorref(t["ink"]))   # caption text colour
        set_attr(34, colorref(t["edge"]))  # border colour
        # Force the frame to repaint with the new colours now.
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                            0x0001 | 0x0002 | 0x0004 | 0x0020)
    except Exception:
        log.exception("title bar theme failed")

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
    """Always-on-top floating pill, exact bottom-centre of the work
    area: smaller clear-glass 92x24 capsule with the Flowing Ribbon
    animation only (no text/time, no side circles), both themes.
    All methods are safe to call from worker threads (marshalled to Tk)."""

    W, H = 92, 24
    _TRANSPARENT = "#010101"  # keyed out via -transparentcolor on Windows

    def __init__(self, root, theme="light"):
        self.root = root
        self.theme = theme if theme in THEMES else "light"
        self.t = THEMES[self.theme]
        self.state = None          # None (hidden) | ready | listening | transcribing
        self._phase = 0.0
        self._amplitude = 0.0      # eased toward each state's target
        self._mic_rms = 0.0        # latest real mic level (audio thread)
        self._mic_at = 0.0         # monotonic time of that level
        self._last_tick = None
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
            win.attributes("-alpha", self.t["glass_alpha"])  # clear glass
        except tk.TclError:
            pass
        win.configure(bg=self._TRANSPARENT)
        self._place_pill()                     # exact bottom-centre
        self.canvas = tk.Canvas(win, width=self.W, height=self.H,
                                bg=self._TRANSPARENT, highlightthickness=0, bd=0)
        self.canvas.pack()
        self._draw_pill()
        self._started = None
        # Flowing Ribbon (preview B): three layered strands -- a soft
        # shadow, a pale echo and the main ribbon -- all tapered to
        # the centre line at both ends. No text/time/dot/circles.
        # (phase offset, amplitude scale, line width) back-to-front.
        self._ribbon_specs = ((0.65, 0.78, 1.6),
                              (-0.55, 0.88, 2.0),
                              (0.0, 1.0, 3.4))
        self.ribbons = [
            self.canvas.create_line(
                *ribbon_points(self.W, self.H, phase_offset=offset),
                fill=self.t["ribbon"], width=width, smooth=True,
                splinesteps=24, capstyle="round", joinstyle="round")
            for offset, _scale, width in self._ribbon_specs]
        self._paint_ribbon()
        win.withdraw()

    def _work_area(self):
        """Usable primary-screen rect (left, top, right, bottom):
        Windows work area excludes the taskbar, so centring on it is
        exact even with a side taskbar. Falls back to the full screen."""
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                rect = wintypes.RECT()
                # SPI_GETWORKAREA = 0x0030
                if ctypes.windll.user32.SystemParametersInfoW(
                        0x0030, 0, ctypes.byref(rect), 0):
                    return rect.left, rect.top, rect.right, rect.bottom
            except Exception:
                log.exception("work area lookup failed; full screen")
        return (0, 0, self.win.winfo_screenwidth(),
                self.win.winfo_screenheight())

    def _place_pill(self):
        """Exact bottom-centre of the work area. Called at startup and
        on every show, so the pill can never sit left of centre after
        a resolution, scaling or taskbar change."""
        x, y = pill_position(self._work_area(), self.W, self.H)
        self.win.geometry(f"{self.W}x{self.H}{x:+d}{y:+d}")

    def _capsule_points(self, inset=1.0):
        """Capsule outline points (semicircular ends) at an inset."""
        r = self.H / 2.0 - inset
        pts = []
        for cx, start in ((self.W - self.H / 2.0, -90),
                          (self.H / 2.0, 90)):   # right cap, then left
            for a in range(start, start + 181, 3):
                rad = math.radians(a)
                pts += [cx + r * math.cos(rad),
                        self.H / 2.0 + r * math.sin(rad)]
        return pts

    def _draw_pill(self):
        # Clear glass capsule, same transparency as before (window
        # alpha in _show/set_theme): ONE single clean border line
        # only. The old inner hairline + top sheen + bottom shade
        # stacked four lines into a fuzzy/glitchy edge at 92x24, so
        # they are gone; the deeper edge colour keeps the single
        # line readable through the glass. Size, position and the
        # ribbon animation are unchanged.
        c, t = self.canvas, self.t
        item = c.create_polygon(self._capsule_points(1.0), smooth=False,
                                fill=t["glass_bg"],
                                outline=t["glass_edge"], width=1)
        self._pill_items = [item]
        c.tag_lower(item)

    def _ribbon_palette(self):
        """(shadow, echo, main) colours for the current theme/state."""
        if self.state == "transcribing":
            return ("#d97706", "#fcd34d", self.t["transcribing"])
        return (self.t["ribbon_shadow"], self.t["ribbon_echo"],
                self.t["ribbon"])

    def _paint_ribbon(self):
        for item, (offset, scale, _width), fill in zip(
                self.ribbons, self._ribbon_specs, self._ribbon_palette()):
            self.canvas.coords(item, *ribbon_points(
                self.W, self.H, phase=self._phase,
                amplitude=self._amplitude, phase_offset=offset,
                amplitude_scale=scale))
            self.canvas.itemconfigure(item, fill=fill, state="normal")

    def set_theme(self, theme):
        """Switch pill colours live (Tk thread)."""
        self.theme = theme if theme in THEMES else "light"
        self.t = THEMES[self.theme]
        for item in getattr(self, "_pill_items", []):
            self.canvas.delete(item)
        self._draw_pill()
        try:
            self.win.attributes("-alpha", self.t["glass_alpha"])
        except tk.TclError:
            pass
        self._paint_ribbon()

    # ---- public, thread-safe ----
    def set_mic_level(self, rms):
        """Audio callback thread: latest real microphone RMS."""
        self._mic_rms = float(rms or 0.0)
        self._mic_at = time.monotonic()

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
        self._mic_rms, self._mic_at = 0.0, 0.0
        self._started = time.monotonic()
        self._last_tick = self._started
        self._paint_ribbon()
        if self._hide_id:
            self.root.after_cancel(self._hide_id)
            self._hide_id = None
        self._place_pill()       # exact bottom-centre, every show
        self.win.deiconify()
        self.win.lift()
        self.win.attributes("-topmost", True)
        try:  # clear glass: keep the theme translucency pinned
            self.win.attributes("-alpha", self.t["glass_alpha"])
        except tk.TclError:
            pass
        if self._tick_id is None:
            self._tick()
        if auto_hide_ms:
            self._hide_id = self.root.after(auto_hide_ms, self._hide)

    def _hide(self):
        self.state = None
        self._amplitude = 0.0
        self._mic_rms, self._mic_at = 0.0, 0.0
        self._last_tick = None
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
        # ~30fps, timed by elapsed time (not a fixed step) so the
        # ribbon glides evenly even if a frame lands late; amplitude
        # eases toward the state's target, so ready -> listening ->
        # transcribing never jumps.
        now = time.monotonic()
        dt = 0.033 if self._last_tick is None else min(
            0.08, max(0.001, now - self._last_tick))
        self._last_tick = now
        if self.state == "listening":
            # Amplitude follows the REAL mic level: flat in pauses,
            # tall on loud words -- not a continuous fixed wave.
            # Stale/no level yet (mic just opening) stays near flat.
            speed = 7.2
            fresh = now - self._mic_at < 0.25
            target = mic_level_amplitude(self._mic_rms) if fresh else 0.5
        elif self.state == "transcribing":
            speed, target = 4.4, 4.4
        else:  # ready: gentle ribbon
            speed, target = 5.2, 3.0
        self._phase += dt * speed
        # Fast attack so loud words jump up, slower release so the
        # ribbon settles smoothly back down in pauses.
        rate = 18.0 if target > self._amplitude else 7.0
        self._amplitude += (target - self._amplitude) * (
            1.0 - math.exp(-dt * rate))
        self._paint_ribbon()
        self._tick_id = self.root.after(33, self._tick)


class Dictation:
    def __init__(self, root, cfg):
        self.root, self.cfg = root, cfg
        self.mods, self.trigger = parse_hotkey(cfg.hotkey)
        self.cleanup = tk.BooleanVar(value=cfg.cleanup)
        self.symbol_commands = tk.BooleanVar(value=getattr(cfg, 'symbol_commands', True))
        self.grammar_fix = tk.BooleanVar(value=getattr(cfg, 'grammar_fix', True))
        self.restore = tk.BooleanVar(value=cfg.restore_clipboard)
        self.model_var = tk.StringVar(value=model_label(cfg.model))
        self.theme = _load_theme()
        self.t = THEMES[self.theme]
        self.dark = tk.BooleanVar(value=self.theme == "dark")
        self.status = tk.StringVar(value="Ready")
        self.tab = "home"   # "home" (clean) | "settings" (grouped)
        self.frames, self.recording, self.model, self.busy = [], False, None, False
        self.combo = set(self.mods) | {self.trigger}
        self._pressed = set()
        self._capturing = False
        self._capture_pressed, self._capture_peak = set(), set()
        self._capture_timeout_id = None
        self._capture_btn = self._capture_text = None
        self._model_picker = self._model_picker_text = None
        self._model_popup = None
        self._model_popup_closed_at = None
        self._model_arrow = None
        self._content = None  # centred fixed-size design block
        self.home_vocab_var = tk.StringVar(value="")
        self.vocab_feedback = tk.StringVar(value="")
        self._vocab_feedback_ok = True
        self._update_info = None
        self._update_btn = self._update_btn_text = None
        self._update_status_label = None
        # Update status lives only in Settings (home-settings-v2
        # preview); kept here so it survives tab/theme rebuilds.
        self._update_status_text = ""
        self._update_status_ok = None  # True green, False accent, None sub
        self._updating = False
        self._checking_update = False
        self._model_btn = None        # Download Model button (if missing)
        self._model_state = None      # label beside it / progress text
        self._model_bar = None        # download progress bar
        self._downloading_model = None
        self.tray = None
        self._window_icon = None  # keep PhotoImage alive
        self.overlay = Overlay(root, self.theme)
        self._build_ui()
        self.overlay.show_ready(cfg.hotkey)  # visible proof it is running
        self._start_tray()
        threading.Thread(target=self._hotkey_listener, daemon=True).start()
        threading.Thread(target=self._cleanup_old_backups,
                         daemon=True).start()
        threading.Thread(target=self._check_updates,
                         kwargs={"silent": True}, daemon=True).start()
        log.info("started hotkey=%s model=%s", cfg.hotkey, cfg.model)

    # ---------- UI ----------
    # Layout is placed at the exact coordinates of the approved
    # settings-tab.png preview (710x760 design), so alignment,
    # spacing and proportions match the sample in both themes.
    # The window itself may be resized/maximised: the fixed-size
    # design block stays centred and the extra space around it is
    # plain theme background -- nothing stretches or moves.
    WIN_W, WIN_H = 710, 760

    @staticmethod
    def _rounded(canvas, x0, y0, x1, y1, r, **kw):
        """Proper rounded rectangle (arc-point polygon, no distortion)."""
        r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
        pts = []
        for cx, cy, start in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                              (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
            for a in range(start, start + 91, 6):
                rad = math.radians(a)
                pts += [cx + r * math.cos(rad), cy + r * math.sin(rad)]
        return canvas.create_polygon(pts, smooth=False, **kw)

    def _canvas(self, parent, x, y, w, h, cursor=None):
        c = tk.Canvas(parent, width=w, height=h, bg=self.t["bg"],
                      highlightthickness=0, bd=0, cursor=cursor or "")
        c.place(x=x, y=y, width=w, height=h)
        return c

    def _label(self, parent, x, y, text, font, fg, anchor="nw", bg=None,
               pady=0, height=None):
        lab = tk.Label(parent, text=text, font=font, bg=bg or self.t["bg"],
                       fg=fg, bd=0, padx=0, pady=pady)
        if height is not None:
            # Explicit taller box: text centres inside it, so serif
            # descenders (the 'g' in Settings) get real room above
            # and below instead of being clipped by the tight
            # font-metrics box Tk computes at pady=0.
            lab.place(x=x, y=y, anchor=anchor, height=height)
        else:
            lab.place(x=x, y=y, anchor=anchor)
        return lab

    def _rounded_button(self, parent, x, y, w, h, r, text, font,
                        fill, outline, fg, command):
        c = self._canvas(parent, x, y, w, h, cursor="hand2")
        self._rounded(c, 1, 1, w - 1, h - 1, r, fill=fill, outline=outline,
                      width=1)
        tid = c.create_text(w / 2, h / 2, text=text, font=font, fill=fg)
        c.bind("<Button-1>", lambda e: command())
        return c, tid

    @staticmethod
    def _spaced_width(text, font, spacing=3):
        f = tkfont.Font(font=font)
        return sum(f.measure(ch) for ch in text) + spacing * (len(text) - 1)

    def _spaced_text_right(self, canvas, right_x, cy, text, font, fill,
                           spacing=3):
        """Letter-spaced text ending exactly at right_x (never clipped
        or overlapping); returns (x0, x1) actually drawn."""
        f = tkfont.Font(font=font)
        width = self._spaced_width(text, font, spacing)
        x = right_x - width
        for ch in text:
            canvas.create_text(x, cy, text=ch, font=font, fill=fill,
                               anchor="w")
            x += f.measure(ch) + spacing
        return right_x - width, right_x

    def _show_tab(self, tab):
        if tab == self.tab:
            return
        if self._capturing:  # leaving Home cancels shortcut capture
            self._capturing = False
            self._capture_pressed, self._capture_peak = set(), set()
            if self._capture_timeout_id:
                self.root.after_cancel(self._capture_timeout_id)
                self._capture_timeout_id = None
        self.tab = tab
        self._build_ui()

    def _close_model_popup(self):
        popup = getattr(self, "_model_popup", None)
        self._model_popup = None
        if popup is not None:
            self._model_popup_closed_at = time.monotonic()
            self._set_model_arrow(open_=False)
            try:
                popup.destroy()
            except tk.TclError:
                pass

    def _set_model_arrow(self, open_):
        """Dropdown triangle points up while open, down while closed."""
        picker, arrow = self._model_picker, self._model_arrow
        if picker is None or arrow is None:
            return
        try:
            picker.coords(arrow, 580, 32, 596, 32, 588, 20) if open_ \
                else picker.coords(arrow, 580, 20, 596, 20, 588, 32)
        except tk.TclError:
            pass

    def _toggle_model_popup(self):
        """Picker click toggles: open -> close, closed -> open. The
        focus-out guard stops the click that closed it (focus steal)
        from immediately reopening it."""
        closed_at = self._model_popup_closed_at
        since = None if closed_at is None else time.monotonic() - closed_at
        action = dropdown_toggle_action(self._model_popup is not None,
                                        since)
        if action == "close":
            self._close_model_popup()
        elif action == "open":
            self._open_model_popup()
        # "ignore": that click already closed it via focus-out.

    def _build_ui(self):
        r = self.root
        self._close_model_popup()
        for child in r.winfo_children():
            if child is not self.overlay.win:  # keep floating pill alive
                child.destroy()
        # Widgets below are recreated per tab/theme; drop stale refs so
        # background progress/update callbacks never touch destroyed ones.
        self._capture_btn = self._capture_text = None
        self._update_btn = self._update_btn_text = None
        self._update_status_label = None
        self._model_btn = self._model_state = self._model_bar = None
        self._model_picker = self._model_picker_text = None
        self._model_arrow = None
        self._vocab_feedback_label = None
        t = self.t
        r.configure(bg=t["bg"])
        # Fixed 710x760 design block, centred in whatever size the
        # window currently is. Deliberately no r.geometry() here:
        # rebuilding (tab/theme switch) must never snap a resized or
        # maximised window back to the design size.
        content = tk.Frame(r, width=self.WIN_W, height=self.WIN_H,
                           bg=t["bg"], bd=0, highlightthickness=0)
        content.place(relx=0.5, rely=0.5, anchor="center",
                      width=self.WIN_W, height=self.WIN_H)
        self._content = content
        # A resize/move would leave the model popup floating away
        # from its picker, so close it when the window changes.
        r.bind("<Configure>", lambda e: self._close_model_popup()
               if e.widget is r else None)
        # ---- Top bar (preview: tabs left, LIGHT/DARK right) ----
        top = self._canvas(content, 0, 0, self.WIN_W, 92)
        self._rounded(top, 28, 24, 248, 68, 22, fill=t["card"],
                      outline=t["edge"], width=1)
        ax0 = 32 if self.tab == "home" else 138
        self._rounded(top, ax0, 28, ax0 + 102, 64, 18, fill=t["bg"],
                      outline=t["edge"], width=1)
        top.create_text(83, 46, text="Home", font=(SANS_MED, 12),
                        fill=t["ink"] if self.tab == "home" else t["sub"])
        top.create_text(189, 46, text="Settings", font=(SANS_MED, 12),
                        fill=t["ink"] if self.tab == "settings" else t["sub"])
        # LIGHT / DARK: measured letter-spaced words, right edge aligned
        # to the divider end (x=682); underline = selected word's width.
        _dark = self.dark.get()
        _font = (SANS_MED, 10)
        dark_x0, dark_x1 = self._spaced_text_right(
            top, 682, 46, "DARK", _font,
            t["ink"] if _dark else t["faint"])
        light_x0, light_x1 = self._spaced_text_right(
            top, dark_x0 - 30, 46, "LIGHT", _font,
            t["faint"] if _dark else t["ink"])
        _ux0, _ux1 = (dark_x0, dark_x1) if _dark else (light_x0, light_x1)
        top.create_line(_ux0, 58, _ux1, 58, fill=t["accent"], width=2)
        top.create_line(28, 86, 682, 86, fill=t["edge"], width=1)
        self._theme_bounds = (light_x0, dark_x0)
        def _top_click(event):
            if 24 <= event.y <= 68 and 28 <= event.x <= 248:
                self._show_tab("home" if event.x < 138 else "settings")
            elif 24 <= event.y <= 68 and event.x >= light_x0 - 10:
                want_dark = event.x >= (light_x1 + dark_x0) / 2
                if want_dark != self.dark.get():
                    self.dark.set(want_dark); self._theme_changed()
        top.bind("<Button-1>", _top_click)
        top.bind("<Motion>", lambda e: top.configure(
            cursor="hand2" if (24 <= e.y <= 68 and
                               (28 <= e.x <= 248 or e.x >= light_x0 - 10))
            else ""))
        style = ttk.Style(r)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("AirScript.Horizontal.TProgressbar",
                        troughcolor=t["soft"], background=t["accent"],
                        bordercolor=t["edge"], lightcolor=t["accent"],
                        darkcolor=t["accent"], thickness=14)
        if self.tab == "settings":
            self._build_settings(content, t)
        else:
            self._build_home(content, t)
        r.protocol("WM_DELETE_WINDOW", self._hide)
        self._apply_window_chrome()

    def _apply_window_chrome(self):
        """Title bar + window icon follow the theme.

        Window icon (title bar top-left, taskbar, Alt-Tab) is the same
        mic medallion as the Home tab, recoloured per theme; the
        Windows title bar itself goes dark in Dark mode instead of
        staying white. Called on every UI rebuild (start, tab and
        theme switch), so it can never drift from the theme.
        """
        try:
            from PIL import ImageTk
            # Hand Windows every size it needs, each rendered with
            # its own continuous ring, instead of letting it shrink
            # one 256px image down to a dotted 16px title-bar icon.
            self._window_icon = [
                ImageTk.PhotoImage(_logo_image(self.theme, n))
                for n in (16, 24, 32, 48, 64, 128, 256)]
            self.root.iconphoto(True, *self._window_icon)
        except Exception:
            log.exception("window icon failed")
        _apply_titlebar_theme(self.root, self.theme)
        # DWM can ignore the change if the frame is not mapped yet
        # (first build); re-apply once Tk is idle / window is shown.
        try:
            self.root.after_idle(
                lambda: _apply_titlebar_theme(self.root, self.theme))
        except Exception:
            pass

    def _build_home(self, r, t):
        """Home (home-settings-v2 preview, content shifted down
        10px for balanced spacing below the top divider):
        dictation + Custom
        Vocabulary quick-add card lower down, with clear breathing
        room around the green-dot Ready status. No Version / Check
        for Updates footer here -- that lives only in Settings.
        Saved vocabulary words are NOT listed here."""
        cx = self.WIN_W // 2
        # Mic medallion: centre (355, 180), radius 56 (preview).
        logo = self._canvas(r, cx - 56, 124, 112, 112)
        logo.create_oval(1, 1, 111, 111, fill=t["soft"],
                         outline=t["accent"], width=1)
        self._rounded(logo, 44, 22, 68, 62, 12, fill=t["accent"],
                      outline="")
        logo.create_arc(32, 38, 80, 86, start=180, extent=180,
                        style="arc", outline=t["accent"], width=4)
        logo.create_line(56, 86, 56, 100, fill=t["accent"], width=4)
        logo.create_line(41, 100, 71, 100, fill=t["accent"], width=4)
        self._label(r, cx, 242, "AirScript", (SERIF, 36, "bold"),
                    t["ink"], anchor="n", pady=8)
        self._label(r, cx, 316, "Offline dictation \u2014 hold, speak, release",
                    (SANS, 13), t["sub"], anchor="n")
        # Hotkey chips row at y=354..400 ([Ctrl] + [Win] hold to talk).
        chips = self._canvas(r, 0, 354, self.WIN_W, 46)
        parts = [p.strip() for p in self.cfg.hotkey.split("+") if p.strip()]
        f = tkfont.Font(font=(SANS_MED, 13))
        widths = [max(74, f.measure(p.title()) + 34) for p in parts]
        hold_w = tkfont.Font(font=(SANS, 12)).measure("hold to talk")
        total = sum(widths) + 30 * max(0, len(parts) - 1) + 14 + hold_w
        # Whole row (chips + "+" + "hold to talk") centred exactly
        # on the window's central vertical line (x = cx = 355).
        x = cx - total / 2
        for i, (part, w) in enumerate(zip(parts, widths)):
            if i:
                chips.create_text(x - 15, 23, text="+", font=(SANS, 13),
                                  fill=t["sub"])
            self._rounded(chips, x, 0, x + w, 46, 10, fill=t["card"],
                          outline=t["edge"], width=1)
            chips.create_text(x + w / 2, 23, text=part.title(),
                              font=(SANS_MED, 13), fill=t["ink"])
            x += w + 30
        chips.create_text(x - 30 + 14, 23, text="hold to talk",
                          font=(SANS, 12), fill=t["sub"], anchor="w")
        # Record Shortcut: rounded outline button, 220x48 at y=418.
        self._capture_btn, self._capture_text = self._rounded_button(
            r, cx - 110, 418, 220, 48, 12,
            "Press Keys Now\u2026" if self._capturing else "Record Shortcut",
            (SANS_MED, 13), t["bg"], t["accent"], t["accent_dark"],
            self._start_capture)
        # Status: green dot + message, centred as one group at y=502,
        # with clear space above (Record ends 466) and below (card 538).
        srow = tk.Frame(r, bg=t["bg"], bd=0)
        srow.place(x=cx, y=502, anchor="center")
        dot = tk.Canvas(srow, width=12, height=12, bg=t["bg"],
                        highlightthickness=0, bd=0)
        dot.create_oval(1, 1, 11, 11, fill="#5aa05a", outline="")
        dot.pack(side="left", padx=(0, 8))
        tk.Label(srow, textvariable=self.status, wraplength=520,
                 font=(SANS, 12), bg=t["bg"], fg=t["sub"], bd=0,
                 padx=0, pady=0).pack(side="left")
        # Custom Vocabulary card (48..662 x 538..722, preview size,
        # moved down): title, hint, input + Add, confirmation line.
        # No saved-word list.
        card = self._canvas(r, 48, 538, 614, 184)
        self._rounded(card, 1, 1, 613, 183, 16, fill=t["card"],
                      outline=t["edge"], width=1)
        # Headings centred on the window's central line (vocab-centred
        # preview), like the rest of Home.
        self._label(r, cx, 552, "Custom Vocabulary",
                    (SERIF, 16, "bold"), t["ink"], anchor="n",
                    bg=t["card"], pady=4)
        self._label(r, cx, 586,
                    "Names and terms AirScript should recognise",
                    (SANS, 11), t["sub"], anchor="n", bg=t["card"])
        entry_bg = self._canvas(r, 76, 620, 458, 44)
        entry_bg.configure(bg=t["card"])
        self._rounded(entry_bg, 1, 1, 457, 43, 10, fill=t["bg"],
                      outline=t["edge"], width=1)
        placeholder = "Type a word \u2014 e.g. AirScript"
        entry = tk.Entry(r, textvariable=self.home_vocab_var,
                         font=(SANS, 12), bg=t["bg"], fg=t["ink"],
                         insertbackground=t["ink"], relief="flat", bd=0,
                         highlightthickness=0)
        entry.place(x=94, y=630, width=422, height=24)
        if not self.home_vocab_var.get():
            self.home_vocab_var.set(placeholder)
            entry.configure(fg=t["faint"])
        def _vocab_focus_in(_e):
            if self.home_vocab_var.get() == placeholder:
                self.home_vocab_var.set("")
                entry.configure(fg=t["ink"])
        def _vocab_focus_out(_e):
            if not self.home_vocab_var.get().strip():
                self.home_vocab_var.set(placeholder)
                entry.configure(fg=t["faint"])
        entry.bind("<FocusIn>", _vocab_focus_in)
        entry.bind("<FocusOut>", _vocab_focus_out)
        entry.bind("<Return>", lambda e: self._home_vocab_add())
        self._rounded_button(r, 550, 620, 84, 44, 10, "Add",
                             (SANS_MED, 12), t["accent"], t["accent"],
                             "#ffffff", self._home_vocab_add)
        self._vocab_feedback_label = tk.Label(
            r, textvariable=self.vocab_feedback, font=(SANS_MED, 11),
            bg=t["card"], fg="#4c8a4c" if self._vocab_feedback_ok
            else t["accent_dark"], bd=0, padx=0, pady=0)
        self._vocab_feedback_label.place(x=cx, y=679, anchor="n")
        # No footer on Home: Version + updates are in Settings only.

    def _build_updates_section(self, r, t):
        """Settings updates section (settings-spacing preview):
        divider at y=584, then Version at 602, update status at
        628 (up to date / update available, shown right here after
        clicking) and the 220x48 Check for Updates button at
        y=660..708 -- which becomes Download & Install when a
        newer version exists -- all centred as one stack."""
        cx = self.WIN_W // 2
        line = self._canvas(r, 0, 584, self.WIN_W, 2)
        line.create_line(48, 1, 662, 1, fill=t["edge"], width=1)
        self._label(r, cx, 602, f"Version {APP_VERSION}",
                    (SANS, 11), t["sub"], anchor="n")
        self._update_status_label = tk.Label(
            r, text=self._update_status_text, font=(SANS_MED, 11),
            bg=t["bg"], fg=self._update_status_fg(t), bd=0, padx=0,
            pady=0, wraplength=614, justify="center", anchor="n")
        self._update_status_label.place(x=cx, y=628, anchor="n")
        self._update_btn, self._update_btn_text = self._rounded_button(
            r, cx - 110, 660, 220, 48, 12, self._update_btn_label(),
            (SANS_MED, 12), t["bg"], t["accent"], t["accent_dark"],
            self._update_clicked)

    def _update_status_fg(self, t=None):
        t = t or self.t
        if self._update_status_ok:
            return "#7ee2a0" if self.theme == "dark" else "#528c4c"
        if self._update_status_ok is False:
            return t["accent_dark"]
        return t["sub"]

    def _update_btn_label(self):
        # Preview button text; the version itself is in the status
        # line ("Update available: 2026.06") beside it.
        if self._update_info and self._update_info.get("newer"):
            return "Download & Install"
        return "Check for Updates"

    def _build_settings(self, r, t):
        """Grouped settings (settings-spacing preview, balanced
        vertical rhythm, 28px section gaps): centred Settings
        heading in a 62px box at y=95 (descender room) + subtitle at 158, toggles card
        y=182..446 with evenly spaced 66px rows (rows stay
        left-text / right-toggle for readability), centred Model
        heading at 462, picker y=490..542, downloaded note at
        550, then the centred Version + updates stack below the
        y=584 divider, ending at 714 with balanced bottom margin.
        Custom Vocabulary is Home only."""
        cx = self.WIN_W // 2
        # Lora's 'g' descender was still cut after the pady=6 fix
        # (Harshal's screenshot, 30 Dec), so the heading now gets an
        # explicit 62px-tall box (y=95..157, text centred inside --
        # roughly 24px of room around the glyphs) and the subtitle
        # drops to 158, clear below the descender tail. Card stays
        # at y=182; subtitle (~16px) ends ~174, gap preserved.
        self._label(r, cx, 95, "Settings", (SERIF, 26, "bold"),
                    t["ink"], anchor="n", height=62)
        self._label(r, cx, 158, "Dictation, model and updates",
                    (SANS, 11), t["sub"], anchor="n")
        card = self._canvas(r, 48, 182, 614, 264)
        card.configure(bg=t["bg"])
        self._rounded(card, 1, 1, 613, 263, 16, fill=t["card"],
                      outline=t["edge"], width=1)
        for _ly in (66, 132, 198):
            card.create_line(28, _ly, 586, _ly, fill=t["edge"], width=1)
        self._toggle_row(r, 196, "Cleanup",
                         "Remove um / uh, fix punctuation", self.cleanup)
        self._toggle_row(r, 262, "Grammar Fix",
                         "Fix basic grammar locally, no internet",
                         self.grammar_fix)
        self._toggle_row(r, 328, "Symbol Commands",
                         "Say \u201cat sign AirScript\u201d to get @AirScript",
                         self.symbol_commands)
        self._toggle_row(r, 394, "Restore Clipboard",
                         "Put your old clipboard back after paste",
                         self.restore)
        # Model picker: full preview width, square arrow segment with a
        # small triangle; selecting never downloads (button below does).
        self._label(r, cx, 462, "Model", (SERIF, 14, "bold"),
                    t["ink"], anchor="n")
        picker = self._canvas(r, 48, 490, 614, 52, cursor="hand2")
        self._rounded(picker, 1, 1, 613, 51, 10, fill=t["bg"],
                      outline=t["edge"], width=1)
        self._rounded(picker, 562, 1, 613, 51, 10, fill=t["card"],
                      outline=t["edge"], width=1)
        picker.create_rectangle(562, 2, 576, 50, fill=t["card"], outline="")
        picker.create_line(562, 1, 562, 51, fill=t["edge"], width=1)
        self._model_arrow = picker.create_polygon(
            580, 20, 596, 20, 588, 32, fill=t["sub"], outline="")
        self._model_picker = picker
        # Label centred in the field area left of the arrow segment.
        self._model_picker_text = picker.create_text(
            281, 26, text=self.model_var.get(), font=(SANS, 12),
            fill=t["ink"])
        picker.bind("<Button-1>", lambda e: self._toggle_model_popup())
        # Downloaded note / Download Model button / progress,
        # centred under the picker (settings-spacing preview:
        # note at y=554, updates divider at 590).
        self._model_state = self._label(r, cx, 550, "", (SANS, 11),
                                        t["sub"], anchor="n")
        self._model_bar = ttk.Progressbar(
            r, style="AirScript.Horizontal.TProgressbar",
            mode="determinate", maximum=100, length=250)
        self._model_btn, _ = self._rounded_button(
            r, cx - 80, 546, 160, 34, 10, "Download Model",
            (SANS_MED, 12),
            t["accent"], t["accent"], "#ffffff",
            self._download_model_clicked)
        self._model_btn.place_forget()
        self._refresh_model_row()
        # Version + Check for Updates live here only (not on Home);
        # clicking shows up-to-date / update-available right here.
        self._build_updates_section(r, t)

    def _open_model_popup(self):
        self._close_model_popup()
        t, r = self.t, self.root
        popup = tk.Toplevel(r)
        self._model_popup = popup
        popup.overrideredirect(True)
        popup.configure(bg=t["card"], highlightbackground=t["edge"],
                        highlightthickness=1)
        row_h = 44
        popup_h = row_h * len(MODELS)
        # Anchor to the picker itself (the design block is centred,
        # so its offset grows when the window is resized/maximised);
        # flip above the picker if there is no room below on screen.
        picker = self._model_picker
        if picker is not None:
            px, py = picker.winfo_rootx(), picker.winfo_rooty() + 52
            if py + popup_h > r.winfo_screenheight():
                py = picker.winfo_rooty() - popup_h
        else:
            px, py = r.winfo_rootx() + 48, r.winfo_rooty() + 540
        popup.geometry(f"614x{popup_h}+{px}+{py}")
        for i, model in enumerate(MODELS):
            label = MODEL_LABELS[model]
            selected = label == self.model_var.get()
            row = tk.Label(popup, text=("  \u2713  " if selected else "      ")
                           + label, font=(SANS, 12), anchor="w",
                           bg=t["soft"] if selected else t["card"],
                           fg=t["ink"], bd=0, padx=0, pady=0,
                           cursor="hand2")
            row.place(x=0, y=i * row_h, width=614, height=row_h)
            row.bind("<Enter>", lambda e, w=row: w.configure(bg=t["soft"]))
            row.bind("<Leave>", lambda e, w=row, s=selected: w.configure(
                bg=t["soft"] if s else t["card"]))
            def pick(_e, lab=label):
                self._close_model_popup()
                if lab != self.model_var.get():
                    self.model_var.set(lab)
                    if self._model_picker is not None:
                        try:
                            self._model_picker.itemconfigure(
                                self._model_picker_text, text=lab)
                        except tk.TclError:
                            pass
                    self._model_changed()
            row.bind("<Button-1>", pick)
        self._set_model_arrow(open_=True)
        popup.bind("<Escape>", lambda e: self._close_model_popup())
        popup.bind("<FocusOut>", lambda e: self._close_model_popup())
        popup.focus_force()

    def _toggle_row(self, parent, y, title, desc, var, on_flip=None):
        """One settings-card row at preview y; switch 54x31 at x=580."""
        t = self.t
        # pady/y offset: descender room for Grammar/Symbol/Clipboard
        self._label(parent, 76, y - 4, title, (SERIF, 14, "bold"),
                    t["ink"], bg=t["card"], pady=4)
        self._label(parent, 76, y + 28, desc, (SANS, 11), t["sub"],
                    bg=t["card"])
        switch = tk.Canvas(parent, width=54, height=31, bg=t["card"],
                           highlightthickness=0, bd=0, cursor="hand2")
        switch.place(x=580, y=y + 6, width=54, height=31)
        def draw():
            switch.delete("all")
            on = var.get()
            track = t["accent"] if on else t["toggle_off"]
            self._rounded(switch, 0, 0, 54, 31, 15, fill=track, outline="")
            kx = 39 if on else 15
            switch.create_oval(kx - 12, 3, kx + 12, 28, fill="#ffffff",
                               outline="")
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

    def _apply_hotkey(self, hotkey):
        """Apply a new hold-combo live (no restart) and save it. Tk thread."""
        hotkey = (hotkey or "").strip().lower()
        if hotkey == self.cfg.hotkey:
            return
        try:
            mods, trigger = parse_hotkey(hotkey)
        except ValueError:
            self._set(f"Hotkey '{hotkey}' is not usable; keeping {self.cfg.hotkey}.")
            return
        self.cfg.hotkey = hotkey
        self.mods, self.trigger = mods, trigger
        self.combo = set(mods) | {trigger}
        self._pressed = set()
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
            try: self._capture_btn.itemconfigure(
                self._capture_text, text="Press Keys Now\u2026")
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
        self.cfg.cleanup = self.cleanup.get()
        self.cfg.symbol_commands = self.symbol_commands.get()
        self.cfg.grammar_fix = self.grammar_fix.get()
        self.cfg.restore_clipboard = self.restore.get()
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
        # Selecting a model only saves the choice -- it never downloads.
        self.cfg.model, self.model = model_from_label(self.model_var.get()), None
        self._save_cfg()
        self._refresh_model_row()
        if is_model_downloaded(self.cfg.model, BASE):
            self._set(f"Model set to {model_label(self.cfg.model)} \u2014 ready.")
        else:
            self._set(f"{model_label(self.cfg.model)} is not downloaded yet. "
                      "Press Download Model when you want it.")

    def _refresh_model_row(self):
        """Show Download Model button only when the selected model is
        missing; progress bar while it downloads; 'Downloaded' when ready.
        Tk thread only."""
        if self._model_btn is None:
            return
        try:
            self._model_bar.place_forget()
            if self._downloading_model:
                self._model_btn.place_forget()
                # Progress text sits at the note line (y=554), bar
                # just below it, clear of the y=590 updates divider.
                self._model_bar.place(x=self.WIN_W // 2 - 125, y=574,
                                      width=250, height=12)
            elif is_model_downloaded(self.cfg.model, BASE):
                self._model_btn.place_forget()
                self._model_state.configure(
                    text=f"{model_label(self.cfg.model).split(' \u2014')[0]} downloaded",
                    fg="#7ee2a0" if self.theme == "dark" else "#5a8c50")
            else:
                # The button itself is the call to action; the note
                # line stays empty so nothing crowds the divider.
                self._model_state.configure(text="", fg=self.t["sub"])
                self._model_btn.place(x=self.WIN_W // 2 - 80, y=546,
                                      width=160, height=36)
        except tk.TclError:
            pass

    def _download_model_clicked(self):
        if self._downloading_model:
            return
        model = self.cfg.model
        if is_model_downloaded(model, BASE):
            self._refresh_model_row()
            return
        self._downloading_model = model
        self._refresh_model_row()
        self._model_progress(model, 0, 0)
        threading.Thread(target=self._download_model, args=(model,),
                         daemon=True).start()

    def _model_progress(self, model, done, total):
        """Progress bar + percent/MB text. Safe from worker thread."""
        pct = download_percent(done, total)
        text = (f"Downloading {model_label(model).split(' \u2014')[0]}\u2026 "
                f"{pct}%  ({format_bytes(done)} / {format_bytes(total)})"
                if total else
                f"Downloading {model_label(model).split(' \u2014')[0]}\u2026 "
                f"{format_bytes(done)}")
        def apply():
            try:
                if self._model_bar is not None:
                    self._model_bar.configure(value=pct)
                if self._model_state is not None:
                    self._model_state.configure(text=text)
            except tk.TclError:
                pass
        self.root.after(0, apply)

    def _download_model(self, model):
        """Download the model files from Hugging Face into
        BASE/models/faster-whisper-<model> with real byte progress.
        Only ever runs from the Download Model button."""
        import shutil, urllib.request
        repo = model_repo_id(model)
        dest = local_model_dir(BASE, model)
        partial = dest + ".partial"
        try:
            # File list + sizes from the HF API; fall back to known names.
            files = []
            try:
                req = urllib.request.Request(
                    f"https://huggingface.co/api/models/{repo}",
                    headers={"User-Agent": "AirScript"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    info = json.loads(resp.read().decode("utf-8"))
                files = [(s["rfilename"], s.get("size") or 0)
                         for s in info.get("siblings", [])
                         if s.get("rfilename") in MODEL_FILES]
            except Exception:
                log.exception("model file list lookup failed; using defaults")
            if not files:
                files = [(name, 0) for name in
                         ("config.json", "model.bin", "tokenizer.json",
                          "vocabulary.txt")]
            total = sum(size for _, size in files)
            shutil.rmtree(partial, ignore_errors=True)
            os.makedirs(partial, exist_ok=True)
            done = 0
            for name, _size in files:
                url = f"https://huggingface.co/{repo}/resolve/main/{name}"
                req = urllib.request.Request(
                    url, headers={"User-Agent": "AirScript"})
                with urllib.request.urlopen(req, timeout=60) as resp, \
                        open(os.path.join(partial, name), "wb") as out:
                    if not total:
                        total = int(resp.headers.get("Content-Length") or 0)
                    while True:
                        chunk = resp.read(1024 * 256)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        self._model_progress(model, done, total)
            if not os.path.isfile(os.path.join(partial, "model.bin")):
                raise IOError("model.bin missing after download")
            shutil.rmtree(dest, ignore_errors=True)
            os.replace(partial, dest)
            log.info("model %s downloaded to %s (%s)", model, dest,
                     format_bytes(done))
            self._downloading_model = None
            self.root.after(0, self._refresh_model_row)
            self._set(f"{model_label(model)} downloaded \u2014 ready to dictate.")
        except Exception:
            log.exception("model download failed")
            shutil.rmtree(partial, ignore_errors=True)
            self._downloading_model = None
            self.root.after(0, self._refresh_model_row)
            self._set("Model download failed \u2014 check internet and "
                      "press Download Model again.")

    def _home_vocab_add(self):
        """Quick-add from Home: confirmation names the word clearly;
        adding the same word again says it is already added. No list
        of saved words is shown, and Custom Vocabulary lives only
        here on Home (not in Settings)."""
        entered = self.home_vocab_var.get().strip()
        if not entered or entered == "Type a word \u2014 e.g. AirScript":
            self._vocab_feedback_ok = False
            self.vocab_feedback.set("Type a word first, then press Add.")
            self._refresh_vocab_feedback()
            return
        value, added, duplicates = add_vocabulary_terms(
            getattr(self.cfg, "custom_vocabulary", ""), entered)
        if added:
            self.cfg.custom_vocabulary = value
            self._save_cfg()
            log.info("custom vocabulary added from Home: %s", added)
        self.home_vocab_var.set("")
        parts = []
        if added:
            parts.append("\u2713 " + ", ".join(
                f"\u201c{t}\u201d" for t in added) + " added")
        if duplicates:
            parts.append(", ".join(f"\u201c{t}\u201d" for t in duplicates)
                         + (" is already added" if len(duplicates) == 1
                            else " are already added"))
        if not parts:
            parts.append("Vocabulary is full (50 terms).")
        self._vocab_feedback_ok = bool(added) and not duplicates
        self.vocab_feedback.set(" \u00b7 ".join(parts))
        self._refresh_vocab_feedback()

    def _refresh_vocab_feedback(self):
        label = getattr(self, "_vocab_feedback_label", None)
        if label is not None:
            try:
                label.configure(
                    fg="#4c8a4c" if self._vocab_feedback_ok
                    else self.t["accent_dark"])
            except tk.TclError:
                pass

    def _cleanup_old_backups(self):
        # Older installers left .backup-buildN folders beside the app;
        # updates create none now (all versions are on GitHub).
        try:
            removed = updater.cleanup_old_backups(BASE)
            if removed:
                log.info("removed old update backup folders: %s", removed)
        except Exception:
            log.exception("old backup cleanup failed")

    # ---------- updates ----------
    # Version + update status live only in Settings (preview):
    # clicking Check for Updates there shows up-to-date / update
    # available right there, never on Home's Ready line.
    def _set_update(self, msg, ok=None):
        """Update status text (Settings section). Thread-safe."""
        log.info(msg)
        self._update_status_text = msg
        self._update_status_ok = ok
        try:
            self.root.after(0, self._refresh_update_section)
        except Exception:
            pass

    def _refresh_update_section(self):
        """Repaint Settings status + button if that tab is showing.
        Tk thread only; status text itself is kept on self, so
        switching to Settings later shows the latest result."""
        try:
            if self._update_status_label is not None:
                self._update_status_label.configure(
                    text=self._update_status_text,
                    fg=self._update_status_fg())
            if self._update_btn is not None:
                self._update_btn.itemconfigure(
                    self._update_btn_text, text=self._update_btn_label())
        except tk.TclError:
            pass

    def _update_clicked(self):
        if self._updating or self._checking_update:
            return
        if self._update_info and self._update_info.get("newer"):
            threading.Thread(target=self._install_update, daemon=True).start()
        else:
            threading.Thread(target=self._check_updates, daemon=True).start()

    def _check_updates(self, silent=False):
        if self._checking_update:
            return
        self._checking_update = True
        try:
            if not silent:
                self._set_update("Checking for updates\u2026")
            try:
                info = updater.check_latest(APP_BUILD)
            except updater.UpdateError as e:
                log.info("update check: %s", e)
                if not silent:
                    self._set_update(str(e), ok=False)
                return
            self._update_info = info
            if info["newer"]:
                self._set_update(
                    f"Update available: {version_label(info['build'])}",
                    ok=True)
            else:
                self._set_update("\u2713 AirScript is up to date", ok=True)
        finally:
            self._checking_update = False

    def _install_update(self):
        import tempfile
        info = self._update_info
        if not info or self.recording or self.busy:
            self._set_update("Finish dictating first, then update.",
                             ok=False)
            return
        self._updating = True
        try:
            self._save_cfg()  # config is preserved across the update
            work = tempfile.mkdtemp(prefix="airscript-update-")
            zip_path = os.path.join(work, updater.ASSET_NAME)
            self._set_update(f"Downloading {version_label(info['build'])}...")
            updater.download_asset(
                info, zip_path,
                progress=lambda pct: self._set_update(
                    f"Downloading {version_label(info['build'])}... {pct}%"))
            staging = updater.stage_zip(zip_path, os.path.join(work, "new"))
            updater.launch_installer(BASE, staging, APP_BUILD)
            self._set_update(
                f"Installing {version_label(info['build'])}; AirScript will "
                f"restart.", ok=True)
            log.info("update installer launched")
            self.root.after(800, self._quit_for_update)  # hard exit unlocks exe/DLLs
        except updater.UpdateError as e:
            log.exception("update failed")
            self._set_update(str(e), ok=False)
            self._updating = False
        except Exception:
            log.exception("update failed")
            self._set_update("Update failed \u2014 see airscript.log. "
                             "Manual unzip-replace still works.", ok=False)
            self._updating = False

    def _hide(self):
        if self.tray: self.root.withdraw()
        else: self._set("Tray unavailable; window stays open.")

    def _quit_for_update(self):
        # root.destroy() alone can leave keyboard/tray threads (and the
        # single-instance mutex + loaded DLLs) alive, so the installer
        # cannot replace AirScript.exe. Hard-exit: installer is detached.
        log.info("quit for update")
        try:
            if self.tray: self.tray.stop()
        except Exception: pass
        try:
            for h in logging.getLogger().handlers: h.flush()
        except Exception: pass
        os._exit(0)

    def _quit(self):
        log.info("quit")
        if self.tray:
            try: self.tray.stop()
            except Exception: pass
        self.root.destroy()

    def _tray_image(self):
        # Same mic medallion as Home / the window icon, themed.
        return _logo_image(self.theme, 64)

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
                if self.recording:
                    self.frames.append(indata.copy())
                    # Real mic level for the ribbon amplitude.
                    self.overlay.set_mic_level(
                        float((indata ** 2).mean()) ** 0.5)
            with sd.InputStream(samplerate=self.cfg.sample_rate, channels=1,
                                dtype="float32", blocksize=1024,
                                callback=cb):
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
            path = downloaded_model_path(self.cfg.model, BASE)
            if path is None:
                # Never auto-download on dictation: user presses the
                # Download Model button in the window when ready.
                self._set(f"{model_label(self.cfg.model)} is not downloaded. "
                          "Open AirScript and press Download Model.")
                self.root.after(0, self.root.deiconify)
                self.root.after(0, lambda: self._show_tab("settings"))
                return None
            self.overlay.show_transcribing("Loading model...")
            self._set(f"Loading {model_label(self.cfg.model)}\u2026")
            from faster_whisper import WhisperModel
            self.model = WhisperModel(path, device="cpu", compute_type="int8")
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
            if model is None:  # not downloaded; status already explains
                return
            # hotwords only when this faster-whisper build supports it;
            # initial_prompt carries the vocabulary either way.
            import inspect
            supports_hotwords = "hotwords" in inspect.signature(model.transcribe).parameters
            options = transcribe_options(
                getattr(self.cfg, "custom_vocabulary", ""), supports_hotwords)
            segments, _ = model.transcribe(audio, **options)
            text = " ".join(s.text.strip() for s in segments).strip()
            if self.cleanup.get(): text = clean_text(text)
            if self.symbol_commands.get():
                text = apply_symbol_commands(text, capitalize=self.cleanup.get())
            if self.grammar_fix.get(): text = fix_grammar(text)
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
        pyperclip.copy(text if text[-1:] in " \n\t@#(" else text + " ")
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
    root = tk.Tk(); root.title("AirScript"); root.geometry("710x760")
    try:
        from tkinter import font as tkfont
        if "Lora" not in tkfont.families(root):
            SERIF = "Georgia"
    except Exception:
        pass
    # Resizable/maximisable, but never smaller than the 710x760
    # design block (which stays centred; extra space is background).
    root.minsize(710, 760)
    root.resizable(True, True)
    Dictation(root, cfg); root.mainloop()

if __name__ == "__main__":
    main()
