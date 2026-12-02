"""仅对新建临时文件夹和专用注册表测试键验收，退出时清理自己的窗口。"""
import ctypes
from ctypes import wintypes as W
import os
from pathlib import Path
import sys
import tempfile
import time
import uuid
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from window_manager.launching import open_target, folder_windows, StartupRegistration
from window_manager.native import NativeWindows
from window_manager.service import Service
from window_manager.storage import StateStore


def main():
    user=ctypes.WinDLL("user32",use_last_error=True)
    user.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM]
    own=set();native=None;service=None
    with tempfile.TemporaryDirectory(prefix="window-settings-folders-") as temp:
        root=Path(temp);folders=[root/"中文 & 空格甲",root/"中文文件夹乙"]
        for folder in folders:folder.mkdir()
        before=set(folder_windows())
        try:
            for folder in folders:open_target({"kind":"folder","path":str(folder)})
            end=time.monotonic()+20;found={}
            while time.monotonic()<end:
                found={hwnd:path for hwnd,path in folder_windows().items() if hwnd not in before and path in {str(f) for f in folders}}
                own.update(found)
                if len(found)==2:break
                time.sleep(.5)
            assert len(found)==2,"没有找到两个新建测试文件夹窗口"
            native=NativeWindows();inventory=native.enumerate()
            items=[w for w in inventory if int(w["id"].split(":")[0],16) in own]
            assert len(items)==2 and {w["launchTarget"]["path"] for w in items}=={str(f) for f in folders}
            rules=[{k:w[k] for k in ("id","matcher","value","launchTarget")} for w in items]
            order=[{"id":w["id"],"matcher":w["matcher"]} for w in items]
            native.reorder([w["id"] for w in items])
            service=Service(root/"data",native=native)
            service.store.update({"batchLayouts":[{"name":"文件夹验收","windows":rules,"windowOrder":order}]})
            assert StateStore(root/"data").state["batchLayouts"][0]["windows"]==rules
            for hwnd in own:user.PostMessageW(hwnd,0x10,0,0)
            time.sleep(1)
            result=service.open_windows(rules,True,order)
            # 只记录本测试路径、且不属于原有窗口的句柄以便清理。
            own.update(hwnd for hwnd,path in folder_windows().items() if hwnd not in before and path in {str(f) for f in folders})
            assert result["ok"] and result["data"]["success"]==2,result
            # 在真实桌面执行“关闭其他窗口”时，只将本次临时目录交给关闭逻辑。
            paths = {str(folder) for folder in folders}
            class FixtureWindows(NativeWindows):
                def enumerate(self):
                    return [w for w in super().enumerate() if w["matcher"].get("folder") in paths]

                def request_close(self, identity):
                    assert self.read(identity)["matcher"].get("folder") in paths
                    return super().request_close(identity)

            switch_service = Service(root/"switch-data", native=FixtureWindows())
            try:
                for index in (0, 1, 0, 0):
                    target = rules[index]
                    result = switch_service.apply_layout_and_close([target], [order[index]], True)
                    assert result["ok"] and result["data"]["success"] == 1, result
                    end = time.monotonic() + 8
                    while time.monotonic() < end:
                        switch_service.native.refresh_folders()
                        windows = switch_service.native.enumerate()
                        if len(windows) == 1 and windows[0]["matcher"]["folder"] == target["matcher"]["folder"]:
                            break
                        time.sleep(.15)
                    else:
                        raise AssertionError("切换布局后仍有多余窗口或目标文件夹未打开")
                    assert windows[0]["value"] == target["value"]
            finally:
                switch_service.close()
            import winreg
            registration=StartupRegistration();registration.KEY=r"Software\WindowSettings\Acceptance-"+uuid.uuid4().hex
            try:
                assert not registration.enabled()
                assert registration.set(True)
                assert not registration.set(False)
            finally:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER,registration.KEY)
            print("真实验收通过：两个中文文件夹分别保存完整路径、关闭后重开并布局、窗口排序，以及隔离注册表键的启动注册开关。")
        finally:
            for hwnd, path in folder_windows().items():
                if hwnd not in before and path in {str(folder) for folder in folders}:
                    user.PostMessageW(hwnd,0x10,0,0)
            if service:service.close()
            elif native:native.close()
            time.sleep(1)

if __name__=="__main__":main()
