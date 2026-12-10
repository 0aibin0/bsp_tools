# 无用代码清理与 exe 体积缩减

日期：2026-12-10（v3.2.53 基线）
目标：清掉全项目里没有被引用的代码，功能不能有任何变化；同时把 `DisplayTools.exe` 体积压下来。

结论：**删除 37 个无引用定义 + 45 个未使用的 import（264 行），exe 从 23,075,554 B 降到 21,012,386 B（-2.06 MB / -8.94%）**，
`run_checks.py` 11/11、`check_initcode` 154 项全过，构建产物启动正常（标题 `DisplayTools v3.2.53`，sha256 `e3d9df5b…8a7d89`）。

---

## 1. 怎么判定「没用」

`_analysis_artifacts/code_slim/scan_dead.py`（AST + tokenize）：

- 索引范围：`bsp_tools/*.py`（应用）+ `devtools/*.py`（测试与检查脚本）+ 根目录脚本 —— **测试里用到的也算被引用**，
  不然后面删了会让 154 项检查失效；
- 引用计数同时看**标识符**和**字符串字面量**里的词，防止 `getattr(self, "xxx_%d")` 这类拼名被误判；
- 定义行本身不算引用；
- 默认标出 `dunder` / `qt-virtual`（paintEvent 等）/ `signal-slot`（on_*）/ `numbered` 等高危项，人工复核后再删。

## 2. 删掉的（已复核，均无引用）

| 文件 | 删除内容 |
| --- | --- |
| app_config.py | `CONFIG_NAME`、`reload_config()` |
| base_tool_page.py | `show_status_tip()` |
| command_store.py | `FAVORITES_NAME`、`reload_store()` |
| info_dialog.py | `clicked_action()`（自测只用 `is_scrollable()`） |
| initcode_builder.py | `HEADER_SIZE`（实际用的是 `block_header()`） |
| mainwindow.py | `show_toolchain_help()`、`_refresh_device_combo()` |
| shell_tools.py | `adbdevices_fun` / `adbroot_fun` / `adbreboot_fun`、`_get_config_path()`，以及 11 个旧 `on_logcat` / `on_dmesg` / `on_cmdline` / `on_remount` / `on_wm_size` / `on_dumpsys` / `on_dumpsys_input` / `on_i2c_check` / `on_deviceinfo` / `on_mount_debugfs` / `on_pull` |
| theme.py | `SIDEBAR_SECTION`、`GAP`、`PAD`、`icon_size()` |
| tools_battery.py | `POWER_QUERIES` |
| tools_files.py | `bookmarks_path()` |
| tools_perf.py | `stop_sampling()` |
| transform_tools.py | `current_direction()`、`is_direction()` |
| ui_shell_tools.py | `_build_adb_group()` |
| ui_widgets.py | `scrollable()` |

外加 45 个「文件内没用到」的 import（Qt/QHBoxLayout/QLabel/theme/ui_widgets/sys/QTimer/QSize/QScrollArea 等，逐文件核对过没有副作用依赖）。

**两轮扫描**：删完第一轮（35 定义 / 41 import）再复扫，又冒出 2 个定义和 4 个 import —— 它们原本唯一的引用就在被删的函数里
（`app_config.reload_config` → `app_data.reload_data`、`shell_tools.on_deviceinfo` → `on_push` 这类链）。第二轮清完再复扫，
只剩 2 个「假死」项（见下），不会再收敛出新的。

**刻意保留的"假死"项**：

- `_LazyModule.__getattr__` —— Python 解析属性时自动调用，字符串里当然找不到引用；
- `TrendChart.paintEvent` —— Qt 虚函数，由事件循环调用；
- `shell_tools` 里少数通过 `getattr(self, "...")` 访问的属性名（扫描器把它们算引用了）。

## 3. exe 为什么是 22 MB

`_analysis_artifacts/code_slim/size_breakdown.py` 解析 `build/DisplayTools/Analysis-00.toc`：
打包前二进制 + 数据共 **92.79 MB / 239 项**，其中大头：

