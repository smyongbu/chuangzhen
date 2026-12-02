"""真实图标回退、超时、透明度、缓存及 GDI 资源回归。"""
import base64
import ctypes
from ctypes import wintypes as W
import os
import struct
import unittest
import zlib

from window_manager.icons import (ICON_SIZE, MESSAGE_TIMEOUT_MS, SMTO_FLAGS, IconProvider, IconImage, _background_hint,
                                  Win32IconAPI, _png_url, _rgba_from_backgrounds)


def unpack_png(url):
    png = base64.b64decode(url.split(",", 1)[1], validate=True)
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError("无效 PNG 文件头。")
    cursor, compressed, header = 8, bytearray(), None
    while cursor < len(png):
        size = struct.unpack(">I", png[cursor:cursor + 4])[0]
        kind = png[cursor + 4:cursor + 8]
        payload = png[cursor + 8:cursor + 8 + size]
        crc = struct.unpack(">I", png[cursor + 8 + size:cursor + 12 + size])[0]
        if crc != zlib.crc32(kind + payload) & 0xFFFFFFFF:
            raise AssertionError("PNG 校验失败。")
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", payload)
        if kind == b"IDAT":
            compressed.extend(payload)
        cursor += size + 12
    raw = zlib.decompress(compressed)
    width, height = header[:2]
    pixels = bytearray()
    for row in range(height):
        start = row * (width * 4 + 1)
        if raw[start] != 0:
            raise AssertionError("意外的 PNG 行过滤器。")
        pixels.extend(raw[start + 1:start + 1 + width * 4])
    return header, bytes(pixels)


SAMPLE = _png_url(bytes((100, 120, 220, 255)) * ICON_SIZE * ICON_SIZE)


class FakeAPI:
    def __init__(self):
        self.status = ("found", 10)
        self.copies, self.destroyed, self.renders, self.extractions = [], [], [], []
        self.window_calls = 0
        self.render_result = SAMPLE

    def window_icon(self, hwnd):
        self.window_calls += 1
        return self.status

    def copy_icon(self, icon):
        self.copies.append(icon)
        return icon + 100

    def destroy_icon(self, icon):
        self.destroyed.append(icon)

    def render(self, icon):
        self.renders.append(icon)
        if isinstance(self.render_result, Exception):
            raise self.render_result
        return self.render_result

    def render_image(self, icon):
        return IconImage(self.render(icon), getattr(self, 'background', 'light'))

    def extract_icon(self, exe):
        self.extractions.append(exe)
        return (200, 201)


