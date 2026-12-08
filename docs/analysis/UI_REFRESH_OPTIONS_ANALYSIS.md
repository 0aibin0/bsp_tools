# DisplayTools UI 重构方案对比

日期：2026-12-04（对象：v3.2.46）

> **决定（2026-12-05）：不采用 Fluent，保留现有 QSS 皮肤。**
> 依据见 6.1 实测对照：同内容 Fluent 多占约 150px 高度、观感只是"另一种现代"，
> 收益不足以抵掉 14~22 个工作日与密度下降。`PyQt-Fluent-Widgets` 已从 `.venv` 卸载，
> 对照稿与出图保留在 `_analysis_artifacts/fluent_ui_demo.py`、`devtools/shots_compare/` 备查。
> 后续若再看 UI，优先考虑工序更小的自我提升（排版密度、字重层级、图标一致性），不做换库重写。

## 0. 现状确认

**是 PyQt5**，具体形态：

| 项 | 现状 |
| --- | --- |
| 绑定 | `PyQt5==5.15.10`（requirements 里唯一依赖），Qt 5.15 |
| 界面来源 | 6 个 Qt Designer `.ui`（mainwindow / shell_tools / initcode / 3 个转换页）+ pyuic 生成的 `ui_*.py`（共 1,052 行） |
| 主要界面 | 26 个 QWidget/QDialog 子类（侧边栏 + QStackedWidget 多页 + 各类对话框） |
| 样式 | `theme.py` 设计令牌 + 全局 QSS（1,079 行），浅/深色两套 |
| 窗口 | 原生标题栏（没有 Frameless/自绘标题栏），所以"换皮"不需要动窗口管理 |
| 高 DPI | 150% 缩放下做过适配（定宽控件按微软雅黑度量） |

结论：这是"传统 Qt Widgets + 自维护 QSS 皮肤"的典型项目。重构 UI 的难点不是绑定，
而是 26 个界面的手感与中文/DPI 细节。

## 1. 方案对比

| 方案 | 改动量 | 风险 | 效果 | 适合 |
| --- | --- | --- | --- | --- |
| **A. 保留 PyQt5，换组件库（PyQt-Fluent-Widgets / qfluentwidgets）** | 小：先改主窗口+2~3 个常用页，逐页替换；QSS 令牌可复用 | 低（同绑定、同打包、同测试） | Win11 Fluent 观感：侧边栏导航、卡片、动画、深浅色自动切换 | **最推荐**，想要"看起来新"且不想大动 |
| B. PyQt5 → **PySide6**（Qt6） | 中：import/signal/exec_/uic 重生成，约 1~3 天 + 回归 | 低~中 | 观感不变，但拿到 Qt6、LGPL（解决 PyQt5 GPL 分发问题）、更好的 HiDPI | 想长期维护 / 有授权顾虑 |
| C. **Web 前端重做**（Tauri / pywebview / Wails + React 或 Vue） | 大：26 个界面重写，1~2 人月 | 高（WebView2 依赖、表格性能、打包链路） | 可以做到任何现代设计，主题/动效最自由 | 想彻底换设计语言/品牌 |
| D. Qt Quick / QML（PySide6） | 大：所有界面换成 QML | 中高 | 动效最顺，但数据密集型表单/表格比 Widgets 费劲 | 偏展示型应用，不适合本工具 |
| E. egui / Slint 等立即模式 | 大 | 高 | 不是为这种表单型桌面工具设计的 | 不建议 |

补充：`qfluentwidgets` 同时支持 PyQt5 / PySide6 / PyQt6 / PySide2，
所以 **A 和 B 可以叠加**：先 A 换观感，再 B 换绑定，组件库不用重写。

## 2. 推荐路线（按"最省事"排序）

### 第一步（可选，1~2 天）：评估 PyQt-Fluent-Widgets

```powershell
.venv\Scripts\python.exe -m pip install PyQt-Fluent-Widgets
```

写个 30 行的 demo：`FluentWindow` + `NavigationInterface` + 两张 `CardWidget`，
放进现有 `theme.py` 的配色，用 150% 缩放和中文界面看一眼真实观感，再决定要不要换主窗口。
判断点：字体渲染、侧边栏折叠动画、表格（`TableWidget`）在 402 项自测下的稳定性。

### 第二步：增量替换，不动业务代码

