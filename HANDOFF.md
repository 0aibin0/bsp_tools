# HANDOFF.md — DisplayTools 项目交接

**最后更新**：2026-12-08
**本次更新原因**：整理仓库、核实状态并交接给新 agent（测试全绿、GitHub Release 已补建、新增分析文档归档）

---

## 1. 我们在做什么任务

**DisplayTools**：PyQt5 5.15.10 单窗口桌面工具集，面向 BSP / LCM 屏体调试
（背光、分辨率/刷新率、时序带宽、屏幕 DPI、initcode 转换、日志分析、
fastboot 烧录、无线 ADB、性能监控等）。

| 项 | 值 |
| --- | --- |
| 仓库根 | `D:\00_project\99_AIBIN\python\bsp_tools\bsp_tools` |
| 远端 | `git@github.com:0aibin0/bsp_tools.git`，分支 **master**（`main` 已删，CI 只跑 master） |
| 当前版本 | **v3.2.57**（tag `v3.2.57`） |
| 应用入口 | `bsp_tools/mainwindow.py`（在 `bsp_tools/` 子目录，**不在仓库根**） |
| 打包 spec | `bsp_tools/DisplayTools.spec` → `bsp_tools/dist/DisplayTools.exe`（**文件名永不带版本号**） |
| 本机数据 | `DisplayTools.json`（exe/源码同目录；config / commands / path_bookmarks 等段，运行时生成、不入库） |

**目录约定**：

