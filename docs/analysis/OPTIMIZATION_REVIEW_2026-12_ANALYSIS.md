# DisplayTools 优化检查报告（2026-12）

**检查对象**：v3.2.36（commit `650b4a6`，工作区干净）
**检查范围**：启动/运行性能、界面适配、功能缺口、可维护性
**方法**：源码走查 + 启动阶段计时 + 关窗/日志截断/缩放场景实测
**环境**：Windows 10/11，1920×1080 @100%，Python 3.11，PyQt5 5.15.10

> 说明：源码计时用 `QT_QPA_PLATFORM=offscreen`，绝对值比真实窗口低；
> exe 计时是真实启动到窗口出现。两者只用于横向比较，不作为绝对值承诺。

---

## 0. 结论速览

| 优先级 | 类别 | 问题 | 证据 | 预计收益 | 改动量 |
| --- | --- | --- | --- | --- | --- |
| **P0** | 性能/稳定性 | 关窗时 `_current_page_key()` 遍历 `pages.items()`，把**所有惰性页面全部建出来** | 实测关窗 `_save_geometry()` 122.6ms，4 个页面从占位变真实 | 关窗快 100~300ms，避免关窗时页面构造异常导致崩溃 | 小（1 处遍历改 raw） |
| **P1** | 性能 | `adb_commands.log` 截断阈值 = 保留量，超过 512KB 后**每 8KB 落盘都重写整个 512KB**（UI 线程） | 模拟 60 次落盘：当前 104.9ms，高水位方案 42.2ms；10MB 日志约多 1GB I/O | 长 logcat 明显减少 UI 卡顿与磁盘写放大 | 小（改阈值/高水位） |
| **P1** | 界面 | 硬最小尺寸 1300×700，在 1920×1080 @150% 缩放下逻辑可用区只有 1280×693，**窗口比屏幕还大且无法缩小** | `QT_SCALE_FACTOR=1.5` 实测 `available=1280×693 < 1300×700` | 笔记本/高缩放用户可用 | 中（自适应最小尺寸/紧凑模式） |
| **P1** | 稳定性/体验 | 设备信息刷新时关窗，`QueryWorker.stop()` 只置标志不杀子进程，`stop()` 在 UI 线程 `wait(4000)` | `tools_device.py:72`、`:340`；adb 超时 12s | 关窗最多卡 4s，极端情况 QThread 被销毁 | 小（保存 Popen 并杀树） |
| **P2** | 性能 | Shell Tools 自定义流式命令**逐行直插 UI**（每行都 `moveCursor`+`setCharFormat`+写日志），没有日志分析页的 160ms 合批 | `shell_tools.py:972`、`:386`；`tools_log.py:236` 已有合批 | 高频 logcat/dmesg -w 更顺滑 | 中（复用合批模式） |
| **P2** | 性能 | 启动设备探测连续跑两次 `adb devices` | `mainwindow.py:232` + `:239` → `probe_device()` 与 `online_devices()` 各一次 | 首屏设备状态早 100~300ms | 小（合并成一次） |
| **P2** | 性能 | 单实例守卫在 `MainWindow()` **之后**才 acquire，重复启动会白建整个界面 | `mainwindow.py:1821-1829` | 重复双击启动少等 1~2s，缩小竞态窗口 | 小（提前 acquire） |
| **P2** | 界面 | 侧边栏无滚动，最小高度 693px，700px 窗口下中央区只有 662px | `sidebar.py:49`、实测 `nav.minimumSizeHint=693` | 再加 1 个快捷操作就会溢出 | 小（套滚动区/折叠） |
| **P2** | 体验 | 主题切换必须重启，只给一句说明 | `settings_dialog.py:111` | 加「立即重启应用」按钮即可 | 小 |
| **P2** | 可维护性 | 更新日志整段硬编码在 `mainwindow.py`（约 500 行字符串） | `mainwindow.py:902-1439` | 发版不再改大段字符串，可与 Release notes 同源 | 中 |
| **P3** | 代码质量 | `CommandRunner.run_sequence()` 名为顺序执行，实际同时启动所有 worker；当前无调用方 | `command_runner.py:311-316` | 避免以后误用 | 小（删或实现链式） |
| **P3** | 代码质量 | `_LazyPageMap.items()/values()` 有「隐式建页」副作用，内部代码误用一次就踩坑 | `mainwindow.py:204-208` | 从设计上杜绝 P0 类问题 | 小（加 raw_items/改名） |

