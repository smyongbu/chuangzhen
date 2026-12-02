"""从当前源码生成版本化Windows便携包；不上传、不修改用户配置。"""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys
import os
from version import VERSION

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / ".test-data" / ("portable-" + VERSION)
OUTPUT = Path(os.environ.get("WINDOW_SETTINGS_OUTPUT", ROOT.parent / "编译程序"))
NAME = "窗位-" + VERSION + "-windows-x64"


def main():
    if sys.platform != "win32":
        raise RuntimeError("需要Windows x64打包环境。")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    final = OUTPUT / NAME
    if not final.resolve().is_relative_to(OUTPUT.resolve()) or final.exists():
        raise RuntimeError("最终版本目录已存在或位置无效，不覆盖已有成品。")
    BUILD.mkdir(parents=True, exist_ok=True)
    numbers = tuple(map(int, VERSION.split("."))) + (0,)
    version_file = BUILD / "version-info.txt"
    strings = {"FileDescription": "窗位：窗口位置与布局", "FileVersion": VERSION,
               "ProductName": "窗位", "ProductVersion": VERSION, "OriginalFilename": "窗位.exe"}
    version_file.write_text("VSVersionInfo(ffi=FixedFileInfo(filevers=" + repr(numbers) + ",prodvers=" + repr(numbers) +
        ",mask=0x3f,flags=0,OS=0x40004,fileType=1,subtype=0,date=(0,0)),kids=[StringFileInfo([StringTable('080404b0',[" +
        ",".join("StringStruct(" + repr(key) + "," + repr(value) + ")" for key, value in strings.items()) +
        "])]),VarFileInfo([VarStruct('Translation',[2052,1200])])])", encoding="utf-8")
    command = [sys.executable, "-X", "utf8", "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed", "--name", "窗位",
               "--distpath", str(BUILD / "dist"), "--workpath", str(BUILD / "work"), "--specpath", str(BUILD),
               "--version-file", str(version_file), "--icon", str(ROOT / "web" / "app-icon.ico"), "--add-data", str(ROOT / "web") + ";web",
               "--add-data", str(ROOT / "window_manager/explorer_tabs.ps1") + ";window_manager",
               "--add-data", str(ROOT / "window_manager/taskbar_preview.ps1") + ";window_manager",
               "--collect-all", "webview", "--collect-all", "pythonnet", "--collect-all", "clr_loader",
               "--copy-metadata", "pywebview", "--hidden-import", "webview.platforms.winforms",
               "--hidden-import", "webview.platforms.edgechromium", str(ROOT / "app.py")]
    with (BUILD / "构建.log").open("w", encoding="utf-8") as log:
        subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)
    built = BUILD / "delivery"
    built.mkdir(exist_ok=True)
    shutil.copy2(BUILD / "dist" / "窗位.exe", built / "窗位.exe")
    exe = built / "窗位.exe"
    scan_script = (ROOT / "scan_build.ps1").read_text(encoding="utf-8-sig")
    scan = subprocess.run(["powershell.exe", "-NoProfile", "-Command", "& {\n" + scan_script + "\n} -Target $env:WINDOW_SETTINGS_SCAN_TARGET"],
                          env=dict(os.environ, WINDOW_SETTINGS_SCAN_TARGET=str(built)), capture_output=True, timeout=300)
    (BUILD / "安全扫描.log").write_bytes(scan.stdout + scan.stderr)
    if scan.returncode:
        raise RuntimeError("Defender构建扫描未通过，停止执行与交付，请查看安全扫描日志。")
    for mode in ("check", "smoke-test"):
        result = subprocess.run([str(exe), "--" + mode, "--data-dir", str(BUILD / mode)], cwd=BUILD, timeout=65)
        if result.returncode:
            raise RuntimeError("成品" + mode + "检查失败，请查看隔离测试日志。")
    failure_dir = BUILD / "failure-check"
    failure = subprocess.run([str(exe), "--check", "--diagnostic-failure", "--data-dir", str(failure_dir)], cwd=BUILD, timeout=20)
    failure_log = (failure_dir / "logs/错误.log").read_text(encoding="utf-8")
    if failure.returncode != 1 or "启动检查 失败" not in failure_log or "RuntimeError" not in failure_log:
        raise RuntimeError("成品可控失败日志检查未通过。")
    shutil.copytree(built, final)
    shutil.copy2(ROOT / "THIRD_PARTY.md", final / "第三方说明.md")
    shutil.copytree(ROOT / "third_party", final / "licenses")
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        shutil.copy2(python_license, final / "licenses" / "Python-LICENSE.txt")
    (final / "使用说明.txt").write_text(
        "窗位 " + VERSION + " · Windows x64便携版\n\n双击 窗位.exe。运行库已压缩内嵌，不再需要_internal目录。\n"
        "保留同目录校验清单和说明；运行时在本机临时目录解压运行库，正常退出后自动清理。\n"
        "不需要安装Python。系统需要Microsoft Edge WebView2 Runtime及.NET Framework 4.8。\n"
        "直接从所打开的位置运行，不复制整套程序至本机缓存或切换到缓存EXE；旧版本缓存保留不自动删除。\n"
        "配置保存在当前用户的本地应用数据WindowSettings目录；正常运行.log与错误.log直接写入所打开的软件文件夹。\n"
        "资源管理器原生标签恢复需要Windows 11 22H2及以上；已有布局需重新保存才能记录标签。\n"
        "0.3.10新增七种预制布局，点击分区预览，再点击应用调整窗口。\n"
        "0.3.9复用标签桥接进程以减少重复启动开销，当前窗口清单约每3秒自动更新，编辑和拖动时保留草稿。\n"
        "0.3.8已有用户Win11标签恢复及未报毒反馈；本版实际性能和系统防护结果仍需在目标设备复测。\n",
        encoding="utf-8-sig")
    manifest = {str(file.relative_to(final)): hashlib.sha256(file.read_bytes()).hexdigest()
                for file in sorted(final.rglob("*")) if file.is_file()}
    (final / "程序校验.json").write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    for mode in ("check", "smoke-test"):
        result = subprocess.run([str(final / "窗位.exe"), "--" + mode, "--data-dir", str(BUILD / ("final-" + mode))], cwd=BUILD, timeout=180)
        if result.returncode:
            raise RuntimeError("最终交付路径" + mode + "检查失败，请查看隔离日志。")
    files = [file for file in final.rglob("*") if file.is_file()]
    print(json.dumps({"version": VERSION, "directory": str(final), "files": len(files),
                      "bytes": sum(file.stat().st_size for file in files)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
