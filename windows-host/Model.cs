using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;
using Map = System.Collections.Generic.Dictionary<string, object>;

internal static class Model
{
    internal static JavaScriptSerializer Json() => new JavaScriptSerializer { MaxJsonLength = 4194304, RecursionLimit = 64 };
    internal static Map Obj(object value) => value as Map ?? throw Error("记录格式无效。");
    internal static void Fields(Map record, params string[] allowed) => Need(record.Keys.All(allowed.Contains), "记录包含未知字段。");
    internal static object Get(this Map value, string key) => value.TryGetValue(key, out var result) ? result : null;
    internal static string Str(this Map value, string key) => value.Get(key) as string;
    internal static Map Sub(this Map value, string key) => Obj(value.Get(key));
    internal static object[] ArrayOf(object value, int limit = 512)
    {
        if (!(value is object[] array) || array.Length > limit) throw Error("列表格式或数量无效。");
        return array;
    }
    internal static Map[] Rows(object value, int limit = 100) => ArrayOf(value, limit).Select(Obj).ToArray();
    internal static InvalidDataException Error(string message) => new InvalidDataException(message);
    internal static void Need(bool valid, string message) { if (!valid) throw Error(message); }
    internal static string Text(object value, int max, bool empty = false)
    {
        var text = value as string;
        Need(text != null && text.Length <= max && (empty || !string.IsNullOrWhiteSpace(text)) && !text.Any(char.IsControl), "名称或文本格式无效。");
        return text;
    }
    internal static bool Bool(object value) => value is bool b ? b : throw Error("开关值无效。");
    internal static double Number(object value, double min, double max)
    {
        Need(value is int || value is long || value is double || value is decimal, "位置或尺寸需要数值。");
        double n = Convert.ToDouble(value);
        Need(n >= min && n <= max, "位置或尺寸超出允许范围。");
        return n;
    }
    internal static Rectangle Rect(Map v) => new Rectangle(
        Pixel(v, "x", int.MinValue, int.MaxValue), Pixel(v, "y", int.MinValue, int.MaxValue),
        Pixel(v, "width", 1, 65535), Pixel(v, "height", 1, 65535));
    private static int Pixel(Map v, string key, int low, int high) => checked((int)Math.Floor(Number(v.Get(key), low, high) + 0.5));
    internal static Map Geometry(Rectangle r) => new Map { { "x", r.X }, { "y", r.Y }, { "width", r.Width }, { "height", r.Height } };
    internal static bool Same(string a, string b) => string.Equals(a, b, StringComparison.OrdinalIgnoreCase);
    internal static bool Explorer(Map matcher) => matcher.Str("class_name") == "CabinetWClass" || matcher.Str("class_name") == "ExploreWClass";
    private static readonly Dictionary<string, string> Browsers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase) {
        {"msedge.exe","Microsoft Edge"},{"chrome.exe","Google Chrome"},{"brave.exe","Brave"},{"vivaldi.exe","Vivaldi"},
        {"opera.exe","Opera"},{"firefox.exe","Mozilla Firefox"},{"floorp.exe","Floorp"} };
    internal static string Browser(Map m)
    {
        var exe = Path.GetFileName(m.Str("exe"));
        if (exe == null || !Browsers.TryGetValue(exe, out var label)) return null;
        return Same(m.Str("class_name"), label == "Mozilla Firefox" || label == "Floorp" ? "MozillaWindowClass" : "Chrome_WidgetWin_1") ? label : null;
    }
    internal static string Key(Map m)
    {
        var browser = Browser(m);
        return browser ?? (PackagedApp.ExecutableKey(m.Str("exe")) + "|" + m.Str("class_name")).ToUpperInvariant() + "|" + (m.Str("folder")?.Replace('/', '\\').ToUpperInvariant() ?? m.Str("title"));
    }
    private static readonly string[] Locations = {"::{679f85cb-0220-4080-b29b-5540cc05aab6}","::{f874310e-b6b7-47dc-bc84-b9e6b38f5903}",
        "::{20d04fe0-3aea-1069-a2d8-08002b30309d}","::{f02c1a0d-be21-4350-88b0-7367fc96ef3c}","::{208d2c60-3aea-1069-a2d7-08002b30309d}"};
    internal static string Location(object input, bool folder)
    {
        string path = Text(input, 32767);
        string shell = path.StartsWith("shell:", StringComparison.OrdinalIgnoreCase) ? path.Substring(6) : path;
        if (folder && Locations.Contains(shell, StringComparer.OrdinalIgnoreCase)) return shell.ToLowerInvariant();
        Need(!path.Contains('"') && System.Text.RegularExpressions.Regex.IsMatch(path, @"^(?:[a-zA-Z]:[\\/]|\\\\[^\\/?\.][^\\/]*[\\/][^\\/]+)") &&
            (folder || Same(Path.GetExtension(path), ".exe")), "请选择完整的程序或文件夹路径。");
        return path;
    }
    internal static Map Target(Map target)
    {
        Fields(target, "kind", "path", "tabs", "activeTab");
        string kind = target.Str("kind");
        Need(kind == "app" || kind == "folder", "打开目标类型无效。");
        target["path"] = Location(target.Get("path"), kind == "folder");
        if (target.ContainsKey("tabs") || target.ContainsKey("activeTab"))
        {
            var tabs = ArrayOf(target.Get("tabs"), 40).Select(x => Location(x, true)).ToArray();
            Need(kind == "folder" && target.Get("activeTab") is int && (int)target["activeTab"] >= 0 && (int)target["activeTab"] < tabs.Length &&
                Same(tabs[(int)target["activeTab"]], target.Str("path")), "文件夹标签与当前路径不一致。");
            target["tabs"] = tabs;
        }
        return target;
    }
    internal static void Matcher(Map m)
    {
        Fields(m, "exe", "class_name", "title", "folder");
        Text(m.Get("exe"), 32767); Text(m.Get("class_name"), 256);
        m["title"] = Browser(m) ?? Text(m.Get("title"), 2048);
        if (m.ContainsKey("folder")) m["folder"] = Location(m["folder"], true);
    }
    internal static Map[] Entries(object input, bool rules, bool allowState = false)
    {
        var rows = Rows(input);
        var ids = new HashSet<string>();
        foreach (var row in rows)
        {
            if (rules) Fields(row, "id", "matcher", "value", "launchTarget", "presetName", "presetId", "showState");
            else Fields(row, "id", "matcher");
            Need(ids.Add(Text(row.Get("id"), 160)), "窗口编号重复。");
            Matcher(row.Sub("matcher"));
            if (!rules) continue;
            Fields(row.Sub("value"), "x", "y", "width", "height"); Rect(row.Sub("value"));
            if (row.ContainsKey("presetId")) Text(row["presetId"], 80, true);
            if (row.ContainsKey("presetName")) Text(row["presetName"], 100, true);
            if (row.ContainsKey("launchTarget")) Target(row.Sub("launchTarget"));
            if (row.ContainsKey("showState")) Need(allowState && new[] { "normal", "maximized", "minimized", "minimizedMaximized" }.Contains(row.Str("showState")), "窗口显示状态无效。");
        }
        return rows;
    }
    internal static void WriteAtomic(string path, string contents)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var stream = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                byte[] bytes = new UTF8Encoding(false).GetBytes(contents); stream.Write(bytes, 0, bytes.Length); stream.Flush(true);
            }
            if (File.Exists(path)) File.Replace(temp, path, null); else File.Move(temp, path);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }
}

