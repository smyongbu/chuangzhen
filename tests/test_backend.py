"""安全规则与持久化单元测试，不操作用户的真实窗口。"""
from contextlib import nullcontext
from copy import deepcopy
import json
import logging
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from window_manager.logging_setup import close_logger, create_logger, operation
from window_manager.native import NativeError, NativeWindows, WINDOWPLACEMENT, keep_on_screen
from window_manager.service import Service
from window_manager.storage import StateStore, StorageError, validate_geometry

SCREEN = {"id": "primary", "name": "主屏", "primary": True, "x": 0, "y": 0, "width": 1920,
          "height": 1080, "work": {"x": 0, "y": 0, "width": 1920, "height": 1040}}


def window(identity="1:1:1:token", title="测试窗口"):
    return {"id": identity, "title": title, "app": "测试", "process": "fixture.exe",
            "icon": "window", "color": "blue",
            "matcher": {"exe": "C:\\Fixture\\fixture.exe", "class_name": "FixtureClass", "title": title},
            "value": {"x": 100, "y": 80, "width": 640, "height": 480},
            "minimized": False, "maximized": False}


def rule(item, geometry=None):
    return {"id": item["id"], "matcher": deepcopy(item["matcher"]),
            "value": geometry or {"x": 400, "y": 200, "width": 800, "height": 600},
            "presetId": "one", "presetName": "测试布局"}