- 主窗口侧边栏 → `NavigationInterface`；
- 常用卡片 → `CardWidget` / `SettingCard`；
- 对话框 → Fluent 的 `MessageBox` / `Dialog`；
- 业务页（时序、initcode、日志）保持原 `QWidget`，只换外框，**不自测就不改**。

每页替换后跑 `run_checks.py`（11 项），布局检查会抓出裁切/宽度问题。

### 第三步（可选）：PySide6 迁移

等观感稳定后再做：`pyqtSignal → Signal`、`exec_() → exec()`、`.ui` 用 `pyside6-uic` 重新生成、
`pyuic5` 相关脚本改名。收益是 LGPL（摆脱 GPL 分发限制）+ Qt6 长期支持。

### 不推荐现在做 Web 重写

除非目标就是"彻底换一套设计语言"。同等时间（1~2 人月）用来加功能更划算；
而且 Tauri 依赖 WebView2，公司老机器上要逐个验证。

## 3. 如果一定要"现代设计"，选 Web 的话

- 技术栈：Tauri 2（Rust 壳，exe 约 5~10MB）+ React/Vue + shadcn/ui 或 Ant Design；
- 代价：26 个界面重写、表格虚拟滚动、中文输入法、打印/导出要重做；
- 先做 1 个页面 POC（显示调试），验证 WebView2、字体、150% 缩放、adb 调用延迟。

## 4. 实现方案 A 的工期拆解

前提：一人、熟悉这份代码、利用现有测试；业余时间按 ×2~3 折算。

| 阶段 | 内容 | 工作量 |
| --- | --- | --- |
| 0. POC | 装 `PyQt-Fluent-Widgets`，做 30 行 demo：FluentWindow + NavigationInterface + 卡片，验证中文字体、150% 缩放、表格性能 | 0.5~1 天 |
| 1. 依赖/打包 | 加进 `requirements.txt`、PyInstaller spec 收 qfluentwidgets 资源（图标字体、`_rc`），实测单文件启动与体积 | 0.5~1 天 |
| 2. 主窗口外壳 | `mainwindow.py` 的 `QStackedWidget` + 手写 `sidebar.py` 换成 `FluentWindow` + `NavigationInterface`；保住 `_LazyPageMap` 惰性建页、单实例、状态栏 | 2~3 天 |
| 3. 主题 | `theme.py` 的令牌映射到 Fluent 主题，深浅色切换、QSS 冲突清理 | 1~2 天 |
| 4. 核心页面替换 | 显示调试、时序、日志、Shell、文件传输、性能、无线、设置（8 页），约 0.5~1 天/页 | 5~8 天 |
| 5. 对话框/表格统一 | 26 个 QWidget/QDialog 里剩余的小窗、表格、表单换 Fluent 控件 | 2~3 天 |
| 6. 回归与测试修复 | `run_checks.py` 11 项（布局检查 212 行会因控件尺寸变化报错）+ `selftest.py`（29 处 width()/height() 断言、4 处 findChild）逐条修 | 2~4 天 |
| 7. 打包实测/发版 | 真机 + 150% 缩放 + 单实例 + 自更新流程 | 1 天 |
| **合计** | **全部 26 个界面统一** | **14~22 个工作日（约 3~4.5 周）** |

**最小可用版（推荐先做）**：只做阶段 0~3 + 3 个最常用页面，**4~6 天**，
其余页面保持原样也能用——外壳统一后，页面可以逐页慢慢换，不阻塞发版。

风险点（会影响工期）：

- `FluentWindow` 自带标题栏与阴影，和现有原生窗口/单实例逻辑要重新对齐（Windows 150% 缩放下易出 1px 偏移）；
- 自测里 29 处 `width()/height()` 断言是按现在 QSS 的尺寸写的，换控件后必须逐条重算，这是最容易被低估的部分；
- qfluentwidgets 自带一套 QSS，和 `theme.py` 的全局样式表混用时优先级打架，阶段 3 可能反复调；
- PyInstaller 单文件要额外收集 Fluent 的字体/图标资源，漏了会白屏或没图标。

## 6. 观感评估：换成 Fluent 会不会更好看

先把现状拍下来看（`devtools/shots_compare/`，`capture_ui.py` 离屏渲染）：

- 深色侧边栏 + 浅色内容区，卡片圆角、统一间距、蓝色强调色、图标一致；
- 状态栏、命令面板、结果输出区都在，整体已经是"现代桌面工具"的样子，
  并不是那种默认 QWidget 灰底按钮的复古风。

所以"更好看"要拆开看：

**Fluent 会明显变好的部分**

