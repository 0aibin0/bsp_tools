# 显示调试精简与读取回填（改动分析）

日期：2026-12-02 · 基线 `v3.2.35`（未发版，工作区改动）

---

## 一、需求

> 精简一下显示调试的内容：
> 1. 删除背光节点和 DSI 节点
> 2. 增加一个显示当前可支持刷新率的按钮，命令是
>    `dumpsys SurfaceFlinger | grep -A8 "displayModes"`
> 3. 分辨率/密度/刷新率框中点击读取，结果要显示到对应的框中

---

## 二、改动

### 2.1 删除两个节点查询项

`tools_display.py` 的 `PANEL_QUERIES` 列表（显示子系统查询按钮组）：

```python
PANEL_QUERIES = [
    ("显示信息", "dumpsys display"),
    ("SurfaceFlinger", "dumpsys SurfaceFlinger | head -60"),
    ("分辨率/密度", "wm size; wm density"),
    ("显示相关属性", "getprop | grep -i -E 'display|lcm|panel|dsi'"),
    ("背光节点", "ls /sys/class/backlight/"),   # ← 删
    ("DSI 节点", "ls /sys/class/display/"),     # ← 删
]
```

理由（写进代码注释）：亮度卡的「读取」已经直接给 `brightness` /
`max_brightness`，节点路径也写在提示里，再摆一条 `ls` 属于重复入口
——符合项目既有原则「侧边栏/面板已有的命令，页面上不重复摆」。

### 2.2 新增「可支持刷新率」按钮

放在「分辨率 / 密度 / 刷新率」卡片的**复位行**（row4）：

```
[复位]  [可支持刷新率]  ←————— stretch
```

选这行的原因：该行原本只有一颗按钮 + stretch，加进去不会改变卡片宽度。
而 docstring 里记着这张卡的宽度是按「每行两按钮」定的（340px 会让下拉框
被压到 72px 显示成「2400×10…」），所以**不能往上面三行加第三颗按钮**。

```python
modes_btn.setToolTip(
    'dumpsys SurfaceFlinger | grep -A8 "displayModes"\n'
    "列出设备声明的显示模式（各档 fps / 分辨率），结果在下方输出面板")
modes_btn.clicked.connect(self.read_display_modes)
```

结果打到共享输出面板（与其它查询按钮一致，不填框——它输出的是模式列表，
不是单个值）。

### 2.3 读取结果回填到对应框（核心修复）

**根因**：三个「读取」按钮只调了 `runner.run(cmd, label)`，**没有传
`on_result` 回调**，结果只进日志面板，不进下拉框。

讽刺的是 `_on_wm_size`（能解析 `wm size` 并填框）**早就存在**，只是
`refresh_from_device`（进页面自动读）那条路接了回调，而点击「读取」这条
路没接——同一个功能两条路径行为不一致。

| 方法 | 之前 | 现在 |
| --- | --- | --- |
| `read_resolution` | `run("wm size", …)` | `+ on_result=self._on_wm_size` |
| `read_density` | `run("wm density", …)` | `+ on_result=self._on_density`（**新增解析**） |
| `read_refresh_rate` | `run("dumpsys display \| grep …")` | `+ on_result=self._on_refresh_rate`（**新增解析**） |

新增的两个解析函数沿用 `_on_wm_size` 的既有模式（**Override 优先，
其次 Physical**）：

```python
def _on_density(self, _code, output):
    # "Physical density: 320" / "Override density: 240" → 填 density_combo

def _on_refresh_rate(self, _code, output):
    # "fps=90.0" → 填 fps_combo；90.0 规整成 90（预设值是整数字符串）
    #              59.94 这类非整数保留原样
```

刷新率规整的必要性：预设值 `REFRESH_RATES = ["60", "90", "120", "144"]`
都是整数字符串，若把 `90.0` 直接塞进去，下拉框会显示成 `90.0` 且与预设
不匹配。

---

## 三、验证

独立验证脚本 `_analysis_artifacts/verify_display_ui.py`（**24 项断言，全过**）：

