"""AirScript core: pure-stdlib config + text cleanup (unit-testable anywhere)."""
import json, math, os, re
from dataclasses import dataclass, asdict

MODELS = ("tiny", "base", "small")  # Swift Mini / Swift / Prime only
# Display names shown in the app; config/Whisper keep the real model ids.
MODEL_LABELS = {
    "tiny": "Swift Mini \u2014 Tiny \u00b7 Fastest \u00b7 75MB",
    "base": "Swift \u2014 Base \u00b7 Fast \u00b7 145MB",
    "small": "Prime \u2014 Large \u00b7 Recommended \u00b7 500MB",
}
MODEL_BY_LABEL = {label: model for model, label in MODEL_LABELS.items()}

def model_label(model):
    return MODEL_LABELS.get(model, model)

def model_from_label(label):
    return MODEL_BY_LABEL.get(label, label)

# faster-whisper model repos on Hugging Face (Systran conversions).
def model_repo_id(model):
    return f"Systran/faster-whisper-{model}"

# Files a faster-whisper model folder needs; anything else in the repo
# (README, .gitattributes) is skipped when downloading manually.
MODEL_FILES = ("config.json", "model.bin", "tokenizer.json",
               "vocabulary.txt", "vocabulary.json",
               "preprocessor_config.json")

def local_model_dir(base_dir, model):
    """Where the in-app Download button puts a model: beside the exe,
    so updates (which preserve config, not the models folder copy step
    overwriting it -- robocopy /E never deletes extra files) keep it."""
    return os.path.join(base_dir, "models", f"faster-whisper-{model}")

def _hf_cache_dirs(env=None, home=None):
    env = os.environ if env is None else env
    home = os.path.expanduser("~") if home is None else home
    dirs = []
    if env.get("HF_HUB_CACHE"):
        dirs.append(env["HF_HUB_CACHE"])
    if env.get("HF_HOME"):
        dirs.append(os.path.join(env["HF_HOME"], "hub"))
    if env.get("HUGGINGFACE_HUB_CACHE"):
        dirs.append(env["HUGGINGFACE_HUB_CACHE"])
    dirs.append(os.path.join(home, ".cache", "huggingface", "hub"))
    return dirs

def downloaded_model_path(model, base_dir, env=None, home=None):
    """Path to an already-downloaded model, or None. Checks the app's
    own models folder first, then the Hugging Face cache where
    faster-whisper put models downloaded by earlier builds. Pure
    filesystem check -- never triggers a download."""
    local = local_model_dir(base_dir, model)
    if os.path.isfile(os.path.join(local, "model.bin")):
        return local
    repo_folder = "models--" + model_repo_id(model).replace("/", "--")
    for cache in _hf_cache_dirs(env, home):
        snapshots = os.path.join(cache, repo_folder, "snapshots")
        try:
            names = sorted(os.listdir(snapshots))
        except OSError:
            continue
        for name in names:
            path = os.path.join(snapshots, name)
            if os.path.isfile(os.path.join(path, "model.bin")):
                return path
    return None

def is_model_downloaded(model, base_dir, env=None, home=None):
    return downloaded_model_path(model, base_dir, env, home) is not None

def format_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024

def download_percent(done, total):
    if not total or total <= 0:
        return 0
    return max(0, min(100, int(done * 100 / total)))
# Release build number: bump before each push so the shipped exe knows
# its own version for the update check.
# Display version (Harshal, 30 Dec 2026): year-based, 2026.01, 2026.02,
# ... resetting to 2027.01 in the new year. The internal build number
# keeps counting up forever (updater comparison only), and
# version_label() maps it to the display version: the first build of
# VERSION_YEAR is VERSION_FIRST_BUILD and shows as YYYY.01. GitHub
# release tags use the display version itself (2026.16, ...; Harshal
# 30 Dec 2026) so the tag he checks on GitHub matches the version in
# the app; the workflow reads APP_VERSION from here for the tag/title.
# At a year change, set VERSION_YEAR to the new year and
# VERSION_FIRST_BUILD to that year's first build number before pushing.
APP_BUILD = 41
VERSION_YEAR = 2026
VERSION_FIRST_BUILD = 21

def version_label(build=None):
    """Internal build number -> display version: 21 -> '2026.01',
    22 -> '2026.02'. Builds before the year scheme keep 'build-<n>'."""
    n = APP_BUILD if build is None else int(build)
    if n < VERSION_FIRST_BUILD:
        return f"build-{n}"
    return f"{VERSION_YEAR}.{n - VERSION_FIRST_BUILD + 1:02d}"

APP_VERSION = version_label()

def pill_position(work_area, width=92, height=24, bottom_margin=18):
    """Top-left (x, y) for the pill: exact horizontal centre of the
    usable work area (primary screen minus taskbar), sitting
    ``bottom_margin`` px above its bottom edge. Centring on the work
    area -- not the raw screen -- keeps the pill truly centred even
    with a side taskbar, and re-placing on every show keeps it exact
    after resolution / taskbar changes."""
    left, top, right, bottom = (int(v) for v in work_area)
    x = left + (right - left - int(width)) // 2
    y = bottom - int(height) - int(bottom_margin)
    return x, y

def mic_level_amplitude(rms, max_amplitude=6.0):
    """Real microphone RMS -> ribbon amplitude (px).

    Log-scaled so normal speech uses the full range: silence/room
    tone (rms <= ~0.01) stays almost flat, quiet speech ~0.03 is
    clearly visible, normal speech ~0.1 is large, loud ~0.3 fills
    the pill. The wave therefore follows the voice -- flat in
    pauses, tall on loud words -- instead of running continuously
    at one fixed height."""
    rms = max(0.0, float(rms or 0.0))
    if rms <= 0.01:
        return 0.5
    level = (math.log10(rms) + 2.0) / 1.48      # 0.01->0, 0.3->1
    level = min(1.0, max(0.0, level))
    return 0.5 + (float(max_amplitude) - 0.5) * level ** 0.8

