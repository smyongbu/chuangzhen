"""只创建/操作本测试的文件夹窗口，验证标签保存及关闭后整窗恢复。"""
from pathlib import Path
import ctypes
from ctypes import wintypes as W
import sys
import tempfile
import time
from copy import deepcopy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from window_manager.explorer_tabs import folder_snapshots, restore_tabs, supports_native_tabs
from window_manager.launching import open_target
from window_manager.native import NativeWindows
from window_manager.service import Service
from window_manager.storage import StateStore


def main():
    if not supports_native_tabs():
        print("未验收：当前系统不支持Windows 11原生资源管理器标签，请在Windows 11 22H2及以上运行。")
        return
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    native = service = None
    own = set()
    with tempfile.TemporaryDirectory(prefix="window-tabs-") as directory:
        root = Path(directory)
        folders = [str(root / name) for name in ("中文 & 甲", "空格 乙", "丙")]
        for path in folders:
            Path(path).mkdir()
        # 主文件夹与此电脑也必须在同窗标签中保存、恢复，不能因它们阻止整套布局保存。
        paths = [folders[0], "::{f874310e-b6b7-47dc-bc84-b9e6b38f5903}", folders[1],
                 "::{20d04fe0-3aea-1069-a2d8-08002b30309d}",
                 "::{f02c1a0d-be21-4350-88b0-7367fc96ef3c}", folders[2]]
        before = set(folder_snapshots())
        def wait_window():
            until = time.monotonic() + 15
            while time.monotonic() < until:
                found = {hwnd: target for hwnd, target in folder_snapshots().items()
                         if hwnd not in before and (target.get("path") in folders or any(p in folders for p in target.get("tabs", [])))}
                own.update(found)
                if len(found) == 1:
                    return next(iter(found))
                time.sleep(.15)
            raise AssertionError("未找到唯一专用测试窗口")
        try:
            open_target({"kind": "folder", "path": paths[0]})
            hwnd = wait_window()
            desired = {"kind": "folder", "path": paths[1], "tabs": paths, "activeTab": 1}
            restore_tabs(hwnd, desired)
            snapshot = folder_snapshots()[hwnd]
            assert snapshot["tabs"] == paths, snapshot
            assert snapshot["path"] == paths[1], snapshot
            print("专用窗口：三个中文文件夹标签及当前标签读取通过。", flush=True)
            restore_tabs(hwnd, desired)
            assert folder_snapshots()[hwnd]["tabs"] == paths, "重复恢复不应重复添加标签"
            native = NativeWindows()
            inventory = native.enumerate()
            item = next(item for item in inventory if int(item["id"].split(":")[0], 16) == hwnd)
            rule = {key: deepcopy(item[key]) for key in ("id", "matcher", "value", "launchTarget")}
            service = Service(root / "data", native=native)
            # 保存时回读：客户端旧快照不能覆盖刚打开的标签。
            rule["launchTarget"] = {"kind": "folder", "path": paths[0]}
            layout = {"name": "标签布局", "windows": [rule], "windowOrder": []}
            saved = service.save_state({"batchLayouts": [layout], "activeRules": [rule]})
            assert saved["ok"], saved
            saved_rule = StateStore(root / "data").state["batchLayouts"][0]["windows"][0]
            assert saved_rule["launchTarget"] == snapshot
            user.PostMessageW(hwnd, 0x10, 0, 0)
            time.sleep(.5)
            result = service.open_windows([saved_rule], True, [])
            new_hwnd = wait_window()
            assert result["ok"] and result["data"]["success"] == 1, result
            after = folder_snapshots()[new_hwnd]
            assert after["tabs"] == paths and after["path"] == paths[1], after
            print("保存新标签快照、关闭后同窗恢复、重复执行不新增标签、当前标签和布局通过。", flush=True)
        finally:
            current = {hwnd for hwnd, target in folder_snapshots().items()
                       if hwnd not in before and (target.get("path") in folders or any(path in folders for path in target.get("tabs", [])))}
            for hwnd in current:
                user.PostMessageW(hwnd, 0x10, 0, 0)
            if service:
                service.close()
            elif native:
                native.close()
            time.sleep(.3)


if __name__ == "__main__":
    main()
