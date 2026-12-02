"""Windows 窗口设置：WebView2 宿主；只向自有页面开放白名单桥接。"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import importlib.metadata
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import uuid

from version import VERSION

ROOT = Path(__file__).resolve().parent


class StartupError(RuntimeError):
    """可直接显示的静态启动诊断，不包含用户文件路径。"""


def webview_runtime_version(environment):
    try:
        version = str(environment.GetAvailableBrowserVersionString(None) or "")
    except Exception as error:
        raise StartupError("未找到可用的 Microsoft Edge WebView2 Runtime。请安装与 Windows x64 对应的 Evergreen Runtime 后重新启动。") from error
    if not version:
        raise StartupError("未找到可用的 Microsoft Edge WebView2 Runtime。请安装与 Windows x64 对应的 Evergreen Runtime 后重新启动。")
    return version


def enable_dpi():
    """必须在创建窗口或枚举屏幕之前执行。"""
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()


def dependency_check():
    if sys.platform != "win32":
        raise RuntimeError("此软件需要 Windows 10 或 Windows 11。")
    if sys.version_info < (3, 13):
        raise RuntimeError("源码运行需要 Python 3.13 或更高版本。")
    if ctypes.sizeof(ctypes.c_void_p) != 8:
        raise RuntimeError("请使用 64 位 Python。")
    import webview
    try:
        import clr
    except Exception as error:
        raise StartupError("无法加载 .NET 桌面运行环境。请启用或修复 .NET Framework 4.8 后重试。") from error
    from webview.util import interop_dll_path
    os.environ["PATH"] = str(Path(interop_dll_path("win-x64"))) + os.pathsep + os.environ.get("PATH", "")
    clr.AddReference(interop_dll_path("Microsoft.Web.WebView2.Core.dll"))
    from Microsoft.Web.WebView2.Core import CoreWebView2Environment
    runtime = webview_runtime_version(CoreWebView2Environment)
    for name in ("index.html", "app.js", "style.css", "units.js", "drag.js", "bridge.js", "presets.js", "batch.js", "window-frame.js", "overview.js", "overview.css", "confirmed.css", "theme.js", "theme.css", "layout-settings.js"):
        if not (ROOT / "web" / name).is_file():
            raise RuntimeError("界面文件不完整，请恢复源码后重试。")
    component_files = ("explorer_tabs.ps1",) if getattr(sys, "frozen", False) else ("explorer_tabs.py", "explorer_tabs.ps1")
    for name in component_files:
        if not (ROOT / "window_manager" / name).is_file():
            raise RuntimeError("文件夹标签组件不完整，请恢复源码后重试。")
    return {"python": sys.version.split()[0], "pywebview": importlib.metadata.version("pywebview"), "webview2": runtime}


class Api:
    def __init__(self, service, logger):
        self._service = service
        self._logger = logger
        self._window = None
        self._tray = None
        self._maximized = False

    def bootstrap(self):
        return self._service.bootstrap()

    def list_windows(self):
        return self._service.list_windows()

    def status(self):
        return self._service.status()

    def read_window(self, window_id):
        return self._service.read_window(window_id)

    def apply_window(self, window_id, geometry):
        return self._service.apply_window(window_id, geometry)

    def set_taskbar_avoidance(self, window_id, screen_id):
        return self._service.set_taskbar_avoidance(window_id, screen_id)

    def set_boundary(self, window_id, screen_id):
        return self._service.set_boundary(window_id, screen_id)

    def undo_window(self, window_id):
        return self._service.undo_window(window_id)

    def save_state(self, patch):
        return self._service.save_state(patch)

    def arrange(self, rules):
        return self._service.arrange(rules)

    def apply_preview_and_close(self, rules, order, close_ids):
        return self._service.apply_layout_and_close(rules, order, False, close_ids)

    def apply_layout_and_close(self, rules, order, open_missing):
        return self._service.apply_layout_and_close(rules, order, open_missing)

    def set_auto(self, enabled, rules):
        return self._service.set_auto(enabled, rules)

    def startup_status(self):
        return self._service.startup_status()

    def set_startup(self, enabled):
        return self._service.set_startup(enabled)

    def apply_taskbar_order(self, screen_id, original, names):
        return self._service.apply_taskbar_order(screen_id, original, names)

    def reorder(self, order):
        return self._service.reorder(order)

    def open_windows(self, rules, arrange_after, order):
        return self._service.open_windows(rules, arrange_after, order)

    def run_startup_layout(self):
        return self._service.run_startup_layout()

    def window_action(self, action):
        resize_hits = {"resize-w": 10, "resize-e": 11, "resize-n": 12, "resize-nw": 13,
                       "resize-ne": 14, "resize-s": 15, "resize-sw": 16, "resize-se": 17}
        close_actions = ("close-hide", "close-exit", "close-hide-remember", "close-exit-remember")
        if action not in ("minimize", "maximize", "close", "drag", *close_actions, *resize_hits):
            return {"ok": False, "error": "无法识别的窗口操作。"}
        if self._window is None:
            return {"ok": False, "error": "主窗口尚未就绪。"}
        try:
            if action == "minimize":
                self._window.minimize()
            elif action == "maximize":
                if self._maximized:
                    self._window.restore()
                else:
                    self._window.maximize()
            elif action == "close":
                from window_manager.tray import read_close_behavior
                choice = read_close_behavior(self._service.data_dir)
                if choice == "hide" and self._tray is None:
                    choice = "ask"
                return {"ok": True, "data": {"closeBehavior": choice, "trayAvailable": self._tray is not None}}
            elif action in close_actions:
                from window_manager.tray import write_close_behavior
                choice = action.split("-")[1]
                if choice == "hide" and self._tray is None:
                    return {"ok": False, "error": "系统托盘暂时不可用。"}
                if action.endswith("-remember"):
                    write_close_behavior(self._service.data_dir, choice)
                # 延迟到桥接响应返回后再隐藏或关闭。
                timer = threading.Timer(0.15, self._window.hide if choice == "hide" else self._window.destroy)
                timer.daemon = True
                timer.start()
            elif action == "drag" or action in resize_hits:
                # WebView2鼠标捕获属于界面线程，桥接工作线程不能释放它。
                from System import Action
                def drag_on_ui():
                    user = ctypes.WinDLL("user32", use_last_error=True)
                    user.GetAsyncKeyState.argtypes = [ctypes.c_int]
                    user.GetAsyncKeyState.restype = ctypes.c_short
                    # 消息排队期间可能已经松键，不能启动迟到的系统拖动循环。
                    if not user.GetAsyncKeyState(0x01) & 0x8000:
                        return
                    if action in resize_hits and self._maximized:
                        return
                    point = wintypes.POINT()
                    user.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
                    user.GetCursorPos.restype = wintypes.BOOL
                    if not user.GetCursorPos(ctypes.byref(point)):
                        raise ctypes.WinError(ctypes.get_last_error())
                    user.ReleaseCapture.argtypes = []
                    user.ReleaseCapture.restype = wintypes.BOOL
                    user.ReleaseCapture()
                    user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                    user.SendMessageW.restype = ctypes.c_ssize_t
                    hwnd = int(self._window.native.Handle.ToInt64())
                    position = (point.x & 0xFFFF) | ((point.y & 0xFFFF) << 16)
                    user.SendMessageW(hwnd, 0xA1, resize_hits.get(action, 2), position)
                self._window.native.Invoke(Action(drag_on_ui))
            return {"ok": True, "data": {"maximized": self._maximized}}
        except Exception:
            self._logger.exception("主窗口操作失败", extra={"operation_id": uuid.uuid4().hex[:12]})
            return {"ok": False, "error": "窗口操作失败，请重试。"}

    def log_client_error(self, message):
        # 前端异常可能包含窗口标题或路径，仅记录类型和有限的安全摘要。
        kind = str(message).split(":")[0][:60]
        safe = kind if kind in ("TypeError", "ReferenceError", "SyntaxError", "Error") else "界面异常"
        self._logger.error(safe, extra={"operation_id": uuid.uuid4().hex[:12]})
        return {"ok": True, "data": None}

    def _on_maximized(self):
        self._maximized = True
        self._notify_frame()

    def _on_restored(self):
        self._maximized = False
        self._notify_frame()

    def _notify_frame(self):
        if getattr(self, "_bridge", None):
            self._bridge.send({"event": "host-window-state", "detail": {"maximized": self._maximized}})


def main(argv=None):
    parser = argparse.ArgumentParser(description="窗口设置")
    parser.add_argument("--check", "--verify-only", action="store_true", help="检查源码和运行环境，不打开界面")
    parser.add_argument("--diagnostic-failure", action="store_true", help="验证可控失败日志")
    parser.add_argument("--smoke-test", action="store_true", help="隔离数据的隐藏窗口启动测试")
    parser.add_argument("--data-dir", type=Path, help="指定独立配置与日志目录")
    parser.add_argument("--log-dir", type=Path, help="指定日志目录，默认软件文件夹")
    parser.add_argument("--startup", action="store_true", help="Windows 登录启动入口")
    args = parser.parse_args(argv)
    from window_manager.logging_setup import create_logger, close_logger, default_data_dir, operation, application_log_dir
    isolated = None
    try:
        isolated = tempfile.TemporaryDirectory(prefix="window-settings-smoke-") if args.smoke_test and args.data_dir is None else None
        data_dir = Path(isolated.name) if isolated else (args.data_dir or default_data_dir())
        log_dir = application_log_dir(data_dir, args.log_dir, args.data_dir is not None or isolated is not None)
        try:
            logger = create_logger(data_dir, log_dir=log_dir)
        except OSError:
            log_dir = Path(data_dir) / "logs"
            logger = create_logger(data_dir)
            logger.warning("软件文件夹暂时无法写入日志，本次日志回退到本地应用数据目录。")
        os.environ["WINDOW_SETTINGS_LOG_DIR"] = str(log_dir)
    except Exception:
        message = "无法创建应用数据或日志目录，请检查目录权限和磁盘空间。"
        print(message, file=sys.stderr)
        if not args.check and not args.smoke_test and sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(None, message, "窗口设置", 0x10)
        if isolated:
            try:
                isolated.cleanup()
            except OSError:
                pass
        return 1
    def unhandled(exc_type, exc_value, tb):
        logger.error("未处理的程序异常", exc_info=(exc_type, exc_value, tb), extra={"operation_id": "unhandled"})
    sys.excepthook = unhandled
    threading.excepthook = lambda event: unhandled(event.exc_type, event.exc_value, event.exc_traceback)
    service = None
    smoke_result = {"done": False, "ok": False}
    mutex = None
    try:
        logger.info("程序从原入口直接启动，不创建或启动本机程序缓存。")
        enable_dpi()
        with operation(logger, "启动检查"):
            logger.info("窗口设置启动，版本 %s", VERSION)
            if args.diagnostic_failure:
                raise RuntimeError("可控检查失败：验证错误日志。")
            environment = dependency_check()
            logger.info("运行依赖检查通过：%s", environment)
        if args.check:
            print("源码与运行环境检查通过，版本 " + VERSION)
            return 0
        from window_manager.service import Service
        import webview
        if not args.smoke_test:
            # 同一配置目录只运行一个自动安排服务。
            import hashlib
            name = "Local\\WindowSettings-" + hashlib.sha256(str(data_dir.resolve()).encode("utf-8")).hexdigest()[:16]
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            kernel.CreateMutexW.restype = wintypes.HANDLE
            mutex = kernel.CreateMutexW(None, False, name)
            if not mutex:
                raise ctypes.WinError(ctypes.get_last_error())
            if ctypes.get_last_error() == 183:
                ctypes.windll.user32.MessageBoxW(None, "窗阵已在运行，请从任务栏或通知区域打开。", "窗阵", 0x40)
                return 0
        service = Service(data_dir=data_dir, logger=logger)
        api = Api(service, logger)
        webview.settings["ALLOW_FILE_URLS"] = True
        webview.settings["ALLOW_DOWNLOADS"] = False
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
        window = webview.create_window(
            "窗口设置", (ROOT / "web" / "index.html").as_uri(), js_api=None,
            width=1080, height=720, min_size=(800, 560), frameless=True,
            easy_drag=False, shadow=True, background_color="#FFFFFF",
            hidden=args.smoke_test, text_select=True
        )
        api._window = window
        window.events.maximized += api._on_maximized
        window.events.restored += api._on_restored
        window.events.closed += service.close

        from host_bridge import WebViewBridge, evaluate
        bridge = WebViewBridge(window, api, (ROOT / 'web' / 'index.html').as_uri(), logger)
        api._bridge = bridge
        window.events.closed += bridge.close

        def loaded():
            try:
                from window_manager.native import mark_host_window
                mark_host_window(int(window.native.Handle.ToInt64()))
                bridge.attach()
            except Exception:
                logger.exception("主窗口导航保护初始化失败", extra={"operation_id": "host-security"})
                window.destroy()
                return
            if api._tray is None and not args.smoke_test:
                try:
                    from System import Action
                    def attach_tray():
                        from window_manager.tray import WindowTray, write_close_behavior

                        def reset_close_behavior(sender, event):
                            try:
                                write_close_behavior(data_dir, "ask")
                            except OSError:
                                from System.Windows.Forms import MessageBox
                                logger.exception("恢复关闭提示失败")
                                MessageBox.Show("无法恢复关闭提示，请检查窗阵的配置目录。", "窗阵")

                        api._tray = WindowTray(window.native, ROOT / "web" / "app-icon.ico", reset_close_behavior)
                    window.native.Invoke(Action(attach_tray))
                    logger.info("窗阵系统托盘已就绪。")
                except Exception:
                    logger.exception("系统托盘初始化失败", extra={"operation_id": "tray"})
            if args.smoke_test:
                try:
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline:
                        result = evaluate(window,
                            "({bridge:!!window.appBridge?.bootstrap,"
                            "content:!!document.querySelector('#window-list'),"
                            "ready:document.body.dataset.ready==='true',"
                            "preview:!!document.querySelector('.preview-bar')})"
                        )
                        if result and result.get("bridge") and result.get("content") and result.get("ready"):
                            smoke_result.update(done=True, ok=not result.get("preview"))
                            break
                        time.sleep(0.25)
                except Exception:
                    logger.exception("隐藏窗口检查失败", extra={"operation_id": "smoke"})
                finally:
                    window.destroy()

        def close_tray():
            if api._tray is not None:
                api._tray.close()
                api._tray = None

        window.events.closing += close_tray
        window.events.loaded += loaded
        service.start()
        timer = None
        if args.smoke_test:
            timer = threading.Timer(35, window.destroy)
            timer.daemon = True
            timer.start()
        try:
            webview.start(gui="edgechromium", icon=str(ROOT / "web" / "app-icon.ico"), debug=False, private_mode=True, storage_path=str(data_dir / "WebView2"))
        finally:
            if timer:
                timer.cancel()
        if args.smoke_test:
            if not smoke_result["ok"]:
                raise RuntimeError("真实 WebView2 界面启动检查未通过。")
            print("真实 WebView2 窗口、桥接和正式界面启动检查通过。")
        logger.info("窗口设置正常退出")
        return 0
    except Exception as error:
        logger.exception("启动或运行失败", extra={"operation_id": "startup"})
        print("窗口设置未能运行，请检查错误日志。", file=sys.stderr)
        if args.smoke_test:
            error_log = log_dir / "错误.log"
            if error_log.exists():
                print(error_log.read_text(encoding="utf-8"), file=sys.stderr)
        if not args.check and not args.smoke_test and sys.platform == "win32":
            reason = str(error) if isinstance(error, StartupError) else "错误类型：" + type(error).__name__
            ctypes.windll.user32.MessageBoxW(None, "启动失败。\n\n" + reason + "\n\n错误日志：" + str(log_dir / "错误.log"), "窗口设置", 0x10)
        return 1
    finally:
        if service:
            service.close()
        if mutex:
            kernel = ctypes.WinDLL("kernel32")
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle(mutex)
        close_logger(logger)
        if isolated:
            # WebView2退出时文件可能短暂锁定，不影响测试结论。
            try:
                isolated.cleanup()
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
