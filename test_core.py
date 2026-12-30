import json, os, tempfile, unittest, zipfile
import updater
from core import APP_BUILD, APP_VERSION, version_label
from core import (MODELS, MODEL_LABELS, Config, dropdown_toggle_action, add_vocabulary_terms, apply_symbol_commands,
                  clean_text, fix_grammar,
                  download_percent, downloaded_model_path, format_bytes,
                  mic_level_amplitude,
                  is_model_downloaded, local_model_dir,
                  model_from_label, model_label, model_repo_id,
                  normalize_vocabulary, parse_hotkey, pill_position, ribbon_points,
                  transcribe_options, trim_silence, vocabulary_prompt)

class TestClean(unittest.TestCase):
    def test_fillers_and_punct(self):
        self.assertEqual(clean_text("um hello world uh this is a test"),
                         "Hello world this is a test.")
    def test_empty(self): self.assertEqual(clean_text("  "), "")
    def test_capital_i_and_sentences(self):
        self.assertEqual(clean_text("i went home. then i slept"),
                         "I went home. Then I slept.")
    def test_keeps_question(self):
        self.assertEqual(clean_text("are you ready?"), "Are you ready?")
    def test_space_before_punct(self):
        self.assertEqual(clean_text("hello , world !"), "Hello, world!")

