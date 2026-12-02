"""Win32 窗口适配器；只操作经身份核验的可见用户窗口。"""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as W
import math
import os
from pathlib import PureWindowsPath
import threading
import time
import uuid

from .storage import validate_geometry
from .icons import IconProvider
from .taskbar_preview import TaskbarPreview

DWORD_PTR = ctypes.c_size_t
LONG_PTR = ctypes.c_ssize_t
WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
ENUMPROC = WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
MONITORPROC = WINFUNCTYPE(W.BOOL, W.HANDLE, W.HDC, ctypes.POINTER(W.RECT), W.LPARAM)
EVENTPROC = WINFUNCTYPE(None, W.HANDLE, W.DWORD, W.HWND, W.LONG, W.LONG, W.DWORD, W.DWORD)
HOST_WINDOW_PROPERTY = "WindowSettings.HostWindow.8dd3a93b-21aa-4b0e-a3da-153260bafea4"


def mark_host_window(hwnd, enabled=True):
    """标记自己的宿主，供其他窗位进程识别；不按标题或 Python 路径猜测。"""
    user = ctypes.WinDLL("user32", use_last_error=True)
    if enabled:
        user.SetPropW.argtypes = [W.HWND, W.LPCWSTR, W.HANDLE]
        user.SetPropW.restype = W.BOOL
        if not user.SetPropW(hwnd, HOST_WINDOW_PROPERTY, 1):
            raise NativeError("无法标记本软件窗口，请重新启动。")
    else:
        user.RemovePropW.argtypes = [W.HWND, W.LPCWSTR]
        user.RemovePropW.restype = W.HANDLE
        user.RemovePropW(hwnd, HOST_WINDOW_PROPERTY)


class NativeError(RuntimeError):
    pass


class MONITORINFOEX(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("rcMonitor", W.RECT), ("rcWork", W.RECT),
                ("dwFlags", W.DWORD), ("szDevice", W.WCHAR * 32)]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", W.UINT), ("flags", W.UINT), ("showCmd", W.UINT),
                ("ptMinPosition", W.POINT), ("ptMaxPosition", W.POINT), ("rcNormalPosition", W.RECT)]


class MINMAXINFO(ctypes.Structure):
    _fields_ = [("ptReserved", W.POINT), ("ptMaxSize", W.POINT), ("ptMaxPosition", W.POINT),
                ("ptMinTrackSize", W.POINT), ("ptMaxTrackSize", W.POINT)]


def _rect(rect):
    return {"x": int(rect.left), "y": int(rect.top),
            "width": int(rect.right - rect.left), "height": int(rect.bottom - rect.top)}


def closest_screen(geometry, screens):
    x, y, width, height = (geometry[key] for key in ("x", "y", "width", "height"))
    def rank(screen):
        r = screen.get("work", screen)
        overlap = max(0, min(x + width, r["x"] + r["width"]) - max(x, r["x"])) * max(
            0, min(y + height, r["y"] + r["height"]) - max(y, r["y"]))
        cx, cy = x + width / 2, y + height / 2
        dx = max(r["x"] - cx, 0, cx - r["x"] - r["width"])
        dy = max(r["y"] - cy, 0, cy - r["y"] - r["height"])
        return overlap, -(dx * dx + dy * dy)
    return max(screens, key=rank, default=None)


def keep_on_screen(geometry, screens):
    """保留标题栏可抓取段；左右、底部可部分越界，顶部以工作区为下限。"""
    result = {key: int(math.floor(value + 0.5)) for key, value in validate_geometry(geometry).items()}
    if not screens:
        raise NativeError("未检测到可用显示器。")
    x, y, width, height = (result[key] for key in ("x", "y", "width", "height"))
    screen = closest_screen(result, screens)
    work = screen.get("work", screen)
    grab_x = min(64, width, work["width"])
    grab_y = min(32, height, work["height"])
    result["x"] = max(work["x"] - width + grab_x,
                      min(x, work["x"] + work["width"] - grab_x))
    result["y"] = max(work["y"], min(y, work["y"] + work["height"] - grab_y))
    return result


def enable_dpi_awareness():
    if os.name != "nt":
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = W.BOOL
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return True
    except AttributeError:
        pass
    try:
        return ctypes.WinDLL("shcore").SetProcessDpiAwareness(2) == 0
    except (OSError, AttributeError):
        return bool(user32.SetProcessDPIAware())


