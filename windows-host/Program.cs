using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Map = System.Collections.Generic.Dictionary<string, object>;

internal static class Program
{
    internal static readonly string Version = Assembly.GetExecutingAssembly().GetName().Version.ToString(3);
    internal static readonly string DataRoot = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "WindowSettings");
    [STAThread]
    private static int Main(string[] args)
    {
        PortableResources.Register();
        return Run(args);
    }
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    private static int Run(string[] args)
    {
        string root = DataRoot; bool smoke = false, isolated = false, check = false;
        for (int i = 0; i < args.Length; i++) switch (args[i])
            {
                case "--startup": break;
                case "--check": check = true; break;
                case "--smoke-test":
                case "--data-dir":
                    smoke = args[i] == "--smoke-test";
                    if (++i >= args.Length) return 2;
                    root = Path.GetFullPath(args[i]); isolated = true; break;
                default: return 2;
            }
        try
        {
            CoreWebView2Environment.SetLoaderDllFolderPath(PortableResources.Root);
            if (check) { CoreWebView2Environment.GetAvailableBrowserVersionString(); return 0; }
            Directory.CreateDirectory(root);
            byte[] key;
            using (var sha = SHA256.Create()) key = sha.ComputeHash(Encoding.UTF8.GetBytes(Path.GetFullPath(root).TrimEnd('\\')));
            using (var mutex = new Mutex(false, @"Local\WindowSettings-" + BitConverter.ToString(key, 0, 8).Replace("-", "").ToLowerInvariant(), out bool first))
            {
                if (!first) { if (!isolated) MessageBox.Show("窗阵已在运行，请从任务栏或通知区域打开。", "窗阵"); return 0; }
                try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) { SetProcessDPIAware(); }
                Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
                using (var host = new DesktopHost(root, isolated, smoke)) { Application.Run(host); return host.ExitCode; }
            }
        }
        catch (Exception e)
        {
            if (isolated) File.WriteAllText(Path.Combine(root, "失败.txt"), e.ToString());
            else MessageBox.Show("窗阵启动失败，请检查系统 WebView2 Runtime 和配置目录权限。", "窗阵");
            return 1;
        }
    }
    [DllImport("user32")] private static extern bool SetProcessDpiAwarenessContext(IntPtr mode);
    [DllImport("user32")] private static extern bool SetProcessDPIAware();
}

