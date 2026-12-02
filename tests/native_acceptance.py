"""真实 Win32 验收：仅操作本脚本创建的专用测试窗口。
运行：python -X utf8 tests/native_acceptance.py
不安装依赖；配置保存在临时隔离目录；结束时关闭全部测试窗口。
"""
from __future__ import annotations
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import uuid


def fixture_main(title, visible=True, resize_mode="normal"):
    """独立子进程运行可枚举、有最小尺寸的真实顶层测试窗口。"""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:
        user32.SetProcessDPIAware()
    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND,
                                wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASS(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
        ]

    class WINDOWPOS(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND), ("hwndInsertAfter", wintypes.HWND),
            ("x", ctypes.c_int), ("y", ctypes.c_int),
            ("cx", ctypes.c_int), ("cy", ctypes.c_int), ("flags", wintypes.UINT),
        ]

    class TrackingSizes(ctypes.Structure):
        _fields_ = [(name, wintypes.POINT) for name in
                    ("reserved", "max_size", "max_position", "min_track", "max_track")]

    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                  wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE

    @WNDPROC
    def wndproc(hwnd, message, wparam, lparam):
        if message == 0x0084 and resize_mode == "no-edge":
            return 1  # HTCLIENT，保留 WS_THICKFRAME 但取消边缘拉伸。
        if message == 0x0024 and resize_mode == "equal-limits":
            sizes = ctypes.cast(lparam, ctypes.POINTER(TrackingSizes)).contents
            sizes.min_track = sizes.max_track = wintypes.POINT(540, 360)
            return 0
        if message == 0x0046:  # WM_WINDOWPOSCHANGING
            position = ctypes.cast(lparam, ctypes.POINTER(WINDOWPOS)).contents
            if not (position.flags & 0x0001):  # SWP_NOSIZE
                position.cx = max(320, position.cx)
                position.cy = max(220, position.cy)
        if message == 0x0010:
            user32.DestroyWindow(hwnd)
            return 0
        if message == 0x0002:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, message, wparam, lparam)

    instance = kernel32.GetModuleHandleW(None)
    window_class = WNDCLASS()
    window_class.lpfnWndProc = wndproc
    window_class.hInstance = instance
    window_class.hbrBackground = 6
    window_class.lpszClassName = "WindowSettingsNativeAcceptanceFixture"
    if not user32.RegisterClassW(ctypes.byref(window_class)):
        raise ctypes.WinError(ctypes.get_last_error())
    hwnd = user32.CreateWindowExW(
        0, window_class.lpszClassName, title, 0x00CF0000,
        60, 60, 540, 360, None, None, instance, None
    )
    if not hwnd:
        raise ctypes.WinError(ctypes.get_last_error())

    if visible:
        user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE

    def rectangle():
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise ctypes.WinError(ctypes.get_last_error())
        return {"x": rect.left, "y": rect.top, "width": rect.right - rect.left,
                "height": rect.bottom - rect.top}

    def emit(value):
        print(json.dumps(value, ensure_ascii=False), flush=True)

    commands = queue.Queue()

    def reader():
        for line in sys.stdin:
            try:
                commands.put(json.loads(line))
            except (ValueError, TypeError):
                commands.put({"command": "close"})
        commands.put({"command": "close"})

    threading.Thread(target=reader, daemon=True).start()
    emit({"hwnd": int(hwnd), "value": rectangle(), "pid": os.getpid()})
    alive = True
    message = wintypes.MSG()
    while alive:
        while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            if message.message == 0x0012:
                alive = False
                break
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))
        try:
            command = commands.get_nowait()
        except queue.Empty:
            time.sleep(0.015)
            continue
        name = command.get("command")
        if name == "close":
            emit({"ok": True})
            user32.DestroyWindow(hwnd)
            break
        if name == "move":
            value = command["value"]
            user32.ShowWindow(hwnd, 9)
            user32.SetWindowPos(hwnd, None, value["x"], value["y"],
                                value["width"], value["height"], 0x0004 | 0x0010)
        elif name == "restore":
            user32.ShowWindow(hwnd, 9)
        elif name == "activate":
            user32.ShowWindow(hwnd, 9)
            user32.SetForegroundWindow(hwnd)
        elif name == "show":
            user32.ShowWindow(hwnd, 4)
        elif name == "minimize":
            user32.ShowWindow(hwnd, 6)
        elif name == "maximize":
            user32.ShowWindow(hwnd, 3)
        emit({"value": rectangle()})
    return 0


