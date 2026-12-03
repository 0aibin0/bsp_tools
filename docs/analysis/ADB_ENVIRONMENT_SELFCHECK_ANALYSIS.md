# ADB 环境自检（Doctor）分析

日期：2026-12-03
背景：把 DisplayTools 分享给别人时，对方机器可能没有 adb、PATH 里有旧版 adb、
设备处于 unauthorized / offline，或者驱动未装。工具本身不携带 platform-tools，
需要一套能自己定位环境问题的检查。

## 1. 现状

- `toolchain.py` 统一解析 adb / fastboot：设置里的 `adb_path` / `fastboot_path`
  → `toolchain_dir` → PATH → 常见目录。
- `_startup_selfcheck()` 只检查文件是否存在，找不到时状态栏显示可点击提示。
- `list_devices_checked()` 能拿到 `adb devices` 输出，但启动探测只要发现任意设备行
  就当成功，不区分 `device` / `unauthorized` / `offline`。
- Settings 里只有「自动检测」和两行路径状态，没有版本、server、设备状态检查。

## 2. 共享场景的主要风险

1. 对方没有 adb，状态栏提示不够具体。
2. PATH 里有旧版 adb，和当前 adb server 版本冲突。
3. `adb devices` 显示 `unauthorized` / `offline`，但界面看起来像“已连接”。
4. adb.exe 缺 DLL 或被杀毒隔离，文件存在但跑不起来。
5. platform-tools 不能只拷 adb.exe，必须带 `AdbWinApi.dll` / `AdbWinUsbApi.dll`。
6. 驱动、USB 调试开关、设备端授权提示不在程序控制内，只能诊断和提示。

## 3. 采用方案：设置里的「环境自检」

不把 platform-tools 打进 exe（避免体积和升级问题），而是在设置里增加一个
只读诊断对话框：

- **ADB**：实际路径（手动指定 / PATH）、`adb version`、`adb start-server`、
  `adb devices -l`。
- **Fastboot**：实际路径、`fastboot --version`、`fastboot devices`。
- **设备状态**：把 `device` / `unauthorized` / `offline` 分开说明；
  未授权提示在设备上点「允许 USB 调试」，离线提示重插/重启 server/换线。
- **结论与色调**：
  - ADB 不可用 → 红色「环境异常」
  - ADB 可用但设备未授权/离线 → 黄色「设备状态需要处理」
  - 未连接设备 → 绿色「环境正常，当前未连接设备」
  - 已连接 → 绿色「环境正常，已连接 N 台设备」
- **复制报告**：把完整报告复制到剪贴板，方便发给同事排查。
- **检测中不卡界面**：命令放在 `QThread` 里执行，最长命令 6 秒超时。

## 4. 实现位置

- `bsp_tools/env_diagnostics.py`：命令执行、设备建议、结论判断、报告格式化、
  `DiagnosticsWorker`。
- `bsp_tools/env_diagnostics_dialog.py`：自检对话框（重新检测 / 复制报告 / 关闭）。
- `bsp_tools/toolchain.py`：`configured/exe_path/available/describe/detect_report`
  增加可选 `toolchain_dir` 参数，让设置里还没保存的目录也能直接试算。
- `bsp_tools/settings_dialog.py`：工具链区域新增「环境自检」按钮，使用输入框里的
  当前目录，不要求先保存。

## 5. 验证

- `selftest` 新增：adb 缺失判异常、未连设备不算异常、unauthorized 提示、
  设置里存在自检入口。
- 手工在 PATH 有 adb 的机器上打开自检，报告能显示：
  - adb 完整路径和版本
  - adb server 状态
  - `adb devices -l` 的序列号/型号/状态
  - fastboot 路径、版本、设备
- `run_checks.py` 11 项全过。

## 6. 尚未覆盖

- 自动检测多个 adb 并让用户选择（当前报告显示实际使用路径，但不会枚举所有 adb）。
- 自动安装驱动 / 自动修改 PATH（属于系统级操作，保持只读）。
- platform-tools 随包分发（用户明确不做，避免增大文件体积）。
