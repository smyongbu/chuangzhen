"""UTF-8 分流日志。日志不包含窗口标题、程序路径或完整用户输入。"""
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
import logging
import os
import time
import traceback
import uuid


def default_data_dir():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "WindowSettings"


class _NormalOnly(logging.Filter):
    def filter(self, record):
        return record.levelno < logging.WARNING


class _PrivateFormatter(logging.Formatter):
    def format(self, record):
        if not hasattr(record, "operation_id"):
            record.operation_id = "-"
        return super().format(record)

    def formatException(self, exc_info):
        # 保留全部调用栈的模块、行号和函数，不把磁盘路径及异常中的用户参数写进日志。
        lines = ["异常调用栈："]
        for item in traceback.extract_tb(exc_info[2]):
            lines.append(f"  {Path(item.filename).name}:{item.lineno} {item.name}")
        lines.append(f"异常类型：{exc_info[0].__name__}")
        if exc_info[0].__module__ in {"window_manager.native", "window_manager.storage"} or exc_info[0].__name__ == "StartupError":
            # 这两类公开错误由后端静态中文文案构成，不含窗口标题或原始输入。
            lines.append("原因：" + str(exc_info[1]))
        code = getattr(exc_info[1], "winerror", None) or getattr(exc_info[1], "errno", None)
        if code is not None:
            lines.append(f"系统错误码：{code}")
        return "\n".join(lines)


def create_logger(data_dir=None, log_dir=None):
    folder = Path(log_dir) if log_dir is not None else Path(data_dir or default_data_dir()) / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("window_settings." + uuid.uuid4().hex)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    formatter = _PrivateFormatter("%(asctime)s %(levelname)s %(name)s 操作=%(operation_id)s %(message)s")
    for name, level in (("正常运行.log", logging.INFO), ("错误.log", logging.WARNING)):
        handler = RotatingFileHandler(folder / name, maxBytes=512 * 1024, backupCount=1, encoding="utf-8")
        handler.setLevel(level)
        handler.setFormatter(formatter)
        if level == logging.INFO:
            handler.addFilter(_NormalOnly())
        logger.addHandler(handler)
    return logger


def application_log_dir(data_dir, explicit=None, isolated=False):
    """测试保持隔离；普通启动的日志位于用户打开的软件文件夹。"""
    import sys
    if explicit is not None:
        return Path(explicit)
    if isolated:
        return Path(data_dir) / "logs"
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]


def close_logger(logger):
    for handler in list(logger.handlers):
        handler.flush()
        handler.close()
        logger.removeHandler(handler)


@contextmanager
def operation(logger, action):
    op_id = uuid.uuid4().hex[:12]
    started = time.monotonic()
    logger.info("%s 开始", action, extra={"operation_id": op_id})
    try:
        yield op_id
    except Exception:
        logger.exception("%s 失败；耗时 %.3f 秒", action, time.monotonic() - started,
                         extra={"operation_id": op_id})
        raise
    else:
        logger.info("%s 完成；耗时 %.3f 秒", action, time.monotonic() - started,
                    extra={"operation_id": op_id})
