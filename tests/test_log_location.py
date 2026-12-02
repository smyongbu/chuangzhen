from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from window_manager.logging_setup import application_log_dir, create_logger, close_logger


class LogLocationTests(unittest.TestCase):
    def test_software_root_and_test_isolation(self):
        with patch("sys.frozen", True, create=True), patch("sys.executable", r"C:\软件\窗位.exe"):
            self.assertEqual(application_log_dir(Path("data")), Path(r"C:\软件"))
            self.assertEqual(application_log_dir(Path("data"), isolated=True), Path("data/logs"))
            self.assertEqual(application_log_dir(Path("data"), explicit=r"\\server\share\软件"), Path(r"\\server\share\软件"))

    def test_normal_and_error_files_go_to_explicit_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            logger = create_logger(root / "config", log_dir=root / "软件")
            try:
                logger.info("正常保存完成")
                logger.error("可控读取失败")
            finally:
                close_logger(logger)
            self.assertIn("正常保存完成", (root / "软件/正常运行.log").read_text(encoding="utf-8"))
            errors = (root / "软件/错误.log").read_text(encoding="utf-8")
            self.assertIn("可控读取失败", errors)
            self.assertNotIn("正常保存完成", errors)
            self.assertFalse((root / "config/logs").exists())
