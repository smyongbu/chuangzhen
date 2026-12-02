"""新版布局的配置、重开、文件夹身份及错误保护。"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from test_backend import FakeNative, rule, window
from window_manager.storage import StateStore, StorageError, DEFAULT_STATE, SCHEMA_VERSION, matcher_key
from window_manager.service import NativeError, Service


class LayoutUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.native = FakeNative()
        self.native.reorder = lambda ids: self.native.calls.append(tuple(ids)) or len(ids)
        self.service = Service(self.temp.name, native=self.native)
        self.addCleanup(self.service.close)

    def test_v2_upgrade_names_and_order_are_durable(self):
        state = {k: deepcopy(v) for k,v in DEFAULT_STATE.items() if k not in ("activeOrder", "startupLayoutEnabled")}
        state["presets"] = [{"id":"legacy","name":"","unit":"px","owner":None,"x":1,"y":2,"width":300,"height":200}]
        path=Path(self.temp.name)/"settings.json"
        path.write_text(json.dumps({"version":2,"state":state}),encoding="utf-8")
        store=StateStore(self.temp.name)
        self.assertFalse(store.error)
        self.assertTrue(store.state["presets"][0]["name"])
        rules=[rule(w) for w in self.native.enumerate()]
        order=[{"id":r["id"],"matcher":r["matcher"]} for r in reversed(rules)]
        layout={"name":"工作","windows":rules,"windowOrder":order}
        store.update({"batchLayouts":[layout],"startupLayoutEnabled":True,"activeOrder":order})
        loaded=StateStore(self.temp.name)
        self.assertTrue(loaded.state["startupLayoutEnabled"])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"],SCHEMA_VERSION)

    def test_active_layout_drives_new_windows_across_edits_and_restart(self):
        original = self.native.enumerate()[0]
        first = {"id": "a", "name": "甲", "windows": [rule(original)]}
        second = deepcopy(first)
        second.update(id="b", name="乙")
        second["windows"][0]["value"]["x"] = 711
        self.assertTrue(self.service.set_auto(True, [])["ok"])
        self.assertTrue(self.service.save_state({"batchLayouts": [first, second], "activeLayoutId": "b"})["ok"])
        second["name"] = "重命名"
        second["windows"][0]["value"]["x"] = 816
        self.assertTrue(self.service.save_state({"batchLayouts": [second, first]})["ok"])
        restored = StateStore(self.temp.name).state
        self.assertEqual(restored["activeLayoutId"], "b")
        self.assertEqual(restored["activeRules"], second["windows"])
        self.native.items = {"new": {**original, "id": "new"}}
        self.service._tick(1)
        self.service._tick(2)
        self.assertEqual(self.native.read("new")["value"]["x"], 816)

    def test_single_window_application_takes_precedence_over_pending_auto_layout(self):
        old = self.native.enumerate()[0]
        saved = rule(old)
        auto = deepcopy(saved)
        auto["value"]["x"] += 123
        self.assertTrue(self.service.set_auto(True, [auto])["ok"])
        del self.native.items[old["id"]]
        self.service._tick(1)
        fresh = {**old, "id": "reopened"}
        self.native.items["reopened"] = fresh
        self.service._tick(2)
        result = self.service.arrange([{**saved, "showState": "normal"}])
        self.assertEqual(result["data"]["success"], 1)
        self.service._tick(3)
        self.assertEqual(self.native.calls, ["reopened"])
        self.assertEqual(self.native.read("reopened")["value"], saved["value"])

    def test_migrate_unique_legacy_auto_snapshot_without_guessing_between_layouts(self):
        layout = {"name": "工作", "windows": [rule(self.native.enumerate()[0])]}
        legacy = {**DEFAULT_STATE, "batchLayouts": [layout], "activeRules": layout["windows"], "autoEnabled": True}
        del legacy["activeLayoutId"]
        path = self.service.store.path
        path.write_text(json.dumps({"version": 3, "state": legacy}), encoding="utf-8")
        state = StateStore(self.temp.name).state
        self.assertTrue(state["autoEnabled"])
        self.assertEqual(state["activeLayoutId"], state["batchLayouts"][0]["id"])
        self.assertEqual(StateStore(self.temp.name).state["activeLayoutId"], state["activeLayoutId"])
        legacy["batchLayouts"].append({**layout, "name": "工作副本"})
        path.write_text(json.dumps({"version": 3, "state": legacy}), encoding="utf-8")
        store = StateStore(self.temp.name)
        self.assertFalse(store.error)
        self.assertIsNone(store.state["activeLayoutId"])
        self.assertFalse(store.state["autoEnabled"])
        self.assertEqual(store.state["activeRules"], legacy["activeRules"])

    def test_blank_name_and_invalid_order_never_overwrite(self):
        store=self.service.store;store.update({});before=store.path.read_bytes()
        for value in ("", "   "):
            with self.assertRaises(StorageError):
                store.update({"presets":[{"id":"x","name":value,"unit":"px","owner":None,"x":0,"y":0,"width":300,"height":200}]})
        r=rule(self.native.enumerate()[0]);entry={"id":r["id"],"matcher":r["matcher"]}
        with self.assertRaises(StorageError):store.update({"activeOrder":[entry,entry]})
        self.assertEqual(store.path.read_bytes(),before)

    def test_folder_identity_not_just_title_or_explorer(self):
        a=window();a["matcher"]["folder"]=r"C:\第一\资料"
        b=deepcopy(a);b["matcher"]["folder"]=r"C:\第二\资料"
        self.assertNotEqual(matcher_key(a["matcher"]),matcher_key(b["matcher"]))
        c=deepcopy(a);c["matcher"]["title"]="不同显示标题"
        self.assertEqual(matcher_key(a["matcher"]),matcher_key(c["matcher"]))
        self.native.items={a["id"]:b}
        result=self.service.arrange([rule(a)])
        self.assertTrue(result["ok"]);self.assertEqual(result["data"]["failed"],1)
        self.assertEqual(self.native.calls,[])

    def test_startup_runs_once_and_does_not_launch_existing(self):
        rules=[rule(w) for w in self.native.enumerate()]
        order=[{"id":r["id"],"matcher":r["matcher"]} for r in rules]
        layout = {"id":"work","name":"启动","windows":rules,"windowOrder":order}
        self.service.store.update({"batchLayouts":[layout],"activeLayoutId":"work","startupLayoutEnabled":True})
        with patch("window_manager.launching.open_target") as opening:
            self.assertTrue(self.service.run_startup_layout()["ok"])
            count=len(self.native.calls)
            self.assertIsNone(self.service.run_startup_layout()["data"])
            self.assertEqual(len(self.native.calls),count)
            opening.assert_not_called()

    def test_startup_enabled_without_active_layout_waits(self):
        self.service.store.update({"startupLayoutEnabled": True})
        with patch.object(self.service, "open_windows") as opening:
            self.assertIsNone(self.service.run_startup_layout()["data"])
            opening.assert_not_called()
        self.assertTrue(StateStore(self.temp.name).state["startupLayoutEnabled"])

    def test_closed_target_reopens_then_applies_to_new_identity(self):
        old=self.native.enumerate()[0];r=rule(old);self.native.items.pop(old["id"])
        fresh=deepcopy(old);fresh["id"]="new:token"
        def opened(target):self.native.items[fresh["id"]]=fresh
        with patch("window_manager.launching.open_target",side_effect=opened):
            result=self.service.open_windows([r],True,[])
        self.assertTrue(result["ok"]);self.assertEqual(result["data"]["success"],1)
        self.assertEqual(self.native.read(fresh["id"])["value"],r["value"])

    def test_open_failure_is_reported_without_mutating_layout(self):
        r=rule(self.native.enumerate()[0]);self.native.items={}
        before=deepcopy(self.service.store.state)
        with patch("window_manager.launching.open_target",side_effect=OSError("private path")):
            result=self.service.open_windows([r],True,[])
        self.assertTrue(result["ok"]);self.assertEqual(result["data"]["failed"],1)
        self.assertNotIn("private path",str(result))
        self.assertEqual(self.service.store.state,before)

    def test_order_resolves_reopened_windows_without_geometry_changes(self):
        old=self.native.enumerate();entries=[{"id":w["id"],"matcher":w["matcher"]} for w in old]
        replacement={}
        for i,w in enumerate(old):w["id"]="new-"+str(i);replacement[w["id"]]=w
        self.native.items=replacement
        self.assertTrue(self.service.reorder(entries)["ok"])
        self.assertEqual(self.native.calls,[tuple(replacement)])

    def test_close_requests_follow_successful_manual_layout(self):
        target, other = self.native.enumerate()
        saved = rule(target)
        self.native.request_close = Mock(return_value=True)
        for open_missing in (False, True):
            with self.subTest(open_missing=open_missing):
                result = self.service.apply_layout_and_close([saved], [], open_missing)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["data"]["closeRequested"], 1)
                self.native.request_close.assert_called_once_with(other["id"])
                self.native.request_close.reset_mock()
        self.native.fail.add(target["id"])
        result = self.service.apply_layout_and_close([saved], [], False)
        self.assertTrue(result["data"]["closeSkipped"])
        self.native.request_close.assert_not_called()

    def test_confirmed_close_survives_preview_failure_without_matching_excluded_window(self):
        target, excluded = self.native.enumerate()
        missing = rule(excluded)
        missing["id"] = "closed-preview-window"
        self.native.request_close = Mock(return_value=True)
        self.native.reorder = Mock(side_effect=NativeError("顺序调整失败。"))
        order = [{"id": target["id"], "matcher": target["matcher"]}]

        result = self.service.apply_layout_and_close(
            [rule(target), missing], order, False, [excluded["id"]])

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["data"]["success"], 1)
        self.assertEqual(result["data"]["failed"], 1)
        self.assertEqual(result["data"]["orderError"], "顺序调整失败。")
        self.assertEqual(result["data"]["closeRequested"], 1)
        self.native.request_close.assert_called_once_with(excluded["id"])
        self.native.reorder.assert_called_once_with([target["id"]])

    def test_saved_launch_partial_failure_closes_only_unrelated_existing_windows(self):
        target, unrelated = self.native.enumerate()
        possible = window("same-app", "另一个页面")
        possible["matcher"]["exe"] = r"C:\Fixture\other.exe"
        self.native.items[possible["id"]] = possible
        missing = rule(possible)
        missing["id"] = "missing"
        missing["matcher"]["title"] = "保存时的页面"
        self.native.request_close = Mock(return_value=True)
        self.native.reorder = Mock(side_effect=NativeError("顺序调整失败。"))

        def failed_launch(_):
            late = window("late", "启动过程中出现的窗口")
            self.native.items[late["id"]] = late
            raise OSError("测试打开失败")

        order = [{"id": target["id"], "matcher": target["matcher"]}]
        with patch("window_manager.launching.open_target", side_effect=failed_launch):
            result = self.service.apply_layout_and_close([rule(target), missing], order, True)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["data"]["success"], 1)
        self.assertEqual(result["data"]["failed"], 1)
        self.assertEqual(result["data"]["orderError"], "顺序调整失败。")
        self.native.request_close.assert_called_once_with(unrelated["id"])
