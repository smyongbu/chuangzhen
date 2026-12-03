using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text.RegularExpressions;

// 参数为待测宿主、已注册应用的 EXE、其开始菜单 AppID。--activate 才实际打开该应用。
internal static class PackagedLaunchTest
{
    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            var host = Assembly.LoadFrom(Path.GetFullPath(args[0]));
            string app = args[1], expected = args[2];
            var old = Regex.Replace(app, @"(?<=_)\d+\.\d+\.\d+\.\d+(?=_)", "0.0.0.0");
            Check(app != old && !File.Exists(old), "验收需要一个已经失效的旧版本路径。");
            if (args.Length == 4 && args[3] == "--activate")
            {
                var shell = host.GetType("ShellIntegration", true);
                using (var instance = (IDisposable)Activator.CreateInstance(shell, true))
                {
                    var target = new Dictionary<string, object> { { "kind", "app" }, { "path", app } };
                    shell.GetMethod("Open", BindingFlags.NonPublic | BindingFlags.Instance).Invoke(instance, new object[] { target });
                }
            }
            var packages = host.GetType("PackagedApp", true);
            var entry = packages.GetMethod("RegisteredEntry", BindingFlags.NonPublic | BindingFlags.Static);
            foreach (var path in new[] { app, old })
                Check(expected == (string)entry.Invoke(null, new object[] { path }), "未解析到指定的注册应用。");
            foreach (var path in new[] { Path.Combine(Path.GetDirectoryName(app), "MissingFixture.exe"), @"C:\Fixture\Example.exe" })
                Check(entry.Invoke(null, new object[] { path }) == null, "其他程序被错误地映射到了注册入口。");
            Console.WriteLine("通过注册入口、旧包版本路径、同包其他 EXE 与普通程序的匹配检查。");
            return 0;
        }
        catch (Exception e) { Console.Error.WriteLine(e.GetBaseException().Message); return 1; }
    }
}