class TestRibbon(unittest.TestCase):
    def test_tapered_ends_and_bounds(self):
        pts = ribbon_points(92, 24, phase=1.3, amplitude=6.0)
        xs, ys = pts[0::2], pts[1::2]
        self.assertEqual(len(xs), 41)
        # Both ends settle on the centre line, inside the pill.
        self.assertAlmostEqual(ys[0], 12.0)
        self.assertAlmostEqual(ys[-1], 12.0)
        self.assertGreater(xs[0], 12)          # clear of the left cap
        self.assertLess(xs[-1], 80)            # clear of the right cap
        self.assertTrue(all(12 - 6.0 <= y <= 12 + 6.0 for y in ys))
        self.assertGreater(max(abs(y - 12) for y in ys), 3)  # real wave

    def test_zero_amplitude_is_flat_and_phase_flows(self):
        flat = ribbon_points(92, 24, phase=2.0, amplitude=0)
        self.assertTrue(all(y == 12.0 for y in flat[1::2]))
        a = ribbon_points(92, 24, phase=0.0, amplitude=6.0)
        b = ribbon_points(92, 24, phase=0.8, amplitude=6.0)
        self.assertNotEqual(a[1::2], b[1::2])  # wave moves with phase
        # Echo strands stay within their scaled amplitude.
        echo = ribbon_points(92, 24, phase=0.5, amplitude=6.0,
                             phase_offset=-0.55, amplitude_scale=0.88)
        self.assertTrue(all(abs(y - 12) <= 6.0 * 0.88 + 1e-9
                            for y in echo[1::2]))

    def test_pill_exact_bottom_centre_of_work_area(self):
        # Full 1920x1080 work area: pill centre == screen centre.
        x, y = pill_position((0, 0, 1920, 1080), 92, 24)
        self.assertEqual((x, y), (914, 1038))
        self.assertEqual(x + 46, 960)
        # Side taskbar (work area starts at x=64): still exact centre
        # of the usable area, never left of it.
        x, y = pill_position((64, 0, 1920, 1040), 92, 24)
        self.assertEqual(x + 46, (64 + 1920) // 2)
        self.assertEqual(y, 1040 - 24 - 18)

    def test_mic_level_amplitude_follows_voice(self):
        # Silence/room tone: almost flat, not a continuous wave.
        self.assertEqual(mic_level_amplitude(0.0), 0.5)
        self.assertEqual(mic_level_amplitude(0.005), 0.5)
        self.assertEqual(mic_level_amplitude(None), 0.5)
        # Quiet < normal < loud speech, capped at pill height.
        quiet = mic_level_amplitude(0.03)
        normal = mic_level_amplitude(0.1)
        loud = mic_level_amplitude(0.3)
        self.assertTrue(0.5 < quiet < normal < loud <= 6.0)
        self.assertGreater(normal, 3.5)
        self.assertEqual(mic_level_amplitude(1.0), 6.0)

class TestHotkey(unittest.TestCase):
    def test_ctrl_alt(self):
        mods, trig = parse_hotkey("ctrl+alt")
        self.assertEqual(mods, frozenset({"ctrl"})); self.assertEqual(trig, "alt")
    def test_ctrl_shift_space(self):
        mods, trig = parse_hotkey("Ctrl+Shift+Space")
        self.assertEqual(mods, frozenset({"ctrl", "shift"})); self.assertEqual(trig, "space")
    def test_bad(self):
        for h in ("", "banana", "a", "ctrl+ctrl"):
            with self.assertRaises(ValueError): parse_hotkey(h)

class TestConfig(unittest.TestCase):
    def test_defaults(self):
        c = Config(); self.assertEqual(c.model, "small"); self.assertEqual(c.hotkey, "ctrl+alt")
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            Config(hotkey="ctrl+shift+space", model="base", cleanup=False).save(p)
            c = Config.load(p)
            self.assertEqual((c.hotkey, c.model, c.cleanup), ("ctrl+shift+space", "base", False))
    def test_missing_and_corrupt_give_defaults(self):
        self.assertEqual(Config.load("/nonexistent/config.json").model, "small")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json"); open(p, "w").write("{not json")
            self.assertEqual(Config.load(p).model, "small")
    def test_unknown_keys_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            json.dump({"model": "tiny", "surprise": 1}, open(p, "w"))
            self.assertEqual(Config.load(p).model, "tiny")
    def test_invalid_model_rejected_on_save(self):
        with self.assertRaises(ValueError): Config(model="huge").validate()

    def test_removed_model_config_migrates_to_prime(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            json.dump({"model": "medium", "hotkey": "ctrl+shift"},
                      open(p, "w"))
            c = Config.load(p)
            self.assertEqual(c.model, "small")       # Prime
            self.assertEqual(c.hotkey, "ctrl+shift")  # settings kept


class TestVocabulary(unittest.TestCase):
    def test_normalize_dedupe(self):
        self.assertEqual(normalize_vocabulary(" Harshal, frameverse911; Harshal\nPower Automate "),
                         ["Harshal", "frameverse911", "Power Automate"])
    def test_prompt_and_options(self):
        self.assertIn("Harshal", vocabulary_prompt("Harshal"))
        self.assertIsNone(vocabulary_prompt(""))
        o = transcribe_options("Harshal, Bikham", supports_hotwords=True)
        self.assertEqual(o["language"], "en"); self.assertEqual(o["beam_size"], 3)
        self.assertTrue(o["vad_filter"]); self.assertFalse(o["condition_on_previous_text"])
        self.assertEqual(o["hotwords"], "Harshal, Bikham")
        self.assertNotIn("hotwords", transcribe_options("Harshal"))
        self.assertNotIn("initial_prompt", transcribe_options(""))
    def test_add_terms_confirmation_and_duplicate(self):
        value, added, dup = add_vocabulary_terms("", "AirScript")
        self.assertEqual((value, added, dup), ("AirScript", ["AirScript"], []))
        # Same word again (any case) is a duplicate, value unchanged.
        value, added, dup = add_vocabulary_terms(value, "airscript")
        self.assertEqual((value, added, dup), ("AirScript", [], ["airscript"]))
        # Mixed new + duplicate in one entry.
        value, added, dup = add_vocabulary_terms(value, "Harshal, AirScript")
        self.assertEqual(value, "AirScript, Harshal")
        self.assertEqual(added, ["Harshal"]); self.assertEqual(dup, ["AirScript"])
    def test_config_vocab_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            Config(custom_vocabulary="Harshal, Harshal, Bikham").save(p)
            self.assertEqual(Config.load(p).custom_vocabulary, "Harshal, Bikham")

class TestTrimSilence(unittest.TestCase):
    def test_trims_leading_trailing(self):
        sr = 16000
        audio = [0.0]*sr + [0.2]*sr + [0.0]*sr
        trimmed = trim_silence(audio, sr)
        self.assertLess(len(trimmed), len(audio))
        self.assertGreaterEqual(len(trimmed), sr)          # speech kept
        self.assertLess(len(trimmed), sr + sr//2)          # most silence gone
    def test_silence_unchanged_for_vad(self):
        audio = [0.0]*16000
        self.assertEqual(len(trim_silence(audio, 16000)), 16000)
    def test_empty(self):
        self.assertEqual(trim_silence([], 16000), [])

class TestUpdater(unittest.TestCase):
    def test_parse_build(self):
        self.assertEqual(updater.parse_build_number("build-7"), 7)
        self.assertIsNone(updater.parse_build_number("v1.0"))
        self.assertIsNone(updater.parse_build_number(None))
        self.assertGreaterEqual(APP_BUILD, 22)
    def test_version_label_mapping(self):
        # Display version is year-based; internal build keeps counting.
        self.assertEqual(version_label(21), "2026.01")
        self.assertEqual(version_label(22), "2026.02")
        self.assertEqual(version_label(30), "2026.10")
        self.assertEqual(version_label(31), "2026.11")
        self.assertEqual(version_label(20), "build-20")  # pre-scheme
        self.assertEqual(APP_VERSION, version_label(APP_BUILD))
        # Updater accepts display-version tags as the same build
        # (current scheme) and legacy build-<n> tags (old releases).
        self.assertEqual(updater.parse_build_number("2026.01"), 21)
        self.assertEqual(updater.parse_build_number("v2026.02"), 22)
        self.assertEqual(updater.parse_build_number("2026.15"), 35)
        self.assertEqual(updater.parse_build_number("2026.16"), 36)
        self.assertEqual(updater.parse_build_number("build-35"), 35)
        self.assertIsNone(updater.parse_build_number("2026.00"))
    def test_select_asset(self):
        rel = {"assets": [{"name": "other.zip"}, {"name": updater.ASSET_NAME, "url": "u"}]}
        self.assertEqual(updater.select_asset(rel)["url"], "u")
        self.assertIsNone(updater.select_asset({"assets": []}))
    def test_stage_zip_requires_exe_and_rejects_slip(self):
        with tempfile.TemporaryDirectory() as d:
            good = os.path.join(d, "good.zip")
            with zipfile.ZipFile(good, "w") as z:
                z.writestr("AirScript.exe", b"MZ"); z.writestr("config.json", "{}")
            out = updater.stage_zip(good, os.path.join(d, "new"))
            self.assertTrue(os.path.isfile(os.path.join(out, "AirScript.exe")))
            bad = os.path.join(d, "bad.zip")
            with zipfile.ZipFile(bad, "w") as z:
                z.writestr("../evil.exe", b"MZ")
            with self.assertRaises(updater.UpdateError):
                updater.stage_zip(bad, os.path.join(d, "new2"))
            noexe = os.path.join(d, "noexe.zip")
            with zipfile.ZipFile(noexe, "w") as z:
                z.writestr("readme.txt", "hi")
            with self.assertRaises(updater.UpdateError):
                updater.stage_zip(noexe, os.path.join(d, "new3"))
    def test_install_script_preserves_without_backup(self):
        script = updater.build_install_script(
            r"C:\AirScript", r"C:\Temp\new", 22, 1234)
        # No backup folder is created; preserved files are excluded
        # from the copy instead, and old backup folders are removed.
        self.assertNotIn('set "BACKUP=', script)
        self.assertNotIn('robocopy "%BASE%"', script)
        self.assertIn("/XF config.json airscript.log", script)
        self.assertIn(".backup-build*", script)
        self.assertIn("config.json", script)
        self.assertIn("1234", script)
        # build-13: batch/cmd installer, NOT PowerShell (hidden PS was
        # silently blocked on the user's PC; no log ever appeared).
        # Log must be in the app folder; verify exe hash via certutil.
        self.assertNotIn("powershell", script.lower())
        for needle in ("/R:2", "/W:1", "/IS", "/IT", "certutil",
                       "taskkill", "airscript-update.log",
                       r"%BASE%\airscript-update.log", "robocopy"):
            self.assertIn(needle, script)
    def test_installer_runs_without_command_prompt(self):
        # 2026.19: no visible/minimised console. The batch file runs
        # directly under cmd with CREATE_NO_WINDOW + SW_HIDE, stdio
        # to DEVNULL; logging to airscript-update.log is unchanged.
        import subprocess as sp
        cmd = updater.installer_command(r"C:\AirScript\airscript-updater.bat")
        self.assertEqual(cmd[0], "cmd.exe")
        self.assertNotIn("start", cmd)
        self.assertNotIn("/min", cmd)
        kwargs = updater.installer_popen_kwargs(r"C:\AirScript")
        self.assertTrue(kwargs["creationflags"] & 0x08000000)  # NO_WINDOW
        self.assertIs(kwargs["stdout"], sp.DEVNULL)
        self.assertIs(kwargs["stderr"], sp.DEVNULL)
        self.assertIs(kwargs["stdin"], sp.DEVNULL)
    def test_settings_heading_descender_room(self):
        # 2026.19: Settings 'g' still cut after pady=6, so the
        # heading gets an explicit 62px box and a lower subtitle.
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "app.py"), encoding="utf-8") as f:
            app = f.read()
        self.assertIn('"Settings", (SERIF, 26, "bold")', app)
        self.assertIn("height=62", app)
        self.assertIn('cx, 158, "Dictation, model and updates"', app)
    def test_pill_single_clean_border_same_transparency(self):
        # 2026.20: pill border looked glitchy/blurry because four
        # lines (edge + hairline + sheen + shade) stacked at 92x24.
        # Now one border line only, same glass alpha/size/ribbon.
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "app.py"), encoding="utf-8") as f:
            app = f.read()
        draw = app[app.index("    def _draw_pill(self):"):]
        draw = draw[:draw.index("\n    def ", 10)]
        self.assertEqual(draw.count("create_polygon"), 1)
        self.assertNotIn("create_line", draw)
        self.assertNotIn("glass_sheen", draw)
        self.assertNotIn("glass_shade", draw)
        self.assertIn("glass_alpha=0.58", app)   # transparency kept
        self.assertIn("glass_alpha=0.62", app)
        self.assertIn("W, H = 92, 24", app)      # size kept
    def test_cleanup_old_backups_only_exact_siblings(self):
        with tempfile.TemporaryDirectory() as d:
            base = os.path.join(d, "AirScript")
            os.makedirs(base)
            for name in ("AirScript.backup-build7",
                         "AirScript.backup-build21",
                         "AirScript.backup-buildX",
                         "Other.backup-build7"):
                os.makedirs(os.path.join(d, name))
            open(os.path.join(d, "AirScript.backup-build9"), "w").close()
            removed = updater.cleanup_old_backups(base)
            self.assertEqual(len(removed), 2)
            self.assertTrue(os.path.isdir(base))
            self.assertTrue(os.path.isdir(
                os.path.join(d, "AirScript.backup-buildX")))
            self.assertTrue(os.path.isdir(
                os.path.join(d, "Other.backup-build7")))
            self.assertTrue(os.path.isfile(
                os.path.join(d, "AirScript.backup-build9")))
    def test_old_config_with_token_key_still_loads(self):
        # build-7 configs may carry a github_token key; it is ignored now
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"hotkey": "ctrl+alt", "github_token": "abc"}')
            self.assertEqual(Config.load(p).hotkey, "ctrl+alt")



