# 摄像头调试模块 · 设计稿（待实现）

日期：2026-12-09
位置：常用工具 → 第 11 个模块（`SECTIONS` 追加 `("camera", "摄像头调试", "camera", CameraSection)`）
状态：**只做了设计 + 静态 Mock，未接 adb**
Mock 脚本：`_analysis_artifacts/camera_mock/mock_camera_page.py`
效果图：`devtools/shots_camera/camera_page.png`（1360×840，与主界面同一套 QSS）

---

## 1. 定位（和现有模块的边界）

| 模块 | 回答的问题 |
| --- | --- |
| 日志分析 | 通用 logcat / dmesg，手动输 tag |
| 现场包 | 整机一次性收集 |
| **摄像头调试（新）** | **相机能不能开、HAL/服务什么状态、配置为什么失败、快速抓一张/录一段来复现** |

原则：**只做相机特有的动作**。通用日志、通用 adb 命令不再重复实现（命令面板里有的不进本页，
遵循"界面精简原则"）。

## 2. 布局（三行卡片，1360×840 一屏放下）

```text
┌──────────────────────────────┬───────────────────────────────┐
│ 相机列表                      │ 设备与 HAL                     │
│ [ID|方向|最大分辨率|帧率|状态] │ cameraserver  pid 1421 运行中   │
│  0  后摄 4080x3060 15/30/60   │ Camera HAL    3.5 · provider@2.7│
│  1  前摄 3264x2448 15/30      │ 闪光灯        支持 · torch 关闭 │
│  2  广角 4000x3000 30         │ 当前 cameraId 0                │
│ [读取列表][全部信息][导出]     │ 最近错误      无                │
│                               │ SELinux       无 avc 拒绝       │
│                               │ [刷新状态][相机服务状态]         │
├──────────────────────────────┴───────────────────────────────┤
│ 快速操作                                                      │
│ [打开相机][拍照][开始录像][拉取最新照片][重启相机服务][清空日志] │
├──────────────────────────────────────────────────────────────┤
│ 相机日志   [tag▾][开始抓取][停止][清空][导出][复制][只看错误][自动滚动]│
│ 关键字 [____________]                                        │
│ ┌──────────────────────────────────────────────────────────┐ │
│ │ 12-09 16:41:02.331 E Camera3-Stream: configureStreams -22 │ │
│ └──────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────┘
```

## 3. 卡片 1：相机列表

| 列 | 数据来源（`dumpsys media.camera`） |
| --- | --- |
| ID | `Camera N information:` / `== Camera device N ...` |
| 方向 | `Facing: BACK` / `FRONT` / `EXTERNAL` |
| 最大分辨率 | `Sensor maximum resolution: WxH`（无则回退 `Sensor physical size`+`Pixel array`） |
| 帧率范围 | `FPS range: [15, 30]`，多段合并成 `15/30/60 fps` |
| 状态 | `Device status: ...`（`STATUS_PRESENT`/`STATUS_NOT_PRESENT`/`IN_USE`） |

- 按钮：
  - `读取列表`：跑 `dumpsys media.camera`，解析成表格；解析不到就**不要猜**，把原文落到右侧结果面板并提示"格式不认识，已显示原文"。
  - `全部信息`：把 `dumpsys media.camera` 原文送结果面板（复用 runner）。
  - `导出`：表格 → CSV（当前选中设备名做文件名后缀）。
- 表格只读、行选中后联动"当前 cameraId"并写入 `DisplayTools.json`（下次启动恢复）。

## 4. 卡片 2：设备与 HAL

| 项 | 命令 / 解析 | 备注 |
| --- | --- | --- |
| cameraserver | `pidof cameraserver`（空则 `ps -A \| grep cameraserver`） | 没进程=相机栈没起来，红色提示 |
| Camera HAL | `dumpsys media.camera` 里 `Camera module API version` / logcat `CameraProvider` 版本 | 拿不到显示 `--` |
| 闪光灯 | `dumpsys media.camera \| grep -i flash` + `cmd flashlight --help` 探测 | 只读 |
| 当前 cameraId | 上次选择的 id | 存 app_data |
| 最近错误 | 相机日志区最后一条 `E/F` 行（截断 60 字） | 无错误显示"无" |
| SELinux | `logcat -d -b all \| grep avc \| grep -i camera`（只取最近 3 条计数） | 只读，不需 root |