- 标题栏/窗口层：Mica/亚克力、圆角、系统级阴影和过渡动画，Win11 观感立刻到位；
- 标准件质量：开关、导航、InfoBar 提示、对话框、下拉，都是成熟实现，不用自己调 QSS；
- 深色模式：Fluent 的深色是整套设计过的，比自维护两套 QSS 更稳；
- 动效：侧栏折叠、页面切换、悬停反馈更顺。

**会变差或需要接受的部分**

- **个性变弱**：现在这套"暗侧栏 + 卡片"是自己的设计语言，换 Fluent 后更像 Windows 设置页，
  和其他 Fluent 应用长得一样；
- **信息密度下降**：Fluent 控件更高更疏（按钮/输入框 32~40px），你现在时序表、日志区那种
  一屏塞很多行的页面，换成 Fluent 后一屏能看的内容会变少；
- **迁移期最难看**：外壳换成 Fluent、页面还是旧 QSS，半新半旧的割裂感比"全旧"更明显，
  所以要么一次换完，要么先只换外壳、别急着发版。

**结论**：Fluent 会把"像不像 Win11 原生应用"拉满，但不会自动让界面"更好看"——
你现在这套的配色、圆角、间距已经不错，真正决定观感的是排版密度、字重层级、图标一致性，
这些换不换库都要自己调。

建议先花半天做一页对照（显示调试页），同一份内容分别用现 QSS 和 Fluent 渲染，
放在 150% 缩放和中文下比一眼再决定；不要一上来改 26 个界面。

### 6.1 实测对照（2026-12-05 已做）

脚本：`_analysis_artifacts/fluent_ui_demo.py`（静态对照稿，不接业务逻辑，只还原布局）。
出图 1360 宽、浅色、offscreen：

- 现版：`devtools/shots_compare/tools_display.png`（840 高，内容一屏放下）
- Fluent 版：`devtools/shots_compare/fluent_display.png`（**996 高**）

| 项 | 现版 QSS | Fluent 版 |
| --- | --- | --- |
| 同内容所需高度 | 840 px | **996 px（+19%）** |
| 卡片 | 1px 描边 + 8px 圆角，紧凑 | 圆角更柔、内边距更大 |
| 控件 | 自绘扁平样式，高 32px | Fluent 标准件高 30px，但横向更宽（SpinBox 要 112px 才露出数字） |
| 观感 | 已接近现代工具，个性强 | 更像 Windows 系统应用，个性弱一些 |

结论：视觉上是"另一种现代"，不是"明显更现代"；真正的代价是密度——同一页 Fluent 多占
约 150px，时序卡片这种密集区一屏看不全。

## 7. 体积影响：换 Fluent 会不会让 exe 变小

**不会，会变大。**

实测 `PyQt-Fluent-Widgets 1.11.3` 的 wheel：

| 项 | 数值 |
| --- | --- |
| wheel 压缩包 | 1.67 MB |
| 解压后总大小 | **7.03 MB** |
| 其中 `qfluentwidgets/_rc/resource.py` | **6.25 MB**（图标/字体资源，以 base64 塞在一个 .py 里） |
| 其余 Python 代码 | ~0.8 MB |

PyInstaller 单文件会把这个包里实际 import 到的模块 + 资源一起打进去，按 zlib 压缩后
预计 **+3~6 MB**：现在 23.0 MB → **约 26~29 MB**。

想让 exe 变小的只有换运行时，不是换组件库：

| 做法 | exe 体积 |
| --- | --- |
| 现状 PyQt5 单文件 | 23.0 MB |
| + qfluentwidgets | 26~29 MB（变大） |
| PySide6 单文件 | 与现在接近，可能略大（Qt6 库更多） |
| Tauri（Rust + WebView2） | **5~10 MB**（用系统 WebView2，不含浏览器内核） |
| Rust + egui/Slint | 3~6 MB |
| onedir 目录版 | 总大小不变，只是不解包 |

所以"更现代的 UI"和"更小的 exe"是两件事：前者靠组件库，后者靠换运行时；
在 Qt 体系里做，exe 只会越做越大。

## 8. 结论

- 现状就是 PyQt5 + QSS；**换观感的最小代价是换组件库，不是换框架**。
- 推荐：**PyQt-Fluent-Widgets（PyQt5 版）增量替换**，成本 1~3 周，风险低；
  顺带可规划 PySide6（LGPL）迁移。
- Web 重写只在"要彻底换设计/脱离 Qt"时才值得，且先 POC。
