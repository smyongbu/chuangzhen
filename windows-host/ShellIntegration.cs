using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Microsoft.Win32;
using Map = System.Collections.Generic.Dictionary<string, object>;

internal sealed class ShellIntegration : IDisposable
{
    private Process explorer;
    private DateTime folderRead, barRead;
    private Map[] bars = new Map[0];
    private Task<Map[]> barJob;
    private readonly Dictionary<long, Map> folders = new Dictionary<long, Map>();
    internal static readonly bool NativeTabs = int.TryParse(
        Registry.GetValue(@"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber", "") as string,
        out int build) && build >= 22621;
    private static Process Start(string name, string option)
    {
        string file = Path.Combine(PortableResources.Root, "shell", name + ".ps1");
        var info = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
            "-NoLogo -NoProfile -NonInteractive -STA -ExecutionPolicy Bypass -File \"" + file + "\" " + option)
        {
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        var proc = Process.Start(info); proc.BeginErrorReadLine(); return proc;
    }
    private static void Stop(Process process)
    {
        if (process == null) return;
        try { process.StandardInput.Close(); if (!process.WaitForExit(500)) process.Kill(); }
        catch (InvalidOperationException) { }
        finally { process.Dispose(); }
    }
    // Windows PowerShell 的管道输入编码取决于控制台，始终以 ASCII JSON 发送。
    private static string Payload(object value)
    {
        var s = new StringBuilder();
        foreach (char c in Model.Json().Serialize(value)) { if (c > 127) s.Append("\\u" + ((int)c).ToString("x4")); else s.Append(c); }
        return s.ToString();
    }
    private object Explorer(object request, int timeout = 10000)
    {
        Map reply;
        try
        {
            if (explorer == null || explorer.HasExited) { Stop(explorer); explorer = Start("explorer_tabs", "-Server"); }
            explorer.StandardInput.WriteLine(Payload(request)); explorer.StandardInput.Flush();
            var read = explorer.StandardOutput.ReadLineAsync();
            Model.Need(read.Wait(timeout) && read.Result != null, "资源管理器响应超时。");
            reply = Model.Obj(Model.Json().DeserializeObject(read.Result.TrimStart('\ufeff')));
        }
        catch { Stop(explorer); explorer = null; throw; }
        Model.Need(Equals(reply.Get("ok"), true), reply.Str("error") ?? "无法读取资源管理器。");
        return reply.Get("data");
    }
    internal Dictionary<long, Map> Folders(bool force)
    {
        if (!force && (DateTime.UtcNow - folderRead).TotalSeconds < 2) return folders;
        folders.Clear(); folderRead = DateTime.UtcNow;
        try
        {
            foreach (var row in Model.Rows(Explorer(new { mode = "snapshot", withTabs = NativeTabs }), 1024))
            {
                var t = new Map { { "kind", "folder" }, { "path", row.Get("path") } };
                if (NativeTabs) { t["tabs"] = row.Get("tabs"); t["activeTab"] = row.Get("activeTab"); }
                try { folders[Convert.ToInt64(row["hwnd"])] = Model.Target(t); } catch (InvalidDataException) { }
            }
        }
        catch when (!force || !NativeTabs) { folders.Clear(); }
        return folders;
    }
    private static string Quote(string value)
    {
        // 路径中的双引号已在入口校验。引号前的末尾反斜杠需要加倍。
        return "\"" + value + new string('\\', value.Length - value.TrimEnd('\\').Length) + "\"";
    }
    internal void Open(Map target)
    {
        Model.Target(target);
        if (target.Str("kind") == "app")
        {
            string app = target.Str("path");
            string entry = PackagedApp.RegisteredEntry(app);
            if (entry == null) Model.Need(File.Exists(app), "程序文件不存在或暂时无法访问。");
            string launch = entry == null ? app : @"shell:AppsFolder\" + entry;
            Process.Start(new ProcessStartInfo(launch) { UseShellExecute = true })?.Dispose();
            return;
        }
        var tabs = target.Get("tabs") as object[];
        Model.Need(NativeTabs || tabs == null || tabs.Length <= 1, "恢复多个文件夹标签需要 Windows 11 22H2 或更新版本。");
        string path = tabs == null ? target.Str("path") : (string)tabs[0];
        bool special = path.StartsWith("::", StringComparison.Ordinal);
        Model.Need(special || Directory.Exists(path), "文件夹不存在或暂时无法访问。");
        if (!NativeTabs && !special) Explorer(new { mode = "openFolder", argument = Quote(path), folderPath = path });
        else Process.Start(new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe"),
            "/n, " + Quote(special ? "shell:" + path : path))
        { UseShellExecute = false })?.Dispose();
        folderRead = DateTime.MinValue;
    }
    internal void Restore(long hwnd, Map target)
    {
        if (!(target.Get("tabs") is object[] tabs)) return;
        if (!NativeTabs) { Model.Need(tabs.Length == 1, "当前系统不支持原生多标签。"); return; }
        Explorer(new { mode = "restore", hwnd, tabs, activeTab = target["activeTab"] }, 25000); folderRead = DateTime.MinValue;
    }
    private static object Taskbar(object request)
    {
        var process = Start("taskbar_preview", request == null ? "" : "-ApplyOrder");
        try
        {
            var output = process.StandardOutput.ReadToEndAsync();
            if (request != null) process.StandardInput.Write(Payload(request));
            process.StandardInput.Close();
            Model.Need(process.WaitForExit(request == null ? 6000 : 60000) && process.ExitCode == 0, "无法读取或调整 Windows 任务栏。");
            return Model.Json().DeserializeObject(output.GetAwaiter().GetResult().TrimStart('\ufeff'));
        }
        finally { Stop(process); }
    }
    internal Map[] Screens()
    {
        if (barJob != null && barJob.IsCompleted)
        {
            if (barJob.Status == TaskStatus.RanToCompletion) bars = barJob.Result;
            else { var ignored = barJob.Exception; }
            barJob = null;
        }
        if (barJob == null && (DateTime.UtcNow - barRead).TotalSeconds >= 3)
        {
            barRead = DateTime.UtcNow;
            barJob = Task.Run(() => Model.Rows(Taskbar(null)));
        }
        var screens = DesktopInventory.Screens();
        foreach (var screen in screens) screen["taskbarPreview"] = bars.FirstOrDefault(bar => Model.Rect(screen).Contains(Model.Rect(bar)));
        return screens;
    }
    internal object Order(string screenId, object original, object wanted)
    {
        var a = Model.ArrayOf(original, 128).Select(x => Model.Text(x, 32767)).ToArray();
        var b = Model.ArrayOf(wanted, 128).Select(x => Model.Text(x, 32767)).ToArray();
        Model.Need(a.Length > 0 && a.Length == b.Length && a.Distinct().Count() == a.Length && new HashSet<string>(a).SetEquals(b), "任务栏按钮需要唯一且属于同一屏幕。");
        var screen = DesktopInventory.Screens().Single(s => s.Str("id") == screenId);
        if (barJob != null) { try { barJob.Wait(); } catch (AggregateException) { } barJob = null; }
        var reply = Model.Obj(Taskbar(new { screen, original = a, names = b }));
        bars = Model.Rows(reply.Get("bars")); barRead = DateTime.UtcNow;
        Model.Need(Equals(reply["ok"], true), reply.Str("error") ?? "任务栏顺序未能调整。");
        return bars.FirstOrDefault(bar => Model.Rect(screen).Contains(Model.Rect(bar)));
    }
    public void Dispose()
    {
        Stop(explorer); explorer = null;
        if (barJob != null) try { barJob.Wait(); } catch (AggregateException) { }
    }
}