---

## 1. 启动与运行性能

### 1.1 启动耗时拆解（源码，offscreen）

| 阶段 | 耗时 |
| --- | ---: |
| import PyQt5 | 63.2 ms |
| import theme | 0.8 ms |
| `QApplication()` | 8.3 ms |
| `build_stylesheet()`（首次，含箭头 PNG 生成） | 33.1 ms |
| import mainwindow（连带所有页面模块） | 69.3 ms |
| `MainWindow()` | 162.6 ms |
| `show()` + 首次事件循环 | 32.6 ms |
| **到首帧合计** | **370.0 ms** |

页面首次构建：

| 页面 | 耗时 |
| --- | ---: |
| tools（常用工具，9 个模块） | 93.3 ms |
| shell（Shell Tools） | 33.5 ms |
| initcode | 10.5 ms |
| transform | 0.1 ms |
| **全部页面** | **137.4 ms** |

**exe 真实启动**：两次实测窗口出现 **1917ms / 2111ms**；`ReadMe.md` 记录单文件 1.79s、
目录版 0.91s。差距约 1s，主要是单文件解包（57.7MB / 131 文件）+ DLL 加载。

**结论**：源码侧启动已经比较干净（惰性页面生效），继续抠只能拿到几十毫秒；
真正的大头是单文件解包。可选项见 1.6。

### 1.2 P0：关窗时把全部页面建出来（真实 bug）

`MainWindow._save_geometry()` → `_current_page_key()`：

```python
def _current_page_key(self):
    current = self.stack.currentWidget()
    for key, page in self.pages.items():   # ← 这里
        if page is current:
            return key
    return "tools"
```

`_LazyPageMap.items()` 会解析占位页（见 `mainwindow.py:204-208`），于是关窗时
把 4 个页面全部构造一遍。实测：

```
after ctor       ['transform']
save_geometry    122.6 ms
after save_geometry ['tools', 'shell', 'initcode', 'transform']
```

真实窗口下页面构造更贵（字体/样式 polish），关窗可能多 200~400ms；更麻烦的是
任何页面构造异常都会让「关窗」变成一次崩溃（`closeEvent` 里虽然吞异常，但
`_save_geometry` 在 try 里，页面构造失败会丢掉窗口位置保存）。

**建议**：不要遍历解析后的 pages。用当前页的 objectName（`page_<key>`）或
`self.nav.current_key()`，O(1)：

```python
def _current_page_key(self):
    name = self.stack.currentWidget().objectName()
    return name[5:] if name.startswith("page_") else "tools"
```

同时给 `_LazyPageMap` 加 `raw_items()`，内部代码一律用 raw，测试再显式用解析版。

### 1.3 P1：adb_commands.log 截断写放大

`shell_tools.py:392-440`：

- `LOG_KEEP_BYTES = 512 * 1024`
- `_flush_log()` 每 8KB 落盘一次，落盘后调 `_trim_log()`
- `_trim_log()` 在 `size > 512KB` 时，读末尾 512KB、重写整个文件

问题：重写后文件大小 = 512KB + 39 字节头部，**仍然 > 阈值**，所以下一次 8KB
落盘又触发一次全量重写。等于每 8KB 日志产生约 1MB 读写，且发生在 UI 线程
（`append_text()` → `_write_log()`）。

模拟 60 次超过阈值后的落盘：

| 方案 | 60 次落盘耗时 | 说明 |
| --- | ---: | --- |
| 当前（保留 512KB） | 104.9 ms | 每次都重写 |
| 高水位（>512KB 时只留 384KB） | 42.2 ms | 约 16 倍减少重写次数 |

10MB 的 logcat 估算：当前约 1250 次重写 ≈ 1.2GB I/O；高水位约 78 次 ≈ 78MB。

**建议**（任选）：
1. 最简单：`_trim_log` 保留 `LOG_KEEP_BYTES * 3 // 4`，让下次触发间隔 128KB；
2. 更彻底：`adb_commands.log` → `adb_commands.log.1` 轮转，O(1) rename；
3. 把 trim 放到后台线程/命令结束时做，别在每 8KB 的 UI 路径上做。

