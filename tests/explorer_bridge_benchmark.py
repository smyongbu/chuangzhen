"""只读测量标签快照开销，不输出任何文件夹路径。"""
from pathlib import Path
import json
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from window_manager.explorer_tabs import folder_snapshots

times = []
for _ in range(3):
    start = time.perf_counter()
    folder_snapshots()
    times.append(round(time.perf_counter() - start, 3))
print(json.dumps({"snapshot_seconds": times}, ensure_ascii=False))
