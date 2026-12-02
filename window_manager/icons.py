"""读取窗口自身图标，输出小尺寸 PNG；缓存中不保留任何原生资源。"""
from collections import OrderedDict
from dataclasses import dataclass
import base64
import ctypes
from ctypes import wintypes as W
import os
import struct
import threading
import time
import zlib

ICON_SIZE = 32
MAX_DATA_URL = 64 * 1024
WM_GETICON = 0x007F
SMTO_FLAGS = 0x0002 | 0x0020  # ABORTIFHUNG | ERRORONEXIT
MESSAGE_TIMEOUT_MS = 80


@dataclass(frozen=True)
class IconImage:
    url: str = ""
    background: str = "light"


def _background_hint(rgba):
    """仅为透明浅色单色前景建议深底；不改变图标像素或完整底色图标。"""
    if len(rgba) != ICON_SIZE * ICON_SIZE * 4:
        return "light"
    def linear(channel):
        value = channel / 255
        return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4
    weight = luminance_sum = bright_weight = chroma_sum = 0.0
    clear_pixels = 0
    for index in range(0, len(rgba), 4):
        red, green, blue, alpha = rgba[index:index + 4]
        opacity = alpha / 255
        clear_pixels += alpha <= 32
        if not opacity:
            continue
        luminance = .2126 * linear(red) + .7152 * linear(green) + .0722 * linear(blue)
        weight += opacity
        luminance_sum += luminance * opacity
        bright_weight += opacity if luminance >= .6 else 0
        chroma_sum += (max(red, green, blue) - min(red, green, blue)) / 255 * opacity
    # 背景完整的圆形/圆角图标也会有透明边角，不能仅凭边角透明就加深底。
    if (weight < 8 or weight / (ICON_SIZE * ICON_SIZE) > .7
            or clear_pixels / (ICON_SIZE * ICON_SIZE) < .3):
        return "light"
    return "dark" if (luminance_sum / weight >= .72 and bright_weight / weight >= .8
                      and chroma_sum / weight <= .08) else "light"


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG),
                ("biPlanes", W.WORD), ("biBitCount", W.WORD), ("biCompression", W.DWORD),
                ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG),
                ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", W.DWORD * 3)]


def _rgba_from_backgrounds(black, white):
    """从黑白底绘制结果恢复透明度，兼容旧式 AND 掩码和预乘 alpha 图标。"""
    if len(black) != len(white) or len(black) % 4:
        raise ValueError("图标像素无效。")
    rgba = bytearray(len(black))
    for i in range(0, len(black), 4):
        differences = sorted(white[i + c] - black[i + c] for c in range(3))
        alpha = 255 - max(0, min(255, differences[1]))
        for target, source in ((0, 2), (1, 1), (2, 0)):
            rgba[i + target] = min(255, (black[i + source] * 255 + alpha // 2) // alpha) if alpha else 0
        rgba[i + 3] = alpha
    return bytes(rgba)


def _png_url(rgba, size=ICON_SIZE):
    if size != ICON_SIZE or len(rgba) != size * size * 4:
        raise ValueError("图标大小无效。")
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    rows = b"".join(b"\0" + rgba[y * size * 4:(y + 1) * size * 4] for y in range(size))
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(rows))
           + chunk(b"IEND", b""))
    result = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    return result if len(result) <= MAX_DATA_URL else ""


