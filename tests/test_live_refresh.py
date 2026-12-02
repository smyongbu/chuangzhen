"""自动刷新必须反映窗口生命周期，不执行真实窗口调整。"""
import tempfile
import unittest
import sys
from concurrent.futures import ThreadPoolExecutor
from test_backend import FakeNative, window
from window_manager.service import Service
from window_manager.explorer_tabs import _Bridge


class LiveRefreshTests(unittest.TestCase):
    def test_status_contains_current_inventory_after_close_and_open(self):
        with tempfile.TemporaryDirectory() as directory:
            native = FakeNative()
            service = Service(directory, native=native)
            try:
                self.assertEqual(len(service.status()["data"]["windows"]), 2)
                native.items.clear()
                item = window("new:window", "刚打开的窗口")
                native.items[item["id"]] = item
                data = service.status()["data"]
                self.assertEqual([w["id"] for w in data["windows"]], [item["id"]])
                self.assertEqual(native.calls, [])
            finally:
                service.close()

    def test_bridge_reuses_process_and_pairs_concurrent_replies(self):
        script = "import sys,json,os\nfor line in sys.stdin:\n p=json.loads(line);print(json.dumps({'id':p['id'],'pid':os.getpid()}),flush=True)"
        bridge = _Bridge([sys.executable, "-u", "-c", script])
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                replies = list(pool.map(lambda i: bridge.request({"id": i}, 3), range(8)))
            self.assertEqual([r["id"] for r in replies], list(range(8)))
            self.assertEqual(len({r["pid"] for r in replies}), 1)
        finally:
            process = bridge.process
            bridge.close()
            self.assertIsNotNone(process.poll())

    def test_timeout_restarts_worker_without_reusing_late_reply(self):
        script = "import sys,json,time\nfor line in sys.stdin:\n p=json.loads(line)\n if p.get('wait'):time.sleep(.3)\n print(json.dumps(p),flush=True)"
        bridge = _Bridge([sys.executable, "-u", "-c", script])
        try:
            with self.assertRaisesRegex(RuntimeError, "超时"):
                bridge.request({"id": 1, "wait": True}, .05)
            self.assertEqual(bridge.request({"id": 2}, 3), {"id": 2})
        finally:
            bridge.close()
