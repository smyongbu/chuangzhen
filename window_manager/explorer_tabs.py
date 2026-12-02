"""Windows 11资源管理器标签快照与按窗口补齐恢复。"""
import json
import atexit
from pathlib import Path
import queue
import subprocess
import sys
import threading
from .storage import StorageError, validate_target, validate_folder_location


def supports_native_tabs():
    return sys.platform == "win32" and sys.getwindowsversion().build >= 22621


class _Bridge:
    """串行复用一个STA进程，超时后回收，避免旧响应串入下一次请求。"""
    def __init__(self, command=None):
        self.command = command or ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA",
                                   "-ExecutionPolicy", "Bypass", "-File",
                                   str(Path(__file__).with_suffix(".ps1")), "-Server"]
        self.process = None
        self.lock = threading.RLock()

    def _start(self):
        self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                        errors="replace", bufsize=1, creationflags=0x08000000)
        self.replies = queue.Queue()
        def read(stream, replies):
            try:
                for line in stream:
                    replies.put(line)
            finally:
                replies.put(None)
                stream.close()
        threading.Thread(target=read, args=(self.process.stdout, self.replies), daemon=True,
                         name="explorer-tab-replies").start()

    def close(self):
        with self.lock:
            process, self.process = self.process, None
            if process is None:
                return
            try:
                process.stdin.close()
                process.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)

    def request(self, payload, timeout):
        with self.lock:
            try:
                if self.process is None or self.process.poll() is not None:
                    self.close()
                    self._start()
                self.process.stdin.write(json.dumps(payload, ensure_ascii=True) + "\n")
                self.process.stdin.flush()
                line = self.replies.get(timeout=timeout)
                if line is None:
                    raise OSError("标签桥接进程已退出")
                return json.loads(line.lstrip("\ufeff"))
            except queue.Empty:
                self.close()
                raise RuntimeError("资源管理器标签操作超时，已打开的标签保留，请重试。") from None
            except (OSError, ValueError, UnicodeError):
                self.close()
                raise RuntimeError("无法读取资源管理器标签，请确认Windows版本与权限。") from None


_bridge = _Bridge()
atexit.register(_bridge.close)


def close_bridge():
    _bridge.close()


def _request(payload, timeout=10):
    response = _bridge.request(payload, timeout)
    if not response.get("ok"):
        raise RuntimeError(response.get("error") or "资源管理器标签操作失败。")
    return response["data"]


def folder_snapshots():
    snapshots = {}
    with_tabs = supports_native_tabs()
    for item in _request({"mode": "snapshot", "withTabs": with_tabs}):
        try:
            raw = {"kind": "folder", "path": item["path"]}
            if with_tabs:
                raw.update(tabs=item["tabs"], activeTab=item["activeTab"])
            target = validate_target(raw)
            snapshots[int(item["hwnd"])] = target
        except (StorageError, KeyError, TypeError):
            if not with_tabs:
                snapshots[int(item["hwnd"])] = {"error": "未读到受支持的文件夹路径，请刷新后重试。"}
                continue
            issues = []
            for index, location in enumerate(item.get("tabs", [item.get("path")]), 1):
                try:
                    validate_folder_location(location)
                except StorageError:
                    issues.append("第" + str(index) + "个标签" + ("位置未读出" if not location else "位置暂不支持"))
            detail = "；".join(issues) if issues else "标签数量或当前标签信息未能完整读取"
            snapshots[int(item["hwnd"])] = {"error": detail + "，布局未保存；请刷新后重试。"}
    return snapshots


def open_folder_window(path):
    try:
        _request({"mode": "openFolder", "argument": subprocess.list2cmdline([path])})
    except RuntimeError as exc:
        raise ValueError("未能通过 Windows Shell 打开文件夹。") from exc


def restore_tabs(hwnd, target, timeout=25):
    target = validate_target(target)
    if target["kind"] != "folder" or "tabs" not in target:
        return
    if not supports_native_tabs():
        if len(target["tabs"]) == 1:
            return
        raise RuntimeError("恢复多个文件夹标签需要Windows 11 22H2或更新版本；当前系统不支持原生标签页。")
    _request({"mode": "restore", "hwnd": hwnd, "tabs": target["tabs"], "activeTab": target["activeTab"]}, timeout)