class ProviderTests(unittest.TestCase):
    def test_window_icon_is_copied_and_only_owned_copy_destroyed(self):
        api = FakeAPI()
        provider = IconProvider(api)
        self.assertEqual(provider.get(1, "identity", "fixture.exe"), SAMPLE)
        self.assertEqual(api.copies, [10])
        self.assertEqual(api.renders, [110])
        self.assertEqual(api.destroyed, [110])
        self.assertEqual(api.extractions, [])

    def test_failed_window_conversion_does_not_choose_wrong_executable_icon(self):
        api = FakeAPI()
        api.render_result = RuntimeError("图标已失效")
        self.assertEqual(IconProvider(api).get(1, "id", "fixture.exe"), "")
        self.assertEqual(api.destroyed, [110])
        self.assertEqual(api.extractions, [])

    def test_timeout_does_not_claim_icon_absent(self):
        api = FakeAPI()
        api.status = ("unavailable", 0)
        self.assertEqual(IconProvider(api).get(1, "id", "fixture.exe"), "")
        self.assertEqual(api.extractions, [])
        self.assertEqual(api.destroyed, [])

    def test_exe_fallback_only_when_absent_and_releases_both_icons(self):
        api = FakeAPI()
        api.status = ("absent", 0)
        provider = IconProvider(api)
        self.assertEqual(provider.get(1, "one", "fixture.exe"), SAMPLE)
        self.assertEqual(provider.get(2, "two", "FIXTURE.exe"), SAMPLE)
        self.assertEqual(api.extractions, ["fixture.exe"])
        self.assertEqual(api.destroyed, [200, 201])
        self.assertEqual(api.copies, [])

    def test_failed_executable_conversion_releases_both_handles(self):
        api = FakeAPI()
        api.status = ("absent", 0)
        api.render_result = OSError("失败")
        self.assertEqual(IconProvider(api).get(1, "id", "fixture.exe"), "")
        self.assertEqual(api.destroyed, [200, 201])

    def test_lru_is_bounded_and_identity_and_expiry_refresh_icon(self):
        api = FakeAPI()
        now = [0]
        provider = IconProvider(api, clock=lambda: now[0], max_entries=2)
        provider.get(1, "one", "fixture.exe")
        provider.get(1, "one", "fixture.exe")
        self.assertEqual(api.window_calls, 1)
        provider.get(2, "two", "fixture.exe")
        provider.get(3, "three", "fixture.exe")
        self.assertEqual(list(provider._windows), ["two", "three"])
        provider.get(1, "one", "fixture.exe")
        self.assertEqual(api.window_calls, 4)
        now[0] = 16
        provider.get(1, "one", "fixture.exe")
        self.assertEqual(api.window_calls, 5)
        # 同一 HWND 被重用时，身份变化不命中旧窗口的缓存。
        provider.get(1, "new-identity", "fixture.exe")
        self.assertEqual(api.window_calls, 6)
        provider.close()
        self.assertFalse(provider._windows)
        self.assertFalse(provider._executables)

    def test_negative_cache_is_short_and_executable_cache_bounded(self):
        now, api = [0], FakeAPI()
        api.status, api.render_result = ("absent", 0), ""
        provider = IconProvider(api, clock=lambda: now[0], max_entries=2)
        for n in range(3):
            provider.get(n, str(n), str(n) + ".exe")
        self.assertEqual(len(provider._executables), 2)
        provider.get(2, "2", "2.exe")
        self.assertEqual(api.window_calls, 3)
        now[0] = 4
        provider.get(2, "2", "2.exe")
        self.assertEqual(api.window_calls, 4)

    def test_oversized_or_invalid_output_falls_back(self):
        for bad in ("https://invalid/", "data:image/png;base64," + "A" * 70000, None):
            api = FakeAPI()
            api.render_result = bad
            self.assertEqual(IconProvider(api).get(1, "id", "fixture.exe"), "")


class MessageTests(unittest.TestCase):
    def setup_api(self, replies, classes=None, valid=True):
        api = Win32IconAPI.__new__(Win32IconAPI)
        self.calls, self.class_calls = [], []
        outer = self
        class User:
            def IsWindow(self, hwnd):
                return valid
            def SendMessageTimeoutW(self, hwnd, message, kind, dpi, flags, timeout, reply):
                outer.calls.append((kind, flags, timeout))
                result = replies.get(kind)
                if result is None:
                    return 0
                reply._obj.value = result
                return 1
        api.user = User()
        def read_class(hwnd, index):
            outer.class_calls.append(index)
            return (classes or {}).get(index, 0)
        api.get_class_icon = read_class
        return api

    def test_window_icon_priority_before_class(self):
        api = self.setup_api({1: 44, 0: 45}, {-14: 99})
        self.assertEqual(api.window_icon(1), ("found", 44))
        self.assertEqual(self.class_calls, [])

    def test_small_icon_then_class_fallback(self):
        api = self.setup_api({1: 0, 0: 45})
        self.assertEqual(api.window_icon(1), ("found", 45))
        api = self.setup_api({1: 0, 0: 0}, {-34: 99})
        self.assertEqual(api.window_icon(1), ("found", 99))

    def test_first_timeout_stops_more_messages_but_allows_class(self):
        api = self.setup_api({1: None}, {-14: 99})
        self.assertEqual(api.window_icon(1), ("found", 99))
        self.assertEqual(self.calls, [(1, SMTO_FLAGS, MESSAGE_TIMEOUT_MS)])
        api = self.setup_api({1: None})
        self.assertEqual(api.window_icon(1), ("unavailable", 0))
        self.assertEqual(len(self.calls), 1)

    def test_all_explicitly_empty_is_absent_and_destroyed_window_not_queried(self):
        api = self.setup_api({1: 0, 0: 0})
        self.assertEqual(api.window_icon(1), ("absent", 0))
        self.assertEqual(len(self.calls), 2)
        api = self.setup_api({}, valid=False)
        self.assertEqual(api.window_icon(1), ("unavailable", 0))
        self.assertFalse(self.calls)
        self.assertFalse(self.class_calls)