class FakeNative:
    def __init__(self):
        self.items = {item["id"]: item for item in [window(), window("2:1:1:token", "第二个测试窗口")]}
        self.calls = []
        self.fail = set()
        self.closed = False
        self.enumeration_error = False

    def enumerate(self):
        if self.enumeration_error:
            raise NativeError("读取窗口列表失败。")
        return deepcopy(list(self.items.values()))

    def screens(self):
        return [deepcopy(SCREEN)]

    def read(self, identity):
        if identity not in self.items:
            raise NativeError("目标窗口已关闭。")
        return deepcopy(self.items[identity])

    def capture(self, identity):
        return self.read(identity)

    def apply(self, identity, geometry, **options):
        self.read(identity)
        if identity in self.fail:
            raise NativeError("目标窗口拒绝调整。")
        self.calls.append(identity)
        self.items[identity].update(value=keep_on_screen(geometry, self.screens()), maximized=False)
        return self.read(identity)

    def restore(self, identity, snapshot):
        self.read(identity)
        self.items[identity] = deepcopy(snapshot)
        return self.read(identity)

    def close(self):
        self.closed = True


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def test_default_and_roundtrip_chinese_and_precise_geometry(self):
        store = StateStore(self.path)
        preset = {"id": "保存一", "name": "中文布局", "unit": "percent",
                  "x": -3.125, "y": 0, "width": 33.333333, "height": 40, "owner": None}
        store.update({"presets": [preset], "displayUnit": "percent"})
        reopened = StateStore(self.path)
        self.assertEqual(reopened.state["presets"], [preset])
        self.assertEqual(reopened.state["displayUnit"], "percent")
        self.assertIn("中文布局", reopened.path.read_text(encoding="utf-8"))

    def test_corrupt_config_blocks_overwrite(self):
        raw = "{坏的 JSON"
        (self.path / "settings.json").write_text(raw, encoding="utf-8")
        store = StateStore(self.path)
        self.assertTrue(store.error)
        with self.assertRaises(StorageError):
            store.update({"displayUnit": "percent"})
        self.assertEqual(store.path.read_text(encoding="utf-8"), raw)

    def test_failed_atomic_replace_preserves_disk_and_memory(self):
        store = StateStore(self.path)
        store.update({})
        before = store.path.read_bytes()
        with patch("window_manager.storage.os.replace", side_effect=PermissionError()):
            with self.assertRaises(StorageError):
                store.update({"displayUnit": "percent"})
        self.assertEqual(store.path.read_bytes(), before)
        self.assertEqual(store.state["displayUnit"], "px")
        self.assertFalse(list(self.path.glob("*.tmp")))

    def test_invalid_patch_never_changes_state(self):
        store = StateStore(self.path)
        for invalid in ({"displayUnit": "bogus"}, {"autoEnabled": 1}, {"presets": [{}]},
                        {"presets": [1] * 41}, {"surprise": "value"}, {"activeLayoutId": "missing"}):
            with self.assertRaises(StorageError):
                store.update(invalid)
            self.assertEqual(store.state["displayUnit"], "px")
            self.assertFalse(store.path.exists())

    def test_nonfinite_boolean_and_range_are_rejected(self):
        for value in (float("nan"), float("inf"), True, "300", 65536, 0):
            with self.assertRaises(StorageError):
                validate_geometry({"x": 0, "y": 0, "width": value, "height": 20})

    def test_duplicate_rule_ids_rejected(self):
        item = window()
        with self.assertRaises(StorageError):
            StateStore(self.path).update({"activeRules": [rule(item), rule(item)]})

    def test_excessively_nested_json_is_blocked_without_startup_crash(self):
        raw = "[" * 2000 + "]" * 2000
        path = self.path / "settings.json"
        path.write_text(raw, encoding="utf-8")
        store = StateStore(self.path)
        self.assertTrue(store.error)
        self.assertEqual(path.read_text(encoding="utf-8"), raw)

    def test_unknown_version_preserved(self):
        file = self.path / "settings.json"
        file.write_text('{"version":999,"state":{}}', encoding="utf-8")
        store = StateStore(self.path)
        self.assertTrue(store.error)
        self.assertIn("999", file.read_text(encoding="utf-8"))


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.fake = FakeNative()
        self.service = Service(self.temp.name, self.fake)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.service.close)
        self.first = next(iter(self.fake.items))

    def test_bootstrap_does_not_expose_mutable_internal_state(self):
        result = self.service.bootstrap()
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["data"]["windows"]), 2)
        result["data"]["state"]["presets"].append({})
        self.assertFalse(self.service.store.state["presets"])

    def test_apply_reads_actual_then_undo_restores_true_minimize_state(self):
        before = self.fake.items[self.first]
        before["minimized"] = True
        original = deepcopy(before)
        result = self.service.apply_window(self.first, rule(before)["value"])
        self.assertTrue(result["ok"])
        self.assertTrue(result["data"]["canUndo"])
        self.assertTrue(result["data"]["minimized"])
        restored = self.service.undo_window(self.first)
        self.assertTrue(restored["ok"])
        self.assertTrue(restored["data"]["minimized"])
        self.assertFalse(restored["data"]["canUndo"])
        self.assertEqual(restored["data"]["value"], original["value"])

    def test_each_apply_uses_current_external_position(self):
        self.fake.items[self.first]["value"]["x"] = 700
        self.service.apply_window(self.first, rule(self.fake.items[self.first])["value"])
        self.service.undo_window(self.first)
        self.assertEqual(self.fake.items[self.first]["value"]["x"], 700)

    def test_stale_identity_never_moves_reused_window(self):
        stale = self.first
        new = window("1:1:2:replacement", title=self.fake.items[stale]["title"])
        del self.fake.items[stale]
        self.fake.items[new["id"]] = new
        result = self.service.apply_window(stale, rule(new)["value"])
        self.assertFalse(result["ok"])
        self.assertFalse(self.fake.calls)

    def test_batch_failure_does_not_report_full_success(self):
        items = list(self.fake.items.values())
        self.fake.fail.add(items[1]["id"])
        result = self.service.arrange([rule(item) for item in items])
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["success"], 1)
        self.assertEqual(result["data"]["failed"], 1)
        self.assertFalse(result["data"]["results"][1]["ok"])

    def test_batch_stale_matcher_can_resolve_uniquely(self):
        item = self.fake.items[self.first]
        saved = rule(item)
        saved["id"] = "old:1:1:stale"
        result = self.service.arrange([saved])
        self.assertEqual(result["data"]["success"], 1)
        self.assertEqual(self.fake.calls, [self.first])

    def test_browser_layout_ignores_page_title_and_install_path(self):
        edge = self.fake.items[self.first]
        edge["matcher"] = {"exe": r"C:\New\msedge.exe", "class_name": "Chrome_WidgetWin_1",
                           "title": "Current page - Microsoft Edge"}
        saved = rule(edge)
        saved["id"] = "old:edge"
        saved["matcher"] = {**edge["matcher"], "exe": r"C:\Old\msedge.exe",
                            "title": "Previous page - Microsoft Edge"}
        patch = {"batchLayouts": [{"name": "Browser", "windows": [saved],
                                  "windowOrder": [{"id": saved["id"], "matcher": saved["matcher"]}]}]}
        state = self.service.save_state(patch)["data"]
        layout = state["batchLayouts"][0]
        self.assertEqual(layout["windows"][0]["matcher"]["title"], "Microsoft Edge")
        self.assertEqual(layout["windowOrder"][0]["matcher"]["title"], "Microsoft Edge")
        self.assertEqual(self.service.arrange([saved])["data"]["success"], 1)
        other = "3:1:1:edge"
        self.fake.items[other] = window(other, "Another page")
        self.fake.items[other]["matcher"] = {**edge["matcher"], "title": "Another page"}
        self.assertEqual(self.service.arrange([saved])["data"]["failed"], 1)
        self.assertEqual(self.fake.calls, [self.first])

    def test_batch_stale_matcher_refuses_ambiguity(self):
        item = self.fake.items[self.first]
        self.fake.items["3:1:1:three"] = window("3:1:1:three", item["title"])
        saved = rule(item)
        saved["id"] = "old:1:1:stale"
        result = self.service.arrange([saved])
        self.assertEqual(result["data"]["failed"], 1)
        self.assertFalse(self.fake.calls)

    def test_all_rules_conflicting_on_reopened_window_are_skipped(self):
        item = self.fake.items[self.first]
        first, second = rule(item), rule(item)
        first["id"], second["id"] = "old:first", "old:second"
        second["value"]["x"] = 50
        result = self.service.arrange([first, second])
        self.assertEqual(result["data"]["failed"], 2)
        self.assertEqual(result["data"]["success"], 0)
        self.assertFalse(self.fake.calls)

    def test_failed_restore_retains_undo_record(self):
        self.service.apply_window(self.first, rule(self.fake.items[self.first])["value"])
        self.service.set_boundary(self.first, None)
        self.service.set_taskbar_avoidance(self.first, None)
        with patch.object(self.fake, "restore", side_effect=NativeError("恢复未完成。")):
            self.assertFalse(self.service.undo_window(self.first)["ok"])
        self.assertTrue(self.service.read_window(self.first)["data"]["canUndo"])

    def test_invalid_batch_rejected_before_any_window_move(self):
        rules = [rule(item) for item in self.fake.items.values()]
        rules[1]["value"]["width"] = -1
        self.assertFalse(self.service.arrange(rules)["ok"])
        self.assertFalse(self.fake.calls)

    def test_save_and_auto_failure_preserve_state(self):
        rules = [rule(self.fake.items[self.first])]
        original = deepcopy(self.service.store.state)
        self.fake.enumeration_error = True
        result = self.service.set_auto(True, rules)
        self.assertFalse(result["ok"])
        self.assertEqual(self.service.store.state, original)
        self.assertFalse(self.service.store.path.exists())

    def test_corrupt_configuration_still_allows_readonly_windows(self):
        self.service.close()
        (Path(self.temp.name) / "settings.json").write_text("bad", encoding="utf-8")
        self.service = Service(self.temp.name, self.fake)
        self.addCleanup(self.service.close)
        self.assertTrue(self.service.bootstrap()["ok"])
        self.assertTrue(self.service.bootstrap()["data"]["storageError"])
        self.assertFalse(self.service.save_state({"displayUnit": "percent"})["ok"])

    def test_auto_only_new_stable_exact_match_not_existing_or_substring(self):
        original = deepcopy(self.fake.items[self.first])
        rules = [rule(original)]
        self.service.set_auto(True, rules)
        self.service._tick(0)
        self.assertFalse(self.fake.calls)
        self.fake.items.clear()
        self.service._tick(1)
        new = window("4:1:1:new", "测试窗口 - 附加")
        self.fake.items[new["id"]] = new
        self.service._tick(2)
        self.service._tick(3)
        self.assertFalse(self.fake.calls)
        self.fake.items[new["id"]]["title"] = "测试窗口"
        self.fake.items[new["id"]]["matcher"]["title"] = "测试窗口"
        self.service._tick(4)
        self.assertFalse(self.fake.calls)
        self.service._tick(5)
        self.assertEqual(self.fake.calls, [new["id"]])
        self.fake.items[new["id"]]["value"]["x"] = 77
        self.service._tick(6)
        self.assertEqual(self.fake.items[new["id"]]["value"]["x"], 77)

    def test_auto_refuses_same_title_windows_and_duplicate_rules(self):
        original = deepcopy(self.fake.items[self.first])
        self.service.set_auto(True, [rule(original)])
        new = window("5:1:1:new", original["title"])
        self.fake.items[new["id"]] = new
        self.service._tick(1)
        self.service._tick(2)
        self.assertFalse(self.fake.calls)
        self.assertGreater(self.service.status()["data"]["autoStatus"]["failed"], 0)

    def test_long_title_rule_is_rejected_explicitly_without_truncation(self):
        long_title = "窗口" + "界" * 2047 + "不同的后缀"
        item = window(self.first, long_title)
        self.fake.items[self.first] = item
        result = self.service.set_auto(True, [rule(item)])
        self.assertFalse(result["ok"])
        self.assertIn("2048", result["error"])
        self.assertFalse(self.service.store.state["autoEnabled"])
        self.assertFalse(self.service.store.path.exists())
        self.assertFalse(self.fake.calls)

    def test_auto_disabling_stops_future_arrangement(self):
        original = deepcopy(self.fake.items[self.first])
        self.service.set_auto(True, [rule(original)])
        self.service.set_auto(False, [rule(original)])
        self.fake.items.clear()
        self.service._tick(0)
        self.fake.items["5:1:1:new"] = window("5:1:1:new", original["title"])
        self.service._tick(1)
        self.service._tick(2)
        self.assertFalse(self.fake.calls)

    def test_native_initialization_failure_closes_owned_log_handlers(self):
        logger = create_logger(self.temp.name)
        with patch("window_manager.service.create_logger", return_value=logger):
            with patch("window_manager.service.NativeWindows", side_effect=NativeError("初始化失败。")):
                with self.assertRaises(NativeError):
                    Service(self.temp.name)
        self.assertFalse(logger.handlers)

    def test_close_is_idempotent_and_prevents_writes(self):
        self.service.start()
        self.service.close()
        self.service.close()
        self.assertTrue(self.fake.closed)
        self.assertFalse(self.service.apply_window(self.first, rule(window())["value"])["ok"])


