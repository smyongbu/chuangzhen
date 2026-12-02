"""文件夹标签配置、保存回读与恢复分流；不操作用户资源管理器。"""
from copy import deepcopy
import itertools
import tempfile
import unittest
from unittest.mock import Mock, patch
from test_backend import FakeNative, rule, window
from window_manager.storage import EXPLORER_LOCATIONS, StorageError, StateStore, validate_matcher, validate_target
from window_manager.native import NativeError
from window_manager.service import Service
from window_manager.explorer_tabs import folder_snapshots, restore_tabs


TARGET = {"kind": "folder", "path": r"C:\乙", "tabs": [r"C:\甲", r"C:\乙", r"C:\甲"], "activeTab": 1}


class ExplorerTabsTests(unittest.TestCase):
    def test_single_folder_uses_shell_open_on_windows_without_native_tabs(self):
        from window_manager.launching import open_target
        path = r"D:\中文 & 素材"
        with patch("window_manager.explorer_tabs.supports_native_tabs", return_value=False), \
             patch("pathlib.Path.is_dir", return_value=True), \
             patch("window_manager.explorer_tabs._request") as shell_open, \
             patch("window_manager.launching.subprocess.Popen") as popen:
            open_target({"kind": "folder", "path": path})
            shell_open.assert_called_once_with({"mode": "openFolder", "argument": '"' + path + '"'})
            popen.assert_not_called()

    def test_save_rebinds_stale_explorer_identity_and_order(self):
        saved = rule(self.item)
        order = [{"id": saved["id"], "matcher": deepcopy(saved["matcher"])}]
        live = deepcopy(self.item)
        live["id"] = "reopened:unique"
        self.native.items = {live["id"]: live}
        layout = {"name": "窗口已重开", "windows": [saved], "windowOrder": order}
        result = self.service.save_state({"batchLayouts": [layout], "activeRules": [saved], "activeOrder": order})
        self.assertTrue(result["ok"], result)
        state = StateStore(self.temp.name).state
        self.assertEqual(state["batchLayouts"][0]["windows"][0]["id"], live["id"])
        self.assertEqual(state["activeRules"][0]["value"], saved["value"])
        self.assertEqual(state["activeOrder"][0]["id"], live["id"])

    def test_save_stale_identity_does_not_guess_between_duplicate_folders(self):
        first, second = deepcopy(self.item), deepcopy(self.item)
        first["id"], second["id"] = "new:first", "new:second"
        self.native.items = {first["id"]: first, second["id"]: second}
        self.service.store.update({"theme": "dark"})
        before = self.service.store.path.read_bytes()
        result = self.service.save_state({"batchLayouts": [{"name": "不猜测", "windows": [rule(self.item)], "windowOrder": []}]})
        self.assertFalse(result["ok"], result)
        self.assertEqual(before, self.service.store.path.read_bytes())

    def test_network_tab_does_not_block_saving_other_folders(self):
        network = "::{f02c1a0d-be21-4350-88b0-7367fc96ef3c}"
        target = {"kind": "folder", "path": network, "tabs": [r"C:\甲", network, r"C:\乙"], "activeTab": 1}
        self.native.items[self.item["id"]]["launchTarget"] = target
        self.native.items[self.item["id"]]["matcher"]["folder"] = network
        layout = {"name": "含空白网络页", "windows": [rule(self.item)], "windowOrder": []}
        result = self.service.save_state({"batchLayouts": [layout]})
        self.assertTrue(result["ok"], result)
        self.assertEqual(StateStore(self.temp.name).state["batchLayouts"][0]["windows"][0]["launchTarget"], target)
        with patch("window_manager.explorer_tabs.supports_native_tabs", return_value=True), patch("window_manager.explorer_tabs._request") as request:
            restore_tabs(123, target)
        self.assertEqual(request.call_args.args[0]["tabs"], target["tabs"])

    def test_builtin_locations_roundtrip_and_open_without_filesystem_check(self):
        from window_manager.launching import open_target
        for location in EXPLORER_LOCATIONS:
            with self.subTest(location=location):
                target = {"kind": "folder", "path": location, "tabs": [r"C:\甲", location], "activeTab": 1}
                self.assertEqual(validate_target(target), target)
                matcher = {**self.item["matcher"], "folder": "shell:" + location.upper()}
                self.assertEqual(validate_matcher(matcher)["folder"], location)
                with patch("pathlib.Path.is_dir", side_effect=AssertionError("内置位置不是磁盘目录")), patch("window_manager.launching.subprocess.Popen") as popen:
                    open_target({"kind": "folder", "path": "shell:" + location.upper()})
                    self.assertEqual(popen.call_args.args[0][-1], "shell:" + location)

    def test_unknown_shell_locations_and_commands_still_rejected(self):
        for path in ("::{00000000-0000-0000-0000-000000000000}", "shell:AppsFolder", "主页", "", "shell:::{} & calc.exe"):
            with self.subTest(path=path), self.assertRaises(StorageError):
                validate_target({"kind": "folder", "path": path})
        with self.assertRaises(StorageError):
            validate_target({"kind": "app", "path": next(iter(EXPLORER_LOCATIONS))})

    def test_snapshot_accepts_home_as_active_tab_but_still_rejects_missing_tab(self):
        home = "::{f874310e-b6b7-47dc-bc84-b9e6b38f5903}"
        records = [{"hwnd": 1, "path": home, "tabs": [r"C:\甲", home], "activeTab": 1},
                   {"hwnd": 2, "path": home, "tabs": [home, ""], "activeTab": 0}]
        with patch("window_manager.explorer_tabs._request", return_value=records), patch("window_manager.explorer_tabs.supports_native_tabs", return_value=True):
            snapshots = folder_snapshots()
        self.assertEqual(snapshots[1], {"kind": "folder", "path": home, "tabs": [r"C:\甲", home], "activeTab": 1})
        self.assertIn("error", snapshots[2])

    def test_save_home_active_layout_persists_full_snapshot(self):
        home = "::{f874310e-b6b7-47dc-bc84-b9e6b38f5903}"
        target = {"kind": "folder", "path": home, "tabs": [r"C:\甲", home], "activeTab": 1}
        self.native.items[self.item["id"]]["launchTarget"] = target
        self.native.items[self.item["id"]]["matcher"]["folder"] = home
        layout = {"name": "主页混合标签", "windows": [rule(self.item)], "windowOrder": []}
        result = self.service.save_state({"batchLayouts": [layout]})
        self.assertTrue(result["ok"], result)
        self.assertEqual(StateStore(self.temp.name).state["batchLayouts"][0]["windows"][0]["launchTarget"], target)

    def test_frozen_startup_points_to_exe_without_python_or_source(self):
        import subprocess
        from window_manager.launching import StartupRegistration
        with patch("sys.frozen", True, create=True), patch("sys.executable", r"C:\窗位目录\窗位.exe"):
            self.assertEqual(StartupRegistration().command(), subprocess.list2cmdline([r"C:\窗位目录\窗位.exe", "--startup"]))

    def test_validation_roundtrip_duplicates_and_current_tab(self):
        self.assertEqual(validate_target(TARGET), TARGET)
        self.assertEqual(validate_target({"kind": "folder", "path": r"C:\甲"}), {"kind": "folder", "path": r"C:\甲"})
        for change in ({"tabs": []}, {"tabs": [r"C:\乙"] * 41}, {"activeTab": True},
                       {"activeTab": 3}, {"path": r"C:\错误"}, {"tabs": ["相对路径"]},
                       {"kind": "app", "path": r"C:\app.exe"}):
            with self.subTest(change=change), self.assertRaises(StorageError):
                validate_target({**TARGET, **change})

    def test_snapshot_groups_keep_tabs_and_report_incomplete_paths(self):
        records = [{"hwnd": 1, "path": TARGET["path"], "tabs": TARGET["tabs"], "activeTab": 1},
                   {"hwnd": 2, "path": "主页", "tabs": ["主页"], "activeTab": 0}]
        with patch("window_manager.explorer_tabs._request", return_value=records), patch("window_manager.explorer_tabs.supports_native_tabs", return_value=True):
            snapshots = folder_snapshots()
        self.assertEqual(snapshots[1], TARGET)
        self.assertIn("error", snapshots[2])
        with patch("window_manager.explorer_tabs._request", return_value=records[:1]), patch("window_manager.explorer_tabs.supports_native_tabs", return_value=False):
            self.assertEqual(folder_snapshots()[1], {"kind": "folder", "path": TARGET["path"]})

    def test_windows10_multi_tab_failure_is_explicit_without_commands(self):
        with patch("window_manager.explorer_tabs.supports_native_tabs", return_value=False), patch("window_manager.explorer_tabs._request") as request:
            with self.assertRaisesRegex(RuntimeError, "Windows 11"):
                restore_tabs(123, TARGET)
            request.assert_not_called()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.native = FakeNative()
        item = window()
        item["matcher"].update(exe=r"C:\Windows\explorer.exe", class_name="CabinetWClass", folder=TARGET["path"])
        item["launchTarget"] = deepcopy(TARGET)
        self.item = item
        self.native.items = {item["id"]: item}
        self.native.refresh_folders = Mock()
        self.native.restore_folder_tabs = Mock()
        self.native.reorder = Mock()
        self.service = Service(self.temp.name, native=self.native)
        self.addCleanup(self.service.close)

    def test_save_new_layout_refreshes_tabs_without_changing_geometry(self):
        saved_rule = rule(self.item)
        layout = {"name": "文件夹", "windows": [saved_rule], "windowOrder": []}
        result = self.service.save_state({"batchLayouts": [layout], "activeRules": [saved_rule]})
        self.assertTrue(result["ok"], result)
        self.native.refresh_folders.assert_called_once()
        persisted = StateStore(self.temp.name).state["batchLayouts"][0]["windows"][0]
        self.assertEqual(persisted["launchTarget"], TARGET)
        self.assertEqual(persisted["value"], saved_rule["value"])
        self.assertEqual(self.native.calls, [])
        # 修改名称时不重新捕获当前标签。
        self.native.refresh_folders.reset_mock()
        layouts = deepcopy(result["data"]["batchLayouts"])
        layouts[0]["name"] = "改名"
        self.assertTrue(self.service.save_state({"batchLayouts": layouts})["ok"])
        self.native.refresh_folders.assert_not_called()

    def test_incomplete_tab_capture_preserves_old_file_and_state(self):
        self.service.store.update({"theme": "dark"})
        old = deepcopy(self.service.store.state)
        raw = self.service.store.path.read_bytes()
        self.native.items[self.item["id"]]["folderError"] = "标签未读全"
        result = self.service.save_state({"batchLayouts": [{"name": "新", "windows": [rule(self.item)]}]})
        self.assertFalse(result["ok"])
        self.assertEqual(self.service.store.state, old)
        self.assertEqual(self.service.store.path.read_bytes(), raw)

    def test_existing_window_restores_tabs_before_arrangement(self):
        saved_rule = {**rule(self.item), "launchTarget": deepcopy(TARGET)}
        self.native.items[self.item["id"]]["matcher"]["folder"] = r"C:\甲"
        result = self.service.open_windows([saved_rule], True, [])
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["success"], 1)
        self.native.restore_folder_tabs.assert_called_once()
        self.assertEqual(self.native.calls, [self.item["id"]])

    def test_tab_failure_does_not_arrange_or_replace_saved_rules(self):
        self.native.restore_folder_tabs.side_effect = NativeError("无法恢复标签")
        saved_rule = {**rule(self.item), "launchTarget": deepcopy(TARGET)}
        result = self.service.open_windows([saved_rule], True, [])
        self.assertEqual(result["data"]["failed"], 1)
        self.assertEqual(self.native.calls, [])

    def test_reopened_window_can_match_inactive_anchor_tab(self):
        saved_rule = {**rule(self.item), "launchTarget": deepcopy(TARGET)}
        reopened = deepcopy(self.item)
        reopened["id"] = "new:fixture"
        reopened["matcher"]["folder"] = r"C:\甲"
        self.assertEqual(Service._resolve(saved_rule, [reopened])["id"], reopened["id"])

    def test_new_window_resolves_first_tab_before_adding_remaining_tabs(self):
        saved_rule = {**rule(self.item), "launchTarget": deepcopy(TARGET)}
        self.native.items = {}
        reopened = deepcopy(self.item)
        reopened["id"] = "new:fixture"
        reopened["matcher"]["folder"] = TARGET["tabs"][0]
        reopened["launchTarget"] = {"kind": "folder", "path": TARGET["tabs"][0]}
        def opened(target):
            self.native.items[reopened["id"]] = reopened
        with patch("window_manager.launching.open_target", side_effect=opened):
            result = self.service.open_windows([saved_rule], True, [])
        self.assertEqual(result["data"]["success"], 1, result)
        self.assertEqual(self.native.restore_folder_tabs.call_args.args, (reopened["id"], TARGET))

    def test_launch_starts_with_first_tab_not_active_tab(self):
        from window_manager.launching import open_target
        with patch("window_manager.explorer_tabs.supports_native_tabs", return_value=True), patch("pathlib.Path.is_dir", return_value=True), patch("window_manager.launching.subprocess.Popen") as popen:
            open_target(TARGET)
        self.assertEqual(popen.call_args.args[0][-1], TARGET["tabs"][0])

    def test_first_tab_opened_inside_existing_explorer_is_resolved(self):
        saved = {**rule(self.item), "launchTarget": deepcopy(TARGET)}
        existing = deepcopy(self.item)
        existing["id"] = "existing:other"
        existing["matcher"]["folder"] = r"C:\其他"
        existing["launchTarget"] = {"kind": "folder", "path": r"C:\其他", "tabs": [r"C:\其他"], "activeTab": 0}
        self.native.items = {existing["id"]: existing}
        def opened(_):
            existing["matcher"]["folder"] = TARGET["tabs"][0]
            existing["launchTarget"] = {"kind": "folder", "path": TARGET["tabs"][0], "tabs": [r"C:\其他", TARGET["tabs"][0]], "activeTab": 1}
        with patch("window_manager.launching.open_target", side_effect=opened), patch.object(self.service._stop, "wait"), patch("window_manager.service.time.monotonic", side_effect=itertools.count(100)):
            result = self.service.open_windows([saved], True, [])
        self.assertEqual(result["data"]["success"], 1, result)
        self.native.restore_folder_tabs.assert_called_once_with(existing["id"], TARGET, timeout=unittest.mock.ANY)

    def test_first_tab_added_in_background_with_duplicate_path_is_resolved(self):
        saved = {**rule(self.item), "launchTarget": deepcopy(TARGET)}
        existing = deepcopy(self.item)
        existing["id"] = "existing:other"
        existing["matcher"]["folder"] = r"C:\其他"
        existing["launchTarget"] = {"kind": "folder", "path": r"C:\其他", "tabs": [r"C:\其他", TARGET["tabs"][0]], "activeTab": 0}
        self.native.items = {existing["id"]: existing}
        def opened(_):
            existing["launchTarget"]["tabs"].append(TARGET["tabs"][0])
        with patch("window_manager.launching.open_target", side_effect=opened), patch.object(self.service._stop, "wait"), patch("window_manager.service.time.monotonic", side_effect=itertools.count(100)):
            result = self.service.open_windows([saved], True, [])
        self.assertEqual(result["data"]["success"], 1, result)
        self.native.restore_folder_tabs.assert_called_once()

    def test_unchanged_first_tab_in_unrelated_window_is_not_reused(self):
        saved = {**rule(self.item), "launchTarget": deepcopy(TARGET)}
        existing = deepcopy(self.item)
        existing["id"] = "existing:other"
        existing["matcher"]["folder"] = TARGET["tabs"][0]
        existing["launchTarget"] = {"kind": "folder", "path": TARGET["tabs"][0]}
        self.native.items = {existing["id"]: existing}
        with patch("window_manager.launching.open_target"), patch.object(self.service._stop, "wait"), patch("window_manager.service.time.monotonic", side_effect=itertools.count(100)):
            result = self.service.open_windows([saved], True, [])
        self.assertEqual(result["data"]["success"], 0, result)
        self.native.restore_folder_tabs.assert_not_called()