按钮：`刷新状态`（一次性跑上面几条）、`相机服务状态`（`dumpsys media.camera` 的服务段 → 结果面板）。

## 5. 卡片 3：快速操作（每条命令都可粘贴进 JIRA）

| 按钮 | 命令 | 依赖 |
| --- | --- | --- |
| 打开相机 | `am start -a android.media.action.STILL_IMAGE_CAMERA` | — |
| 拍照 | `input keyevent KEYCODE_CAMERA`（需相机在前台；失败提示先"打开相机"） | — |
| 开始录像 | `am start -a android.media.action.VIDEO_CAMERA` → `input keyevent KEYCODE_CAMERA` | — |
| 拉取最新照片 | `ls -t /sdcard/DCIM/Camera/*.jpg \| head -1` → `adb pull <path> <导出目录>` | — |
| 重启相机服务 | `su -c 'setprop ctl.restart cameraserver'` | **root**；失败时提示"需要 root" |
| 清空日志 | 本地清空（不发命令） | — |

所有操作都走 `CommandRunner`，结果进右侧面板；按钮执行期间置灰（防连点）。

## 6. 卡片 4：相机日志

- tag 预设（可编辑，逗号分隔）：
  `CameraService, Camera3-Device, Camera3-Stream, Camera3-*, CameraProvider, CameraHal, EmulatedCamera`
- 抓取：`logcat -v time -s <tags>`（流式，复用工具页的日志视图控件，行为和"日志分析"一致：
  自动滚动、只看错误、关键字 `a|b` 过滤、复制/导出/清空）
- 停止：杀子进程并把最后 200 行留在视图里（不丢现场）
- 错误行高亮：`E/F` 用现有 DANGER 色，白底可读

## 7. 交互与工程约定

- 模块懒加载：只把 `CameraSection` 加进 `SECTIONS`，第一次点开才构造；
- 构造预算：目标 **< 30 ms**（复用 `W.Card`，表格 3 行，不预跑 adb）；
- 所有 adb 调用带 `-s <serial>`（走 `toolchain.set_serial` 的既有机制，多设备不串号）；
- 无设备时：表格空 + 提示"未连接设备"，按钮不置灰（点了给 toast 提示）；
- 命令面板（Ctrl+K）**不新增**相机专属命令（除非你要）；侧边栏快捷操作也不加；
- 新增图标：`theme.py` 里补一个 `_draw_camera`（和 `_draw_copy` 同风格 1.7px 线性图标）。

## 8. 测试点（实现时同步加进 selftest）

1. `parse_camera_info()` 用 3 份不同 Android 版本的 `dumpsys media.camera` 样本，断言 ID/方向/分辨率/帧率；
2. 解析不到时返回空列表且不抛异常；
3. tag 拼接：多 tag 去重、空输入回退默认集合；
4. 复制按钮：空内容时 toast 提示（复用日志分析的既有断言风格）；
5. `run_checks.py` 的布局健康检查：新模块在 1360×840 下不裁切、不出横向滚动条。

## 9. 估时

- 解析 + 卡片 1/2：**3 小时**（含 3 份 dumpsys 样本）
- 日志卡片（复用现有控件）：**2 小时**
- 快速操作 + root 分支 + 拉照片：**2 小时**
- 自测 + 布局检查 + 截图：**1 小时**
- 合计 **约 1 天**（不含真机联调）

## 10. 待你确认的三点（不影响先做前 90%）

1. **重启相机服务**要 `su`，你们板子默认有 root 吗？没有就改成 `adb root` 后再执行，或直接去掉这个按钮；
2. 要不要加"**录像时长/分辨率的 vendor 调试参数**"？这些要写 vendor prop（风险高），我默认**不做**；
3. 拉取照片的保存目录：默认 `桌面\camera_shots\`，要换告诉我。
