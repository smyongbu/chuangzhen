"""真实WebView2通过正式桥接轮询开关窗口；窗口数据隔离，不操作用户窗口。"""
from pathlib import Path
import sys
import tempfile
import threading
import time
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_backend import FakeNative, window as fixture_window


def main():
    import app
    app.enable_dpi()
    app.dependency_check()
    import webview
    from host_bridge import WebViewBridge, evaluate
    from window_manager.service import Service
    with tempfile.TemporaryDirectory(prefix="window-live-refresh-") as directory:
        native = FakeNative()
        service = Service(directory, native=native)
        api = app.Api(service, service.logger)
        entry = (ROOT / "web/index.html").as_uri()
        webview.settings["ALLOW_FILE_URLS"] = True
        host = webview.create_window("窗位自动刷新隔离验收", entry, width=1100, height=730,
                                     frameless=True, easy_drag=False)
        api._window = host
        bridge = WebViewBridge(host, api, entry, service.logger)
        api._bridge = bridge
        errors = []
        complete = threading.Event()
        def wait(expression):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if evaluate(host, expression):
                    return
                time.sleep(.08)
            raise AssertionError(expression)
        def loaded():
            try:
                bridge.attach()
                wait("document.body.dataset.ready==='true'")
                item = fixture_window("opened:fixture", "新打开窗口")
                with service._lock:
                    native.items = {item["id"]: item}
                start = time.monotonic()
                wait("windows.length===1&&windows[0].id==='opened:fixture'")
                elapsed = round(time.monotonic() - start, 2)
                with service._lock:
                    native.items.clear()
                wait("windows.length===0")
                assert native.calls == []
                complete.set()
                print("真实WebView2正式轮询通过：新窗口传播" + str(elapsed) + "秒，关闭后清空，未调整真实窗口。", flush=True)
            except Exception as exc:
                errors.append(str(exc))
            finally:
                host.destroy()
        host.events.loaded += lambda: threading.Thread(target=loaded, daemon=True).start()
        host.events.closed += bridge.close
        host.events.closed += service.close
        timer = threading.Timer(40, host.destroy)
        timer.daemon = True
        timer.start()
        webview.start(gui="edgechromium", private_mode=True, storage_path=str(Path(directory) / "WebView2"))
        timer.cancel()
        assert not errors, errors
        assert complete.is_set(), "自动刷新专项未完成"


if __name__ == "__main__":
    main()