class Win32IconAPI:
    def __init__(self):
        if os.name != "nt":
            raise OSError("读取应用图标需要 Windows。")
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        self.shell = ctypes.WinDLL("shell32", use_last_error=True)
        def declare(dll, name, args, result):
            fn = getattr(dll, name)
            fn.argtypes, fn.restype = args, result
            return fn
        declare(self.user, "SendMessageTimeoutW", [W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT,
                                                 W.UINT, ctypes.POINTER(ctypes.c_size_t)], W.LPARAM)
        declare(self.user, "IsWindow", [W.HWND], W.BOOL)
        declare(self.user, "CopyIcon", [W.HICON], W.HICON)
        declare(self.user, "DestroyIcon", [W.HICON], W.BOOL)
        declare(self.user, "DrawIconEx", [W.HDC, ctypes.c_int, ctypes.c_int, W.HICON,
                                        ctypes.c_int, ctypes.c_int, W.UINT, W.HBRUSH, W.UINT], W.BOOL)
        class_name = "GetClassLongPtrW" if ctypes.sizeof(ctypes.c_void_p) == 8 else "GetClassLongW"
        self.get_class_icon = declare(self.user, class_name, [W.HWND, ctypes.c_int], ctypes.c_size_t)
        declare(self.gdi, "CreateCompatibleDC", [W.HDC], W.HDC)
        declare(self.gdi, "DeleteDC", [W.HDC], W.BOOL)
        declare(self.gdi, "CreateDIBSection", [W.HDC, ctypes.POINTER(BITMAPINFO), W.UINT,
                                              ctypes.POINTER(ctypes.c_void_p), W.HANDLE, W.DWORD], W.HBITMAP)
        declare(self.gdi, "SelectObject", [W.HDC, W.HANDLE], W.HANDLE)
        declare(self.gdi, "DeleteObject", [W.HANDLE], W.BOOL)
        declare(self.gdi, "GdiFlush", [], W.BOOL)
        declare(self.shell, "ExtractIconExW", [W.LPCWSTR, ctypes.c_int, ctypes.POINTER(W.HICON),
                                               ctypes.POINTER(W.HICON), W.UINT], W.UINT)

    def window_icon(self, hwnd):
        """返回借用句柄；超时不能认定目标没有图标，因此不触发 EXE 回退。"""
        if not self.user.IsWindow(hwnd):
            return "unavailable", 0
        complete = True
        # 大图标提供足够分辨率；小图标是应用显式设置的标题栏图标。
        for kind in (1, 0):
            reply = ctypes.c_size_t()
            if not self.user.SendMessageTimeoutW(hwnd, WM_GETICON, kind, 96, SMTO_FLAGS,
                                                MESSAGE_TIMEOUT_MS, ctypes.byref(reply)):
                complete = False
                break
            if reply.value:
                return "found", reply.value
        # GetClassLongPtr 不向目标线程发送消息，窗口无响应时仍可尝试。
        for index in (-14, -34):  # GCLP_HICON, GCLP_HICONSM
            icon = self.get_class_icon(hwnd, index)
            if icon:
                return "found", icon
        if not self.user.IsWindow(hwnd):
            complete = False
        return ("absent" if complete else "unavailable"), 0

    def copy_icon(self, icon):
        return self.user.CopyIcon(icon)

    def destroy_icon(self, icon):
        self.user.DestroyIcon(icon)

    def extract_icon(self, exe):
        """ExtractIconEx 返回的每个句柄均归调用方所有，不加载目标程序代码。"""
        large, small = W.HICON(), W.HICON()
        count = self.shell.ExtractIconExW(exe, 0, ctypes.byref(large), ctypes.byref(small), 1)
        handles = tuple(dict.fromkeys(icon for icon in (large.value, small.value) if icon))
        if count in (0, 0xFFFFFFFF):
            for icon in handles:
                self.destroy_icon(icon)
            return ()
        return handles

    def render(self, icon):
        return self.render_image(icon).url

    def render_image(self, icon):
        dc = bitmap = previous = None
        try:
            dc = self.gdi.CreateCompatibleDC(None)
            if not dc:
                return IconImage()
            info = BITMAPINFO()
            info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            info.bmiHeader.biWidth, info.bmiHeader.biHeight = ICON_SIZE, -ICON_SIZE
            info.bmiHeader.biPlanes, info.bmiHeader.biBitCount = 1, 32
            bits = ctypes.c_void_p()
            bitmap = self.gdi.CreateDIBSection(dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
            if not bitmap or not bits.value:
                return IconImage()
            previous = self.gdi.SelectObject(dc, bitmap)
            if not previous or previous == ctypes.c_void_p(-1).value:
                previous = None
                return IconImage()
            backgrounds = []
            for background in (0, 255):
                ctypes.memset(bits, background, ICON_SIZE * ICON_SIZE * 4)
                if not self.user.DrawIconEx(dc, 0, 0, icon, ICON_SIZE, ICON_SIZE, 0, None, 3):
                    return IconImage()
                # DIB 内存只能在 GDI 完成绘制后读取。
                if not self.gdi.GdiFlush():
                    return IconImage()
                backgrounds.append(ctypes.string_at(bits, ICON_SIZE * ICON_SIZE * 4))
            rgba = _rgba_from_backgrounds(*backgrounds)
            return IconImage(_png_url(rgba), _background_hint(rgba))
        finally:
            if previous:
                self.gdi.SelectObject(dc, previous)
            if bitmap:
                self.gdi.DeleteObject(bitmap)
            if dc:
                self.gdi.DeleteDC(dc)


class IconProvider:
    """有界、短期缓存确保轮询不反复发送图标消息；失败不影响窗口功能。"""
    def __init__(self, api=None, clock=time.monotonic, max_entries=128):
        self.api = api if api is not None else Win32IconAPI()
        self.clock = clock
        self.max_entries = max(1, min(int(max_entries), 256))
        self._windows = OrderedDict()
        self._executables = OrderedDict()
        self._lock = threading.RLock()

    def _get(self, cache, key):
        value = cache.get(key)
        if value is None:
            return None
        expires, result = value
        if self.clock() >= expires:
            del cache[key]
            return None
        cache.move_to_end(key)
        return result

    def _put(self, cache, key, result, ttl):
        cache[key] = (self.clock() + ttl, result)
        cache.move_to_end(key)
        while len(cache) > self.max_entries:
            cache.popitem(last=False)
        return result

    @staticmethod
    def _valid_image(image):
        if (not isinstance(image, IconImage) or not isinstance(image.url, str)
                or not image.url.startswith("data:image/png;base64,") or len(image.url) > MAX_DATA_URL):
            return IconImage()
        return IconImage(image.url, "dark" if image.background == "dark" else "light")

    def _borrowed_image(self, icon):
        owned = self.api.copy_icon(icon)
        if not owned:
            return IconImage()
        try:
            return self._valid_image(self.api.render_image(owned))
        finally:
            self.api.destroy_icon(owned)

    def _borrowed(self, icon):
        return self._borrowed_image(icon).url

    def _executable_image(self, exe):
        if not isinstance(exe, str) or not exe or len(exe) > 32767:
            return IconImage()
        key = exe.casefold()
        cached = self._get(self._executables, key)
        if cached is not None:
            return cached
        icons = self.api.extract_icon(exe)
        result = IconImage()
        try:
            for icon in icons:
                result = self._valid_image(self.api.render_image(icon))
                if result.url:
                    break
        finally:
            for icon in icons:
                self.api.destroy_icon(icon)
        return self._put(self._executables, key, result, 60 if result.url else 3)

    def _executable(self, exe):
        return self._executable_image(exe).url

    def get_details(self, hwnd, identity, exe):
        with self._lock:
            result = self._get(self._windows, identity)
            if result is None:
                try:
                    status, icon = self.api.window_icon(hwnd)
                    result = (self._borrowed_image(icon) if status == "found"
                              else self._executable_image(exe) if status == "absent" else IconImage())
                except Exception:
                    # Windows 句柄可能随时失效；不记录窗口标题、程序路径或原始系统异常。
                    result = IconImage()
                self._put(self._windows, identity, result, 15 if result.url else 3)
            return {"iconUrl": result.url, "iconBackground": result.background}

    def get(self, hwnd, identity, exe):
        return self.get_details(hwnd, identity, exe)["iconUrl"]

    def close(self):
        with self._lock:
            self._windows.clear()
            self._executables.clear()