def dropdown_toggle_action(is_open, seconds_since_close=None):
    """Model dropdown click behaviour: open -> close; closed ->
    open, except a click landing within 0.3s of a focus-out close
    (clicking the picker while open first steals focus, closing the
    popup, then delivers the click) must stay closed, not reopen."""
    if is_open:
        return "close"
    if seconds_since_close is not None and seconds_since_close < 0.3:
        return "ignore"
    return "open"

def ribbon_points(width=92, height=24, phase=0.0, amplitude=0.0,
                  phase_offset=0.0, amplitude_scale=1.0, samples=41):
    """Flat Tk canvas coords for one strand of the Flowing Ribbon pill.

    The strand is a tapered sine ribbon: both ends settle exactly on
    the pill centre line, the middle carries the full amplitude, and
    increasing ``phase`` moves the wave left-to-right. A faint second
    harmonic keeps it organic instead of mechanically perfect. The
    returned y values never exceed ``amplitude * amplitude_scale``
    from the centre, so the caller can guarantee pill clearance.
    """
    width, height = float(width), float(height)
    samples = max(9, int(samples))
    margin = width * 0.164          # ~15px on the 92px pill
    x0, x1, cy = margin, width - margin, height / 2.0
    amp = max(0.0, float(amplitude)) * max(0.0, float(amplitude_scale))
    points = []
    for i in range(samples):
        u = i / (samples - 1)
        envelope = math.sin(math.pi * u) ** 0.8
        wave = (math.sin(2 * math.pi * 1.35 * u - phase + phase_offset)
                + 0.18 * math.sin(2 * math.pi * 2.7 * u
                                  - phase * 1.35 + phase_offset))
        points.extend((x0 + (x1 - x0) * u,
                       cy + amp * envelope * wave / 1.18))
    return points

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
    symbol_commands: bool = True
    grammar_fix: bool = True
    restore_clipboard: bool = True
    sample_rate: int = 16000
    min_seconds: float = 0.3
    custom_vocabulary: str = ""

    def validate(self):
        parse_hotkey(self.hotkey)
        if self.model not in MODELS:
            raise ValueError(f"model must be one of {MODELS}, got {self.model!r}")
        if not all(isinstance(v, bool) for v in
                   (self.cleanup, self.symbol_commands, self.grammar_fix,
                   self.restore_clipboard)):
            raise ValueError("cleanup / symbol_commands / grammar_fix / restore_clipboard must be true or false")
        if self.sample_rate not in (8000, 16000, 32000, 48000):
            raise ValueError("sample_rate must be 8000/16000/32000/48000")
        if not (0 < float(self.min_seconds) <= 5):
            raise ValueError("min_seconds must be between 0 and 5")
        if not isinstance(self.custom_vocabulary, str):
            raise ValueError("custom_vocabulary must be text")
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
            if known.get("model") not in MODELS:
                # Removed models (Prime Max / Ultra) migrate to Prime,
                # keeping every other saved setting.
                known["model"] = "small"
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


