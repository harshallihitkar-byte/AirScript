import json, os, tempfile, unittest
from core import Config, clean_text, parse_hotkey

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

if __name__ == "__main__":
    unittest.main()
