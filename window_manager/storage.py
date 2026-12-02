"""经过校验的应用配置；失败不改变已加载状态，也不覆盖损坏配置。"""
from copy import deepcopy
from pathlib import Path
import json
import math
import os
import tempfile
import uuid

DEFAULT_STATE = {"presets": [], "displayUnit": "px", "batchLayouts": [],
                 "activeRules": [], "autoEnabled": False, "closeOtherWindows": False, "activeOrder": [],
                 "startupLayoutEnabled": False, "theme": "system", "activeLayoutId": None}
SCHEMA_VERSION = 5
MAX_PRESETS_PER_OWNER = 40
MAX_PRESETS_TOTAL = 400
MAX_BYTES = 2 * 1024 * 1024
# 仅允许可重新打开的已知内置位置，不接受任意Shell命令或扩展。
EXPLORER_LOCATIONS = frozenset({
    "::{679f85cb-0220-4080-b29b-5540cc05aab6}",  # 快速访问／旧版主页
    "::{f874310e-b6b7-47dc-bc84-b9e6b38f5903}",  # Windows 11主文件夹
    "::{20d04fe0-3aea-1069-a2d8-08002b30309d}",  # 此电脑
    "::{f02c1a0d-be21-4350-88b0-7367fc96ef3c}",  # 网络
    "::{208d2c60-3aea-1069-a2d7-08002b30309d}",  # 网络邻居
})


class StorageError(ValueError):
    pass


def _obj(value, allowed, label):
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise StorageError(label + "格式无效。")
    return value


def _text(value, maximum, label, empty=False):
    if (not isinstance(value, str) or len(value) > maximum
            or (not empty and not value.strip()) or any(ord(c) < 32 for c in value)):
        raise StorageError(label + "无效或过长。")
    return value


def validate_geometry(value, nullable=False, unit="px"):
    _obj(value, ("x", "y", "width", "height"), "位置和尺寸")
    out = {}
    for key in ("x", "y", "width", "height"):
        num = value.get(key)
        if nullable and key in ("x", "y") and num is None:
            out[key] = None
            continue
        if isinstance(num, bool) or not isinstance(num, (int, float)) or not math.isfinite(num):
            raise StorageError("位置和尺寸必须是有限数值。")
        low, high = (-2147483648, 2147483647) if key in ("x", "y") else (0 if unit == "percent" else 1, 65535 if unit == "px" else 100000)
        if num < low or num > high or (key in ("width", "height") and num <= 0):
            raise StorageError("位置或尺寸超出允许范围。")
        out[key] = num
    return out


# 限定为已知浏览器的顶层窗口类型，避免给普通 Chromium 应用放宽匹配。
BROWSER_WINDOWS = {
    "msedge.exe": ("chrome_widgetwin_1", "Microsoft Edge"),
    "chrome.exe": ("chrome_widgetwin_1", "Google Chrome"),
    "brave.exe": ("chrome_widgetwin_1", "Brave"),
    "vivaldi.exe": ("chrome_widgetwin_1", "Vivaldi"),
    "opera.exe": ("chrome_widgetwin_1", "Opera"),
    "firefox.exe": ("mozillawindowclass", "Mozilla Firefox"),
    "floorp.exe": ("mozillawindowclass", "Floorp"),
}


def browser_window(matcher):
    executable = matcher["exe"].replace("/", chr(92)).rsplit(chr(92), 1)[-1].casefold()
    browser = BROWSER_WINDOWS.get(executable)
    return executable if browser and browser[0] == matcher["class_name"].casefold() else None


def validate_matcher(value):
    _obj(value, ("exe", "class_name", "title", "folder"), "窗口匹配条件")
    exe = _text(value.get("exe"), 32767, "程序路径")
    class_name = _text(value.get("class_name"), 256, "窗口类型")
    browser = browser_window({"exe": exe, "class_name": class_name})
    title = BROWSER_WINDOWS[browser][1] if browser else value.get("title")
    if isinstance(title, str) and len(title) > 2048:
        raise StorageError("窗口标题超过 2048 个字符，无法保存或应用批量规则；仍可在单窗口页手动调整。")
    return {**({"folder": validate_folder_location(value["folder"])} if "folder" in value else {}),
            "exe": exe, "class_name": class_name,
            "title": _text(title, 2048, "窗口标题")}