# ---- Local grammar rules (no AI, no network, instant) ----
# Conservative fixes only: patterns that are almost always wrong in
# dictated English. Anything ambiguous is left exactly as spoken.
_CONTRACTIONS = {
    "dont": "don't", "cant": "can't", "wont": "won't", "isnt": "isn't",
    "arent": "aren't", "wasnt": "wasn't", "werent": "weren't",
    "didnt": "didn't", "doesnt": "doesn't", "havent": "haven't",
    "hasnt": "hasn't", "hadnt": "hadn't", "couldnt": "couldn't",
    "shouldnt": "shouldn't", "wouldnt": "wouldn't", "im": "I'm",
    "ive": "I've", "ill": "I'll", "id": "I'd", "youre": "you're",
    "youve": "you've", "youll": "you'll", "theyre": "they're",
    "theyve": "they've", "theyll": "they'll", "weve": "we've",
    "thats": "that's", "whats": "what's", "heres": "here's",
    "theres": "there's", "lets": "let's", "aint": "isn't",
}
_WORD_FIXES = {
    "alot": "a lot", "informations": "information",
    "advices": "advice", "furnitures": "furniture",
    "equipments": "equipment", "softwares": "software",
    "childrens": "children", "peoples": "people",
    "mens": "men", "womens": "women", "lifes": "lives",
    "homeworks": "homework", "moneys": "money",
    "luggages": "luggage", "baggages": "baggage",
    "jewelleries": "jewellery", "jewelries": "jewelry",
    "stationeries": "stationery", "sceneries": "scenery",
    "knowledges": "knowledge", "traffics": "traffic",
    "sheeps": "sheep", "deers": "deer", "gooses": "geese",
    "tooths": "teeth", "foots": "feet", "oxes": "oxen",
    "inspite": "in spite", "irregardless": "regardless",
    "supposably": "supposedly", "gooder": "better",
    "bestest": "best", "worstest": "worst",
}
# he/she/it + base verb -> third-person form (common verbs only)
_THIRD_PERSON = {
    "go": "goes", "do": "does", "have": "has", "say": "says",
    "want": "wants", "need": "needs", "like": "likes", "work": "works",
    "come": "comes", "take": "takes", "make": "makes", "know": "knows",
    "think": "thinks", "look": "looks", "use": "uses", "give": "gives",
    "tell": "tells", "feel": "feels", "try": "tries", "call": "calls",
    "ask": "asks", "seem": "seems", "help": "helps", "talk": "talks",
    "turn": "turns", "start": "starts", "show": "shows", "hear": "hears",
    "play": "plays", "run": "runs", "move": "moves", "live": "lives",
    "bring": "brings", "write": "writes", "sit": "sits",
    "stand": "stands", "lose": "loses", "pay": "pays", "meet": "meets",
    "learn": "learns", "change": "changes", "watch": "watches",
    "follow": "follows", "stop": "stops", "speak": "speaks",
    "allow": "allows", "add": "adds", "spend": "spends", "grow": "grows",
    "open": "opens", "walk": "walks", "win": "wins", "teach": "teaches",
    "offer": "offers", "remember": "remembers", "appear": "appears",
    "buy": "buys", "wait": "waits", "serve": "serves", "send": "sends",
    "build": "builds", "stay": "stays", "fall": "falls", "cut": "cuts",
    "reach": "reaches", "remain": "remains", "understand": "understands",
    "continue": "continues", "lead": "leads", "consider": "considers",
    "happen": "happens", "matter": "matters", "depend": "depends",
    "belong": "belongs", "exist": "exists", "cost": "costs",
    "check": "checks", "update": "updates", "create": "creates",
    "delete": "deletes", "remove": "removes", "save": "saves",
    "copy": "copies", "paste": "pastes", "click": "clicks",
    "type": "types", "search": "searches", "find": "finds",
    "fix": "fixes", "solve": "solves", "explain": "explains",
    "describe": "describes", "suggest": "suggests",
    "recommend": "recommends", "require": "requires",
    "include": "includes", "contain": "contains",
    "provide": "provides", "support": "supports",
    "enable": "enables", "disable": "disables",
    "connect": "connects", "disconnect": "disconnects",
    "restart": "restarts", "close": "closes", "mean": "means",
    "download": "downloads", "upload": "uploads",
    "install": "installs", "process": "processes",
    "finish": "finishes", "complete": "completes",
    "prepare": "prepares", "receive": "receives",
    "accept": "accepts", "reject": "rejects", "reply": "replies",
    "agree": "agrees", "decide": "decides", "choose": "chooses",
    "forget": "forgets", "hate": "hates", "prefer": "prefers",
    "believe": "believes", "hope": "hopes", "wish": "wishes",
    "arrive": "arrives", "return": "returns", "reach": "reaches",
    "stay": "stays", "wait": "waits", "listen": "listens",
    "watch": "watches", "read": "reads", "drive": "drives",
    "eat": "eats", "drink": "drinks", "sleep": "sleeps",
    "wake": "wakes", "buy": "buys", "sell": "sells",
    "keep": "keeps", "hold": "holds", "catch": "catches",
    "teach": "teaches", "learn": "learns", "study": "studies",
    "understand": "understands", "remember": "remembers",
}
# did + past tense -> base form ("did not went" -> "did not go")
_DID_BASE = {
    "went": "go", "came": "come", "saw": "see", "took": "take",
    "gave": "give", "told": "tell", "bought": "buy", "brought": "bring",
    "thought": "think", "got": "get", "made": "make", "said": "say",
    "knew": "know", "wrote": "write", "spoke": "speak", "forgot": "forget",
    "ate": "eat", "ran": "run", "sat": "sit", "stood": "stand",
    "left": "leave", "felt": "feel", "found": "find", "paid": "pay",
    "sent": "send", "built": "build", "kept": "keep", "held": "hold",
    "met": "meet", "won": "win", "lost": "lose", "chose": "choose",
    "drove": "drive", "broke": "break", "began": "begin", "drank": "drink",
    "slept": "sleep", "understood": "understand", "did": "do",
    "spent": "spend", "grew": "grow", "fell": "fall", "taught": "teach",
    "caught": "catch", "sold": "sell", "heard": "hear", "read": "read",
    "had": "have", "has": "have", "does": "do", "was": "be",
    "were": "be", "became": "become", "sang": "sing",
    "stole": "steal", "threw": "throw", "wore": "wear",
    "drew": "draw", "flew": "fly", "forgot": "forget",
    "understood": "understand", "chose": "choose",
}
# have/has/had + wrong participle ("have went" -> "have gone")
_PARTICIPLE = {
    "went": "gone", "saw": "seen", "did": "done", "ate": "eaten",
    "wrote": "written", "spoke": "spoken", "took": "taken",
    "gave": "given", "came": "come", "ran": "run", "forgot": "forgotten",
    "broke": "broken", "chose": "chosen", "drove": "driven",
    "began": "begun", "drank": "drunk", "sang": "sung", "grew": "grown",
    "knew": "known", "fell": "fallen", "stole": "stolen", "wore": "worn",
    "threw": "thrown", "drew": "drawn", "flew": "flown",
}
_COMPARATIVES = ("better", "worse", "bigger", "smaller", "faster",
                 "slower", "easier", "harder", "higher", "lower",
                 "longer", "shorter", "stronger", "weaker", "richer",
                 "poorer", "older", "younger", "cheaper", "safer")
_SUPERLATIVES = ("best", "worst", "biggest", "smallest", "fastest",
                 "slowest", "easiest", "hardest", "highest", "lowest",
                 "longest", "shortest", "strongest", "weakest",
                 "richest", "poorest", "oldest", "youngest",
                 "cheapest", "safest")
# Wrong verb form after an auxiliary (do/does/did, a modal, or "to"):
# the auxiliary already carries tense/person, so the main verb must be
# the base form -- "does it does" -> "does it do", "does he has" ->
# "does he have", "can she goes" -> "can she go", "to went" -> "to go".
# Built by reversing the tables above, plus a few irregulars.
_BASE_FORM = {v: k for k, v in _THIRD_PERSON.items()}
_BASE_FORM.update(_DID_BASE)
_BASE_FORM.update({
    "done": "do",
    "gone": "go", "seen": "see", "taken": "take", "given": "give",
    "written": "write", "spoken": "speak", "eaten": "eat",
    "forgotten": "forget", "broken": "break", "chosen": "choose",
    "driven": "drive", "begun": "begin", "known": "know",
    "fallen": "fall", "stolen": "steal", "worn": "wear",
    "thrown": "throw", "drawn": "draw", "flown": "fly",
    "grown": "grow", "sung": "sing", "become": "become",
})
_BASE_FORM.pop("become", None)
# be-forms only fix after a modal / "to" ("can is" -> "can be");
# after do/does/did they are left alone ("does it was" is ambiguous).
for _be in ("is", "are", "am", "was", "were"):
    _BASE_FORM.pop(_be, None)
