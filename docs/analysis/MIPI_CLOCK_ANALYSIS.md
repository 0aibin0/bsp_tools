# 时序/带宽计算新增 MIPI 时钟（改动分析）

日期：2026-12-02 · 基线 `v3.2.35`

---

## 一、需求

> 显示调试中的「时序/带宽计算」需要将 mipiclk 也算出来。

---

## 二、口径确认（关键）

屏体 spec 里「MIPI CLK」的说法很不统一，实际有两种量，**相差 8 倍**：

| 口径 | 含义 | 单位 | 常见于 |
| --- | --- | --- | --- |
| **位时钟**（bit clock） | 每 lane 每秒传多少 bit | Gbps/lane | 屏体 spec 的 MIPI CLK / bit rate |
| **byte clock** | 位时钟 ÷ 8 | MHz | DTS / 驱动里的 `byte_clock` |

拿一个当另一个用会得到 8 倍错的结论。

**演进（2026-12-02 用户复核后）**：最初按「两个都显示」实现，用户对着
`t820-lcm-porch.xlsx` 复核后确认——**表格里只有 mipi clk 这一项，byte clock
是多余的、徒增困惑**，要求去掉。现在结果区只保留 `mipi clk`（单位 MHz），
与表格 E11/F11 对齐。

---

## 三、计算

两个值都从已有的「每 lane 需求速率」派生：

```
MIPI 位时钟   = 实际 pclk × bpp ÷ 0.9 ÷ lanes      （Gbps/lane）
MIPI byte clock = MIPI 位时钟 ÷ 8                   （MHz）
```

其中 0.9 是 DSI 带宽效率（`DSI_EFFICIENCY`），与既有「每 lane 需求」完全同一个公式
——所以 **MIPI 位时钟数值上恒等于「每 lane 需求」**，这不是重复，而是让用户在
spec 术语下也能对上号。

### 实测值（1080×2400@60、4 lane、24bpp、时钟源 384MHz）

| 项 | 值 |
| --- | --- |
| 需求 pclk | 171.57 MHz |
| 实际 pclk | 192.00 MHz（分频 2） |
| 每 lane 需求 | 1.280 Gbps |
| **MIPI 位时钟** | **1.280 Gbps/lane** |
| **MIPI byte clock** | **160.00 MHz** |

人工核算：`192 × 24 ÷ 0.9 ÷ 4 = 1.28 Gbps`；`1.28G ÷ 8 = 160 MHz` ✓

---

## 四、实现

### 4.1 `timing.py` 新增属性

```python
@property
def mipi_bit_clock_bps(self):
    """MIPI 位时钟：每 lane 的 PHY 速率（已含 0.9 效率折算）。"""
    return self.per_lane_required_bps

@property
def mipi_byte_clock_hz(self):
    """MIPI byte clock：位时钟 ÷ 8（8 bit = 1 byte）。"""
    return self.mipi_bit_clock_bps / 8.0

def mipi_clk_tone(self):
    """MIPI 位时钟的健康档，与 per_lane_tone 同标准。"""
    return self.per_lane_tone()
```

单独命名而不是让调用方自己除 8，是为了让「MIPI CLK 是哪个」这件事在代码里可读。

### 4.2 `rows()` 从 8 项 → 10 项

新增两行（说明文字里都写明「相差 8 倍，别混用」）：

```
("MIPI 位时钟",     "%.3f Gbps/lane", "屏体 spec 里的 MIPI CLK / bit rate 一般指它")
("MIPI byte clock", "%.2f MHz",       "位时钟 ÷ 8，DTS 里常写 byte_clock；与上一行差 8 倍")
```

### 4.3 界面布局适配（`tools_display.py`）

原来结果网格**写死 4 列**（`index // 4`、`range(4)`）。10 项会排成 3 行且末行残缺。

改成常量驱动：

