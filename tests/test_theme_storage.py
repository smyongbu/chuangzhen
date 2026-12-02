"""主题持久化沿用配置原子写入及旧配置兼容边界。"""
import json
from pathlib import Path
import tempfile
import unittest

from window_manager.storage import StateStore, StorageError


class ThemeStorageTests(unittest.TestCase):
    def test_old_config_defaults_to_system(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.update({"displayUnit": "percent"})
            payload = json.loads(store.path.read_text(encoding="utf-8"))
            del payload["state"]["theme"]
            store.path.write_text(json.dumps(payload), encoding="utf-8")
            restored = StateStore(directory)
            self.assertEqual(restored.error, "")
            self.assertEqual(restored.state["theme"], "system")
            self.assertEqual(restored.state["displayUnit"], "percent")

    def test_theme_reopens_and_invalid_value_preserves_file(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.update({"theme": "dark"})
            previous = store.path.read_bytes()
            self.assertEqual(StateStore(directory).state["theme"], "dark")
            with self.assertRaises(StorageError):
                store.update({"theme": "invalid"})
            self.assertEqual(store.path.read_bytes(), previous)
            self.assertEqual(store.state["theme"], "dark")

    def test_corrupt_config_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_bytes(b"broken")
            store = StateStore(directory)
            with self.assertRaises(StorageError):
                store.update({"theme": "dark"})
            self.assertEqual(path.read_bytes(), b"broken")
