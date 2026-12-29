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
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="AirScript",
          console=False, icon=None)
coll = COLLECT(exe, a.binaries, a.datas, name="AirScript")
