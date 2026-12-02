"""验收指定NAS单文件成品：原入口启动，不生成整套程序缓存。"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from PyInstaller.archive.readers import CArchiveReader


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", type=Path)
    args = parser.parse_args()
    exe = args.exe.resolve()
    if not str(exe).startswith("\\\\"):
        raise ValueError("此专项必须从NAS的UNC路径运行实际成品。")
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    from version import VERSION
    data = root / ".test-data" / ("nas-direct-" + VERSION)
    local = data / "隔离本机应用数据"
    local.mkdir(parents=True, exist_ok=True)
    cache = local / "WindowSettings" / "程序缓存"
    assert not cache.exists(), "请使用尚未生成程序缓存的隔离目录"
    archive = CArchiveReader(str(exe))
    pyz_name = next(name for name in archive.toc if name.endswith(".pyz"))
    modules = archive.open_embedded_archive(pyz_name).toc
    assert "network_launch" not in modules, "包内不应包含废弃的网络缓存启动模块"
    for attempt in (1, 2):
        target = data / ("隔离启动" + str(attempt))
        result = subprocess.run([str(exe), "--smoke-test", "--data-dir", str(target)],
                                env=dict(os.environ, LOCALAPPDATA=str(local)), timeout=180)
        assert result.returncode == 0, (attempt, result.returncode)
        normal = (target / "logs" / "正常运行.log").read_text(encoding="utf-8")
        assert "程序从原入口直接启动，不创建或启动本机程序缓存。" in normal
        assert "网络成品本机缓存校验通过" not in normal
        assert (target / "logs" / "错误.log").stat().st_size == 0
        assert not cache.exists(), "启动后不得生成本机整套程序缓存"
    print(json.dumps({"nas_direct_start": "passed", "webview2_runs": 2,
                      "cache_created": False, "old_cache_module_bundled": False,
                      "error_log_bytes": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