_BE_FORMS = ("is", "are", "am", "was", "were")
# Regular verbs: generate -s/-es/-ies and -ed forms so "does it
# processes / did you checked / can he updates" also fix.
_REGULAR_VERBS = (
    "work check update create delete remove save copy paste click type "
    "search fix solve explain describe suggest recommend require include "
    "provide support enable disable connect disconnect restart close "
    "download upload install process finish complete prepare receive "
    "accept reject reply agree decide hate prefer believe hope wish "
    "arrive return stay wait listen watch study call ask help talk turn "
    "start show play move live change follow stop allow add open walk "
    "offer remember appear serve send build continue consider happen "
    "matter depend belong exist cost want need like look use seem "
    "learn watch fix pass miss wish push pull clean clear count "
    "dictate record transcribe paste edit format align design develop"
).split()
for _v in _REGULAR_VERBS:
    if _v.endswith(("s", "x", "z", "ch", "sh")):
        _BASE_FORM.setdefault(_v + "es", _v)
    elif _v.endswith("y") and _v[-2] not in "aeiou":
        _BASE_FORM.setdefault(_v[:-1] + "ies", _v)
    else:
        _BASE_FORM.setdefault(_v + "s", _v)
    if _v.endswith("e"):
        _BASE_FORM.setdefault(_v + "d", _v)
    elif _v.endswith("y") and _v[-2] not in "aeiou":
        _BASE_FORM.setdefault(_v[:-1] + "ied", _v)
    else:
        _BASE_FORM.setdefault(_v + "ed", _v)
# Doubled-consonant past forms of common short verbs
for _past, _base in (("stopped", "stop"), ("dropped", "drop"),
                     ("planned", "plan"), ("tried", "try"),
                     ("copied", "copy"), ("studied", "study"),
                     ("replied", "reply"), ("applied", "apply")):
    _BASE_FORM[_past] = _base

def _base_of(word):
    """Base form if `word` is a wrong form after an auxiliary, else None.
    Generic -ies/-es/-s stripping is deliberately NOT used: only known
    verbs fix, so nouns after an auxiliary are never mangled."""
    return _BASE_FORM.get(word.lower())

def _match_case(original, replacement):
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement

