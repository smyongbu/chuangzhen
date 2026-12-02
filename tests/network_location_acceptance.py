"""只导航本测试创建的文件夹窗口，验证网络空内容页面的实际读取与保存。"""
from pathlib import Path
import ctypes
from ctypes import wintypes as W
import base64
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from window_manager.explorer_tabs import folder_snapshots
from window_manager.launching import open_target
from window_manager.native import NativeWindows
from window_manager.service import Service
from window_manager.storage import StateStore

NETWORK = "::{f02c1a0d-be21-4350-88b0-7367fc96ef3c}"


def main():
    hwnd = None
    service = None
    native = NativeWindows()
    with tempfile.TemporaryDirectory(prefix="network-layout-") as directory:
        folder = Path(directory) / "专用测试文件夹"
        folder.mkdir()
        before = set(folder_snapshots())
        try:
            open_target({"kind": "folder", "path": str(folder)})
            for _ in range(15):
                matches = [key for key, value in folder_snapshots().items() if key not in before and value.get("path") == str(folder)]
                if len(matches) == 1:
                    hwnd = matches[0]
                    break
                time.sleep(.2)
            assert hwnd, "专用测试窗口未出现"
            command = "$s=New-Object -ComObject Shell.Application; foreach($v in $s.Windows()){if([long]$v.HWND -eq " + str(hwnd) + "){$v.Navigate2('shell:" + NETWORK + "');Start-Sleep -Milliseconds 600;[long]$v.HWND;break}}"
            result = subprocess.run(["powershell.exe", "-NoProfile", "-EncodedCommand", base64.b64encode(command.encode("utf-16le")).decode("ascii")], check=True, capture_output=True, timeout=15)
            if not result.stdout.strip():
                print("未验收：本机Shell未返回导航后的测试窗口。")
                return
            moved = int(result.stdout.decode("utf-8-sig").strip())
            assert moved not in before, "导航指向已有用户窗口，停止测试"
            hwnd = moved
            for _ in range(15):
                snapshot = folder_snapshots().get(hwnd, {})
                if snapshot.get("path") == NETWORK:
                    break
                time.sleep(.2)
            if not snapshot:
                print("未验收：本机网络页未向Shell暴露快照，请在Windows 11执行此专项脚本。")
                return
            assert snapshot.get("path") == NETWORK, snapshot
            service = Service(Path(directory) / "data", native=native)
            native.refresh_folders()
            item = next(item for item in native.enumerate() if int(item["id"].split(":")[0], 16) == hwnd and item.get("launchTarget", {}).get("path") == NETWORK)
            rule = {key: item[key] for key in ("id", "matcher", "value", "launchTarget")}
            result = service.save_state({"batchLayouts": [{"name": "网络位置", "windows": [rule], "windowOrder": []}]})
            assert result["ok"], result
            assert StateStore(Path(directory) / "data").state["batchLayouts"][0]["windows"][0]["launchTarget"]["path"] == NETWORK
            print("真实资源管理器网络位置读取、保存及配置回读通过。")
        finally:
            if hwnd:
                user = ctypes.WinDLL("user32")
                user.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
                user.PostMessageW(hwnd, 0x10, 0, 0)
            if service:
                service.close()
            else:
                native.close()
            time.sleep(.3)


if __name__ == "__main__":
    main()