### 1.4 P2：Shell Tools 流式输出逐行直插 UI

`StreamThread.output_line` 每行发一个信号，`_on_stream_line()` → `append_text()`：

```python
def append_text(self, msg):
    self._reset_log_format()        # moveCursor + setCurrentCharFormat
    self.textBrowser.insertPlainText(msg)
    self.textBrowser.moveCursor(QTextCursor.End)
    self._write_log(msg)
```

自定义命令里跑 `logcat` / `dmesg -w` / 循环脚本时，每行都做一次光标与格式操作，
高频输出会让 UI 事件循环被信号淹没。日志分析页已经用 `_pending + 160ms QTimer`
合批（`tools_log.py:236-270`），Shell Tools 没有。

**建议**：复用同样的模式——`_on_stream_line` 只 append 到 `_pending`，100~160ms
定时 flush 一次；`_pending` 设上限（如 2000 行），超出丢最旧并提示。
`_reset_log_format()` 可以只在出现富文本后做一次，或 flush 时统一做。

### 1.5 P2：启动设备探测重复跑 adb

`_DeviceStatusProbe.work()`：

```python
ok, desc = _shell.probe_device()          # 内部跑一次 adb devices
devices = toolchain.online_devices()      # 又跑一次 adb devices
```

两次子进程串行，首屏设备状态至少多等一次 adb 往返（冷启动 adb server 时更明显）。

**建议**：让 `probe_device()` 直接返回 `(ok, desc, devices)`，或统一走
`toolchain.list_devices()` 一次拿全，再在内存里算描述与列表。

### 1.6 P2：单实例守卫顺序

`main()` 目前是：

```python
window = MainWindow()          # 先建整个界面
guard = app_runtime.SingleInstance(...)
if not guard.acquire():        # 才发现已有实例
    return 0
```

用户重复双击时，第二个进程会白建一遍界面（1~2s）再退出；而且 acquire 越晚，
「第一个实例还没开始 listen」的竞态窗口越大。

**建议**：先 `guard.acquire()`，失败立即退出；成功后再建 `MainWindow`，最后把
激活回调挂到 guard 上（`guard._on_activate = ...` 或加 `set_on_activate()`）。

### 1.7 单文件启动的大头（可选实验，不建议直接改）

- **UPX 取舍**：spec 里 `upx=True`。UPX 解压 58MB DLL 每次启动都要花时间；
  关掉 UPX 可能让解包更快但 exe 变大（需实测，别凭感觉改）。
- **裁 Qt 插件**：解包目录里有 `qminimal.dll` 825KB + `qoffscreen.dll` 737KB，
  产品运行只需要 `qwindows.dll`；`imageformats` 里也可以只留 png/ico/jpeg。
  预计省 1.5~2MB / 几个文件，对 2s 启动是小数，但能减少解包文件数。
- **splash**：PyInstaller 原生 splash 可以在解包阶段就显示，保住单 exe；
  代价是引入 Tcl/Tk 运行时（约 2~3MB）。如果用户在意「双击后没反应」，这是
  唯一能改善**感知**启动的办法。
- **目录版**：0.91s，但用户已否决（要单 exe），不再提。
- **微优化**：`build_stylesheet()` 首次 33ms 里有箭头 PNG 生成，可在打包时预生成；
  页面模块惰性 import 约省 30ms（源码），优先级低。

---

## 2. 界面与适配

### 2.1 P1：150% 缩放下最小尺寸超出屏幕

`mainwindow.py:300` 硬编码 `setMinimumSize(1300, 700)`。在 1920×1080 @150% 下：

```
dpr = 1.5
logical available = 1280 × 693
min window 1300×700 fits? False False
```

Windows 会把窗口放到比可用区还大，右侧/底部（状态栏、设备下拉框）可能看不到，
而且用户无法把窗口缩到屏幕内。125% 下（1536×837）没问题。

**建议**（按改动量从小到大）：
1. 启动时按 `primaryScreen().availableGeometry()` 收最小尺寸：
   `min_w = min(1300, avail.width() - 40)`，`min_h = min(700, avail.height() - 60)`；
   同时确保各页有滚动兜底（Shell Tools / 常用工具已有）。
