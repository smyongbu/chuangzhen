"""宿主早期启动失败必须可见，不能在无控制台启动时静默退出。"""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace
import app
from window_manager.tray import write_close_behavior


class StartupFailureTests(unittest.TestCase):
    def test_check_reports_unwritable_data_directory_without_gui(self):
        error = io.StringIO()
        with patch("window_manager.logging_setup.create_logger", side_effect=PermissionError), patch("app.ctypes.windll.user32.MessageBoxW") as dialog, contextlib.redirect_stderr(error):
            self.assertEqual(app.main(["--check"]), 1)
        self.assertIn("无法创建应用数据或日志目录", error.getvalue())
        dialog.assert_not_called()

    def test_gui_start_reports_log_creation_failure(self):
        error = io.StringIO()
        with patch("window_manager.logging_setup.create_logger", side_effect=OSError), patch("app.ctypes.windll.user32.MessageBoxW") as dialog, contextlib.redirect_stderr(error):
            self.assertEqual(app.main([]), 1)
        dialog.assert_called_once()
        self.assertIn("目录权限和磁盘空间", dialog.call_args.args[1])


class TitlebarDispatchTests(unittest.TestCase):
    def test_close_choice_is_remembered_and_reset_across_instances(self):
        with tempfile.TemporaryDirectory() as directory:
            service = SimpleNamespace(data_dir=Path(directory))
            def make_api():
                api = app.Api(service, Mock())
                api._window = Mock()
                api._tray = Mock()
                return api
            api = make_api()
            self.assertEqual(api.window_action("close")["data"]["closeBehavior"], "ask")
            with patch("app.threading.Timer") as timer:
                self.assertTrue(api.window_action("close-hide-remember")["ok"])
                timer.assert_called_once_with(0.15, api._window.hide)
            self.assertEqual(make_api().window_action("close")["data"]["closeBehavior"], "hide")
            write_close_behavior(service.data_dir, "ask")
            self.assertEqual(make_api().window_action("close")["data"]["closeBehavior"], "ask")
            with patch("app.threading.Timer") as timer:
                self.assertTrue(api.window_action("close-exit-remember")["ok"])
                timer.assert_called_once_with(0.15, api._window.destroy)
            self.assertEqual(make_api().window_action("close")["data"]["closeBehavior"], "exit")

    def run_drag(self, pressed):
        state = {"ui": False}
        user = Mock()
        user.GetAsyncKeyState.return_value = 0x8000 if pressed else 0
        def position(pointer):
            pointer._obj.x, pointer._obj.y = -123, 47
            return True
        user.GetCursorPos.side_effect = position
        def release():
            self.assertTrue(state["ui"], "鼠标捕获必须在拥有窗口的UI线程释放")
            return True
        user.ReleaseCapture.side_effect = release
        def invoke(callback):
            state["ui"] = True
            try:
                callback()
            finally:
                state["ui"] = False
        form = Mock()
        form.Handle.ToInt64.return_value = 123
        form.Invoke.side_effect = invoke
        api = app.Api(Mock(), Mock())
        api._window = SimpleNamespace(native=form)
        with patch.dict("sys.modules", {"System": SimpleNamespace(Action=lambda action: action)}), patch("app.ctypes.WinDLL", return_value=user):
            result = api.window_action("drag")
        return result, user, form

    def test_drag_uses_ui_thread_and_signed_screen_coordinates(self):
        result, user, form = self.run_drag(True)
        self.assertTrue(result["ok"])
        form.Invoke.assert_called_once()
        user.ReleaseCapture.assert_called_once()
        user.SendMessageW.assert_called_once_with(123, 0xA1, 2, (47 << 16) | (-123 & 0xFFFF))

    def test_late_drag_after_mouse_release_is_ignored(self):
        result, user, form = self.run_drag(False)
        self.assertTrue(result["ok"])
        form.Invoke.assert_called_once()
        user.ReleaseCapture.assert_not_called()
        user.SendMessageW.assert_not_called()


if __name__ == "__main__":
    unittest.main()
