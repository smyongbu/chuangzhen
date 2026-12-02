"""向受控的本地前端提供真实窗口能力。所有修改接口返回结构化中文结果。"""
from copy import deepcopy
from pathlib import Path
import threading
import time

from version import VERSION
from .logging_setup import close_logger, create_logger, default_data_dir, operation
from .native import NativeError, NativeWindows, closest_screen
from .storage import StateStore, StorageError, validate_geometry, validate_rules, validate_state, matcher_key, validate_order, validate_target


class Service:
    def __init__(self, data_dir=None, native=None, logger=None):
        self.data_dir = Path(data_dir or default_data_dir())
        self._owns_logger = logger is None
        self.logger = logger if logger is not None else create_logger(self.data_dir)
        self.store = StateStore(self.data_dir)
        try:
            self.native = native if native is not None else NativeWindows()
        except Exception:
            self.logger.exception("Windows 窗口能力初始化失败。")
            if self._owns_logger:
                close_logger(self.logger)
            raise
        self._undo = {}
        self._startup_done = False
        from .launching import StartupRegistration
        self.startup_registration = StartupRegistration()
        # 使用生命周期身份，避免句柄复用将限制错误套给另一个窗口。
        self._boundaries = {}
        self._taskbar_avoidance = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._worker = None
        self._known = set()
        self._pending = {}
        self._closed = False
        self._auto_status = {"running": False, "processed": 0, "failed": 0, "lastError": ""}
        self.logger.info("业务服务已准备，版本 %s", VERSION)
        if self.store.error:
            self.logger.error("应用配置无法读取，已禁止覆盖；请检查配置文件格式。")

    def _window(self, item, screens=None):
        identity = item["id"]
        screen = closest_screen(item["value"], self.native.screens() if screens is None else screens)
        screen_id = screen["id"] if screen else None
        boundary = self._boundaries.get(identity, screen_id)
        return {**deepcopy(item), "canUndo": identity in self._undo,
                "boundaryScreenId": boundary,
                "avoidTaskbarScreenId": self._taskbar_avoidance.get(identity, boundary or screen_id)}

    def _call(self, action, function):
        try:
            with self._lock:
                if self._closed:
                    raise NativeError("程序正在退出，请重新打开后重试。")
                with operation(self.logger, action):
                    data = function()
            return {"ok": True, "data": data}
        except (NativeError, StorageError) as exc:
            return {"ok": False, "error": str(exc)}
        except Exception:
            # 详细堆栈由 operation 记录；前端不暴露内部路径或系统参数。
            return {"ok": False, "error": "操作失败，请重试；错误详情已记录。"}

    def _snapshot(self):
        items = self.native.enumerate()
        screens = self.native.screens()
        preview = getattr(self.native, "taskbar_preview", None)
        return {"windows": [self._window(item, screens) for item in items],
                "screens": preview.snapshot(screens) if preview else screens}

    def bootstrap(self):
        return self._call("初始化界面", lambda: {**self._snapshot(), "state": deepcopy(self.store.state),
                "version": VERSION, "autoStatus": deepcopy(self._auto_status), "storageError": self.store.error})

    def status(self):
        # 只读状态轮询不产生每三秒重复日志。
        try:
            with self._lock:
                if self._closed:
                    raise NativeError("程序正在退出，请重新打开后重试。")
                return {"ok": True, "data": {**self._snapshot(), "state": deepcopy(self.store.state),
                        "autoStatus": deepcopy(self._auto_status), "storageError": self.store.error}}
        except Exception:
            self.logger.exception("自动刷新窗口清单失败。")
            return {"ok": False, "error": "自动刷新窗口清单失败，请稍后重试。"}

    def list_windows(self):
        return self._call("刷新窗口列表", self._snapshot)

    def apply_taskbar_order(self, screen_id, original, names):
        def apply():
            screen = next((s for s in self.native.screens() if s["id"] == screen_id), None)
            if (not screen or not isinstance(original, list) or not isinstance(names, list)
                    or not 1 <= len(names) == len(original) <= 128
                    or not all(isinstance(n, str) and n for n in original + names)
                    or len(set(names)) != len(names) or set(original) != set(names)):
                raise NativeError("请在同一屏幕上选择名称唯一的任务栏按钮。")
            try:
                return self.native.taskbar_preview.apply_order(screen, original, names)
            except ValueError as error:
                raise NativeError(str(error)) from error
        return self._call("应用任务栏顺序", apply)

    def read_window(self, identity):
        return self._call("读取窗口", lambda: self._window(self.native.read(identity)))

    def set_boundary(self, identity, screen_id):
        def configure():
            item = self.native.read(identity)
            if screen_id is not None:
                if not isinstance(screen_id, str) or not any(s["id"] == screen_id for s in self.native.screens()):
                    raise NativeError("限制的显示器不可用，请刷新并重新选择。")
                self._boundaries[identity] = screen_id
                if self._taskbar_avoidance.get(identity):
                    self._taskbar_avoidance[identity] = screen_id
            else:
                self._boundaries[identity] = None
            return self._window(item)
        return self._call("设置禁止出界", configure)

    def set_taskbar_avoidance(self, identity, screen_id):
        def configure():
            item = self.native.read(identity)
            if screen_id is not None:
                if not isinstance(screen_id, str) or not any(s["id"] == screen_id for s in self.native.screens()):
                    raise NativeError("限制的显示器不可用，请刷新并重新选择。")
                self._taskbar_avoidance[identity] = self._boundaries.get(identity) or screen_id
            else:
                self._taskbar_avoidance[identity] = None
            return self._window(item)
        return self._call("设置禁止触碰任务栏", configure)

    def _apply_native(self, identity, value, current, show_state=None):
        options = {} if show_state is None else {"show_state": show_state}
        if current["boundaryScreenId"]:
            options["boundary_screen_id"] = current["boundaryScreenId"]
        if current["avoidTaskbarScreenId"]:
            options["avoid_taskbar_screen_id"] = current["avoidTaskbarScreenId"]
        return self.native.apply(identity, value, **options)

    def _apply(self, identity, geometry, show_state=None):
        value = validate_geometry(geometry)
        # 每次应用前从系统采集，未成功的部分操作也可用“恢复”撤回。
        snapshot = self.native.capture(identity)
        if show_state is not None:
            snapshot["appliedPreview"] = True
        self._undo[identity] = snapshot
        item = self._apply_native(identity, value, self._window({**snapshot, "id": identity}), show_state)
        if self.store.state["autoEnabled"]:
            # 手动排好的新窗口已被处理，本次打开无需再按自动布局覆盖。
            self._known.add(identity)
            self._pending.pop(identity, None)
        return self._window(item)

    def apply_window(self, identity, geometry):
        def apply():
            if isinstance(geometry, dict) and "showState" in geometry:
                value = dict(geometry)
                show_state = value.pop("showState")
                if show_state not in ("normal", "minimized", "maximized", "minimizedMaximized"):
                    raise NativeError("窗口显示状态无效。")
                return self._apply(identity, value, show_state)
            return self._apply(identity, geometry)
        return self._call("应用窗口布局", apply)

    def undo_window(self, identity):
        def undo():
            if identity not in self._undo:
                raise NativeError("当前窗口没有可恢复的操作。")
            # 严格边界优先：旧位置可能越界，不能先恢复到屏外再补救。
            current = self._window(self.native.read(identity))
            snapshot = self._undo[identity]
            if current["boundaryScreenId"] or current["avoidTaskbarScreenId"]:
                value, state = snapshot["value"], None
                if snapshot.get("appliedPreview"):
                    value = snapshot.get("normalValue", value)
                    if snapshot["minimized"]:
                        state = "minimizedMaximized" if snapshot.get("restoreMaximized") else "minimized"
                    else:
                        state = "maximized" if snapshot["maximized"] else "normal"
                item = self._apply_native(identity, value, current, state)
            else:
                item = self.native.restore(identity, snapshot)
            del self._undo[identity]
            return self._window(item)
        return self._call("恢复窗口布局", undo)

    def _reset_observation(self, items=None):
        self._known = {item["id"] for item in (self.native.enumerate() if items is None else items)}
        self._pending.clear()
        self._auto_status["running"] = bool(self.store.state["autoEnabled"] and self._worker and self._worker.is_alive())

    def save_state(self, patch):
        def save():
            if not isinstance(patch, dict):
                raise StorageError("配置更新格式无效。")
            update = deepcopy(patch)
            previous = deepcopy(self.store.state)
            candidate = validate_state({**previous, **update})
            # 只在新增布局时回读当前标签，重命名/删除旧布局不能重写其快照。
            if len(candidate["batchLayouts"]) > len(previous["batchLayouts"]):
                old_names = {layout["name"] for layout in previous["batchLayouts"]}
                added = [layout for layout in candidate["batchLayouts"] if layout["name"] not in old_names]
                explorer_rules = [rule for layout in added for rule in layout["windows"]
                                  if rule["matcher"]["class_name"] in ("CabinetWClass", "ExploreWClass")]
                if explorer_rules:
                    try:
                        self.native.refresh_folders()
                    except Exception:
                        raise NativeError("无法完整读取资源管理器标签，布局未保存，请重试。") from None
                    for layout in added:
                        original = deepcopy(layout["windows"])
                        original_order = deepcopy(layout["windowOrder"])
                        bound = set()
                        for rule in layout["windows"]:
                            if rule not in explorer_rules:
                                continue
                            original_id = rule["id"]
                            try:
                                live = self.native.read(original_id)
                            except NativeError:
                                # 资源管理器切换标签或重开后可能更换顶层窗口身份；只接受新清单中的唯一匹配。
                                live = self._resolve(rule, self.native.enumerate())
                                live = self.native.read(live["id"])
                            if live["id"] in bound:
                                raise NativeError("多个布局项对应同一资源管理器窗口，布局未保存，请刷新后重试。")
                            bound.add(live["id"])
                            target = live.get("launchTarget")
                            if live.get("folderError") or not target:
                                raise NativeError(live.get("folderError") or "无法完整读取文件夹标签，布局未保存。")
                            rule["launchTarget"] = validate_target(target)
                            rule["id"] = live["id"]
                            rule["matcher"] = deepcopy(live["matcher"])
                            for entry in layout["windowOrder"]:
                                if entry["id"] == original_id:
                                    entry["id"] = rule["id"]
                                    entry["matcher"] = deepcopy(rule["matcher"])
                        if "activeRules" in update and candidate["activeRules"] == original:
                            candidate["activeRules"] = deepcopy(layout["windows"])
                        if "activeOrder" in update and candidate["activeOrder"] == original_order:
                            candidate["activeOrder"] = deepcopy(layout["windowOrder"])
                    update = {**update, "batchLayouts": candidate["batchLayouts"], "activeRules": candidate["activeRules"], "activeOrder": candidate["activeOrder"]}
            changed = (candidate["activeRules"] != previous["activeRules"]
                       or candidate["autoEnabled"] != previous["autoEnabled"])
            observed = self.native.enumerate() if changed else None
            result = self.store.update(update)
            if changed:
                self._reset_observation(observed)
            return result
        return self._call("保存应用配置", save)

    def set_auto(self, enabled, rules):
        def configure():
            if type(enabled) is not bool:
                raise StorageError("自动安排开关无效。")
            cleaned = validate_rules(rules)
            observed = self.native.enumerate()
            result = self.store.update({"autoEnabled": enabled, "activeRules": cleaned})
            self._reset_observation(observed)
            self._auto_status["lastError"] = ""
            return result
        return self._call("设置自动安排", configure)

    @staticmethod
    def _resolve(rule, items):
        live = next((item for item in items if item["id"] == rule["id"]), None)
        tab_target = rule.get("launchTarget", {}).get("tabs")
        if live is not None and (tab_target or not rule["matcher"].get("folder") or matcher_key(live["matcher"]) == matcher_key(rule["matcher"])):
            return live
        matches = [item for item in items if matcher_key(item["matcher"]) == matcher_key(rule["matcher"])]
        if not matches and tab_target:
            anchor = rule["launchTarget"]["path"].replace("/", "\\").casefold()
            matches = [item for item in items if item["matcher"]["class_name"] == rule["matcher"]["class_name"]
                       and item["matcher"]["exe"].casefold() == rule["matcher"]["exe"].casefold()
                       and anchor in [p.replace("/", "\\").casefold() for p in item.get("launchTarget", {}).get("tabs", [])]]
        if not matches:
            raise NativeError("匹配的窗口尚未打开或已关闭。")
        if len(matches) > 1:
            raise NativeError("存在多个同名窗口，无法确定目标；请重新选择窗口。")
        return matches[0]

    def arrange(self, rules, *, current_only=False):
        def arrange_all():
            cleaned = validate_rules(rules, allow_show_state=True)
            if not cleaned:
                raise StorageError("请先为窗口选择布局。")
            items = self.native.enumerate()
            # 先解析整批，再决定能否操作；不能先应用第一条才发现后续规则冲突。
            resolved, counts = [], {}
            for rule in cleaned:
                try:
                    if current_only:
                        item = next((item for item in items if item["id"] == rule["id"]), None)
                        if item is None:
                            raise NativeError("预览中的窗口已关闭或身份已变化，请刷新后重试。")
                    else:
                        item = self._resolve(rule, items)
                    resolved.append((rule, item, None))
                    counts[item["id"]] = counts.get(item["id"], 0) + 1
                except (NativeError, StorageError) as exc:
                    resolved.append((rule, None, str(exc)))
            results = []
            for rule, item, resolution_error in resolved:
                try:
                    if resolution_error:
                        raise NativeError(resolution_error)
                    if counts[item["id"]] > 1:
                        raise NativeError("多个布局规则指向同一窗口，相关规则已全部跳过；请重新选择。")
                    with operation(self.logger, "批量窗口应用"):
                        applied = self._apply(item["id"], rule["value"], rule.get("showState"))
                    results.append({"id": rule["id"], "windowId": item["id"], "ok": True, "value": applied["value"]})
                except (NativeError, StorageError) as exc:
                    self.logger.warning("一个批量目标未能应用，未影响其他目标。")
                    results.append({"id": rule["id"], "ok": False, "error": str(exc)})
                except Exception:
                    self.logger.exception("一个批量目标出现异常，继续处理其他目标。")
                    results.append({"id": rule["id"], "ok": False, "error": "该窗口操作失败，详情已记录。"})
            success = sum(result["ok"] for result in results)
            return {"results": results, "success": success, "failed": len(results) - success}
        return self._call("批量应用布局", arrange_all)

    @staticmethod
    def _could_be_failed_target(rule, item):
        if rule["id"] == item["id"]:
            return True
        desired, actual = rule["matcher"], item["matcher"]
        desired_key, actual_key = matcher_key(desired), matcher_key(actual)
        if desired_key == actual_key:
            return True
        if desired_key[:2] != actual_key[:2]:
            return False
        if desired["class_name"].casefold() not in ("cabinetwclass", "explorewclass"):
            return True  # 应用初始化或切换页面时可能改变标题。
        if not desired.get("folder") or not actual.get("folder"):
            return True
        desired_paths = rule.get("launchTarget", {}).get("tabs", [desired["folder"]])
        actual_paths = item.get("launchTarget", {}).get("tabs", [actual["folder"]])
        return any(left.replace("/", "\\").casefold() == right.replace("/", "\\").casefold()
                   for left in desired_paths for right in actual_paths)

    def apply_layout_and_close(self, rules, order, open_missing, close_ids=None):
        def apply():
            cleaned = validate_rules(rules, allow_show_state=open_missing is False)
            ordered = validate_order(order)
            if close_ids is not None and (not isinstance(close_ids, list) or not close_ids
                    or len(close_ids) > 100 or not all(isinstance(id, str) and 0 < len(id) <= 160 for id in close_ids)):
                raise StorageError("待关闭窗口列表无效。")
            if (not cleaned and close_ids is None) or type(open_missing) is not bool:
                raise StorageError("请先选择包含窗口的已存布局。")
            rule_ids = {rule["id"] for rule in cleaned}
            if any(entry["id"] not in rule_ids for entry in ordered):
                raise StorageError("布局顺序包含布局外窗口，请重新保存该布局。")
            before = self.native.enumerate()
            existing = {item["id"] for item in before}
            if close_ids is not None:
                if rule_ids.intersection(close_ids):
                    raise StorageError("同一个窗口不能同时应用和关闭。")
                existing.intersection_update(close_ids)
            response = (self.open_windows(cleaned, True, ordered, report_order_error=True) if open_missing else
                        self.arrange(cleaned, current_only=close_ids is not None) if cleaned else {"ok": True, "data": {"success": 0, "failed": 0, "results": []}})
            if not response["ok"]:
                raise NativeError(response["error"])
            result = response["data"]
            if not result["success"] and close_ids is None:
                return {**result, "closeSkipped": True}
            by_rule = {item["id"]: item["windowId"] for item in result["results"] if item["ok"]}
            if ordered and not open_missing:
                try:
                    self.native.reorder([by_rule[entry["id"]] for entry in ordered if entry["id"] in by_rule])
                except NativeError as exc:
                    result["orderError"] = str(exc)
            kept = set(by_rule.values())
            live = self.native.enumerate()
            if result["failed"] and close_ids is None:
                failed_entries = [entry for entry in result["results"] if not entry["ok"]]
                failed_ids = {entry["id"] for entry in failed_entries}
                failed_rules = [rule for rule in cleaned if rule["id"] in failed_ids]
                kept.update(entry["windowId"] for entry in failed_entries if "windowId" in entry)
                kept.update(item["id"] for item in before + live if item["id"] in existing
                            and any(self._could_be_failed_target(rule, item) for rule in failed_rules))
            requested, failed = 0, 0
            for item in live:
                identity = item["id"]
                if identity in kept or identity not in existing:
                    continue
                try:
                    if self.native.request_close(identity):
                        requested += 1
                    elif close_ids is not None:
                        failed += 1
                except NativeError:
                    failed += 1
            return {**result, "closeRequested": requested, "closeFailed": failed}
        return self._call("应用布局并关闭其他窗口", apply)

    def startup_status(self):
        return self._call("读取开机启动", lambda: self.startup_registration.enabled())

    def set_startup(self, enabled):
        def configure():
            if type(enabled) is not bool:
                raise StorageError("开机启动开关无效。")
            return self.startup_registration.set(enabled)
        return self._call("设置开机启动", configure)

    def reorder(self, order):
        def apply_order():
            order_clean = validate_order(order)
            items = self.native.enumerate()
            resolved = [self._resolve(rule, items)["id"] for rule in order_clean]
            return self.native.reorder(resolved)
        return self._call("应用窗口顺序", apply_order)

    def open_windows(self, rules, arrange_after, order, *, report_order_error=False):
        def launch():
            from .launching import open_target
            cleaned, ordered = validate_rules(rules), validate_order(order)
            if type(arrange_after) is not bool or not cleaned:
                raise StorageError("请先选择需要打开的窗口。")
            results, resolved_rules, used, launched = [], [], set(), set()
            total_deadline = time.monotonic() + 45
            for rule in cleaned:
                rule_started = time.monotonic()
                item = None
                try:
                    if self._stop.is_set() or time.monotonic() >= total_deadline:
                        raise NativeError("本次等待已结束，请对未完成的目标重试。")
                    items = self.native.enumerate()
                    try:
                        item = self._resolve(rule, items)
                    except NativeError:
                        exact = [w for w in items if matcher_key(w["matcher"]) == matcher_key(rule["matcher"])]
                        if len(exact) > 1:
                            raise NativeError("存在多个同名窗口，请重新选择目标。")
                        target = rule.get("launchTarget")
                        if not target:
                            if rule["matcher"]["class_name"] in ("CabinetWClass", "ExploreWClass"):
                                folder = rule["matcher"].get("folder")
                                if not folder:
                                    raise NativeError("此旧记录没有文件夹路径，请打开目标文件夹并重新保存布局。")
                                target = {"kind": "folder", "path": folder}
                            else:
                                target = {"kind": "app", "path": rule["matcher"]["exe"]}
                        target = validate_target(target)
                        def folder_count(window, path):
                            launch_target = window.get("launchTarget", {})
                            paths = launch_target.get("tabs", [launch_target.get("path") or window["matcher"].get("folder", "")])
                            return sum(isinstance(p, str) and p.replace("/", "\\").casefold() == path for p in paths)
                        first = target.get("tabs", [target["path"]])[0].replace("/", "\\").casefold()
                        before_counts = {w["id"]: folder_count(w, first) for w in items}
                        target_key = (target["kind"], target["path"].casefold())
                        before = {w["id"] for w in items}
                        if target_key not in launched:
                            open_target(target)
                            launched.add(target_key)
                        deadline = min(total_deadline, time.monotonic() + 12)
                        item = None
                        while not self._stop.is_set() and time.monotonic() < deadline:
                            self._stop.wait(0.3)
                            if target["kind"] == "folder" and hasattr(self.native, "refresh_folders"):
                                self.native.refresh_folders()
                            live = self.native.enumerate()
                            exact = [w for w in live if matcher_key(w["matcher"]) == matcher_key(rule["matcher"])]
                            if len(exact) == 1:
                                item = exact[0]
                                break
                            if target["kind"] == "folder" and target.get("tabs"):
                                new = [w for w in live if w["id"] not in used
                                       and w["matcher"]["class_name"] in ("CabinetWClass", "ExploreWClass")
                                       and w["matcher"]["exe"].casefold() == rule["matcher"]["exe"].casefold()
                                       and folder_count(w, first) > before_counts.get(w["id"], 0)]
                                if len(new) == 1:
                                    item = new[0]
                                    break
                            if target["kind"] == "app":
                                new = [w for w in live if w["id"] not in before and w["id"] not in used
                                       and w["matcher"]["exe"].casefold() == target["path"].casefold()
                                       and w["matcher"]["class_name"].casefold() == rule["matcher"]["class_name"].casefold()]
                                if len(new) == 1:
                                    item = new[0]
                                    break
                        if item is None:
                            if target["kind"] == "folder":
                                if len(exact) > 1:
                                    raise NativeError("有多个窗口显示同一文件夹，无法唯一定位。")
                                raise NativeError("未检测到显示目标文件夹的窗口。请检查资源管理器是否将新窗口合并为标签页。")
                            raise NativeError("打开后未找到唯一对应窗口，请确认程序就绪后重试。")
                    if item["id"] in used:
                        raise NativeError("另一个规则已使用此窗口，未重复调整。")
                    used.add(item["id"])
                    target = rule.get("launchTarget", {})
                    if target.get("kind") == "folder" and "tabs" in target:
                        self.logger.info("资源管理器已定位，耗时%.3f秒，开始恢复%s个标签，当前标签序号%s。", time.monotonic()-rule_started, len(target["tabs"]), target["activeTab"] + 1)
                        tabs_started = time.monotonic()
                        self.native.restore_folder_tabs(item["id"], target, timeout=max(1, min(25, total_deadline-time.monotonic())))
                        item = self.native.read(item["id"])
                        self.logger.info("资源管理器标签恢复完成，耗时%.3f秒。", time.monotonic()-tabs_started)
                    rebound = {**rule, "id": item["id"], "matcher": item["matcher"]}
                    if arrange_after:
                        self._apply(item["id"], rule["value"], show_state="normal")
                    resolved_rules.append((rule, rebound))
                    results.append({"id": rule["id"], "ok": True, "windowId": item["id"]})
                except (NativeError, StorageError, ValueError, OSError) as exc:
                    if isinstance(exc, (NativeError, StorageError)):
                        self.logger.warning("目标打开或标签恢复未完成：%s", str(exc))
                    else:
                        self.logger.warning("目标打开未完成，异常类型：%s。", type(exc).__name__)
                    failure = {"id": rule["id"], "ok": False,
                               "error": str(exc) if isinstance(exc, (NativeError, StorageError, ValueError)) else "打开失败，请检查目标路径和权限。"}
                    if item is not None:
                        failure["windowId"] = item["id"]
                    results.append(failure)
            order_error = ""
            if arrange_after and ordered:
                sequence = []
                for entry in ordered:
                    match = next((new for old, new in resolved_rules if old["id"] == entry["id"]), None)
                    if match:
                        sequence.append(match["id"])
                if sequence:
                    try:
                        self.native.reorder(sequence)
                    except NativeError as exc:
                        if not report_order_error:
                            raise
                        order_error = str(exc)
            success = sum(r["ok"] for r in results)
            self.logger.info("打开流程结束，成功 %s，失败 %s。", success, len(results)-success)
            if len(results) != success:
                self.logger.warning("部分打开目标未完成，请在界面检查失败原因。")
            return {"results": results, "success": success, "failed": len(results)-success,
                    **({"orderError": order_error} if order_error else {})}
        return self._call("打开窗口并布局" if arrange_after else "打开窗口", launch)

    def run_startup_layout(self):
        with self._lock:
            if self._startup_done:
                return {"ok": True, "data": None}
            self._startup_done = True
            state = self.store.state
            if not state["startupLayoutEnabled"] or state["activeLayoutId"] is None:
                return {"ok": True, "data": None}
            rules, order = deepcopy((state["activeRules"], state["activeOrder"]))
        return self.open_windows(rules, True, order)

    def start(self):
        with self._lock:
            if self._closed:
                return {"ok": False, "error": "程序已退出。"}
            if self._worker and self._worker.is_alive():
                return {"ok": True}
            try:
                self._reset_observation()
                self._stop.clear()
                self._worker = threading.Thread(target=self._run_auto, name="auto-layout", daemon=True)
                self._worker.start()
                self._auto_status["running"] = bool(self.store.state["autoEnabled"])
                self.logger.info("自动安排监视服务启动。")
                return {"ok": True}
            except Exception:
                self.logger.exception("自动安排监视服务启动失败。")
                self._auto_status.update(running=False, lastError="自动安排未能启动，请重新打开软件。")
                return {"ok": False, "error": self._auto_status["lastError"]}

    def _auto_failure(self, message):
        self._auto_status["failed"] += 1
        self._auto_status["lastError"] = message
        self.logger.warning("自动安排有一个目标未完成；可在界面查看处理结果。")

    def _tick(self, now=None):
        """一次轮询，单测可注入时间；仅新出现、身份稳定且唯一匹配的窗口执行一次。"""
        now = time.monotonic() if now is None else now
        if not self.store.state["autoEnabled"]:
            self._auto_status["running"] = False
            return
        items = self.native.enumerate()
        indexed = {item["id"]: item for item in items}
        for identity in set(indexed) - self._known:
            self._pending[identity] = {"first": now, "stable": now, "key": matcher_key(indexed[identity]["matcher"])}
        self._known = set(indexed)
        for identity in list(self._pending):
            if identity not in indexed:
                del self._pending[identity]
                continue
            item, pending = indexed[identity], self._pending[identity]
            key = matcher_key(item["matcher"])
            if key != pending["key"]:
                pending.update(key=key, stable=now)
            if now - pending["stable"] < 0.6:
                continue
            matching_rules = [rule for rule in self.store.state["activeRules"] if matcher_key(rule["matcher"]) == key]
            if not matching_rules:
                if now - pending["first"] >= 30:
                    del self._pending[identity]
                continue
            # 即使两个同名规则采用相同坐标，也不能猜测规则对应的具体窗口。
            same_windows = [candidate for candidate in items if matcher_key(candidate["matcher"]) == key]
            if len(matching_rules) != 1 or len(same_windows) != 1:
                self._auto_failure("新打开的窗口有重名或匹配规则重复，已跳过；请在批量页重新选择。")
                del self._pending[identity]
                continue
            del self._pending[identity]  # 无论成功失败，都不反复覆盖后续手动移动。
            try:
                with operation(self.logger, "自动安排新窗口"):
                    self._apply(identity, matching_rules[0]["value"])
                self._auto_status["processed"] += 1
                self._auto_status["lastError"] = ""
            except (NativeError, StorageError) as exc:
                self._auto_failure(str(exc))
            except Exception:
                self._auto_failure("新打开的窗口自动安排失败，请手动重试。")

    def _run_auto(self):
        while not self._stop.wait(0.4):
            try:
                with self._lock:
                    if self._closed:
                        break
                    self._auto_status["running"] = bool(self.store.state["autoEnabled"])
                    self._tick()
            except Exception:
                self.logger.exception("自动安排监视出现异常。")
                with self._lock:
                    self._auto_status.update(lastError="读取新窗口失败，正在等待下次重试。")
        with self._lock:
            self._auto_status["running"] = False

    def close(self):
        self._stop.set()
        with self._lock:
            if self._closed:
                return
            self._closed = True
        if self._worker and self._worker is not threading.current_thread():
            self._worker.join(timeout=3)
        try:
            self.native.close()
        finally:
            self.logger.info("业务服务已关闭。")
            if self._owns_logger:
                close_logger(self.logger)
