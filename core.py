"""AirScript core: pure-stdlib config + text cleanup (unit-testable anywhere)."""
import json, math, os, re
from dataclasses import dataclass, asdict

MODELS = ("tiny", "base", "small", "medium", "large-v3")
# Release build number: GitHub tag is build-<n>; bump before each push
# so the shipped exe knows its own version for the update check.
APP_BUILD = 7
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
    custom_vocabulary: str = ""
    github_token: str = ""  # optional read-only token for update check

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
        if not isinstance(self.custom_vocabulary, str):
            raise ValueError("custom_vocabulary must be text")
        if not isinstance(self.github_token, str):
            raise ValueError("github_token must be text")
        self.github_token = self.github_token.strip()
        # Normalise once so saved config and prompt always agree.
        self.custom_vocabulary = ", ".join(normalize_vocabulary(self.custom_vocabulary))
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


def normalize_vocabulary(value):
    """Comma/semicolon/newline separated names -> clean, de-duplicated list.
    Caps keep the Whisper prompt short enough to help, not distract."""
    terms, seen = [], set()
    for raw in re.split(r"[,;\n]+", str(value or "")):
        term = re.sub(r"\s+", " ", raw).strip(" \t\r\n\"'")
        if not term or len(term) > 60:
            continue
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key); terms.append(term)
        if len(terms) >= 50:
            break
    return terms

def vocabulary_prompt(value):
    terms = normalize_vocabulary(value)
    if not terms:
        return None
    return "English dictation. Vocabulary: " + ", ".join(terms) + "."

def transcribe_options(custom_vocabulary="", supports_hotwords=False):
    """Safe faster-whisper options: English locked, beam 3 (faster than
    default 5 with negligible dictation loss), Silero VAD on, and no
    conditioning on previous text (avoids repeats/hallucination drift)."""
    options = {
        "language": "en",
        "beam_size": 3,
        "vad_filter": True,
        "vad_parameters": {
            "threshold": 0.5,
            "min_speech_duration_ms": 100,
            "min_silence_duration_ms": 300,
            "speech_pad_ms": 200,
        },
        "condition_on_previous_text": False,
    }
    prompt = vocabulary_prompt(custom_vocabulary)
    if prompt:
        options["initial_prompt"] = prompt
        if supports_hotwords:
            options["hotwords"] = ", ".join(normalize_vocabulary(custom_vocabulary))
    return options

def trim_silence(audio, sample_rate=16000, frame_ms=20, pad_ms=150):
    """Trim leading/trailing silence by frame RMS, keeping padding so soft
    first/last consonants survive. Works on lists and numpy arrays without
    importing numpy. If no frame clears the adaptive threshold, returns the
    audio unchanged and lets faster-whisper VAD make the final call."""
    n = len(audio)
    if n == 0 or sample_rate <= 0:
        return audio
    frame = max(1, int(sample_rate * frame_ms / 1000))
    rms = []
    for start in range(0, n, frame):
        chunk = audio[start:start + frame]
        if len(chunk) == 0:
            continue
        rms.append(math.sqrt(sum(float(x) * float(x) for x in chunk) / len(chunk)))
    if not rms:
        return audio
    peak = max(rms)
    if peak <= 0:
        return audio
    threshold = min(0.015, max(0.0015, peak * 0.05))
    active = [i for i, value in enumerate(rms) if value >= threshold]
    if not active:
        return audio
    pad = int(sample_rate * pad_ms / 1000)
    start = max(0, active[0] * frame - pad)
    end = min(n, (active[-1] + 1) * frame + pad)
    return audio[start:end]
