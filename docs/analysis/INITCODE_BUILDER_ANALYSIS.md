# Initcode Builder · 界面与功能优化分析

日期：2026-12-10（v3.2.52 基线）
对象：`bsp_tools/initcode_builder.py`（1120 行）+ `bsp_tools/ui_initcode_builder.py`（201 行，由 .ui 生成）
能力：6 种输入格式正向生成（WriteAddr / Write(Command) / Rxx / GEN_WR / mipi.write / REGS.WRITE）+ 反向解析（initcode → DCS 命令）+ QCOM 数组逐包校验
测试：`devtools/check_initcode.py` **140 项**（解析逻辑覆盖很足；界面层几乎没有断言）
方法：读代码 + 实测脚本 `_analysis_artifacts/initcode_analysis/probe_initcode.py` + 截图 `devtools/shots_initcode/initcode_page.png`

---

## 0. 结论：三条最值得先做

1. **未识别的行被静默丢弃，界面不说丢了什么**——实测粘 3 行（2 条 mipi.write + 1 行日志时间戳），
   输出 2 条、提示写"已生成 2 条 initcode"，完全不提那 1 行被吃了。从日志里整段粘贴时，用户
   没法确认数据是否完整。
2. **提示栏一个控件干两件事，还会被截断**——`format_hint` 既显示"当前格式: xxx"，又在生成后被
   改成"mipi.write · 已生成 N 条 · 另有 N 行有问题：第一条…"，是单行 QLabel、没有 tooltip，
   REGS 的多个问题只看得见第一条。
3. **hex 输入框不是等宽字体**——6 个文本框全用默认比例字体（全文件搜不到 `setFont` / `mono_font`），
   长 PPS 的字节列对不齐，肉眼核对 7+N 的包长很费劲。

## 1. 实测到的具体现象

### 1.1 静默丢弃（P0）

输入：

```
mipi.write 0x39 0xD7 0x10 0x0C
2026-12-10 10:00:00.123  irrelevant log line
mipi.write 0x29 0x75 0x03 0x04
```

实测输出 2 行、提示 `当前格式: mipi.write · 已生成 2 条 initcode`——第 2 行被丢弃且**没有任何提示**。
源码里这是明确设计（`parse_mipi_write` 注释：其余内容"一律直接丢弃，不解析也不报错"），
但对"整段日志粘进来"的真实用法来说，缺一句"丢弃 N 行"就少了可信度。

### 1.2 提示栏职责重疊（P0）

| 时机 | `format_hint` 实际内容 |
| --- | --- |
| 选中 mipi.write | `当前格式: mipi.write` |
| 点 Build 之后 | `当前格式: mipi.write · 已生成 2 条 initcode`（格式说明被状态覆盖） |
| 再切到 Rxx | `当前格式: Rxx`（状态被清空，问题列表丢了） |

REGS.WRITE 有多个问题时只显示 `…另有 N 处问题：<第一条>`，其余看不到也复制不走。

### 1.3 字体与排版（P0/P2）

- 6 个输入/输出框都是比例字体（截图里 `0x39,0x00,…` 的列不正）；
- 右侧「命令格式」卡：6 个 radio 竖排，间距实测 51 / 42 / 57 / 59 / 42 px 不均，
  GEN_WR 与 Rxx 之间有一条分隔线把列表切断；卡片高 76–425，左侧文本框 62–350，
  下方还空 ~200px；
- `GEN_WR` 指令名输入框在**未选 GEN_WR** 时仍然可编辑（截图可见空框），容易误填；
- 顶部「Build / Clear / Copy」在文本框下方 60px 处，与「当前格式」行同排，视觉上
  "提示 → 按钮"的顺序不如"输入 → 按钮"自然。

### 1.4 反向解析区

- 三个框等高（各 366×192），但「输入 initcode」「解析清单」「转换输出」之间没有流向提示；
- 状态行 `共 1 条：DCS long write（DCS 长包写） 1 条` —— 数字重复、且缺包数 / 字节数 / 丢弃行数；
- 「输出格式」下拉夹在按钮行中间（属于输出框，应该贴到「转换输出」标题旁）；
- 没有「清空」按钮（顶部 Clear 只清上面两块）。