class BoundaryTests(unittest.TestCase):
    def test_top_clamps_but_left_right_and_bottom_allow_partial(self):
        for geometry in ({"x": -900, "y": -200, "width": 640, "height": 480},
                         {"x": 2300, "y": 1200, "width": 640, "height": 480}):
            result = keep_on_screen(geometry, [SCREEN])
            self.assertGreaterEqual(result["x"] + result["width"], 64)
            self.assertLessEqual(result["x"], 1920 - 64)
            self.assertGreaterEqual(result["y"], 0)
            self.assertLessEqual(result["y"], 1040 - 32)
        self.assertEqual(keep_on_screen({"x": -100, "y": 5, "width": 640, "height": 480}, [SCREEN])["x"], -100)

    def test_resizing_at_edge_preserves_reachable_title(self):
        result = keep_on_screen({"x": -600, "y": 0, "width": 100, "height": 200}, [SCREEN])
        self.assertEqual(result["x"], -36)
        self.assertEqual(result["width"], 100)

    def test_secondary_negative_coordinates_not_forced_to_primary(self):
        secondary = {"x": -1920, "y": -1000, "width": 1920, "height": 1000}
        result = keep_on_screen({"x": -1500, "y": -1200, "width": 640, "height": 480}, [SCREEN, secondary])
        self.assertEqual(result["y"], -1000)
        self.assertEqual(result["x"], -1500)


