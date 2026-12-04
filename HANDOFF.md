# HANDOFF.md — DisplayTools 项目交接

**最后更新**：2026-12-04
**本次更新原因**：v3.2.46 发版后交接给新 agent；同时记录了 GitHub Release 落后、单文件启动、模块按需创建等注意事项

---

## 1. 我们在做什么任务

**DisplayTools**：PyQt5 5.15.10 单窗口桌面工具集，面向 BSP / LCM 屏体调试
（背光、分辨率/刷新率、时序带宽、屏幕 DPI、initcode 转换、日志分析、
fastboot 烧录、无线 ADB、性能监控等）。

| 项 | 值 |
| --- | --- |
| 仓库根 | `D:\00_project\99_AIBIN\python\bsp_tools\bsp_tools` |
| 远端 | `git@github.com:0aibin0/bsp_tools.git`，分支 **master**（`main` 已删，CI 只跑 master） |
| 当前版本 | **v3.2.46**（tag `v3.2.46`；`git tag --list` 看全部） |
| 应用入口 | `bsp_tools/mainwindow.py`（注意：在 `bsp_tools/` 子目录，**不在仓库根**） |
| 打包 spec | `bsp_tools/DisplayTools.spec` → `bsp_tools/dist/DisplayTools.exe`（**文件名永不带版本号**） |
| 本机数据 | `DisplayTools.json`（exe/源码同目录；config / commands / path_bookmarks / timing_presets / log_filter_presets / recent_commands 等段，运行时生成、不入库） |

**目录约定**：

```
README.md               # 门面：功能表、目录树、发版流程
func-list.md            # 功能清单（一行一功能，带编号 + 每次版本的「处理」列）
bsp_tools/ReadMe.md     # 开发细节主文档：布局约定、面板宽度、模块创建规则、发版自查清单
docs/analysis/          # ★ 每个问题/功能一份分析文档
docs/superpowers/       # v3.1 界面现代化设计稿（历史）
_analysis_artifacts/    # 分析/性能验证脚本（.py，中间日志不入库）
devtools/               # 自查脚本（selftest / check_* / run_checks.py）
bsp_tools/dist/DisplayTools.exe  # 最新 exe，「检查更新」从这里取
```

**核心开发原则**：

1. **侧边栏「快捷操作」或 Ctrl+K 命令面板已有的命令，页面上不摆重复入口。**
2. 常用工具页模块**按需创建**：`CommonToolsPage` 只建容器和导航，
   `show_section(key)` / `sections[key]` 第一次访问才构造；共享 `CommandRunner`
   在模块创建时注入；关闭时只停已经创建的模块。新增模块必须遵守，
   不要把 `section_class(self)` 放回 `_build_ui`。
3. **分析类工作**：每个问题/功能一份 `docs/analysis/*.md`（只 md，不 docx）；
   辅助脚本/中间文件进 `_analysis_artifacts/`，不散落根目录。
4. 界面改动后跑 `run_checks.py`（11 项，含布局检查）才算过。
5. 发版 = bump `theme.APP_VERSION` → `run_checks` → PyInstaller →
   commit（含 exe）→ tag → push → 更新桌面副本 → 等 CI。
   用户没说「发版」时不要 commit/push/版本号。

---

## 2. 已经完成了什么

### 版本线（近 10 次，全部已推送 + CI 绿）

`v3.2.37` 启动/关窗稳定性 + 150% 缩放适配 + 侧边栏滚动 + 设置里保存并重启 →
`v3.2.38` 时序预设 / 无线调试 / 命令面板最近使用 / 配置导入导出 /
日志过滤预设 + 显示调试精简 →
`v3.2.39` 背光卡布局调整 + 亮度表功能删除 →
`v3.2.40` 设置里新增 adb / fastboot 环境自检 →
`v3.2.41` 日志错误摘要 / 触摸录制回放 / 自定义日志预设 / 文件批量传输 / 屏体档案 →
`v3.2.42` 时序卡行顺序调整（屏体档案、屏幕 DPI 提到前两行）→
`v3.2.43` 无线调试自动 IP / 一键重连、性能 CSV + 可配置阈值、录屏移到显示调试 →
`v3.2.44` 常用工具页模块按需创建（打开页不再一次建 10 个模块）→
`v3.2.45` 单文件包裁剪未用 Qt 组件（25.1MB → 23.0MB）→
`v3.2.46` 修「检查更新」被旧 Release 压住。

### 测试基线（当前全绿）

- `devtools/selftest.py`：**402 项**（界面/逻辑/回归断言）
- `run_checks.py`：**11 项**（selftest、主题、时序解析、多设备、initcode 反解、
  布局检查、换行标签、面板宽度、说明框、控件尺寸、启动冒烟）
- `devtools/check_initcode.py`：140 项；`check_timing.py`：含表格公式对照
- 真机类（`run_checks.py device`）：设备信息 / 显示读写 / 现场包，需要接设备