```python
TIMING_COLUMNS = 5      # 模块级；10 项 ÷ 5 = 正好 2 行
columns = TIMING_COLUMNS
result_grid.addWidget(name_label, index // columns * 2, index % columns)
```

以后调整 `rows()` 条目数只需改这一个常量。

### 4.4 超限标色

`MIPI 位时钟` 与 `每 lane 需求` 用同一套 D-PHY 上限判定（`mipi_clk_tone()`），
超限时同样标红/标黄——这是「链路跑不跑得动」的结论，两个口径应该同时变色。

---

## 五、开发过程中的两个问题

### 5.1 `self.TIMING_COLUMNS` 写错作用域

常量定义成模块级，代码里却写成 `self.TIMING_COLUMNS`：

```
AttributeError: 'DisplayDebugSection' object has no attribute 'TIMING_COLUMNS'
```

selftest 第一次跑就崩在这里。已改为直接引用模块级常量。

### 5.2 旧断言过期（`rows() 还有 8 项`）

`devtools/check_timing.py` 里有一条 `len(t.rows()) == 8` 的断言，
`rows()` 改成 10 项后必然失败：

```
FAIL  rows() 还有 8 项   10
```

已更新为 10 项，并新增 7 条 MIPI 相关断言（见下）。

---

## 六、验证

### 6.1 新增断言（`check_timing.py`）

```text
rows() 有 10 行（含 MIPI 两种口径）          PASS
MIPI 位时钟 = 每 lane 需求                   PASS  1.2800 Gbps/lane
MIPI byte clock × 8 = 位时钟                 PASS  160.00 MHz
MIPI 位时钟 = 实际pclk×bpp÷0.9÷lanes         PASS  1.2800 Gbps/lane
结果里有「MIPI 位时钟」                       PASS
结果里有「MIPI byte clock」                   PASS
MIPI 位时钟标色与每 lane 同档                 PASS  warn / warn
```

### 6.2 多组参数抽查（脚本已归档到 `_analysis_artifacts/verify_mipi_clock.py`）

| 场景 | 位时钟 | byte clock |
| --- | --- | --- |
| 1080×2400@60 4lane 24bpp | 1.280 Gbps/lane | 160.00 MHz |
| 720×1600@90 2lane 24bpp | 1.707 Gbps/lane | 213.33 MHz |
| 1080×2400@120 4lane DSC8bpp | 0.853 Gbps/lane | 106.67 MHz |

三组都验证了 `byte clock × 8 == 位时钟` 恒成立。

### 6.3 完整自查

- `selftest`：**355 项全部通过**（EXIT=0）
- 离线自查 11 项：见提交时的实测

---

## 七、已知边界

- **两种口径并存**是刻意的：不同平台 spec 用不同写法，只给一个反而要人换算。
  界面上两项紧挨着，说明文字里都点了「差 8 倍」。
- **MIPI 位时钟恒等于「每 lane 需求」**：这不是 bug。前者是 spec 术语视角，
  后者是「链路能不能跑」的判定视角，数值相同但意义不同，都保留。
- **没有反向换算**：不给「已知 byte clock 反推能跑多少 fps」这类功能，
  目前需求没到。

---

## 八、本次会话环境问题（记录）

本次改动期间 DSH 的 `ops_bash` 执行器持续不可用：

```
EXECUTOR_UNAVAILABLE: Niubash version publication rename failed
EPERM: operation not permitted, rename ...\niubash-prepared\e3765...
```

`terminal_open`（真实 PowerShell pty）可用，因此验证与打包通过终端完成。
若后续 `ops_bash` 恢复正常，可直接用 `run_checks.bat` 复跑。

---

## 九、表格公式对照与复核修正（2026-12-02）

用户反馈「mipiclk 的计算结果不对，按照之前的计算表格提取出来的公式」，
于是用 openpyxl 把 `t820-lcm-porch.xlsx` 的唯一工作表
**「MIPI CLK计算表」**完整读了出来（脚本归档在
`_analysis_artifacts/read_xlsx_formulas.py`、`read_xlsx_full.py`）。