class ResourceFailureTests(unittest.TestCase):
    def test_gdi_failure_paths_release_only_created_resources(self):
        for failure in ("dc", "bitmap", "selection", "draw", "flush"):
            with self.subTest(failure=failure):
                api = Win32IconAPI.__new__(Win32IconAPI)
                freed, selected = [], []
                buffer = (ctypes.c_ubyte * (32 * 32 * 4))()
                class GDI:
                    def CreateCompatibleDC(self, unused):
                        return 0 if failure == "dc" else 10
                    def CreateDIBSection(self, dc, info, usage, pointer, section, offset):
                        pointer._obj.value = ctypes.addressof(buffer)
                        return 0 if failure == "bitmap" else 20
                    def SelectObject(self, dc, handle):
                        selected.append(handle)
                        return 0 if failure == "selection" else 30
                    def DeleteObject(self, handle):
                        freed.append(("bitmap", handle))
                    def DeleteDC(self, dc):
                        freed.append(("dc", dc))
                    def GdiFlush(self):
                        return failure != "flush"
                class User:
                    def DrawIconEx(self, *args):
                        return failure != "draw"
                api.gdi, api.user = GDI(), User()
                self.assertEqual(api.render(99), "")
                self.assertEqual(freed, [] if failure == "dc" else [("dc", 10)] if failure == "bitmap"
                                 else [("bitmap", 20), ("dc", 10)])
                if failure in ("draw", "flush"):
                    self.assertEqual(selected, [20, 30], "删除位图前必须恢复原 GDI 对象。")

    def test_extract_api_error_releases_even_partial_handles(self):
        for result in (0, 0xFFFFFFFF):
            api = Win32IconAPI.__new__(Win32IconAPI)
            destroyed = []
            class Shell:
                def ExtractIconExW(self, exe, index, large, small, count):
                    large._obj.value, small._obj.value = 100, 101
                    return result
            api.shell = Shell()
            api.destroy_icon = destroyed.append
            self.assertEqual(api.extract_icon("fixture.exe"), ())
            self.assertEqual(destroyed, [100, 101])



class BackgroundHintTests(unittest.TestCase):
    @staticmethod
    def glyph(color=(255, 255, 255), alpha=255):
        pixels = bytearray()
        for y in range(32):
            for x in range(32):
                pixels.extend((*color, alpha if 8 <= x < 24 and 8 <= y < 24 else 0))
        return bytes(pixels)

    def test_transparent_white_and_light_gray_glyphs_use_dark_background(self):
        for color in ((255, 255, 255), (238, 238, 238)):
            with self.subTest(color=color):
                self.assertEqual(_background_hint(self.glyph(color)), "dark")
                self.assertEqual(_background_hint(self.glyph(color, 100)), "dark")

    def test_opaque_white_background_is_not_mistaken_for_white_glyph(self):
        self.assertEqual(_background_hint(bytes((255, 255, 255, 255)) * 1024), "light")
        self.assertEqual(_background_hint(bytes((255, 255, 255, 128)) * 1024), "light")
        # 圆形完整白底应用图标：透明边角不应触发深底。
        circle = bytes(channel for y in range(32) for x in range(32)
                       for channel in (255, 255, 255, 255 if (x - 15.5) ** 2 + (y - 15.5) ** 2 < 16 ** 2 else 0))
        self.assertEqual(_background_hint(circle), "light")

    def test_dark_and_colored_glyphs_keep_light_background(self):
        for color in ((0, 0, 0), (110, 110, 110), (255, 255, 0), (255, 210, 100)):
            with self.subTest(color=color):
                self.assertEqual(_background_hint(self.glyph(color)), "light")

    def test_transparent_garbage_rgb_does_not_affect_dark_visible_glyph(self):
        pixels = bytearray(self.glyph((20, 20, 20)))
        for i in range(0, len(pixels), 4):
            if not pixels[i + 3]:
                pixels[i:i + 3] = b"\xff\xff\xff"
        self.assertEqual(_background_hint(pixels), "light")
        self.assertEqual(_background_hint(bytes((255, 255, 255, 0)) * 1024), "light")

    def test_metadata_is_cached_and_resets_on_failure_or_new_image(self):
        now, api = [0], FakeAPI()
        api.background = "dark"
        provider = IconProvider(api, clock=lambda: now[0])
        self.assertEqual(provider.get_details(1, "id", "fixture.exe"),
                         {"iconUrl": SAMPLE, "iconBackground": "dark"})
        self.assertEqual(api.window_calls, 1)
        self.assertEqual(provider.get(1, "id", "fixture.exe"), SAMPLE)
        self.assertEqual(api.window_calls, 1)
        api.render_result = ""
        now[0] = 16
        self.assertEqual(provider.get_details(1, "id", "fixture.exe"),
                         {"iconUrl": "", "iconBackground": "light"})
        api.render_result, api.background = SAMPLE, "light"
        self.assertEqual(provider.get_details(2, "new", "fixture.exe")["iconBackground"], "light")


