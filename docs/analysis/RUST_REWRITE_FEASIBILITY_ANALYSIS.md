# DisplayTools 用 Rust 重构的可行性分析

日期：2026-12-04
对象：`D:\00_project\99_AIBIN\python\bsp_tools\bsp_tools`（v3.2.46）
结论先行：**技术上可行，但没有值得马上做的理由**。除非动机是「摆脱 PyQt5 的 GPL 授权」
或「要一个不依赖 Python 的分发形态」，否则同等收益有便宜 10~100 倍的替代方案。

## 1. 现状盘点（实测）

| 项 | 数值 |
| --- | --- |
| 运行时代码 | **15,427 行** Python（`bsp_tools/*.py`，含 pyuic 生成的 `ui_*.py` 1,052 行） |
| 主要模块 | 39 个（`mainwindow.py` 1,878 行、`tools_display.py` 1,248、`theme.py` 1,079、`shell_tools.py` 1,069、`initcode_builder.py` 942 …） |
| 自定义 UI | **26 个** QWidget/QDialog 子类；29 处 `setStyleSheet`（QSS 主题、浅/深色、150% 缩放、中文字体） |
| 测试 | `devtools/` 4,765 行，其中 `selftest.py` 2,139 行 / **402 项**；`run_checks.py` 11 项 |
| 第三方依赖 | **只有 PyQt5==5.15.10**（其余全是标准库：subprocess 调 adb/fastboot、json、xml、threading） |
| 产物 | PyInstaller 单文件 `DisplayTools.exe` ≈ 23 MB，启动 1.3~2.0s |
| 分发 | GitHub Release + exe 自替换重启 + 单实例 |

关键判断：**这个程序的瓶颈是 UI 和外部进程调用，不是 CPU**。
时序计算、DSI 字节校验、initcode 反解这些"看起来该用 Rust"的部分，单次耗时都在毫秒级，
而一次 `adb`/`fastboot` 调用就是几百毫秒到几秒。用 Rust 重写不会有体感提速。

## 2. Rust 能带来什么（只有三项）

| 收益 | 现值 → Rust 预期 |
| --- | --- |
| 启动时间 | 1.3~2.0s → 0.1~0.4s（单文件解包成本消失） |
| 安装包体积 | 23 MB → 5~10 MB（Tauri 用系统 WebView2）/ 3~6 MB（egui、Slint） |
| 运行时依赖 | 无 Python、无 PyInstaller；崩溃率与内存占用更好 |
| **授权** | PyQt5 是 **GPLv3 / 商业双许可**：对外分发 exe 严格说需要开源或买商业授权。Rust 生态（MIT/Apache）没有这个问题 |

最后一条是唯一"技术之外、但真实"的重构理由。

## 3. Rust 要付出什么（成本主要在 UI）

PyQt5 在 Rust 没有等价物，GUI 必须换方案，三条路都不轻松：

| 方案 | 形态 | 代价 | 适合度 |
| --- | --- | --- | --- |
| **Tauri 2** | Rust 后端 + **Web 前端**（HTML/CSS/TS） | UI 全部重写为 Web；表格、对话框、QSS 主题都要重做；WebView2 依赖系统组件 | 最高：分发体积/启动/授权都解决，前端生态成熟 |
| egui / iced | 纯 Rust 立即模式 GUI | 数据密集的表单/表格/中文排版要自己搭，26 个界面的手感会全变 | 中低 |
| Slint | 声明式（接近 QML/QSS 思路） | 生态小，表格控件要自己写 | 中 |
| CXX-Qt / Ritual | Rust 逻辑 + 现有 Qt | 绑定不成熟，仍要带 Qt 运行时，体积优势消失 | 低 |

工作量估算（按 15.4k 行 Python、26 个界面、402 项自测）：

- 逻辑层移植（时序/initcode/日志/adb 封装）：**风险低**，约 0.5~1 人月；
- UI 重写（26 个界面 + 主题 + 缩放 + 中文）：**风险高**，占 60%~70% 工作量；
- 测试迁移 + 回归（真机 T820、DSI 字节、XML 规则）：约 0.5 人月；
- 合计：**全职 1.5~2.5 人月**；业余（每天 1~2 小时）**6~12 个月**，期间功能停更。
- 迁移期还要双轨维护（Python 版继续发版），否则同事拿不到修复。