def matcher_key(matcher):
    """窗口归属和自动安排共用匹配条件。"""
    browser = browser_window(matcher)
    if browser:
        return ("browser", browser)
    return (matcher["exe"].replace("/", "\\").casefold(),
            matcher["class_name"].casefold(),
            ("folder", matcher["folder"].replace("/", "\\").casefold()) if matcher.get("folder") else matcher["title"])


def validate_path(value):
    from pathlib import PureWindowsPath
    value = _text(value, 32767, "目标路径")
    if not PureWindowsPath(value).is_absolute() or '"' in value:
        raise StorageError("请选择完整的程序或文件夹路径。")
    return value


def validate_target(value):
    _obj(value, ("kind", "path", "tabs", "activeTab"), "打开目标")
    if value.get("kind") not in ("app", "folder"):
        raise StorageError("打开目标类型无效。")
    path = (validate_folder_location if value["kind"] == "folder" else validate_path)(value.get("path"))
    if value["kind"] == "app" and not path.lower().endswith(".exe"):
        raise StorageError("打开应用需要可执行程序路径。")
    target = {"kind": value["kind"], "path": path}
    if "tabs" in value or "activeTab" in value:
        tabs, active = value.get("tabs"), value.get("activeTab")
        if value["kind"] != "folder" or not isinstance(tabs, list) or not 1 <= len(tabs) <= 40:
            raise StorageError("每个资源管理器窗口需要1—40个文件夹标签。")
        if type(active) is not int or not 0 <= active < len(tabs):
            raise StorageError("当前文件夹标签无效。")
        target.update(tabs=[validate_folder_location(tab) for tab in tabs], activeTab=active)
        if target["tabs"][active].replace("/", "\\").casefold() != path.replace("/", "\\").casefold():
            raise StorageError("文件夹路径与当前标签不一致。")
    return target


def validate_folder_location(value):
    value = _text(value, 32767, "文件夹位置")
    canonical = value.casefold().removeprefix("shell:")
    if canonical in EXPLORER_LOCATIONS:
        return canonical
    return validate_path(value)


def validate_order(value):
    if not isinstance(value, list) or len(value) > 100:
        raise StorageError("窗口顺序格式无效。")
    out, seen = [], set()
    for item in value:
        _obj(item, ("id", "matcher"), "窗口顺序")
        identity = _text(item.get("id"), 160, "窗口编号")
        if identity in seen:
            raise StorageError("窗口顺序不能重复。")
        seen.add(identity)
        out.append({"id": identity, "matcher": validate_matcher(item.get("matcher"))})
    return out


def validate_startup_layout(value):
    if value is None:
        return None
    _obj(value, ("name", "windows", "windowOrder"), "启动布局")
    rules = validate_rules(value.get("windows"))
    if not rules:
        raise StorageError("开机自动布局需要包含窗口的布局。")
    return {"name": _text(value.get("name"), 60, "布局名称"), "windows": rules,
            "windowOrder": validate_order(value.get("windowOrder", []))}


def validate_rules(value, *, allow_show_state=False):
    if not isinstance(value, list) or len(value) > 100:
        raise StorageError("每套布局最多安排 100 个窗口。")
    seen, out = set(), []
    for item in value:
        fields = ("id", "matcher", "value", "presetId", "presetName", "launchTarget")
        _obj(item, fields + (("showState",) if allow_show_state else ()), "窗口布局")
        identity = _text(item.get("id"), 160, "窗口编号")
        if identity in seen:
            raise StorageError("同一窗口不能重复安排。")
        seen.add(identity)
        rule = {"id": identity, "matcher": validate_matcher(item.get("matcher")),
                "value": validate_geometry(item.get("value"))}
        if "showState" in item:
            if item["showState"] not in ("normal", "minimized", "maximized", "minimizedMaximized"):
                raise StorageError("窗口显示状态无效。")
            rule["showState"] = item["showState"]
        for key in ("presetId", "presetName"):
            if key in item:
                rule[key] = _text(item[key], 80 if key == "presetId" else 100, "布局标识", empty=True)
        if "launchTarget" in item:
            rule["launchTarget"] = validate_target(item["launchTarget"])
        out.append(rule)
    return out


