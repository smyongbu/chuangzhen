using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Web.Script.Serialization;
using Map=System.Collections.Generic.Dictionary<string,object>;

// 在独立的 Win32 桌面验证整套布局的关闭范围。该桌面始终留在后台。
internal static class IsolatedClose
{
    [DllImport("user32",CharSet=CharSet.Unicode)] static extern IntPtr CreateDesktop(string name,IntPtr device,IntPtr mode,int flags,int access,IntPtr attrs);
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct Startup {
        public int size;public string reserved,desktop,title;public int x,y,w,h,cols,rows,fill,flags;
        public short show,extra;public IntPtr buffer,input,output,error;
    }
    [StructLayout(LayoutKind.Sequential)] struct Created {public IntPtr process,thread;public int pid,tid;}
    [DllImport("kernel32",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CreateProcess(string file,System.Text.StringBuilder command,
        IntPtr p,IntPtr t,bool inherit,int flags,IntPtr env,string cwd,ref Startup startup,out Created child);
    [DllImport("kernel32")] static extern bool CloseHandle(IntPtr handle);
    [DllImport("user32")] static extern bool CloseDesktop(IntPtr desktop);
    static Process Start(string desk,string exe,params string[] args) {
        var cmd=new System.Text.StringBuilder(string.Join(" ",new[]{exe}.Concat(args).Select(s=>"\""+s+"\"")));
        var startup=new Startup{size=Marshal.SizeOf(typeof(Startup)),desktop=desk}; Created child;
        if(!CreateProcess(exe,cmd,IntPtr.Zero,IntPtr.Zero,false,0,IntPtr.Zero,null,ref startup,out child)) throw new System.ComponentModel.Win32Exception();
        try{var process=Process.GetProcessById(child.pid);var retained=process.Handle;return process;}finally{CloseHandle(child.thread);CloseHandle(child.process);}
    }
    private static readonly JavaScriptSerializer json=new JavaScriptSerializer{MaxJsonLength=4194304};
    private static MethodInfo call;
    private static object service;
    private static Map Call(string name,params object[] args) {
        object value=call.Invoke(service,new object[]{name,args});
        return value==null?null:(Map)json.DeserializeObject(json.Serialize(value));
    }
    private static void Check(bool valid,string message){if(!valid)throw new InvalidOperationException(message);}
    private static Map[] Windows(){return ((object[])Call("list_windows")["windows"]).Cast<Map>().ToArray();}
    private static void Wait(Func<bool> done){for(int i=0;i<50;i++){if(done())return;Thread.Sleep(100);}throw new Exception("等待窗口超时。");}
    [STAThread] static int Main(string[] args)
    {
        var desktop="WindowSettingsTests"+Guid.NewGuid().ToString("N");
        var processes=new List<Process>();
        try {
            if(args.Length==3){
                var handle=CreateDesktop(desktop,IntPtr.Zero,IntPtr.Zero,0,0x1ff,IntPtr.Zero);
                Check(handle!=IntPtr.Zero,"独立桌面初始化失败。");
                try {using(var child=Start(desktop,Assembly.GetExecutingAssembly().Location,args.Concat(new[]{desktop}).ToArray())){
                    Check(child.WaitForExit(90000),"等待独立桌面超时。");return child.ExitCode;}}
                finally{CloseDesktop(handle);}
            }
            desktop=args[3];
            var app=Assembly.LoadFrom(Path.GetFullPath(args[0]));
            var type=app.GetType("LayoutService",true);
            var flags=BindingFlags.Instance|BindingFlags.NonPublic;
            var normalLog=new List<string>(); var errorLog=new List<string>();
            service=Activator.CreateInstance(type,flags,null,new object[]{Path.GetFullPath(args[2]),true,new Action<string,bool>((s,b)=>(b?errorLog:normalLog).Add(s)),CancellationToken.None},null);
            call=type.GetMethod("Call",flags);
            var fixture=Path.GetFullPath(args[1]);
            // 两个真实顶层窗口共用一份文件夹快照，避免测试依赖用户资源管理器的标签设置。
            var folderProcesses=new[]{Start(desktop,fixture,"FolderFixture"),Start(desktop,fixture,"FolderFixture")};
            processes.AddRange(folderProcesses);
            Wait(()=>Windows().Length==2);
            var folderWindows=Windows();
            var shell=type.GetField("shell",flags).GetValue(service);
            var folders=(Dictionary<long,Map>)shell.GetType().GetField("folders",flags).GetValue(shell);
            var folderRead=shell.GetType().GetField("folderRead",flags);
            foreach(var w in folderWindows)
                folders[Convert.ToInt64(((string)w["id"]).Split(':')[0],16)]=new Map{{"kind","folder"},{"path",args[2]}};
            folderRead.SetValue(shell,DateTime.UtcNow.AddMinutes(5));
            folderWindows=Windows();
            var saved=new Map{{"id","expired-folder"},{"value",folderWindows[0]["value"]},{"matcher",folderWindows[0]["matcher"]}};
            var retained=new Map(saved){{"launchTarget",folderWindows[0]["launchTarget"]}};
            retained["id"]=folderWindows[0]["id"];
            var two=Call("arrange",(object)new object[]{saved,retained});
            Check((int)two["success"]==2,"两条同路径规则应分别占用窗口并优先保留原编号。");
            var keepBoth=Call("arrange",(object)new object[]{saved});
            Check((int)keepBoth["success"]==1 && Windows().Length==2,"关闭选项未勾选时应保留重复文件夹。");
            var keepOne=Call("apply_layout_and_close",new object[]{saved},new object[0],false);
            Check((int)keepOne["success"]==1 && (int)keepOne["closeRequested"]==1,"关闭选项已勾选时应仅关闭多余文件夹。");
            Wait(()=>Windows().Length==1);
            Call("apply_preview_and_close",new object[0],new object[0],new object[]{Windows()[0]["id"]});
            Wait(()=>Windows().Length==0);
            folderRead.SetValue(shell,DateTime.MinValue);
            Console.WriteLine("重复文件夹通过：保留两个、选择并关闭多余窗口、多条规则各占一个窗口。");
            foreach(var title in new[]{"FixtureA","FixtureB"})processes.Add(Start(desktop,fixture,title));
            Wait(()=>Windows().Length==2);
            var windows=Windows();
            Check(windows.All(w=>string.Equals((string)((Map)w["matcher"])["exe"],fixture,StringComparison.OrdinalIgnoreCase)),"测试桌面存在非验收窗口。");
            var a=windows.First(w=>(string)w["title"]=="FixtureA");
            var rule=new Map{{"id",a["id"]},{"matcher",a["matcher"]},{"value",a["value"]},{"launchTarget",a["launchTarget"]}};
            var missing=new Map{{"id","missing"},{"matcher",new Map{{"exe",@"C:\MissingFixture\unavailable.exe"},{"class_name","Gone"},{"title","Missing"}}},{"value",a["value"]}};
            var rejected=Call("apply_layout_and_close",new object[]{missing},new object[0],true);
            Check((bool)rejected["closeSkipped"] && Windows().Length==2,"全部失败时应保留其他窗口。");
            var failure=errorLog.Single(s=>s.Contains("启动并定位窗口") && s.Contains("unavailable.exe"));
            var operation=failure.Split(' ')[0];
            Check(normalLog.Any(s=>s.StartsWith(operation+" ") && s.Contains("成功 0，失败 1")),"失败日志无法关联到布局结果。");
            foreach(bool open in new[]{false,true}) {
                if(open) {processes.Add(Start(desktop,fixture,"FixtureC"));Wait(()=>Windows().Length==2);}
                var response=Call("apply_layout_and_close",new object[]{rule,missing},new object[0],open);
                Check((int)response["success"]==1 && (int)response["failed"]==1 && (int)response["closeRequested"]==1,"部分成功时关闭数量不符。");
                Wait(()=>Windows().Length==1);
                Check((string)Windows()[0]["title"]=="FixtureA","布局内窗口被关闭。");
            }
            var edge=Path.Combine(Path.GetDirectoryName(fixture),"msedge.exe");
            File.Copy(fixture,edge);
            foreach(var title in new[]{"Edge A","Edge B"}) processes.Add(Start(desktop,edge,title));
            processes.Add(Start(desktop,fixture,"FixturePending"));
            Wait(()=>Windows().Length==4);
            windows=Windows();
            var browsers=windows.Where(w=>((string)w["title"]).StartsWith("Edge ")).ToArray();
            Check(browsers.Length==2,"缺少模拟浏览器窗口。");
            var browserRule=new Map{{"id","old-edge"},{"matcher",browsers[0]["matcher"]},{"value",browsers[0]["value"]}};
            var activeRules=new object[]{rule,browserRule};
            var arranged=Call("open_windows",activeRules,true,new object[0]);
            Check((int)arranged["success"]==2 && Windows().Length==4,"未勾选关闭时应保留两个浏览器。");
            browsers=Windows().Where(w=>((string)w["title"]).StartsWith("Edge ")).ToArray();
            var responseClose=Call("apply_layout_and_close",activeRules,new object[0],true);
            var reports=((object[])responseClose["closeResults"]).Cast<Map>().ToArray();
            Check((int)responseClose["success"]==2 && reports.Length==2,"关闭范围超出预期。");
            var extra=reports.SingleOrDefault(e=>(string)e["id"]==(string)browsers[1]["id"]);
            Check(extra!=null && ((string)extra["state"]=="closed" || (string)extra["state"]=="hidden"),
                "多余浏览器关闭结果不符："+json.Serialize(reports));
            // WM_CLOSE 可能先隐藏窗口，再结束该测试进程。核验退出，而非只依赖瞬时可见性。
            int extraPid=int.Parse(((string)browsers[1]["id"]).Split(':')[1]);
            Check(processes.Single(p=>p.Id==extraPid).WaitForExit(5000),"多余浏览器进程未退出。");
            Check(reports.Any(e=>(string)e["title"]=="FixturePending" && (string)e["state"]=="pending"),"未报告仍打开的窗口。");
            Check(Windows().Any(w=>(string)w["id"]==(string)browsers[0]["id"]),"布局浏览器应保留。");
            Console.WriteLine("独立桌面通过：全部失败保护、部分成功、排列及启动布局的关闭范围。"); return 0;
        } catch(Exception e){Console.Error.WriteLine(e.GetBaseException());return 1;}
        finally {foreach(var p in processes) {if(!p.HasExited)p.Kill();p.Dispose();} if(service!=null)((IDisposable)service).Dispose();}
    }
}