class PixelTests(unittest.TestCase):
    def test_transparency_and_legacy_opaque_pixels(self):
        # BGRA: 完全透明、旧式不透明红色、50% alpha 的预乘红色。
        black = bytes((0, 0, 0, 0, 0, 0, 255, 0, 0, 0, 128, 128))
        white = bytes((255, 255, 255, 255, 0, 0, 255, 0, 127, 127, 255, 255))
        self.assertEqual(_rgba_from_backgrounds(black, white),
                         bytes((0, 0, 0, 0, 255, 0, 0, 255, 255, 0, 0, 128)))

    def test_png_roundtrip_has_correct_dimensions_color_and_crc(self):
        header, rgba = unpack_png(SAMPLE)
        self.assertEqual(header, (32, 32, 8, 6, 0, 0, 0))
        self.assertEqual(rgba, bytes((100, 120, 220, 255)) * 1024)

    def test_png_rejects_wrong_size(self):
        with self.assertRaises(ValueError):
            _png_url(b"invalid")


@unittest.skipUnless(os.name == "nt", "需要 Windows 原生图标")
class RealWin32Tests(unittest.TestCase):
    def test_stock_icon_png_and_repeated_resource_cleanup(self):
        api = Win32IconAPI()
        api.user.LoadIconW.argtypes = [W.HINSTANCE, ctypes.c_void_p]
        api.user.LoadIconW.restype = W.HICON
        api.user.GetGuiResources.argtypes = [W.HANDLE, W.DWORD]
        api.user.GetGuiResources.restype = W.DWORD
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = W.HANDLE
        process = kernel.GetCurrentProcess()
        borrowed = api.user.LoadIconW(None, ctypes.c_void_p(32516))  # IDI_INFORMATION，共享句柄
        self.assertTrue(borrowed)
        provider = IconProvider(api)
        header, rgba = unpack_png(provider._borrowed(borrowed))
        self.assertEqual(header[:2], (32, 32))
        self.assertTrue(any(rgba[index] for index in range(3, len(rgba), 4)))
        self.assertTrue(any(rgba[index] == 0 for index in range(3, len(rgba), 4)))
        baseline = tuple(api.user.GetGuiResources(process, kind) for kind in (0, 1))
        for _ in range(100):
            self.assertTrue(provider._borrowed(borrowed))
        after = tuple(api.user.GetGuiResources(process, kind) for kind in (0, 1))
        self.assertEqual(after, baseline, "图标转换后 GDI / USER 对象数量必须恢复。")
        # 原共享句柄仍可使用，说明转换没有错误 DestroyIcon。
        self.assertTrue(provider._borrowed(borrowed))

    def test_real_executable_fallback_and_missing_file(self):
        api = Win32IconAPI()
        provider = IconProvider(api)
        # 当前 Python 自带图标，无需启动程序或读取用户窗口。
        import sys
        result = provider._executable(sys.executable)
        self.assertEqual(unpack_png(result)[0][:2], (32, 32))
        self.assertEqual(provider._executable(sys.executable + ".missing"), "")


if __name__ == "__main__":
    unittest.main()
