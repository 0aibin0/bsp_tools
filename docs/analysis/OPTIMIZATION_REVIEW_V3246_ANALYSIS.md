# DisplayTools 优化与新功能建议（v3.2.46 现状复核）

日期：2026-12-08
对象：v3.2.46（HEAD `5f35dc3`，工作区干净，`run_checks` 11/11 通过）
方法：源码走查 + 与 `OPTIMIZATION_REVIEW_2026-12_ANALYSIS.md`（v3.2.36 时点）逐条对照，
只记录**当前仍然存在**的问题。

## 0. 先说结论

旧报告里的 P0/P1 基本都已修掉（见第 1 节），现在剩下的都是中小项；
真正值得做的不是"重构"，而是两三件能直接少踩坑的小功能。建议顺序：

1. **日志错误摘要 → 一键复制 JIRA 注释**（半天，立刻每天用得上）
2. **导出诊断包**（半天，远程排查用）
3. **display_id 亮度表校验器**（1~2 天，价值最高，但需要确认是否重启这个功能）

---

## 1. 旧清单复核（v3.2.36 → v3.2.46）

| 旧项 | 状态 | 证据 |
| --- | --- | --- |
| P0 关窗遍历 `pages.items()` 把惰性页全建出来 | **已修** | `mainwindow.py:425` 改为读 `objectName`，O(1)，注释写明原因 |
| P1 `adb_commands.log` 每次 flush 重写 512KB | **已修** | `shell_tools.py:388-410`：8KB 缓冲 + 超 512KB 截到 384KB |
| P1 硬最小尺寸 1300×700 在 150% 缩放下超出屏幕 | **已修** | `mainwindow.py:34-35` 改为 960×560，内容最小尺寸走缓存 |
| P1 `QueryWorker.stop()` 只置标志、关窗等 4s | **已修** | `tools_device.py:62-88`：Popen + `kill_process_tree`，`stop()` 直接杀树 |
| P2 启动连跑两次 `adb devices` | **已修** | `mainwindow.py:274` 注释；只在 `:548` 调一次 |
| P2 单实例先建窗口后 acquire | **已修** | HANDOFF 记录：先 acquire 再建窗口 |
| P2 侧边栏无滚动 | **已修** | `sidebar.py:59-72` 套了 QScrollArea |
| P2 主题切换要重启 | 部分：有「保存并重启」入口，仍不能热切 | `settings_dialog.py` |
| P2 更新日志硬编码在 `mainwindow.py` | **仍存在** | 见 2.1 |
| P3 `CommandRunner.run_sequence()` 是死代码 | **仍存在** | 全仓只有定义，无调用方 |
| P3 `_LazyPageMap.items()` 隐式建页 | 仍存在（已有 `raw_items` 约定，未改名） | `mainwindow.py` |

结论：v3.2.37 那一轮把性能和稳定性的大头都处理掉了，现在没有 P0 级问题。

---

## 2. 还可以优化的（当前真实存在）

### 2.1 【P1 可维护性】更新日志硬编码，`mainwindow.py` 已到 2,068 行

- 现象：发版要手改 `mainwindow.py` 里几百行中文字符串（从约 995 行开始），
  容易漏改、和 README / GitHub Release 正文三处不同步。
- 建议：抽成 `bsp_tools/update_log.py`（纯数据列表）或读仓库根 `CHANGELOG.md`。
- 收益：发版只改一处；Release 正文可以直接复用。
- 成本：中（机械搬移 + 保持渲染不变，自测里有对更新日志的断言要同步）。

### 2.2 【P2 测试缺口】`update_check.py` 没有自测

- 现象：v3.2.46 的「检查更新被旧 Release 压住」正是这个文件出的问题，
  而 402 项自测里没有一条覆盖它。
- 建议：加 6~8 条离线断言（不联网）：`parse_version` / `is_newer` /
  "Release 落后时取 tags" 的决策、`pick_asset` 挑选顺序、
  `swap_command` 生成的 PowerShell 是否含关键路径、`verify_update_file` 的 MZ/大小校验。
- 成本：小（半天）；收益：下次发版不用靠人肉回归。

### 2.3 【P2 配置健壮性】`DisplayTools.json` 没有 schema 校验

- 现象：手动改坏一个键（类型错、范围错）时静默回落到默认值，用户以为生效了。
- 建议：「设置 → 配置体检」，逐段检查类型/枚举/范围，列出问题项并可一键修复。
- 成本：小~中（半小时接口 + 一张规则表）。

### 2.4 【P3 代码】`CommandRunner.run_sequence()` 是死代码

- 现象：名字叫顺序执行，实际同时起所有 worker，且无调用方。
- 建议：删除（或实现真正的链式执行）。
- 成本：极小。