## 4. 更便宜的替代方案（按性价比排序）

1. **先量化动机，再决定**。问自己一句：现在最难受的是什么？
   - 启动慢 1.5s → 见第 2 条；
   - 体积 23MB → 同上；
   - PyQt5 的 GPL 风险 → 见第 3 条；
   - 杀软误报 / 装机要 Python → 见第 3 条；
   - 功能不够用 → **重构解决不了任何功能问题**，直接做功能。
2. **启动/体积**：PyInstaller 单文件每次启动都要解包 Qt。可做「首次解包到固定缓存目录，
   之后直接复用」的启动器（几十行），或接受 onedir（用户已否决）。Rust 化只为了这 1.5s，
   代价是 2 人月，明显不划算。
3. **授权/分发**：把 PyQt5 换成 **PySide6（LGPL）** 是几天的活（import 与少量 API 差异），
   体积和启动基本不变，但 GPL 问题消失。这一步比 Rust 重构便宜两个数量级。
4. **渐进混合**（真想要 Rust 时）：Rust 只做"命令行工具"（时序校验、DSI 字节检查、批量烧录），
   Python GUI 用 subprocess 调它。不动 UI，风险可控，也能逐步把核心逻辑迁到 Rust。
5. 若确定要脱离 Python：**只走 Tauri**，先做两周 POC——挑「显示调试」一个页面，
   用 Tauri + Web 前端重做，验证表格性能、中文字体、150% 缩放、和 adb 调用，再谈全量。

## 5. 结论

- **不建议现在全量重写**：收益（启动/体积）可以用更小的改动拿到，而 UI 重写会吃掉 2 人月且
  期间停更；这个工具的价值在"功能覆盖 + 真机验证经验"，不在运行时性能。
- **值得做的前置判断**：先把 23MB/1.5s 的痛点证据拿出来（是否真影响使用频率？），
  以及确认 PyQt5 授权是否真的构成分发障碍。
- **按动机选路**：
  - 只为启动/体积 → 做启动缓存（或 onedir），别动语言；
  - 只为 GPL → PySide6 迁移（几天）；
  - 要彻底脱 Python → Tauri，两周 POC 再决策；
  - 想要 Rust 性能 → 没有性能可要，本程序是 I/O 密集。

## 6. 附：如果真要做 POC，验收指标

1. 冷启动 < 400ms；安装包 < 10MB；
2. 一个真实页面（显示调试）功能对齐，含中文字体与 150% 缩放不裁切；
3. adb/fastboot 调用延迟与 Python 版一致（< 50ms 额外开销）；
4. 复用现有 `run_checks.py` 的 11 项检查中的纯逻辑项（时序、initcode、多设备参数解析）；
5. 明确迁移清单：26 个界面 → 优先级排序，先做 3 个最常用页面。

## 7. 指标复核：`冷启动 < 400ms`、`安装包 < 10MB` 现实吗（2026-12-09）

**结论：能，但要看选哪条路，而且这两个数不是"Rust 自动带来的"，是"选对了形态才有的"。**

§6 里那两条是 **POC 验收线**，不是承诺值。按当前信息逐项判断：

| 形态 | 安装包 | 冷启动（进程起 → 首帧） | 达标把握 |
| --- | --- | --- | --- |
| **egui / iced（纯 Rust 立即模式）** | 3~6 MB | 50~200 ms | 稳过 |
| **Slint（声明式）** | 4~8 MB | 80~250 ms | 稳过（表格控件要自己写） |
| **Tauri 2（Rust + 系统 WebView2）** | 2~5 MB（前端资源很小） | 300~700 ms | **边缘**：窗口出现快，首帧要等 WebView2 起进程，<400ms 在快机器上能到，在冷盘/低配机上会超 |
| CXX-Qt（Rust + Qt） | ≥25 MB | 与现在相近 | 不达标（等于没换） |

几个必须写清楚的前提：

