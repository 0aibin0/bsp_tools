# 常用工具增强分析（2026-12）

本次新增 5 个功能，全部放在现有模块里，不增加新的左侧模块导航。

## 1. 日志错误聚类 / 摘要

- 入口：日志分析 → 「错误摘要」
- 逻辑：只聚类错误 / 致命行，按 `tag + 归一化消息` 分组。
- 归一化：去掉地址、数字（`1080x2400` 与 `1220x2712` 归为同一类）、多余空白。
- 报告：错误数、警告数、聚类组数、每组次数、最后一条样例。
- 实现：`tools_log.summarize_error_lines()` / `format_error_summary()`；
  弹窗复用 `info_dialog.InfoDialog`。

## 2. 触摸事件录制 / 回放

- 入口：触摸调试 → 「触摸事件抓取 / 录制」卡片。
- 录制：后台执行 `getevent -t`，保存原始事件 JSON 到
  `<数据目录>/touch_recordings/`。
- 回放：生成设备端 sh 脚本（`sendevent` + 按时间差 `sleep`），
  push 到 `/data/local/tmp` 后执行，结束自动清理。
- 只回放 EV_SYN / EV_KEY / EV_ABS 事件，避免把电源键等一起回放。
- 注意：部分机型 `sendevent` 需要 root；权限不足会在输出里显示。
- 实现：`tools_touch.parse_getevent()` / `build_replay_script()` /
  `save_touch_recording()` / `load_touch_recording()`，以及两个 QThread worker。

## 3. 日志过滤预设可自定义

- 入口：日志分析 → 「保存当前 / 删除」。
- 内置预设保持不变；自定义预设存 `DisplayTools.json` 的
  `log_filter_presets` 段（`name + pattern`）。
- 下拉项数据：内置为 pattern 字符串，自定义为 `{"name","pattern"}` 字典，
  删除时只允许删自定义项。
- 导入导出会带上该段。

## 4. 文件管理批量上传 / 下载 + 拖拽

- 上传：`getOpenFileNames` 多选；也可以把本地文件拖进目录列表。
- 下载：列表改为 `ExtendedSelection`，多选后逐文件 `adb pull`，目录自动跳过。
- 批量操作用 `_run_batch()` 并行发 QProcess，全部结束后只刷新一次列表并提示
  成功/失败数量。
- 拖拽：`FileDropList(QListWidget)` 接收本地文件 URL，发出 `filesDropped` 信号。

## 5. 屏体档案

- 在原有「时序预设」基础上升级为「屏体档案」：
  - 保留全部时序参数；
  - 新增 `dpi_mode / dpi_diag / dpi_phys_w / dpi_phys_h / dpi_target`。
- 选中档案会同时回填时序和屏幕 DPI；导出 txt 也包含这些字段。
- 仍存 `timing_presets` 段，旧数据不需要迁移（缺 DPI 字段时保留当前值）。

## 6. 无线调试自动 IP / 一键重连

- 无线调试卡新增「读取设备 IP」「一键重连」。
- `ip route; ip addr show wlan0` 输出解析：优先 wlan 行的 `src`，
  其次 `inet`，忽略 127.0.0.1。
- `开启 5555` 成功后自动读取 IP；「一键重连」优先用当前/历史 IP，
  没有时先读 IP 再连接。

## 7. 性能采样 CSV / 阈值告警

- 性能监控新增「导出 CSV」，表头与采样表一致，UTF-8-SIG 方便 Excel 打开。
- 「阈值告警」默认开启：CPU load、内存、温度、电量、帧率、Data 六项阈值
  可在「阈值设置…」里修改并保存到 config；越过阈值时 toast 提示，
  只在刚越过时提示一次，回落后重置。

## 8. 快捷入口整理

- 侧边栏删除「抓现场包」（常用工具 → 现场包仍在）。
- Shell Tools 的 func 卡删除 screencap（与侧边栏截图重复）和 rec start/stop，
  func 只保留自定义命令行。
- 录屏开始/停止/导出移到「显示调试 → Panel / 显示信息」卡；
  开始录屏用后台 QProcess，不再被命令超时 30 秒截断。

## 验证

- `selftest` 375 → 399 项，覆盖错误聚类、自定义日志预设、屏体档案 DPI、
  getevent 解析 / 回放脚本、文件多选与批量 push、Wi-Fi IP 解析、CSV/告警、
  可配置阈值、快捷入口调整。
- `check_layout` 在 1280×800 等尺寸下通过；触摸页把抓取/录制合并成一张卡，
  避免多一张卡把页面顶出视口。
- `run_checks.py` 11 项全过。

## 未做

- 多设备批量执行（用户明确不需要）。
- 原始触摸事件的跨设备坐标缩放 / 屏幕旋转校正（不同分辨率设备回放前需要人工确认）。