### 1.5 缺的功能

| 缺什么 | 影响 |
| --- | --- |
| 载入文件 / 保存输出 | 现场脚本是 `.txt` / `.c`，只能靠粘贴和复制 |
| 填入示例 | 6 种格式语法靠 placeholder，一输入就消失 |
| 快捷键 | Ctrl+Enter 执行、Ctrl+Shift+C 复制输出都没有 |
| 尾逗号开关 | 输出统一带尾 `,`，直接贴 C 数组要手动删 |

## 2. 问题清单（按优先级）

### P0（可信度 / 正确阅读）

**P0-1 丢弃行要可见**
- 解析后统计「命中 N 条 · 丢弃 M 行」，前 3 行丢弃原文进 tooltip，完整列表写进「解析清单」末尾；
- 正向 6 种格式统一（`_prefix_lines` 已经知道命中与否，加一个计数即可）。
- 成本：~1.5h。

**P0-2 提示栏拆分**
- 固定标签「当前格式：xxx」+ 状态区（可换行 / 可 tooltip / 可复制）；
- `initcodebuilder_5/6` 不再写 `format_hint`，改写状态区；问题列表全文写进清单框。
- 成本：~1h。

**P0-3 六个文本框改等宽字体**：`theme.mono_font(9)`（和日志页一致）。成本：15min。

### P1（体验）

- **P1-1 GEN_WR 输入框联动**：只在选中 GEN_WR 时启用，其余置灰；成本 15min。
- **P1-2 「载入…」「保存…」**：读 `.txt/.c/.h` 到输入框、把输出存文件；成本 ~1h。
- **P1-3 「填入示例」**：按当前格式填一段可跑的样例（与 placeholder 同源）；成本 ~40min。
- **P1-4 反向区「清空」+ 输出格式下拉挪到「转换输出」标题旁**；成本 30min。
- **P1-5 状态信息补全**：包数、总字节、丢弃行数、包类型分布（`summary` 已有基础，扩一行即可）；成本 ~40min。
- **P1-6 快捷键**：Ctrl+Enter 执行当前格式的 Build / 反向解析；Ctrl+Shift+C 复制输出；成本 30min。
- **P1-7 复制按钮语义**：顶部 `Copy` → 「复制 initcode」；底部保持「复制清单」「复制输出」；成本 10min。

### P2（收尾）

- **P2-1 尾逗号开关**：`0x39,…,0x5e` ↔ `0x39,…,0x5e,`（默认保留现状）；成本 30min。
- **P2-2 右侧格式卡排版**：radio 间距统一、去掉 GEN_WR/Rxx 之间的分隔线、卡片底部与左侧文本框对齐；成本 40min。
- **P2-3 输入框下方加「→ 生成 →」流向提示**（或在输出框标题写"结果·只读"）；成本 15min。

## 3. 不建议做

- **改 `.ui` 重排**：布局是 Qt Designer 生成的，动它要重新生成 py 并复核 140 项测试；
  现在反向区就是代码里补的，沿用即可；
- **把 6 种格式改成下拉**：radio 横排一眼能看到"支持哪几种"，改下拉多一次点击；
- **自动识别输入格式**：`Rxx 1a 2b` 和裸 hex 会撞车，歧义比省一次点击更贵。

## 4. 实施顺序与估时

| 批次 | 内容 | 估时 |
| --- | --- | --- |
| 第一批（P0） | 丢弃行可见、提示栏拆分、等宽字体 | **~2.5h** |
| 第二批（P1） | 联动/文件读写/示例/快捷键/状态补全/复制语义 | ~3.5h |
| 第三批（P2） | 尾逗号开关、格式卡排版、流向提示 | ~1.5h |

## 5. 复现

```powershell
.venv\Scripts\python.exe _analysis_artifacts\initcode_analysis\probe_initcode.py
```

输出：页面最小尺寸、radio/按钮清单、各文本框尺寸、placeholder 原文、
以及三个实测（混合输入被丢弃的行、格式提示被覆盖、反向解析状态），
并生成 `devtools/shots_initcode/initcode_page.png`（1360×840）。

