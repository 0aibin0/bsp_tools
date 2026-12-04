# HANDOFF.md — DisplayTools 项目交接

**最后更新**：2026-12-03
**本次更新原因**：v3.2.45 单文件包裁剪未用 Qt 组件，减小体积并改善启动

---

## 1. 我们在做什么任务

**DisplayTools**：PyQt5 5.15.10 单窗口桌面工具集，面向 BSP / LCM 屏体调试
（亮度、时序、DCS、initcode 转换、日志分析、fastboot 烧录等）。

| 项 | 值 |
| --- | --- |
| 仓库根 | `D:\00_project\99_AIBIN\python\bsp_tools\bsp_tools` |
| 远端 | `git@github.com:0aibin0/bsp_tools.git`，分支 **master**（`main` 已删，CI 只跑 master） |
| 当前版本 | **v3.2.45**（单文件包裁剪，tag 见 `git tag --list`） |
| 应用入口 | `bsp_tools/mainwindow.py`（注意：在 `bsp_tools/` 子目录，**不在仓库根**） |
| 打包 spec | `bsp_tools/DisplayTools.spec` → 产物 `bsp_tools/dist/DisplayTools.exe`（**文件名永不带版本号**） |
| 本机数据 | `DisplayTools.json`（exe/源码同目录；config / commands / path_bookmarks 三段，运行时生成、不入库） |

**目录约定**：

```
README.md               # 门面：功能表、目录树、发版流程
func-list.md            # 功能清单（一行一功能，带编号 1~86 + 每次版本的「处理」列）
bsp_tools/ReadMe.md     # 开发细节主文档：布局约定、面板宽度、发版自查全清单
docs/analysis/          # ★ 每个问题一份分析文档（<对象名>_ANALYSIS.md），已 16 份
docs/superpowers/       # v3.1 界面现代化设计稿（历史）
_analysis_artifacts/    # 分析用的辅助验证脚本（.py，被 docs/analysis 引用；中间日志不入库）
devtools/               # 自查脚本（selftest / check_* / run_checks.py）
bsp_tools/dist/DisplayTools.exe  # 最新 exe，「检查更新」从这里取
```

**核心开发原则**（详见 MEMORY，必须遵守）：

1. **侧边栏「快捷操作」或 Ctrl+K 命令面板已有的命令，页面上不摆重复入口。**
2. 版本更新完成后**主动推 GitHub**；每次发版 = bump `theme.APP_VERSION` →
   `run_checks` → PyInstaller → commit（含 exe）→ tag → push → 更新桌面副本
   `D:\Desktop\shell_tools\DisplayTools.exe` → 等 CI。
3. **分析类工作**：每问题一份 `docs/analysis/*.md`（只 md，不 docx）；
   辅助脚本/中间文件进 `_analysis_artifacts/`，不散落根目录；
   超 30 分钟的任务先汇报再继续。
4. 界面改动后跑 `run_checks.py`（11 项，含布局 5 尺寸检查）才算过。

---

## 2. 已经完成了什么

### 版本线（近 15 次，全部已推送 + CI 绿）

`v3.2.22` REGS.WRITE 输入格式 → `v3.2.23` LK 转换三页合并 →
`v3.2.24` UNISOC→QCOM + 文档归档 → `v3.2.25` QCOM 包头第 2 字节修 `01` →
`v3.2.26` 命令历史可删 → `v3.2.27` ylog 导出后日志变蓝修 →
`v3.2.28` 整体提速（构造 1063→333ms、exe 37→24MB）→
`v3.2.29` 延迟导入修复 → `v3.2.30` fastboot 两行烧录 →
`v3.2.31` 配置类型陷阱三修（**缓存曾因此完全失效，省 389ms**）→
`v3.2.32` 代码区等宽字体 → `v3.2.33` 分区行勾选框 →
`v3.2.34` fastboot devices + 状态栏联动 → `v3.2.35` adb_commands.log
缓冲轮转（**24 倍**）→ `v3.2.36` mipi clk 对齐表格 + 显示调试精简 +
power-key 挪侧边栏 → `v3.2.37` 启动/关窗稳定性 + 150% 缩放适配 +
侧边栏滚动 + 设置里保存并重启 → `v3.2.38` 时序预设 / 无线调试 /
命令面板最近使用 / 配置导入导出 / 日志过滤预设 + 显示调试精简 →
`v3.2.39` 背光卡布局调整 + 亮度表功能删除 → `v3.2.40` 设置里新增
adb / fastboot 环境自检 → `v3.2.41` 日志错误摘要 / 触摸录制回放 /
自定义日志预设 / 文件批量传输 / 屏体档案 → `v3.2.42` 时序卡行顺序调整
（屏体档案、屏幕 DPI 提到前两行）→ `v3.2.43` 无线调试自动 IP / 一键重连、
性能 CSV + 可配置阈值、录屏移到显示调试 → `v3.2.44` 常用工具页模块
按需创建（打开页不再一次建 10 个模块）→ `v3.2.45` 单文件包裁剪未用
Qt 组件（25.1MB → 23.0MB）。