1. **Tauri 的 <400ms 是"通常能"，不是"保证"**。WebView2 进程创建 + 首帧合成是主要成本；
   同一程序第二次启动会因为系统缓存快一些，验收要用**冷启动**（重启后第一次）口径。
2. **Tauri 的 <10MB 依赖系统 WebView2**。Win10 1803+ / Win11 自带，本机确认已装
   （`C:\Program Files (x86)\Microsoft\EdgeWebView\Application` 存在）。
   如果目标机器可能没装、又要离线装：Tauri 的 `offlineInstaller` 会把 WebView2 打进去，
   安装包直接 **+100MB 左右**，这一条立刻不成立。只能用 `downloadBootstrapper`（要求联网）
   或 `embedBootstrapper`（+1.8MB，联网依赖仍在）。
3. **Win7 直接排除 Tauri**；egui/Slint 不依赖 WebView，Win7 仍可跑（要给 Vista 之前的系统另说）。
4. 本机目前**没装 Rust 工具链**（`cargo`/`rustc` 都不存在），所以现在没有任何实测数据；
   要拿到这两个数的真值，最小代价是先做 egui hello-world（约 30 分钟），
   再决定要不要花两周做 Tauri 的显示调试页 POC。
5. 别忘了体感：程序 90% 的等待在 `adb`/`fastboot` 子进程上，冷启动从 1.5s 降到 0.3s
   用户能感觉到"点了就开"，但**不会让任何一次调试动作变快**。

一句话：**想要这两个数 → egui 路线稳过；Tauri 路线可能过但要看机器和安装方式；
继续 PyQt5 → 永远过不了。**

## 8. Tauri 到底是什么（2026-12-09 补，给没写过前端的视角）

一句话：**Tauri = 拿系统自带的浏览器内核当界面、用 Rust 写后端的桌面框架**，
可以理解成 Electron 的"极简版"。

### 8.1 三层结构

| 层 | 是什么 | 对应到本项目 |
| --- | --- | --- |
| 窗口/WebView | TAO（窗口、菜单、托盘）+ WRY（嵌入式 WebView，Windows 上就是 WebView2 = Edge 内核） | 替代 Qt 的窗口和控件绘制 |
| 前端 | 普通网页：HTML + CSS + JS/TS（Vue/React 或原生都行） | 26 个界面用 HTML/CSS 重写 |
| 后端 | 一个 Rust 程序 | 调 `adb`/`fastboot`、读写 `DisplayTools.json`、算时序/initcode |

前端调后端只有两种动作：`invoke("命令名", 参数)` → 返回 JSON；后端 `emit("事件", 数据)`
→ 前端订阅（日志流式刷新、进度条就走这个）。

### 8.2 一段最小代码长这样

```rust
// src-tauri/src/main.rs
#[tauri::command]
fn list_devices() -> Result<Vec<String>, String> {
    let out = std::process::Command::new("adb").args(["devices"]).output()
        .map_err(|e| e.to_string())?;
    Ok(String::from_utf8_lossy(&out.stdout).lines()
        .skip(1).filter(|l| !l.trim().is_empty())
        .map(|l| l.split('\t').next().unwrap_or("").to_string())
        .collect())
}
```

```js
// 前端
const devices = await window.__TAURI__.core.invoke("list_devices");
```

打包：`tauri build` → NSIS 安装包（exe）或 MSI，前端资源、Rust 二进制、图标一起进去。

### 8.3 和 Electron / Qt 的差别

| | Electron | Tauri | PyQt5（现在） |
| --- | --- | --- | --- |
| 界面内核 | 自带 Chromium | 用系统 WebView2 | Qt 自绘/原生控件 |
| 安装包 | 80~150 MB | 2~5 MB（不含 WebView2） | 23 MB |
| 冷启动 | 800ms~2s | 300~700 ms | 1.3~2.0 s |
| 语言 | JS/TS + Node | 前端 JS/TS + 后端 Rust | Python |
| 依赖系统组件 | 无 | **WebView2**（Win10 1803+/Win11 自带） | 无 |
| GPL 问题 | 无 | 无（MIT/Apache） | PyQt5 是 GPLv3/商业 |