### 关键机制（已实现且稳定）

- **页面惰性创建**：`_LazyPageMap`，启动只建当前页，`pages[key]` 自动解析
- **常用工具模块惰性创建**：`_LazySectionMap` + `_prepare_section`
  - 实测常用工具页容器构建 124~140ms → 约 8ms
  - 所有页面容器构建 143~168ms → 约 29~30ms
- **异步设备探测**：daemon 线程 + 主线程轮询（不用 QThread）
- **环境自检**：设置 →「环境自检」，检查 adb / fastboot 路径、版本、
  adb server、设备状态（device / unauthorized / offline），支持复制报告；
  不随包分发 platform-tools
- **日志错误摘要**：按 tag + 归一化消息聚类错误/致命日志
- **日志过滤预设**：内置 + 自定义（`log_filter_presets`）
- **触摸事件录制/回放**：`getevent -t` 保存 JSON；回放用 sendevent 脚本
- **性能监控**：CSV 导出（UTF-8-SIG）；6 项阈值告警可在「阈值设置…」修改
- **无线调试**：自动读取设备 IP、一键重连、IP 历史
- **屏体档案**：时序 + 屏幕 DPI（模式/对角线/物理宽高/目标 PPI）
- **单文件打包**：exe 约 23.0MB；已剔除未用 Qt 翻译/平台/图片插件
- **自更新**：`update_check.py` 下载→校验→换文件→重启；三道完整性校验；
  **Release 落后时会改用最新 tag**（见第 3 节）
- **单实例**：`SingleInstance` 先 acquire 再建窗口；重启前 `release()`，
  避免新旧进程互抢

---

## 3. 当前状态 / 最重要的注意事项

**无阻塞，没有进行中的任务。** v3.2.46 已发版、CI 绿、工作区干净。

### GitHub Release 仍是 v3.2.40（重要）

- GitHub 的 `/releases/latest` 目前仍返回 **v3.2.40**，而仓库 tags 已经到 **v3.2.46**。
- v3.2.46 已修「检查更新」逻辑：release 比 tags 旧时，改用最新 tag，
  并从仓库 `bsp_tools/dist/DisplayTools.exe` 取 exe。
- **但旧版客户端（v3.2.45 及以前）还没有这个修复**，它们仍会把 v3.2.40
  当成远端最新。要让旧客户端也能看到新版本，需要**在 GitHub 手动创建
  v3.2.46 的 Release**（或给已有 Release 更新 tag），本机没有 `gh` CLI，
  也没有可用的 GitHub token，无法自动创建。
- 新 agent 如果有 GitHub 权限，优先建议：手动建一次 Release（tag 选
  `v3.2.46`，附件可选仓库里的 `DisplayTools.exe`），之后检查更新就正常了。

---

## 4. 下一步计划 / 发版流程

### 收到新需求后的标准流程

```powershell
# 0) 切到仓库根
cd D:\00_project\99_AIBIN\python\bsp_tools\bsp_tools

# 1) 跑自查（改完代码必须过）
$env:PYTHONUTF8='1'; $env:QT_QPA_FONTDIR='C:\Windows\Fonts'
.venv\Scripts\python.exe run_checks.py

# 2) 用户说「发版」时：
#    theme.py bump APP_VERSION
#    mainwindow.py 更新日志加条目
#    README badge/当前版本
#    func-list.md 加「本次已执行（vX.Y.Z）」
#    HANDOFF.md 更新当前版本/测试基线/历史
Set-Location bsp_tools
..\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean DisplayTools.spec
#    实测启动（标题应是新版本号）
#    回到仓库根 commit（必须包含 dist/DisplayTools.exe）
#    git tag vX.Y.Z
#    git push origin master vX.Y.Z
#    覆盖 D:\Desktop\shell_tools\DisplayTools.exe
#    等 CI（约 60s）：
#    api.github.com/repos/0aibin0/bsp_tools/commits/master/check-runs
```

**注意**：

- 单文件 exe 启动约 1.3~2.0s，主要成本是每次解包 Qt/Python；
  用户已明确选择**继续单文件**，不要改成 onedir，除非用户改口。
- `DisplayTools_onedir.spec` 保留，但不要默认使用。
- GitHub Release 若继续不更新，老客户端只能看到旧版；建议每次发版顺手建 Release。

### 有记录但未做的候选（用户没点头前别动）

- **多设备批量执行**：用户明确不需要
- **第三行 fastboot 分区**：用户说先保持两个
- **Android debug 命令扩充**：用户说暂时不用
- **目录版 onedir**：用户已否决（保持单 exe）；启动慢主要是单文件解包
- 更新日志 Release 弹窗：需要 Release 正文，暂缓

---

## 5. 环境注意（本机）