def fix_grammar(text):
    """Local rule-based grammar fix. Instant, offline, no AI.

    Fixes: a/an, subject-verb agreement with pronouns, missing
    apostrophes in common contractions, doubled words, could/would/
    should 'of', did + past tense, have + wrong participle,
    auxiliary patterns (does it does -> does it do, does he has ->
    does he have, can she goes -> can she go, to went -> to go,
    question agreement do she -> does she, has/have doubles),
    there is/are, more + comparative, a few uncountable plurals,
    discuss about / return back / repeat again. Meaning is never
    changed and ambiguous cases are left untouched."""
    if not text:
        return text or ""
    t = text
    # Doubled word ("the the") -- keep "had had"/"that that" (can be valid)
    t = re.sub(r"\b(?!had\b|that\b)(\w+)(\s+)\1\b",
               lambda m: m.group(1), t, flags=re.I)
    # Contractions + simple word fixes
    fixes = dict(_CONTRACTIONS); fixes.update(_WORD_FIXES)
    t = re.sub(r"\b(" + "|".join(fixes) + r")\b",
               lambda m: _match_case(m.group(1), fixes[m.group(1).lower()]),
               t, flags=re.I)
    # could/would/should of -> have
    t = re.sub(r"\b(could|would|should|must)\s+of\b",
               lambda m: m.group(1) + " have", t, flags=re.I)
    # more better -> better
    t = re.sub(r"\bmore\s+(" + "|".join(_COMPARATIVES) + r")\b",
               lambda m: _match_case(m.group(0), m.group(1)), t, flags=re.I)
    # Redundant pairs
    for pat, rep in ((r"\bdiscuss\s+about\b", "discuss"),
                     (r"\breturn\s+back\b", "return"),
                     (r"\brepeat\s+again\b", "repeat"),
                     (r"\brevert\s+back\b", "revert"),
                     (r"\bdescribe\s+about\b", "describe"),
                     (r"\bemphasize\s+on\b", "emphasize"),
                     (r"\bcope\s+up\s+with\b", "cope with"),
                     (r"\bsimilar\s+like\b", "similar to"),
                     (r"\bsame\s+like\b", "same as"),
                     (r"\byesterday\s+night\b", "last night"),
                     (r"\btoday\s+morning\b", "this morning"),
                     (r"\btoday\s+evening\b", "this evening"),
                     (r"\btoday\s+night\b", "tonight"),
                     (r"\byour\s+welcome\b", "you're welcome")):
        t = re.sub(pat, lambda m, r=rep: _match_case(m.group(0), r),
                   t, flags=re.I)
    def _sub(pat, fn):
        nonlocal t
        t = re.sub(pat, fn, t, flags=re.I)
    # Guard against a preceding auxiliary: in "Does she have / Can
    # he go / Does everyone have" the following subject + base verb
    # is CORRECT and must not be "fixed" to has/goes.
    _guard = "".join(r"(?<!\b" + w + r" )" for w in (
        "do", "does", "did", "don't", "doesn't", "didn't", "can",
        "could", "will", "would", "shall", "should", "may", "might",
        "must", "can't", "couldn't", "won't", "wouldn't", "shouldn't",
        "has", "have", "had", "is", "are", "was", "were", "to"))
    # most + superlative / more good|bad / comparative + then
    _sub(r"\bmost\s+(" + "|".join(_SUPERLATIVES) + r")\b",
         lambda m: _match_case(m.group(0), m.group(1)))
    _sub(r"\bmore\s+(good|bad)\b",
         lambda m: _match_case(m.group(0),
                               "better" if m.group(1).lower() == "good"
                               else "worse"))
    _sub(r"\b(" + "|".join(_COMPARATIVES) + r"|more|less|rather|other|sooner)\s+then\b",
         lambda m: m.group(1) + " than")
    # since + duration -> for ("since two days" -> "for two days";
    # "since Monday / since 2020" stay untouched)
    _sub(r"\bsince\s+(the\s+last|last)\s+(\d+|two|three|four|five|six|"
         r"seven|eight|nine|ten)\s+(days|weeks|months|years)\b",
         lambda m: _match_case(m.group(0), "for the last") + " " +
         m.group(2) + " " + m.group(3))
    _sub(r"\bsince\s+(\d+|two|three|four|five|six|seven|eight|nine|ten)"
         r"\s+(days|weeks|months|years|hours|minutes)\b",
         lambda m: _match_case(m.group(0), "for") + " " + m.group(1) +
         " " + m.group(2))
    # listen/wait/tell + pronoun
    _sub(r"\blisten\s+(me|him|her|us|them)\b",
         lambda m: _match_case(m.group(0), "listen to") + " " + m.group(1))
    _sub(r"\bwait\s+(me|him|her|us|them)\b",
         lambda m: _match_case(m.group(0), "wait for") + " " + m.group(1))
    _sub(r"\btell\s+to\s+(me|him|her|us|them)\b",
         lambda m: _match_case(m.group(0), "tell") + " " + m.group(1))
    # its -> it's before a/an/the/not or a verb-ing; their is/are -> there
    _sub(r"\bits\s+(a|an|the|not|very|so|too)\b",
         lambda m: _match_case(m.group(0), "it's") + " " + m.group(1))
    _sub(r"\bits\s+(\w+ing)\b",
         lambda m: _match_case(m.group(0), "it's") + " " + m.group(1))
    _sub(r"\btheir\s+(is|are|was|were)\b",
         lambda m: _match_case(m.group(0), "there") + " " + m.group(1))
    # there is/are agreement with clear quantifiers
    _sub(r"\bthere\s+is\s+(two|three|four|five|six|seven|eight|nine|ten|"
         r"many|several|few|both|multiple|\d{2,})\b",
         lambda m: _match_case(m.group(0), "there are") + " " + m.group(1))
    _sub(r"\bthere\s+was\s+(two|three|four|five|six|seven|eight|nine|ten|"
         r"many|several|few|both|multiple|\d{2,})\b",
         lambda m: _match_case(m.group(0), "there were") + " " + m.group(1))
    _sub(r"\bthere\s+are\s+(a|an|one)\b",
         lambda m: _match_case(m.group(0), "there is") + " " + m.group(1))
    _sub(r"\bthere\s+were\s+(a|an|one)\b",
         lambda m: _match_case(m.group(0), "there was") + " " + m.group(1))
    _sub(r"\bthere\s+is\s+(people|children|men|women|files|problems|"
         r"issues|options|things|ways|days|reasons|questions)\b",
         lambda m: _match_case(m.group(0), "there are") + " " + m.group(1))
    # this/that/these/those, everyone-type, people-type subjects
    _sub(_guard + r"\b(this|that)\s+(are|were|have)\b",
         lambda m: m.group(1) + " " + {"are": "is", "were": "was",
                                        "have": "has"}[m.group(2).lower()])
    _sub(_guard + r"\b(these|those)\s+(is|was|has)\b",
         lambda m: m.group(1) + " " + {"is": "are", "was": "were",
                                        "has": "have"}[m.group(2).lower()])
    _sub(_guard + r"\b(everyone|everybody|someone|somebody|nobody|no one|each)"
         r"\s+(are|were|have|do|don't)\b",
         lambda m: m.group(1) + " " + {"are": "is", "were": "was",
                                        "have": "has", "do": "does",
                                        "don't": "doesn't"}[m.group(2).lower()])
    _sub(_guard + r"\b(people|children|men|women)\s+(is|was|has|does|doesn't)\b",
         lambda m: m.group(1) + " " + {"is": "are", "was": "were",
                                        "has": "have", "does": "do",
                                        "doesn't": "don't"}[m.group(2).lower()])
    _sub(r"\bnews\s+are\b", lambda m: _match_case(m.group(0), "news is"))
    # Double negative after n't: don't know nothing -> anything,
    # doesn't have no money -> any money
    _sub(r"\b(don't|doesn't|didn't|can't|couldn't|won't|wouldn't|"
         r"shouldn't|haven't|hasn't)\s+(\w+)\s+(nothing|nobody|nowhere)\b",
         lambda m: m.group(1) + " " + m.group(2) + " " +
         {"nothing": "anything", "nobody": "anybody",
          "nowhere": "anywhere"}[m.group(3).lower()])
    _sub(r"\b(don't|doesn't|didn't|can't|couldn't|won't|wouldn't|"
         r"shouldn't|haven't|hasn't)\s+(\w+)\s+no\s+(\w+)\b",
         lambda m: m.group(1) + " " + m.group(2) + " any " + m.group(3))
    # between you and I; preposition + subject pronoun at clause end
    _sub(r"\bbetween\s+you\s+and\s+I\b",
         lambda m: _match_case(m.group(0), "between you and me"))
    _sub(r"\b(for|with|to|from|by|about|before|after)\s+"
         r"(I|he|she|we|they)(?=\s*(?:[,.!?;:]|$|\band\b))",
         lambda m: m.group(1) + " " +
         {"i": "me", "he": "him", "she": "her", "we": "us",
          "they": "them"}[m.group(2).lower()])
    # ---- Question / inverted auxiliary agreement ----
    # do she -> does she, does they -> do they, has you -> have you,
    # have he -> has he, is they -> are they, are he -> is he, etc.
    _sub(r"\bdo\s+(he|she|it)\b",
         lambda m: _match_case(m.group(0), "does") + " " + m.group(1))
    _sub(r"\bdoes\s+(I|you|we|they)\b",
         lambda m: _match_case(m.group(0), "do") + " " + m.group(1))
    _sub(r"\bdon't\s+(he|she|it)\b",
         lambda m: _match_case(m.group(0), "doesn't") + " " + m.group(1))
    _sub(r"\bdoesn't\s+(I|you|we|they)\b",
         lambda m: _match_case(m.group(0), "don't") + " " + m.group(1))
    _sub(r"\bhas\s+(I|you|we|they)\b",
         lambda m: _match_case(m.group(0), "have") + " " + m.group(1))
    _sub(r"\bhave\s+(he|she)\b",
         lambda m: _match_case(m.group(0), "has") + " " + m.group(1))
    _sub(r"\bhaven't\s+(he|she|it)\b",
         lambda m: _match_case(m.group(0), "hasn't") + " " + m.group(1))
    _sub(r"\bhasn't\s+(I|you|we|they)\b",
         lambda m: _match_case(m.group(0), "haven't") + " " + m.group(1))
    _sub(r"\bis\s+(you|we|they)\b",
         lambda m: _match_case(m.group(0), "are") + " " + m.group(1))
    _sub(r"\bis\s+I\b", lambda m: _match_case(m.group(0), "am I"))
    _sub(r"\bare\s+(he|she|it)\b",
         lambda m: _match_case(m.group(0), "is") + " " + m.group(1))
    _sub(r"\bare\s+I\b", lambda m: _match_case(m.group(0), "am I"))
    _sub(r"\bwas\s+(you|we|they)\b",
         lambda m: _match_case(m.group(0), "were") + " " + m.group(1))
    _sub(r"\bwere\s+(he|she|it|I)\b",
         lambda m: _match_case(m.group(0), "was") + " " + m.group(1))
    _sub(r"\bwasn't\s+(you|we|they)\b",
         lambda m: _match_case(m.group(0), "weren't") + " " + m.group(1))
    _sub(r"\bweren't\s+(he|she|it|I)\b",
         lambda m: _match_case(m.group(0), "wasn't") + " " + m.group(1))
    # ---- has/have doubles ----
    # "have you have a car?" -> "do you have a car?";
    # "has he have finished?" -> "has he finished?" (drop second have
    # when a participle follows, else the question is do/does + have)
    _participles = set(_PARTICIPLE.values()) | {
        "done", "gone", "seen", "been", "had", "finished", "completed",
        "checked", "updated", "worked", "tried", "started", "stopped"}
    def _have_have(m):
        aux, subj, nxt = m.group(1), m.group(2), m.group(3)
        if nxt.lower() in _participles or nxt.lower().endswith("ed"):
            return f"{aux} {subj} {nxt}"
        do = "does" if subj.lower() in ("he", "she", "it") else "do"
        return f"{_match_case(aux, do)} {subj} have {nxt}"
    _sub(r"\b(has|have)\s+(he|she|it|I|you|we|they)\s+have\s+(\w+)\b",
         _have_have)
    # he has have a car -> he has a car; they have has finished ->
    # they have finished (drop the doubled second auxiliary)
    _sub(r"\b(has|have|had)\s+(have|has)\b",
         lambda m: m.group(1))
    # has/have/had + subject + wrong participle: has he does -> done,
    # have they went -> gone
    _sub(r"\b(have|has|had)\s+(he|she|it|I|you|we|they)\s+(" +
         "|".join(_PARTICIPLE) + r"|does)\b",
         lambda m: m.group(1) + " " + m.group(2) + " " +
         ("done" if m.group(3).lower() == "does"
          else _PARTICIPLE[m.group(3).lower()]))
    # ---- Auxiliary + wrong verb form -> base form ----
    # does it does / does he has / do they goes / did she went /
    # doesn't goes / can he goes / will she has / must went /
    # she does has / he doesn't has (aux adjacent to the verb)
    _aux = (r"(?:do|does|did|don't|doesn't|didn't|can|could|will|would|"
            r"shall|should|may|might|must|cannot|can't|couldn't|won't|"
            r"wouldn't|shouldn't|mustn't)")
    _adv = r"(?:really|always|never|often|usually|just|also|actually)"
    _verbs = "|".join(sorted(_BASE_FORM, key=len, reverse=True))
    def _aux_verb(m):
        base = _base_of(m.group(3))
        if not base:
            return m.group(0)
        mid = (m.group(2) + " ") if m.group(2) else ""
        return f"{m.group(1)} {mid}{base}"
    for _ in range(2):  # twice: "does he has have" -> "does he have"
        # aux + subject (+ adverb) + wrong verb (question order)
        _sub(r"\b(" + _aux + r"(?:\s+not)?)\s+"
             r"((?:he|she|it|I|you|we|they)(?:\s+" + _adv + r")?)\s+(" +
             _verbs + r")\b", _aux_verb)
        # aux + determiner + noun + wrong verb: does the system
        # works / does this app has -> work / have
        _sub(r"\b(" + _aux + r"(?:\s+not)?)\s+"
             r"((?:the|this|that|my|your|his|her|our|their)\s+\w+)\s+(" +
             _verbs + r")\b", _aux_verb)
        # aux (+ adverb) + wrong verb (statement order)
        _sub(r"\b(" + _aux + r"(?:\s+not)?)\s+"
             r"((?:" + _adv + r")?)\s*(" + _verbs + r")\b", _aux_verb)
        _sub(r"\b(has|have|had)\s+(have|has)\b", lambda m: m.group(1))
    # modal / to + be-form: can is -> can be, want to is -> to be
    _sub(r"\b(can|could|will|would|shall|should|may|might|must|to)\s+(" +
         "|".join(_BE_FORMS) + r")\b",
         lambda m: m.group(1) + " be")
    # to + wrong verb: to went / to goes / to has / to does -> base
    _sub(r"\bto\s+(" + _verbs + r")\b",
         lambda m: _match_case(m.group(0), "to") + " " +
         (_base_of(m.group(1)) or m.group(1)))
    # let's + wrong verb: let's goes -> let's go
    _sub(r"\blet's\s+(" + _verbs + r")\b",
         lambda m: _match_case(m.group(0), "let's") + " " +
         (_base_of(m.group(1)) or m.group(1)))
    # Subject-verb agreement with pronouns (guarded, see above)
    _sub(_guard + r"\bI\s+(is|are|were)\b",
         lambda m: "I " + ("am" if m.group(1).lower() != "were" else "was"))
    _sub(_guard + r"\b(you|we|they)\s+(is|was)\b",
         lambda m: m.group(1) + " " +
         ("are" if m.group(2).lower() == "is" else "were"))
    _sub(_guard + r"\b(he|she|it)\s+(are|were)\b",
         lambda m: m.group(1) + " " +
         ("is" if m.group(2).lower() == "are" else "was"))
    _sub(_guard + r"\b(he|she|it)\s+don't\b", lambda m: m.group(1) + " doesn't")
    _sub(_guard + r"\b(I|you|we|they)\s+doesn't\b",
         lambda m: m.group(1) + " don't")
    _sub(_guard + r"\b(I|you|we|they)\s+has\b", lambda m: m.group(1) + " have")
    _sub(_guard + r"\b(he|she|it)\s+have\b", lambda m: m.group(1) + " has")
    _sub(_guard + r"\b(I|you|we|they)\s+does\b", lambda m: m.group(1) + " do")
    _sub(_guard + r"\b(he|she|it)\s+do\b", lambda m: m.group(1) + " does")
    _sub(_guard + r"\b(I|you|we|they)\s+hasn't\b",
         lambda m: m.group(1) + " haven't")
    _sub(_guard + r"\b(he|she|it)\s+haven't\b",
         lambda m: m.group(1) + " hasn't")
    _sub(_guard + r"\b(you|we|they)\s+wasn't\b",
         lambda m: m.group(1) + " weren't")
    _sub(_guard + r"\b(he|she|it|I)\s+weren't\b",
         lambda m: m.group(1) + " wasn't")
    # he/she/it + base verb -> third person
    _sub(_guard + r"\b(he|she|it)\s+(" + "|".join(_THIRD_PERSON) + r")\b",
         lambda m: m.group(1) + " " + _THIRD_PERSON[m.group(2).lower()])
    # everyone-type + base verb -> third person
    _sub(_guard + r"\b(everyone|everybody|someone|somebody|nobody|no one)\s+(" +
         "|".join(_THIRD_PERSON) + r")\b",
         lambda m: m.group(1) + " " + _THIRD_PERSON[m.group(2).lower()])
    # I/you/we/they + third-person form -> base: they goes/wants/works,
    # we does, you has (has/does above; this covers every known verb)
    _third_to_base = {v: k for k, v in _THIRD_PERSON.items()}
    _sub(_guard + r"\b(I|you|we|they|people|children|men|women)\s+(" +
         "|".join(sorted(_third_to_base, key=len, reverse=True)) + r")\b",
         lambda m: m.group(1) + " " + _third_to_base[m.group(2).lower()])
    # pronoun + be + wrong verb: he is go -> he goes, they are go ->
    # they go, he is goes/has -> he goes/has, she is went -> she went.
    # like/mean/close/open/clean/clear excluded: "she is like her
    # mother", "he is mean", "it is close" are correct as spoken.
    _be_exclude = {"like", "mean", "close", "open", "clean", "clear"}
    _be_verbs = [v for v in _THIRD_PERSON if v not in _be_exclude]
    def _be_base(m):
        subj, verb = m.group(1), m.group(3).lower()
        if subj.lower() in ("he", "she", "it"):
            return f"{subj} {_THIRD_PERSON[verb]}"
        return f"{subj} {verb}"
    _sub(_guard + r"\b(he|she|it|I|you|we|they)\s+(is|am|are)\s+(" +
         "|".join(_be_verbs) + r")\b", _be_base)
    # present be + third-person form: he is goes/has -> he goes/has,
    # they are goes/has -> they go/have (was/were + goes is left
    # alone -- dropping was would change the tense)
    _sub(_guard + r"\b(he|she|it|I|you|we|they)\s+(is|am|are)\s+(" +
         "|".join(sorted(_third_to_base, key=len, reverse=True)) + r")\b",
         lambda m: m.group(1) + " " +
         (_third_to_base.get(m.group(3).lower(), m.group(3))
          if m.group(1).lower() not in ("he", "she", "it")
          else m.group(3)))
    # be + past: she is went / they were came -> she went / they came
    _sub(_guard + r"\b(he|she|it|I|you|we|they)\s+"
         r"(is|am|are|was|were)\s+(went|came)\b",
         lambda m: m.group(1) + " " + m.group(3))
    # did (not) + past tense -> base
    _sub(r"\b(did(?:\s+not|n't)?)\s+(" + "|".join(_DID_BASE) + r")\b",
         lambda m: m.group(1) + " " + _DID_BASE[m.group(2).lower()])
    # have/has/had + wrong participle (incl. does -> done:
    # they have does it -> they have done it)
    _sub(r"\b(have|has|had)\s+(" + "|".join(_PARTICIPLE) + r"|does)\b",
         lambda m: m.group(1) + " " +
         ("done" if m.group(2).lower() == "does"
          else _PARTICIPLE[m.group(2).lower()]))
    # a/an before vowel/consonant sound (common exceptions kept)
    _sub(r"\ba\s+([aeiou][a-z]*)\b",
         lambda m: m.group(0) if m.group(1).lower().startswith(
             ("uni", "use", "usu", "euro", "one", "once"))
         else _match_case(m.group(0), "an") + " " + m.group(1))
    _sub(r"\ban\s+([^aeiou\s][a-z]*)\b",
         lambda m: m.group(0) if m.group(1).lower().startswith(
             ("hour", "honest", "honour", "honor", "heir"))
         else _match_case(m.group(0), "a") + " " + m.group(1))
    t = re.sub(r"\ban\s+(hour|honest|honour|honor|heir)\b",
               lambda m: _match_case(m.group(0), "an") + " " + m.group(1),
               t, flags=re.I)
    # Capital I (cleanup may be off while grammar is on)
    t = re.sub(r"\bi\b", "I", t)
    t = re.sub(r"\bi'(m|ve|ll|d)\b",
               lambda m: "I'" + m.group(1).lower(), t, flags=re.I)
    return t


