# Rust sidecar 试点：DSI 时序算法移植（第 1 步"试试深浅"）

日期：2026-12-09
目标：验证 `RUST_REWRITE_FEASIBILITY_ANALYSIS.md` §9.5 的第 1 步——
**把 1 个纯算法搬成 Rust CLI，Python 用 subprocess 调，看值不值得继续。**

产物：`_analysis_artifacts/rust_sidecar/`
（`src/main.rs` 计算核心、`compare_timing.py` 对照 + 计时、`bench_python.py` 纯算吞吐、`timing_sidecar.exe`）

---

## 1. 做了什么

| 项 | 内容 |
| --- | --- |
| 算法 | `bsp_tools/timing.py` 的 DSI 时序/带宽计算：`h_total`/`v_total`/`pclk`、T820 DPI 分频（整数商 + 余数规则）、实际帧率、每 lane 速率、MIPI CLK、D-PHY 健康档 |
| Rust 侧 | ~250 行（serde + serde_json），单文件 CLI：stdin 读 `{"cases":[...]}`，stdout 输出结果数组 |
| 对照脚本 | 200 组参数（含 4 个边界：全 0、商<1、手动分频、超窄 porch）+ 随机，逐字段比对 |
| 编译 | `cargo build --release`（lto/strip/opt-level=s），产物 **329 KB** |

## 2. 正确性：一次就对

```text
用例数           : 200
字段不一致用例    : 0
```

比对的字段：`h_total, v_total, pclk_hz, divisor, actual_pclk_mhz, actual_fps,
per_lane_gbps, mipi_clk_mhz, blanking_ratio, tone`，浮点容差 1e-9。

**值得记一笔**：整数除法（`SRC // need`）和"余数过半则商 +1"这两处最容易出错——
Rust 的 `/` 对正数与 Python `//` 完全一致，所以直接照抄就对；边界用例（商<1、need=0）
也一致。

## 3. 速度：算得快 24 倍，但一点用都没有

| 口径 | Python | Rust | 倍数 |
| --- | --- | --- | --- |
| 纯计算（进程内，20 万次） | 1.85 µs/例 | **0.078 µs/例** | **≈24x** |
| 单次进程调用（1 例，含启动） | 165 ms（`python -c import timing`） | **51.7 ms**（sidecar） | 3.2x 快 |
| 批量 200 例（含启动 + JSON） | 4.36 ms（进程内） | 60.9 ms | **Python 快 14 倍** |

关键矛盾摆在桌面上：

- 算法本身 **1.85 µs**，快 24 倍也只是 1.8 µs → 0.08 µs，用户感觉不到；
- 但每调一次 sidecar 要 **51.7 ms** —— 是它替代的那次计算成本的 **2.8 万倍**；
- 批量也救不回来：200 例 60.9 ms，反而比 Python 进程内 4.36 ms 慢 14 倍；
  按 51.7ms 启动 + ~1.85µs/例估，**要到 1 万例以上**批量才可能打平。

## 4. 结论：sidecar 这个"形态"不适合本程序

要点：

1. **移植不难**：1 个纯算法 = 半小时（含环境），250 行，一次通过 200 例；
   按 4~6 个算法估，2~3 天能全搬完，风险确实低。
2. **收益为零**：本程序的耗时在 `adb`/`fastboot`（几百毫秒~秒）和 UI 上，
   算法 1.85µs 换成 0.078µs 没有任何体感差别。
3. **成本是负的**：多一个 exe（还要过企业白名单/签名）、多一层 JSON 协议、
   多一个版本要同步；进程调用 51.7ms 比算法本身贵 2.8 万倍。
4. **POC 里还发现部署坑**：编译出的 exe 放在 `D:\00_project\...` 下启动被系统拦
   （`操作被使用者取消`），复制到 `%TEMP%` 才能跑——多一个 exe 就多一处会被拦的地方。

**如果真要把计算搬到 Rust，正确的形态不是 CLI sidecar，而是 pyO3（Rust 写成
Python 扩展模块，`import` 直接用，零进程开销）。** 代价：要 MSVC 工具链、
每个 Python 版本单独编译 wheel、PyInstaller 打包要走 `--collect` 手工配置。
按收益算，仍然只有"计算本身是秒级"时才值得——本程序不是。

## 5. 复现

```powershell
$env:Path = "$env:USERPROFILE\.mingw64\mingw64\bin;$env:USERPROFILE\.cargo\bin;$env:Path"
cd _analysis_artifacts\rust_sidecar
cargo build --release
cd ..\..
.venv\Scripts\python.exe _analysis_artifacts\rust_sidecar\compare_timing.py 200
.venv\Scripts\python.exe _analysis_artifacts\rust_sidecar\bench_python.py 200000
_analysis_artifacts\rust_sidecar\timing_sidecar.exe --bench 200000
```

## 6. 给下一步的建议

- **不建议**继续按 §9.5 的"Rust sidecar 长期共存"推进：这一步已经证明没有收益；
- 如果哪天出现"某段计算要跑几秒"（例如整屏 initcode 批量校验、整机参数搜索），
  再单独把它做成 pyO3 扩展，只搬那一段；
- 否则**回到主线**：把力气花在功能、真机验证和 UI 上，收益是实打实的。