| 文件 | 大小 |
| --- | --- |
| opengl32sw.dll（已被 spec 过滤掉） | 19.95 MB |
| Qt5Gui.dll | 6.68 MB |
| Qt5Core.dll | 5.74 MB |
| python311.dll | 5.50 MB |
| Qt5Widgets.dll | 5.24 MB |
| QtWidgets.pyd | 4.92 MB |
| d3dcompiler_47.dll（已过滤） | 3.98 MB |
| Qt5Quick + Qt5Qml（已过滤） | 7.36 MB |
| libcrypto / libssl（x64，保留） | 4.5 MB |

Python 自己那部分只有 164 个模块 / 3.95 MB 源码，进 PYZ 压缩后也就 1 MB 出头，
所以**死代码对体积几乎没有影响**，真正占地方的是 Qt 与 Python 运行时 DLL。

## 4. 这次真正的体积优化

| 项 | 说明 | 效果 |
| --- | --- | --- |
| 修掉翻译文件过滤的 bug | spec 里写的是跳过 `qt_` 前缀，但 Qt 的翻译文件叫 `qtbase_xx.qm`（25 个），一直没被匹配到，白白打进去 | 约 **1.2 MB** |
| 跳过 `qt5svg` / `qt5dbus` | 项目不用 SVG 渲染、Windows 也不用 DBus（`qsvg` 插件原来单独过滤了，DLL 没过滤） | 约 0.3 MB |
| excludes 加 `argparse` / `tarfile` / `decimal` / `bz2` / `lzma` | 项目没 import 过，都是依赖链顺带进来；`bz2`/`lzma` 只被 zipfile 在 `try/except` 里兜底，sitepack 只用 DEFLATED | 约 0.25 MB |
| `optimize=2`（-OO 字节码） | 去掉 docstring，本项目没有依赖 `__doc__` 的路径 | 约 0.1 MB |

合计 **23,075,554 → 21,012,386 B（-2,063,168 B，-8.94%）**，sha256 `e3d9df5b…8a7d89`。

## 5. 为什么不再往下砍

- **libcrypto/libssl 不能删**：`检查更新` 走 `urllib.request` 的 HTTPS，删了功能直接坏；
- **QtNetwork 不能删**：单实例守卫用 `QLocalServer/Socket`（换成 Win32 mutex 可以省约 0.75 MB，但要改一处启动逻辑，风险大于收益）；
- **Qt5Core/Gui/Widgets 是界面本体**，python311.dll 是运行时，没法动；
- **UPX 压缩**：本机没装 upx（`where upx` 为空），spec 里 `upx=True` 实际是空操作。装 UPX 能再压 30~40%，
  但 Qt DLL 上加壳容易触发杀软误报、启动也慢，**没有默认启用**，需要的话单独评估。

## 6. 验证

| 项 | 结果 |
| --- | --- |
| `run_checks.py` | 11/11 通过（selftest 443 项、check_initcode 154 项都在里面） |
| `python -m compileall bsp_tools` | 无语法错误 |
| 删除后用扫描器复扫 | 无引用定义从 37 降到 1（剩下的就是上面"假死"的 `paintProperties` 类项） |
| 精简版 exe 启动 | 标题 `DisplayTools v3.2.53`，进程正常 |
| 包内容抽查 | `qtbase_*.qm`、`Qt5Svg.dll`、`Qt5DBus.dll`、`_bz2/_lzma/_decimal`、`argparse` 均已不在包内；`_ssl/_socket/qico/qwindows` 仍在 |

精简版 exe 存档在 `_analysis_artifacts/code_slim/DisplayTools_slim.exe`（未提交，`dist/` 里仍是已发布的 v3.2.53 构建；
下次发版会用新 spec 重新构建）。

## 7. 复现

```powershell
.venv\Scripts\python.exe _analysis_artifacts\code_slim\scan_dead.py                # 死代码清单（可加 --json out.json）
.venv\Scripts\python.exe _analysis_artifacts\code_slim\size_breakdown.py          # exe 体积构成
.venv\Scripts\python.exe _analysis_artifacts\code_slim\trim_dead.py --dry-run     # 预览将删除的块
cd bsp_tools
..\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean DisplayTools.spec
```