# Spoken phrase -> replacement. Longest phrases first in the regex below.
# Prefix symbols (@/#) attach to the following word; punctuation attaches
# to the preceding word; line breaks have no surrounding spaces.
_SYMBOL_COMMANDS = (
    ("new paragraph", "\n\n"),
    ("at the rate", "@"),
    ("at rate", "@"),
    ("at sign", "@"),
    # Whisper often mishears "at sign" as "add sign" (Harshal, 30 Dec).
    ("add sign", "@"),
    ("at sine", "@"),
    ("add sine", "@"),
    ("ad sign", "@"),
    ("at symbol", "@"),
    ("add symbol", "@"),
    ("hash tag", "#"),
    ("hashtag", "#"),
    ("hash sign", "#"),
    ("hash symbol", "#"),
    ("new line", "\n"),
    ("full stop", "."),
    ("question mark", "?"),
    ("exclamation mark", "!"),
    ("exclamation point", "!"),
    ("open parenthesis", "("),
    ("close parenthesis", ")"),
    ("open bracket", "("),
    ("close bracket", ")"),
    ("open quote", '"'),
    ("close quote", '"'),
    ("dollar sign", "$"),
    ("rupee sign", "\u20b9"),
    ("percent sign", "%"),
    ("plus sign", "+"),
    ("equals sign", "="),
    ("underscore", "_"),
    ("backslash", "\\"),
    ("ampersand", "&"),
    ("asterisk", "*"),
    ("semicolon", ";"),
    ("hyphen", "-"),
    ("slash", "/"),
    ("colon", ":"),
    ("comma", ","),
    ("period", "."),
)
_SYMBOL_RE = re.compile(
    r"\b(" + "|".join(re.escape(p) for p, _ in _SYMBOL_COMMANDS) + r")\b[,.!?]?",
    re.I)
