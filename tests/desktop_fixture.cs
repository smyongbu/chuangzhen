using System;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;

internal static class Fixture
{
    // 模拟浏览器顶层窗口的可观察身份，独立桌面测试不使用真实浏览器资料。
    private delegate IntPtr WindowProc(IntPtr hwnd, uint message, IntPtr w, IntPtr l);
    private static readonly WindowProc BrowserProc = BrowserMessage;
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    private struct WindowClass {
        public uint style; public WindowProc proc; public int classBytes, windowBytes;
        public IntPtr instance, icon, cursor, background; public string menu, name;
    }
    [DllImport("user32", CharSet=CharSet.Unicode)] private static extern ushort RegisterClass(ref WindowClass cls);
    [DllImport("user32", CharSet=CharSet.Unicode)] private static extern IntPtr CreateWindowEx(int ex, string cls, string title, int style,
        int x, int y, int width, int height, IntPtr parent, IntPtr menu, IntPtr instance, IntPtr param);
    [DllImport("user32", CharSet=CharSet.Unicode)] private static extern IntPtr DefWindowProc(IntPtr hwnd,uint msg,IntPtr w,IntPtr l);
    [DllImport("user32")] private static extern void PostQuitMessage(int code);
    private static IntPtr BrowserMessage(IntPtr hwnd,uint msg,IntPtr w,IntPtr l) {
        if(msg==2) PostQuitMessage(0);
        return DefWindowProc(hwnd,msg,w,l);
    }
    [STAThread]
    private static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        bool folder = args.Length > 0 && args[0]=="FolderFixture";
        if (folder || Assembly.GetExecutingAssembly().GetName().Name=="msedge" ||
            System.IO.Path.GetFileNameWithoutExtension(Application.ExecutablePath)=="msedge") {
            var cls=new WindowClass {name=folder?"CabinetWClass":"Chrome_WidgetWin_1",proc=BrowserProc,instance=Marshal.GetHINSTANCE(typeof(Fixture).Module)};
            if(RegisterClass(ref cls)==0 || CreateWindowEx(0,cls.name,args[0],0x10cf0000,150,130,480,340,
                IntPtr.Zero,IntPtr.Zero,cls.instance,IntPtr.Zero)==IntPtr.Zero) throw new InvalidOperationException();
            Application.Run();
            return;
        }
        bool slow = System.IO.Path.GetFileNameWithoutExtension(Application.ExecutablePath) == "SlowLayoutFixture";
        if(slow) System.Threading.Thread.Sleep(52000);
        var form=new Form {
            Text = args.Length > 0 ? args[0] : Assembly.GetExecutingAssembly().GetName().Name,
            StartPosition = FormStartPosition.Manual, Left = 120, Top = 100, Width = 480, Height = 340
        };
        if(form.Text=="FixturePending") form.FormClosing += (sender,e)=>e.Cancel=true;
        if(slow) form.Shown += (sender,e)=>System.Threading.Thread.Sleep(8000);
        Application.Run(form);
    }
}
