using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Map = System.Collections.Generic.Dictionary<string, object>;

internal static class DesktopInventory
{
    internal const string HostProperty = "WindowSettings.HostWindow.8dd3a93b-21aa-4b0e-a3da-153260bafea4";
    private static readonly Dictionary<IntPtr, string> identities = new Dictionary<IntPtr, string>();
    private sealed class IconEntry { internal string Url, Background; internal DateTime Expires; }
    private static readonly Dictionary<string, IconEntry> icons = new Dictionary<string, IconEntry>();
    private static readonly uint ownPid = (uint)Process.GetCurrentProcess().Id;
    private static readonly EventProc onDestroy = Destroyed;
    private static IntPtr hook;
    private static void Destroyed(IntPtr h, uint e, IntPtr w, int obj, int child, uint thread, uint time)
    { if (obj == 0 && child == 0) lock (identities) identities.Remove(w); }
    internal static void StartWatching() { hook = SetWinEventHook(0x8001, 0x8001, IntPtr.Zero, onDestroy, 0, 0, 2); Model.Need(hook != IntPtr.Zero, "无法监听窗口生命周期。"); }
    internal static void StopWatching() { if (hook != IntPtr.Zero) UnhookWinEvent(hook); }
    internal static Map[] Screens() => Screen.AllScreens.OrderByDescending(s => s.Primary).ThenBy(s => s.Bounds.X).ThenBy(s => s.Bounds.Y)
        .Select((s, i) =>
        {
            var d = Model.Geometry(s.Bounds); d["id"] = s.DeviceName; d["name"] = s.Primary ? "主屏" : "副屏 " + i;
            d["primary"] = s.Primary; d["work"] = Model.Geometry(s.WorkingArea); return d;
        }).ToArray();
    private static string Class(IntPtr h) { var b = new StringBuilder(257); GetClassName(h, b, b.Capacity); return b.ToString(); }
    private static string Title(IntPtr h) { var b = new StringBuilder(Math.Min(GetWindowTextLength(h), 32767) + 1); GetWindowText(h, b, b.Capacity); return b.ToString(); }
    private static bool Eligible(IntPtr h, string cls)
    {
        int ex = GetWindowLong(h, -20);
        return IsWindowVisible(h) && GetProp(h, HostProperty) == IntPtr.Zero && ((ex & 0x80) == 0 || (ex & 0x40000) != 0)
            && cls != "Progman" && cls != "WorkerW" && cls != "Shell_TrayWnd" && cls != "Shell_SecondaryTrayWnd" && cls != "DV2ControlHost"
            && cls != "Windows.Internal.Shell.TabProxyWindow" && !(DwmGetWindowAttribute(h, 14, out int cloak, 4) == 0 && cloak != 0);
    }
    private static string Identify(IntPtr h, out string exe, out string cls)
    {
        exe = null; cls = Class(h);
        if (!Eligible(h, cls)) return null;
        GetWindowThreadProcessId(h, out uint pid); if (pid == 0 || pid == ownPid) return null;
        var process = OpenProcess(0x1000, false, pid); if (process == IntPtr.Zero) return null;
        try
        {
            var b = new StringBuilder(32768); int length = b.Capacity;
            if (!QueryFullProcessImageName(process, 0, b, ref length) || !GetProcessTimes(process, out long created, out _, out _, out _)) return null;
            exe = b.ToString(); string prefix = $"{h.ToInt64():x}:{pid}:{created:x}:{cls.GetHashCode():x}:";
            lock (identities)
            {
                if (!identities.TryGetValue(h, out string id) || !id.StartsWith(prefix, StringComparison.Ordinal))
                    identities[h] = id = prefix + Guid.NewGuid().ToString("N").Substring(0, 12);
                return id;
            }
        }
        finally { CloseHandle(process); }
    }
    internal static IntPtr Verify(string id)
    {
        Model.Need(id != null && long.TryParse(id.Split(':')[0], System.Globalization.NumberStyles.HexNumber, null, out _), "窗口编号无效。");
        var h = new IntPtr(Convert.ToInt64(id.Split(':')[0], 16));
        Model.Need(Identify(h, out _, out _) == id, "窗口已关闭或身份已变化，请刷新后重试。"); return h;
    }
    internal static Map[] Windows(Dictionary<long, Map> folders)
    {
        var result = new List<Map>();
        EnumWindows((h, _) =>
        {
            var id = Identify(h, out var exe, out var cls);
            if (id == null) return true;
            var title = Title(h);
            if (string.IsNullOrWhiteSpace(title) || (cls == "ConsoleWindowClass" && new[] { "窗位", "窗阵", "窗口设置" }.Contains(title))) return true;
            if (!GetWindowRect(h, out Rect rect) || !Placement(h, out var p)) return true;
            var normal = Normal(h, p); bool min = IsIconic(h), max = IsZoomed(h);
            var r = min ? normal : rect.Rectangle;
            if (r.Width <= 0 || r.Height <= 0) return true;
            var m = new Map { { "exe", exe }, { "class_name", cls }, { "title", title } };
            var icon = WindowIcon(h, id, exe);
            var w = new Map{{"id",id},{"title",title},{"app",Path.GetFileNameWithoutExtension(exe)},{"process",Path.GetFileName(exe)},
                {"icon","window"},{"iconUrl",icon.Url},{"iconBackground",icon.Background},{"color","blue"},{"matcher",m},{"value",Model.Geometry(r)},{"canResize",Resizable(h,r,min||max)},
                {"minimized",min},{"maximized",max},{"normalValue",Model.Geometry(normal)},{"restoreMaximized",min && (p.Flags&2)!=0}};
            if (Model.Explorer(m))
            {
                if (!folders.TryGetValue(h.ToInt64(), out Map target) && !ShellIntegration.NativeTabs) target = Address(h);
                if (target != null) { w["launchTarget"] = target; m["folder"] = target["path"]; }
                else w["folderError"] = "未能完整读取此资源管理器窗口的文件夹。";
            }
            else w["launchTarget"] = new Map { { "kind", "app" }, { "path", exe } };
            result.Add(w); return true;
        }, IntPtr.Zero);
        return result.ToArray();
    }
    private static IconEntry WindowIcon(IntPtr hwnd, string id, string exe)
    {
        if (icons.TryGetValue(id, out var cached) && DateTime.UtcNow < cached.Expires) return cached;
        var entry = new IconEntry { Expires = DateTime.UtcNow.AddSeconds(10), Background = "light" };
        try
        {
            IntPtr borrowed = IntPtr.Zero;
            foreach (int kind in new[] { 2, 0, 1 })
            {
                if (SendMessageTimeout(hwnd, 0x7f, new IntPtr(kind), IntPtr.Zero, 0x22, 50, out borrowed) != IntPtr.Zero && borrowed != IntPtr.Zero) break;
            }
            using (var icon = borrowed == IntPtr.Zero ? Icon.ExtractAssociatedIcon(exe) : (Icon)Icon.FromHandle(borrowed).Clone())
            using (var bitmap = icon.ToBitmap())
            using (var bmp = new Bitmap(bitmap, new Size(32, 32)))
            using (var output = new MemoryStream())
            {
                bmp.Save(output, ImageFormat.Png); entry.Url = "data:image/png;base64," + Convert.ToBase64String(output.ToArray());
                int clear = 0; double weight = 0, bright = 0, luma = 0, chroma = 0;
                for (int y = 0; y < 32; y++) for (int x = 0; x < 32; x++)
                    {
                        var c = bmp.GetPixel(x, y); if (c.A <= 32) clear++;
                        double alpha = c.A / 255.0, light = 0.2126 * Linear(c.R) + 0.7152 * Linear(c.G) + 0.0722 * Linear(c.B);
                        weight += alpha; luma += alpha * light; if (light >= 0.6) bright += alpha;
                        chroma += alpha * (Math.Max(c.R, Math.Max(c.G, c.B)) - Math.Min(c.R, Math.Min(c.G, c.B))) / 255.0;
                    }
                if (weight >= 8 && weight <= 716.8 && clear >= 308 && luma / weight >= 0.72 && bright / weight >= 0.8 && chroma / weight <= 0.08) entry.Background = "dark";
            }
        }
        catch (ArgumentException) { }
        catch (ExternalException) { }
        catch (FileNotFoundException) { }
        catch (NullReferenceException) { }
        if (icons.Count >= 256) icons.Clear(); return icons[id] = entry;
    }
    private static double Linear(byte b) { double v = b / 255.0; return v <= 0.04045 ? v / 12.92 : Math.Pow((v + 0.055) / 1.055, 2.4); }
    private static Map Address(IntPtr h)
    {
        var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        EnumChildWindows(h, (c, _) =>
        {
            if (Class(c) == "ToolbarWindow32" && IsWindowVisible(c) && Class(GetParent(c)) == "Breadcrumb Parent")
            {
                var t = Title(c); int split = t.IndexOf(": ", StringComparison.Ordinal); if (split < 0) split = t.IndexOf('：');
                if (split >= 0) try { paths.Add(Model.Location(t.Substring(split + 1).Trim(), true)); } catch (InvalidDataException) { }
            }
            return true;
        }, IntPtr.Zero);
        return paths.Count == 1 ? new Map { { "kind", "folder" }, { "path", paths.First() } } : null;
    }
    private static bool Placement(IntPtr h, out WindowPlacement p)
    { p = new WindowPlacement { Length = Marshal.SizeOf<WindowPlacement>() }; return GetWindowPlacement(h, ref p); }
    private static Rectangle Normal(IntPtr h, WindowPlacement p)
    {
        var s = Screen.FromHandle(h); var r = p.Normal.Rectangle;
        if ((GetWindowLong(h, -20) & 0x80) == 0) r.Offset(s.WorkingArea.X - s.Bounds.X, s.WorkingArea.Y - s.Bounds.Y);
        return r;
    }
    private static bool Resizable(IntPtr h, Rectangle r, bool hidden)
    {
        bool fallback = (GetWindowLong(h, -16) & 0x40000) != 0;
        if (Tracking(h, 35, out var sizes) && sizes.Min.X > 0 && sizes.Min.Y > 0 && sizes.Min == sizes.Max) return false;
        if (hidden) return fallback;
        foreach (var pt in new[] { new Point(r.Left + 2, r.Top + 2), new Point(r.Right - 3, r.Bottom - 3), new Point(r.Left, r.Top + r.Height / 2), new Point(r.Right - 1, r.Top + r.Height / 2), new Point(r.Left + r.Width / 2, r.Bottom - 1), new Point(r.Left + r.Width / 2, r.Top) })
        {
            if (pt.X < short.MinValue || pt.X > short.MaxValue || pt.Y < short.MinValue || pt.Y > short.MaxValue) return fallback;
            if (SendMessageTimeout(h, 0x84, IntPtr.Zero, new IntPtr((pt.X & 65535) | (pt.Y << 16)), 0x22, 35, out var edge) == IntPtr.Zero) return fallback;
            if (edge.ToInt64() == 4 || (edge.ToInt64() >= 10 && edge.ToInt64() <= 17)) return true;
        }
        return false;
    }
    private static Rectangle Contain(Rectangle r, Rectangle bounds)
    {
        r.Width = Math.Min(r.Width, bounds.Width); r.Height = Math.Min(r.Height, bounds.Height);
        r.X = Math.Max(bounds.X, Math.Min(bounds.Right - r.Width, r.X)); r.Y = Math.Max(bounds.Y, Math.Min(bounds.Bottom - r.Height, r.Y)); return r;
    }
    private static Rectangle Constrain(Rectangle r, Screen boundary, Screen avoid)
    {
        if (boundary != null) r = Contain(r, boundary.Bounds);
        else
        {
            var b = Screen.FromRectangle(r).WorkingArea;
            int grabX = Math.Min(64, Math.Min(r.Width, b.Width)), grabY = Math.Min(32, Math.Min(r.Height, b.Height));
            r.X = Math.Max(b.X + grabX - r.Width, Math.Min(r.X, b.Right - grabX)); r.Y = Math.Max(b.Y, Math.Min(r.Y, b.Bottom - grabY));
        }
        if (avoid != null)
        {
            var w = avoid.WorkingArea; var b = avoid.Bounds;
            if (w.Width < b.Width) r.Width = Math.Min(r.Width, w.Width);
            if (w.Height < b.Height) r.Height = Math.Min(r.Height, w.Height);
            if (w.Left > b.Left) r.X = Math.Max(r.X, w.Left); if (w.Right < b.Right) r.X = Math.Min(r.X, w.Right - r.Width);
            if (w.Top > b.Top) r.Y = Math.Max(r.Y, w.Top); if (w.Bottom < b.Bottom) r.Y = Math.Min(r.Y, w.Bottom - r.Height);
        }
        return r;
    }
    internal static bool Responds(string id)
    {
        var h = Verify(id);
        if (IsHungAppWindow(h)) return false;
        // WM_NULL 只探测消息循环。若系统拒绝跨权限探测，交由实际布局操作报告结果。
        return SendMessageTimeout(h, 0, IntPtr.Zero, IntPtr.Zero, 0x22, 150, out _) != IntPtr.Zero ||
               Marshal.GetLastWin32Error() == 5;
    }
    internal static void Apply(Map item, Map value, string state, Screen boundary, Screen avoid)
    {
        var id = item.Str("id"); var h = Verify(id);
        Model.Need(!IsHungAppWindow(h), "目标窗口暂时无响应。");
        var requested = Model.Rect(value);
        if (!Model.Bool(item["canResize"])) requested.Size = Model.Rect(item.Sub("normalValue")).Size;
        var r = Constrain(requested, boundary, avoid);
        var tracked = r;
        if (Tracking(h, 300, out var limits))
        {
            tracked.Width = Track(r.Width, limits.Min.X, limits.Max.X); tracked.Height = Track(r.Height, limits.Min.Y, limits.Max.Y);
        }
        if (!Model.Bool(item["canResize"])) tracked.Size = requested.Size;
        r = Constrain(tracked, boundary, avoid);
        Model.Need(r.Size == tracked.Size, "目标程序的最小尺寸超出所选边界，窗口未移动。");
        if (state == null) state = IsIconic(h) ? "minimized" : "normal";
        Model.Need(new[] { "normal", "minimized", "maximized", "minimizedMaximized" }.Contains(state), "窗口状态无效。");
        bool min = state.StartsWith("minimized", StringComparison.Ordinal); bool max = state == "maximized";
        bool place = min || max || IsIconic(h) || IsZoomed(h);
        if (place)
        {
            Model.Need(Placement(h, out var p), "无法读取窗口状态。");
            p.Flags = 4 | (state == "minimizedMaximized" ? 2 : 0); p.ShowCommand = min ? (state == "minimizedMaximized" ? 2 : 7) : max ? 3 : 4;
            var normal = r; var s = Screen.FromRectangle(r);
            if ((GetWindowLong(h, -20) & 0x80) == 0) normal.Offset(s.Bounds.X - s.WorkingArea.X, s.Bounds.Y - s.WorkingArea.Y);
            p.Normal = new Rect(normal);
            Model.Need(SetWindowPlacement(Verify(id), ref p), "Windows 拒绝切换窗口状态。");
        }
        else Model.Need(SetWindowPos(Verify(id), IntPtr.Zero, r.X, r.Y, r.Width, r.Height, 0x4214), "Windows 拒绝设置窗口位置。");
        // 应用自己的尺寸限制后，再检查实际边界。
        for (int i = 0; i < 40; i++)
        {
            Thread.Sleep(40); Verify(id);
            if (IsIconic(h) != min || IsZoomed(h) != max || !Placement(h, out var now) || !GetWindowRect(h, out Rect actual)) continue;
            var measured = place ? Normal(h, now) : actual.Rectangle;
            if (min && (state == "minimizedMaximized") != ((now.Flags & 2) != 0)) continue;
            if (measured == r) return;
            if (!place && i >= 4 && measured.Location == r.Location && measured.Size != r.Size && measured == Constrain(measured, boundary, avoid)) return;
            if (!place && i == 8 && measured.Size != r.Size)
            {
                var corrected = Constrain(new Rectangle(r.Location, measured.Size), boundary, avoid);
                if (corrected.Size == measured.Size) { r = corrected; SetWindowPos(Verify(id), IntPtr.Zero, r.X, r.Y, r.Width, r.Height, 0x4214); }
            }
        }
        throw Model.Error("窗口未按预览完成调整，请检查目标程序的权限和尺寸限制。");
    }
    internal static int Reorder(IEnumerable<string> ids)
    {
        var order = ids.Reverse().ToArray();
        Model.Need(order.Distinct().Count() == order.Length, "窗口顺序存在重复。");
        var handles = order.Select(Verify).ToArray();
        if (handles.Length < 2) return handles.Length;
        for (int i = 0; i < 3; i++)
        {
            var prev = new IntPtr[2];
            foreach (var id in order)
            {
                var h = Verify(id); int group = (GetWindowLong(h, -20) & 8) != 0 ? 1 : 0;
                Model.Need(SetWindowPos(h, prev[group], 0, 0, 0, 0, 0x213), "无法调整窗口前后顺序。"); prev[group] = h;
            }
            Thread.Sleep(80); var actual = new List<IntPtr>();
            EnumWindows((h, _) => { if (handles.Contains(h)) actual.Add(h); return true; }, IntPtr.Zero);
            if (actual.SequenceEqual(handles)) return handles.Length;
        }
        throw Model.Error("窗口已摆放，但系统未接受保存的前后顺序。");
    }
    [DllImport("user32")] private static extern bool IsWindow(IntPtr window);
    internal static string CloseState(string id)
    {
        var h = new IntPtr(Convert.ToInt64(id.Split(':')[0], 16));
        if (!IsWindow(h)) return "closed";
        if (!IsWindowVisible(h)) return "hidden";
        var current = Identify(h, out _, out _);
        return current != null && current != id ? "closed" : "pending";
    }
    internal static bool CloseWindow(string id)
    {
        var h = Verify(id); if (GetWindow(h, 4) != IntPtr.Zero) return false;
        Model.Need(PostMessage(h, 0x10, IntPtr.Zero, IntPtr.Zero), "无法发送关闭请求。"); return true;
    }
    [StructLayout(LayoutKind.Sequential)] private struct MinMax { internal Point Reserved, MaxSize, MaxPosition, Min, Max; }
    [DllImport("user32", EntryPoint = "SendMessageTimeoutW")] private static extern IntPtr QueryTracking(IntPtr h, uint msg, IntPtr wp, ref MinMax info, uint flags, uint timeout, out IntPtr result);
    private static bool Tracking(IntPtr h, uint timeout, out MinMax info)
    {
        info = new MinMax(); return QueryTracking(h, 0x24, IntPtr.Zero, ref info, 0x22, timeout, out _) != IntPtr.Zero;
    }
    private static int Track(int size, int min, int max)
    {
        if (min > 0 && min <= 65535) size = Math.Max(min, size);
        if (max > 0 && max >= min && max <= 65535) size = Math.Min(max, size);
        return size;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct Rect
    {
        internal int Left, Top, Right, Bottom;
        internal Rect(Rectangle r) { Left = r.Left; Top = r.Top; Right = r.Right; Bottom = r.Bottom; }
        internal Rectangle Rectangle => Rectangle.FromLTRB(Left, Top, Right, Bottom);
    }
    [StructLayout(LayoutKind.Sequential)] private struct WindowPlacement { internal int Length, Flags, ShowCommand; internal Point Minimum, Maximum; internal Rect Normal; }
    private delegate bool Callback(IntPtr h, IntPtr data);
    private delegate void EventProc(IntPtr hook, uint e, IntPtr hwnd, int obj, int child, uint thread, uint time);
    [DllImport("user32")] private static extern IntPtr SetWinEventHook(uint first, uint last, IntPtr module, EventProc callback, uint pid, uint thread, uint flags);
    [DllImport("user32")] private static extern bool UnhookWinEvent(IntPtr hook);
    [DllImport("user32")] private static extern bool EnumWindows(Callback callback, IntPtr data);
    [DllImport("user32")] private static extern bool EnumChildWindows(IntPtr h, Callback callback, IntPtr data);
    [DllImport("user32")] private static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32")] private static extern bool IsIconic(IntPtr h);
    [DllImport("user32")] private static extern bool IsZoomed(IntPtr h);
    [DllImport("user32")] private static extern bool IsHungAppWindow(IntPtr h);
    [DllImport("user32")] private static extern bool GetWindowRect(IntPtr h, out Rect r);
    [DllImport("user32")] private static extern bool GetWindowPlacement(IntPtr h, ref WindowPlacement p);
    [DllImport("user32")] private static extern bool SetWindowPlacement(IntPtr h, ref WindowPlacement p);
    [DllImport("user32")] private static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int height, uint flags);
    [DllImport("user32")] internal static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
    [DllImport("user32", CharSet = CharSet.Unicode)] internal static extern bool SetProp(IntPtr h, string name, IntPtr value);
    [DllImport("user32", CharSet = CharSet.Unicode)] private static extern IntPtr GetProp(IntPtr h, string name);
    [DllImport("user32")] private static extern IntPtr GetParent(IntPtr h);
    [DllImport("user32")] private static extern IntPtr GetWindow(IntPtr h, uint cmd);
    [DllImport("user32", CharSet = CharSet.Unicode, SetLastError = true)] private static extern IntPtr SendMessageTimeout(IntPtr h, uint msg, IntPtr w, IntPtr l, uint flags, uint timeout, out IntPtr result);
    [DllImport("user32")] private static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32", CharSet = CharSet.Unicode)] private static extern int GetWindowLong(IntPtr h, int index);
    [DllImport("user32", CharSet = CharSet.Unicode)] private static extern int GetWindowTextLength(IntPtr h);
    [DllImport("user32", CharSet = CharSet.Unicode)] private static extern int GetWindowText(IntPtr h, StringBuilder text, int len);
    [DllImport("user32", CharSet = CharSet.Unicode)] private static extern int GetClassName(IntPtr h, StringBuilder text, int len);
    [DllImport("dwmapi")] private static extern int DwmGetWindowAttribute(IntPtr h, int attribute, out int data, int size);
    [DllImport("kernel32")] private static extern IntPtr OpenProcess(int access, bool inherit, uint pid);
    [DllImport("kernel32", CharSet = CharSet.Unicode)] private static extern bool QueryFullProcessImageName(IntPtr process, int flags, StringBuilder path, ref int length);
    [DllImport("kernel32")] private static extern bool GetProcessTimes(IntPtr h, out long created, out long exited, out long kernel, out long user);
    [DllImport("kernel32")] private static extern bool CloseHandle(IntPtr handle);
}
