"""固定消息桥：不使用 eval/new Function，来源与方法双重白名单。"""
from concurrent.futures import ThreadPoolExecutor
import json
import threading
from urllib.parse import unquote

METHODS = {
    "startup_status": 0,
    "set_startup": 1,
    "reorder": 1,
    "apply_taskbar_order": 3,
    "open_windows": 3,
    "apply_layout_and_close": 3,
    "apply_preview_and_close": 3,
    "run_startup_layout": 0,
    "bootstrap": 0, "list_windows": 0, "status": 0, "read_window": 1,
           "apply_window": 2, "set_boundary": 2, "set_taskbar_avoidance": 2, "undo_window": 1, "save_state": 1, "arrange": 1,
           "set_auto": 2, "window_action": 1, "log_client_error": 1}
CHANNEL = "window-settings-v1"


def origin_key(uri):
    return unquote(str(uri).split("#")[0]).casefold()


def parse_request(raw, source, allowed):
    if origin_key(source) != origin_key(allowed) or len(raw) > 1_000_000:
        return None
    try:
        message = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(message, dict) or message.get("channel") != CHANNEL:
        return None
    identity, method, args = message.get("id"), message.get("method"), message.get("args")
    if not isinstance(identity, str) or not 1 <= len(identity) <= 64:
        return None
    if not isinstance(method, str) or method not in METHODS or not isinstance(args, list) or len(args) != METHODS[method]:
        return None
    return identity, method, args


def evaluate(window, script):
    """由宿主直接执行自有测试/状态表达式，不经过页面 eval。"""
    from System import Func, Object
    task = window.native.Invoke(Func[Object](lambda: window.native.browser.webview.CoreWebView2.ExecuteScriptAsync(script)))
    return json.loads(str(task.GetAwaiter().GetResult()))


class WebViewBridge:
    def __init__(self, window, api, entry, logger):
        self.window, self.api, self.entry, self.logger = window, api, entry, logger
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="window-api")
        self.slots = threading.BoundedSemaphore(32)
        self.closed = False
        self.core = None

    def attach(self):
        from System import Action
        def setup():
            browser = self.window.native.browser
            view = browser.webview
            self.core = view.CoreWebView2
            # 不注册 pywebview 动态API，不再接收默认动态桥消息。
            view.WebMessageReceived -= browser.on_script_notify
            view.WebMessageReceived += self._message
            self.core.NavigationStarting += self._navigation
            self.core.NewWindowRequested += self._new_window
            self.core.Settings.AreDevToolsEnabled = False
            self.core.Settings.AreDefaultContextMenusEnabled = False
            self.core.Settings.AreBrowserAcceleratorKeysEnabled = False
        self.window.native.Invoke(Action(setup))
        self.send({"ready": True})

    def _navigation(self, sender, event):
        if origin_key(event.Uri) != origin_key(self.entry):
            event.Cancel = True

    def _new_window(self, sender, event):
        event.Handled = True

    def send(self, message):
        if self.closed or self.core is None:
            return
        from System import Action
        raw = json.dumps({"channel": CHANNEL, **message}, ensure_ascii=True, allow_nan=False)
        try:
            self.window.native.BeginInvoke(Action(lambda: self.core.PostWebMessageAsJson(raw) if not self.closed else None))
        except Exception:
            if not self.closed:
                self.logger.exception("界面消息发送失败")

    def _message(self, sender, event):
        if self.closed:
            return
        try:
            request = parse_request(str(event.WebMessageAsJson), str(event.Source), self.entry)
            if request is None:
                self.logger.warning("已拒绝无效的界面请求")
                return
            identity, method, args = request
            if not self.slots.acquire(blocking=False):
                self.send({"id": identity, "result": {"ok": False, "error": "操作较多，请稍后重试。"}})
                return
            self.pool.submit(self._dispatch, identity, method, args)
        except Exception:
            self.logger.exception("界面请求格式无效")

    def _dispatch(self, identity, method, args):
        try:
            result = getattr(self.api, method)(*args)
            self.send({"id": identity, "result": result})
        except Exception:
            self.logger.exception("界面调用失败")
            self.send({"id": identity, "result": {"ok": False, "error": "操作失败，详情已记录。"}})
        finally:
            self.slots.release()

    def close(self):
        self.closed = True
        self.pool.shutdown(wait=False, cancel_futures=True)
