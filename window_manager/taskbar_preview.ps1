param([switch]$ApplyOrder)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName Accessibility
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName UIAutomationClient
Add-Type -ReferencedAssemblies Accessibility -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using Accessibility;

public static class TaskbarReader {
    [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    public static extern IntPtr FindWindowEx(IntPtr parent, IntPtr previous, string className, string title);
    delegate bool EnumChild(IntPtr window, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr window, EnumChild callback, IntPtr data);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern int GetClassName(IntPtr window, System.Text.StringBuilder text, int size);
    [DllImport("oleacc.dll")] static extern int AccessibleObjectFromWindow(IntPtr window, uint objectId,
        ref Guid id, [MarshalAs(UnmanagedType.Interface)] out IAccessible result);

    [ComImport, Guid("56FDF342-FD6D-11D0-958A-006097C9A090"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface ITaskbarList { void HrInit(); void AddTab(IntPtr window); void DeleteTab(IntPtr window); }
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);

    public static IntPtr SingleWindow(string name) {
        var title = System.Text.RegularExpressions.Regex.Replace(name, @" - (?:1 个运行窗口|1 running window)$", "", System.Text.RegularExpressions.RegexOptions.IgnoreCase);
        if (title == name) return IntPtr.Zero;
        IntPtr found = IntPtr.Zero, next = IntPtr.Zero;
        while ((next = FindWindowEx(IntPtr.Zero, next, null, title)) != IntPtr.Zero) {
            if (!IsWindowVisible(next)) continue;
            // Explorer can expose several tab proxies with the host's exact caption.
            var className = new System.Text.StringBuilder(256);
            if (GetClassName(next, className, className.Capacity) == 0 ||
                className.ToString() == "Windows.Internal.Shell.TabProxyWindow") continue;
            if (found != IntPtr.Zero) return IntPtr.Zero;
            found = next;
        }
        return found;
    }

    public static void AppendButtons(string[] names, int offset) {
        var handles = Array.ConvertAll(names, SingleWindow);
        int missing = Array.IndexOf(handles, IntPtr.Zero);
        if (missing >= 0) throw new InvalidOperationException(String.Format(
            "预览中第 {0} 个图标无法对应到唯一的运行窗口，排序未开始。", offset + missing + 1));
        var list = (ITaskbarList)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("56FDF344-FD6D-11D0-958A-006097C9A090")));
        try {
            list.HrInit();
            for (int i = 0; i < handles.Length; i++) {
                var hwnd = handles[i];
                if (SingleWindow(names[i]) != hwnd) throw new InvalidOperationException(String.Format(
                    "预览中第 {0} 个图标对应的窗口在应用过程中发生了变化。", offset + i + 1));
                list.DeleteTab(hwnd);
                try { System.Threading.Thread.Sleep(50); }
                finally { list.AddTab(hwnd); }
                System.Threading.Thread.Sleep(75);
            }
        } finally { Marshal.ReleaseComObject(list); }
    }

    public class Button {
        public string name;
        public int x, y, width, height;
    }