def validate_state(value, *, version=SCHEMA_VERSION):
    if type(version) is not int or not 1 <= version <= SCHEMA_VERSION:
        raise StorageError("配置版本无效。")
    if isinstance(value, dict):
        value = {"activeOrder": [], "theme": "system", "activeLayoutId": None, "closeOtherWindows": False, **value}
        if version < 5:
            value["startupLayoutEnabled"] = validate_startup_layout(value.pop("startupLayout", None)) is not None
    _obj(value, DEFAULT_STATE, "配置")
    if set(value) != set(DEFAULT_STATE):
        raise StorageError("配置不完整。")
    unit = value["displayUnit"]
    if value["theme"] not in ("system", "light", "dark"):
        raise StorageError("外观主题无效。")
    if unit not in ("px", "percent"):
        raise StorageError("显示单位无效。")
    if type(value["startupLayoutEnabled"]) is not bool:
        raise StorageError("开机自动布局开关无效。")
    if type(value["autoEnabled"]) is not bool:
        raise StorageError("自动安排开关无效。")
    if type(value["closeOtherWindows"]) is not bool:
        raise StorageError("关闭其他窗口开关无效。")
    presets, layouts = value["presets"], value["batchLayouts"]
    limit = MAX_PRESETS_PER_OWNER if version == 1 else MAX_PRESETS_TOTAL
    if not isinstance(presets, list) or len(presets) > limit:
        raise StorageError(f"最多保存 {limit} 个常用布局。")
    if not isinstance(layouts, list) or len(layouts) > 40:
        raise StorageError("最多保存 40 套批量布局。")
    cleaned, seen, owner_counts = [], set(), {}
    for item in presets:
        fields = ("id", "name", "unit", "x", "y", "width", "height")
        _obj(item, fields if version == 1 else (*fields, "owner"), "常用布局")
        if version != 1 and "owner" not in item:
            raise StorageError("常用布局缺少窗口归属。")
        # 旧配置不包含可靠归属，不根据当前窗口或批量快照推断。
        owner = None if version == 1 or item["owner"] is None else validate_matcher(item["owner"])
        key = None if owner is None else matcher_key(owner)
        owner_counts[key] = owner_counts.get(key, 0) + 1
        if owner_counts[key] > MAX_PRESETS_PER_OWNER:
            label = "未归属的常用布局" if owner is None else "同一窗口的常用布局"
            raise StorageError(label + f"最多保存 {MAX_PRESETS_PER_OWNER} 个。")
        pid = _text(item.get("id"), 80, "布局编号")
        if pid in seen:
            raise StorageError("常用布局编号重复。")
        seen.add(pid)
        preset_unit = item.get("unit")
        if preset_unit not in ("px", "percent"):
            raise StorageError("布局单位无效。")
        geometry = validate_geometry({k: item.get(k) for k in ("x", "y", "width", "height")},
                                     nullable=True, unit=preset_unit)
        cleaned.append({"id": pid, "name": (_text(item.get("name"), 30, "布局名称", empty=version < 3) or "未命名预设") if version < 3 else _text(item.get("name"), 30, "布局名称"),
                        "unit": preset_unit, **geometry, "owner": owner})
    cleaned_layouts = []
    for item in layouts:
        _obj(item, ("id", "name", "windows", "windowOrder", "showTaskbar", "taskbarItems"), "批量布局")
        layout = {"name": _text(item.get("name"), 60, "批量布局名称"),
                  "windows": validate_rules(item.get("windows"))}
        if "id" in item:
            layout["id"] = _text(item["id"], 80, "批量布局编号")
        if "windowOrder" in item:
            layout["windowOrder"] = validate_order(item["windowOrder"])
        if "showTaskbar" in item:
            if type(item["showTaskbar"]) is not bool:
                raise StorageError("布局的任务栏选项无效。")
            layout["showTaskbar"] = item["showTaskbar"]
        if "taskbarItems" in item:
            entries = item["taskbarItems"]
            if not isinstance(entries, list) or len(entries) > 512:
                raise StorageError("布局的任务栏条目无效。")
            ids = {rule["id"] for rule in layout["windows"]}
            seen = set()
            layout["taskbarItems"] = []
            for entry in entries:
                _obj(entry, ("id", "screenId", "title"), "布局的任务栏条目")
                identity = _text(entry.get("id"), 160, "窗口编号")
                screen_id = _text(entry.get("screenId"), 256, "显示器编号")
                title = _text(entry.get("title"), 512, "任务栏标题")
                if identity not in ids or (screen_id, identity) in seen:
                    raise StorageError("任务栏条目必须对应布局内的窗口且不得重复。")
                seen.add((screen_id, identity))
                layout["taskbarItems"].append({"id": identity, "screenId": screen_id, "title": title})
        cleaned_layouts.append(layout)
    rules = validate_rules(value["activeRules"])
    order = validate_order(value["activeOrder"])
    active_id = value["activeLayoutId"]
    auto_enabled = value["autoEnabled"]
    if version < 4 and auto_enabled and rules:
        # 旧版仅记录了规则快照，只有唯一对应时才给已存布局补上生效标记。
        matches = [layout for layout in cleaned_layouts if layout["windows"] == rules]
        if len(matches) > 1:
            matches = [layout for layout in matches if layout.get("windowOrder", []) == order]
        if len(matches) == 1:
            layout = matches[0]
            if not layout.get("id") or sum(item.get("id") == layout["id"] for item in cleaned_layouts) != 1:
                layout["id"] = str(uuid.uuid5(uuid.NAMESPACE_OID, "WindowSettings:" + layout["name"]))
            active_id = layout["id"]
        else:
            # 保留旧快照，避免在缺少来源的情况下自动移动窗口。
            auto_enabled = False
    if active_id is not None:
        _text(active_id, 80, "当前生效的布局编号")
        matches = [layout for layout in cleaned_layouts if layout.get("id") == active_id]
        if len(matches) != 1:
            raise StorageError("当前生效的布局不存在或编号重复。")
        rules = deepcopy(matches[0]["windows"])
        order = deepcopy(matches[0].get("windowOrder", []))
    return {"presets": cleaned, "displayUnit": unit, "theme": value["theme"], "batchLayouts": cleaned_layouts,
            "activeRules": rules, "autoEnabled": auto_enabled, "closeOtherWindows": value["closeOtherWindows"], "activeLayoutId": active_id,
            "activeOrder": order,
            "startupLayoutEnabled": value["startupLayoutEnabled"]}


