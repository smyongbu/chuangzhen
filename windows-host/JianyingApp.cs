using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;

// 剪映注册的是安装目录里的启动器，主窗口进程则来自版本子目录。
internal sealed class JianyingApp
{
    private const string AppId = "Bytedance.JianyingPro";
    private const string ExeName = "JianyingPro.exe";
    private readonly string arguments, workingDirectory;
    internal string Executable { get; }

    private JianyingApp(string path, string arguments, string workingDirectory)
    {
        Executable = path;
        this.arguments = arguments;
        this.workingDirectory = Directory.Exists(workingDirectory) ? workingDirectory : Path.GetDirectoryName(path);
    }

    internal static bool IsExecutable(string path) => Model.Same(Path.GetFileName(path), ExeName);

    internal bool Matches(string executable)
    {
        if (!IsExecutable(executable)) return false;
        string path = executable.Replace('/', '\\');
        if (Model.Same(path, Executable)) return true;
        string directory = Path.GetDirectoryName(path);
        return Version.TryParse(Path.GetFileName(directory), out _) &&
            Model.Same(Path.GetDirectoryName(directory), Path.GetDirectoryName(Executable));
    }

    internal static JianyingApp ReadRegistration()
    {
        object shell = null, folder = null, item = null;
        try
        {
            var shellType = Type.GetTypeFromProgID("Shell.Application");
            if (shellType == null) return null;
            shell = Activator.CreateInstance(shellType);
            folder = ((dynamic)shell).NameSpace("shell:AppsFolder");
            if (folder == null) return null;
            item = ((dynamic)folder).ParseName(AppId);
            if (item == null || !Model.Same(((dynamic)item).Path as string, AppId)) return null;
            dynamic registration = item;
            string target = registration.ExtendedProperty("System.Link.TargetParsingPath") as string;
            if (!IsExecutable(target) || !File.Exists(target)) return null;
            return new JianyingApp(Path.GetFullPath(target),
                registration.ExtendedProperty("System.Link.Arguments") as string,
                registration.ExtendedProperty("System.Link.WorkingDirectory") as string);
        }
        catch (COMException) { return null; }
        finally
        {
            foreach (var value in new[] { item, folder, shell })
                if (value != null && Marshal.IsComObject(value)) Marshal.ReleaseComObject(value);
        }
    }

    internal void Open()
    {
        // 直接执行注册目标及其参数，子进程继承调用者的桌面。
        var info = new ProcessStartInfo(Executable, arguments ?? "")
        {
            UseShellExecute = false,
            WorkingDirectory = workingDirectory
        };
        Process.Start(info)?.Dispose();
    }
}
