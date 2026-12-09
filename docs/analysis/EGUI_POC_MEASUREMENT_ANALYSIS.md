# egui hello-world 实测：冷启动与体积（2026-12-09）

对象：本机（Win10 22H2 19045，D 盘 NVMe）
目的：把 `RUST_REWRITE_FEASIBILITY_ANALYSIS.md` 里"冷启动 < 400ms / 安装包 < 10MB"的**估算**
换成这台机器上的**实测**，再决定要不要做 Tauri 页面 POC。

产物：`_analysis_artifacts/egui_poc/`（Cargo 工程 + 测量脚本）

---

## 1. 环境与安装过程（有坑，记下来）

| 项 | 结果 |
| --- | --- |
| Rust 工具链 | `rustc 1.100.1` / `cargo 1.100.1`，`stable-x86_64-pc-windows-gnu`（minimal） |
| 下载源 | 官方 `static.rust-lang.org` **被代理拦截**（TLS 握手失败），改用 USTC 镜像 |
| 镜像 | `RUSTUP_DIST_SERVER=https://mirrors.ustc.edu.cn/rust-static`，安装耗时 **19s** |
| crates 源 | `index.crates.io` 200、`static.crates.io` 200（可用）；`crates.io` 主页 403，不影响 cargo |
| 直接联网 | 全部超时；必须走 `http://10.71.252.38:3128` |
| MSVC | 本机**没有** VS C++ 工具（`vswhere` 查不到 VC 组件），所以用 GNU 目标 |
| GNU 链接器 | rustup 自带的 `self-contained\dlltool.exe` **不能用**（CreateProcess 失败），
  另装 MinGW-w64（WinLibs gcc 16.2.0，263MB zip）到 `%USERPROFILE%\.mingw64` 才编译通过 |

编译：`cargo build --release`，release profile 用
`lto = true / codegen-units = 1 / panic = "abort" / strip = true / opt-level = "s"`。

## 2. 实测结果

### 2.1 体积

| 产物 | 大小 | 目标 <10MB |
| --- | --- | --- |
| `egui_hello.exe`（含中文雅黑加载代码、含 egui 全部依赖） | **3.18 MB**（3,331,072 B） | ✅ 大幅达标 |

### 2.2 启动（同一测量脚本、同一台机器）

测量方法：把 exe 复制到新路径（规避同名页缓存），计时"进程创建 → 主窗口句柄出现"，
5ms 轮询；每次测完杀进程，间隔 1.2s。

| 程序 | 大小 | 窗口出现（n） | 备注 |
| --- | --- | --- | --- |
| **egui hello（带中文雅黑加载）** | 3.18 MB | min **386** / 中位 **439** / max **689** ms（n=5） | 首次运行最慢 |
| egui hello（`EGUI_NO_FONT=1`，不加载雅黑） | 3.18 MB | 373 / 515 / 646 ms（n=3） | 与带字体差异落在噪声内 |
| **DisplayTools v3.2.48（PyQt5 单文件）** | 21.94 MB | **1610 / 1822** ms（n=2，另 1 次因单实例检测超时） | 与文档写的 1.3~2.0s 一致 |

### 2.3 结论对照

| 指标 | 文档估算 | 本机实测 | 判定 |
| --- | --- | --- | --- |
| 安装包 < 10MB | 3~6 MB（egui） | **3.18 MB** | ✅ 明确达标 |
| 冷启动 < 400ms | 50~200 ms（egui） | **386~689 ms，中位 439 ms** | ⚠️ **没达标**：只有最快一次 386ms 擦线 |

## 3. 为什么比"50~200ms"慢，以及这个数能不能改善

1. **测量口径保守**：我们的计时包含 exe 复制后的首次执行（企业杀软对新文件有一次扫描），
   真实部署是"装一次、之后启动"，大概率比 439ms 低。
2. **每次都是新文件**：复制到新路径会触发 Defender 首次扫描；这一点在 3 次 no-font 运行里
   波动（373~646ms）也能看出来。
3. **GL 上下文 + 窗口创建**占了大头，不是逻辑代码：程序启动时还要建 OpenGL 上下文、
   加载字体、初始化 winit 事件循环。
4. 本次没做"重启后第一次启动"的真正冷启动，也没用 ETW/`Application Startup` 事件做精确归因，
   所以 **400ms 这条线：在本机属于"接近但不稳"**。

## 4. 对决策的意义

- **体积目标**：egui 路线已经实测达标（3.18MB），Tauri 只会更小（2~5MB），这条不用再纠结。
- **启动目标**：egui 在本机是 0.39~0.69s，介于"明显快于现在（1.6~1.8s）"和"达不到 400ms 硬指标"之间；
  如果要写死 400ms 作为验收线，需要：
  a) 测"已安装路径 + 重启后首次"的真冷启动；
  b) 换成 `opt-level="z"`/更少依赖的窗口（egui 的 winit 初始化占固定成本，改善空间有限）；
  c) 或者接受 450~500ms 的量级。
- **对 Tauri**：egui 已经把"WebView 之外的固定成本"探到 ~0.4s，Tauri 还要再加 WebView2 进程启动，
  **Tauri 想稳过 400ms 的概率不高**；体积则稳过 10MB。
- 结论：**体积没问题，启动目标"接近但未达标"**；如果 400ms 是硬指标，建议把验收改成
  "已安装后二次启动 < 300ms / 首次启动 < 600ms"，否则就该重新考虑是否值得为 Rust 重写付 2 人月。

## 5. 复现方法

```powershell
$env:Path = "$env:USERPROFILE\.mingw64\mingw64\bin;$env:USERPROFILE\.cargo\bin;$env:Path"
Set-Location _analysis_artifacts\egui_poc
cargo build --release
powershell -NoProfile -ExecutionPolicy Bypass -File .\measure_start.ps1 -Exe 'target\release\egui_hello.exe' -Runs 5
# 对比当前版本：
powershell -NoProfile -ExecutionPolicy Bypass -File .\measure_start.ps1 -Exe '..\..\bsp_tools\dist\DisplayTools.exe' -Runs 3
```

## 6. 本次没做 / 待办

- 没测"重启后真冷启动"（需要重启机器，或 `EmptyStandbyList` 工具）；
- 没测 Tauri（Rust 侧要 MSVC 工具链，本机没装；WebView2 进程成本需要单独量）；
- `measure_start.ps1` 的 `-NoCopy`（同路径重复启动）分支本次没跑通（脚本早先版本会误删 exe，已修，
  但没再复测），下次补上"已安装路径的二次启动"数据。
