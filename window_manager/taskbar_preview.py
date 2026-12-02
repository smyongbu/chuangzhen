"""Read taskbar accessibility metadata without capturing pixels."""
import json
from pathlib import Path
import subprocess
import threading
import time


class TaskbarPreview:
    def __init__(self):
        self.reader_lock = threading.Lock()
        self.bars = []
        self.next_read = 0
        self.worker = None

    def snapshot(self, screens):
        bars = self.bars
        now = time.monotonic()
        if now >= self.next_read and (self.worker is None or not self.worker.is_alive()):
            self.next_read = now + 3
            self.worker = threading.Thread(target=self._refresh, daemon=True, name="taskbar-accessibility")
            self.worker.start()

        def on_screen(screen):
            for bar in bars:
                if (screen["x"] <= bar["x"] and bar["x"] + bar["width"] <= screen["x"] + screen["width"]
                        and screen["y"] <= bar["y"] and bar["y"] + bar["height"] <= screen["y"] + screen["height"]):
                    return bar
            return None

        return [{**screen, "taskbarPreview": on_screen(screen)} for screen in screens]

    def _run(self, request=None):
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy",
                   "Bypass", "-File", str(Path(__file__).with_suffix(".ps1"))]
        if request:
            command.append("-ApplyOrder")
        result = subprocess.run(command, input=json.dumps(request) if request else None,
                                capture_output=True, encoding="utf-8", errors="replace",
                                timeout=60 if request else 5, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        return json.loads(result.stdout)

    def _refresh(self):
        with self.reader_lock:
            try:
                self.bars = self._run()
            except (OSError, subprocess.SubprocessError, ValueError):
                pass

    def apply_order(self, screen, original, names):
        with self.reader_lock:
            result = self._run(dict(screen=screen, original=original, names=names))
            self.bars = result["bars"]
            if not result["ok"]:
                raise ValueError(result["error"])
            return self.snapshot([screen])[0]["taskbarPreview"]