class NativeWindows:
    def __init__(self):
        if os.name != "nt":
            raise NativeError("此软件需要 Windows 10 或更新版本。")
        enable_dpi_awareness()
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
        self.pid = os.getpid()
        self._cache = {}
        self._folders = {}
        self._folders_at = -100.0
        self._generations = {}
        self._guard = threading.RLock()
        self._hook_stop = threading.Event()
        self._hook_ready = threading.Event()
        self._hook_error = False
        self._declare()
        self.icons = IconProvider()
        self.taskbar_preview = TaskbarPreview()
        self._hook_thread = threading.Thread(target=self._watch_lifetimes, name="window-lifetimes", daemon=True)
        self._hook_thread.start()
        if not self._hook_ready.wait(3) or self._hook_error:
            self._hook_stop.set()
            self._hook_thread.join(timeout=1)
            raise NativeError("无法监视窗口生命周期，请重新启动软件。")

    def _declare(self):
        def signature(dll, name, args, result):
            fn = getattr(dll, name)
            fn.argtypes, fn.restype = args, result
            return fn
        u, k = self.user, self.kernel
        signature(u, "EnumWindows", [ENUMPROC, W.LPARAM], W.BOOL)
        signature(u, "EnumChildWindows", [W.HWND, ENUMPROC, W.LPARAM], W.BOOL)
        signature(u, "GetParent", [W.HWND], W.HWND)
        signature(u, "EnumDisplayMonitors", [W.HDC, ctypes.POINTER(W.RECT), MONITORPROC, W.LPARAM], W.BOOL)
        signature(u, "GetMonitorInfoW", [W.HANDLE, ctypes.POINTER(MONITORINFOEX)], W.BOOL)
        signature(u, "MonitorFromWindow", [W.HWND, W.DWORD], W.HANDLE)
        for name in ("IsWindow", "IsWindowVisible", "IsIconic", "IsZoomed", "IsHungAppWindow"):
            signature(u, name, [W.HWND], W.BOOL)
        signature(u, "GetWindowThreadProcessId", [W.HWND, ctypes.POINTER(W.DWORD)], W.DWORD)
        signature(u, "GetPropW", [W.HWND, W.LPCWSTR], W.HANDLE)
        signature(u, "GetWindowTextLengthW", [W.HWND], ctypes.c_int)
        signature(u, "GetWindowTextW", [W.HWND, W.LPWSTR, ctypes.c_int], ctypes.c_int)
        signature(u, "GetClassNameW", [W.HWND, W.LPWSTR, ctypes.c_int], ctypes.c_int)
        signature(u, "GetWindowRect", [W.HWND, ctypes.POINTER(W.RECT)], W.BOOL)
        signature(u, "GetWindowPlacement", [W.HWND, ctypes.POINTER(WINDOWPLACEMENT)], W.BOOL)
        signature(u, "SetWindowPlacement", [W.HWND, ctypes.POINTER(WINDOWPLACEMENT)], W.BOOL)
        signature(u, "SetWindowPos", [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT], W.BOOL)
        signature(u, "ShowWindowAsync", [W.HWND, ctypes.c_int], W.BOOL)
        signature(u, "GetWindow", [W.HWND, W.UINT], W.HWND)
        signature(u, "PostMessageW", [W.HWND, W.UINT, W.WPARAM, W.LPARAM], W.BOOL)
        signature(u, "SendMessageTimeoutW", [W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT, ctypes.POINTER(DWORD_PTR)], LONG_PTR)
        signature(u, "SetWinEventHook", [W.DWORD, W.DWORD, W.HMODULE, EVENTPROC, W.DWORD, W.DWORD, W.DWORD], W.HANDLE)
        signature(u, "UnhookWinEvent", [W.HANDLE], W.BOOL)
        signature(u, "PeekMessageW", [ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT], W.BOOL)
        signature(u, "TranslateMessage", [ctypes.POINTER(W.MSG)], W.BOOL)
        signature(u, "DispatchMessageW", [ctypes.POINTER(W.MSG)], LONG_PTR)
        signature(k, "OpenProcess", [W.DWORD, W.BOOL, W.DWORD], W.HANDLE)
        signature(k, "CloseHandle", [W.HANDLE], W.BOOL)
        signature(k, "GetProcessTimes", [W.HANDLE, ctypes.POINTER(W.FILETIME), ctypes.POINTER(W.FILETIME), ctypes.POINTER(W.FILETIME), ctypes.POINTER(W.FILETIME)], W.BOOL)
        signature(k, "QueryFullProcessImageNameW", [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)], W.BOOL)
        signature(self.dwm, "DwmGetWindowAttribute", [W.HWND, W.DWORD, ctypes.c_void_p, W.DWORD], W.LONG)
        self.get_style = signature(u, "GetWindowLongPtrW" if ctypes.sizeof(ctypes.c_void_p) == 8 else "GetWindowLongW", [W.HWND, ctypes.c_int], LONG_PTR)
        try:
            signature(u, "SetThreadDpiAwarenessContext", [ctypes.c_void_p], ctypes.c_void_p)
        except AttributeError:
            pass

    def _watch_lifetimes(self):
        # 同一进程也可能重用 HWND；销毁事件使缓存中的旧编号立即作废。
        @EVENTPROC
        def callback(hook, event, hwnd, object_id, child_id, thread, stamp):
            if hwnd and object_id == 0 and child_id == 0:
                with self._guard:
                    if event in (0x8000, 0x8001):  # EVENT_OBJECT_CREATE / DESTROY
                        self._generations[int(hwnd)] = self._generations.get(int(hwnd), 0) + 1
                        self._cache.pop(int(hwnd), None)
        hook = self.user.SetWinEventHook(0x8000, 0x8001, None, callback, 0, 0, 0)
        self._hook_error = not bool(hook)
        self._hook_ready.set()
        if not hook:
            return
        message = W.MSG()
        try:
            while not self._hook_stop.is_set():
                while self.user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    self.user.TranslateMessage(ctypes.byref(message))
                    self.user.DispatchMessageW(ctypes.byref(message))
                self._hook_stop.wait(0.015)
        finally:
            self.user.UnhookWinEvent(hook)

    @contextmanager
    def _physical(self):
        old = None
        try:
            old = self.user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            pass
        try:
            yield
        finally:
            if old:
                self.user.SetThreadDpiAwarenessContext(old)

    def screens(self):
        values = []
        @MONITORPROC
        def callback(monitor, hdc, bounds, data):
            info = MONITORINFOEX()
            info.cbSize = ctypes.sizeof(info)
            if self.user.GetMonitorInfoW(monitor, ctypes.byref(info)):
                values.append({"id": info.szDevice, "name": "", **_rect(info.rcMonitor),
                               "primary": bool(info.dwFlags & 1), "work": _rect(info.rcWork)})
            return True
        with self._physical():
            if not self.user.EnumDisplayMonitors(None, None, callback, 0):
                raise NativeError("读取显示器信息失败。")
        values.sort(key=lambda screen: (not screen["primary"], screen["x"], screen["y"]))
        for index, screen in enumerate(values):
            screen["name"] = "主屏" if screen["primary"] else f"副屏 {index}"
        if not values:
            raise NativeError("未检测到可用显示器。")
        return values

    def _process(self, hwnd):
        pid = W.DWORD()
        thread = self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not thread or pid.value == self.pid:
            raise NativeError("窗口已关闭或不是可操作的目标窗口。")
        handle = self.kernel.OpenProcess(0x1000, False, pid.value)
        if not handle:
            raise NativeError("无法读取目标程序身份，可能需要相同的权限级别。")
        try:
            created, exited, kernel, user = W.FILETIME(), W.FILETIME(), W.FILETIME(), W.FILETIME()
            if not self.kernel.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)):
                raise NativeError("读取目标程序身份失败。")
            size = W.DWORD(32768)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not self.kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                raise NativeError("无法读取目标程序路径。")
            creation = (created.dwHighDateTime << 32) | created.dwLowDateTime
            return pid.value, creation, buffer.value
        finally:
            self.kernel.CloseHandle(handle)

    def _class(self, hwnd):
        buffer = ctypes.create_unicode_buffer(257)
        self.user.GetClassNameW(hwnd, buffer, len(buffer))
        return buffer.value

    def _title(self, hwnd):
        # 列表与匹配使用完整标题；过长标题由配置校验明确拒绝，不能截断后冒充精确匹配。
        length = min(self.user.GetWindowTextLengthW(hwnd), 32767)
        buffer = ctypes.create_unicode_buffer(length + 1)
        self.user.GetWindowTextW(hwnd, buffer, len(buffer))
        return buffer.value

    def _supported(self, hwnd):
        if not self.user.IsWindow(hwnd) or not self.user.IsWindowVisible(hwnd):
            return False
        if self.user.GetPropW(hwnd, HOST_WINDOW_PROPERTY):
            return False
        style = self.get_style(hwnd, -20)
        if style & 0x80 and not style & 0x40000:  # tool window, unless app window
            return False
        if self._class(hwnd) in {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "DV2ControlHost"}:
            return False
        cloaked = W.DWORD()
        if self.dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
            return False
        return True

    def _record(self, hwnd):
        pid, created, exe = self._process(hwnd)
        class_name = self._class(hwnd)
        if (class_name == "ConsoleWindowClass" and PureWindowsPath(exe).name.casefold() == "cmd.exe"
                and self._title(hwnd) in ("窗阵", "窗位", "窗口设置")):
            raise NativeError("已排除窗阵的启动窗口。")
        with self._guard:
            generation = self._generations.get(hwnd, 0)
            previous = self._cache.get(hwnd)
            fingerprint = (pid, created, class_name, generation)
            if not previous or previous["fingerprint"] != fingerprint:
                previous = {"id": f"{hwnd:x}:{pid}:{created:x}:{uuid.uuid4().hex[:12]}",
                            "fingerprint": fingerprint, "hwnd": hwnd}
                self._cache[hwnd] = previous
        return previous, exe, class_name

    def _verify(self, identity):
        if not isinstance(identity, str) or len(identity) > 160:
            raise NativeError("窗口编号无效。")
        try:
            hwnd = int(identity.split(":")[0], 16)
        except (ValueError, IndexError):
            raise NativeError("窗口编号无效。") from None
        with self._guard:
            previous = self._cache.get(hwnd)
        if not previous or previous["id"] != identity or not self._supported(hwnd):
            raise NativeError("目标窗口已关闭或身份已变化，请刷新窗口列表。")
        current, exe, cls = self._record(hwnd)
        if current["id"] != identity:
            raise NativeError("目标窗口身份已变化，未执行操作。")
        return hwnd, exe, cls

    def refresh_folders(self):
        from .explorer_tabs import folder_snapshots
        self._folders = folder_snapshots()
        self._folders_at = time.monotonic()

    def restore_folder_tabs(self, identity, target, timeout=25):
        hwnd, _, cls = self._verify(identity)
        if cls not in ("CabinetWClass", "ExploreWClass"):
            raise NativeError("目标不是资源管理器窗口。")
        from .explorer_tabs import restore_tabs
        try:
            restore_tabs(hwnd, target, timeout)
            self.refresh_folders()
        except (RuntimeError, OSError, ValueError) as error:
            raise NativeError(str(error)) from None

    def enumerate(self):
        result, seen = [], set()
        if time.monotonic() - self._folders_at > 2:
            try:
                self.refresh_folders()
            except Exception:
                self._folders = {}
            self._folders_at = time.monotonic()
        @ENUMPROC
        def callback(hwnd, param):
            number = int(hwnd)
            if not self._supported(number):
                return True
            try:
                title = self._title(number)
                if not title:
                    return True
                record, exe, cls = self._record(number)
                result.append(self._window(record["id"], title=title))
                seen.add(number)
            except NativeError:
                pass
            return True
        with self._physical():
            if not self.user.EnumWindows(callback, 0):
                raise NativeError("读取窗口列表失败，请重试。")
        with self._guard:
            for hwnd in set(self._cache) - seen:
                if not self.user.IsWindow(hwnd):
                    self._cache.pop(hwnd, None)
        return result

    def _placement(self, hwnd):
        placement = WINDOWPLACEMENT()
        placement.length = ctypes.sizeof(placement)
        if not self.user.GetWindowPlacement(hwnd, ctypes.byref(placement)):
            raise NativeError("读取窗口原始状态失败。")
        return placement

    def _normal_value(self, hwnd, placement):
        value = _rect(placement.rcNormalPosition)
        if not self.get_style(hwnd, -20) & 0x80:
            info = MONITORINFOEX()
            info.cbSize = ctypes.sizeof(info)
            monitor = self.user.MonitorFromWindow(hwnd, 2)
            if self.user.GetMonitorInfoW(monitor, ctypes.byref(info)):
                value["x"] += info.rcWork.left - info.rcMonitor.left
                value["y"] += info.rcWork.top - info.rcMonitor.top
        return value

    def _value(self, hwnd):
        rect = W.RECT()
        if self.user.IsIconic(hwnd):
            return self._normal_value(hwnd, self._placement(hwnd))
        if not self.user.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise NativeError("读取窗口位置失败。")
        return _rect(rect)

    def _can_resize(self, hwnd, value, minimized, maximized):
        style_resizable = bool(self.get_style(hwnd, -16) & 0x00040000)  # WS_THICKFRAME
        with self._guard:
            record = self._cache.get(hwnd)
            fallback = record.get("canResize", style_resizable) if record else style_resizable

        info = self._tracking_limits(hwnd, timeout=35)
        if info is not None and (
            0 < info.ptMinTrackSize.x == info.ptMaxTrackSize.x
            and 0 < info.ptMinTrackSize.y == info.ptMaxTrackSize.y
        ):
            return False
        if minimized or maximized:
            return fallback

        left, top = value["x"], value["y"]
        right, bottom = left + value["width"] - 1, top + value["height"] - 1
        mid_x, mid_y = (left + right) // 2, (top + bottom) // 2
        points = ((left, mid_y), (right, mid_y), (mid_x, top), (mid_x, bottom),
                  (left + 2, top + 2), (right - 2, top + 2),
                  (left + 2, bottom - 2), (right - 2, bottom - 2),
                  (left + 4, mid_y), (right - 4, mid_y), (mid_x, top + 4), (mid_x, bottom - 4))
        reply = DWORD_PTR()
        can_resize = False
        for x, y in points:
            if not (-32768 <= x <= 32767 and -32768 <= y <= 32767):
                return fallback
            position = (x & 0xFFFF) | ((y & 0xFFFF) << 16)
            if not self.user.SendMessageTimeoutW(hwnd, 0x84, 0, position, 0x22, 35, ctypes.byref(reply)):
                return fallback
            if reply.value == 4 or 10 <= reply.value <= 17:  # HTGROWBOX or sizing edge/corner
                can_resize = True
                break
        with self._guard:
            if record is not None and self._cache.get(hwnd) is record:
                record["canResize"] = can_resize
        return can_resize

    def _address_bar_folder(self, hwnd):
        # Shell 重启后，旧窗口可能仍可见，但已经不在 Shell.Windows() 清单中。
        paths = set()
        @ENUMPROC
        def collect(child, _):
            if (self._class(child) == "ToolbarWindow32" and self.user.IsWindowVisible(child)
                    and self._class(self.user.GetParent(child)) == "Breadcrumb Parent"):
                caption = self._title(child)
                for prefix in (": ", "："):
                    _, sep, path = caption.partition(prefix)
                    if sep and PureWindowsPath(path.strip()).is_absolute():
                        paths.add(path.strip())
                        break
            return True
        self.user.EnumChildWindows(hwnd, collect, 0)
        return {"kind": "folder", "path": paths.pop()} if len(paths) == 1 else None

    def _window(self, identity, title=None):
        hwnd, exe, cls = self._verify(identity)
        value = self._value(hwnd)
        minimized, maximized = bool(self.user.IsIconic(hwnd)), bool(self.user.IsZoomed(hwnd))
        item = {"id": identity, "title": self._title(hwnd) if title is None else title,
                "app": PureWindowsPath(exe).stem, "process": PureWindowsPath(exe).name,
                "icon": "window", **self.icons.get_details(hwnd, identity, exe), "color": "blue", "matcher": {"exe": exe, "class_name": cls, "title": self._title(hwnd)},
                "value": value, "canResize": self._can_resize(hwnd, value, minimized, maximized),
                "minimized": minimized, "maximized": maximized}

        if minimized or maximized:
            placement = self._placement(hwnd)
            item["normalValue"] = self._normal_value(hwnd, placement)
            item["restoreMaximized"] = minimized and bool(placement.flags & 2)

        folder = self._folders.get(hwnd) if cls in ("CabinetWClass", "ExploreWClass") else None
        if (cls in ("CabinetWClass", "ExploreWClass") and not (folder or {}).get("path")
                and PureWindowsPath(exe).name.casefold() == "explorer.exe"):
            from .explorer_tabs import supports_native_tabs
            if not supports_native_tabs():
                folder = self._address_bar_folder(hwnd) or folder
        if folder and "error" not in folder:
            item["matcher"]["folder"] = folder["path"]
            item["launchTarget"] = {**folder, **({"tabs": list(folder["tabs"])} if "tabs" in folder else {})}
        elif folder:
            item["folderError"] = folder["error"]
        elif cls not in ("CabinetWClass", "ExploreWClass"):
            item["launchTarget"] = {"kind": "app", "path": exe}
        return item

    def reorder(self, identities):
        # 按保存的层次将各分组中的窗口逐个放到前一个窗口之后。
        handles = [self._verify(identity)[0] for identity in identities]
        if len(set(handles)) != len(handles):
            raise NativeError("窗口顺序包含重复目标。")
        if len(handles) < 2:
            return len(handles)
        targets = set(handles)
        for attempt in range(3):
            previous = {False: 0, True: 0}
            for identity in reversed(identities):
                hwnd, _, _ = self._verify(identity)
                topmost = bool(self.get_style(hwnd, -20) & 0x8)
                insert_after = previous[topmost]
                previous[topmost] = hwnd
                if not self.user.SetWindowPos(hwnd, insert_after, 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x200):
                    raise NativeError("窗口前后顺序未能完全调整，请刷新检查。")
            time.sleep(0.08)
            actual = []

            @ENUMPROC
            def collect(hwnd, _):
                if hwnd in targets:
                    actual.append(hwnd)
                return True

            if self.user.EnumWindows(collect, 0) and actual == handles[::-1]:
                return len(handles)
        raise NativeError("窗口已摆放，但前后顺序未能恢复。请等目标应用启动完成后重试。")

    def request_close(self, identity):
        hwnd, _, cls = self._verify(identity)
        pid = W.DWORD()
        self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if (not pid.value or pid.value == os.getpid() or self.user.GetWindow(hwnd, 4)
                or cls == "Windows.Internal.Shell.TabProxyWindow"):
            return False
        if not self.user.PostMessageW(hwnd, 0x0010, 0, 0):  # WM_CLOSE
            raise NativeError("无法发送关闭请求。")
        return True

    def read(self, identity):
        with self._physical():
            return self._window(identity)

    def capture(self, identity):
        with self._physical():
            hwnd, _, _ = self._verify(identity)
            placement = self._placement(hwnd)
            return {"id": identity, "value": self._value(hwnd),
                    "normalValue": self._normal_value(hwnd, placement),
                    "restoreMaximized": bool(placement.flags & 2),
                    "placement": bytes(placement), "minimized": bool(self.user.IsIconic(hwnd)),
                    "maximized": bool(self.user.IsZoomed(hwnd))}

    def _tracking_limits(self, hwnd, timeout):
        info, reply = MINMAXINFO(), DWORD_PTR()
        if self.user.SendMessageTimeoutW(hwnd, 0x24, 0, ctypes.addressof(info), 0x22, timeout, ctypes.byref(reply)):
            return info
        return None

    def _limits(self, hwnd, value):
        info = self._tracking_limits(hwnd, timeout=300)
        if info is None:
            if self.user.IsHungAppWindow(hwnd):
                raise NativeError("目标窗口暂时无响应，请稍后重试。")
            return value
        for key, dimension in (("width", "x"), ("height", "y")):
            minimum = getattr(info.ptMinTrackSize, dimension)
            maximum = getattr(info.ptMaxTrackSize, dimension)
            if 0 < minimum <= 65535:
                value[key] = max(value[key], minimum)
            if 0 < maximum <= 65535 and maximum >= minimum:
                value[key] = min(value[key], maximum)
        return value

    def _set(self, identity, value):
        hwnd, _, _ = self._verify(identity)
        before = self._value(hwnd)
        hwnd, _, _ = self._verify(identity)
        ctypes.set_last_error(0)
        if not self.user.SetWindowPos(hwnd, None, value["x"], value["y"], value["width"], value["height"],
                                     0x4 | 0x10 | 0x200 | 0x4000):
            if ctypes.get_last_error() == 5:
                raise NativeError("目标程序的权限较高，无法调整；请以相同权限运行窗口设置。")
            raise NativeError("Windows 未能设置窗口位置。")
        # 异步调用返回只说明请求入队；旧值稳定不能说明目标已经执行。
        # 请求确实改变时，必须先观察到实际变化，再等待结果稳定。
        time.sleep(0.08)
        previous, repeats = None, 0
        for attempt in range(40):
            self._verify(identity)
            actual = self._value(hwnd)
            if actual == before and value != before:
                previous, repeats = None, 0
            elif actual == previous:
                repeats += 1
                if repeats >= 2:
                    return actual
            else:
                repeats, previous = 0, actual
            time.sleep(0.04)
        raise NativeError("目标程序未执行或拒绝了本次调整，请重新读取当前值后重试。")

    def _apply_placement(self, identity, geometry, screens, show_state):
        hwnd, _, _ = self._verify(identity)
        placement = self._placement(hwnd)
        minimized = show_state in ("minimized", "minimizedMaximized")
        maximized = show_state == "maximized"
        placement.showCmd = {"minimized": 7, "minimizedMaximized": 2, "maximized": 3, "normal": 4}[show_state]
        placement.flags = 4 | (2 if show_state == "minimizedMaximized" else 0)
        normal = dict(geometry)
        if not self.get_style(hwnd, -20) & 0x80:
            def overlap(screen):
                return (max(0, min(normal["x"] + normal["width"], screen["x"] + screen["width"]) - max(normal["x"], screen["x"]))
                        * max(0, min(normal["y"] + normal["height"], screen["y"] + screen["height"]) - max(normal["y"], screen["y"])))
            screen = max(screens, key=overlap)
            normal["x"] -= screen["work"]["x"] - screen["x"]
            normal["y"] -= screen["work"]["y"] - screen["y"]
        placement.rcNormalPosition = W.RECT(normal["x"], normal["y"], normal["x"] + normal["width"],
                                            normal["y"] + normal["height"])
        hwnd, _, _ = self._verify(identity)
        if not self.user.SetWindowPlacement(hwnd, ctypes.byref(placement)):
            raise NativeError("Windows 未能应用窗口状态，请检查目标程序权限。")
        time.sleep(0.08)
        stable = 0
        for attempt in range(40):
            self._verify(identity)
            current = self._placement(hwnd)
            if (bool(self.user.IsIconic(hwnd)) == minimized and bool(self.user.IsZoomed(hwnd)) == maximized
                    and (not minimized or bool(current.flags & 2) == (show_state == "minimizedMaximized"))
                    and self._normal_value(hwnd, current) == geometry):
                stable += 1
                if stable >= 3:
                    return self._window(identity)
            else:
                stable = 0
            time.sleep(0.04)
        raise NativeError("目标窗口未按预览切换状态或位置，请检查窗口后重试。")

    def _boundary_screen(self, screen_id):
        screen = next((s for s in self.screens() if s["id"] == screen_id), None)
        if screen is None:
            raise NativeError("限制的显示器已断开，请刷新后重新选择；本次未能应用。")
        return screen

    def apply(self, identity, geometry, boundary_screen_id=None, avoid_taskbar_screen_id=None, show_state=None):
        with self._physical():
            hwnd, _, _ = self._verify(identity)
            if self.user.IsHungAppWindow(hwnd):
                raise NativeError("目标窗口暂时无响应，请稍后重试。")
            requested = validate_geometry(geometry)
            requested = {key: int(math.floor(value + 0.5)) for key, value in requested.items()}
            from .boundary import contain, avoid_taskbar
            boundary = self._boundary_screen(boundary_screen_id) if boundary_screen_id is not None else None
            if boundary is not None:
                requested = contain(requested, boundary)
            def constrain_taskbar(value):
                return (avoid_taskbar(value, self._boundary_screen(avoid_taskbar_screen_id))
                        if avoid_taskbar_screen_id is not None else value)
            requested = constrain_taskbar(requested)
            requested = self._limits(hwnd, requested)
            limited = constrain_taskbar(requested)
            if any(limited[k] < requested[k] for k in ("width", "height")):
                raise NativeError("目标程序的最小尺寸无法避开任务栏；窗口未移动。")
            requested = limited
            screens = self.screens()
            if boundary is not None:
                if requested["width"] > boundary["width"] or requested["height"] > boundary["height"]:
                    raise NativeError("目标程序的最小尺寸超过显示器，无法禁止出界；窗口未移动。")
                requested = contain(requested, boundary)
            else:
                requested = keep_on_screen(requested, screens)
            requested = constrain_taskbar(requested)
            hwnd, _, _ = self._verify(identity)
            if show_state in ("maximized", "minimized", "minimizedMaximized") or (
                    show_state == "normal" and (self.user.IsIconic(hwnd) or self.user.IsZoomed(hwnd))):
                return self._apply_placement(identity, requested, screens, show_state)
            if self.user.IsIconic(hwnd):
                result = self._apply_placement(identity, requested, screens, "minimized")
                if constrain_taskbar(result["value"]) != result["value"]:
                    raise NativeError("最小化窗口的还原位置未能避开任务栏。")
                if boundary is not None and contain(result["value"], self._boundary_screen(boundary_screen_id)) != result["value"]:
                    raise NativeError("最小化窗口的还原位置未能限制在显示器内。")
                result["adjusted"] = result["value"] != {key: int(math.floor(value + 0.5)) for key, value in geometry.items()}
                return result
            if self.user.IsZoomed(hwnd):
                hwnd, _, _ = self._verify(identity)
                self.user.ShowWindowAsync(hwnd, 4)  # SW_SHOWNOACTIVATE：还原但不激活
                for attempt in range(25):
                    self._verify(identity)
                    if not self.user.IsIconic(hwnd) and not self.user.IsZoomed(hwnd):
                        break
                    time.sleep(0.04)
                else:
                    raise NativeError("无法还原目标窗口，请检查目标程序权限。")
            actual = self._set(identity, requested)
            reachable = (contain(actual, self._boundary_screen(boundary_screen_id)) if boundary is not None
                         else keep_on_screen(actual, self.screens()))
            reachable = constrain_taskbar(reachable)
            if reachable != actual:
                actual = self._set(identity, reachable)
            if boundary is not None and contain(actual, self._boundary_screen(boundary_screen_id)) != actual:
                raise NativeError("目标程序拒绝了边界限制，未能禁止出界；请读取当前值或恢复。")
            if constrain_taskbar(actual) != actual:
                raise NativeError("目标程序拒绝了任务栏限制，请读取当前值或恢复。")
            if boundary is None and keep_on_screen(actual, self.screens()) != actual:
                raise NativeError("目标程序限制了位置，未能保留可拖动的标题栏。")
            result = self._window(identity)
            result["adjusted"] = result["value"] != {key: int(math.floor(value + 0.5)) for key, value in geometry.items()}
            return result

    def restore(self, identity, snapshot):
        with self._physical():
            hwnd, _, _ = self._verify(identity)
            if snapshot.get("id") != identity:
                raise NativeError("恢复记录不属于当前窗口。")
            if self.user.IsHungAppWindow(hwnd):
                raise NativeError("目标窗口暂时无响应，请稍后重试。")
            placement = WINDOWPLACEMENT.from_buffer_copy(snapshot["placement"])
            placement.flags |= 4  # WPF_ASYNCWINDOWPLACEMENT
            if placement.showCmd == 1:
                placement.showCmd = 4  # SW_SHOWNOACTIVATE
            elif snapshot["minimized"]:
                placement.showCmd = 7  # SW_SHOWMINNOACTIVE，恢复最小化位置不改变前台。
            hwnd, _, _ = self._verify(identity)
            if not self.user.SetWindowPlacement(hwnd, ctypes.byref(placement)):
                raise NativeError("恢复窗口状态失败，请检查目标程序权限。")
            time.sleep(0.08)
            stable = 0
            for attempt in range(40):
                self._verify(identity)
                state_matches = (bool(self.user.IsIconic(hwnd)) == snapshot["minimized"]
                                 and bool(self.user.IsZoomed(hwnd)) == snapshot["maximized"])
                geometry_matches = self._value(hwnd) == snapshot["value"]
                if state_matches and geometry_matches:
                    stable += 1
                    if stable >= 3:
                        return self._window(identity)
                else:
                    stable = 0
                time.sleep(0.04)
            raise NativeError("目标程序未能完整恢复原始位置和状态，恢复记录已保留。")

    def close(self):
        from .explorer_tabs import close_bridge
        close_bridge()
        self.icons.close()
        self._hook_stop.set()
        if self._hook_thread is not threading.current_thread():
            self._hook_thread.join(timeout=2)
