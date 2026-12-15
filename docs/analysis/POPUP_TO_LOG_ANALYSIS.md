# 浮层宽度对齐右侧 Log 框（完成提示保留）

日期：2026-12-15（v3.2.55 之后的 master）
用户最终口径：**浮层要保留**，只是宽度只需要占据右侧 Log 框那么宽，不要铺满窗口；
完成提示照旧写进 Log 框。

## 1. 三版口径的演进（同一份文档，按最新为准）

| 时间 | 口径 | 落地 |
| --- | --- | --- |
| 2026-12-14 | 完成提示只写右侧 Log 框，不弹浮层 | v3.2.55：`_on_command_done` / `CommandRunner._notify` 不 toast；浮层最宽 420px |
| **2026-12-15（当前）** | **浮层要弹，宽度 = 右侧 Log 框宽度** | 恢复 toast；`MainWindow.toast()` 按当前页日志框宽度收窄 |

## 2. 现在的行为

| 场景 | 行为 |
| --- | --- |
| 快捷操作（电源键 / reboot / root / remount…）完成 | 右侧 Log 框写结果（`电源键按下 完成`），**右下角弹浮层**，浮层宽度 = Log 框宽度、**水平中心也对齐 Log 框** |
| 快捷操作失败 / 命令线程报错 | Log 框写警告，浮层显示失败原因（同宽度、同中心） |
| 有结果面板的页面（CommandRunner） | 面板写结果，同时弹浮层（同宽度、同中心） |
| 没有日志框的页面（设置、更新检查等） | 浮层按内容收窄，最宽 420px，贴右下角 |

实现：

- `MainWindow._toast_anchor()`：取当前页的 `textBrowser` / `logView` / `detail` / `console` / `preview`
  里第一个可见、宽度 ≥160 的控件，返回 `(宽度, 控件中心在窗口里的 x)`；没有就返回 `(None, None)`。
- `MainWindow.toast()` → `Toast.show_message(..., width_hint, center_x)`：
  有锚点时浮层宽度**等于**日志框宽度、`_reposition()` 用 `center_x - width // 2` 定位，
  所以浮层的左右边和中心都跟日志框对齐；没有锚点时退回 `min(内容宽, 420)` + 贴右下角。
- 2026-12-15 二次修正：一开始只对了宽度、仍按窗口右边距定位，视觉上偏了 14px；
  改成按日志框中心定位后实测「Log 中心 1204 / 浮层中心 1204，差 0」。

- `shell_tools._on_command_done()` / `_on_command_error()`：恢复 `notify()` 浮层；
  Log 框里不再重复追加 `[完成]` 行（`_exec_with_result` 已经写了「xxx 完成」）。
- `command_runner._notify()`：恢复 toast（面板照旧写结果）。

## 3. 实测

| 项 | 结果 |
| --- | --- |
| 浮层宽度 vs Log 框宽度 | **240 vs 240（差 0）**，1360×840 窗口 |
| 浮层位置 | 右下角，正好压在 Log 卡片下方对齐 |
| Log 内容 | `执行命令: adb shell input keyevent 26` / `结果:` / `电源键按下 完成`（只出现一次） |
| `devtools/selftest.py` | 447 项全过（新增/改写 4 条：完成仍弹浮层、浮层宽度 = Log 框宽度、明显窄于窗口、无日志框时兜底 ≤420px） |
| `run_checks.py` | 11/11 |

截图：`devtools/shots_shell/power_toast_log_width.png`
复现：`_analysis_artifacts/popup/probe_popup_to_log.py`

## 4. 边界说明

- 浮层宽度是「当前页日志框」的宽度；切到别的页面再弹提示，宽度会跟着那个页面的日志框走。
- 页面没有日志框（设置对话框、关于框等）时仍是「按内容收窄、最宽 420px」。
- 单实例/更新相关的提示也在同一个 Toast 上，行为一致。