class TestSymbolCommands(unittest.TestCase):
    def test_at_and_hash_attach(self):
        self.assertEqual(apply_symbol_commands("message at sign AirScript please"),
                         "message @AirScript please")
        self.assertEqual(apply_symbol_commands("hash tag release notes"),
                         "#release notes")
        self.assertEqual(apply_symbol_commands("at the rate AirScript"), "@AirScript")
        # Misheard variants of "at sign" still give @.
        for heard in ("add sign", "at sine", "add sine", "ad sign", "at rate",
                      "add symbol"):
            self.assertEqual(
                apply_symbol_commands(f"message {heard} AirScript"),
                "message @AirScript")
    def test_line_breaks(self):
        self.assertEqual(apply_symbol_commands("hello new line world", capitalize=True),
                         "Hello\nWorld")
        self.assertEqual(apply_symbol_commands("one new paragraph two", capitalize=True),
                         "One\n\nTwo")
    def test_punctuation_no_doubling(self):
        self.assertEqual(apply_symbol_commands("done full stop."), "done.")
        self.assertEqual(apply_symbol_commands("ready question mark"), "ready?")
        self.assertEqual(apply_symbol_commands("hello comma world"), "hello, world")
    def test_ordinary_words_untouched(self):
        self.assertEqual(apply_symbol_commands("meet at home hash browns"),
                         "meet at home hash browns")
    def test_config_toggle_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            Config(symbol_commands=False).save(p)
            self.assertFalse(Config.load(p).symbol_commands)
            self.assertTrue(Config().symbol_commands)

