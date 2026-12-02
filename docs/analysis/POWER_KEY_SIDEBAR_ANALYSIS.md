# power-key 从 Shell Tools 挪到侧边栏（改动分析）

日期：2026-12-02 · 基线 `v3.2.35`（未发版，工作区改动）
关联文档：`DISPLAY_DEBUG_REFINE_ANALYSIS.md`（同一批精简需求的另一半）

---

## 一、需求

> shell tools 中的 powerkey 按钮移动到侧边栏。

依据的既有原则（MEMORY.md 界面精简原则）：

> 侧边栏「快捷操作」或 Ctrl+K 命令面板里已有的命令/功能，页面上就不要再摆
> 一份重复入口。

power-key 是纯快捷操作（`adb shell input keyevent 26`），放在 Shell Tools
的 func 卡里属于「页面级入口」——挪进侧边栏「快捷操作」后 func 卡就该删掉，
否则就是两份入口。

> 同类先例：func 卡的 pull 按钮早已因「与侧边栏『截图并保存』重复」移除，
> 代码注释里记着这条（`shell_tools.py` 的 func 连接区）。

---

## 二、改动（5 个文件）

### 2.1 `theme.py` — 新增 power 图标

侧边栏图标是自己画的线性图标（`ICONS` 字典 → `_draw_xxx(p, r)`），
没有现成的电源符号，新增：

```python
def _draw_power(p, r):
    # 电源符号：圆环在 12 点方向留开口 + 竖线从开口插到圆心。
    # 角度方向（Qt 的正负角与屏幕上顺逆时针的对应）容易记反，
    # 画完用 devtools/selftest 的像素采样断言过：开口确实在顶部。
    p.drawArc(r.adjusted(2.4, 2.4, -2.4, -2.4), 60 * 16, -300 * 16)
    cx = int(r.center().x())
    p.drawLine(cx, int(r.top() + 2.6), cx, int(r.center().y() + 1.0))
```

并在 `ICONS` 注册 `"power": _draw_power`。

**Qt 弧线角度方向是容易记反的点**，所以没有只靠肉眼——验证脚本用像素
采样断言开口方向（见第五节）。

### 2.2 `mainwindow.py` — 快捷操作加一项 + 处理分支

```python
self.nav.add_quick_actions("快捷操作", [
    ...
    ("screencap", "截图并保存", "monitor"),
    ("power", "电源键", "power"),        # ← 新增，排在重启前
    ("reboot", "重启设备", "history"),
])
```

`on_quick_action` 的命令表里加：

```python
# 电源键原来在 Shell Tools 的 func 卡上，挪到侧边栏（页面不再摆一份）
"power": ("adb shell input keyevent 26", "电源键按下"),
```

走的是既有的通用分支（`nav.select("shell")` → `shell_page.run_command(...)`）——
`run_command` 的 docstring 本来就写着「供命令面板和侧边栏快捷操作复用」，
与 devices/root/remount 等同一条路径，输出同样进日志面板 + 状态提示。

### 2.3 `ui_shell_tools.py` — func 卡删掉 power-key

```python
func_buttons = [
    ("func_screencap", "screencap"),     # ← func_power 移除，剩 3 个
    ("func_rec_start", "rec start"),
    ("func_rec_stop", "rec stop"),
]
```

**必须同时删**翻译函数里的 `self.func_power.setText(t("power-key"))`
——控件没了，这行会直接 AttributeError 崩在启动时。

### 2.4 `shell_tools.py` — 删连接与处理函数

- 删 `self.func_power.clicked.connect(self.on_power)`
- 删 `def on_power(...)`，原地留注释说明去向
- func 连接区的注释更新为：

```python
# func（背光滑块与 pull 按钮已移除：pull 与侧边栏「截图并保存」重复；
# power-key 同理挪去了侧边栏「电源键」——都是快捷操作里已有入口）
```

### 2.5 `mainwindow.py` 帮助文本

```
之前: '  func       - 电源键、截图、录屏开始·停止'
之后: '  func       - 截图、录屏开始·停止（电源键已挪到左侧「快捷操作」）'
```

---

## 三、行为对比

| | 之前（func 卡按钮） | 现在（侧边栏快捷操作） |
| --- | --- | --- |
| 入口位置 | Shell Tools → func 卡 | 左侧边栏「快捷操作」 |
| 执行路径 | `on_power` → `_exec_with_result` | `on_quick_action` → `run_command` |
| 命令 | `adb shell input keyevent 26` | 同（未变） |
| 成功提示 | 电源键按下 | 同（label 未变） |
| 输出位置 | Shell Tools 日志面板 | 同（`run_command` 内部也走 `_exec_with_result`） |

功能等价，只是入口位置变了；且**不用再切到 Shell Tools 页**——这正是挪
侧边栏的收益（快捷操作本来就是「不进页面直接执行」）。

---

## 四、排查过的细节

1. **`ShellToolsPage.run_command` 存在**（shell_tools.py:317）——侧边栏
   现有 6 条命令都走它，电源键复用同一路径，不新造轮子。
2. **命令面板无重复**：Ctrl+K 的 `command_store` 里没有 keyevent 26 的
   条目（搜「电源」只有触摸调试的 KEYCODE_POWER 按钮，那是发键位网格的
   一部分，语境不同，未动）。
3. **测试引用**：`devtools/*.py` 里没有 `func_power` / `on_power` 断言，
   删除不会让既有测试红。
4. **侧边栏项数**：selftest 对快捷操作只做「放得下 / 全部可见」的布局
   断言，无数量硬编码，加一项安全（新增后仍由该断言兜底）。

---

## 五、验证

独立脚本 `_analysis_artifacts/verify_power_and_queries.py`
（与显示调试精简共用一份，**24 项断言全过，EXIT=0**），power-key 部分：

```text
=== 3. power-key 已从 func 卡移走、进了侧边栏 ===
  PASS  func 卡不再有 func_power
  PASS  ShellToolsPage 不再有 on_power
  PASS  func 卡保留 func_screencap
  PASS  func 卡保留 func_rec_start
  PASS  func 卡保留 func_rec_stop
  PASS  侧边栏有「电源键」
  PASS  on_quick_action 接了 power → keyevent 26
  PASS  help 文本已更新（不再说 func 有电源键）

=== 4. 电源图标：开口必须在 12 点方向（像素采样）===
  PASS  ICONS 注册了 power
    采样: top_gap=False bottom=True left=True right=True line_top=True
  PASS  12 点方向是开口（无圆弧）
  PASS  6 点方向有圆弧
  PASS  9 点方向有圆弧
  PASS  3 点方向有圆弧
  PASS  竖线从顶部开口插入
```

像素采样是关键：`top_gap=False`（12 点偏右无笔画）+ `bottom=True`
（6 点有圆弧）+ `line_top=True`（竖线从开口插入）共同证明**开口在顶部**
——如果 Qt 角度方向记反（开口跑到底部），这组断言会红。

完整 `run_checks.py`：**EXIT=0，11 项全过**（含布局检查——侧边栏多一项
快捷操作、func 卡少一个按钮，都验证过没挤坏）。

---

## 六、已知边界

- **触摸调试页的「电源」键没动**：那是发键位网格（菜单/电源/返回…）的
  一员，删一个会破键位集合，且语境是「调试发键」不是「按一下电源」。
  用户只要求挪 func 卡那个。
- **图标角度依赖 Qt 约定**：`60*16, -300*16` 这组值是按「90°=12 点」
  记的，已有像素断言兜底；若将来 Qt 版本/平台角度约定变化，selftest
  会先红，不会悄悄把开口画到底部。