### 测试基线（当前全绿）

- `devtools/selftest.py`：**401 项**（界面/逻辑/回归断言）
- `run_checks.py`：**11 项**（selftest、主题、时序+DCS、initcode 反解、
  布局 5 尺寸、换行标签、面板宽度、说明框、控件尺寸、启动冒烟）= 本地 + CI 同一套
- `devtools/check_initcode.py`：140 项；`check_timing.py`：含表格公式对照断言
- 真机类（`run_checks device`）：设备信息 / 显示读写 / 现场包，需要接设备

### 关键机制（已实现且稳定）

- **页面惰性创建**（`_LazyPageMap`）：启动只建当前页，`pages[key]` 自动解析
- **异步设备探测**（daemon 线程 + 主线程轮询，**不用 QThread**）
- **日志缓冲轮转**：8KB 落盘、512KB 上限、命令结束 flush
- **自更新**：`update_check.py` 下载→校验→换文件→重启；三道完整性校验；
  解包在 exe 旁（`runtime_tmpdir='.'`，因系统 Temp 被安全策略拦）
- **单文件打包**：exe 解包约 58MB / 131 文件，已剔除无用 Qt 二进制

---

## 3. 当前卡在哪

**无阻塞，没有进行中的任务。** v3.2.45 已发版、CI 绿、工作区干净。

等你（新 agent）从用户那里接新需求。

---

## 4. 下一步计划

### 收到新需求后的标准流程

```powershell
# 1) 跑自查（改完代码必须过）
$env:PYTHONUTF8='1'; $env:QT_QPA_FONTDIR='C:\Windows\Fonts'
..\.venv\Scripts\python.exe run_checks.py        # 在仓库根执行

# 2) 发版（用户说「发版」时）
#    theme.py bump APP_VERSION → mainwindow.py 更新日志加条目
#    → README badge/当前版本 → func-list.md 加「本次已执行（vX.Y.Z）」
#    → 打包：
Set-Location bsp_tools
..\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean DisplayTools.spec
#    → 实测启动（title 应为新版本号）→ commit（含 dist/DisplayTools.exe）
#    → git tag vX.Y.Z → git push origin master vX.Y.Z
#    → 覆盖 D:\Desktop\shell_tools\DisplayTools.exe → 等 CI（约 60s）
#    → CI 结果用公开 API 看：api.github.com/repos/0aibin0/bsp_tools/commits/master/check-runs
```

### 有记录但未做的候选（用户没点头前别动）

- **「检查更新」的更新日志弹窗**：需要在 GitHub 建 Release 才有正文；
  现在只有 tag。做不做等用户说。
- **第三行 fastboot 分区**：用户明确说「先保持两个，后面有需求再加」。
- **目录版（onedir）打包**：冷启动 0.9s vs 单文件 2.3s，但用户已否决
  （要保持单 exe 分发），`DisplayTools_onedir.spec` 留着别删。
- **Android debug 命令扩充**（dumpsys cpuinfo/top/df 等）：给过三档清单，
  用户答「暂时先不用」。清单见 `docs/analysis/` 或会话记录。

### 环境注意（本机 DSH，新 agent 大概率同样会遇到）

- **`ops_bash` / `pwsh` 工具可能报 `EXECUTOR_UNAVAILABLE: Niubash ... EPERM rename`**：
  这是 DSH shell 运行时故障，`retry: never`、不可绕过。**改用
  `terminal_open(type="shell")` 起真实 PowerShell pty**，所有命令都能跑
  （本会话后半程全靠它）。终端回显滞后一拍，用「写 UTF-8 文件 +
  文件工具读」拿确定结果；`*>` 重定向会出 GBK 乱码。