class CheckFailure(Exception):
    pass


def require(condition, message):
    if not condition:
        raise CheckFailure(message)


class Fixture:
    def __init__(self, title, visible=True, resize_mode="normal"):
        self.title = title
        self._output = queue.Queue()
        self.process = subprocess.Popen(
            [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--fixture", title,
             "--fixture-resize-mode", resize_mode]
            + ([] if visible else ["--fixture-hidden"]),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        def read_output():
            for line in self.process.stdout:
                self._output.put(line)

        threading.Thread(target=read_output, daemon=True).start()
        try:
            ready = self._receive()
            self.hwnd = ready["hwnd"]
            self.initial = ready["value"]
        except Exception:
            self.close()
            raise

    def _receive(self, timeout=8):
        try:
            return json.loads(self._output.get(timeout=timeout))
        except (queue.Empty, ValueError):
            raise CheckFailure("专用测试窗口未按时响应") from None

    def send(self, command, **kwargs):
        require(self.process.poll() is None, "专用测试窗口已意外结束")
        try:
            self.process.stdin.write(json.dumps({"command": command, **kwargs}) + "\n")
            self.process.stdin.flush()
        except (BrokenPipeError, OSError):
            raise CheckFailure("专用测试窗口通信失败") from None
        return self._receive()

    def rect(self):
        return self.send("read")["value"]

    def move(self, value):
        return self.send("move", value=value)["value"]

    def close(self):
        process = self.process
        if process.poll() is None:
            try:
                process.stdin.write('{"command":"close"}\n')
                process.stdin.flush()
                process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream:
                stream.close()


def data(response):
    require(isinstance(response, dict) and response.get("ok") is True,
            "业务接口未返回成功结果")
    return response["data"]


def assert_rect(actual, expected, tolerance=1):
    require(all(abs(actual[key] - expected[key]) <= tolerance
                for key in ("x", "y", "width", "height")),
            "窗口实际位置与尺寸不符")


def wait_for(predicate, timeout=6):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if predicate():
            return True
        time.sleep(0.08)
    return False


def intersects_titlebar(value, screen):
    area = screen.get("work", screen)
    horizontal = min(value["x"] + value["width"], area["x"] + area["width"]) - max(value["x"], area["x"])
    return horizontal > 0 and area["y"] <= value["y"] < area["y"] + area["height"]



def verify_focus(service, identity, a, b, desired, manual):
    """只读比对当前前台窗口；绝不强行激活或操作用户的其他窗口。"""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    report = {"passed": [], "uncovered": []}
    for target_state in ("move", "minimize", "maximize"):
        if target_state == "move":
            a.move(manual)
        else:
            a.send(target_state)
        b.send("activate")
        time.sleep(0.1)
        for action, execute in (
            ("应用", lambda: service.apply_window(identity, desired)),
            ("恢复", lambda: service.undo_window(identity)),
        ):
            label = {"move": "普通", "minimize": "最小化", "maximize": "最大化"}[target_state] + "窗口" + action
            before = user32.GetForegroundWindow()
            data(execute())
            after = user32.GetForegroundWindow()
            if before == a.hwnd or not before:
                report["uncovered"].append(label + "前无法建立非目标前台基线，焦点保持未覆盖")
            elif after == before:
                report["passed"].append(label + "不抢焦点")
            elif after == a.hwnd:
                raise CheckFailure(label + "使目标窗口抢走前台焦点")
            else:
                report["uncovered"].append(label + "期间发生外部焦点变化，焦点保持未覆盖")
    a.move(desired)
    return report


def run_focus_checks():
    """独立最小焦点复验，不重复已经通过的完整功能验收。"""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from window_manager.service import Service
    instances = []
    service = None
    report = {"passed": [], "failed": [], "uncovered": []}
    with tempfile.TemporaryDirectory(prefix="window-settings-focus-") as isolated:
        try:
            token = uuid.uuid4().hex[:10]
            for name in ("窗口设置验收甲_", "窗口设置验收乙_"):
                instances.append(Fixture(name + token))
            a, b = instances
            service = Service(data_dir=Path(isolated))
            snapshot = data(service.bootstrap())
            row = next(item for item in snapshot["windows"] if item["title"] == a.title)
            primary = next((item for item in snapshot["screens"] if item["primary"]), snapshot["screens"][0])
            area = primary.get("work", primary)
            desired = {"x": area["x"] + 70, "y": area["y"] + 60,
                       "width": min(680, max(400, area["width"] - 160)),
                       "height": min(440, max(260, area["height"] - 160))}
            manual = {**desired, "x": desired["x"] + 90, "y": desired["y"] + 65}
            focus = verify_focus(service, row["id"], a, b, desired, manual)
            report.update(focus)
        except Exception as error:
            reason = str(error) if isinstance(error, CheckFailure) else type(error).__name__
            report["failed"].append({"check": "前台焦点保持", "reason": reason})
        finally:
            try:
                if service is not None:
                    service.close()
            finally:
                for instance in reversed(instances):
                    instance.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["failed"] else 0

def run_checks():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from window_manager.service import Service

    report = {"passed": [], "failed": [], "uncovered": []}
    fixtures = []
    service = None
    current_check = "启动专用测试窗口"
    token = uuid.uuid4().hex[:10]
    name_a, name_b = "窗口设置验收甲_" + token, "窗口设置验收乙_" + token

    def create(title, visible=True):
        instance = Fixture(title, visible=visible)
        fixtures.append(instance)
        return instance

    def passed(name):
        report["passed"].append(name)

    def window(instance):
        rows = data(service.bootstrap())["windows"]
        matches = [row for row in rows if row["title"] == instance.title]
        require(len(matches) == 1, "无法唯一定位专用测试窗口")
        return matches[0]

    with tempfile.TemporaryDirectory(prefix="window-settings-acceptance-") as isolated:
        try:
            a, b = create(name_a), create(name_b)
            service = Service(data_dir=Path(isolated))
            snapshot = data(service.bootstrap())
            screens = snapshot["screens"]
            require(bool(screens), "未检测到真实显示器")
            primary = next((screen for screen in screens if screen["primary"]), screens[0])
            work = primary.get("work", primary)
            desired = {"x": work["x"] + 70, "y": work["y"] + 60,
                       "width": min(680, max(400, work["width"] - 160)),
                       "height": min(440, max(260, work["height"] - 160))}
            manual = {**desired, "x": desired["x"] + 90, "y": desired["y"] + 65}
            current_check = "读取真实窗口位置"
            wa, wb = window(a), window(b)
            assert_rect(data(service.read_window(wa["id"]))["value"], a.rect())
            assert_rect(data(service.read_window(wb["id"]))["value"], b.rect())
            passed(current_check)

            current_check = "启动应用并布局后按保存顺序恢复窗口层次"
            ordered_windows = [wa, wb]
            rules = [{"id": item["id"], "matcher": item["matcher"], "value": item["value"]}
                     for item in ordered_windows]
            for ordered in (ordered_windows, ordered_windows[::-1]):
                order = [{"id": item["id"], "matcher": item["matcher"]} for item in ordered]
                response = service.open_windows(rules, True, order)
                require(response["ok"], response.get("error", ""))
                require(response["data"]["success"] == 2, "批量布局未完成")
                expected = [item["id"] for item in reversed(ordered)]
                observed = [item["id"] for item in service.native.enumerate() if item["id"] in expected]
                require(observed == expected, "窗口前后顺序与已存布局不同")
            passed(current_check)

            current_check = "应用并回读实际位置尺寸"
            result = data(service.apply_window(wa["id"], desired))
            assert_rect(result["value"], desired)
            assert_rect(a.rect(), result["value"])
            passed(current_check)

            current_check = "处理目标窗口最小尺寸限制"
            result = data(service.apply_window(wa["id"], {**desired, "width": 1, "height": 1}))
            actual = a.rect()
            require(actual["width"] >= 320 and actual["height"] >= 220,
                    "测试窗口的最小尺寸限制失效")
            assert_rect(result["value"], actual)
            require(result.get("canUndo") is True, "成功应用后未保留撤销")
            passed(current_check)

            current_check = "恢复应用前的位置尺寸"
            result = data(service.undo_window(wa["id"]))
            assert_rect(result["value"], desired)
            assert_rect(a.rect(), desired)
            passed(current_check)

            current_check = "允许部分越界且标题栏仍可触及"
            data(service.set_boundary(wa["id"], None))
            data(service.set_taskbar_avoidance(wa["id"], None))
            partial = {**desired, "x": work["x"] - desired["width"] + 70}
            result = data(service.apply_window(wa["id"], partial))["value"]
            require(result["x"] < work["x"] and intersects_titlebar(result, primary),
                    "部分越界被禁止或窗口失去可见标题栏")
            assert_rect(result, a.rect())
            for position in (
                {"x": work["x"] - 50000, "y": work["y"] - 50000},
                {"x": work["x"] + work["width"] + 50000,
                 "y": work["y"] + work["height"] + 50000},
            ):
                result = data(service.apply_window(wa["id"], {**desired, **position}))["value"]
                require(any(intersects_titlebar(result, screen) for screen in screens),
                        "完全越界后没有保留可见标题栏")
                assert_rect(result, a.rect())
            passed(current_check)

            current_check = "最小化窗口保存还原布局且最大化窗口可应用"
            a.send("minimize")
            result = data(service.apply_window(wa["id"], desired))
            require(result["minimized"] is True,
                    "应用布局不应强制弹出已最小化窗口")
            assert_rect(result["value"], desired)
            assert_rect(a.send("restore")["value"], desired)
            a.send("maximize")
            result = data(service.apply_window(wa["id"], desired))
            require(not result["minimized"] and not result["maximized"],
                    "向最大化窗口应用具体几何后未恢复普通状态")
            assert_rect(result["value"], desired)
            assert_rect(a.rect(), desired)
            passed(current_check)

            current_check = "排列已打开窗口时恢复最小化的窗口"
            a.send("minimize")
            arranged = data(service.arrange([{"id": wa["id"], "matcher": wa["matcher"],
                                              "value": desired, "showState": "normal"}]))
            require(arranged["success"] == 1, "批量排列未执行")
            require(not data(service.read_window(wa["id"]))["minimized"], "窗口仍处于最小化")
            assert_rect(a.rect(), desired)
            passed(current_check)

            current_check = "启动应用并布局时恢复已打开的最小化窗口"
            a.send("minimize")
            arranged = data(service.open_windows(
                [{"id": wa["id"], "matcher": wa["matcher"], "value": manual}], True, []))
            require(arranged["success"] == 1, "启动应用并布局未成功")
            require(not data(service.read_window(wa["id"]))["minimized"], "窗口仍处于最小化")
            assert_rect(a.rect(), manual)
            passed(current_check)

            current_check = "按预览在普通、最小化、最大化之间切换"
            for state, minimized, maximized in [
                ("minimized", True, False), ("maximized", False, True),
                ("minimizedMaximized", True, False), ("normal", False, False),
                ("maximized", False, True), ("normal", False, False),
                ("minimizedMaximized", True, False), ("normal", False, False)
            ]:
                result = data(service.apply_window(wa["id"], {**manual, "showState": state}))
                observed = data(service.read_window(wa["id"]))
                require(observed["minimized"] == minimized and observed["maximized"] == maximized,
                        "Windows 回读的状态与预览不一致：" + state)
                assert_rect(observed.get("normalValue", observed["value"]), manual)
            passed(current_check)

            current_check = "应用及恢复不抢前台焦点"
            focus = verify_focus(service, wa["id"], a, b, desired, manual)
            report["uncovered"].extend(focus["uncovered"])
            if len(focus["passed"]) == 6:
                passed(current_check)

            current_check = "关闭目标返回错误且批量报告部分失败"
            b.close()
            require(service.apply_window(wb["id"], desired).get("ok") is False,
                    "已关闭的窗口错误地报告应用成功")
            rules = [{"id": wa["id"], "matcher": wa["matcher"], "value": desired},
                     {"id": wb["id"], "matcher": wb["matcher"], "value": desired}]
            result = data(service.arrange(rules))
            require(result["success"] == 1 and result["failed"] == 1,
                    "批量操作未分别报告成功和失败")
            assert_rect(a.rect(), desired)
            passed(current_check)

            current_check = "中文布局与单位配置持久化重开"
            preset = {"id": "acceptance-preset", "name": "验收常用布局",
                      "unit": "px", **desired, "owner": None}
            active = [rules[0]]
            saved = {"presets": [preset], "displayUnit": "percent",
                     "batchLayouts": [{"id": "acceptance-batch", "name": "验收整套布局",
                                       "windows": active}],
                     "activeRules": active, "autoEnabled": False}
            data(service.save_state(saved))
            service.close()
            service = Service(data_dir=Path(isolated))
            state = data(service.bootstrap())["state"]
            require(state["presets"] == [preset] and state["displayUnit"] == "percent",
                    "常用布局或单位未被完整恢复")
            require(state["batchLayouts"][0]["name"] == "验收整套布局"
                    and state["activeRules"][0]["value"] == desired,
                    "批量布局或窗口对应关系未被完整恢复")
            passed(current_check)

            current_check = "自动安排不改动启动时已存在的窗口"
            data(service.set_auto(True, active))
            service.start()
            a.move(manual)
            time.sleep(1.8)
            assert_rect(a.rect(), manual)
            passed(current_check)

            current_check = "同程序不同标题不误匹配"
            a.close()
            other = create(name_b)
            untouched = other.rect()
            time.sleep(1.8)
            assert_rect(other.rect(), untouched)
            passed(current_check)

            current_check = "新窗口精确匹配并自动安排"
            a = create(name_a)
            def at_desired():
                actual = a.rect()
                return all(abs(actual[key] - desired[key]) <= 1 for key in desired)
            require(wait_for(at_desired), "新打开的匹配窗口没有自动应用布局")
            passed(current_check)

            current_check = "自动安排后手动移动不反复归位"
            a.move(manual)
            time.sleep(1.8)
            assert_rect(a.rect(), manual)
            passed(current_check)

            current_check = "相同程序相同标题的多个窗口不猜测"
            a.close()
            time.sleep(0.8)
            duplicate_a = create(name_a, visible=False)
            duplicate_b = create(name_a, visible=False)
            duplicate_a.send("show")
            duplicate_b.send("show")
            original_a, original_b = duplicate_a.rect(), duplicate_b.rect()
            time.sleep(2.2)
            assert_rect(duplicate_a.rect(), original_a)
            assert_rect(duplicate_b.rect(), original_b)
            passed(current_check)

            current_check = "真实多屏定位"
            if len(screens) > 1:
                data(service.set_auto(False, []))
                secondary = next(screen for screen in screens if screen["id"] != primary["id"])
                area = secondary.get("work", secondary)
                target = {"x": area["x"] + 40, "y": area["y"] + 40,
                          "width": min(540, max(320, area["width"] - 80)),
                          "height": min(360, max(220, area["height"] - 80))}
                other_window = window(other)
                result = data(service.apply_window(other_window["id"], target))
                assert_rect(result["value"], target)
                assert_rect(other.rect(), target)
                passed(current_check)
            else:
                report["uncovered"].append("当前硬件只有一块显示器，未实测跨屏或混合 DPI")
            report["uncovered"].append("未操作管理员权限、拒绝调整尺寸或第三方应用窗口")
        except Exception as error:
            reason = str(error) if isinstance(error, CheckFailure) else type(error).__name__
            report["failed"].append({"check": current_check, "reason": reason})
        finally:
            try:
                if service is not None:
                    service.close()
            finally:
                for instance in reversed(fixtures):
                    try:
                        instance.close()
                    except (OSError, subprocess.TimeoutExpired):
                        report["failed"].append({
                            "check": "清理专用测试窗口", "reason": "测试进程未可靠结束"
                        })
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["failed"] else 0


def main():
    parser = argparse.ArgumentParser(description="窗口设置专用真实窗口功能验收")
    parser.add_argument("--fixture", metavar="TITLE", help=argparse.SUPPRESS)
    parser.add_argument("--fixture-hidden", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--fixture-resize-mode", choices=("normal", "no-edge", "equal-limits"),
                        default="normal", help=argparse.SUPPRESS)
    parser.add_argument("--focus-only", action="store_true", help="仅验证专用窗口应用和恢复时的前台焦点")
    args = parser.parse_args()
    if args.fixture:
        return fixture_main(args.fixture, visible=not args.fixture_hidden, resize_mode=args.fixture_resize_mode)
    if sys.platform != "win32":
        print("此验收只适用于 Windows。")
        return 2
    return run_focus_checks() if args.focus_only else run_checks()


if __name__ == "__main__":
    raise SystemExit(main())