### 9.1 表格原样（公式 + 缓存值）

| 单元格 | 标签/说明 | 公式 | 值 |
| --- | --- | --- | --- |
| F4 | `Dpi_need_clk` | `=(B1+B2+B3+B9)*(B5+B6+B7+B10)*B12` | 156,156,000 |
| G5 | — | `=INT(B15/F4)` | 2 |
| F5 | `dividor` | `=IF(H2>H3,G5,G5+1)` | 2 |
| H6 | — | `=B15/F5/(B1+B2+B3+B9)/(B5+B6+B7+B10)` | 73.77 |
| F6 | `Fps` | `=INT(H6)` | 73 |
| **H11** | — | **`=(B15/F5)*3*8/0.9/B13`** | **1,280,000,000** |
| **F11** | **`mipi clk (M)`** | **`=INT(H11/1000000)`** | **1280** |
| G11 | 判定式 | `(DPI_CLK_SRC/DEVIDOR)×3×8bit < phy_feq×lane_num×0.9` | — |

输入区：`.hfp=40 .hbp=40 .hsync=20 .vfp=62 .vbp=12 .vsync=8`
`.width=1200 .height=1920 .fps=60 .lan_number=4`，`SPRDFB_DPI_CLOCK_SRC=384000000`。

### 9.2 逐项对照（表格算例 vs 代码）

| 项 | 表格 | 代码 | 一致 |
| --- | --- | --- | --- |
| Dpi_need_clk | 156,156,000 | 156,156,000 | ✅ |
| dividor | 2 | 2 | ✅ |
| 实际 pclk | 192,000,000 | 192,000,000 | ✅ |
| 实际帧率 INT | 73 | 73 | ✅ |
| **mipi clk (H11)** | **1,280,000,000** | **1,280,000,000** | ✅ 差 0.0 |
| **mipi clk (F11)** | **1280 M** | **1280.00 MHz** | ✅ |

**结论：公式本身是对的**，与表格逐项吻合。脚本
`_analysis_artifacts/compare_table_vs_code.py` 输出「两者差 = 0.0」。

### 9.3 唯一的口径差异：`3×8` vs `bpp`

表格写死 `3×8 = 24bit`（RGB888），代码用 `bpp` 变量：

| bpp | 代码 mipi clk | 表格（固定 24） |
| --- | --- | --- |
| 24 | **1280.0 MHz** | 1280 M |
| 18 | 960.0 MHz | 1280 M |
| 16 | 853.3 MHz | 1280 M |
| 8 (DSC) | 426.7 MHz | 1280 M |

24bpp（表格唯一场景）两者完全一致。代码保留 `bpp` 变量是刻意的：
DSC / RGB565 时实际带宽需求确实更低，用固定 24 会高估。
**用户未要求改成固定 3×8**，故保留 bpp。

### 9.4 用户确认后的改动

用户选择「去掉 byte clock，只留表格那一项」：

1. `timing.py`
   - 删 `mipi_byte_clock_hz` 属性
   - `mipi_bit_clock_bps` → 改名 `mipi_clk_hz`，新增 `mipi_clk_mhz`
   - `rows()`：删「MIPI byte clock」行；「MIPI 位时钟」→ **`mipi clk`**，
     单位 Gbps/lane → **MHz**（对齐表格 F11 的 M）
   - `rows()` 从 10 项 → **9 项**
2. `tools_display.py`
   - 标色条件 `"MIPI 位时钟"` → `"mipi clk"`
   - `TIMING_COLUMNS` 注释更新（9 项 ÷ 5 列 = 2 行，第 2 行 4 项）
3. `devtools/check_timing.py`
   - `rows() 有 10 行` → `9 行`
   - 删「byte clock × 8 = 位时钟」断言
   - 新增「结果里已去掉 byte clock」断言
   - 表格算例断言改绑 `mipi_clk_mhz`（F11 = 1280）
