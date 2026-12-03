using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml.Linq;

// 布局中的旧路径也能定位当前用户注册的应用，不依赖保存时的包版本。
internal static class PackagedApp
{
    private static readonly Regex PackagePath = new Regex(
        @"^[a-z]:\\(?:Program Files\\)?WindowsApps\\(?<name>[a-z0-9.-]+)_(?:\d+\.){3}\d+_(?:x86|x64|arm|arm64|neutral)_[^\\_]*_(?<publisher>[a-z0-9]{13})\\(?<exe>.+\.exe)$",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    private static Match Parse(string path) => PackagePath.Match((path ?? "").Replace('/', '\\'));
    private static string Family(Match match) => match.Groups["name"].Value + "_" + match.Groups["publisher"].Value;
    internal static string ExecutableKey(string path)
    {
        var match = Parse(path);
        return match.Success ? Family(match) + "|" + match.Groups["exe"].Value : path;
    }

    internal static string RegisteredEntry(string path)
    {
        var match = Parse(path);
        if (!match.Success) return null;
        string family = Family(match), relative = match.Groups["exe"].Value;
        var ids = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (string name in InstalledPackages(family))
        {
            var root = new StringBuilder(32768);
            int length = root.Capacity;
            int result = GetPackagePathByFullName(name, ref length, root);
            if (result != 0) throw new Win32Exception(result);
            if (!File.Exists(Path.Combine(root.ToString(), relative))) continue;
            var package = XDocument.Load(Path.Combine(root.ToString(), "AppxManifest.xml")).Root;
            var ns = package.Name.Namespace;
            var apps = package.Element(ns + "Applications");
            if (apps == null) continue;
            foreach (var app in apps.Elements(ns + "Application"))
            {
                var exe = ((string)app.Attribute("Executable"))?.Replace('/', '\\');
                var id = (string)app.Attribute("Id");
                if (Model.Same(exe, relative) && !string.IsNullOrEmpty(id)) ids.Add(family + "!" + id);
            }
        }
        Model.Need(ids.Count <= 1, "该程序文件对应多个注册应用，无法确定启动入口。");
        return ids.SingleOrDefault();
    }

    private const int InsufficientBuffer = 122;
    private static string[] InstalledPackages(string family)
    {
        int count = 0, length = 0;
        int status = GetPackagesByPackageFamily(family, ref count, null, ref length, IntPtr.Zero);
        while (status == InsufficientBuffer)
        {
            var names = new IntPtr[count];
            var buffer = Marshal.AllocHGlobal(checked(length * sizeof(char)));
            try
            {
                status = GetPackagesByPackageFamily(family, ref count, names, ref length, buffer);
                if (status == 0) return names.Take(count).Select(ptr => Marshal.PtrToStringUni(ptr)).ToArray();
            }
            finally { Marshal.FreeHGlobal(buffer); }
        }
        if (status != 0) throw new Win32Exception(status);
        return Array.Empty<string>();
    }

    [DllImport("kernel32", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern int GetPackagesByPackageFamily(string family, ref int count, [Out] IntPtr[] names, ref int length, IntPtr buffer);
    [DllImport("kernel32", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern int GetPackagePathByFullName(string name, ref int length, StringBuilder path);
}