2. 增加「紧凑模式」：屏幕逻辑宽度 < 1360 时，默认收起右侧执行结果面板、
   侧边栏 208 → 180、常用工具导航 150 → 128。
3. 长期：Shell Tools 三列网格在窄宽度下改两列（现在靠滚动兜底）。

> 注意：`ReadMe.md` 写 1300 是「内容区 610 + 面板 270 + 导航 150 + 侧边栏 208」
> 算出来的底线。方案 2/3 才能真正降下去，方案 1 只是保证窗口不超出屏幕。

### 2.2 P2：侧边栏高度余量不足

实测 1300×700 时：

```
central = 662, nav.minimumSizeHint = 693
lowest visible child bottom = 647
```

当前靠布局压缩 spacing 勉强放下（footer 还在），但只剩约 15px 余量；
再加一个「快捷操作」或系统字体变大就会裁掉底部。侧边栏没有滚动区。

**建议**：`Sidebar` 外层套 `QScrollArea`（竖向 AsNeeded），或把快捷操作收进
「更多」菜单；至少给 `add_quick_actions` 的按钮加 `setSizePolicy(Fixed, Fixed)`
并让布局在空间不足时滚动而不是压扁。

### 2.3 P1/P2：设备信息刷新时关窗会卡

`tools_device.QueryWorker.stop()` 只 `self._stop = True`，正在跑的
`subprocess.run(..., timeout=12)` 不会被打断；`DeviceInfoSection.stop()` 随后
`wait(4000)` 在 UI 线程等。用户点刷新后马上关窗，最多卡 4 秒；4 秒没结束，
QThread 仍可能在窗口销毁时被回收（Qt 会警告甚至崩）。

**建议**：`QueryWorker` 保存 `Popen` 引用，`stop()` 里 `kill_process_tree()`，
`wait(1000)` 即可；与 `CommandWorker`/`Collector` 的做法保持一致。

### 2.4 P2：主题切换只提示「重启后生效」

`settings_dialog.py:111` 的说明是诚实的（图标颜色在构造时烤进去，见
`theme.set_mode()` 注释），但用户体验可以更好：设置保存后直接给一个
「立即重启应用」按钮，调用现有的 `_restart_for_update` 同类逻辑（或
`QProcess.startDetached` + `app.quit()`），省掉用户手动关开。

### 2.5 P2：更新日志硬编码

`mainwindow.py:902-1439` 是约 500 行的更新日志字符串。每次发版都要在
`mainwindow.py`、`README`、`func-list.md` 三处改。建议移到 `CHANGELOG.md`，
`show_changelog()` 读文件；这样也能和 GitHub Release notes 共用一份源。

---

## 3. 新功能候选（按性价比排序）

> 这些是「有明确使用场景、和现有代码能复用」的候选，不代表都要做；等你点头。

| 优先 | 功能 | 价值 | 复用/改动 | 复杂度 |
| --- | --- | --- | --- | --- |
| 1 | **多设备批量执行**：设备下拉框加「全部设备」，快捷操作/命令面板/常用工具对每台依次执行并标注序列号 | 多板工位高频；现在只有现场包支持逐台 | 复用 `tools_sitepack` 的 queue 逻辑 + `toolchain.online_devices()` | 中 |
| 2 | **时序参数预设**：给 hfp/hbp/hsa/vfp/vbp/vsa/lanes/bpp/分辨率/fps 命名保存，一键加载/导出 txt | LCM 调试反复填同一组参数；现在每次重输 | `timing.py` 已有数据结构，存 `DisplayTools.json` 新段 | 中 |
| 3 | **ADB over Wi-Fi**：`adb tcpip 5555` / `connect <ip>:5555` / `disconnect`，IP 历史 | 板子不方便插线时常用 | Shell Tools 加一张卡 + `device_path_history` 同款历史 | 小 |
| 4 | **命令面板最近使用**：Ctrl+K 顶部显示最近 5~10 条，可固定为收藏 | 每天重复命令多，收藏页维护成本高 | `command_store` 加 `recent` 段；执行时记录 | 小 |
| 5 | **配置/命令集导入导出**：导出 `DisplayTools.json`（或只导 commands/path_bookmarks），导入时合并 | 同事之间共享命令集、换机迁移 | `app_data` 已有单文件结构 | 小 |
| 6 | **日志过滤预设**：display / dsi / esd / panic / 闪屏 等关键字组，一键套用 | 日志分析页现在每次手敲 `dsi|lcm` | `tools_log` 加预设下拉 + JSON | 小 |
| 7 | **从设备自动读时序/分辨率**（func-list #37，标「待定」） | 减少手填 spec；但平台字段不统一 | 解析 `dumpsys display` / SurfaceFlinger，填现有输入框 | 中/高 |
| 8 | **DCS 命令预设/历史** | 常用初始化序列一键重放 | `initcode_builder` + 收藏 | 中 |

