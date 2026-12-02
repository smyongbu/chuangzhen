"""用隔离配置和真实 WebView2 验证主题保存及跨进程恢复，不操作用户窗口。"""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def phase(mode, directory):
    import app
    app.enable_dpi()
    app.dependency_check()
    import webview
    from host_bridge import WebViewBridge, evaluate
    from window_manager.native import NativeWindows
    from window_manager.service import Service

    class ReadOnlyWindows(NativeWindows):
        def enumerate(self):
            return []

    service = Service(data_dir=Path(directory), native=ReadOnlyWindows())
    if mode == "save":
        service.store.update({"theme": "light"})
    api = app.Api(service, service.logger)
    entry = (ROOT / "web" / "index.html").as_uri()
    webview.settings["ALLOW_FILE_URLS"] = True
    window = webview.create_window("窗位主题隔离验收", entry, width=1080, height=760,
                                   frameless=True, easy_drag=False, hidden=True)
    api._window = window
    bridge = WebViewBridge(window, api, entry, service.logger)
    api._bridge = bridge
    failures = []
    completed = threading.Event()

    def wait(expression):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if evaluate(window, expression):
                return
            time.sleep(.08)
        raise AssertionError(expression)

    def loaded():
        try:
            bridge.attach()
            wait("document.body.dataset.ready==='true'&&!document.querySelector('#theme-toggle').disabled")
            expected = "light" if mode == "save" else "dark"
            wait("document.documentElement.dataset.theme===" + json.dumps(expected))
            if mode == "save":
                evaluate(window, "document.querySelector('#theme-toggle').click();true")
                wait("document.querySelector('#theme-toggle').getAttribute('aria-checked')==='true'&&!document.querySelector('#theme-toggle').disabled")
                assert service.store.state["theme"] == "dark"
            else:
                # 失败不能显示已保存，也不能破坏上次选择。
                service.store.error = "测试配置不可写，旧主题已保留。"
                evaluate(window, "document.querySelector('#theme-toggle').click();true")
                wait("!document.querySelector('#theme-feedback').hidden&&!document.querySelector('#theme-toggle').disabled")
                assert evaluate(window, "document.documentElement.dataset.theme") == "dark"
                assert service.store.state["theme"] == "dark"
            assert evaluate(window, "getComputedStyle(document.querySelector('.software-window')).backgroundColor") == "rgb(28, 29, 33)"
            assert evaluate(window, "(()=>{const ids=['startup-enabled','startup-layout','auto-layout','theme-toggle','window-minimize'];const r=ids.map(id=>document.getElementById(id).getBoundingClientRect());return r.every(a=>a.left>=0&&a.right<=innerWidth)&&r.every((a,i)=>r.every((b,j)=>i===j||a.right<=b.left+1||b.right<=a.left+1||a.bottom<=b.top+1||b.bottom<=a.top+1))})()")
            completed.set()
        except Exception as error:
            failures.append(str(error))
        finally:
            window.destroy()

    window.events.loaded += loaded
    window.events.closed += bridge.close
    window.events.closed += service.close
    timer = threading.Timer(25, window.destroy)
    timer.daemon = True
    timer.start()
    webview.start(gui="edgechromium", private_mode=True, storage_path=str(Path(directory) / ("WebView2-" + mode)))
    timer.cancel()
    if failures:
        raise AssertionError(failures)
    assert completed.is_set(), "真实宿主验收未完成，不能按通过处理。"
    normal = (Path(directory) / "logs" / "正常运行.log").read_text(encoding="utf-8")
    assert "保存应用配置" in normal
    if mode == "restore":
        errors = (Path(directory) / "logs" / "错误.log").read_text(encoding="utf-8")
        assert "测试配置不可写" in errors
    print(mode + "：真实桌面主题、隔离配置与标题栏检查通过。")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        phase(sys.argv[1], sys.argv[2])
    else:
        with tempfile.TemporaryDirectory(prefix="window-theme-") as directory:
            for mode in ("save", "restore"):
                subprocess.run([sys.executable, "-X", "utf8", __file__, mode, directory], check=True, timeout=40)
        print("真实 WebView2 跨进程恢复、保存失败回滚通过；用户窗口与配置未操作。")