- 终端有数量上限，用完 `terminal_close`。
- **启动程序**（注意入口在子目录）：
  ```powershell
  Start-Process '<repo>\.venv\Scripts\pythonw.exe' -ArgumentList 'mainwindow.py' `
    -WorkingDirectory '<repo>\bsp_tools'
  ```
- **单实例坑**：杀进程（`pythonw`/`python`/`DisplayTools` 三种名都要杀）后
  **至少等 5~6 秒**再启动，否则新进程连上未释放的 QLocalServer 管道，
  打印「正在运行」后自己退出。
- 真机验证：`D:\Android\Sdk\platform-tools`（adb/fastboot）在 PATH，
  设备 G0B61W026373000M（UNISOC T820）常连。

---

## 5. 踩过的坑（绝对不要再踩）

### 配置类型陷阱（`app_config`，出过真 bug）

`config.get()` **永远返回 `str`**（内部 `str(value)`），所以：

| 错误写法 | 后果 | 正确写法 |
| --- | --- | --- |
| `bool(config.get('k'))` | `bool('False')` = **True**，开关关不掉 | `config.get_bool('k', fallback)` |
| `isinstance(config.get('k'), list)` | 读回是 `"[894, 705]"`，判断**永远 False**，缓存形同虚设 | 写 `json.dumps`、读 `json.loads` |
| 需要数字 | — | `config.get_int(k, fallback)` |

`layout_min_size` 缓存曾因 `isinstance` 判断失效，每次启动白测 389ms。

### 界面 / Qt

- **样式表 `QWidget{font-family}` 覆盖 `setFont()`**：代码区等宽字体必须走
  样式表 `code="true"` 属性选择器（`ui_widgets.mark_code_view`），
  且**不要改 objectName**（`findChild`/自测断言按名字定位）。
- **QComboBox 占位文字长度影响 sizeHint**：并排两行必须固定宽度 +
  同一句占位，否则差 50+px 错位。
- **不要用 QThread 做后台探测**：父窗口销毁时若线程还在跑 →
  `QThread: Destroyed while thread is still running`（多窗口场景直接崩）。
  用 `threading.Thread(daemon=True)` + 主线程 QTimer 轮询。
- **`statusBar()` 首次调用 ~170ms 是 Qt 固有成本**（第二次 0ms），不是 bug。
- **布局检查必须设 `QT_QPA_FONTDIR=C:\Windows\Fonts`**：CI runner 缺中文字体
  时定宽控件（QSpinBox 58px 等）会批量误报「文字裁切」。
- **测试断言别写死「默认值」**：配置里存着上次测试留下的值（如
  `flash_check_2='True'`），应断言「控件状态与配置读回一致」。

### fastboot / 显示（协议级）

- **QCOM DSI 数组**：包长必须 = `7 + tx_len`（第 6/7 字节大端）；错位 →
  `dsi_panel_get_cmd_pkt_count()` = -22 → 整条命令集不下发。
  包头第 2 字节**每包都是 `01`**（不是「只有末包」）；**dtype 保留原始值**
  （真实配置里 05 可配 2 字节负载、29 可配 5 字节）。
- **mipi clk 口径**：`实际pclk × bpp ÷ 0.9 ÷ lanes`（MHz），
  与 `t820-lcm-porch.xlsx`「MIPI CLK计算表」H11/F11 对齐；表格写死 3×8，
  代码用 bpp（24bpp 同值）。**结果区不列 byte clock**（表格没有，用户明确要去掉）。
- **烧录失败即停**：命令链任一失败立即中止，不带错误状态继续刷。
- **DCS 包构造已移除**：显示调试不再提供字节序列生成，屏体写入走 Shell Tools 自定义命令。

### 打包 / 发布

- exe **永远不带版本号**；「检查更新」从 `bsp_tools/dist/DisplayTools.exe` 取。
- `runtime_tmpdir='.'`（解包在 exe 旁）**不能改回默认**：系统 Temp 被本机
  安全策略拦 `LoadLibrary python311.dll`。
- 发版必须 **commit 里带上新 exe**，否则「检查更新」拿到的还是旧版。

---

## 附：本会话产出的分析文档索引

| 文档 | 主题 |
| --- | --- |
| `docs/analysis/MIPI_CLOCK_ANALYSIS.md` | mipi clk 对齐 xlsx 表格（含公式提取、逐项对照） |
| `docs/analysis/DISPLAY_DEBUG_REFINE_ANALYSIS.md` | 显示调试查询精简 + 读取回填 |
| `docs/analysis/POWER_KEY_SIDEBAR_ANALYSIS.md` | power-key 入口迁移 + 电源图标 |
| `docs/analysis/PERFORMANCE_REVIEW_2026-11_ANALYSIS.md` | 性能复盘（日志写盘 24 倍） |
| `docs/analysis/CONFIG_TYPE_TRAPS_ANALYSIS.md` | app_config 类型陷阱三修 |
| 其余 11 份 | 见 `docs/analysis/` 目录（QCOM 格式、REGS.WRITE、EXE 启动、CI、P0/P1 修复等） |
