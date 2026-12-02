"""整个窗口的显示器边界计算，使用物理像素并支持负坐标副屏。"""
import math
from .storage import validate_geometry


def contain(value, screen):
    value = {key: math.floor(number + 0.5) for key, number in validate_geometry(value).items()}
    left, top = math.ceil(screen["x"]), math.ceil(screen["y"])
    right, bottom = math.floor(screen["x"] + screen["width"]), math.floor(screen["y"] + screen["height"])
    width, height = min(value["width"], right-left), min(value["height"], bottom-top)
    return {"x": max(left, min(value["x"], right-width)),
            "y": max(top, min(value["y"], bottom-height)), "width": width, "height": height}


def avoid_taskbar(value, screen):
    """仅限制系统工作区实际预留的边；其余边仍允许出界。"""
    value = {key: math.floor(number + 0.5) for key, number in validate_geometry(value).items()}
    work = screen.get("work", screen)
    for pos, size in (("x", "width"), ("y", "height")):
        start = math.ceil(work[pos])
        end = math.floor(work[pos] + work[size])
        low = start > screen[pos]
        high = end < screen[pos] + screen[size]
        if not (low or high):
            continue
        value[size] = min(value[size], end-start)
        if low:
            value[pos] = max(start, value[pos])
        if high:
            value[pos] = min(end-value[size], value[pos])
    return value
