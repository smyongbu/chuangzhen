"""生成可直接复制的 C# 桌面版，运行时使用系统 .NET Framework 和 WebView2。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from version import VERSION

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / "windows-host" / "WindowSettings.csproj"


def main():
    parent = Path(os.environ.get("WINDOW_SETTINGS_OUTPUT", ROOT.parent / "编译程序")).resolve()
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / f"窗阵-{VERSION}-windows-x64"
    if destination.exists():
        raise FileExistsError(f"该版本已存在：{destination}")
    tests = ROOT / ".test-data"
    tests.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="csharp-build-", dir=tests) as build_dir:
        build = Path(build_dir)
        output = build / "output"
        # WebView2 退出后可能短暂持有配置文件。保留独立验收目录供检查日志。
        profiles = Path(tempfile.mkdtemp(prefix="csharp-acceptance-", dir=tests))
        subprocess.run(["dotnet", "build", str(PROJECT), "-c", "Release", "-o", str(output)], check=True)
        with tempfile.TemporaryDirectory(prefix=".窗阵构建-", dir=parent) as staging:
            package = Path(staging) / destination.name
            package.mkdir()
            shutil.copyfile(output / "窗阵.exe", package / "窗阵.exe")
            state = dict(presets=[], displayUnit="px", batchLayouts=[], activeRules=[], autoEnabled=False, closeOtherWindows=False,
                         activeOrder=[], startupLayoutEnabled=False, theme="system", activeLayoutId=None)
            (package / "settings.json").write_text(json.dumps({"version": 5, "state": state}, indent=2), encoding="utf-8")
            subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(ROOT / "scan_build.ps1"), "-Target", str(package), "-Executable", "窗阵.exe"], check=True)
            exe = str(package / "窗阵.exe")
            subprocess.run([exe, "--check"], check=True, timeout=30)
            subprocess.run([exe, "--smoke-test", str(profiles / "smoke")], check=True, timeout=60)
            package.rename(destination)
        subprocess.run([str(destination / "窗阵.exe"), "--smoke-test", str(profiles / "final")], check=True, timeout=60)
    print(destination)


if __name__ == "__main__":
    main()