```
README.md               # 门面：功能总览、目录树、发版流程
func-list.md            # 功能清单（★ 但内容停留在 v3.2.0 的 82 项基线，见第 3 节）
bsp_tools/ReadMe.md     # 开发细节主文档：布局约定、面板宽度、模块创建规则、发版自查清单
docs/analysis/          # ★ 每个问题/功能一份分析文档（只 md）
docs/superpowers/       # v3.1 界面现代化设计稿（历史）
_analysis_artifacts/    # 分析/验证脚本（.py/.mjs；中间产物不进库）
devtools/               # 自查脚本（selftest / check_* / run_checks.py）
devtools/shots_compare/ # 界面截图（gitignore）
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
   commit（含 exe）→ tag → push → **CI 自动建 Release** → 更新桌面副本 → 等 CI。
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
`v3.2.46` 修「检查更新」被旧 Release 压住 →
`v3.2.47` 侧边栏 Shell Tools 提到第一行、日志分析加「复制」、CI 推 tag 自动建 Release →
`v3.2.48` 整体 UI 重构（卡片阴影/强调条、按钮输入三态、导航激活态、深色同步）→
`v3.2.49` 常用工具新增「摄像头调试」模块（相机列表 / HAL 状态 / 快速抓图 / 相机日志）→
`v3.2.50` 触摸调试改版（分辨率自适应、坐标注入合并、截图取点、长按/双击、事件列表、录制回放增强）→
`v3.2.51` 现场包大改（29 项含截图/显示XML/bugreport、分组勾选、方案保存、自定义项、中文备注、超时保留）→
`v3.2.52` 顶栏精简（更新日志并入关于，新增 F1 帮助）→
`v3.2.53` Initcode Builder 全量优化（丢弃行可见、状态分行、示例/文件读写/快捷键/逗号开关、
格式卡对齐、hex 框不折行）→
`v3.2.54` 死代码清理 + 打包精简（exe 22.01 → 20.04 MB）→
`v3.2.55` 完成/失败提示只写右侧 Log 框，浮层最宽 420px →
`v3.2.56` 浮层保留、宽度对齐当前页右侧 Log 框（无日志框时兜底 420px）→
`v3.2.57` 浮层按 Log 框居中定位（宽度 + 中心都对）。

### 测试基线（2026-12-08 实测全绿）

- `run_checks.py`：**11 项 PASS**（逻辑自测、主题、时序、多设备、initcode、
  布局检查、换行标签、面板宽度、说明框、控件尺寸、启动冒烟）
- `devtools/selftest.py`：**402 项**（界面/逻辑/回归断言）
- `devtools/check_initcode.py`：140 项；`check_timing.py`：含表格公式对照
- 真机类（`run_checks.py device`）：设备信息 / 显示读写 / 现场包，需要接设备

### 关键机制（已实现且稳定）

- **页面惰性创建**：`_LazyPageMap`，启动只建当前页，`pages[key]` 自动解析
- **常用工具模块惰性创建**：`_LazySectionMap` + `_prepare_section`
  （常用工具页容器构建 124~140ms → 约 8ms；所有页面容器 143~168ms → 约 30ms）
- **异步设备探测**：daemon 线程 + 主线程轮询（不用 QThread）
- **环境自检**：设置 →「环境自检」，检查 adb / fastboot 路径、版本、
  adb server、设备状态；支持复制报告；不随包分发 platform-tools
- **日志错误摘要**：按 tag + 归一化消息聚类错误/致命日志
- **日志过滤预设**：内置 + 自定义（`log_filter_presets`）
- **触摸事件录制/回放**：`getevent -t` 保存 JSON；回放用 sendevent 脚本
- **性能监控**：CSV 导出（UTF-8-SIG）；6 项阈值告警可配置
- **无线调试**：自动读取设备 IP、一键重连、IP 历史
- **屏体档案**：时序 + 屏幕 DPI（模式/对角线/物理宽高/目标 PPI）
- **单文件打包**：exe 约 23.0MB；已剔除未用 Qt 翻译/平台/图片插件
- **自更新**：`update_check.py` 下载→校验→换文件→重启；三道完整性校验；
  Release 落后时改用最新 tag
- **单实例**：`SingleInstance` 先 acquire 再建窗口；重启前 `release()`

### 2026-12-08 本次整理（交接前）

- **GitHub Release v3.2.46 已补建**（此前只有 v3.2.40 的 Release，导致 ≤v3.2.45
  的旧客户端永远显示「已是最新版本」）。现在 `/releases/latest` = v3.2.46，
  附件 `DisplayTools.exe` 23,000,826 B，sha256 `3cc51eef…411`（与仓库 dist 一致）。
- 新增 5 份分析文档 + 9 个验证脚本（见第 7 节索引），已归档进 `docs/analysis/`
  与 `_analysis_artifacts/`。
- 清掉临时抽取产物（`_analysis_artifacts/_asar/`、调试截图），只留脚本与结论。
- 复核：`git status` 干净、`run_checks` 11/11 通过。

---

## 3. 当前状态 / 最重要的注意事项

**无阻塞，没有进行中的任务。** 工作区干净，HEAD = tag `v3.2.57` = `origin/master`。

- **GitHub Release 跟着发版自动走**（重要）：从 v3.2.47 起 `.github/workflows/release.yml`
  在推 `vX.Y.Z` tag 时自动建 Release 并挂 `dist/DisplayTools.exe`。
  ≤v3.2.45 的客户端只认 `/releases/latest`，所以**必须推 tag**（只推 master 不会建 Release）；
  手工建只作为 CI 不可用时的兜底。
- **代理（本机）**：用户级 `HTTP_PROXY/HTTPS_PROXY/ALL_PROXY` = `http://10.71.252.38:3128`
  （2026-12-05 从 `10.71.251.52` 换过来），`~/.dsh/net-proxy.json` 同值。
  直连 `api.deepseek.com` / `opencode.ai` 不通，更新/下载都依赖这个代理。
- **PyQt5 是 GPLv3 / 商业双许可**：内部使用没问题；若要对外分发 exe，
  需开源或买授权（或迁 PySide6，未做）。
- **已否决的方向**（不要重提）：
  - Fluent 换皮（`PyQt-Fluent-Widgets`）：同内容多占约 19% 高度、exe +3~6MB，
    观感只是「另一种现代」，见 `docs/analysis/UI_REFRESH_OPTIONS_ANALYSIS.md`
  - Rust 重写：逻辑层无性能可挖（I/O 密集），UI 重写 1.5~2.5 人月，
    见 `docs/analysis/RUST_REWRITE_FEASIBILITY_ANALYSIS.md`
