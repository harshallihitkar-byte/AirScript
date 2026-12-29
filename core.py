"""AirScript core: pure-stdlib config + text cleanup (unit-testable anywhere)."""
import json, os, re
from dataclasses import dataclass, asdict

MODELS = ("tiny", "base", "small", "medium", "large-v3")
MODIFIERS = {"ctrl", "alt", "shift", "win"}
# keys allowed as the non-modifier part of a hotkey
NAMED_KEYS = {"space", "tab", "caps lock", "f1","f2","f3","f4","f5","f6","f7","f8","f9","f10","f11","f12"}

def parse_hotkey(hotkey):
    """'ctrl+alt' -> (frozenset modifiers, trigger key or None).
    The last part is the trigger; if all parts are modifiers, the last
    modifier is the trigger (press it while holding the rest)."""
    parts = [p.strip().lower() for p in str(hotkey).split("+") if p.strip()]
    if not parts:
        raise ValueError("hotkey is empty")
    for p in parts:
        if p not in MODIFIERS and p not in NAMED_KEYS and not (len(p) == 1 and p.isalnum()):
            raise ValueError(f"unknown key in hotkey: {p!r}")
    if len(set(parts)) != len(parts):
        raise ValueError("hotkey has duplicate keys")
    trigger = parts[-1]
    mods = frozenset(parts[:-1])
    if trigger not in MODIFIERS and not mods:
        raise ValueError("hotkey needs at least one modifier (ctrl/alt/shift/win)")
    return mods, trigger

@dataclass
class Config:
    hotkey: str = "ctrl+alt"
    model: str = "small"
    language: str = "en"
    cleanup: bool = True
    restore_clipboard: bool = True
    sample_rate: int = 16000
    min_seconds: float = 0.3

    def validate(self):
        parse_hotkey(self.hotkey)
        if self.model not in MODELS:
            raise ValueError(f"model must be one of {MODELS}, got {self.model!r}")
        if not isinstance(self.cleanup, bool) or not isinstance(self.restore_clipboard, bool):
            raise ValueError("cleanup / restore_clipboard must be true or false")
        if self.sample_rate not in (8000, 16000, 32000, 48000):
            raise ValueError("sample_rate must be 8000/16000/32000/48000")
        if not (0 < float(self.min_seconds) <= 5):
            raise ValueError("min_seconds must be between 0 and 5")
        return self

    @classmethod
    def load(cls, path):
        """Missing/corrupt file -> defaults (never crash on config)."""
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
            return cls(**known).validate()
        except FileNotFoundError:
            return cls()
        except Exception:
            return cls()

    def save(self, path):
        self.validate()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2)
        os.replace(tmp, path)

def clean_text(text):
    """Local cleanup: fillers, spacing, capitalisation, end punctuation."""
    t = " " + (text or "").strip() + " "
    t = re.sub(r"\b(um+|uh+|erm+|hmm+|like,|you know,)\b", " ", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+([,.!?;:])", r"\1", t)
    t = re.sub(r"([,.!?])(\w)", r"\1 \2", t)
    t = re.sub(r"\bi\b", "I", t)
    if t:
        t = t[0].upper() + t[1:]
        # capitalise after sentence end
        t = re.sub(r"([.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), t)
        if t[-1] not in ".!?":
            t += "."
    return t
