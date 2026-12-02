"""隔离配置下以真实 WebView2 验证共用布局界面、持久化和失败保留。"""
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
    if mode == "rename":
        rule = {"id": "layout-fixture", "matcher": {"exe": "fixture.exe", "class_name": "Fixture", "title": "验收窗口"},
                "value": {"x": 80, "y": 80, "width": 800, "height": 600}}
        service.store.update({"batchLayouts": [{"name": "验收布局", "windows": [rule], "windowOrder": []}]})
    api = app.Api(service, service.logger)
    entry = (ROOT / "web/index.html").as_uri()
    webview.settings["ALLOW_FILE_URLS"] = True
    window = webview.create_window("窗位布局隔离验收", entry, width=1240, height=760,
                                   frameless=True, easy_drag=False)
    api._window = window
    bridge = WebViewBridge(window, api, entry, service.logger)
    api._bridge = bridge
    failures = []
    completed = threading.Event()

    def js(expression):
        return evaluate(window, expression)

    def wait(expression):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if js(expression):
                return
            time.sleep(.08)
        raise AssertionError(expression)

    def click(selector):
        assert js("(()=>{const n=document.querySelector(" + json.dumps(selector) +
                  ");if(!n||n.disabled)return false;n.click();return true})()"), selector

    def key(value):
        js("document.querySelector('#dev-rename-name').dispatchEvent(new KeyboardEvent('keydown',{key:" + json.dumps(value) + ",bubbles:true}));true")

    def loaded():
        try:
            from window_manager.native import mark_host_window
            hwnd = int(window.native.Handle.ToInt64())
            probe = "from window_manager.native import NativeWindows; n=NativeWindows(); print(int(n._supported(" + str(hwnd) + "))); n.close()"
            assert subprocess.check_output([sys.executable, "-X", "utf8", "-c", probe], cwd=ROOT, timeout=12).strip() == b"1"
            mark_host_window(hwnd)
            assert subprocess.check_output([sys.executable, "-X", "utf8", "-c", probe], cwd=ROOT, timeout=12).strip() == b"0"
            bridge.attach()
            wait("document.body.dataset.ready==='true'")
            assert js("!document.querySelector('#window-titlebar nav')&&!document.querySelector('#dev-screen-simulation')")
            assert js("['startup-enabled','startup-layout','auto-layout'].every(id=>document.querySelector('#window-titlebar').contains(document.getElementById(id)))")
            click("#all-batch-tab")
            assert js("document.querySelector('#dev-delete-layout').disabled")
            click(".saved-layout-name")
            if mode == "rename":
                click("#dev-rename-layout")
                js("document.querySelector('#dev-rename-name').value='中文桌面布局';true")
                key("Enter")
                wait("!batchSaving&&state.batchLayouts[0].name==='中文桌面布局'")
                assert service.store.state["batchLayouts"][0]["name"] == "中文桌面布局"
            else:
                js("window.nativeTestEvents=[];window.addEventListener('error',e=>nativeTestEvents.push(e.message));document.querySelector('#dev-delete-dialog').addEventListener('close',()=>nativeTestEvents.push({busy,batchSaving,ready}));true")
                assert js("document.querySelector('.saved-layout-name').textContent==='中文桌面布局'")
                service.store.error = "验收保存失败，旧布局保留。"
                click("#dev-rename-layout")
                js("document.querySelector('#dev-rename-name').value='失败名称';true")
                key("Enter")
                wait("!batchSaving&&document.querySelector('#dev-rename-error').textContent.length>0")
                assert service.store.state["batchLayouts"][0]["name"] == "中文桌面布局"
                key("Escape")
                service.store.error = ""
                click("#dev-delete-layout")
                click('#dev-delete-dialog button[value="delete"]')
                wait("!batchSaving&&state.batchLayouts.length===0")
                assert service.store.state["batchLayouts"] == []
            completed.set()
        except Exception as error:
            failures.append(str(error) + " " + str(js("JSON.stringify({busy,batchSaving,events:window.nativeTestEvents,layouts:state.batchLayouts.map(l=>l.name),error:document.querySelector('#all-saved-error').textContent,dialog:document.querySelector('#dev-delete-dialog').open,value:document.querySelector('#dev-delete-dialog').returnValue,editor:!!document.querySelector('#dev-rename-name')})")))
        finally:
            from window_manager.native import mark_host_window
            mark_host_window(int(window.native.Handle.ToInt64()), False)
            window.destroy()

    window.events.loaded += loaded
    window.events.closed += bridge.close
    window.events.closed += service.close
    timer = threading.Timer(40, window.destroy)
    timer.daemon = True
    timer.start()
    webview.start(gui="edgechromium", private_mode=True, storage_path=str(Path(directory) / ("WebView2-" + mode)))
    timer.cancel()
    assert not failures, failures
    assert completed.is_set(), "真实宿主验收未完成"
    print(mode + "：共用布局界面与配置检查通过。")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        phase(sys.argv[1], sys.argv[2])
    else:
        with tempfile.TemporaryDirectory(prefix="window-layout-") as directory:
            for mode in ("rename", "restore-delete"):
                subprocess.run([sys.executable, "-X", "utf8", __file__, mode, directory], check=True, timeout=55)
        print("真实 WebView2：重命名持久化、跨进程恢复、保存失败保留和删除通过；未操作用户窗口或配置。")