_SYMBOL_MAP = dict(_SYMBOL_COMMANDS)

def apply_symbol_commands(text, capitalize=False):
    """Replace spoken symbol/formatting commands with the actual marks.

    Examples: 'at sign AirScript' -> '@AirScript', 'hash tag release' ->
    '#release', 'hello new line world' -> 'hello\\nworld',
    'done full stop' -> 'done.'. A punctuation mark Whisper already
    added after the command phrase is consumed, so 'full stop.' does
    not become '..'. Ordinary words are untouched: only the explicit
    command phrases above match (bare 'at'/'hash' never do)."""
    if not text:
        return text or ""
    t = _SYMBOL_RE.sub(lambda m: _SYMBOL_MAP[m.group(1).lower()], text)
    # Attach prefix symbols to the following word: '@ AirScript' -> '@AirScript'.
    t = re.sub(r"([@#$₹+])\s+(?=\w)", r"\1", t)
    t = re.sub(r"(\()\s+", r"\1", t)
    # Joiners sit tight between words: 'file underscore name' -> file_name.
    t = re.sub(r"(?<=\w)\s+([/_\\-])\s+(?=\w)", r"\1", t)
    # Punctuation attaches to the preceding word; one space after it.
    t = re.sub(r"\s+([,.!?;:%\)])", r"\1", t)
    t = re.sub(r"([,.!?;:])(?=\w)", r"\1 ", t)
    # No spaces around line breaks; collapse other runs of spaces.
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n[ \t]+", "\n", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = t.strip()
    if capitalize and t:
        t = re.sub(r"(^|[.!?]\s+|\n+)([a-z])",
                   lambda m: m.group(1) + m.group(2).upper(), t)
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

def add_vocabulary_terms(existing, entered):
    """Add entered term(s) to custom vocabulary.

    Returns (value, added, duplicates): value is the normalised
    comma-separated vocabulary, added/duplicates are term lists in
    entered order (case-insensitive duplicate check, entered spelling
    kept in the message). The 50-term cap from normalize_vocabulary
    applies; terms beyond it are reported as neither added nor
    duplicate, so the caller can say the list is full."""
    current = normalize_vocabulary(existing)
    seen = {t.casefold() for t in current}
    added, duplicates = [], []
    for term in normalize_vocabulary(entered):
        if term.casefold() in seen:
            duplicates.append(term)
        elif len(current) < 50:
            current.append(term); seen.add(term.casefold()); added.append(term)
    return ", ".join(current), added, duplicates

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
