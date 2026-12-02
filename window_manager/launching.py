"""受控的程序/文件夹打开及当前用户启动注册，不接受命令串。"""
import os
from pathlib import Path
import subprocess
import sys

from .storage import EXPLORER_LOCATIONS, validate_target


def folder_windows():
    from .explorer_tabs import folder_snapshots
    return {hwnd: target["path"] for hwnd, target in folder_snapshots().items() if "path" in target}


def open_target(target):
    target = validate_target(target)
    location = target["tabs"][0] if target["kind"] == "folder" and target.get("tabs") else target["path"]
    path = Path(location)
    if target["kind"] == "folder":
        from .explorer_tabs import open_folder_window, supports_native_tabs
        native_tabs = supports_native_tabs()
        if not native_tabs and len(target.get("tabs", [])) > 1:
            raise ValueError("恢复多个文件夹标签需要Windows 11 22H2或更新版本。")
        if location not in EXPLORER_LOCATIONS and not path.is_dir():
            raise ValueError("文件夹不存在或暂时无法访问。")
        destination = "shell:" + location if location in EXPLORER_LOCATIONS else location
        if not native_tabs and location not in EXPLORER_LOCATIONS:
            open_folder_window(destination)
            return
        subprocess.Popen([str(Path(os.environ["WINDIR"]) / "explorer.exe"), "/n,", destination],
                         close_fds=True)
    else:
        if not path.is_file():
            raise ValueError("程序文件不存在或暂时无法访问。")
        # ShellExecute 支持应用重定向，不将路径交给命令解释器。
        os.startfile(str(path), "open")


class StartupRegistration:
    KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
    NAME = "WindowSettings"

    def command(self):
        if getattr(sys, "frozen", False):
            arguments = [sys.executable, "--startup"]
            if os.environ.get("WINDOW_SETTINGS_LOG_DIR"):
                arguments.extend(["--log-dir", os.environ["WINDOW_SETTINGS_LOG_DIR"]])
            return subprocess.list2cmdline(arguments)
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        if not pythonw.is_file():
            raise OSError("运行环境不完整，无法设置开机启动。")
        app = Path(__file__).resolve().parents[1] / "app.py"
        return subprocess.list2cmdline([str(pythonw), str(app), "--startup"])

    def enabled(self):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.KEY) as key:
                return winreg.QueryValueEx(key, self.NAME)[0] == self.command()
        except FileNotFoundError:
            return False

    def set(self, enabled):
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, self.KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, self.NAME, 0, winreg.REG_SZ, self.command())
            else:
                try:
                    winreg.DeleteValue(key, self.NAME)
                except FileNotFoundError:
                    pass
        return self.enabled()