class LoggingTests(unittest.TestCase):
    def test_normal_error_duration_and_private_traceback(self):
        with tempfile.TemporaryDirectory() as folder:
            logger = create_logger(folder)
            with operation(logger, "测试耗时操作"):
                time.sleep(0.01)
            try:
                with operation(logger, "测试可控失败"):
                    raise RuntimeError(r"C:\Users\Private\敏感窗口标题 secret")
            except RuntimeError:
                pass
            try:
                with operation(logger, "测试已知目标错误"):
                    raise NativeError("目标窗口已关闭。")
            except NativeError:
                pass
            close_logger(logger)
            normal = (Path(folder) / "logs" / "正常运行.log").read_text(encoding="utf-8")
            error = (Path(folder) / "logs" / "错误.log").read_text(encoding="utf-8")
            self.assertIn("耗时", normal)
            self.assertIn("RuntimeError", error)
            self.assertIn("test_backend.py", error)
            self.assertNotIn("secret", error)
            self.assertNotIn("Private", error)
            self.assertIn("目标窗口已关闭。", error)
            self.assertNotIn("ERROR", normal)
            self.assertNotIn("完成", error)
            operation_id = error.split("操作=")[1].split(" ")[0]
            self.assertIn(operation_id, normal)


class NativeReadbackTests(unittest.TestCase):
    def fixture(self, values):
        native = NativeWindows.__new__(NativeWindows)
        class User:
            def SetWindowPos(self, *args):
                return True
            def SetWindowPlacement(self, *args):
                return True
            def IsHungAppWindow(self, *args):
                return False
            def IsIconic(self, *args):
                return False
            def IsZoomed(self, *args):
                return False
        native.user = User()
        native._verify = lambda identity: (1, "fixture.exe", "fixture")
        native._physical = nullcontext
        sequence = iter(values)
        last = [values[-1]]
        def read(hwnd):
            last[0] = next(sequence, last[0])
            return deepcopy(last[0])
        native._value = read
        native._window = lambda identity: {"id": identity, "value": deepcopy(last[0])}
        return native

    @patch("window_manager.native.time.sleep")
    def test_queued_request_that_never_changes_geometry_is_not_success(self, sleep):
        old = {"x": 100, "y": 80, "width": 640, "height": 480}
        native = self.fixture([old])
        with self.assertRaises(NativeError):
            native._set("fixture", {**old, "x": 300})

    @patch("window_manager.native.time.sleep")
    def test_delayed_geometry_is_observed_before_success(self, sleep):
        old = {"x": 100, "y": 80, "width": 640, "height": 480}
        new = {**old, "x": 300}
        native = self.fixture([old] * 10 + [new] * 5)
        self.assertEqual(native._set("fixture", new), new)
        self.assertGreaterEqual(sleep.call_count, 10)

    @patch("window_manager.native.time.sleep")
    def test_same_requested_value_can_complete_without_change(self, sleep):
        value = {"x": 100, "y": 80, "width": 640, "height": 480}
        self.assertEqual(self.fixture([value])._set("fixture", value), value)

    @patch("window_manager.native.time.sleep")
    def test_restore_must_restore_geometry_not_only_window_state(self, sleep):
        actual = {"x": 900, "y": 80, "width": 640, "height": 480}
        native = self.fixture([actual])
        snapshot = {"id": "fixture", "value": {**actual, "x": 100}, "placement": bytes(WINDOWPLACEMENT()),
                    "minimized": False, "maximized": False}
        with self.assertRaises(NativeError):
            native.restore("fixture", snapshot)

    @patch("window_manager.native.time.sleep")
    def test_restore_waits_for_matching_stable_geometry(self, sleep):
        old = {"x": 900, "y": 80, "width": 640, "height": 480}
        expected = {**old, "x": 100}
        native = self.fixture([old] * 8 + [expected] * 3)
        snapshot = {"id": "fixture", "value": expected, "placement": bytes(WINDOWPLACEMENT()),
                    "minimized": False, "maximized": False}
        self.assertEqual(native.restore("fixture", snapshot)["value"], expected)
        self.assertGreaterEqual(sleep.call_count, 10)


