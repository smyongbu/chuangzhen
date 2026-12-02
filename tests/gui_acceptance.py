"""正式 WebView2 界面验收，只创建和操作专用测试窗口，配置完全隔离。

通过真实 HTML 控件 -> 固定消息桥 -> Service -> Win32 验证功能。
两个独立宿主进程验证中文配置在软件关闭、重开后仍然有效。
"""
from __future__ import annotations
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from native_acceptance import Fixture, assert_rect, require


def bridge_contract_checks():
    from host_bridge import CHANNEL, parse_request
    entry = (ROOT / "web" / "index.html").as_uri()
    valid = {"channel": CHANNEL, "id": "contract", "method": "bootstrap", "args": []}
    require(parse_request(json.dumps(valid), entry + "#single", entry) ==
            ("contract", "bootstrap", []), "白名单请求没有通过")
    unknown = {**valid, "method": "__getattribute__"}
    require(parse_request(json.dumps(unknown), entry, entry) is None, "未知方法没有被拒绝")
    require(parse_request(json.dumps(valid), "https://example.invalid/", entry) is None,
            "外部来源没有被拒绝")
    require(parse_request(json.dumps(valid), (ROOT / "web" / "other.html").as_uri(), entry) is None,
            "其他本地页面没有被拒绝")
    require(parse_request(json.dumps({**valid, "args": [1]}), entry, entry) is None,
            "错误参数数量没有被拒绝")
    return ["固定桥接白名单、外部来源与参数数量拒绝"]


def wait_until(predicate, label, timeout=10):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if predicate():
            return
        time.sleep(0.08)
    raise AssertionError("等待超时：" + label)