internal sealed class SettingsStore
{
    private readonly string path;
    internal Map State { get; private set; }
    internal string Error { get; private set; } = "";
    private static Map Defaults() => new Map {{"presets",new object[0]},{"displayUnit","px"},{"batchLayouts",new object[0]},
        {"activeRules",new object[0]},{"autoEnabled",false},{"closeOtherWindows",false},{"activeOrder",new object[0]},{"startupLayoutEnabled",false},{"theme","system"},{"activeLayoutId",null}};
    internal SettingsStore(string root)
    {
        path = Path.Combine(root, "settings.json"); State = Defaults();
        if (!File.Exists(path)) return;
        try
        {
            Model.Need(new FileInfo(path).Length <= 2097152, "配置文件过大。");
            var doc = Model.Obj(Model.Json().DeserializeObject(File.ReadAllText(path, new UTF8Encoding(false, true))));
            Model.Fields(doc, "version", "state");
            int version = (int)doc["version"];
            Model.Need(version >= 1 && version <= 5, "配置版本无效。");
            var state = doc.Sub("state");
            foreach (var k in new[] { "activeOrder", "theme", "activeLayoutId", "closeOtherWindows" }) if (!state.ContainsKey(k)) state[k] = State[k];
            if (version < 5)
            {
                var legacy = state.Get("startupLayout");
                if (legacy != null)
                {
                    var layout = Model.Obj(legacy);
                    Model.Fields(layout, "name", "windows", "windowOrder");
                    Model.Text(layout.Get("name"), 60);
                    Model.Need(Model.Entries(layout.Get("windows"), true).Length > 0, "启动布局为空。");
                    Model.Entries(layout.Get("windowOrder") ?? new object[0], false);
                }
                state.Remove("startupLayout");
                state["startupLayoutEnabled"] = legacy != null;
            }
            Validate(state, version); State = state;
        }
        catch { Error = "配置读取失败。请备份并修复原配置后重新启动。"; }
    }
    internal Map Update(Map patch, Action<Map> prepare = null)
    {
        Model.Need(Error == "", Error);
        var json = Model.Json();
        var candidate = Model.Obj(json.DeserializeObject(json.Serialize(State)));
        foreach (var kv in patch) { Model.Need(candidate.ContainsKey(kv.Key), "配置字段无效。"); candidate[kv.Key] = kv.Value; }
        Validate(candidate, 5);
        if (prepare != null) { prepare(candidate); Validate(candidate, 5); }
        var output = json.Serialize(new { version = 5, state = candidate });
        Model.Need(Encoding.UTF8.GetByteCount(output) <= 2097152, "配置过大。");
        Model.WriteAtomic(path, output); State = candidate; return State;
    }
    private static void Validate(Map state, int version)
    {
        Model.Need(new HashSet<string>(Defaults().Keys).SetEquals(state.Keys), "配置字段不完整。");
        Model.Bool(state["autoEnabled"]);
        Model.Bool(state["closeOtherWindows"]);
        Model.Need(new[] { "system", "light", "dark" }.Contains(state.Str("theme")) && new[] { "px", "percent" }.Contains(state.Str("displayUnit")), "主题或单位无效。");
        var presets = Model.Rows(state["presets"], version == 1 ? 40 : 400);
        var presetIds = new HashSet<string>(); var owners = new List<string>();
        foreach (var p in presets)
        {
            Model.Fields(p, "id", "name", "unit", "x", "y", "width", "height", "owner");
            Model.Need(presetIds.Add(Model.Text(p.Get("id"), 80)), "预设编号重复。");
            if (version == 1) p["owner"] = null;
            Model.Need(p.ContainsKey("owner"), "预设缺少归属。");
            if (p["owner"] != null) Model.Matcher(p.Sub("owner"));
            owners.Add(p["owner"] == null ? "" : Model.Key(p.Sub("owner")));
            if (version < 3 && string.IsNullOrEmpty(p.Str("name"))) p["name"] = "未命名预设";
            Model.Text(p.Get("name"), 30);
            Model.Need(new[] { "px", "percent" }.Contains(p.Str("unit")), "预设单位无效。");
            foreach (var axis in new[] { "x", "y" }) if (p.Get(axis) != null) Model.Number(p[axis], int.MinValue, int.MaxValue);
            foreach (var size in new[] { "width", "height" }) Model.Need(Model.Number(p.Get(size), p.Str("unit") == "px" ? 1 : 0, p.Str("unit") == "px" ? 65535 : 100000) > 0, "预设尺寸无效。");
        }
        Model.Need(owners.GroupBy(x => x).All(g => g.Count() <= 40), "同一窗口的预设过多。");
        var layouts = Model.Rows(state["batchLayouts"], 40);
        foreach (var layout in layouts)
        {
            Model.Fields(layout, "id", "name", "windows", "windowOrder", "showTaskbar", "taskbarItems");
            Model.Text(layout.Get("name"), 60);
            if (layout.ContainsKey("id")) Model.Text(layout["id"], 80);
            var ids = Model.Entries(layout.Get("windows"), true).Select(r => r.Str("id")).ToList();
            if (layout.ContainsKey("windowOrder")) Model.Entries(layout["windowOrder"], false);
            if (layout.ContainsKey("showTaskbar")) Model.Bool(layout["showTaskbar"]);
            var seen = new HashSet<string>();
            foreach (var b in Model.Rows(layout.Get("taskbarItems") ?? new object[0], 512))
            {
                Model.Fields(b, "id", "screenId", "title");
                Model.Text(b.Get("title"), 512); Model.Text(b.Get("screenId"), 256);
                Model.Need(ids.Contains(b.Str("id")) && seen.Add(b.Str("screenId") + "|" + b.Str("id")), "任务栏条目无效。");
            }
        }
        var active = Model.Entries(state["activeRules"], true); Model.Entries(state["activeOrder"], false);
        if (version < 4 && (bool)state["autoEnabled"] && active.Length > 0)
        {
            var json = Model.Json(); var matches = layouts.Where(x => json.Serialize(x["windows"]) == json.Serialize(active)).ToArray();
            if (matches.Length > 1) matches = matches.Where(x => json.Serialize(x.Get("windowOrder") ?? new object[0]) == json.Serialize(state["activeOrder"])).ToArray();
            if (matches.Length == 1) { var match = matches[0]; if (match.Str("id") == null || layouts.Count(x => x.Str("id") == match.Str("id")) != 1) match["id"] = Guid.NewGuid().ToString(); state["activeLayoutId"] = match["id"]; }
            else state["autoEnabled"] = false;
        }
        if (state["activeLayoutId"] != null)
        {
            var id = Model.Text(state["activeLayoutId"], 80); var selected = layouts.Single(x => x.Str("id") == id);
            state["activeRules"] = selected["windows"]; state["activeOrder"] = selected.Get("windowOrder") ?? new object[0];
        }
        Model.Bool(state["startupLayoutEnabled"]);
    }
}
