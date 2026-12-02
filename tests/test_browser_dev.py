from pathlib import Path
import tempfile
import unittest
import threading
from urllib.request import urlopen

from browser_dev import saved_desktop_view, DevServer, DevHandler
from window_manager.storage import StateStore


class BrowserDevTests(unittest.TestCase):
    def test_development_navigation_name_keeps_desktop_unchanged(self):
        source = Path(__file__).resolve().parents[1] / "web" / "index.html"
        before = source.read_bytes()
        with DevServer(("127.0.0.1", 0), DevHandler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/", timeout=3) as response:
                    html = response.read().decode("utf-8")
                self.assertNotIn('id="batch-page-link"', html)
                self.assertNotIn('id="batch-page-link"', before.decode("utf-8"))
                self.assertEqual(source.read_bytes(), before)
                self.assertIn('src="dev-layout-settings.js"', html)
                self.assertNotIn('src="dev-layout-settings.js"', before.decode("utf-8"))
            finally:
                server.shutdown()
                thread.join(3)

    def test_view_reads_saved_configuration_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.update({"theme": "dark", "displayUnit": "percent"})
            before = store.path.read_bytes()
            data = saved_desktop_view(directory)
            self.assertEqual(data["state"], store.state)
            self.assertEqual(store.path.read_bytes(), before)
            self.assertNotIn("running", data["autoStatus"])

    def test_corrupt_config_is_reported_and_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "settings.json"
            target.write_bytes(b"invalid")
            self.assertTrue(saved_desktop_view(directory)["storageError"])
            self.assertEqual(target.read_bytes(), b"invalid")

    def test_only_one_development_server_can_bind(self):
        with DevServer(("127.0.0.1", 0), DevHandler) as first:
            with self.assertRaises(OSError):
                with DevServer(first.server_address, DevHandler):
                    pass
