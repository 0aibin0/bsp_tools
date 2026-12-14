# 完成提示改为「只写右侧 Log 框」+ 浮层不铺满宽度

日期：2026-12-14（在 v3.2.54 之后的 master 上改）
用户口径：点侧边栏「电源键」这类快捷操作，完成/失败的提示**只显示在右边的 Log 框里**；
其余所有同类「完成弹框」也照此处理；提示**不要按窗口宽度铺满**。

## 1. 改前（问题）

| 场景 | 改前行为 |
| --- | --- |
| 侧边栏「电源键」等快捷操作 | 结果写进右侧 Log 框，**同时**右下角弹一个浮层「电源键按下 完成 / 失败（退出码 N）」 |
| Shell 页「自定义命令 / GPIO」等 | 同上（`_on_command_done` → `notify()` → `window.toast`） |
| 其它页面的命令结果（CommandRunner） | 结果写进各自结果面板，**同时**再弹「xxx 完成」浮层 |
| 命令面板里执行收藏命令 | 切到 Shell 页执行，又弹「已在 Shell Tools 执行：xxx」 |
| 浮层宽度 | 上限是 `窗口宽度 - 40`，长文本时可接近铺满整行 |

## 2. 改后（现在）

| 场景 | 现在行为 |
| --- | --- |
| 快捷操作完成/失败 | **只**在右侧 Log 框末尾加一行 `[完成] 电源键按下（退出码 0）` / `[失败] 电源键按下 失败（退出码 1）`，不弹浮层 |
| 命令线程报错 | Log 框里 `[错误] …` + `[失败] xxx：…`，不弹浮层 |
| CommandRunner（有结果面板的页面） | 完成/失败只写面板（状态行 + 正文），**不再 toast** |
| 命令面板执行命令 | 去掉「已在 Shell Tools 执行」浮层，结果只在 Log 框 |
| 浮层（仍用于设置保存 / 设备切换 / 下载进度 / 性能告警等） | 按内容收窄，**最宽 420px**，长文本在框内换行，不再铺满 |

改动点：

- `bsp_tools/shell_tools.py`
  - `_on_command_done()`：`notify(...)` → `append_text("[完成] …")` / `append_text("[失败] …")`
  - `_on_command_error()`：`notify(...)` → `append_text("[失败] …")`
- `bsp_tools/command_runner.py`
  - `_notify()`：`self.panel is not None` 时直接返回（结果已在面板里）；只有没有面板的调用才保留浮层兜底
- `bsp_tools/mainwindow.py`
  - `_run_on_shell()`：删掉「已在 Shell Tools 执行」toast
  - `Toast.show_message()`：宽度改为 `min(内容宽, 420)` 再按 `heightForWidth()` 算高度（长文本换行，宽度不随窗口）
- `devtools/selftest.py`：新增 4 项断言（完成只写 Log 框、不弹浮层、浮层 ≤ 420px、浮层明显窄于窗口）

## 3. 验证

| 项 | 结果 |
| --- | --- |
| `devtools/selftest.py` | **247 → 251 段内检查**（总计 443 → **447 项**），全过 |
| `run_checks.py` | 11/11 |
| 实测（`_analysis_artifacts/popup/probe_popup_to_log.py`） | 快捷操作「电源键」时 toast 调用 **0 次**；Log 末行 `[失败] 电源键按下 失败（退出码 1）`；长文本浮层几何 `263×74`（窗口 1360） |
| 截图 | `devtools/shots_shell/power_done_in_log.png` |

## 4. 保留的弹框（不是「完成提示」）

设置保存、设备切换、更新检查/下载进度、性能阈值告警、说明框（帮助/关于/更新日志）、下载完成的确认框 —— 这些是交互确认或重要提醒，仍会弹，只是浮层宽度已收窄。

## 5. 复现

```powershell
$env:PYTHONUTF8='1'
.venv\Scripts\python.exe _analysis_artifacts\popup\probe_popup_to_log.py
```
