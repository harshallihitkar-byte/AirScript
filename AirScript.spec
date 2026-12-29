# PyInstaller spec for AirScript.exe — build ON WINDOWS: build_exe.bat
# onedir build (faster start, fewer AV false positives than onefile).
from PyInstaller.utils.hooks import collect_all

datas, binaries, hidden = [("fonts", "fonts")], [], []  # Lora OFL licence
for pkg in ("faster_whisper", "ctranslate2", "tokenizers", "sounddevice"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden + ["pystray._win32", "PIL.Image", "PIL.ImageDraw"],
    hookspath=[],
    runtime_hooks=[],
    excludes=["torch", "tensorflow"],
    noarchive=False,
)
pyz = PYZ(a.pure)

# Exe file icon: the same mic medallion as the Home tab / window icon
# (dark-theme colours, readable on light and dark taskbars), generated
# here so no binary .ico has to live in the repo. The running window
# recolours its icon per theme in app.py (_logo_image).
_icon = None
try:
    from PIL import Image, ImageDraw
    _soft, _accent = (22, 50, 79, 255), (56, 189, 248, 255)
    def _medallion(_size):
        # Same size-aware ring as app.py _logo_image: at 16px a
        # hairline ring downscales into dots, so each ICO size is
        # drawn separately with a ring of at least ~1px -- one
        # continuous circle at every size.
        _ss = 8
        _img = Image.new("RGBA", (_size * _ss, _size * _ss), (0, 0, 0, 0))
        _d = ImageDraw.Draw(_img)
        _k = _size * _ss / 100.0
        def _box(x0, y0, x1, y1):
            return [x0 * _k, y0 * _k, x1 * _k, y1 * _k]
        _ring = max(2.0, 96.0 / _size)
        _stroke = max(4.0, 72.0 / _size)
        _inset = _ring / 2
        _d.ellipse(_box(1, 1, 99, 99), fill=_soft)
        _d.ellipse(_box(1 + _inset, 1 + _inset, 99 - _inset, 99 - _inset),
                   outline=_accent, width=max(1, round(_ring * _k)))
        _d.rounded_rectangle(_box(40, 20, 60, 56), radius=10 * _k,
                             fill=_accent)
        _d.arc(_box(29, 34, 71, 76), start=0, end=180, fill=_accent,
               width=max(1, round(_stroke * _k)))
        _d.line(_box(50, 76, 50, 88), fill=_accent,
                width=max(1, round(_stroke * _k)))
        _d.line(_box(36, 88, 64, 88), fill=_accent,
                width=max(1, round(_stroke * _k)))
        return _img.resize((_size, _size), Image.LANCZOS)
    _sizes = (16, 24, 32, 48, 64, 128, 256)
    _icons = [_medallion(n) for n in _sizes]
    _icons[-1].save("airscript.ico", format="ICO",
                    sizes=[(n, n) for n in _sizes],
                    append_images=_icons[:-1])
    _icon = "airscript.ico"
except Exception:
    _icon = None  # never fail the build over the icon

exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="AirScript",
          console=False, icon=_icon)
coll = COLLECT(exe, a.binaries, a.datas, name="AirScript")