---

## 6. 实现记录（2026-12-10，P0-1 / P0-2 已落地；P0-3 按「UI 不动」暂缓）

### 6.1 改了什么

| 项 | 实现 |
| --- | --- |
| P0-1 丢弃行可见 | 新增三个纯函数：`line_stats(text, prefix_re)`（按行过滤的 5 种格式）、`regs_line_stats(text)`（REGS.WRITE 可跨行，按「该行是否属于某条语句」算）、`dropped_summary(dropped)`（一行摘要 + tooltip 全文）。6 个 *Builder 生成完后统一调用状态接口 |
| P0-2 提示栏拆分 | `format_hint` 只负责「当前格式: xxx」（由 `select_command` 设置，生成时不再改写）；新增 `build_status` 标签插在它下面一行，显示 `已生成 N 条 · 丢弃 M 行` + 丢弃示例首行，颜色按 ok/warn/bad 取 theme token，`TextSelectableByMouse` 可选中复制；完整丢弃清单（前 50 行，带行号原文）与解析问题全文放 tooltip；切格式 / Clear 时清空 |
| P0-3 等宽字体 | **未做**（用户要求 UI 不动）；这条仍是独立的 15 分钟改动，随时可补 |

细节：

- **注释和空行不算丢弃**：`line_stats` 复用 `_strip_comments`，`#` / `//` / `/* */` 行与空行不计入 `total`，也不进 dropped；
- **全失败与不匹配分开报**：`matched > 0` 但 0 条 → 「未生成 initcode：N 行匹配到前缀，但都有问题」；
  `matched == 0` → 「N 行都不符合当前格式」；
- mipi.write / REGS.WRITE 原有的 `result.error`（块类型不匹配、没有 DCS 命令、缺 `)` 等）不再塞进
  `format_hint`，而是计入状态行的「有 N 处问题」并把全文放进 tooltip。

### 6.2 实测（改后）

输入：

```
mipi.write 0x39 0xD7 0x10 0x0C
2026-12-10 10:00:00.123  irrelevant log line
mipi.write 0x29 0x75 0x03 0x04
```

界面现在显示：

```
当前格式: mipi.write
已生成 2 条 · 丢弃 1 行
丢弃示例：第 2 行 2026-12-10 10:00:00.123  irrelevant log
```

切换到 Rxx / 点 Clear 会清空第二三行；把注释和空行加进去不会再算成丢弃。

### 6.3 验证

- `devtools/check_initcode.py`：**140 → 145 项**，新增 5 条断言（混合输入报「丢弃 1 行」、
  tooltip 含行号与原文、注释空行不算丢弃、生成后 `format_hint` 不被覆盖、全失败时状态行给原因）；
  三条旧断言（格式提示报条数）改为读 `build_status`；
- `run_checks.py` **11/11**；页面最小尺寸 666×612 → **666×637**（多一行状态），仍在窗口内；
- 截图 `devtools/shots_initcode/initcode_page.png` 已更新。

### 6.4 踩坑

1. 状态行文案一开始把「不匹配」和「匹配了但解析失败」写成同一句，实际场景差别很大（前者是格式选错，
   后者是数据有问题），拆成两句后 hint 才有用；
2. 测试断言 `"丢弃" not in text` 被「没有丢弃行」误伤，改成同时断言 `丢弃 0 行` 不存在 且
   `没有丢弃行` 存在；
3. `build_status` 必须用 `verticalLayout.insertWidget(index_of(format_hint) + 1, ...)` 插进去，
   不能改成新的 QVBoxLayout —— 那样会动到 .ui 的布局（用户要求 UI 不动）。
4. `.ui` 里两个文本框写死了 `setMinimumHeight(260)`：加了状态行之后，1280×800 下竖向空间不够，
   布局把 `format_hint` 压到文本框上（实测重叠 4848px²，`check_layout` 直接报）——
   代码里把这两个文本框的最小高度放宽到 160 即可（大窗口仍自动长回 275，视觉不变）。