class NativeMinimizedPlacementTests(unittest.TestCase):
    @patch("window_manager.native.time.sleep")
    def test_minimized_apply_updates_restore_rect_without_showing_window(self, sleep):
        native = NativeWindows.__new__(NativeWindows)
        before = {"x": 10, "y": 20, "width": 640, "height": 480}
        desired = {"x": 150, "y": 120, "width": 800, "height": 600}
        actual = [before]
        sent = []
        class User:
            def IsIconic(self, hwnd):
                return True
            def SetWindowPlacement(self, hwnd, pointer):
                placement = pointer._obj
                sent.append((placement.showCmd, placement.flags))
                rect = placement.rcNormalPosition
                actual[0] = {"x": rect.left, "y": rect.top, "width": rect.right-rect.left, "height": rect.bottom-rect.top}
                return True
        native.user = User()
        native._verify = lambda identity: (1, "fixture.exe", "fixture")
        native._placement = lambda hwnd: WINDOWPLACEMENT()
        native.get_style = lambda hwnd, index: 0
        native._normal_value = lambda hwnd, placement: deepcopy(actual[0])
        native.user.IsZoomed = lambda hwnd: False
        native._window = lambda identity: {"id": identity, "minimized": True, "value": deepcopy(actual[0])}
        result = native._apply_placement("fixture", desired, [SCREEN], "minimized")
        self.assertEqual(sent, [(7, 4)])
        self.assertEqual(result["value"], desired)
        self.assertTrue(result["minimized"])

    @patch("window_manager.native.time.sleep")
    def test_minimized_apply_rejects_unchanged_restore_position(self, sleep):
        native = NativeWindows.__new__(NativeWindows)
        class User:
            def IsIconic(self, hwnd):
                return True
            def SetWindowPlacement(self, hwnd, pointer):
                return True
        native.user = User()
        native._verify = lambda identity: (1, "fixture.exe", "fixture")
        native._placement = lambda hwnd: WINDOWPLACEMENT()
        native.get_style = lambda hwnd, index: 0
        native._normal_value = lambda hwnd, placement: {"x": 1, "y": 2, "width": 640, "height": 480}
        native.user.IsZoomed = lambda hwnd: False
        with self.assertRaises(NativeError):
            native._apply_placement("fixture", {"x": 100, "y": 200, "width": 640, "height": 480}, [SCREEN], "minimized")


class FullTitleTests(unittest.TestCase):
    def test_native_titles_keep_differing_suffix_after_2048_characters(self):
        prefix = "窗口" + "界" * 2046
        titles = {1: prefix + "甲", 2: prefix + "乙"}
        class User:
            def GetWindowTextLengthW(self, hwnd):
                return len(titles[hwnd])
            def GetWindowTextW(self, hwnd, buffer, count):
                buffer.value = titles[hwnd][:count-1]
                return len(buffer.value)
        native = NativeWindows.__new__(NativeWindows)
        native.user = User()
        self.assertEqual(native._title(1), titles[1])
        self.assertEqual(native._title(2), titles[2])
        self.assertNotEqual(native._title(1), native._title(2))
