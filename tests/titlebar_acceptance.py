"""标题栏真实鼠标回归：只点击、拖动和关闭本测试创建的 WebView2 宿主。

直接运行：开发解释器 -X utf8 tests/titlebar_acceptance.py
不调用 window_action 或 SendMessage 代替鼠标手势。来源页面、固定桥接和
宿主 API 都使用当前正式代码；仅隔离配置与目标窗口枚举。
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]
from native_acceptance import Fixture, require


class RealMouse:
    """所有按下先核验命中自建宿主；finally 松键并恢复原光标位置。"""
    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
                    ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    def __init__(self, hwnd):
        class BODY(ctypes.Union):
            _fields_ = [("mi", self.MOUSEINPUT)]
        class INPUT(ctypes.Structure):
            _fields_ = [("type", W.DWORD), ("body", BODY)]
        self.INPUT = INPUT
        self.hwnd = hwnd
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.user.SendInput.argtypes = [W.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self.user.SendInput.restype = W.UINT
        self.user.GetCursorPos.argtypes = [ctypes.POINTER(W.POINT)]
        self.user.WindowFromPoint.argtypes = [W.POINT]
        self.user.WindowFromPoint.restype = W.HWND
        self.user.GetAncestor.argtypes = [W.HWND, W.UINT]
        self.user.GetAncestor.restype = W.HWND
        self.user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
        self.user.GetClientRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
        self.user.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
        self.user.ClientToScreen.argtypes = [W.HWND, ctypes.POINTER(W.POINT)]
        self.user.IsZoomed.argtypes = [W.HWND]
        self.user.IsIconic.argtypes = [W.HWND]
        self.user.IsWindow.argtypes = [W.HWND]
        self.user.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int,
                                         ctypes.c_int, ctypes.c_int, W.UINT]
        self.saved = W.POINT()
        require(self.user.GetCursorPos(ctypes.byref(self.saved)), "无法记录原鼠标位置")
        self.pressed = False
        require(not self.user.GetAsyncKeyState(1) & 0x8000, "鼠标左键正被按住，已停止测试")
        pid = W.DWORD()
        self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        require(pid.value == os.getpid(), "待测试宿主不属于本测试进程")

    def _send(self, flags, x=0, y=0):
        event = self.INPUT()
        event.type = 0
        event.body.mi = self.MOUSEINPUT(x, y, 0, flags, 0, 0)
        require(self.user.SendInput(1, ctypes.byref(event), ctypes.sizeof(event)) == 1,
                "Windows 未接受测试鼠标输入")

    def move(self, x, y):
        left, top = self.user.GetSystemMetrics(76), self.user.GetSystemMetrics(77)
        width, height = self.user.GetSystemMetrics(78), self.user.GetSystemMetrics(79)
        require(width > 1 and height > 1, "真实桌面尺寸无效")
        self._send(0x0001 | 0x8000 | 0x4000,
                   round((x - left) * 65535 / (width - 1)),
                   round((y - top) * 65535 / (height - 1)))

    def point(self):
        current = W.POINT()
        require(self.user.GetCursorPos(ctypes.byref(current)), "无法回读鼠标位置")
        return current.x, current.y

    def hit(self):
        actual = W.POINT(*self.point())
        child = self.user.WindowFromPoint(actual)
        require(child and self.user.GetAncestor(child, 2) == self.hwnd,
                "鼠标位置被其他窗口覆盖，已停止输入")

    def down(self):
        self.hit()
        self.pressed = True
        self._send(0x0002)

    def up(self):
        if self.pressed:
            self._send(0x0004)
            self.pressed = False

    def drag(self, start, delta):
        self.move(*start)
        time.sleep(0.12)
        self.down()
        try:
            time.sleep(0.12)
            for step in range(1, 13):
                self.move(round(start[0] + delta[0] * step / 12),
                          round(start[1] + delta[1] * step / 12))
                time.sleep(0.025)
            time.sleep(0.08)
        finally:
            self.up()
        time.sleep(0.35)

    def double_click(self, point):
        self.move(*point)
        time.sleep(0.1)
        for index in range(2):
            self.down()
            try:
                time.sleep(0.035)
            finally:
                self.up()
            if not index:
                time.sleep(0.08)

    def rect(self):
        result = W.RECT()
        require(self.user.GetWindowRect(self.hwnd, ctypes.byref(result)), "无法读取自建宿主位置")
        return {"x": result.left, "y": result.top,
                "width": result.right - result.left, "height": result.bottom - result.top}

    def physical_point(self, css_point, css_width, css_height):
        client = W.RECT()
        require(self.user.GetClientRect(self.hwnd, ctypes.byref(client)), "无法读取自建宿主客户区")
        origin = W.POINT()
        require(self.user.ClientToScreen(self.hwnd, ctypes.byref(origin)), "无法转换自建宿主客户区")
        return (round(origin.x + css_point[0] * (client.right - client.left) / css_width),
                round(origin.y + css_point[1] * (client.bottom - client.top) / css_height))

    def close(self):
        try:
            self.up()
        finally:
            self.move(self.saved.x, self.saved.y)



class TestProcessJob:
    """宿主获准启动前先纳入测试作业，超时也只清理本测试的进程树。"""
    def __init__(self):
        class BASIC_LIMIT(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                        ("flags", W.DWORD), ("min_working", ctypes.c_size_t),
                        ("max_working", ctypes.c_size_t), ("active_limit", W.DWORD),
                        ("affinity", ctypes.c_size_t), ("priority", W.DWORD),
                        ("scheduling", W.DWORD)]
        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in
                        ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]
        class EXTENDED_LIMIT(ctypes.Structure):
            _fields_ = [("basic", BASIC_LIMIT), ("io", IO_COUNTERS),
                        ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                        ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, W.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = W.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD]
        self.kernel.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
        self.kernel.CloseHandle.argtypes = [W.HANDLE]
        self.handle = self.kernel.CreateJobObjectW(None, None)
        require(bool(self.handle), "无法创建隔离测试进程作业")
        info = EXTENDED_LIMIT()
        info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            self.close()
            raise AssertionError("无法保证测试进程树的退出清理")

    def assign(self, process):
        require(self.kernel.AssignProcessToJobObject(self.handle, W.HANDLE(int(process._handle))),
                "无法隔离测试宿主进程，已取消启动")

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None

def wait_until(predicate, label, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.08)
    raise AssertionError("等待超时：" + label)


def run_host(data_dir, token):
    import app
    app.enable_dpi()
    app.dependency_check()
    import webview
    from host_bridge import WebViewBridge, evaluate
    from window_manager.native import NativeWindows
    from window_manager.service import Service

    fixture = None
    service = bridge = mouse = timer = None
    report = {"passed": [], "failed": [], "evidence": []}
    finished = threading.Event()
    started = False
    actions = []

    class FixtureOnlyWindows(NativeWindows):
        def enumerate(self):
            with self._physical():
                if fixture.process.poll() is not None or not self._supported(fixture.hwnd):
                    return []
                require(self._title(fixture.hwnd) == fixture.title, "专用目标身份变化")
                record, _, _ = self._record(fixture.hwnd)
                return [self._window(record["id"])]

    class RecordedApi(app.Api):
        def window_action(self, *args):
            actions.append(str(args[0]) if args else "")
            return super().window_action(*args)

    try:
        fixture = Fixture("标题栏验收目标_" + token)
        service = Service(data_dir=Path(data_dir), native=FixtureOnlyWindows())
        api = RecordedApi(service, service.logger)
        area = service.native.screens()[0]["work"]
        require(area["width"] >= 1050 and area["height"] >= 740,
                "当前屏幕可用尺寸不足以安全执行标题栏拖动")
        webview.settings["ALLOW_FILE_URLS"] = True
        webview.settings["ALLOW_DOWNLOADS"] = False
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
        entry = (ROOT / "web" / "index.html").as_uri()
        window = webview.create_window(
            "窗口设置标题栏鼠标验收", entry, js_api=None,
            width=900, height=620, x=area["x"] + 45, y=area["y"] + 45,
            min_size=(800, 560), frameless=True, easy_drag=False,
            hidden=True, shadow=True, text_select=True,
        )
        api._window = window
        window.events.maximized += api._on_maximized
        window.events.restored += api._on_restored
        window.events.closed += service.close
        bridge = WebViewBridge(window, api, entry, service.logger)
        api._bridge = bridge
        window.events.closed += bridge.close

        def js(script):
            return evaluate(window, script)

        def anchor(kind):
            value = js("""(()=>{
                const bar=document.querySelector('#window-titlebar').getBoundingClientRect();
                const controls=document.querySelector('.window-controls').getBoundingClientRect();
                const target=document.querySelector(%s);
                const r=target?.getBoundingClientRect();
                const p=%s;
                return {point:p,width:innerWidth,height:innerHeight,
                        tag:document.elementFromPoint(p[0],p[1])?.tagName};
            })()""" % (
                json.dumps({"blank": "#window-titlebar", "nav": "#theme-toggle",
                            "button": "#window-minimize"}[kind]),
                "(()=>{for(let y=bar.top+12;y<bar.bottom-8;y+=8){let start=null;for(let x=bar.left+8;x<bar.right-8;x+=4){const n=document.elementFromPoint(x,y);const free=n&&!n.closest('a,button,input,select,label,.window-caption')&&n.closest('#window-titlebar');if(free){if(start===null)start=x;if(x-start>=48)return [(x+start)/2,y];}else start=null;}}return [-1,-1]})()"
                if kind == "blank" else "[(r.left+r.right)/2,(r.top+r.bottom)/2]"
            ))
            require(value["point"][0] > 0, "标题栏命中区域无效")
            if kind == "blank":
                require(value["tag"] not in ("A", "BUTTON", "INPUT", "SELECT"),
                        "标题栏空白命中了交互控件")
            return mouse.physical_point(value["point"], value["width"], value["height"])

        def perform(label, function):
            try:
                function()
                report["passed"].append(label)
                return True
            except Exception as error:
                report["failed"].append({"check": label, "reason": str(error)})
                return False

        def loaded():
            nonlocal mouse, started
            if started:
                return
            started = True
            try:
                bridge.attach()
                wait_until(lambda: js("document.body.dataset.ready==='true'"), "正式桥接就绪", 25)
                require(js("document.querySelectorAll('#window-list .window-option').length") == 1,
                        "正式列表不只包含专用测试窗口")
                hwnd = int(window.native.Handle.ToInt64())
                mouse = RealMouse(hwnd)
                window.show()
                # 只将本次创建的宿主临时置顶，确保鼠标不会命中用户软件。
                require(mouse.user.SetWindowPos(hwnd, W.HWND(-1), 0, 0, 0, 0,
                                                0x0001 | 0x0002 | 0x0010 | 0x0040),
                        "无法展示自建测试宿主")
                time.sleep(0.3)
                js("""window.__titlebarMouse={down:0,move:0,up:0,double:0};
                    for(const [name,key] of [['pointerdown','down'],['pointermove','move'],['pointerup','up'],['dblclick','double']])
                      document.querySelector('#window-titlebar').addEventListener(name,()=>window.__titlebarMouse[key]++,true);
                    window.__titlebarTrace=[];
                    for(const type of ['pointerdown','pointerup','click','dblclick'])
                      document.addEventListener(type,event=>window.__titlebarTrace.push({
                        type,target:event.target.closest('[id]')?.id,detail:event.detail,
                        x:Math.round(event.clientX),y:Math.round(event.clientY)}),true);
                    true""")

                def blank_drag():
                    before = mouse.rect()
                    action_start = len(actions)
                    start = anchor("blank")
                    delta = (90, 60)
                    mouse.drag(start, delta)
                    after = mouse.rect()
                    moved = {"x": after["x"] - before["x"], "y": after["y"] - before["y"]}
                    report["evidence"].append({
                        "case": "空白标题栏真实鼠标拖动", "mouse_delta": {"x": 90, "y": 60},
                        "window_delta": moved, "html_events": js("window.__titlebarMouse"),
                        "host_actions": actions[action_start:],
                    })
                    require(abs(moved["x"] - 90) <= 20 and abs(moved["y"] - 60) <= 20,
                            "真实鼠标移动后宿主未跟随标题栏")
                    require(after["width"] == before["width"] and after["height"] == before["height"],
                            "标题栏移动意外改变窗口尺寸")

                if not perform("空白标题栏按住鼠标可移动真实宿主", blank_drag):
                    return

                for kind, label in (("nav", "主题开关区域拖动不移动宿主"), ("button", "按钮区域拖动不移动宿主")):
                    def excluded_drag(kind=kind):
                        before = mouse.rect()
                        mouse.drag(anchor(kind), (-35, 65))
                        after = mouse.rect()
                        require(before == after, "交互控件被误当作标题栏拖动区域")
                        require(not mouse.user.IsZoomed(hwnd), "交互控件拖动意外最大化宿主")
                        require(not mouse.user.IsIconic(hwnd), "交互控件拖动意外最小化宿主")
                    perform(label, excluded_drag)

                def edge_resize():
                    # 在桌面内保留拖动余量，避免系统贴边吸附改变测试目标。
                    before=mouse.rect()
                    require(mouse.user.SetWindowPos(hwnd,None,180,180,before["width"],before["height"],0x0010), "无法放置自有验收窗口")
                    time.sleep(0.3)
                    original=mouse.rect()
                    for direction in ("e","s","w","n","se","nw","ne","sw"):
                        for sign in (1,-1):
                            before=mouse.rect()
                            x=before["x"]+(before["width"]-2 if "e" in direction else 2 if "w" in direction else before["width"]//2)
                            y=before["y"]+(before["height"]-2 if "s" in direction else 2 if "n" in direction else before["height"]//2)
                            dx=sign*(35 if "e" in direction else -35 if "w" in direction else 0)
                            dy=sign*(30 if "s" in direction else -30 if "n" in direction else 0)
                            mouse.drag((x,y),(dx,dy))
                            after=mouse.rect()
                            expected_w=before["width"]+sign*35 if dx else before["width"]
                            expected_h=before["height"]+sign*30 if dy else before["height"]
                            require(abs(after["width"]-expected_w)<=4 and abs(after["height"]-expected_h)<=4,
                                    "边角 "+direction+" 未按真实鼠标缩放："+str({"before":before,"after":after,"sign":sign,"start":(x,y)} ))
                    report["evidence"].append({"case":"四边四角真实鼠标放大与缩小","before":original,"after":mouse.rect()})
                if not perform("四边四角均可真实鼠标放大与缩小（16次）",edge_resize):
                    return

                def double_toggle():
                    action_start = len(actions)
                    trace_start = js("window.__titlebarTrace.length")
                    try:
                        mouse.double_click(anchor("blank"))
                        wait_until(lambda: mouse.user.IsZoomed(hwnd), "真实双击标题栏最大化", 4)
                        wait_until(lambda: js("document.querySelector('#window-maximize').getAttribute('aria-label')==='还原'"),
                                   "最大化状态回传", 4)
                        mouse.double_click(anchor("blank"))
                        wait_until(lambda: not mouse.user.IsZoomed(hwnd), "真实双击标题栏还原", 4)
                    finally:
                        report["evidence"].append({
                            "case": "空白标题栏真实双击", "host_actions": actions[action_start:],
                            "html_events": js("window.__titlebarMouse"),
                            "dom_trace": js("window.__titlebarTrace.slice("+str(trace_start)+")"),
                        })
                perform("空白标题栏真实双击最大化和还原", double_toggle)
            except Exception as error:
                report["failed"].append({"check": "真实标题栏验收准备", "reason": str(error)})
            finally:
                try:
                    if mouse:
                        mouse.close()
                finally:
                    finished.set()
                    window.destroy()

        window.events.loaded += loaded
        service.start()
        timer = threading.Timer(85, window.destroy)
        timer.daemon = True
        timer.start()
        webview.start(gui="edgechromium", debug=False, private_mode=True,
                      storage_path=str(Path(data_dir) / "WebView2"))
        if started:
            finished.wait(3)
        if not finished.is_set():
            report["failed"].append({"check": "真实标题栏验收", "reason": "测试超时或宿主意外关闭"})
    except Exception as error:
        report["failed"].append({"check": "真实标题栏宿主", "reason": type(error).__name__})
    finally:
        if timer:
            timer.cancel()
        if mouse:
            mouse.close()
        if bridge:
            bridge.close()
        if service:
            service.close()
        if fixture:
            fixture.close()
    print("TITLEBAR_REPORT:" + json.dumps(report, ensure_ascii=False), flush=True)
    return 1 if report["failed"] else 0


def main():
    parser = argparse.ArgumentParser(description="标题栏真实鼠标拖动验收")
    parser.add_argument("--host", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--data-dir", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--token", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.host:
        require(sys.stdin.readline().strip() == "start-owned-test", "测试宿主缺少隔离启动信号")
        return run_host(args.data_dir, args.token)
    if sys.platform != "win32":
        print("此验收只适用于 Windows。")
        return 2
    report = {"passed": [], "failed": []}
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetCursorPos.argtypes = [ctypes.POINTER(W.POINT)]
    user.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    user.mouse_event.argtypes = [W.DWORD, W.DWORD, W.DWORD, W.DWORD, ctypes.c_size_t]
    original = W.POINT()
    require(user.GetCursorPos(ctypes.byref(original)), "无法记录验收前鼠标位置")
    require(not user.GetAsyncKeyState(1) & 0x8000, "鼠标左键正被按住，未启动验收")
    isolated = tempfile.TemporaryDirectory(prefix="window-settings-titlebar-")
    job = process = None
    began = False
    try:
        job = TestProcessJob()
        process = subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
             "--host", "--data-dir", isolated.name, "--token", uuid.uuid4().hex[:8]],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        job.assign(process)
        process.stdin.write("start-owned-test\n")
        process.stdin.flush()
        began = True
        stdout, _ = process.communicate(timeout=100)
        line = next((line for line in stdout.splitlines()
                     if line.startswith("TITLEBAR_REPORT:")), None)
        if line:
            report = json.loads(line[len("TITLEBAR_REPORT:"):])
        else:
            report["failed"].append({"check": "测试进程", "reason": "宿主未返回测试报告"})
    except subprocess.TimeoutExpired:
        report["failed"].append({"check": "测试进程", "reason": "宿主验收超时"})
    except Exception as error:
        report["failed"].append({"check": "测试隔离", "reason": type(error).__name__})
    finally:
        if began:
            # 即使宿主被超时终止，父进程仍负责释放本轮鼠标手势并恢复光标。
            user.mouse_event(0x0004, 0, 0, 0, 0)
            restored = user.SetCursorPos(original.x, original.y)
            actual = W.POINT()
            restored = restored and user.GetCursorPos(ctypes.byref(actual))
            if not restored or (actual.x, actual.y) != (original.x, original.y):
                report["failed"].append({"check": "鼠标清理", "reason": "原光标位置未可靠恢复"})
        if job:
            job.close()
        if process:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)
        for attempt in range(15):
            try:
                isolated.cleanup()
                break
            except OSError:
                time.sleep(0.1)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