def run_phase(phase, data_dir, token):
    import app
    app.enable_dpi()
    app.dependency_check()
    import webview
    from host_bridge import WebViewBridge, evaluate
    from window_manager.native import NativeWindows
    from window_manager.service import Service
    from window_manager.storage import StateStore, SCHEMA_VERSION

    fixtures = []
    service = None
    bridge = None
    report = {"phase": phase, "passed": [], "failed": []}
    result = {"done": False}
    finished = threading.Event()
    timer = None

    class FixtureOnlyWindows(NativeWindows):
        """不枚举其它应用；仅将本次创建的 HWND/PID 交给正式服务。"""
        def __init__(self):
            super().__init__()
            # Windows venv 的 python.exe 可能是启动器，真正窗口属于其子进程。
            # HWND 来自 Fixture 的专用通信通道，再固定它的真实 PID。
            self.fixture_pids = {fixture.hwnd: self._process(fixture.hwnd)[0]
                                 for fixture in fixtures}

        def enumerate(self):
            rows = []
            with self._physical():
                for fixture in fixtures:
                    if fixture.process.poll() is not None or not self._supported(fixture.hwnd):
                        continue
                    pid, _, _ = self._process(fixture.hwnd)
                    require(pid == self.fixture_pids[fixture.hwnd], "测试窗口 PID 已变化，拒绝操作")
                    require(self._title(fixture.hwnd) == fixture.title,
                            "测试窗口标题已变化，拒绝操作")
                    record, _, _ = self._record(fixture.hwnd)
                    rows.append(self._window(record["id"]))
            return rows

    def passed(label):
        report["passed"].append(label)

    try:
        fixtures.extend([Fixture("界面验收甲_" + token), Fixture("界面验收乙_" + token)])
        if phase == "legacy":
            from copy import deepcopy
            from window_manager.storage import DEFAULT_STATE
            legacy = deepcopy(DEFAULT_STATE)
            legacy["presets"] = [{"id": "legacy-one", "name": "旧版待归属布局", "unit": "px",
                                  "x": 120, "y": 90, "width": 640, "height": 420}]
            Path(data_dir).mkdir(parents=True, exist_ok=True)
            # 独立测试目录且只创建新文件，不覆盖已有配置。
            with (Path(data_dir) / "settings.json").open("x", encoding="utf-8") as stream:
                json.dump({"version": 1, "state": legacy}, stream, ensure_ascii=False)
        service = Service(data_dir=Path(data_dir), native=FixtureOnlyWindows())
        api = app.Api(service, service.logger)
        webview.settings["ALLOW_FILE_URLS"] = True
        webview.settings["ALLOW_DOWNLOADS"] = False
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
        entry = (ROOT / "web" / "index.html").as_uri()
        window = webview.create_window(
            "窗口设置界面验收", entry, js_api=None,
            width=1080, height=760, min_size=(800, 560),
            frameless=True, easy_drag=False, hidden=True, text_select=True,
        )
        api._window = window
        window.events.maximized += api._on_maximized
        window.events.restored += api._on_restored
        window.events.closed += service.close
        bridge = WebViewBridge(window, api, entry, service.logger)
        api._bridge = bridge
        window.events.closed += bridge.close

        def js(expression):
            return evaluate(window, expression)

        def input_value(selector, value):
            js("(()=>{const n=document.querySelector(" + json.dumps(selector) +
               ");n.value=" + json.dumps(str(value)) +
               ";n.dispatchEvent(new Event('input',{bubbles:true}));return true})()")

        def click(selector):
            require(js("(()=>{const n=document.querySelector(" + json.dumps(selector) +
                       ");if(!n||n.disabled)return false;n.click();return true})()"),
                    "控件不可用：" + selector)

        def idle():
            wait_until(lambda: js("document.querySelector('#refresh').disabled===false"),
                       "界面操作完成")

        def fields(value):
            for key, number in value.items():
                input_value("#" + key, number)

        def choose(index):
            js("location.hash='#single'")
            wait_until(lambda: js("!document.querySelector('#single-page').hidden"), "单窗口页面")
            click("#window-list .window-option:nth-child(" + str(index + 1) + ") input")
            idle()

        def at_rect(fixture, desired):
            actual = fixture.rect()
            return all(abs(actual[key] - desired[key]) <= 1 for key in desired)

        def apply(index, desired):
            choose(index)
            fields(desired)
            click("#apply-current")
            wait_until(lambda: at_rect(fixtures[index], desired), "实际窗口应用")
            idle()
            for key, value in desired.items():
                require(abs(float(js("document.querySelector('#" + key + "').value")) - value) <= 1,
                        "界面回读与实际窗口不一致")

        def save_preset(name):
            click("#apply")
            wait_until(lambda: js("document.querySelector('#save-dialog').open"), "保存对话框")
            input_value("#save-name", name)
            js("document.querySelector('#save-form').requestSubmit();true")
            wait_until(lambda: js("!document.querySelector('#save-dialog').open"), "常用布局落盘")
            require(name in [item["name"] for item in StateStore(data_dir).state["presets"]],
                    "常用布局未写入隔离配置")

        def batch_page():
            click("#batch-page-link")
            wait_until(lambda: js("!document.querySelector('#batch-page').hidden"), "批量页面")

        def pill(row, name):
            script = "(()=>{const group=document.querySelectorAll('#batch-window-rows tr')[" + str(row) + \
                     "];const n=[...group.querySelectorAll('option')].find(n=>n.textContent===" + \
                     json.dumps(name) + ");if(!n||n.disabled)return false;const s=group.querySelector('select');s.value=n.value;s.dispatchEvent(new Event('change',{bubbles:true}));return true})()"
            require(js(script), "没有找到可用的布局胶囊")
            wait_until(lambda: js("!batchSaving"),
                       "窗口规则保存")

        def load_saved():
            js("(()=>{const n=document.querySelector('#layout-select');" +
               "const option=[...n.options].find(o=>o.textContent==='界面验收整套布局');" +
               "if(!option)throw Error('布局没有恢复');n.value=option.value;" +
               "n.dispatchEvent(new Event('change',{bubbles:true}));return true})()")
            wait_until(lambda: js("!batchSaving"),
                       "整套布局载入")

        def run_batch(targets):
            click("#run-layout")
            wait_until(lambda: all(at_rect(fixture, target)
                       for fixture, target in zip(fixtures, targets)), "两个真实窗口批量安排")
            idle()
            wait_until(lambda: js("!batchSaving"), "批量操作结束")
            require("已应用 2 个窗口" in js("document.querySelector('#batch-feedback').textContent"),
                    "真实批量数量反馈不正确")

        def loaded():
            if result.get("started"):
                return
            result["started"] = True
            try:
                bridge.attach()
                wait_until(lambda: js("document.body.dataset.ready==='true'"), "正式桥接初始化", 25)
                rows = js("[...document.querySelectorAll('#window-list .window-info strong')].map(n=>n.textContent)")
                require(rows == [fixture.title for fixture in fixtures],
                        "界面包含本次专用窗口以外的目标")
                require(not js("!!document.querySelector('.preview-bar')"),
                        "正式界面不应包含独立预览外壳")
                passed("真实 WebView2、固定消息桥与仅专用窗口列表")

                if phase == "legacy":
                    names = "[...document.querySelectorAll('#preset-buttons button')].map(n=>n.textContent)"
                    require(js(names) == [], "旧全局布局不应直接出现在当前窗口")
                    choose(1)
                    require(js(names) == [], "旧全局布局泄露到另一窗口")
                    unchanged = json.loads((Path(data_dir) / "settings.json").read_text(encoding="utf-8"))
                    require(unchanged["version"] == 1, "读取旧版配置不应擅自写盘")
                    passed("旧版全局布局读取保留且不串入任何窗口")
                    click("#manage-presets")
                    wait_until(lambda: js("document.querySelector('#preset-dialog').open"), "编辑布局对话框")
                    require(js("!document.querySelector('#legacy-presets').hidden"), "旧布局归属入口未显示")
                    click('#legacy-preset-list .legacy-preset-row[data-preset-id="legacy-one"] .claim-preset')
                    wait_until(lambda: StateStore(data_dir).state["presets"][0]["owner"] is not None,
                               "明确选择旧布局归属")
                    wait_until(lambda: js("document.querySelector('#legacy-preset-list .claim-preset')===null"),
                               "归属操作完成")
                    click("#close-preset-dialog")
                    wait_until(lambda: js("!document.querySelector('#preset-dialog').open"), "关闭编辑")
                    require(js(names) == ["旧版待归属布局"], "归入后没有在对应窗口显示")
                    choose(0)
                    require(js(names) == [], "归入后的旧布局仍在其他窗口显示")
                    passed("真实编辑控件将旧布局归入指定窗口并隔离")
                    upgraded = json.loads((Path(data_dir) / "settings.json").read_text(encoding="utf-8"))
                    require(upgraded["version"] == SCHEMA_VERSION, "成功保存后没有升级配置版本")
                    preset = upgraded["state"]["presets"][0]
                    require(preset["owner"]["title"] == fixtures[1].title
                            and preset["name"] == "旧版待归属布局"
                            and preset["width"] == 640 and preset["height"] == 420,
                            "升级后归属、名称或几何丢失")
                    passed("旧版配置经正式控件升级且原布局参数完整保留")
                    result["done"] = True
                    return

                if phase == "boundary":
                    from window_manager.boundary import contain
                    from unittest.mock import patch
                    choose(0)
                    if not js("document.querySelector('#unit-px').checked"):
                        click("#unit-px"); idle()
                    screen = next(s for s in service.native.screens() if s["primary"])
                    original = fixtures[0].rect()
                    click("#prevent-overflow"); idle()
                    require(js("document.querySelector('#prevent-overflow').checked"), "正式勾选未生效")
                    require(fixtures[0].rect() == original, "勾选不应立即移动实际窗口")
                    identity = service.native.enumerate()[0]["id"]
                    require(service.read_window(identity)["data"]["boundaryScreenId"] == screen["id"], "桥接没有更新真实服务")
                    choose(1)
                    require(not js("document.querySelector('#prevent-overflow').checked"), "限制串入其它窗口")
                    choose(0)
                    passed("禁止出界真实控件、桥接、按窗口隔离，勾选仅调整草稿")
                    cases = [
                        {"x":screen["x"]-500, "y":screen["y"]-400, "width":540, "height":360},
                        {"x":screen["x"]+screen["width"]+500, "y":screen["y"]+screen["height"]+400, "width":540, "height":360},
                        {"x":screen["x"], "y":screen["y"], "width":screen["width"]+500, "height":screen["height"]+500},
                    ]
                    for desired in cases:
                        fields(desired)
                        click("#apply-current"); idle()
                        actual = fixtures[0].rect()
                        require(contain(actual, screen) == actual, "实际窗口仍然越界")
                        for key in actual:
                            require(float(js("document.querySelector('#"+key+"').value")) == actual[key], "实际边界值未回读")
                    passed("真实应用四边越界与超大尺寸完整收回显示器并回读")
                    # 原生应用自身最小尺寸扩大后，需再次调整位置仍保证不越界。
                    response = service.apply_window(identity, {"x":screen["x"]+screen["width"]-1,
                        "y":screen["y"]+screen["height"]-1,"width":1,"height":1})
                    require(response["ok"], "最小尺寸修正失败："+str(response))
                    require(contain(fixtures[0].rect(), screen)==fixtures[0].rect(), "最小尺寸扩大后越界")
                    passed("真实窗口最小尺寸扩大后重新校正右边和下边")
                    click("#prevent-overflow"); idle()
                    outside = {"x":screen["x"]-100,"y":screen["y"]+60,"width":540,"height":360}
                    apply(0,outside)
                    click("#prevent-overflow"); idle()
                    click("#apply-current"); idle()
                    click("#undo"); idle()
                    require(contain(fixtures[0].rect(),screen)==fixtures[0].rect(), "恢复绕过严格边界")
                    passed("取消允许部分越界；重新启用后恢复也遵守边界")
                    item=service.native.read(identity)
                    rule={"id":identity,"matcher":item["matcher"],"value":cases[1]}
                    batch=service.arrange([rule])
                    require(batch["ok"] and batch["data"]["success"]==1, "真实批量应用失败")
                    require(contain(fixtures[0].rect(),screen)==fixtures[0].rect(), "批量绕过边界")
                    passed("批量服务路径对真实窗口继续执行禁止出界")
                    fixtures[0].send("minimize")
                    wait_until(lambda: service.native.read(identity)["minimized"], "专用窗口最小化")
                    response=service.apply_window(identity,cases[0])
                    require(response["ok"] and response["data"]["minimized"], "边界应用不应展开最小化窗口")
                    require(contain(response["data"]["value"],screen)==response["data"]["value"], "最小化还原位置仍越界")
                    fixtures[0].send("restore")
                    wait_until(lambda: not service.native.read(identity)["minimized"], "专用窗口还原")
                    require(contain(fixtures[0].rect(),screen)==fixtures[0].rect(), "最小化后还原越界")
                    passed("最小化窗口保持最小化并保存屏内还原位置，实际还原验证通过")
                    before=fixtures[0].rect()
                    with patch.object(service.native, "screens", return_value=[]):
                        response=service.apply_window(identity,cases[0])
                    require(not response["ok"] and fixtures[0].rect()==before, "显示器失效应拒绝且不移动")
                    with patch.object(service.native, "_limits",
                                      side_effect=lambda hwnd,value:{**value,"width":screen["width"]+1}):
                        response=service.apply_window(identity,cases[0])
                    require(not response["ok"] and fixtures[0].rect()==before, "无法容纳的最小尺寸应拒绝且不移动")
                    passed("显示器失效及无法容纳尺寸拒绝，真实窗口保持不变")
                    click("#refresh"); idle()
                    require(js("document.querySelector('#prevent-overflow').checked"), "刷新丢失当前窗口限制")
                    from window_manager.boundary import avoid_taskbar
                    click("#avoid-taskbar"); idle()
                    require(service.read_window(identity)["data"]["avoidTaskbarScreenId"]==screen["id"], "任务栏桥接未更新真实服务")
                    click("#show-taskbar"); idle()
                    work=screen["work"]
                    desired={"x":screen["x"],"y":screen["y"],"width":screen["width"],"height":screen["height"]}
                    fields(desired); click("#apply-current"); idle()
                    actual=fixtures[0].rect()
                    require(avoid_taskbar(actual,screen)==actual and contain(actual,screen)==actual, "实际窗口覆盖任务栏")
                    require(actual["width"]<=work["width"] and actual["height"]<=work["height"], "窗口超出真实工作区")
                    passed("真实任务栏选项经正式桥接应用，实际窗口避开系统工作区预留区域")
                    choose(1);require(not js("document.querySelector('#avoid-taskbar').checked"), "任务栏选项串入其他窗口");choose(0)
                    click("#show-taskbar");idle()
                    response=service.arrange([{"id":identity,"matcher":item["matcher"],"value":desired}])
                    require(response["ok"] and response["data"]["success"]==1, "任务栏批量应用失败")
                    require(avoid_taskbar(fixtures[0].rect(),screen)==fixtures[0].rect(), "关闭示意绕过任务栏限制")
                    require(service.undo_window(identity)["ok"], "任务栏限制恢复失败")
                    require(avoid_taskbar(fixtures[0].rect(),screen)==fixtures[0].rect(), "恢复覆盖任务栏")
                    passed("任务栏选项按窗口隔离，隐藏示意后批量与恢复仍遵守限制")
                    fixtures[0].send("minimize")
                    wait_until(lambda: service.native.read(identity)["minimized"], "任务栏测试窗口最小化")
                    response=service.apply_window(identity,desired)
                    require(response["ok"] and response["data"]["minimized"], "任务栏应用改变最小化状态")
                    require(avoid_taskbar(response["data"]["value"],screen)==response["data"]["value"], "任务栏最小化还原位置越界")
                    fixtures[0].send("restore")
                    wait_until(lambda: not service.native.read(identity)["minimized"], "任务栏测试窗口还原")
                    require(avoid_taskbar(fixtures[0].rect(),screen)==fixtures[0].rect(), "实际还原后覆盖任务栏")
                    passed("任务栏限制保持最小化状态并验证实际还原位置")
                    before=fixtures[0].rect()
                    with patch.object(service.native, "_limits", side_effect=lambda hwnd,value:{**value,"height":screen["height"]+1}):
                        response=service.apply_window(identity,desired)
                    require(not response["ok"] and fixtures[0].rect()==before, "任务栏无法容纳最小尺寸应拒绝且不移动")
                    passed("任务栏限制无法容纳目标最小尺寸时拒绝且不移动")
                    result["done"]=True
                    return

                if phase == "host":
                    user = ctypes.WinDLL("user32", use_last_error=True)
                    for name in ("IsIconic", "IsZoomed", "IsWindow", "IsWindowVisible"):
                        getattr(user, name).argtypes = [wintypes.HWND]
                        getattr(user, name).restype = wintypes.BOOL
                    hwnd = int(window.native.Handle.ToInt64())
                    window.show()
                    wait_until(lambda: user.IsWindowVisible(hwnd), "自有宿主可见")
                    click("#window-minimize")
                    wait_until(lambda: user.IsIconic(hwnd), "宿主最小化")
                    passed("正式最小化按钮改变自有宿主状态")
                    # 从任务栏恢复属于操作系统能力；随后继续验证正式最大化按钮。
                    window.restore()
                    wait_until(lambda: not user.IsIconic(hwnd), "宿主恢复")
                    click("#window-maximize")
                    wait_until(lambda: user.IsZoomed(hwnd), "宿主最大化")
                    wait_until(lambda: js("document.querySelector('#window-maximize').getAttribute('aria-label')==='还原'"),
                               "标题栏更新还原图标")
                    click("#window-maximize")
                    wait_until(lambda: not user.IsZoomed(hwnd), "宿主取消最大化")
                    wait_until(lambda: js("document.querySelector('#window-maximize').getAttribute('aria-label')==='最大化'"),
                               "标题栏更新最大化图标")
                    passed("正式最大化与还原按钮及原生状态回传")
                    click("#window-close")
                    wait_until(lambda: js("document.querySelector('#close-window-dialog').open"), "关闭选项弹窗")
                    click('#close-window-dialog button[value="cancel"]')
                    wait_until(lambda: js("!document.querySelector('#close-window-dialog').open"), "取消关闭")
                    require(user.IsWindow(hwnd), "取消后应保留主窗口")
                    click("#window-close")
                    wait_until(lambda: js("document.querySelector('#close-window-dialog').open"), "重新打开关闭选项")
                    click('#close-window-dialog button[value="confirm"]')
                    wait_until(lambda: not user.IsWindow(hwnd), "宿主关闭")
                    result["closed_by_button"] = True
                    passed("正式关闭按钮销毁自有宿主")
                    result["done"] = True
                    return

                area = service.native.screens()[0]["work"]
                target_a = {"x": area["x"] + 75, "y": area["y"] + 70,
                            "width": min(620, area["width"] - 160),
                            "height": min(400, area["height"] - 160)}
                target_b = {"x": area["x"] + 185, "y": area["y"] + 150,
                            "width": min(560, area["width"] - 200),
                            "height": min(350, area["height"] - 200)}
                targets = [target_a, target_b]
                require(all(v["width"] >= 320 and v["height"] >= 220 for v in targets),
                        "当前工作区尺寸不足以运行专用窗口验收")

                if phase == "write":
                    initial = fixtures[0].rect()
                    apply(0, target_a)
                    passed("正式应用按钮改变真实窗口并回读")
                    input_value("#x", target_a["x"] + 200)
                    click("#read-current")
                    idle()
                    require(float(js("document.querySelector('#x').value")) == target_a["x"],
                            "读取当前值没有恢复真实数值")
                    assert_rect(fixtures[0].rect(), target_a)
                    passed("正式读取按钮丢弃草稿并获取真实位置")
                    click("#undo")
                    wait_until(lambda: at_rect(fixtures[0], initial), "真实窗口恢复")
                    idle()
                    passed("正式恢复按钮恢复应用前位置尺寸")

                    apply(0, target_a)
                    save_preset("界面验收布局甲")
                    apply(1, target_b)
                    save_preset("界面验收布局乙")
                    passed("中文常用布局通过正式保存控件持久化")
                    names = "[...document.querySelectorAll('#preset-buttons button')].map(n=>n.textContent)"
                    require(js(names) == ["界面验收布局乙"], "乙窗口混入其他窗口的常用布局")
                    choose(0)
                    require(js(names) == ["界面验收布局甲"], "切回甲窗口没有恢复专属常用布局")
                    persisted_presets = StateStore(data_dir).state["presets"]
                    require(persisted_presets[0]["owner"]["title"] == fixtures[0].title
                            and persisted_presets[1]["owner"]["title"] == fixtures[1].title,
                            "常用布局没有绑定保存时的真实窗口")
                    passed("同程序不同窗口的常用布局隔离并绑定持久化")

                    batch_page()
                    row_names = js("[...document.querySelectorAll('#batch-window-rows tr')].map(r=>[...r.querySelectorAll('option')].map(b=>b.textContent))")
                    require("界面验收布局甲" in row_names[0] and "界面验收布局乙" not in row_names[0]
                            and "界面验收布局乙" in row_names[1] and "界面验收布局甲" not in row_names[1],
                            "批量页面布局胶囊跨窗口串用")
                    passed("批量每行仅列出对应窗口的常用布局")
                    pill(0, "界面验收布局甲")
                    pill(1, "界面验收布局乙")
                    require(len(StateStore(data_dir).state["activeRules"]) == 2,
                            "两个窗口的胶囊布局没有保存")
                    js("location.hash='#all';navigate()")
                    click("#all-save")
                    input_value("#save-name", "界面验收整套布局")
                    click('#save-form button[type="submit"]')
                    batch_page()
                    wait_until(lambda: len(StateStore(data_dir).state["batchLayouts"]) == 1,
                               "整套布局落盘")
                    wait_until(lambda: js("!batchSaving"), "整套布局保存完成")
                    passed("正式胶囊选择及整套布局保存")

                    for index, target in enumerate(targets):
                        apply(index, {**target, "x": target["x"] + 35, "y": target["y"] + 25})
                    batch_page()
                    load_saved()
                    run_batch(targets)
                    passed("一键安排同时移动两个专用真实窗口")

                    click("#auto-layout")
                    wait_until(lambda: StateStore(data_dir).state["autoEnabled"], "开启自动安排")
                    wait_until(lambda: js("document.querySelector('#auto-layout').checked&&!document.querySelector('#auto-layout').disabled"), "自动安排开启完成")
                    require(service.status()["data"]["autoStatus"]["running"],
                            "自动安排监视服务没有运行")
                    click("#auto-layout")
                    wait_until(lambda: not StateStore(data_dir).state["autoEnabled"], "关闭自动安排")
                    wait_until(lambda: js("!document.querySelector('#auto-layout').checked&&!document.querySelector('#auto-layout').disabled"), "自动安排关闭完成")
                    passed("正式自动安排开关保存并启停真实监视状态")
                    click("#all-page-link")
                    wait_until(lambda: js("document.querySelectorAll('.all-window').length===2"), "所有窗口示意")
                    before_preview = [fixture.rect() for fixture in fixtures]
                    click("#all-batch-tab")
                    click("#all-saved-layouts .saved-layout-name")
                    wait_until(lambda: js("!batchSaving"), "侧栏布局载入")
                    require([fixture.rect() for fixture in fixtures] == before_preview, "侧栏预览不应修改真实窗口")
                    require(js("document.querySelectorAll('#all-batch-panel .saved-layout-name').length") == 1, "侧栏布局未显示")
                    passed("所有窗口侧栏切换与布局预览不修改真实窗口")
                    # 直接编辑总览草稿，实际操作仍经过正式应用按钮与消息桥。
                    js("selectedId=windows[0].id;windows[0].draft=draftOf({...windows[0].value,x:windows[0].value.x+40});renderTarget();true")
                    desired = {**fixtures[0].rect(), "x": fixtures[0].rect()["x"]+40}
                    click("#all-apply")
                    wait_until(lambda: at_rect(fixtures[0], desired), "总览真实应用")
                    idle()
                    passed("所有窗口应用按钮调整真实窗口并回读")
                    apply(0, target_a)

                else:
                    persisted = StateStore(data_dir).state
                    require([item["name"] for item in persisted["presets"]] ==
                            ["界面验收布局甲", "界面验收布局乙"], "重开后常用布局丢失")
                    names = "[...document.querySelectorAll('#preset-buttons button')].map(n=>n.textContent)"
                    require(js(names) == ["界面验收布局甲"], "重开后甲窗口布局没有按归属恢复")
                    choose(1)
                    require(js(names) == ["界面验收布局乙"], "重开后乙窗口布局没有按归属恢复")
                    passed("窗口句柄变化后按程序与窗口标题恢复专属布局")
                    require(len(persisted["batchLayouts"]) == 1, "整套布局重开后丢失")
                    batch_page()
                    load_saved()
                    run_batch(targets)
                    passed("独立宿主进程重开后恢复常用布局和整套布局")
                    passed("重开后的新窗口身份按精确规则重新匹配并安排")
                    choose(0)
                    require(js("document.querySelector('#undo').disabled===false"),
                            "新窗口安排成功后界面没有显示可恢复状态")
                    require(float(js("document.querySelector('#x').value")) == target_a["x"],
                            "旧规则匹配新窗口后没有回读实际数值")
                    passed("新窗口实际几何与恢复状态同步回正式界面")
                result["done"] = True
            except Exception as error:
                report["failed"].append(str(error))
                report["traceback"] = traceback.format_exc()
            finally:
                finished.set()
                if not result.get("closed_by_button"):
                    window.destroy()

        window.events.loaded += loaded
        start = service.start()
        require(start.get("ok"), "无法启动真实窗口监视服务")
        timer = threading.Timer(65, window.destroy)
        timer.daemon = True
        timer.start()
        webview.start(gui="edgechromium", debug=False, private_mode=True,
                      storage_path=str(Path(data_dir) / ("WebView2-" + phase)))
        if result.get("started"):
            finished.wait(5)
        if not result["done"] and not report["failed"]:
            report["failed"].append("正式界面验收未完成或等待超时")
    except Exception as error:
        report["failed"].append(str(error))
        report["traceback"] = traceback.format_exc()
    finally:
        if timer:
            timer.cancel()
        if bridge:
            bridge.close()
        if service:
            service.close()
        for fixture in reversed(fixtures):
            fixture.close()
    print("GUI_REPORT:" + json.dumps(report, ensure_ascii=False), flush=True)
    return 1 if report["failed"] else 0


