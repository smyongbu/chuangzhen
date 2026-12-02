"""使用宿主 WinForms 消息循环管理 Windows 通知区域图标。"""
import os
from pathlib import Path
import tempfile


def read_close_behavior(directory):
    try:
        value = (directory / "关闭方式.txt").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return "ask"
    return value if value in ("hide", "exit") else "ask"


def write_close_behavior(directory, value):
    directory.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=directory, delete=False, mode="w", encoding="utf-8")
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(value)
        os.replace(temporary, directory / "关闭方式.txt")
    finally:
        temporary.unlink(missing_ok=True)


class WindowTray:
    def __init__(self, form, icon_path, reset_close_behavior):
        from System.Drawing import Icon
        from System.Windows.Forms import ContextMenuStrip, NotifyIcon, ToolStripMenuItem

        self.form = form
        self.icon = Icon(str(icon_path))
        self.menu = ContextMenuStrip()
        self.notification = NotifyIcon()
        try:
            open_item = ToolStripMenuItem("打开窗阵")
            reset_item = ToolStripMenuItem("恢复关闭提示")
            exit_item = ToolStripMenuItem("退出")
            open_item.Click += self.show_window
            reset_item.Click += reset_close_behavior
            exit_item.Click += self.exit
            self.menu.Items.Add(open_item)
            self.menu.Items.Add(reset_item)
            self.menu.Items.Add(exit_item)
            self.notification.Text = "窗阵"
            self.notification.Icon = self.icon
            self.notification.ContextMenuStrip = self.menu
            self.notification.DoubleClick += self.show_window
            self.notification.Visible = True
        except Exception:
            self.close()
            raise

    def show_window(self, sender, event):
        from System.Windows.Forms import FormWindowState

        self.form.Show()
        if self.form.WindowState == FormWindowState.Minimized:
            self.form.WindowState = FormWindowState.Normal
        self.form.Activate()

    def exit(self, sender, event):
        self.form.Close()

    def close(self):
        self.notification.Visible = False
        self.notification.Dispose()
        self.menu.Dispose()
        self.icon.Dispose()