- **`func-list.md` 已过期**：仍是 v3.2.0 的 82 项基线（异常守护/电池调试等已删）。
  当前功能以 `docs/analysis/FEATURES_INVENTORY_ANALYSIS.md` 为准；如需恢复
  func-list，应先按现状重生成。
- **仍硬编码**：更新日志在 `bsp_tools/mainwindow.py`（约 995 行起，几百行字符串），
  发版要手改；可改成读 `CHANGELOG`/Release notes（未做，见优化文档）。

### 有记录但未做的候选（用户没点头前别动）

- 多设备批量执行：用户明确不需要
- 第三行 fastboot 分区：用户说先保持两个
- Android debug 命令扩充：用户说暂时不用
- 目录版 onedir：用户已否决（保持单 exe）
- 换 UI 库 / Rust 重构：已评估否决（见上）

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
#    func-list.md 加「本次已执行（vX.Y.Z）」   ← 文件已停滞在 v3.2.0，按现状处理
#    HANDOFF.md 更新当前版本/测试基线/历史
Set-Location bsp_tools
..\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean DisplayTools.spec
#    实测启动（标题应是新版本号）
#    回到仓库根 commit（必须包含 dist/DisplayTools.exe）
#    git tag vX.Y.Z
#    git push origin master vX.Y.Z
#    ★ 推 tag 后 CI 自动建 Release（.github/workflows/release.yml）：
#       校验 dist/DisplayTools.exe 已提交 → 建 Release → 挂附件 → 自动 notes → latest
#    手工兜底（CI 不可用时）：
#       https://github.com/0aibin0/bsp_tools/releases/new?tag=vX.Y.Z
#       标题 DisplayTools vX.Y.Z；勾 Latest；附件 bsp_tools/dist/DisplayTools.exe
#    覆盖 D:\Desktop\shell_tools\DisplayTools.exe
#    等 CI（约 60s）：
#    api.github.com/repos/0aibin0/bsp_tools/commits/master/check-runs
```

**注意**：

- 单文件 exe 启动约 1.3~2.0s，主要成本是每次解包 Qt/Python；
  用户已明确选择**继续单文件**，不要改成 onedir，除非用户改口。
- `DisplayTools_onedir.spec` 保留，但不要默认使用。
- commit 里**必须带新 exe**，否则检查更新拿到的还是旧版。

---

## 5. 环境注意（本机）

- **`ops_bash` 不可用**：报 `EXECUTOR_UNAVAILABLE ... Niubash ... EPERM`，
  所有命令走 `terminal_*` 持久会话；该会话会随 DSH 重启断开，断了重开即可
  （`terminal_open` → `terminal_send`）。
- **terminal 里不要粘贴多行脚本**：here-string/多行 PowerShell 会被逐行提交
  （出现 `>>` 续行提示就 Ctrl+C 退出），多行逻辑先写成 `.py`/`.mjs` 文件再执行。
- **启动源码**（入口在子目录）：
  ```powershell
  Start-Process '<repo>\.venv\Scripts\pythonw.exe' -ArgumentList 'mainwindow.py' `
    -WorkingDirectory '<repo>\bsp_tools'
  ```
- **单实例坑**：杀 `pythonw` / `python` / `DisplayTools` 三种进程后
  **至少等 5~6 秒**再启动，否则新进程连到未释放的 QLocalServer 管道，
  打印「正在运行」后自己退出。
- 真机验证需要 `platform-tools` 在 PATH（本机实际路径以
  `toolchain.describe("adb")` 为准）；设备 T820 常连。
- 打包解包在 exe 旁（`runtime_tmpdir='.'`），**不能改回默认**：
  系统 Temp 被本机安全策略拦，`LoadLibrary python311.dll` 会失败。
- 布局/截图脚本必须设 `QT_QPA_FONTDIR=C:\Windows\Fonts`，否则 offscreen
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
- **GitHub Release 与 tag 会不同步**：v3.2.46 之前只有 v3.2.40 的 Release，
  旧客户端因此卡了 6 个版本（2026-12-08 已补建 v3.2.46）。
  发版漏建 Release = 旧客户端看不到新版，这条要每次都检查。

