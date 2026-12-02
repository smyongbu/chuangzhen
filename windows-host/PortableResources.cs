using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;

internal static class PortableResources
{
    private static readonly Assembly Host = typeof(PortableResources).Assembly;
    private static readonly Lazy<string> DirectoryPath = new Lazy<string>(Prepare);
    internal static string Root => DirectoryPath.Value;

    internal static void Register()
    {
        AppDomain.CurrentDomain.AssemblyResolve += (_, e) => {
            string name = new AssemblyName(e.Name).Name;
            if (name != "Microsoft.Web.WebView2.Core" && name != "Microsoft.Web.WebView2.WinForms") return null;
            return Assembly.LoadFrom(Path.Combine(Root, name + ".dll"));
        };
    }

    private static string Prepare()
    {
        string build = Host.ManifestModule.ModuleVersionId.ToString("N");
        string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "WindowSettings", "资源缓存", build);
        using (var gate = new Mutex(false, @"Local\WindowSettingsResources-" + build))
        {
            try { gate.WaitOne(); } catch (AbandonedMutexException) {}
            try {
                foreach (string resource in Host.GetManifestResourceNames().Where(n => n.StartsWith("portable/"))) {
                    string path = Path.Combine(root, resource.Substring(9).Replace('/', '\\'));
                    using (var input = Host.GetManifestResourceStream(resource))
                    using (var buffer = new MemoryStream()) {
                        input.CopyTo(buffer);
                        byte[] bytes = buffer.ToArray();
                        if (File.Exists(path) && File.ReadAllBytes(path).SequenceEqual(bytes)) continue;
                        Directory.CreateDirectory(Path.GetDirectoryName(path));
                        string tmp = path + "." + Guid.NewGuid().ToString("N");
                        try {
                            File.WriteAllBytes(tmp, bytes);
                            if (File.Exists(path)) File.Replace(tmp, path, null); else File.Move(tmp, path);
                        } finally { if (File.Exists(tmp)) File.Delete(tmp); }
                    }
                }
            } finally { gate.ReleaseMutex(); }
        }
        return root;
    }
}

