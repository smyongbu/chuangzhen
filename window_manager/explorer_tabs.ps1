# 固定本机桥：通过标准输入接收JSON，不拼接路径为命令，不使用剪贴板或全局键盘。
param([switch]$Server)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
[ComImport,Guid("000214E2-0000-0000-C000-000000000046"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface TabBrowser { [PreserveSig] int GetWindow(out IntPtr hwnd); }
[ComImport,Guid("6D5140C1-7436-11CE-8034-00AA006009FA"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface TabProvider { [PreserveSig] int QueryService(ref Guid service,ref Guid iid,[MarshalAs(UnmanagedType.Interface)] out TabBrowser browser); }
public static class ExplorerTabsNative {
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern IntPtr FindWindowEx(IntPtr parent,IntPtr after,string cls,string name);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr hwnd,System.Text.StringBuilder text,int count);
 [DllImport("user32.dll",SetLastError=true)] public static extern bool PostMessage(IntPtr hwnd,uint message,IntPtr w,IntPtr l);
 [DllImport("user32.dll")] public static extern bool IsChild(IntPtr parent,IntPtr child);
 [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
 [DllImport("user32.dll")] public static extern IntPtr SendMessageTimeout(IntPtr hwnd,uint message,IntPtr w,IntPtr l,uint flags,uint timeout,out IntPtr result);
 public static long Tab(object view) {
  var provider=(TabProvider)view; var guid=new Guid("000214E2-0000-0000-C000-000000000046");
  TabBrowser browser; IntPtr hwnd;
  if(provider.QueryService(ref guid,ref guid,out browser)!=0||browser==null||browser.GetWindow(out hwnd)!=0) return 0;
  return hwnd.ToInt64();
 }
 public static void Select(long hwnd,int index) { IntPtr result; if(SendMessageTimeout(new IntPtr(hwnd),0x111,new IntPtr(0xA221),new IntPtr(index+1),2,1000,out result)==IntPtr.Zero) throw new Exception("切换资源管理器标签超时。"); }
 public static bool IsExplorer(long hwnd) { var name=new System.Text.StringBuilder(256);GetClassName(new IntPtr(hwnd),name,256);return name.ToString()=="CabinetWClass"||name.ToString()=="ExploreWClass"; }
 public static int TabCount(long hwnd) { int count=0;IntPtr child=IntPtr.Zero;while((child=FindWindowEx(new IntPtr(hwnd),child,"ShellTabWindowClass",null))!=IntPtr.Zero)count++;return count; }
 // COM标签句柄必须属于目标窗口；不把固定类名及直属层级当成支持标签的条件。
 public static long ActiveTab(long owner,long[] tabs) {
  var parent=new IntPtr(owner);var valid=new System.Collections.Generic.List<long>();
  foreach(var tab in tabs) if(tab!=0&&(tab==owner||IsChild(parent,new IntPtr(tab)))) valid.Add(tab);
  if(valid.Count==1)return valid[0];
  long direct=FindWindowEx(parent,IntPtr.Zero,"ShellTabWindowClass",null).ToInt64();
  if(valid.Contains(direct))return direct;
  long visible=0;int count=0;
  foreach(var tab in valid)if(IsWindowVisible(new IntPtr(tab))){visible=tab;count++;}
  return count==1?visible:0;
 }
 public static void NewTab(long owner,long tab) {
  if(tab==0||tab==owner||!IsChild(new IntPtr(owner),new IntPtr(tab)))throw new Exception("未找到属于目标窗口的标签句柄，请刷新窗口后重试。");
  if(!PostMessage(new IntPtr(tab),0x111,new IntPtr(0xA21B),IntPtr.Zero))
   throw new Exception("新建标签消息失败，Windows错误码："+Marshal.GetLastWin32Error()+"。请检查两个程序的运行权限。");
 }
}
'@
$shell = New-Object -ComObject Shell.Application
function Location([string]$path) {
 $canonical=$path.ToLowerInvariant() -replace '^shell:',''
 if($canonical -in @('::{679f85cb-0220-4080-b29b-5540cc05aab6}','::{f874310e-b6b7-47dc-bc84-b9e6b38f5903}','::{20d04fe0-3aea-1069-a2d8-08002b30309d}','::{f02c1a0d-be21-4350-88b0-7367fc96ef3c}','::{208d2c60-3aea-1069-a2d7-08002b30309d}')){return $canonical}
 return $path
}
function BuiltIn([string]$path) {
 return $path -in @('::{679f85cb-0220-4080-b29b-5540cc05aab6}','::{f874310e-b6b7-47dc-bc84-b9e6b38f5903}','::{20d04fe0-3aea-1069-a2d8-08002b30309d}','::{f02c1a0d-be21-4350-88b0-7367fc96ef3c}','::{208d2c60-3aea-1069-a2d7-08002b30309d}')
}
function Views([long]$owner=0, [bool]$withTabs=$true) {
 $rows=@()
 foreach($view in $shell.Windows()) { try {
  if($view.FullName -notlike '*\explorer.exe') {continue}
  $hwnd=[long]$view.HWND
  if($owner -and $hwnd -ne $owner) {continue}
  $tab=if($withTabs){[ExplorerTabsNative]::Tab($view)}else{0}
  $location='';try {$location=Location ([string]$view.Document.Folder.Self.Path)} catch {}
  if(-not $location) {
   # 虚拟页面尚无Folder对象时，只接受可识别的内置位置URL，不按空白页或显示名称猜测。
   try {
    $candidate=Location ([string]$view.LocationURL)
    if(BuiltIn $candidate){$location=$candidate}
    elseif(-not $withTabs -and $candidate.StartsWith('file:',[StringComparison]::OrdinalIgnoreCase)){
     $uri=[uri]$candidate
     if($uri.IsFile -and [IO.Path]::IsPathRooted($uri.LocalPath)){$location=$uri.LocalPath}
    }
   } catch {}
  }
  $rows+= [pscustomobject]@{hwnd=$hwnd;tab=$tab;path=$location;view=$view}
 } catch { if($owner) {throw '无法完整读取目标资源管理器标签。'} } }
 return $rows
}
function Snapshot([bool]$withTabs) {
 if(-not $withTabs){
  foreach($row in @(Views 0 $false)){@{hwnd=$row.hwnd;path=$row.path}}
  return
 }
 $result=@()
 foreach($group in @(Views) | Group-Object hwnd) {
  $rows=@($group.Group)
  $active=[ExplorerTabsNative]::ActiveTab([long]$group.Name,[long[]]@($rows | ForEach-Object {$_.tab}))
  $index=0
  for($i=0;$i -lt $rows.Count;$i++){if($rows[$i].tab -eq $active){$index=$i;break}}
  $paths=@($rows | ForEach-Object {$_.path})
  if(-not $active -and $rows.Count -gt 1){$paths+=,''}
  if([ExplorerTabsNative]::TabCount([long]$group.Name) -gt $rows.Count){$paths+=,''}
  $result += @{hwnd=[long]$group.Name;path=$rows[$index].path;tabs=$paths;activeTab=$index}
 }
 return $result
}
function OpenFolderWindow([string]$argument, [string]$folderPath) {
 # 新登录会话还没有文件夹窗口时，由系统文件夹动词创建第一个可导航窗口。
 if($folderPath -and @(Views 0 $false).Count -eq 0){
  $shell.ShellExecute($folderPath,'','','opennewwindow',1)
  return
 }
 # QTTabBar 自身新建独立窗口时使用的一次性标志，由首次导航消费。
 $key=$null
 $armed=$false
 try {
  $capture=[Microsoft.Win32.Registry]::GetValue('HKEY_CURRENT_USER\Software\QTTabBar\Config\Window','CaptureNewWindows',0)
  $cls=[Microsoft.Win32.Registry]::GetValue('HKEY_CLASSES_ROOT\QTTabBarLib.QTTabBarClass\CLSID','',$null)
  if($capture -eq 1 -and $cls -eq '{D2BF470E-ED1C-487F-A333-2BD8835EB6CE}'){
   try {$key=[Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Shared',$true)}
   catch [System.UnauthorizedAccessException] {$key=$null}
   catch [System.Security.SecurityException] {$key=$null}
   if($key){
    $prior=$key.GetValue('SkipNextCapture',$null)
    if($null -eq $prior -or ($prior -is [int] -and $prior -eq 0)){
     $key.SetValue('SkipNextCapture',1,[Microsoft.Win32.RegistryValueKind]::DWord)
     $armed=$true
    }
   }
  }
  # 单文件夹分支：直接启动 Explorer，避免 Shell 转交给无窗口的已有进程。
  $start=New-Object Diagnostics.ProcessStartInfo
  $start.FileName=[IO.Path]::Combine($env:WINDIR,'explorer.exe')
  $start.Arguments='/separate,'+$argument
  $start.UseShellExecute=$false
  $process=[Diagnostics.Process]::Start($start)
  $process.Dispose()
  if($armed){
   $timer=[Diagnostics.Stopwatch]::StartNew()
   do {
    $consumed=$key.GetValue('SkipNextCapture') -ne 1
    if(-not $consumed){Start-Sleep -Milliseconds 80}
   } while(-not $consumed -and $timer.ElapsedMilliseconds -lt 5000)
  }
 } finally {
  if($key){
   try {
    if($armed -and (-not $consumed -or $key.GetValue('SkipNextCapture') -eq 0)){
     if($null -eq $prior){$key.DeleteValue('SkipNextCapture',$false)}
     else {$key.SetValue('SkipNextCapture',$prior)}
    }
   } finally {$key.Close()}
  }
 }
}
function Invoke-Request($request) {
try {
 if($request.mode -eq 'snapshot') { $data=@(Snapshot ([bool]$request.withTabs)) }
 elseif($request.mode -eq 'openFolder') {
  OpenFolderWindow $request.argument $request.folderPath
  $data=$true
 }
 elseif($request.mode -eq 'restore') {
  $hwnd=[long]$request.hwnd
  if(-not [ExplorerTabsNative]::IsExplorer($hwnd)){throw '目标资源管理器窗口已关闭。'}
  $desired=@($request.tabs)
  if($desired.Count -lt 1 -or $desired.Count -gt 40){throw '资源管理器标签数量无效。'}
  foreach($path in $desired) {
   if(BuiltIn $path) {
    if(-not $shell.NameSpace([string]$path)){throw '当前系统无法打开布局中的内置位置。'}
   } elseif(-not [IO.Directory]::Exists($path)){throw '布局中的文件夹不存在或暂时无法访问。'}
  }
  $rows=@(Views $hwnd);$used=@{};$matched=@()
  foreach($path in $desired) {
   $entry=@($rows | Where-Object {$_.path -ieq $path -and -not $used.ContainsKey([string]$_.tab)}) | Select-Object -First 1
   if(-not $entry) {
    $before=@($rows | ForEach-Object {$_.tab})
    $active=[ExplorerTabsNative]::ActiveTab($hwnd,[long[]]$before)
    [ExplorerTabsNative]::NewTab($hwnd,$active)
    $until=[DateTime]::UtcNow.AddSeconds(5);$entry=$null
    do {
     Start-Sleep -Milliseconds 80
     $rows=@(Views $hwnd)
     $new=@($rows | Where-Object {$_.tab -notin $before})
     if($new.Count -eq 1){$entry=$new[0];break}
     if($new.Count -gt 1){throw '检测到同时新建的多个标签，请停止操作后重试。'}
    } while([DateTime]::UtcNow -lt $until)
    if(-not $entry){throw '等待资源管理器新标签超时。'}
    $destination=if(BuiltIn $path){'shell:'+$path}else{$path}
    $entry.view.Navigate2([string]$destination)
    $until=[DateTime]::UtcNow.AddSeconds(5);$tab=$entry.tab
    do {
     Start-Sleep -Milliseconds 80
     $rows=@(Views $hwnd);$entry=@($rows | Where-Object {$_.tab -eq $tab -and $_.path -ieq $path}) | Select-Object -First 1
    } while(-not $entry -and [DateTime]::UtcNow -lt $until)
    if(-not $entry){throw '标签未能打开指定文件夹。'}
   }
   $used[[string]$entry.tab]=$true;$matched+=,$entry
  }
  $target=$matched[[int]$request.activeTab].tab
  $handles=[long[]]@($rows | ForEach-Object {$_.tab})
  for($i=0;$i -lt $rows.Count;$i++) {
   if([ExplorerTabsNative]::ActiveTab($hwnd,$handles) -eq $target){break}
   [ExplorerTabsNative]::Select($hwnd,$i)
   $until=[DateTime]::UtcNow.AddSeconds(1)
   do {Start-Sleep -Milliseconds 60} while([ExplorerTabsNative]::ActiveTab($hwnd,$handles) -ne $target -and [DateTime]::UtcNow -lt $until)
  }
  if([ExplorerTabsNative]::ActiveTab($hwnd,$handles) -ne $target){throw '无法恢复当前标签，目标标签句柄或窗口结构不兼容。'}
  $data=@{restored=$desired.Count}
 } else {throw '资源管理器请求无效。'}
 @{ok=$true;data=$data} | ConvertTo-Json -Depth 12 -Compress
} catch {
 @{ok=$false;error=$_.Exception.Message} | ConvertTo-Json -Compress
}
}
if($Server) {
 while(($line=[Console]::In.ReadLine()) -ne $null) {
  try {Invoke-Request ($line | ConvertFrom-Json)} catch {@{ok=$false;error='资源管理器请求格式无效。'} | ConvertTo-Json -Compress}
  [Console]::Out.Flush()
 }
} else {
 Invoke-Request ([Console]::In.ReadToEnd() | ConvertFrom-Json)
}