class TestModelLabels(unittest.TestCase):
    def test_labels_roundtrip(self):
        self.assertEqual(model_label("small"), "Prime \u2014 Large \u00b7 Recommended \u00b7 500MB")
        self.assertEqual(model_from_label("Swift \u2014 Base \u00b7 Fast \u00b7 145MB"), "base")
        # Only Swift Mini / Swift / Prime remain.
        self.assertEqual(MODELS, ("tiny", "base", "small"))
        self.assertEqual(list(MODEL_LABELS), ["tiny", "base", "small"])
        self.assertEqual(model_from_label("small"), "small")

class TestDropdownToggle(unittest.TestCase):
    def test_open_close_open(self):
        self.assertEqual(dropdown_toggle_action(False, None), "open")
        self.assertEqual(dropdown_toggle_action(True, None), "close")
        self.assertEqual(dropdown_toggle_action(False, 2.0), "open")
    def test_focus_out_click_does_not_reopen(self):
        # Clicking picker while open: FocusOut closes, then the same
        # click arrives <0.3s later and must stay closed.
        self.assertEqual(dropdown_toggle_action(False, 0.05), "ignore")
        self.assertEqual(dropdown_toggle_action(False, 0.29), "ignore")
        self.assertEqual(dropdown_toggle_action(False, 0.3), "open")