    public static List<Button> ReadLegacy(IntPtr tray) {
        var buttons = new List<Button>();
        EnumChildWindows(tray, (window, data) => {
            var text = new System.Text.StringBuilder(64);
            GetClassName(window, text, text.Capacity);
            if (text.ToString() != "MSTaskListWClass") return true;
            IAccessible list;
            var id = typeof(IAccessible).GUID;
            if (AccessibleObjectFromWindow(window, 0xfffffffc, ref id, out list) != 0 || list == null) return true;
            try {
                int count = list.accChildCount;
                for (int i = 1; i <= count; i++) {
                    try {
                        var button = new Button { name = list.get_accName(i) };
                        list.accLocation(out button.x, out button.y, out button.width, out button.height, i);
                        if (!String.IsNullOrWhiteSpace(button.name) && button.width > 0 && button.height > 0)
                            buttons.Add(button);
                    } catch (COMException) {}
                }
            } finally { Marshal.ReleaseComObject(list); }
            return true;
        }, IntPtr.Zero);
        return buttons;
    }
}
"@
[void][TaskbarReader]::SetThreadDpiAwarenessContext([IntPtr](-4))
$element = [System.Windows.Automation.AutomationElement]
$scope = [System.Windows.Automation.TreeScope]
function Read-Bars {
    foreach ($class in 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd') {
        $handle = [IntPtr]::Zero
        while ($true) {
            $handle = [TaskbarReader]::FindWindowEx([IntPtr]::Zero, $handle, $class, $null)
            if ($handle -eq [IntPtr]::Zero) { break }
            try {
                $tray = $element::FromHandle($handle)
                $rect = $tray.Current.BoundingRectangle
                if ($rect.IsEmpty) { continue }
                $buttons = @([TaskbarReader]::ReadLegacy($handle) | ForEach-Object { $_ })
                if ($buttons.Count -eq 0) {
                    $condition = [System.Windows.Automation.PropertyCondition]::new($element::ClassNameProperty, 'Taskbar.TaskListButton')
                    $buttons = @(
                        foreach ($node in $tray.FindAll($scope::Descendants, $condition)) {
                            $item = $node.Current
                            $box = $item.BoundingRectangle
                            if (!$box.IsEmpty -and $item.Name) {
                                @{name=$item.Name; x=$box.X; y=$box.Y; width=$box.Width; height=$box.Height}
                            }
                        }
                    )
                }
                @{x=$rect.X; y=$rect.Y; width=$rect.Width; height=$rect.Height; buttons=@(if ($rect.Width -ge $rect.Height) {$buttons | Sort-Object y,x} else {$buttons | Sort-Object x,y})}
            } catch [System.Windows.Automation.ElementNotAvailableException] { continue }
        }
    }
}
$bars = @(Read-Bars)
if ($ApplyOrder) {
    [Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
    $request = [Console]::In.ReadToEnd() | ConvertFrom-Json
    function Select-Bar($bars) {
        $s = $request.screen
        $bars | Where-Object { $_.x -ge $s.x -and $_.y -ge $s.y -and
            $_.x+$_.width -le $s.x+$s.width -and $_.y+$_.height -le $s.y+$s.height } | Select-Object -First 1
    }
    function Same-Order($a,$b) {
        if ($a.Count -ne $b.Count) { return $false }
        for ($i=0; $i -lt $a.Count; $i++) { if ($a[$i] -cne $b[$i]) { return $false } }
        return $true
    }
    function Move-Order($from,$to) {
        $keep=0
        foreach ($name in $from) { if ($keep -lt $to.Count -and $name -ceq $to[$keep]) { $keep++ } }
        if ($keep -lt $to.Count) { [TaskbarReader]::AppendButtons($to[$keep..($to.Count-1)], $keep) }
    }
    $original=@($request.original)
    $wanted=@($request.names)
    $actual=@((Select-Bar $bars).buttons | ForEach-Object { $_.name })
    $ok=$false
    $reason="任务栏已变化，请按当前顺序重新预览。"
    if (Same-Order $actual $wanted) { $ok=$true }
    elseif (Same-Order $actual $original) {
        $reason="Windows 返回的任务栏顺序与预览不同。"
        try { Move-Order $actual $wanted } catch {
            $cause=$_.Exception.GetBaseException()
            if ($cause -is [InvalidOperationException]) { $reason=$cause.Message }
            else { $reason="Windows 处理任务栏按钮时返回错误（0x{0:X8}）。" -f $cause.HResult }
        }
        Start-Sleep -Milliseconds 200
        $bars=@(Read-Bars)
        $actual=@((Select-Bar $bars).buttons | ForEach-Object { $_.name })
        $ok=Same-Order $actual $wanted
        if (!$ok -and !(Same-Order $actual $original) -and (Same-Order @($actual|Sort-Object) @($original|Sort-Object))) {
            try { Move-Order $actual $original } catch {}
            Start-Sleep -Milliseconds 200
            $bars=@(Read-Bars)
            $restored=@((Select-Bar $bars).buttons | ForEach-Object { $_.name })
            if (Same-Order $restored $original) { $reason+=" 已恢复应用前的顺序。" }
            else { $reason+=" 已重新读取当前顺序，部分图标的位置可能已改变。" }
        }
    }
    ConvertTo-Json -InputObject @{ok=$ok;bars=$bars;error=$reason} -Compress -Depth 6
} else { ConvertTo-Json -InputObject $bars -Compress -Depth 5 }
