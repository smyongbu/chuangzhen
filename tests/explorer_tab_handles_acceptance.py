"""用自有离屏原生窗口复现非直属标签句柄；不操作用户资源管理器。"""
from pathlib import Path
import base64
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
baseline = "--baseline-ref" in sys.argv
revision = sys.argv[sys.argv.index("--baseline-ref") + 1] if baseline else ""
source = (subprocess.check_output(["git", "show", revision + ":window_manager/explorer_tabs.ps1"], cwd=ROOT).decode("utf-8")
          if baseline else (ROOT / "window_manager/explorer_tabs.ps1").read_text(encoding="utf-8"))
native = source.split("@'", 1)[1].split("'@", 1)[0]
fixture = r'''
public static class TabFixture {
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern IntPtr CreateWindowEx(int ex,string cls,string name,uint style,int x,int y,int w,int h,IntPtr parent,IntPtr menu,IntPtr instance,IntPtr param);
 [DllImport("user32.dll")] public static extern bool DestroyWindow(IntPtr hwnd);
 [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hwnd,int command);
 public static IntPtr Root(){return CreateWindowEx(0x08000080,"STATIC","",0x90000000,-32000,-32000,10,10,IntPtr.Zero,IntPtr.Zero,IntPtr.Zero,IntPtr.Zero);}
 public static IntPtr Child(IntPtr parent){return CreateWindowEx(0,"STATIC","",0x50000000,0,0,5,5,parent,IntPtr.Zero,IntPtr.Zero,IntPtr.Zero);}
}
'''
active = ("[ExplorerTabsNative]::FindWindowEx($root,[IntPtr]::Zero,'ShellTabWindowClass',$null).ToInt64()"
          if baseline else "[ExplorerTabsNative]::ActiveTab($root.ToInt64(),[long[]]@($tab.ToInt64()))")
checks = r'''
 if([ExplorerTabsNative]::ActiveTab($other.ToInt64(),[long[]]@($tab.ToInt64())) -ne 0){throw '不得接受另一窗口的标签'}
 [ExplorerTabsNative]::NewTab($root.ToInt64(),$tab.ToInt64())
 $rejected=$false
 try {[ExplorerTabsNative]::NewTab($other.ToInt64(),$tab.ToInt64())} catch {$rejected=$true}
 if(-not $rejected){throw '不得向另一窗口发送标签命令'}
 $second=[TabFixture]::Child($nested)
 if([ExplorerTabsNative]::ActiveTab($root.ToInt64(),[long[]]@($tab.ToInt64(),$second.ToInt64())) -ne 0){throw '可见标签歧义时不得猜测'}
 [void][TabFixture]::ShowWindow($tab,0)
 if([ExplorerTabsNative]::ActiveTab($root.ToInt64(),[long[]]@($tab.ToInt64(),$second.ToInt64())) -ne $second.ToInt64()){throw '应识别唯一可见的当前标签'}
 if([ExplorerTabsNative]::ActiveTab($root.ToInt64(),[long[]]@($root.ToInt64())) -ne $root.ToInt64()){throw '旧式单文件夹窗口无需切换标签'}
''' if not baseline else ""
script = "$ErrorActionPreference='Stop'\n$ProgressPreference='SilentlyContinue'\n[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)\nAdd-Type -TypeDefinition @'\n" + native + fixture + "\n'@\n" + r'''
$root=[TabFixture]::Root();$other=[TabFixture]::Root()
try {
 $nested=[TabFixture]::Child($root);$tab=[TabFixture]::Child($nested)
 if($root -eq [IntPtr]::Zero -or $tab -eq [IntPtr]::Zero){throw '测试窗口创建失败'}
 $active=ACTIVE
 if($active -ne $tab.ToInt64()){throw '非直属、类名变化的有效COM标签被误判为不支持标签'}
 CHECKS
 '通过：嵌套/类名变化的标签定位、单标签无须切换、跨窗口保护及歧义拒绝。'
} finally {
 [void][TabFixture]::DestroyWindow($root);[void][TabFixture]::DestroyWindow($other)
}
'''.replace("ACTIVE", active).replace("CHECKS", checks)
result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                         base64.b64encode(script.encode("utf-16le")).decode("ascii")],
                        capture_output=True, cwd=ROOT, timeout=25)
print((result.stdout + result.stderr).decode("utf-8-sig", errors="replace"))
sys.exit(result.returncode)
