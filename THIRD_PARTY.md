# 依赖与参考

功能代码自行实现，界面来自本项目已确认预览。未复制其他窗口管理器代码。

| 依赖 | 版本 | 许可 | 用途 |
| --- | --- | --- | --- |
| pywebview | 6.2.1 | BSD-3-Clause | WebView2 / WinForms 宿主 |
| pythonnet | 3.1.0 | MIT | Python / .NET 互操作 |
| clr_loader | 0.3.1 | MIT | .NET 加载 |
| cffi | 2.1.1 | MIT-0 | 原生调用依赖 |
| pycparser | 3.0 | BSD-3-Clause | cffi 依赖 |
| bottle | 0.13.4 | MIT | pywebview 依赖，应用不启动 HTTP 服务 |
| proxy_tools | 0.1.0 | MIT | pywebview 依赖 |
| typing_extensions | 4.16.0 | PSF-2.0 | 类型兼容 |
| Playwright | 1.62.1 | Apache-2.0 | 仅开发测试 |

2026-09-11 核实上游包元数据、pywebview 6.2.1 许可证与 API。为保持 CSP，本项目自行编写固定消息桥，不修改第三方安装文件。发行需保留依赖包许可证，主要文本收集在 licenses 中。

参考：
- https://github.com/r0x0r/pywebview/tree/6.2.1
- https://github.com/r0x0r/pywebview/blob/6.2.1/LICENSE
- https://pywebview.flowrl.com/api/
- https://github.com/pythonnet/pythonnet
- https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-enumwindows
- https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getwindowrect
- https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwindowpos
- https://learn.microsoft.com/en-us/windows/win32/hidpi/high-dpi-desktop-application-development-on-windows
- https://github.com/microsoft/playwright

前期同类方案参考 caoyue/WindowResizer（MIT）和 AKruimink/WinReform（Apache-2.0），仅作产品方向参考，不复制代码。基础 SVG 图标由本项目绘制，不下载字体或品牌素材。

2026-09-11 图标与标题栏修复沿用现有 pywebview 和 Windows API，自行实现桥接修复；没有引入新依赖。运行时读取本机应用图标，仅内存缓存，不把这些应用图标存入源码或随程序分发。参考官方接口：
- https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-releasecapture
- https://learn.microsoft.com/en-us/windows/win32/inputdev/wm-nclbuttondown
- https://learn.microsoft.com/en-us/windows/win32/winmsg/wm-geticon
- https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-copyicon
- https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-drawiconex
- https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-extracticonexw

2026-09-11 常用布局窗口归属与图标对比度修复沿用上述依赖和原生图标读取，不新增依赖。图标前景保持原色，仅按透明度、亮度和色彩占比选取容器背景；布局归属与旧配置迁移由项目自行实现。

2026-11-03 深浅主题检索参考：
- Dark Reader：https://github.com/darkreader/darkreader ，MIT，检索时约 22.6k Stars；更新记录包含 2026-10-27 的 4.9.134。适合第三方页面动态配色，本项目掌握正式源码，不引入其转换引擎。
- next-themes：https://github.com/pacocoursey/next-themes ，MIT，检索时约 6.3k Stars；参考根节点 `data-theme`、系统外观与本地偏好的设计，React 实现不适用当前原生 JavaScript 栈，未安装或复制代码，未据此承诺其维护状态。

主题模块、开关 SVG、配色和配置接入由本项目自行实现，无新增运行依赖。桌面继续保留 WebView2 隐私模式，主题使用原有校验与原子配置保存链路。

2026-11-03 资源管理器标签：
- ExplorerTabUtility：https://github.com/w4po/ExplorerTabUtility ，MIT，约3k Stars，核对固定提交 `fad736353210d36595c6e6caa77ac7ad9129b3ee`（2025-05-04）。维护时间超过12个月，降低采用优先级，只参考Shell COM标签句柄互操作接口与定向窗口命令，不引入其整套程序、挂钩、快捷键或依赖。所参考的IServiceProvider/IShellBrowser声明与标签命令来源保留MIT许可于 `third_party/ExplorerTabUtility-LICENSE.txt`。
- Explorer-Tabs-Manager：https://github.com/Umair-Fareed/Explorer-Tabs-Manager ，MIT，约3 Stars，提交 `37a5f168973db00beb461f4b52145309cf2cc888`（2026-09-28），功能相关但规模较小，FlaUI/C#运行栈不直接适合当前Python项目，未复制其源码或安装程序。

本项目沿用已有PowerShell/Shell COM调用方式，独立实现JSON输入桥、按窗口分组、配置校验、回读保存、缺项补齐、超时与重复执行处理。标签创建/切换使用未公开稳定契约的Explorer窗口命令，不能把参考项目支持等同于本机或未来Windows构建验证；Win11验收脚本及限制见README。

2026-11-03 Windows便携包使用官方PyPI的PyInstaller 6.22.3，构建依赖固定于requirements-build.txt。PyInstaller按其GPL与分发例外生成应用，不引入远程服务；包中保留依赖元数据、已有MIT参考许可及Python许可，构建工具不作为用户需安装的运行前提。

2026-11-04 内置位置修复沿用上述Explorer标签接口参考，不新增依赖或复制第三方源码。位置以Shell namespace标识保存，不按显示名称猜测或将任意shell命令放行。官方对象模型参考：https://learn.microsoft.com/en-us/windows/win32/shell/namespace-intro 、https://learn.microsoft.com/en-us/windows/win32/shell/folderitem-path 。Home的两个构建相关CLSID单独保留，不假定它们能在所有Windows版本互换；Win11实际恢复待虚拟机验收。

C# 桌面版使用 Microsoft.Web.WebView2 SDK 1.0.4314.35。使用系统 Evergreen Runtime，包内随附 SDK 的 LICENSE.txt 和 NOTICE.txt。分发说明见 https://learn.microsoft.com/microsoft-edge/webview2/concepts/distribution 。