internal sealed class DesktopHost : Form
{
    private const string Channel = "window-settings-v1";
    // WebView2 使用 .local 作为虚拟主机时会延迟导航。
    private const string ContentHost = "window-settings.example";
    private const string Entry = "https://" + ContentHost + "/index.html";
    private static readonly Dictionary<string, int> Methods = new Dictionary<string, int> {
        {"bootstrap",0},{"list_windows",0},{"status",0},{"read_window",1},{"apply_window",2},{"undo_window",1},
        {"set_boundary",2},{"set_taskbar_avoidance",2},{"save_state",1},{"arrange",1},{"set_auto",2},{"startup_status",0},
        {"set_startup",1},{"reorder",1},{"apply_taskbar_order",3},{"open_windows",3},{"apply_layout_and_close",3},
        {"apply_preview_and_close",3},{"run_startup_layout",0},{"window_action",1},{"log_client_error",1}};
    private readonly string root, choiceFile;
    private string logs;
    private readonly bool smoke;
    private readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
    private readonly SemaphoreSlim gate = new SemaphoreSlim(1, 1);
    private readonly CancellationTokenSource stop = new CancellationTokenSource();
    private readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 450 };
    private readonly LayoutService service;
    private readonly NotifyIcon tray = new NotifyIcon();
    private readonly object logLock = new object();
    private bool ready, exit, closing;
    private int waiting;
    internal int ExitCode { get; private set; } = 1;
    internal DesktopHost(string root, bool isolated, bool smoke)
    {
        this.root = root; this.smoke = smoke; choiceFile = Path.Combine(root, "关闭方式.txt");
        logs = Path.Combine(root, "logs");
        service = new LayoutService(root, isolated, Log, stop.Token);
        string theme = service.Theme;
        bool dark = theme == "dark" || (theme == "system" &&
            Equals(Microsoft.Win32.Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                                                     "AppsUseLightTheme", 1), 0));
        BackColor = dark ? Color.FromArgb(28, 29, 33) : Color.White;
        view.DefaultBackgroundColor = BackColor;
        AutoScaleMode = AutoScaleMode.None;
        FormBorderStyle = FormBorderStyle.None; StartPosition = FormStartPosition.CenterScreen;

        Text = "窗阵"; Icon = new Icon(Path.Combine(PortableResources.Root, "web", "app-icon.ico")); Controls.Add(view);
        if (smoke) { Opacity = 0; ShowInTaskbar = false; }
        var menu = new ContextMenuStrip();
        menu.Items.Add("打开窗阵", null, (_, __) => Restore());
        menu.Items.Add("恢复关闭提示", null, (_, __) => Remember("ask"));
        menu.Items.Add("退出", null, (_, __) => Quit());
        tray.Icon = Icon; tray.Text = Text; tray.ContextMenuStrip = menu; tray.Visible = !smoke; tray.DoubleClick += (_, __) => Restore();
        Shown += async (_, __) => await Initialize();
        Resize += (_, __) => { if (ready) Send(new { channel = Channel, @event = "host-window-state", detail = new { maximized = WindowState == FormWindowState.Maximized } }); };
        timer.Tick += async (_, __) =>
        {
            if (!ready || !gate.Wait(0)) return;
            try { await Task.Run(() => service.Tick()); }
            catch (Exception e) { Log("后台布局失败：" + e.GetType().Name, true); }
            finally { gate.Release(); }
        };
    }
    private static Size ScaledSize(int width, int height, int dpi, Rectangle work)
    {
        return new Size(Math.Min(work.Width, (int)Math.Round(width * dpi / 96.0)),
                        Math.Min(work.Height, (int)Math.Round(height * dpi / 96.0)));
    }

    protected override void OnLoad(EventArgs e)
    {
        Rectangle work = Screen.FromHandle(Handle).WorkingArea;
        int dpi;
        try { dpi = (int)GetDpiForWindow(Handle); }
        catch (EntryPointNotFoundException) { using (var graphics = CreateGraphics()) dpi = (int)graphics.DpiX; }
        if (dpi <= 0) dpi = 96;
        MinimumSize = ScaledSize(800, 560, dpi, work);
        Size initial = ScaledSize(1080, 720, dpi, work);
        Bounds = new Rectangle(work.X + (work.Width - initial.Width) / 2,
                               work.Y + (work.Height - initial.Height) / 2, initial.Width, initial.Height);
        base.OnLoad(e);
    }

    protected override void OnDpiChanged(DpiChangedEventArgs e)
    {
        MinimumSize = ScaledSize(800, 560, e.DeviceDpiNew, Screen.FromRectangle(e.SuggestedRectangle).WorkingArea);
        base.OnDpiChanged(e);
    }

    [DllImport("user32")] private static extern uint GetDpiForWindow(IntPtr hwnd);

    private void Log(string message, bool error = false)
    {
        lock (logLock)
        {
            for (int i = 0; i < 2; i++) try
                {
                    Directory.CreateDirectory(logs);
                    string path = Path.Combine(logs, error ? "错误.log" : "正常运行.log");
                    if (new FileInfo(path).Exists && new FileInfo(path).Length >= 524288)
                    {
                        File.Copy(path, path + ".1", true); File.WriteAllText(path, "");
                    }
                    File.AppendAllText(path, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " " + message + Environment.NewLine); return;
                }
                catch (IOException) { logs = Path.Combine(root, "logs"); }
                catch (UnauthorizedAccessException) { logs = Path.Combine(root, "logs"); }
        }
    }
    private async Task Initialize()
    {
        try
        {
            DesktopInventory.SetProp(Handle, DesktopInventory.HostProperty, new IntPtr(1));
            DesktopInventory.StartWatching();
            var env = await CoreWebView2Environment.CreateAsync(userDataFolder: Path.Combine(root, "CSharpWebView2"));
            await view.EnsureCoreWebView2Async(env);
            var core = view.CoreWebView2;
            core.SetVirtualHostNameToFolderMapping(ContentHost, Path.Combine(PortableResources.Root, "web"), CoreWebView2HostResourceAccessKind.Deny);
            core.Settings.AreDevToolsEnabled = false; core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreBrowserAcceleratorKeysEnabled = false; core.Settings.AreHostObjectsAllowed = false;
            core.NavigationStarting += (_, e) => { e.Cancel = !IsEntry(e.Uri); };
            core.NewWindowRequested += (_, e) => e.Handled = true;
            core.DownloadStarting += (_, e) => e.Cancel = true;
            core.PermissionRequested += (_, e) => e.State = CoreWebView2PermissionState.Deny;
            core.WebMessageReceived += Receive;
            core.NavigationCompleted += async (_, e) =>
            {
                if (!e.IsSuccess) { Fail(Model.Error("界面加载失败。")); return; }
                ready = true; Send(new { channel = Channel, ready = true }); timer.Start(); Log("WebView2 界面已加载，版本 " + Program.Version);
                if (smoke) try
                    {
                        for (int i = 0; i < 150; i++)
                        {
                            string js = "document.body.dataset.ready==='true' && document.querySelector('#software-title').textContent==='窗阵 v" + Program.Version + "' && !!document.querySelector('#all-screens button')";
                            if (await core.ExecuteScriptAsync(js) == "true") { File.WriteAllText(Path.Combine(root, "结果.txt"), "真实 WebView2 消息桥与桌面枚举通过。"); Quit(); return; }
                            await Task.Delay(150);
                        }
                        throw Model.Error("桌面界面初始化超时。");
                    }
                    catch (Exception problem) { Fail(problem); }
            };
            // 在 theme.js 和 CSS 执行前提供已保存的主题，无需等待窗口清单。
            await core.AddScriptToExecuteOnDocumentCreatedAsync(
                "window.windowSettingsInitialTheme = " + Model.Json().Serialize(service.Theme) + ";");
            core.Navigate(Entry + "#all"); ExitCode = 0;
        }
        catch (Exception e) { Fail(e); }
    }
    private void Fail(Exception e)
    {
        ExitCode = 1; Log("界面启动失败：" + e.GetType().Name, true);
        if (smoke) File.WriteAllText(Path.Combine(root, "失败.txt"), e.ToString());
        else MessageBox.Show(this, "无法加载窗阵。请检查系统 WebView2 Runtime。", "窗阵");
        Quit();
    }
    private static bool IsEntry(string uri) => string.Equals(uri.Split('#')[0], Entry, StringComparison.OrdinalIgnoreCase);
    private void Send(object payload) { if (!exit && view.CoreWebView2 != null) view.CoreWebView2.PostWebMessageAsJson(Model.Json().Serialize(payload)); }
    private async void Receive(object sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        string raw = e.WebMessageAsJson;
        if (exit || !IsEntry(e.Source) || raw.Length > 1000000) return;
        string id = null;
        try
        {
            var m = Model.Obj(Model.Json().DeserializeObject(raw)); id = m.Str("id");
            if (m.Str("channel") != Channel || string.IsNullOrEmpty(id) || id.Length > 64 || !(m.Get("args") is object[] args) ||
                !Methods.TryGetValue(m.Str("method") ?? "", out int arity) || args.Length != arity) return;
            string method = m.Str("method"); object data;
            if (method == "window_action") data = Frame((string)args[0]);
            else
            {
                Model.Need(waiting < 32, "操作较多，请稍后重试。");
                waiting++;
                try
                {
                    await gate.WaitAsync(stop.Token);
                    try { data = await Task.Run(() => service.Call(method, args), stop.Token); }
                    finally { gate.Release(); }
                }
                finally { waiting--; }
            }
            if (method != "status" && method != "list_windows") Log("完成 " + method);
            Send(new { channel = Channel, id, result = new { ok = true, data } });
        }
        catch (OperationCanceledException) { }
        catch (Exception err)
        {
            Log("桥接请求失败：" + err.GetType().Name + (err is InvalidDataException ? " " + err.Message : ""), true);
            if (id != null) Send(new { channel = Channel, id, result = new { ok = false, error = err is InvalidDataException ? err.Message : "操作失败，请检查窗口状态、配置与权限。" } });
        }
    }
    private void Remember(string value) => Model.WriteAtomic(choiceFile, value);
    private void Restore() { Show(); if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal; Activate(); }
    private async void Quit()
    {
        if (closing) return;
        closing = true; ready = false; timer.Stop(); stop.Cancel();
        await gate.WaitAsync();
        try { await Task.Run(() => service.Dispose()); }
        finally { exit = true; gate.Release(); Close(); }
    }
    private object Frame(string action)
    {
        switch (action)
        {
            case "minimize": WindowState = FormWindowState.Minimized; break;
            case "maximize": MaximizedBounds = Screen.FromHandle(Handle).WorkingArea; WindowState = WindowState == FormWindowState.Maximized ? FormWindowState.Normal : FormWindowState.Maximized; break;
            case "close":
                string behavior = File.Exists(choiceFile) ? File.ReadAllText(choiceFile) : "ask";
                return new { closeBehavior = behavior == "exit" || behavior == "hide" ? behavior : "ask", trayAvailable = tray.Visible };
            case "close-exit":
            case "close-exit-remember":
            case "close-hide":
            case "close-hide-remember":
                bool hide = action.StartsWith("close-hide"); if (action.EndsWith("-remember")) Remember(hide ? "hide" : "exit");
                BeginInvoke(new Action(() => { if (hide) Hide(); else Quit(); })); break;
            default:
                var hits = new Dictionary<string, int>{{"drag",2},{"resize-w",10},{"resize-e",11},{"resize-n",12},{"resize-nw",13},
                    {"resize-ne",14},{"resize-s",15},{"resize-sw",16},{"resize-se",17}};
                Model.Need(hits.TryGetValue(action, out int hit), "窗口操作无效。");
                if ((Control.MouseButtons & MouseButtons.Left) != 0 && (hit == 2 || WindowState != FormWindowState.Maximized))
                {
                    var p = Cursor.Position; ReleaseCapture(); DesktopInventory.PostMessage(Handle, 0xA1, new IntPtr(hit), new IntPtr((p.X & 65535) | (p.Y << 16)));
                }
                break;
        }
        return new { maximized = WindowState == FormWindowState.Maximized };
    }
    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (!exit && e.CloseReason == CloseReason.UserClosing)
        {
            e.Cancel = true;
            if (ready && !closing) _ = view.CoreWebView2.ExecuteScriptAsync("document.getElementById('window-close').click()");
        }
        base.OnFormClosing(e);
    }
    protected override void OnFormClosed(FormClosedEventArgs e)
    {
        exit = true; ready = false; stop.Cancel(); timer.Stop(); DesktopInventory.StopWatching(); tray.Visible = false; tray.Dispose();

        Log("程序退出。"); base.OnFormClosed(e);
    }
    [DllImport("user32")] private static extern bool ReleaseCapture();
}