### 8.4 对本项目的实际代价

- **UI 全部用 HTML/CSS 重写**：表格要 JS 表格库或自建虚拟滚动；中文/150% 缩放靠 CSS，通常没问题；
  桌面端的原生菜单、文件对话框、托盘靠 Tauri 插件提供。
- **构建链变重**：需要 Rust + Node 两套工具链，CI 首次编译几分钟（比 PyInstaller 慢）。
- **WebView2 是硬依赖**：Win7 不行；离线安装要么联网引导，要么把 WebView2 打进去（+100MB）。
- 好处：没有 Python 运行时、没有 GPL、体积和启动都达标、前端生态成熟（图表、富文本、动画）。

> 注意：`CXX-Qt`（Rust 逻辑 + Qt 界面）**不是** Tauri，它仍然要带 Qt 运行时，
> 体积优势消失，文档 §3 已列为"低适合度"。

### 8.5 Windows 10 能不能正常用（2026-12-09 实测）

**能。Win10 是 Tauri 的主线目标，不是"勉强支持"。**

官方前置条件（Tauri v2 Prerequisites / Windows Installer 文档）：

- 开发/打包机器：**Windows 7 及以上**；MSVC 工具链 + Rust + Node（MSI 打包还需要 VBSCRIPT 可选功能，Win10 默认开启）；
- 用户机器：**只需要 WebView2 运行时**，不需要 Python / Rust / Node / .NET。

本机实测（就是这台开发机）：

```text
Microsoft Windows 10 企业版 build 19045 (22H2)
WebView2 = 158.0.4370.61
Edge     = 158.0.4370.61
```

即：Win10 22H2 + 已装 WebView2，Tauri 打包出来的 exe 可以直接跑。
Win10 上 WebView2 通常随 Edge（Chromium）一起装好，1803 之后随系统更新分发。

需要留意的三种"不通常"：

| 情况 | 表现 | 处理 |
| --- | --- | --- |
| 老镜像/精简系统没装 WebView2 | 启动即报"缺少 WebView2" | 安装包用 `embedBootstrapper`（+1.8MB，需联网下载）或 `offlineInstaller`（+~100MB 离线） |
| 公司策略禁用 WebView2 / EdgeUpdate | 同上，且不能联网补装 | 只能走离线安装包，或改用 egui/Slint 路线 |
| Win7 机器 | 属于"能跑但已停止更新"：微软不再为 Win7 发新版 Edge/WebView2 | 不要指望；要覆盖 Win7 只能选 egui/Slint |

给同事机器做预检的一行命令（有输出且版本号 ≥ 90 就能跑）：

```powershell
(Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}').pv
```

## 9. 整个软件用 Rust 重写行不行（2026-12-09，含 egui POC 实测）

**技术上行，工程上不划算。** 这一节把"整个软件"拆成四块分别判断，
数据来自 `EGUI_POC_MEASUREMENT_ANALYSIS.md` 的实测。

### 9.1 四块分别看

| 块 | 现状 | Rust 可行性 | 风险 |
| --- | --- | --- | --- |
| **UI**（26 个 QWidget/QDialog、10 个常用工具模块、QSS 主题） | PyQt5 5.15 | 能做，但**要全部重画**：egui 没有原生表格/树/富文本；Tauri 要写 HTML/CSS | **高**（占 60~70% 工作量） |
| **业务逻辑**（时序/带宽计算、DSI 字节校验、initcode 编解码、XML 规则） | 纯 Python、算得快、单次毫秒级 | 容易，且有现成单测可对照 | 低 |
| **外部进程**（adb / fastboot / scrcpy、QProcess、超时与取消） | subprocess + 线程 | `std::process` + tokio 都能做，但要重写全部超时/停止语义 | 中 |
| **分发**（单文件 exe、自更新、单实例、崩溃日志） | PyInstaller onefile + 自替换 | Rust 侧要自己写更新器（或用 tauri-plugin-updater） | 中高（POC 里已发现有安全策略会拦非白名单路径的新 exe） |

### 9.2 三条重写路线（实测/预期）

