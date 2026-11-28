import unittest

from mintpower.transforms import TRANSFORMS, evaluate, markdown_table


class TransformsTest(unittest.TestCase):
    def test_arithmetic(self):
        self.assertEqual(evaluate("7 × (3 + 2)"), "35")
        for value in ("1/0", "2**1000000000", "print(2)", "1e999"):
            with self.assertRaises(ValueError):
                evaluate(value)

    def test_tables(self):
        self.assertEqual(markdown_table("A\tB\n1\t2"), "| A | B |\n| --- | --- |\n| 1 | 2 |")
        self.assertEqual(TRANSFORMS["Tab-separated table to CSV"]('a\tb,c'), 'a,"b,c"\r\n')
        with self.assertRaises(ValueError):
            markdown_table("a\tb\nc")

    def test_pdf_and_json(self):
        self.assertEqual(TRANSFORMS["Join wrapped PDF lines"]("exam-\nple\ncontinues"), "example continues")
        self.assertEqual(TRANSFORMS["Format JSON"]('{"a":1}'), '{\n  "a": 1\n}')

    def test_paired_peer_list_excludes_invalid_bus_path_ids(self):
        from mintpower.app import share
        self.assertEqual(list(share.paired_devices("abc123 My Phone\n../unsafe Reject\n")),
                         [("abc123", "My Phone")])

    def test_ollama_disabled_and_cloud_models_filtered(self):
        from mintpower.app import ollama
        from mintpower.config import defaults, validate
        self.assertFalse(defaults()["enabled"]["ollama"])
        self.assertFalse(validate({"version": 1, "enabled": {}})["enabled"]["ollama"])
        self.assertEqual(ollama.local_names({"models": [
            {"name": "local:latest", "size": 100},
            {"name": "example-cloud", "size": 100},
            {"name": "remote", "size": 100, "remote_host": "example.invalid"},
        ]}), ["local:latest"])

    def test_unit_conversions(self):
        from mintpower.transforms import convert_units
        self.assertEqual(convert_units("32 f to c"), "0 C")
        self.assertEqual(convert_units("1 km to m"), "1000 m")
        with self.assertRaises(ValueError):
            convert_units("1 km to lb")

    def test_saved_history_deduplicates_and_skips_removed_files(self):
        import os
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from mintpower import history
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
            path = Path(folder) / "test.png"
            path.touch()
            history.remember("screenshots", path)
            history.remember("screenshots", path)
            self.assertEqual(history.read_paths("screenshots"), [str(path)])
            path.unlink()
            self.assertEqual(history.read_paths("screenshots"), [])

    def test_duplicate_scan_leaves_files_intact(self):
        from pathlib import Path
        import tempfile
        import threading
        from mintpower.app import duplicates
        with tempfile.TemporaryDirectory() as root_name:
            root = Path(root_name)
            (root / "a").write_text("same")
            (root / "b").write_text("same")
            (root / "c").write_text("else")
            (root / "link").symlink_to(root / "a")
            groups, errors, limited = duplicates.groups_in(root, threading.Event())
            self.assertEqual([set(group) for group in groups], [{root / "a", root / "b"}])
            self.assertFalse(errors or limited)
            self.assertEqual(len(list(root.iterdir())), 4)

    def test_emoji_unicode_and_history_limits(self):
        from mintpower.app import clipboard_hub
        catalog = clipboard_hub.emoji_catalog()
        self.assertGreater(len(catalog), 3700)
        self.assertTrue(any(glyph == "👩🏽‍💻" for glyph, _, _, _ in catalog))
        history = clipboard_hub.History()
        history.maximum = 2
        history.add("text", "first", b"first")
        history.items[0].pinned = True
        history.add("text", "second", b"second")
        history.add("text", "third", b"third")
        history.add("text", "third", b"third")
        self.assertEqual([item.value for item in history.items], ["third", "first"])

    def test_visual_capture_bounds_clamp_and_reject_clicks(self):
        from mintpower.app import snipper
        self.assertEqual(snipper.bounds((120, 90), (-8, 10), 100, 80), (0, 10, 100, 70))
        self.assertIsNone(snipper.bounds((8, 8), (8, 8), 100, 80))