class TestModelDownload(unittest.TestCase):
    def test_repo_id(self):
        self.assertEqual(model_repo_id("small"), "Systran/faster-whisper-small")
        self.assertEqual(model_repo_id("base"),
                         "Systran/faster-whisper-base")

    def test_not_downloaded_anywhere(self):
        with tempfile.TemporaryDirectory() as base, \
                tempfile.TemporaryDirectory() as home:
            self.assertFalse(is_model_downloaded("small", base, env={}, home=home))
            self.assertIsNone(downloaded_model_path("small", base, env={}, home=home))

    def test_local_models_folder_counts(self):
        with tempfile.TemporaryDirectory() as base, \
                tempfile.TemporaryDirectory() as home:
            path = local_model_dir(base, "base")
            os.makedirs(path)
            open(os.path.join(path, "model.bin"), "wb").close()
            self.assertTrue(is_model_downloaded("base", base, env={}, home=home))
            self.assertEqual(downloaded_model_path("base", base, env={}, home=home), path)
            self.assertFalse(is_model_downloaded("small", base, env={}, home=home))

    def test_hf_cache_from_earlier_builds_counts(self):
        with tempfile.TemporaryDirectory() as base, \
                tempfile.TemporaryDirectory() as home:
            snap = os.path.join(home, ".cache", "huggingface", "hub",
                                "models--Systran--faster-whisper-small",
                                "snapshots", "abc123")
            os.makedirs(snap)
            open(os.path.join(snap, "model.bin"), "wb").close()
            self.assertEqual(
                downloaded_model_path("small", base, env={}, home=home), snap)

    def test_progress_math(self):
        self.assertEqual(download_percent(0, 100), 0)
        self.assertEqual(download_percent(42, 100), 42)
        self.assertEqual(download_percent(150, 100), 100)
        self.assertEqual(download_percent(10, 0), 0)
        self.assertEqual(format_bytes(500 * 1024 * 1024), "500.0 MB")
        self.assertEqual(format_bytes(1536 * 1024 * 1024), "1.5 GB")

if __name__ == "__main__":
    unittest.main()


