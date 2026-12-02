"""用 t820-lcm-porch.xlsx 的算例参数跑 timing.py，对比表格 H11 / F11。

表格算例：1200x1920@60, hfp40 hbp40 hsw20 vfp62 vbp12 vsw8, 4lane, 24bpp,
SPRDFB_DPI_CLOCK_SRC=384MHz → 表格 mipi clk (M) = 1280
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bsp_tools"))

from timing import Timing, DSI_EFFICIENCY

# 表格标签 → 参数
t = Timing(width=1200, height=1920, fps=60,
           hfp=40, hbp=40, hsw=20, vfp=62, vbp=12, vsw=8,
           bpp=24, lanes=4, dpi_source=384000000)

print("=== 表格算例 vs timing.py ===")
print("  表格 Dpi_need_clk (F4) = 156156000")
print("  代码 需求 pclk         = {}".format(t.pclk_hz))
assert t.pclk_hz == 156156000, t.pclk_hz

print("  表格 dividor (F5) = 2    代码 divisor = {}".format(t.divisor))
assert t.divisor == 2, t.divisor

print("  表格 实际pclk(B15/F5) = 192000000   代码 actual = {}".format(
    t.actual_pclk_hz))
assert t.actual_pclk_hz == 192000000, t.actual_pclk_hz

# 表格 H11 = (B15/F5)*3*8/0.9/B13
table_h11 = (384000000 / 2) * 3 * 8 / 0.9 / 4
print("\n  表格 H11 = {}".format(table_h11))
print("  表格 F11 mipi clk (M) = INT(H11/1e6) = {}".format(int(table_h11 / 1e6)))

# 我的实现
bit = t.mipi_bit_clock_bps
print("\n  代码 mipi_bit_clock_bps = {}".format(bit))
print("  代码 mipi_byte_clock_hz  = {}".format(t.mipi_byte_clock_hz))
print("  代码 per_lane_required   = {}".format(t.per_lane_required_bps))

print("\n=== 差异定位 ===")
# 表格固定 3*8=24，代码用 bpp
table_as_code = t.actual_pclk_hz * 24 / DSI_EFFICIENCY / t.lanes
print("  代码若用 bpp=24         = {}".format(table_as_code))
print("  表格公式(3*8)           = {}".format(table_h11))
print("  两者差                  = {}".format(abs(table_as_code - table_h11)))

# bpp 不同时
for bpp in (24, 18, 16, 8):
    x = Timing(width=1200, height=1920, fps=60,
               hfp=40, hbp=40, hsw=20, vfp=62, vbp=12, vsw=8,
               bpp=bpp, lanes=4, dpi_source=384000000)
    print("  bpp={:<3} 代码位时钟={:>15.0f} Hz = {:>6.1f} MHz   "
          "(表格固定24bit时恒为 1280 MHz)".format(
              bpp, x.mipi_bit_clock_bps, x.mipi_bit_clock_bps / 1e6))