def main():
    parser = argparse.ArgumentParser(description="真实 Windows 正式界面验收")
    parser.add_argument("--phase", choices=("write", "reopen", "host", "legacy", "boundary"))
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--token")
    args = parser.parse_args()
    if args.phase:
        require(args.data_dir is not None and args.token, "缺少隔离测试参数")
        return run_phase(args.phase, args.data_dir, args.token)
    if sys.platform != "win32":
        print("此验收只适用于 Windows。")
        return 2
    report = {"passed": bridge_contract_checks(), "failed": []}
    token = uuid.uuid4().hex[:8]
    isolated = tempfile.TemporaryDirectory(prefix="window-settings-gui-")
    try:
        for phase in ("write", "reopen", "host", "legacy", "boundary"):
            completed = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                 "--phase", phase, "--data-dir", str(Path(isolated.name) / "legacy") if phase == "legacy" else isolated.name, "--token", token],
                capture_output=True, text=True, encoding="utf-8", timeout=100,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            line = next((line for line in reversed(completed.stdout.splitlines())
                         if line.startswith("GUI_REPORT:")), None)
            if line:
                phase_report = json.loads(line[len("GUI_REPORT:"):])
                report["passed"].extend(phase_report["passed"])
                report["failed"].extend(phase_report["failed"])
                if phase_report.get("traceback"):
                    report["diagnostic"] = phase_report["traceback"]
            else:
                report["failed"].append(phase + " 阶段未返回验收结果")
                report["diagnostic"] = completed.stderr[-4000:]
            if completed.returncode:
                break
    finally:
        try:
            isolated.cleanup()
        except OSError:
            pass  # WebView2 退出后可能短暂占用隔离缓存，不影响测试结论。
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
