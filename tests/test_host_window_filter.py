"""本软件窗口使用属性标记过滤，不依赖可能重名的标题。"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from window_manager.native import NativeWindows, HOST_WINDOW_PROPERTY


class HostWindowFilterTests(unittest.TestCase):
    def adapter(self, marked):
        native = NativeWindows.__new__(NativeWindows)
        native.user = SimpleNamespace(IsWindow=lambda hwnd: True, IsWindowVisible=lambda hwnd: True,
                                      GetPropW=Mock(return_value=marked))
        native.get_style = lambda hwnd, index: 0
        native._class = lambda hwnd: "普通窗口"
        native.dwm = SimpleNamespace(DwmGetWindowAttribute=lambda *args: 1)
        return native

    def test_marked_host_is_rejected_before_reading_geometry(self):
        native = self.adapter(1)
        native.get_style = Mock(side_effect=AssertionError("不应继续读取宿主"))
        self.assertFalse(native._supported(123))
        native.user.GetPropW.assert_called_once_with(123, HOST_WINDOW_PROPERTY)

    def test_unmarked_window_is_preserved(self):
        native = self.adapter(0)
        native._title = lambda hwnd: "窗口设置"
        self.assertTrue(native._supported(123))