### 2.5 【P3 性能】单文件 exe 启动 1.3~2.0s

- 已知且已接受（解包 Qt/Python）。不重复提 onedir / Rust；真要动只在打包层，
  不是代码问题。

---

## 3. 新功能建议（按"价值 ÷ 成本"排序）

### 3.1 【推荐先做】日志错误摘要 → 一键复制 JIRA / Wiki 注释

- 现状：「日志分析」已有按 tag + 归一化消息的**错误聚类摘要**，但只能导出文本。
- 提议：摘要面板加「复制为 JIRA 注释」，直接生成用户惯用格式：

  ```text
  hi all:
  Conclusion
  *<结论一行>*
  <一两句正文，行内代码用 {{...}}>
  {noformat}
  <Top N 错误聚类，每行 count × message>
  {noformat}
  ```

- 价值：现在每次贴 JIRA 都要手工整理，这个能省掉重复劳动，且格式统一。
- 成本：0.5 天（摘要数据已有，只加渲染 + 复制）。

### 3.2 【推荐先做】导出诊断包

- 现状：崩溃有 `crash.log`，环境有「环境自检」，但没有一键打包。
- 提议：About/设置里加「导出诊断包」：版本号 + 平台 + `crash.log`（若有）+
  `DisplayTools.json` 的 config 段（脱敏，去掉路径/书签）+ adb/fastboot 环境摘要
  + 最近一次错误摘要 → 一个 zip。
- 价值：同事/远程排查时不用来回问版本和环境。
- 成本：0.5 天。

### 3.3 【价值最高，但要确认】display_id 亮度表校验器

- 背景：`/vendor/etc/displayconfig/display_id_*.xml` 的 `screenBrightnessMap`
  规则很硬——`<value>` 与 `<nits>` 必须非递减，否则整表被丢 → NPE →
  system_server 崩溃重启；HBM 区间必须写在顶层表，`transitionPoint` 取
  HBM off 时的亮度上限；`value` 是 0..1 = 10bit DBV/1023。
- 提议：做一个**只校验、不生成**的小工具（新增常用工具模块，按需创建）：
  粘贴 XML 或选文件 → 输出：单调性检查、HBM/transitionPoint 一致性、
  value 与节点值（0..1023）换算核对、重复/缺段检查；结果可一键复制。
- 注意：v3.2.39 按用户要求删掉过「亮度表」生成功能，**这次只做校验**，
  是否重启需要用户确认。
- 成本：1~2 天（纯解析 + 规则，不碰设备）。

### 3.4 QCOM / DSI 数组体检

- 现状：Initcode Builder 能生成 QCOM 数组并逐包校验，但"接手别人给的数组"时
  没有便捷入口。
- 提议：显示调试页加「DSI 数组体检」：粘贴数组 → 逐包检查
  `包长 == 7 + tx_len`、第 6/7 字节大端、包头第 2 字节、dtype 合法性，
  直接指出第几个包错、错在哪。
- 价值：`rc=-22` 那类问题（整条命令集不下发）能一眼定位。
- 成本：0.5~1 天。

### 3.5 时序预设对比

- 现状：时序预设可保存/载入，但不能两套参数并排比。
- 提议：选两套预设 → 并排表格（pclk、每 lane 速率、帧率、消隐占比），
  超 D-PHY 上限的格子标红。
- 成本：0.5 天。

### 3.6 发版自动化（CI 建 Release）

- 现状：每次发版要在网页手动建 Release（上一次就漏了，导致旧客户端卡 6 个版本）。
- 提议：`.github/workflows` 加 `tags: ['v*']` 触发，用 `softprops/action-gh-release`
  自动建 Release 并挂 `bsp_tools/dist/DisplayTools.exe`。
- 成本：0.5 天 + 一次 CI 改动推送；收益：彻底消除漏建。

---

## 4. 建议的下一步

按"半天能见效、零风险"优先：

1. **先做 3.1 + 3.2**（日志→JIRA 复制、诊断包导出），都不改页面结构，动的是
   日志分析模块和设置对话框，跑 `run_checks` 即可验证。
2. 再做 2.2（`update_check` 自测），把最容易出事的文件焊住。
3. `display_id` 校验器（3.3）需要用户拍板：要不要重启这个功能、做校验还是生成。

## 5. 本次没查的

- 没做真机验证（无设备连接）；
- 没跑 `run_checks.py device` 那 4 项；
- 没审 `tools_perf.py` / `tools_touch.py` 的内部实现（只看接口面）；
- 没评估加功能后的包体积影响（单文件 23MB，纯 Python 增量很小）。