不建议现在做：更新日志 Release 弹窗、第三行 fastboot 分区、onedir 打包、
Android debug 命令扩充——都已有明确否决/等待记录，别重复提。

---

## 4. 建议实施顺序

**第一批（低风险、当天可完成，建议先做）**
1. 关窗误建全部页面（P0，1 处）
2. `adb_commands.log` 高水位截断（P1，1 处）
3. 单实例守卫提前 acquire（P2，几行）
4. 设备探测合并成一次 `adb devices`（P2，小重构）
5. 设备信息 `QueryWorker` 可杀进程（P1，小改）

**第二批（界面适配）**
6. 按屏幕可用区收最小尺寸 + 紧凑模式（P1）
7. 侧边栏滚动/快捷操作折叠（P2）
8. 设置里加「立即重启应用」（P2）

**第三批（功能，需你选）**
9. 多设备批量执行
10. 时序参数预设
11. ADB over Wi-Fi
12. 命令面板最近使用 / 配置导入导出 / 日志预设

### 第一批实施记录（2026-12）

已完成并通过 `run_checks.py`（11 项检查全过，逻辑自测 364 项）：

| 项 | 改动 | 验证 |
| --- | --- | --- |
| 关窗误建页面 | `_current_page_key()` 改为读 `objectName`，不再遍历 `pages.items()` | 自测新增「取当前页 key 不触发惰性建页」；实测建页数 1 → 1 |
| 日志写放大 | 超过 `LOG_KEEP_BYTES`（512KB）时截到 `LOG_TRIM_TARGET_BYTES`（384KB），留 128KB 余量 | 原有轮转自测通过，文件仍 ≤ 上限 |
| 单实例顺序 | `main()` 先 `guard.acquire()` 再建 `MainWindow()`，回调用 `set_on_activate()` 后补 | 启动冒烟通过 |
| 设备探测重复 adb | 新增 `toolchain.parse_devices()` / `list_devices_checked()`，探测线程只跑一次 `adb devices` | 多设备自测新增输出解析用例 |
| 查询线程不可杀 | `QueryWorker` 改用 `Popen` 保存进程，`stop()` 调 `kill_process_tree()` | 自测检查 `stop()` 走进程树；实测停止耗时 0.32s（原来最长等 4s） |

### 第二批实施记录（2026-12）

已完成并通过 `run_checks.py`（11 项检查全过，逻辑自测 364 项）：

| 项 | 改动 | 验证 |
| --- | --- | --- |
| 默认窗口 | 默认尺寸 1360×840；宽度给执行结果面板留出 280px、左侧内容区留出 610px+，高度保持 840，Shell Tools 内容可完整显示。老版本存过的大尺寸只忽略一次并清掉旧值（`window_default_version`），之后照常记住用户拖的大小 | 实测外层 1376×879，客户区 1360×840；1360×840 布局检查通过 |
| 150% 最小尺寸 | 新增 `compute_window_min_size()`：最小尺寸按屏幕逻辑可用区收，并夹到 960×560 绝对下限 | 150% 实测可用区 1280×693 → 最小 1200×633，窗口不再超出屏幕 |
| 紧凑模式 | 逻辑宽度 <1360 或高度 <800 时启用：侧边栏 208→184（隐藏品牌副标题、内边距 12→10）、常用工具模块导航 150→132 | 150% 实测侧边栏 184 / 模块导航 132；执行结果面板 280→250（四个按钮不再挤） |
| 侧边栏滚动 | `Sidebar` 内容套 `QScrollArea`（竖向 AsNeeded），快捷操作/底栏不再被压扁 | 150% + 最小高度实测内容 687 > 视口 599，滚动条正常出现 |
| 设置里立即重启 | 设置对话框新增「保存并重启」；`SingleInstance.release()` 先释放实例名，再用 `QProcess.startDetached()` 拉起新进程 | 自测检查按钮与入口；重启路径复用现有单实例机制，避免新旧进程互抢 |