class StateStore:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "settings.json"
        self.state = deepcopy(DEFAULT_STATE)
        self.error = ""
        self._load()

    def _load(self):
        try:
            if not self.path.exists():
                return
            if self.path.stat().st_size > MAX_BYTES:
                raise StorageError("配置文件过大。")
            payload = json.loads(self.path.read_text(encoding="utf-8"),
                                 parse_constant=lambda value: (_ for _ in ()).throw(ValueError()))
            if (not isinstance(payload, dict) or set(payload) != {"version", "state"}
                    or type(payload.get("version")) is not int
                    or not 1 <= payload["version"] <= SCHEMA_VERSION):
                raise StorageError("配置版本或格式无效。")
            self.state = validate_state(payload["state"], version=payload["version"])
        except (OSError, UnicodeError, ValueError, TypeError, RecursionError, OverflowError):
            self.error = "配置读取失败，原文件已保留；请先备份并修复配置，再重新启动。"

    def update(self, patch):
        if self.error:
            raise StorageError(self.error)
        _obj(patch, DEFAULT_STATE, "配置更新")
        candidate = validate_state({**deepcopy(self.state), **deepcopy(patch)})
        encoded = json.dumps({"version": SCHEMA_VERSION, "state": candidate}, ensure_ascii=False,
                             indent=2, allow_nan=False).encode("utf-8")
        if len(encoded) > MAX_BYTES:
            raise StorageError("配置内容过多，无法保存。")
        temp_name = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(prefix=".settings-", suffix=".tmp",
                                             dir=self.path.parent, delete=False) as stream:
                temp_name = stream.name
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, self.path)
            temp_name = None
        except OSError as exc:
            raise StorageError("配置保存失败，请检查可用空间和目录权限；旧配置未改动。") from exc
        finally:
            if temp_name is not None:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
        self.state = candidate
        return deepcopy(self.state)
