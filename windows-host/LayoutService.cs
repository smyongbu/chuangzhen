using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;
using Map = System.Collections.Generic.Dictionary<string, object>;

internal sealed class LayoutService : IDisposable
{
    private const int AppLaunchSeconds = 180;
    private const int WindowReadySeconds = 60;
    private readonly ShellIntegration shell = new ShellIntegration();
    private readonly SettingsStore store;
    private readonly Dictionary<string, Map> undo = new Dictionary<string, Map>();
    private readonly Dictionary<string, string> boundaries = new Dictionary<string, string>(), avoidance = new Dictionary<string, string>();
    private readonly HashSet<string> known = new HashSet<string>();
    private sealed class Pending { internal string Key; internal DateTime First, Stable; }
    private readonly Dictionary<string, Pending> pending = new Dictionary<string, Pending>();
    private bool baseline, startupDone;
    private int processed, failed;
    private string lastError = "";
    private readonly bool isolated;
    private readonly Action<string, bool> log;
    private readonly CancellationToken cancel;
    internal LayoutService(string root, bool isolated, Action<string, bool> log, CancellationToken cancel)
    { store = new SettingsStore(isolated ? root : AppDomain.CurrentDomain.BaseDirectory); this.isolated = isolated; this.log = log; this.cancel = cancel; }
    internal string Theme => store.State.Str("theme");
    private Map[] Inventory(bool force = false) => DesktopInventory.Windows(shell.Folders(force));
    private Map Decorate(Map item)
    {
        string id = item.Str("id");
        string screen = Screen.FromRectangle(Model.Rect(item.Sub("value"))).DeviceName;
        item["canUndo"] = undo.ContainsKey(id);
        item["boundaryScreenId"] = boundaries.TryGetValue(id, out var boundary) ? boundary : screen;
        item["avoidTaskbarScreenId"] = avoidance.TryGetValue(id, out var avoid) ? avoid : (boundary ?? screen);
        return item;
    }
    private Map Read(string id)
    {
        DesktopInventory.Verify(id);
        return Decorate(Inventory().FirstOrDefault(w => w.Str("id") == id) ?? throw Model.Error("窗口已关闭。"));
    }
    private static Screen FindScreen(string id) => id == null ? null : Screen.AllScreens.FirstOrDefault(s => s.DeviceName == id) ?? throw Model.Error("目标显示器已断开。");
    private Map Apply(Map item, Map value, string state, bool capture = true, DateTime? deadline = null)
    {
        string id = item.Str("id");
        if (!DesktopInventory.Responds(id))
        {
            var end = DateTime.UtcNow.AddSeconds(WindowReadySeconds);
            if (deadline.HasValue && deadline.Value < end) end = deadline.Value;
            log("等待窗口响应：" + item.Str("title"), false);
            do
            {
                Model.Need(DateTime.UtcNow < end, "等待目标窗口恢复响应超时。");
                if (cancel.WaitHandle.WaitOne(250)) cancel.ThrowIfCancellationRequested();
            } while (!DesktopInventory.Responds(id));
            item = Read(id);
        }
        Decorate(item);
        DesktopInventory.Apply(item, value, state, FindScreen(item.Str("boundaryScreenId")), FindScreen(item.Str("avoidTaskbarScreenId")));
        if (capture) undo[id] = item;
        known.Add(id); pending.Remove(id);
        return Read(item.Str("id"));
    }
    private Map ApplyRestoredWindow(Map item, Map value, string state, bool justLaunchedJianying, DateTime deadline)
    {
        var applied = Apply(item, value, state, deadline: deadline);
        // 剪映主窗口刚出现时可能仍将第一次调整恢复为启动尺寸。
        if (!justLaunchedJianying || Model.Rect(applied.Sub("value")).Size == Model.Rect(value).Size ||
            DateTime.UtcNow.AddSeconds(4) >= deadline) return applied;
        log("等待剪映窗口完成初始化后再调整尺寸。", false);
        if (cancel.WaitHandle.WaitOne(4000)) cancel.ThrowIfCancellationRequested();
        return Apply(Read(item.Str("id")), value, state, capture: false, deadline: deadline);
    }
    private static Map Resolve(Map rule, Map[] items, bool onlyId = false, bool frontBrowser = false, HashSet<string> occupiedFolders = null, Random folderChoice = null, JianyingApp registered = null)
    {
        var matcher = rule.Sub("matcher"); var key = Model.Key(matcher);
        bool assignFolder = occupiedFolders != null && Model.Explorer(matcher) && matcher.Str("folder") != null;
        if (assignFolder) items = items.Where(w => !occupiedFolders.Contains(w.Str("id"))).ToArray();
        var direct = items.FirstOrDefault(x => x.Str("id") == rule.Str("id"));
        var target = rule.Get("launchTarget") as Map;
        if (direct != null && (onlyId || matcher.Str("folder") == null || target?.Get("tabs") != null || Model.Key(direct.Sub("matcher")) == key)) return direct;
        if (onlyId) throw Model.Error("预览窗口已关闭或身份已变化。");
        var matches = items.Where(i => Model.Key(i.Sub("matcher")) == key).ToArray();
        if (matches.Length == 0 && registered != null)
            matches = items.Where(i => SameType(matcher, i.Sub("matcher"), registered) && Model.Same(i.Str("title"), matcher.Str("title"))).ToArray();
        if (matches.Length == 0 && target?.Get("tabs") != null)
            matches = items.Where(i => SameType(matcher, i.Sub("matcher")) && Paths(i).Any(p => Model.Same(p, target.Str("path")))).ToArray();
        if (matches.Length > 1 && assignFolder)
            return folderChoice == null ? matches.FirstOrDefault(w => !Equals(w.Get("minimized"), true)) ?? matches[0] : matches[folderChoice.Next(matches.Length)];
        if (matches.Length > 1 && frontBrowser && Model.Browser(matcher) != null)
            return matches.FirstOrDefault(w => !Equals(w.Get("minimized"), true)) ?? matches[0];
        if (matches.Length > 1) throw Model.Error("存在多个匹配窗口，无法确定目标。");
        return matches.SingleOrDefault();
    }
    private static bool SameType(Map a, Map b, JianyingApp registered = null) =>
        Model.Same(a.Str("class_name"), b.Str("class_name")) &&
        (registered != null ? registered.Matches(b.Str("exe")) : Model.Same(PackagedApp.ExecutableKey(a.Str("exe")), PackagedApp.ExecutableKey(b.Str("exe"))));
    private static string[] Paths(Map r)
    {
        var target = r.Get("launchTarget") as Map;
        return (target?.Get("tabs") as object[])?.Cast<string>().ToArray() ?? new[] { r.Sub("matcher").Str("folder") };
    }
    private Map Launch(Map rule, Map[] before, HashSet<string> launched, HashSet<string> used, DateTime deadline, bool frontBrowser, HashSet<string> occupiedFolders, Random folderChoice, JianyingApp registered)
    {
        var m = rule.Sub("matcher"); bool folder = Model.Explorer(m);
        var target = rule.Get("launchTarget") as Map ?? new Map { { "kind", folder ? "folder" : "app" }, { "path", folder ? m.Str("folder") : m.Str("exe") } };
        Model.Target(target);
        Model.Need(folder == (target.Str("kind") == "folder"), "窗口与启动目标类型不一致。");
        string anchor = (target.Get("tabs") as object[])?.FirstOrDefault() as string ?? target.Str("path");
        string launchKey = target.Str("kind") + ":" + (folder ? target.Str("path") : registered?.Executable ?? PackagedApp.ExecutableKey(target.Str("path")));
        bool issued = folder || !launched.Contains(launchKey);
        if (issued)
        {
            if (registered == null) shell.Open(target);
            else registered.Open();
            launched.Add(launchKey);
        }
        bool retryFolder = issued && folder && !ShellIntegration.NativeTabs && !anchor.StartsWith("::", StringComparison.Ordinal);
        var retryAt = DateTime.UtcNow.AddSeconds(4);
        var end = DateTime.UtcNow.AddSeconds(folder ? 12 : AppLaunchSeconds);
        while (DateTime.UtcNow < end && DateTime.UtcNow < deadline && !cancel.WaitHandle.WaitOne(300))
        {
            var items = Inventory(folder);
            var candidates = registered == null ? items : items.Where(i => !used.Contains(i.Str("id"))).ToArray();
            var exact = Resolve(rule, candidates, frontBrowser: frontBrowser, occupiedFolders: occupiedFolders, folderChoice: folderChoice, registered: registered);
            if (exact != null) return exact;
            var matches = items.Where(i =>
            {
                if (used.Contains(i.Str("id")) || (folder && occupiedFolders.Contains(i.Str("id")))) return false;
                var old = before.FirstOrDefault(o => o.Str("id") == i.Str("id"));
                if (!folder) return old == null && SameType(m, i.Sub("matcher"), registered);
                return SameType(i.Sub("matcher"), m) && Paths(i).Count(p => Model.Same(p, anchor)) > (old == null ? 0 : Paths(old).Count(p => Model.Same(p, anchor)));
            }).ToArray();
            if (matches.Length == 1) return matches[0];
            if (folder && matches.Length > 1) return matches[folderChoice?.Next(matches.Length) ?? 0];
            // 资源管理器可能接受启动请求却没有创建窗口。重新枚举后才允许重试一次。
            if (retryFolder && DateTime.UtcNow >= retryAt && !items.Any(i =>
                Model.Explorer(i.Sub("matcher")) && i.Sub("matcher").Str("folder") == null &&
                !before.Any(o => o.Str("id") == i.Str("id"))))
            {
                retryFolder = false;
                shell.Open(target);
            }
        }
        cancel.ThrowIfCancellationRequested();
        if (folder && !ShellIntegration.NativeTabs) throw Model.Error("资源管理器未显示已保存路径的文件夹窗口。");
        throw Model.Error(folder ? "未能定位目标文件夹，请检查资源管理器的标签合并设置。" : "等待启动超时，仍未找到唯一匹配的应用窗口。");
    }
    private static bool PossiblyTarget(Map rule, Map item, JianyingApp registered)
    {
        if (rule.Str("id") == item.Str("id")) return true;
        var a = rule.Sub("matcher"); var b = item.Sub("matcher");
        if (Model.Key(a) == Model.Key(b)) return true;
        if (!SameType(a, b, registered)) return false;
        return !Model.Explorer(a) || a.Str("folder") == null || b.Str("folder") == null || Paths(rule).Intersect(Paths(item), StringComparer.OrdinalIgnoreCase).Any();
    }
    private Map Batch(object rulesArg, object orderArg, bool open, bool apply, bool close, object explicitClose = null)
    {
        var rules = Model.Entries(rulesArg, true, !open);
        var order = Model.Entries(orderArg, false);
        string operation = Guid.NewGuid().ToString("N").Substring(0, 8);
        Model.Need(rules.Length > 0 || explicitClose != null, "请先选择包含窗口的布局。");
        var ids = new HashSet<string>(rules.Select(r => r.Str("id")));
        // 单窗打开时前端可只传参与窗口的顺序。
        Model.Need(!close || order.All(o => ids.Contains(o.Str("id"))), "顺序包含布局外窗口。");
        var before = Inventory(open && !ShellIntegration.NativeTabs && rules.Any(r => Model.Explorer(r.Sub("matcher")))); var canClose = new HashSet<string>(before.Select(w => w.Str("id")));
        if (explicitClose != null)
        {
            var selected = Model.ArrayOf(explicitClose, 100).Select(x => Model.Text(x, 160)).ToArray();
            Model.Need(selected.Length > 0 && !ids.Overlaps(selected), "待关闭窗口列表无效。"); canClose.IntersectWith(selected);
        }
        var results = new List<Map>(); var bound = new Dictionary<string, string>();
        var blocked = new HashSet<string>(); var used = new HashSet<string>();
        var launched = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var deadline = DateTime.UtcNow.AddSeconds(300);
        var resolved = new Dictionary<string, Map>(); var errors = new Dictionary<string, string>();
        var singleBrowsers = new HashSet<string>(rules.Select(r => Model.Browser(r.Sub("matcher")))
            .Where(b => b != null).GroupBy(b => b).Where(g => g.Count() == 1).Select(g => g.Key));
        bool PreferFront(Map r) => singleBrowsers.Contains(Model.Browser(r.Sub("matcher")));
        var jianying = rules.Any(r => JianyingApp.IsExecutable(r.Sub("matcher").Str("exe"))) ? JianyingApp.ReadRegistration() : null;
        JianyingApp RegisteredFor(Map r)
        {
            var matcher = r.Sub("matcher");
            var target = r.Get("launchTarget") as Map;
            return jianying != null && !Model.Explorer(matcher) && jianying.Matches(matcher.Str("exe")) &&
                (target == null || jianying.Matches(target.Str("path"))) ? jianying : null;
        }
        var occupiedFolders = new HashSet<string>();
        var folderChoice = close ? null : new Random();
        var liveIds = new HashSet<string>(before.Select(w => w.Str("id")));
        // 先保留布局中仍存活的原窗口，再为过期编号分配剩余候选。
        foreach (var rule in rules.OrderByDescending(r => liveIds.Contains(r.Str("id"))))
        {
            try
            {
                var item = Resolve(rule, before, explicitClose != null, PreferFront(rule), occupiedFolders, folderChoice, RegisteredFor(rule));
                resolved[rule.Str("id")] = item;
                if (item != null && Model.Explorer(rule.Sub("matcher"))) occupiedFolders.Add(item.Str("id"));
            }
            catch (InvalidDataException e) { errors[rule.Str("id")] = e.Message; }
        }
        foreach (var rule in rules)
        {
            string id = rule.Str("id"); Map item = null;
            var row = new Map { { "id", id } }; results.Add(row);
            string stage = "匹配窗口";
            bool justLaunchedJianying = false;
            try
            {
                cancel.ThrowIfCancellationRequested();
                if (errors.TryGetValue(id, out string error)) throw Model.Error(error);
                item = resolved[id];
                if (item != null) Model.Need(resolved.Values.Count(x => x != null && x.Str("id") == item.Str("id")) == 1, "多条规则对应同一窗口。");
                if (item == null && open)
                {
                    Model.Need(DateTime.UtcNow < deadline, "本次等待已结束。");
                    var live = Inventory();
                    var registered = RegisteredFor(rule);
                    item = Resolve(rule, live, frontBrowser: PreferFront(rule), occupiedFolders: occupiedFolders, folderChoice: folderChoice, registered: registered);
                    if (item == null)
                    {
                        stage = "启动并定位窗口";
                        item = Launch(rule, live, launched, used, deadline, PreferFront(rule), occupiedFolders, folderChoice, registered);
                        justLaunchedJianying = registered != null;
                    }
                }
                Model.Need(item != null, "匹配的窗口尚未打开或已关闭。");
                if (Model.Explorer(rule.Sub("matcher"))) occupiedFolders.Add(item.Str("id"));
                string liveId = item.Str("id"); row["windowId"] = liveId;
                Model.Need(used.Add(liveId), "另一个规则已使用此窗口。");
                if (open && rule.Get("launchTarget") is Map target && target.Get("tabs") != null)
                {
                    stage = "恢复文件夹标签";
                    shell.Restore(DesktopInventory.Verify(liveId).ToInt64(), target);
                }
                stage = "调整窗口位置";
                if (apply) row["value"] = ApplyRestoredWindow(item, rule.Sub("value"), open ? "normal" : rule.Str("showState"), justLaunchedJianying, deadline).Get("value");
                bound[id] = liveId; row["ok"] = true;
            }
            catch (Exception e) when (!(e is OperationCanceledException))
            {
                string reason = e is InvalidDataException ? e.Message :
                    e is Win32Exception native ? $"{stage}失败：{new Win32Exception(native.NativeErrorCode).Message}（Windows 错误 {native.NativeErrorCode}）。" :
                    $"{stage}失败，请查看错误日志（记录号 {operation}）。";
                row["ok"] = false; row["error"] = reason;
                log($"[{operation}] {stage}失败（{Path.GetFileName(rule.Sub("matcher").Str("exe"))}） {reason} [{e.GetType().Name} 0x{e.HResult:X8}]", true);
                if (item != null) blocked.Add(item.Str("id"));
            }
        }
        log($"[{operation}] 布局结果：成功 {bound.Count}，失败 {rules.Length - bound.Count}。", false);
        var result = new Map { { "success", bound.Count }, { "failed", rules.Length - bound.Count }, { "results", results } };
        if (apply && order.Length != 0) try { DesktopInventory.Reorder(order.Where(o => bound.ContainsKey(o.Str("id"))).Select(o => bound[o.Str("id")])); }
            catch (InvalidDataException e) { result["orderError"] = e.Message; }
        if (!close) return result;
        if (bound.Count == 0 && explicitClose == null) { result["closeSkipped"] = true; return result; }
        var after = Inventory();
        canClose.ExceptWith(bound.Values); canClose.ExceptWith(blocked);
        if (explicitClose == null) foreach (var rule in rules.Where(r => !bound.ContainsKey(r.Str("id"))))
                canClose.ExceptWith(before.Concat(after).Where(w => PossiblyTarget(rule, w, RegisteredFor(rule))).Select(w => w.Str("id")));
        var closeResults = new List<Map>();
        foreach (var w in after.Where(w => canClose.Contains(w.Str("id"))))
        {
            var entry = new Map { { "id", w["id"] }, { "title", w["title"] } };
            closeResults.Add(entry);
            try { entry["state"] = DesktopInventory.CloseWindow(w.Str("id")) ? "pending" : "owned"; }
            catch (InvalidDataException) { entry["state"] = "failed"; }
        }
        var requested = closeResults.Where(e => e.Str("state") == "pending").ToArray();
        var wait = System.Diagnostics.Stopwatch.StartNew();
        do {
            foreach (var entry in requested.Where(e => e.Str("state") == "pending"))
                entry["state"] = DesktopInventory.CloseState(entry.Str("id"));
        } while (requested.Any(e => e.Str("state") == "pending") && wait.ElapsedMilliseconds < 1200 && !cancel.WaitHandle.WaitOne(60));
        result["closeRequested"] = requested.Length;
        result["closeFailed"] = closeResults.Count(e => e.Str("state") == "failed");
        result["closeResults"] = closeResults;
        foreach (var entry in closeResults)
            log("关闭窗口 " + entry.Str("id") + " " + entry.Str("title") + "：" + entry.Str("state"), entry.Str("state") == "failed");
        return result;
    }
    private Map Save(Map patch)
    {
        var previous = store.State;
        var result = store.Update(patch, state =>
        {
            if (!patch.ContainsKey("batchLayouts")) return;
            var old = Model.Rows(previous["batchLayouts"]);
            var layouts = Model.Rows(state["batchLayouts"]);
            if (layouts.Length <= old.Length) return;
            Map[] live = null;
            foreach (var l in layouts.Where(l => !old.Any(o => o.Str("name") == l.Str("name"))))
            {
                var used = new HashSet<string>();
                foreach (var rule in Model.Rows(l["windows"]).Where(r => Model.Explorer(r.Sub("matcher"))))
                {
                    live = live ?? Inventory(true); var w = Resolve(rule, live);
                    Model.Need(w?.Get("launchTarget") != null && used.Add(w.Str("id")), "无法唯一读取资源管理器文件夹，布局未保存。");
                    string id = rule.Str("id"); rule["id"] = w["id"]; rule["matcher"] = w["matcher"]; rule["launchTarget"] = w["launchTarget"];
                    foreach (var o in Model.Rows(l.Get("windowOrder") ?? new object[0]).Where(o => o.Str("id") == id)) { o["id"] = w["id"]; o["matcher"] = w["matcher"]; }
                    foreach (var b in Model.Rows(l.Get("taskbarItems") ?? new object[0], 512).Where(b => b.Str("id") == id)) b["id"] = w["id"];
                }
            }
        });
        if (patch.ContainsKey("activeRules") || patch.ContainsKey("activeLayoutId") || patch.ContainsKey("autoEnabled")) ResetObservation();
        return result;
    }
    private void ResetObservation()
    {
        known.Clear(); pending.Clear(); baseline = false;
        if ((bool)store.State["autoEnabled"]) { known.UnionWith(Inventory().Select(w => w.Str("id"))); baseline = true; }
    }
    internal void Tick()
    {
        if (!(bool)store.State["autoEnabled"] || store.Error != "") return;
        var items = Inventory(); var now = DateTime.UtcNow;
        if (!baseline) { known.UnionWith(items.Select(w => w.Str("id"))); baseline = true; return; }
        var liveIds = new HashSet<string>(items.Select(w => w.Str("id")));
        known.IntersectWith(liveIds);
        foreach (var id in pending.Keys.Where(k => !liveIds.Contains(k)).ToArray()) pending.Remove(id);
        var rules = Model.Rows(store.State["activeRules"]);
        foreach (var item in items)
        {
            var id = item.Str("id"); var key = Model.Key(item.Sub("matcher"));
            if (known.Add(id)) pending[id] = new Pending { Key = key, First = now, Stable = now };
            if (!pending.TryGetValue(id, out var p)) continue;
            if (key != p.Key) { p.Key = key; p.Stable = now; }
            if ((now - p.Stable).TotalSeconds < 0.6) continue;
            var matches = rules.Where(r => Model.Key(r.Sub("matcher")) == key).ToArray();
            if (matches.Length == 0 && (now - p.First).TotalSeconds < 30) continue;
            if (matches.Length == 1 && (now - p.First).TotalSeconds < WindowReadySeconds)
            {
                // 窗口未就绪时留给下一轮观察，其他新窗口仍能在本轮处理。
                try { if (!DesktopInventory.Responds(id)) continue; }
                catch (InvalidDataException) { pending.Remove(id); continue; }
            }
            pending.Remove(id); if (matches.Length == 0) continue;
            try
            {
                Model.Need(matches.Length == 1 && items.Count(w => Model.Key(w.Sub("matcher")) == key) == 1, "新窗口存在多个匹配，已跳过。");
                Apply(item, matches[0].Sub("value"), null, deadline: now); processed++; lastError = "";
            }
            catch (Exception e) { lastError = e is InvalidDataException ? e.Message : "自动布局失败。"; failed++; log(lastError, true); }
        }
    }
    private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    private static string StartupCommand => "\"" + Application.ExecutablePath + "\" --startup";
    internal object Call(string method, object[] a)
    {
        switch (method)
        {
            case "bootstrap":
            case "status":
            case "list_windows":
                return new
                {
                    version = Program.Version,
                    windows = Inventory().Select(Decorate).ToArray(),
                    screens = shell.Screens(),
                    state = store.State,
                    storageError = store.Error,
                    autoStatus = new { running = (bool)store.State["autoEnabled"], processed, failed, lastError }
                };
            case "save_state": return Save(Model.Obj(a[0]));
            case "set_auto": return Save(new Map { { "autoEnabled", Model.Bool(a[0]) }, { "activeRules", a[1] } });
            case "read_window": return Read((string)a[0]);
            case "set_boundary":
            case "set_taskbar_avoidance":
                {
                    var item = Read((string)a[0]); var id = item.Str("id"); var s = (string)a[1]; FindScreen(s);
                    if (method == "set_boundary") { boundaries[id] = s; if (s != null && avoidance.TryGetValue(id, out var avoid) && avoid != null) avoidance[id] = s; }
                    else avoidance[id] = s == null ? null : (item.Str("boundaryScreenId") ?? s);
                    return Decorate(item);
                }
            case "apply_window": { var v = Model.Obj(a[1]); return Apply(Read((string)a[0]), v, v.Str("showState")); }
            case "undo_window":
                {
                    string id = (string)a[0]; Model.Need(undo.TryGetValue(id, out var old), "没有可恢复的操作。");
                    var state = (bool)old["minimized"] ? ((bool)old["restoreMaximized"] ? "minimizedMaximized" : "minimized") : (bool)old["maximized"] ? "maximized" : "normal";
                    var item = Apply(Read(id), old.Sub("normalValue"), state, false); undo.Remove(id); return Decorate(item);
                }
            case "arrange": return Batch(a[0], new object[0], false, true, false);
            case "open_windows": return Batch(a[0], a[2], true, Model.Bool(a[1]), false);
            case "apply_preview_and_close": return Batch(a[0], a[1], false, true, true, a[2] ?? throw Model.Error("待关闭列表无效。"));
            case "apply_layout_and_close": return Batch(a[0], a[1], Model.Bool(a[2]), true, true);
            case "reorder":
                {
                    var items = Inventory();
                    return DesktopInventory.Reorder(Model.Entries(a[0], false).Select(o => Resolve(o, items)?.Str("id") ?? throw Model.Error("顺序中的窗口已关闭。")));
                }
            case "apply_taskbar_order": return shell.Order((string)a[0], a[1], a[2]);
            case "run_startup_layout":
                {
                    if (startupDone) return null; startupDone = true;
                    var state = store.State;
                    if (!(bool)state["startupLayoutEnabled"] || state["activeLayoutId"] == null) return null;
                    return Batch(state["activeRules"], state["activeOrder"], true, true, false);
                }
            case "startup_status": using (var key = Registry.CurrentUser.OpenSubKey(RunKey)) return !isolated && Model.Same(key?.GetValue("WindowSettings") as string, StartupCommand);
            case "set_startup":
                {
                    Model.Need(!isolated, "隔离测试不修改开机启动。"); bool enable = Model.Bool(a[0]);
                    using (var key = Registry.CurrentUser.CreateSubKey(RunKey)) { if (enable) key.SetValue("WindowSettings", StartupCommand); else key.DeleteValue("WindowSettings", false); }
                    return enable;
                }
            case "log_client_error": log("界面报告操作异常。", true); return null;
            default: throw Model.Error("未知操作。");
        }
    }
    public void Dispose() => shell.Dispose();
}
