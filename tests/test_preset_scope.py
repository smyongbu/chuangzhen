"""常用布局归属、配置迁移与失败保护；仅使用临时目录和内存窗口替身。"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from window_manager.service import Service
from window_manager.storage import (
    DEFAULT_STATE, SCHEMA_VERSION, StateStore, StorageError, matcher_key, validate_state,
)

GEOMETRY = {"x": -120.125, "y": 35.5, "width": 640, "height": 480}
OWNER_A = {"exe": r"C:\Fixture\Editor.exe", "class_name": "FixtureWindow", "title": "笔记甲 — 编辑器"}
OWNER_B = {**OWNER_A, "title": "笔记乙 — 编辑器"}


def preset(identity="preset-a", owner=OWNER_A):
    return {"id": identity, "name": "常用布局", "unit": "px",
            **deepcopy(GEOMETRY), "owner": deepcopy(owner)}


def legacy_state():
    old_preset = preset(owner=None)
    del old_preset["owner"]
    snapshot = {
        "id": "old-window-handle", "matcher": deepcopy(OWNER_A),
        "value": {"x": 150, "y": 90, "width": 720, "height": 500},
        "presetId": old_preset["id"], "presetName": old_preset["name"],
    }
    return {**deepcopy(DEFAULT_STATE), "presets": [old_preset],
            "batchLayouts": [{"id": "batch-a", "name": "整套旧布局", "windows": [snapshot]}],
            "activeRules": [deepcopy(snapshot)]}


class MemoryWindows:
    def __init__(self):
        self.windows = [
            {"id": "new-handle-a", "title": OWNER_A["title"], "matcher": deepcopy(OWNER_A),
             "value": deepcopy(GEOMETRY), "minimized": False, "maximized": False},
            {"id": "new-handle-b", "title": OWNER_B["title"], "matcher": deepcopy(OWNER_B),
             "value": deepcopy(GEOMETRY), "minimized": False, "maximized": False},
        ]
        self.applied = []

    def enumerate(self):
        return deepcopy(self.windows)

    def screens(self):
        return [{"id": "screen", "primary": True, "x": 0, "y": 0, "width": 1920, "height": 1080}]

    def read(self, identity):
        return deepcopy(next(item for item in self.windows if item["id"] == identity))

    def capture(self, identity):
        return self.read(identity)

    def apply(self, identity, geometry, **options):
        target = next(item for item in self.windows if item["id"] == identity)
        target["value"] = deepcopy(geometry)
        self.applied.append(identity)
        return self.read(identity)

    def close(self):
        pass


class PresetScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="window-settings-owner-test-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def write_payload(self, version, state):
        raw = json.dumps({"version": version, "state": state},
                         ensure_ascii=False, indent=2).encode("utf-8")
        (self.directory / "settings.json").write_bytes(raw)
        return raw

    def test_matching_reuses_reopened_title_but_separates_other_titles(self):
        reopened = {"exe": "c:/FIXTURE/EDITOR.EXE", "class_name": "fixturewindow",
                    "title": OWNER_A["title"]}
        self.assertEqual(matcher_key(OWNER_A), matcher_key(reopened))
        self.assertNotEqual(matcher_key(OWNER_A), matcher_key(OWNER_B))
        self.assertNotEqual(matcher_key(OWNER_A), matcher_key({**OWNER_A, "title": "笔记甲 — 编辑器 "}))
        self.assertNotEqual(matcher_key({**OWNER_A, "title": "Note"}), matcher_key({**OWNER_A, "title": "note"}))

    def test_two_windows_keep_separate_presets_with_the_same_display_name(self):
        values = [preset("a", OWNER_A), preset("b", OWNER_B)]
        store = StateStore(self.directory)
        store.update({"presets": values})
        reopened = StateStore(self.directory)
        self.assertEqual(reopened.state["presets"], values)
        own = [item for item in reopened.state["presets"]
               if matcher_key(item["owner"]) == matcher_key(OWNER_A)]
        self.assertEqual([item["id"] for item in own], ["a"])
        self.assertEqual(json.loads(reopened.path.read_text(encoding="utf-8"))["version"], SCHEMA_VERSION)

    def test_invalid_owner_does_not_change_memory_or_disk(self):
        store = StateStore(self.directory)
        store.update({"presets": [preset()]})
        old_state, old_file = deepcopy(store.state), store.path.read_bytes()
        invalids = (
            {}, [], True, "窗口甲", {"exe": OWNER_A["exe"]}, {**OWNER_A, "title": ""},
            {**OWNER_A, "class_name": 7}, {**OWNER_A, "exe": None},
            {**OWNER_A, "extra": "不允许"}, {**OWNER_A, "title": "控制\n字符"},
            {**OWNER_A, "title": "长" * 2049}, {**OWNER_A, "class_name": "类" * 257},
        )
        for owner in invalids:
            with self.subTest(owner_type=type(owner).__name__):
                with self.assertRaises(StorageError):
                    store.update({"presets": [preset(owner=owner)]})
                self.assertEqual(store.state, old_state)
                self.assertEqual(store.path.read_bytes(), old_file)

    def test_schema_two_requires_explicit_owner_even_when_unassigned(self):
        missing = preset()
        del missing["owner"]
        store = StateStore(self.directory)
        with self.assertRaisesRegex(StorageError, "窗口归属"):
            store.update({"presets": [missing]})
        self.assertFalse(store.path.exists())
        raw = self.write_payload(2, {**deepcopy(DEFAULT_STATE), "presets": [missing]})
        reopened = StateStore(self.directory)
        self.assertTrue(reopened.error)
        with self.assertRaises(StorageError):
            reopened.update({})
        self.assertEqual(reopened.path.read_bytes(), raw)

    def test_version_one_read_adds_null_owner_without_guessing_or_writing(self):
        old = legacy_state()
        raw = self.write_payload(1, old)
        store = StateStore(self.directory)
        self.assertFalse(store.error)
        self.assertEqual(store.state["presets"], [{**old["presets"][0], "owner": None}])
        self.assertEqual(store.state["batchLayouts"], old["batchLayouts"])
        self.assertEqual(store.state["activeRules"], old["activeRules"])
        self.assertEqual(store.path.read_bytes(), raw)

    def test_first_successful_save_upgrades_v1_and_preserves_snapshots(self):
        old = legacy_state()
        self.write_payload(1, old)
        store = StateStore(self.directory)
        updated = store.update({"displayUnit": "percent"})
        payload = json.loads(store.path.read_text(encoding="utf-8"))
        self.assertEqual(payload["version"], SCHEMA_VERSION)
        self.assertEqual(payload["state"], updated)
        reopened = StateStore(self.directory)
        self.assertFalse(reopened.error)
        self.assertEqual(reopened.state, updated)
        self.assertEqual(updated["batchLayouts"], old["batchLayouts"])
        self.assertEqual(updated["activeRules"], old["activeRules"])
        self.assertIsNone(updated["presets"][0]["owner"])

    def test_explicit_assignment_preserves_old_id_geometry_and_other_windows(self):
        old = legacy_state()
        self.write_payload(1, old)
        store = StateStore(self.directory)
        keep = preset("keep-a", OWNER_A)
        store.update({"presets": [store.state["presets"][0], keep]})
        previous = deepcopy(store.state["presets"][0])
        assigned = {**deepcopy(previous), "owner": deepcopy(OWNER_B)}
        result = store.update({"presets": [assigned, keep]})
        self.assertEqual(result["presets"][0], assigned)
        self.assertEqual(result["presets"][1], keep)
        self.assertEqual({key: value for key, value in assigned.items() if key != "owner"},
                         {key: value for key, value in previous.items() if key != "owner"})
        self.assertEqual(result["activeRules"], old["activeRules"])

    def test_each_owner_has_its_own_forty_item_quota(self):
        values = [preset(f"a-{i}", OWNER_A) for i in range(40)]
        values += [preset(f"b-{i}", OWNER_B) for i in range(40)]
        store = StateStore(self.directory)
        self.assertEqual(len(store.update({"presets": values})["presets"]), 80)
        duplicate_case = {"exe": "c:/fixture/editor.EXE", "class_name": "FIXTUREWINDOW",
                          "title": OWNER_A["title"]}
        with self.assertRaisesRegex(StorageError, "同一窗口"):
            store.update({"presets": values + [preset("a-too-many", duplicate_case)]})
        self.assertEqual(len(store.state["presets"]), 80)

    def test_unassigned_old_presets_have_a_separate_forty_item_quota(self):
        values = [preset(f"legacy-{i}", None) for i in range(40)]
        values += [preset("owned", OWNER_A)]
        store = StateStore(self.directory)
        store.update({"presets": values})
        with self.assertRaisesRegex(StorageError, "未归属"):
            store.update({"presets": values + [preset("legacy-too-many", None)]})
        self.assertEqual(len(store.state["presets"]), 41)

    def test_total_limit_is_four_hundred_across_owners(self):
        values = [preset(f"{owner}-{i}", {**OWNER_A, "title": f"窗口{owner}"})
                  for owner in range(10) for i in range(40)]
        store = StateStore(self.directory)
        store.update({"presets": values})
        with self.assertRaisesRegex(StorageError, "400"):
            store.update({"presets": values + [preset("overflow", {**OWNER_A, "title": "新窗口"})]})
        self.assertEqual(len(StateStore(self.directory).state["presets"]), 400)

    def test_preset_ids_remain_unique_across_different_owners(self):
        store = StateStore(self.directory)
        with self.assertRaisesRegex(StorageError, "编号重复"):
            store.update({"presets": [preset("same", OWNER_A), preset("same", OWNER_B)]})
        self.assertFalse(store.path.exists())

    def test_v1_malformed_owner_field_and_overflow_are_not_silently_migrated(self):
        invalid_states = [
            {**deepcopy(DEFAULT_STATE), "presets": [preset()]},
            {**deepcopy(DEFAULT_STATE), "presets": [
                {key: value for key, value in preset(str(i)).items() if key != "owner"}
                for i in range(41)
            ]},
        ]
        for state in invalid_states:
            raw = self.write_payload(1, state)
            store = StateStore(self.directory)
            self.assertTrue(store.error)
            self.assertEqual(store.path.read_bytes(), raw)

    def test_invalid_schema_version_is_not_mistaken_for_legacy_one(self):
        for version in (True, "1", 0, 99):
            raw = self.write_payload(version, deepcopy(DEFAULT_STATE))
            store = StateStore(self.directory)
            self.assertTrue(store.error)
            self.assertEqual(store.path.read_bytes(), raw)

    def test_failed_upgrade_preserves_original_v1_file_and_migrated_memory(self):
        raw = self.write_payload(1, legacy_state())
        store = StateStore(self.directory)
        before = deepcopy(store.state)
        assigned = {**before["presets"][0], "owner": deepcopy(OWNER_A)}
        with patch("window_manager.storage.os.replace", side_effect=PermissionError()):
            with self.assertRaises(StorageError):
                store.update({"presets": [assigned]})
        self.assertEqual(store.path.read_bytes(), raw)
        self.assertEqual(store.state, before)
        self.assertFalse(list(self.directory.glob(".settings-*.tmp")))
        store.update({"presets": [assigned]})
        self.assertEqual(json.loads(store.path.read_text(encoding="utf-8"))["version"], SCHEMA_VERSION)

    def test_flush_failure_preserves_v2_file_and_owner_state(self):
        store = StateStore(self.directory)
        store.update({"presets": [preset()]})
        before, raw = deepcopy(store.state), store.path.read_bytes()
        with patch("window_manager.storage.os.fsync", side_effect=OSError()):
            with self.assertRaises(StorageError):
                store.update({"presets": [preset(owner=OWNER_B)]})
        self.assertEqual(store.state, before)
        self.assertEqual(store.path.read_bytes(), raw)
        self.assertFalse(list(self.directory.glob(".settings-*.tmp")))

    def test_service_saves_bound_presets_and_returns_independent_state(self):
        native = MemoryWindows()
        service = Service(self.directory, native=native)
        self.addCleanup(service.close)
        result = service.save_state({"presets": [preset("a"), preset("b", OWNER_B)]})
        self.assertTrue(result["ok"])
        result["data"]["presets"][0]["owner"]["title"] = "响应副本"
        self.assertEqual(service.status()["data"]["state"]["presets"][0]["owner"], OWNER_A)
        rejected = service.save_state({"presets": [preset(owner={"title": "不完整"})]})
        self.assertFalse(rejected["ok"])
        self.assertEqual(len(service.bootstrap()["data"]["state"]["presets"]), 2)
        self.assertFalse(native.applied)

    def test_v1_batch_snapshot_still_resolves_reopened_window_after_migration(self):
        old = legacy_state()
        self.write_payload(1, old)
        native = MemoryWindows()
        service = Service(self.directory, native=native)
        self.addCleanup(service.close)
        bootstrap = service.bootstrap()["data"]
        self.assertIsNone(bootstrap["state"]["presets"][0]["owner"])
        result = service.arrange(bootstrap["state"]["activeRules"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["success"], 1)
        self.assertEqual(native.applied, ["new-handle-a"])
        self.assertEqual(native.read("new-handle-a")["value"], old["activeRules"][0]["value"])
        self.assertEqual(native.read("new-handle-b")["value"], GEOMETRY)


if __name__ == "__main__":
    unittest.main()