class TestGrammar(unittest.TestCase):
    def test_examples(self):
        cases = [
            ("I is going to office and he don't know about it.",
             "I am going to office and he doesn't know about it."),
            ("She go to school every day but yesterday she did not went.",
             "She goes to school every day but yesterday she did not go."),
            ("I could of finished it, but their was alot of work.",
             "I could have finished it, but there was a lot of work."),
            ("We have went to a apple store and bought an book.",
             "We have gone to an apple store and bought a book."),
            ("The the report is more better then before.",
             "The report is better than before."),
            ("I dont think he have the informations.",
             "I don't think he has the information."),
        ]
        for src, want in cases:
            self.assertEqual(fix_grammar(src), want, src)
    def test_auxiliary_patterns(self):
        # Harshal, 30 Dec: "So what does it does exactly?" passed
        # through unchanged -- auxiliary + wrong verb form patterns.
        cases = [
            ("So what does it does exactly?",
             "So what does it do exactly?"),
            ("Does he has a car?", "Does he have a car?"),
            ("She does has it.", "She does have it."),
            ("He doesn't has it.", "He doesn't have it."),
            ("They has does it.", "They have done it."),
            ("Has he does it?", "Has he done it?"),
            ("Have you have a car?", "Do you have a car?"),
            ("Has he have a car?", "Does he have a car?"),
            ("Has he have finished?", "Has he finished?"),
            ("He has have a car.", "He has a car."),
            ("How does it works?", "How does it work?"),
            ("Do she goes?", "Does she go?"),
            ("Does they has it?", "Do they have it?"),
            ("What do it does?", "What does it do?"),
            ("Can he goes?", "Can he go?"),
            ("Will she has it?", "Will she have it?"),
            ("She should has it.", "She should have it."),
            ("It cannot goes there.", "It cannot go there."),
            ("He does not has it.", "He does not have it."),
            ("Does the system works?", "Does the system work?"),
            ("Does this app has it?", "Does this app have it?"),
            ("Does it processes data?", "Does it process data?"),
            ("Did you checked it?", "Did you check it?"),
            ("I want to went home.", "I want to go home."),
            ("Let's goes home.", "Let's go home."),
            ("They goes home and we wants it.",
             "They go home and we want it."),
            ("Everyone are happy and people is happy.",
             "Everyone is happy and people are happy."),
            ("He is go home.", "He goes home."),
            ("She is went home.", "She went home."),
            ("There is two files.", "There are two files."),
            ("Their is a problem.", "There is a problem."),
            ("It is more better then before.",
             "It is better than before."),
            ("Since two days I am waiting.",
             "For two days I am waiting."),
            ("Yesterday night I went.", "Last night I went."),
            ("I don't know nothing.", "I don't know anything."),
            ("He doesn't have no money.",
             "He doesn't have any money."),
            ("Your welcome.", "You're welcome."),
            ("Its a good day.", "It's a good day."),
            ("Listen me please.", "Listen to me please."),
            ("Between you and I, it is fine.",
             "Between you and me, it is fine."),
            ("Is they going?", "Are they going?"),
            ("Has you finished?", "Have you finished?"),
        ]
        for src, want in cases:
            self.assertEqual(fix_grammar(src), want, src)
    def test_untouched_when_correct(self):
        s = "She goes to school and they have finished the work."
        self.assertEqual(fix_grammar(s), s)
        self.assertEqual(fix_grammar(""), "")
        # Inverted subjects after an auxiliary take the base verb:
        # these must NOT become has/goes/does.
        for s in ("Does she have a car?", "He does have it.",
                  "What does it do?", "Can he go?",
                  "Does everyone have it?", "Does this app have it?",
                  "Has she finished?", "Have they finished?",
                  "She is like her mother.", "He is mean.",
                  "It is close.", "There are two files.",
                  "There is a file.", "Since Monday, I have waited.",
                  "I don't know anything.", "Your house is big.",
                  "Its colour is red.", "Better than before.",
                  "The best option.", "Listen to me.",
                  "Give it to him.", "She has done it.",
                  "I could have finished it."):
            self.assertEqual(fix_grammar(s), s, s)
    def test_config_toggle_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            Config(grammar_fix=False).save(p)
            self.assertFalse(Config.load(p).grammar_fix)
            self.assertTrue(Config().grammar_fix)