| 路线 | 体积 | 启动 | UI 工作量 | 适合度 |
| --- | --- | --- | --- | --- |
| **egui / iced** | **实测 3.18 MB** | **实测 0.39~0.69s（中位 0.44s）** | 表格/中文/DPI 全自建，26 屏 | 体积达标、启动擦线；UI 最费工 |
| **Tauri 2** | 预期 2~5 MB（依赖系统 WebView2） | 预期 0.5~0.8s（要再加 WebView2 进程） | HTML/CSS 重写，前端生态成熟 | 启动大概率不达标；但 UI 开发效率最高 |
| **Slint** | 预期 4~8 MB | 预期 0.2~0.4s | 声明式，表格控件要自己写 | 折中 |

### 9.3 工作量（按 v3.2.48 的 15.4k 行、26 屏、402 项自测重估）

- 逻辑层移植：**0.5~1 人月**（低风险，可先做）；
- UI 重写：**1~1.5 人月**（用 egui 自建表格会更久；Tauri 前端快一些但要处理中文字体/缩放）；
- 测试迁移 + 真机回归：**0.5 人月**；
- 分发/更新器重写 + 企业环境适配：**0.3~0.5 人月**；
- 合计 **全职 2~3.5 人月**；业余（每天 1~2 小时）**8~14 个月**，期间主线停更或双轨维护。

### 9.4 要接受的三件事

1. **启动目标并不稳**：egui 实测中位 0.44s，写死 400ms 会翻车；Tauri 更慢。
2. **部署路径有策略风险**：POC 编译出的 exe 在 `D:\00_project\...` 下启动被系统拦
   （`操作被使用者取消`），复制到 `%TEMP%` 就能跑 —— 企业安全策略会挑路径/签名，
   这会比"语言选型"更早卡住分发。
3. **功能空窗**：重写期间新需求只能进 Python 版，或者两套并行改。

### 9.5 如果一定要做，建议的增量路径

1. **第 1 步（1~2 天）**：Rust sidecar（CLI）先搬 1 个纯算法（时序/带宽计算），
   Python 用 subprocess 调它，跑通 `run_checks.py` 的计时/时序断言 —— 验证"Rust 能不能被现有测试认"。
2. **第 2 步（1~2 周）**：用 egui 重做「显示调试」一页（最复杂的一页），
   对比启动/体积/中文/150% 缩放/真机调用，同时把该页的交互写进 POC 结论。
3. **第 3 步（决定点）**：拿第 2 步的结果对照本文件 §6 的验收线，达标才继续，
   否则停在 sidecar 形态（收益已拿到：核心算法 Rust 化，UI 不动）。

### 9.6 一句话

**能重写，但只有两种理由值得：摆脱 PyQt5 的 GPL / 必须要一个没有 Python 的分发形态。**
只为"启动快一点、体积小一点"去做全量重写，投入 2~3.5 人月换 1.3 秒 → 0.4 秒，
不如先做启动缓存/onedir，或者只把重计算搬成 Rust sidecar。

> **决定（2026-12-09，用户）**：**维持 Python + PyQt5，Rust 方向暂时挂起。**
> 依据：`EGUI_POC_MEASUREMENT_ANALYSIS.md`（体积达标、启动 0.44s 不稳过 400ms）与
> `RUST_SIDECAR_POC_ANALYSIS.md`（算法 24 倍快但只值 1.8µs，sidecar 调用反而 51.7ms，
> 批量也被进程开销吃掉）。
>
> **重启条件（用户定）**：等 `DisplayTools.exe` 长到一定体积再启动 Rust 评估——
> 暂定阈值 **40 MB**（当前 v3.2.48 = 23.0 MB，还有约 17 MB 余量；阈值可随时调）。
> 达到阈值时的正确起手式是 §9.5 第 2 步（egui 单页 POC 实测启动/体积/中文/缩放），
> **不是**直接全量重写。
>
> 工具链（`%USERPROFILE%\.cargo`、`%USERPROFILE%\.mingw64`）与
> `_analysis_artifacts/egui_poc`、`_analysis_artifacts/rust_sidecar` 暂不清理，留作复现。
