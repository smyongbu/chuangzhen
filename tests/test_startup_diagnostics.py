"""启动依赖诊断：不依赖当前机器恰好已经安装WebView2。"""
import unittest
from unittest.mock import Mock
from app import StartupError, webview_runtime_version


class StartupDiagnosticsTests(unittest.TestCase):
    def test_available_runtime(self):
        environment = Mock()
        environment.GetAvailableBrowserVersionString.return_value = "140.0.1"
        self.assertEqual(webview_runtime_version(environment), "140.0.1")

    def test_absent_or_broken_runtime_has_actionable_safe_message(self):
        for failure in (None, "", OSError("private user path")):
            environment = Mock()
            if isinstance(failure, Exception):
                environment.GetAvailableBrowserVersionString.side_effect = failure
            else:
                environment.GetAvailableBrowserVersionString.return_value = failure
            with self.subTest(failure=type(failure)), self.assertRaisesRegex(StartupError, "Evergreen Runtime") as caught:
                webview_runtime_version(environment)
            self.assertNotIn("private user path", str(caught.exception))
