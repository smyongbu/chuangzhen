# 窗阵

窗阵是一款 Windows 多窗口布局管理工具。把工作时常用的应用和文件夹摆好，保存为一套布局，下次可一次恢复窗口的位置、大小与前后顺序。

**[下载 Windows x64 便携版](https://github.com/smyongbu/chuangzhen/releases/download/v0.3.35/chuangzhen-0.3.35-windows-x64.zip)** · [版本记录](https://github.com/smyongbu/chuangzhen/releases)

## 第一次使用

1. 在 Windows x64 上解压整个 ZIP 到可写文件夹，双击 **窗阵.exe**。运行需要 .NET Framework 4.8 和 Microsoft Edge WebView2 Runtime。
2. 打开要一起使用的应用和文件夹，在「当前窗口」调整示意图，点「保存为布局」并命名。
3. 在「已存布局」中选中它。「排列已打开窗口」调整已经打开的窗口，「启动应用并布局」还会尝试打开缺少的应用。

便携版将布局保存到 EXE 旁的 `settings.json`。升级时退出窗阵，只替换 EXE，保留自己的配置文件。

## 布局控制

| 想做的事 | 操作 |
| --- | --- |
| 调整单个窗口 | 在预览中拖动、缩放或输入坐标与尺寸。选中已存布局中的窗口后，可使用「单窗布局」。 |
| 管理多个显示器 | 按显示器预览各窗口，按需开启吸附、禁止出界或禁止触碰任务栏。 |
| 自动恢复工作环境 | 先启动一次目标布局，再开启「应用打开时自动布局」。右侧小圆点标记当前生效的布局。 |
| 在后台运行 | 关闭主窗口时选择「隐藏到托盘」，双击托盘图标可重新打开窗阵。 |

## 从源码运行

在装有 .NET SDK 的 Windows x64 电脑上克隆仓库，双击 **启动窗口设置.cmd**。首次构建需要从 NuGet 还原依赖。

在仓库根目录执行以下命令可分别检查桌面入口、运行前端回归、生成便携版。前端测试需要 Node.js 和 npm，便携版打包需要 Python 和可用的 Windows Defender。

~~~powershell
.\启动窗口设置.cmd --check
npm ci
npm test
python build_portable.py
~~~

构建产物默认在仓库同级的「编译程序」目录下。若同版本目录已存在，可将环境变量 `WINDOW_SETTINGS_OUTPUT` 指向新的输出目录。

## 源码导航

- [windows-host](windows-host/) 包含 C# 桌面宿主、窗口枚举和布局恢复逻辑。
- [web](web/) 包含 WebView2 加载的 HTML、CSS 和 JavaScript 界面。
- [window_manager](window_manager/) 包含资源管理器和任务栏脚本，以及 Python 版本的窗口管理实现。
- [tests](tests/) 包含前端、桌面宿主和 Windows 专项验证。
- [详细使用说明与开发记录](docs/项目说明.md) 包含完整操作说明、兼容性记录及历版实现细节。
- [第三方依赖与许可](THIRD_PARTY.md) 列出运行和开发依赖及其许可来源。