### 工具/环境

- **`terminal` 多行粘贴会逐行提交**（出现 `>>` 卡住）：先写文件再跑。
- **会话日志 `session.v4.jsonl.zstd` 是多帧追加**：Node 的 `createZstdDecompress`
  只解第一帧；要按魔数 `28 B5 2F FD` 切帧逐段解（脚本见 `_analysis_artifacts/`）。
- DSH 的 `app.asar` 是**未压缩归档**，可直接按字节找字符串/按 offset 取文件
  （`_analysis_artifacts/asar_extract.py`）。

---

## 7. 给新 agent 的交接检查清单

1. 读本文件 → `bsp_tools/ReadMe.md` → `README.md`「功能总览」→
   `docs/analysis/FEATURES_INVENTORY_ANALYSIS.md`（当前功能权威清单）。
2. `git status` 应为干净；`git log -1` 应是 v3.2.46（或之后的发版提交）。
3. 跑一遍 `run_checks.py`，确认 11 项 / 402 项全过。
4. 用户说改功能时，先看 `docs/analysis/` 有没有同名分析，避免重复实现。
5. 新增常用工具模块时遵守「按需创建」规则，并在 selftest 加“不预建”断言。
6. 用户说「发版」再 bump 版本/commit/tag/push；推 tag 后 **CI 会自动建 Release**
   （`.github/workflows/release.yml`），漏建 Release 会让旧客户端看不到新版。

---

## 附：分析文档索引

### 本次整理新增（2026-12）

| 文档 | 主题 |
| --- | --- |
| `docs/analysis/FEATURES_INVENTORY_ANALYSIS.md` | 当前功能总览（4 页面 / 10 模块 / 已删功能 / 近期新增） |
| `docs/analysis/GITHUB_RELEASE_SYNC_ANALYSIS.md` | Release 落后导致旧客户端看不到新版：根因、补建、验证 |
| `docs/analysis/UI_REFRESH_OPTIONS_ANALYSIS.md` | UI 重构方案对比（Fluent / PySide6 / Web / QML）+ Fluent 实测对照 + 否决结论 |
| `docs/analysis/RUST_REWRITE_FEASIBILITY_ANALYSIS.md` | Rust 重写可行性：成本/收益/替代方案 |
| `docs/analysis/DSH_MODEL_RETRY_PROXY_ANALYSIS.md` | （环境类）DSH 模型请求重试与代理的关系，不属于项目代码 |

### 历史文档（按需）

`ADB_ENVIRONMENT_SELFCHECK_ANALYSIS.md`（环境自检）、
`COMMON_TOOLS_ENHANCEMENTS_2026-12.md`（日志摘要/触摸录制/批量传输/屏体档案等）、
`LAZY_COMMON_TOOLS_SECTIONS_2026-12.md`（模块按需创建性能实测）、
`OPTIMIZATION_REVIEW_2026-12_ANALYSIS.md`（v3.2.36 时点的优化清单，多数已在 3.2.37+ 修掉，
引用前先对照现状）、`PROJECT_GAPS_ANALYSIS.md`、`ROADMAP_ANALYSIS.md`。

### `_analysis_artifacts/` 里的脚本

| 脚本 | 用途 |
| --- | --- |
| `verify_update_release.py` + `legacy_update_check_v3245.py` | 用 v3.2.45 真实代码模拟旧客户端，验证检查更新链路（可复用来验下次发版） |
| `session_retry_scan.mjs` / `session_retry_stats.mjs` / `session_retry_context.mjs` | 解压 DSH 会话日志、统计模型重试（环境排查用） |
| `proxy_keepalive_probe.mjs` | 复现代理 keep-alive 连接复用失败 |
| `asar_extract.py` / `asar_strings.py` | 从 DSH 的 `app.asar` 取源码/搜字符串 |
| `fluent_ui_demo.py` | Fluent 对照稿（需先装 `PyQt-Fluent-Widgets`，当前已卸载） |
| `startup_profile.py` / `verify_*.py` / `compare_table_vs_code.py` / `read_xlsx_*.py` | 历史性能/校验脚本 |