- **启动源码**（入口在子目录）：
  ```powershell
  Start-Process '<repo>\.venv\Scripts\pythonw.exe' -ArgumentList 'mainwindow.py' `
    -WorkingDirectory '<repo>\bsp_tools'
  ```
- **单实例坑**：杀 `pythonw` / `python` / `DisplayTools` 三种进程后
  **至少等 5~6 秒**再启动，否则新进程连到未释放的 QLocalServer 管道，
  打印「正在运行」后自己退出。
- 真机验证：`D:\01_tools\platform-tools_r33.0.3-windows\platform-tools`
  在 PATH（本机实际路径以 `toolchain.describe("adb")` 为准）；
  设备 T820 常连。
- 打包运行时解包在 exe 旁（`runtime_tmpdir='.'`），**不能改回默认**：
  系统 Temp 被本机安全策略拦，`LoadLibrary python311.dll` 会失败。
- 布局/截图脚本必须设 `QT_QPA_FONTDIR=C:\Windows\Fonts`，否则 CI/offscreen
  缺中文字体会误报「文字裁切」。

---

## 6. 踩过的坑（绝对不要再踩）

### 配置类型陷阱（`app_config`）

`config.get()` **永远返回 `str`**：

| 错误写法 | 后果 | 正确写法 |
| --- | --- | --- |
| `bool(config.get('k'))` | `bool('False')` = **True**，开关关不掉 | `config.get_bool('k', fallback)` |
| `isinstance(config.get('k'), list)` | 读回是 `"[894, 705]"`，判断永远 False | `json.dumps` / `json.loads` |
| 需要数字 | — | `config.get_int(k, fallback)` |

`layout_min_size` 缓存曾因 `isinstance` 判断失效，每次启动白测 389ms。

### 界面 / Qt

- **样式表 `QWidget{font-family}` 覆盖 `setFont()`**：代码区等宽字体必须走
  样式表 `code="true"` 属性选择器（`ui_widgets.mark_code_view`），
  不要改 objectName（findChild/自测按名字定位）。
- **QComboBox 占位文字长度会影响 sizeHint**：并排两行要固定宽度 + 同句占位。
- **不要用 QThread 做后台探测**：父窗口销毁时线程还在跑会导致
  `QThread: Destroyed while thread is still running`；探测用 daemon 线程。
  录屏用 QProcess（已按需创建并在关闭时收掉）。
- **`statusBar()` 首次调用约 170ms 是 Qt 固有成本**，不是 bug。
- **布局检查必须设 `QT_QPA_FONTDIR=C:\Windows\Fonts`**，否则误报裁切。
- 测试断言别写死「默认值」；配置里可能留着上次测试的值。

### fastboot / 显示（协议级）

- **QCOM DSI 数组**：包长必须 = `7 + tx_len`；第 6/7 字节大端；
  包头第 2 字节每包都是 `01`；dtype 保留原始值。
- **mipi clk 口径**：`实际pclk × bpp ÷ 0.9 ÷ lanes`（MHz），
  对齐 `t820-lcm-porch.xlsx` H11/F11；结果区不列 byte clock。
- **烧录失败即停**。
- **DCS 包构造、亮度表已删除**，不要加回来；屏体写入走 Shell Tools 自定义命令。

### 打包 / 发布

- exe **永远不带版本号**；检查更新从 `bsp_tools/dist/DisplayTools.exe` 取。
- **commit 里必须带新 exe**，否则检查更新拿到的还是旧版。
- `DisplayTools.spec` 的 `BINARY_SKIP_PREFIXES` 已裁掉 Qt 翻译/未用插件；
  改打包配置后要实测启动、单实例、环境自检。
- GitHub Release 与 tag 可能不同步：检查更新代码已兼容 tags，但老客户端仍依赖 Release。

---

## 7. 给新 agent 的交接检查清单

1. 读本文件 + `bsp_tools/ReadMe.md` + `func-list.md` 最近一节。
2. `git status` 应为干净；`git log -1` 应是 v3.2.46 发版提交。
3. 跑一遍 `run_checks.py`，确认 11 项 / 402 项全过。
4. 用户说改功能时，先看 `docs/analysis/` 有没有同名分析，避免重复实现。
5. 新增常用工具模块时遵守「按需创建」规则，并在 selftest 加“不预建”断言。
6. 用户说「发版」再 bump 版本/commit/tag/push；否则不要动版本号。

---

## 附：本阶段新增分析文档

| 文档 | 主题 |
| --- | --- |
| `docs/analysis/ADB_ENVIRONMENT_SELFCHECK_ANALYSIS.md` | 共享工具时 adb 环境自检方案与实现 |
| `docs/analysis/COMMON_TOOLS_ENHANCEMENTS_2026-12.md` | 日志摘要 / 触摸录制 / 自定义预设 / 批量文件 / 屏体档案 / 无线 IP / 性能 CSV / 录屏入口 |
| `docs/analysis/LAZY_COMMON_TOOLS_SECTIONS_2026-12.md` | 常用工具页按需创建的性能实测（124~140ms → 8ms） |