```text
=== 1. PANEL_QUERIES 已删两条节点 ===
  PASS  「背光节点」已删
  PASS  「DSI 节点」已删
  PASS  其余 4 条还在

=== 2. 可支持刷新率按钮 ===
  PASS  有 read_display_modes 方法
  PASS  界面上有「可支持刷新率」按钮
  PASS  tooltip 带 displayModes 命令
  PASS  命令是 dumpsys SurfaceFlinger | grep -A8

=== 3. 读取回调能填框 ===
  PASS  wm size → 分辨率框（Override 优先）
  PASS  wm size → 分辨率框（只有 Physical）
  PASS  wm density → 密度框（Override 优先）
  PASS  wm density → 密度框（只有 Physical）
  PASS  密度无匹配时不乱填
  PASS  fps=90.0 → 刷新率框 90
  PASS  fps=120 → 刷新率框 120
  PASS  fps=59.94 → 保留小数
  PASS  空输出不乱填

=== 4. 三个 read 方法都接了回调 ===
  PASS  read_resolution 接了 _on_wm_size
  PASS  read_density 接了 _on_density
  PASS  read_refresh_rate 接了 _on_refresh_rate

全部通过   EXIT=0
```

另跑完整 `run_checks.py`（11 项，含布局检查——新增按钮不能撑破卡片）。

---

## 四、第二轮精简：删「显示相关属性」+ 三条竖排（2026-12-02 追加）

用户继续要求：

> 把显示相关属性也删掉吧。剩余三个垂直排列。

### 4.1 删第三条查询

`PANEL_QUERIES` 从 4 条 → **3 条**：

```python
PANEL_QUERIES = [
    ("显示信息", "dumpsys display"),
    ("SurfaceFlinger", "dumpsys SurfaceFlinger | head -60"),
    ("分辨率/密度", "wm size; wm density"),
    # 「显示相关属性」删了：getprop 那条 grep（display|lcm|panel|dsi）
    # 命中率低，日常用不上
]
```

> 注意：`tools_sitepack.py` 里也有一个叫「显示相关属性」的现场包抓取项
> （`props_display` → `props_display.txt`），那是**另一回事**，没动。

### 4.2 两列 → 竖排

`_build_panel_info_card` 原来按 `index // 2, index % 2` 排两列
（3 条时 2+1 两行）。改成一行一条：

```python
# 三条竖着排（一行一条）：卡片只占半宽，横排/两列都会把按钮压得放不下字；
# 竖排后每条独占整行，窗口再窄也放得下完整命令名。
grid.addWidget(btn, index, 0)
grid.setColumnStretch(0, 1)
```

---

## 五、第二轮验证

独立脚本 `_analysis_artifacts/verify_power_and_queries.py`（**24 项断言全过，
EXIT=0**），其中与本节相关的：

```text
=== 1. PANEL_QUERIES 只剩三条 ===
  PASS  共 3 条
  PASS  「显示相关属性」已删
  PASS  剩下三条是显示信息/SurfaceFlinger/分辨率密度

=== 2. 三条按钮竖排（同一列、逐行下移）===
  PASS  找到 3 个查询按钮
  PASS  三条左对齐（同一 x）
  PASS  三条纵向下移（y 严格递增）
  PASS  没有两条挤在同一行
```

**验证脚本自身踩的坑**（记下来免得再犯）：

1. display 分区在 `QStackedWidget` 里，不 `show_section("display")` +
   `nav.select("tools")` 就去量几何，**y 全是 0**（分区从未布局）——
   配置里 `last_page=transform`，启动时 tools 页根本不可见。
2. 第一次还失败在图标采样点：9 点方向取 `x=4` 落在弧带外
   （圆弧带约 x∈[2.05, 3.75]），改 `x=3` 后通过——**图标本身没错**。

完整 `run_checks.py`（11 项）见本轮提交记录。

---

## 六、已知边界

- **「可支持刷新率」不填框**：`displayModes` 输出是一组模式（多档 fps /
  分辨率），不是单个值，所以只进输出面板。用户要设某档刷新率仍走
  「刷新率」行的读取/应用。
- **`_on_density` 的 Override 语义**：与 `_on_wm_size` 一致——Override 是
  `wm density` 主动设置后生效的值，优先它才反映当前真实状态。
- **设备差异**：部分平台 `grep -A8 "displayModes"` 可能输出为空或行数不同，
  属设备侧差异，工具原样透传（与其它 dumpsys 查询同样的处理）。