第二批未改动「面板宽度」的既有约定；第三批把执行结果面板从 270→240 加宽到
280→250，窄屏优先靠侧边栏收窄与页面滚动兜底。

### 第三批实施记录（2026-12）

按用户选择，**多设备批量执行不做**；其余功能已实现，`run_checks.py` 11 项全过，
逻辑自测 364 → 388 项：

| 项 | 改动 | 验证 |
| --- | --- | --- |
| 时序参数预设 | 时序卡新增预设下拉 + 保存 / 删除 / 导出；存 `DisplayTools.json` 的 `timing_presets` 段 | 自测保存、载入回填、删除、同名覆盖、导出文件 |
| ADB over Wi-Fi | **常用工具 → 无线调试**（第 7 个模块）新增卡片：`adb tcpip 5555` / `adb connect` / `adb disconnect`，IP 历史存 `config.wifi_ip_history` | 自测地址补端口、连接成功判定、历史回填；无设备时不执行真机命令 |
| 执行结果清除 | 常用工具右侧「执行结果」面板复制/导出旁新增「清除」按钮 | 自测点击后视图与状态栏都归零 |
| 命令面板最近使用 | `command_store` 新增 `recent_commands` 段（最多 10 条，去重且新的在前）；Ctrl+K 顶部显示最近，执行时自动记录 | 自测去重、上限、面板顶部展示且不重复 |
| 配置 / 命令集导入导出 | 新增 `config_transfer.py`：导出命令、书签、预设和大部分设置（排除 token / 窗口位置 / 工具链路径）；导入按命令文本、书签并集、预设名字合并 | 自测导出内容、token 排除、导入只追加不覆盖、跳过窗口尺寸 |
| 日志过滤预设 | 日志分析新增「显示 / DSI、ESD、Panic、闪屏、触摸」关键字组，选择后填入过滤框 | 自测预设填入与「全部」清空 |
| DCS 包构造 | 先加预设后按用户要求**整块删除**：DCS 卡片、预设段与 `timing.py` 的 DCS 构造函数全部移除 | 自测不再包含 DCS 用例；显示调试高度释放给时序卡 |
| 从设备读时序 | **原 v3.2.36 已有**「设备读取」按钮（`dumpsys display` → `timing.parse_timing_text`），本批未重复实现 | 原有剪贴板/设备解析自测继续通过 |

新增模块：`app_presets.py`（命名预设通用读写）、`config_transfer.py`（导入导出）。
`app_data.py` 改为保留未知列表段，避免新增预设段在加载时被丢掉。

### 后续 v3.2.39（显示调试微调）

- 背光卡重排：亮度条固定 150px，读取 / 读 actual / 写节点分两行，节点说明收成单行省略 + tooltip。
- 删除亮度表功能：显示调试「亮度表…」按钮、`brightness_map.py`、`brightness_map_dialog.py` 及相关自测全部移除。
- selftest 388 → 371 项。

---

## 附：本次测量脚本与命令

- 启动拆解脚本：`_analysis_artifacts/startup_profile.py`
- 运行：
  ```powershell
  $env:PYTHONUTF8='1'; $env:QT_QPA_FONTDIR='C:\Windows\Fonts'
  $env:QT_QPA_PLATFORM='offscreen'
  .venv\Scripts\python.exe _analysis_artifacts\startup_profile.py
  ```
- exe 启动计时：`Start-Process dist\DisplayTools.exe`，轮询
  `Get-Process DisplayTools` 的 `MainWindowHandle`。
- 150% 缩放模拟：`$env:QT_SCALE_FACTOR='1.5'`，读
  `primaryScreen().availableGeometry()`。
