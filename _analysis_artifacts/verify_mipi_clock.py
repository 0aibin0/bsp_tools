"""验证 MIPI 时钟两种口径的计算正确性。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bsp_tools"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from timing import Timing, DSI_EFFICIENCY

t = Timing(width=1080, height=2400, fps=60, hfp=40, hbp=40, hsw=10,
           vfp=20, vbp=20, vsw=4, bpp=24, lanes=4, dpi_source=384000000)

print("=== 基本量 ===")
print("  h_total  =", t.h_total)
print("  v_total  =", t.v_total)
print("  需求 pclk = %.2f MHz" % (t.pclk_hz / 1e6))
print("  实际 pclk = %.2f MHz (divisor=%d)" % (t.actual_pclk_hz / 1e6, t.divisor))
print("  每lane需求 = %.4f Gbps" % (t.per_lane_required_bps / 1e9))

print()
print("=== MIPI 两种口径 ===")
bit = t.mipi_bit_clock_bps
byte = t.mipi_byte_clock_hz
print("  MIPI 位时钟   = %.4f Gbps/lane  (%d bps)" % (bit / 1e9, bit))
print("  MIPI byte clk = %.2f MHz" % (byte / 1e6))

# 断言 1：位时钟 == 每 lane 需求
assert abs(bit - t.per_lane_required_bps) < 1, "位时钟应等于每lane需求"

# 断言 2：byte × 8 == bit
assert abs(byte * 8 - bit) < 1, "byte clock × 8 应等于位时钟"

# 断言 3：与手工公式一致
expect_bit = t.actual_pclk_hz * t.bpp / DSI_EFFICIENCY / t.lanes
assert abs(expect_bit - bit) < 1, (expect_bit, bit)

print()
print("  校验: 位时钟 == 每lane需求          OK")
print("  校验: byte clock × 8 == 位时钟      OK")
print("  校验: 与手工公式一致                OK")

print()
print("=== rows() 条目 ===")
rows = t.rows()
print("  共 %d 项" % len(rows))
for name, value, _note in rows:
    print("    %-16s %s" % (name, value))

assert len(rows) == 10, "应为 10 项（8 项原结果 + MIPI 两种口径），实际 %d" % len(rows)
names = [r[0] for r in rows]
assert "MIPI 位时钟" in names, names
assert "MIPI byte clock" in names, names

print()
print("=== 多组参数抽查 ===")
cases = [
    ("1080x2400@60 4lane 24bpp", dict(width=1080, height=2400, fps=60,
                                      bpp=24, lanes=4)),
    ("720x1600@90 2lane 24bpp", dict(width=720, height=1600, fps=90,
                                     bpp=24, lanes=2)),
    ("1080x2400@120 4lane DSC8bpp", dict(width=1080, height=2400, fps=120,
                                         bpp=8, lanes=4)),
]
for label, kw in cases:
    x = Timing(hfp=40, hbp=40, hsw=10, vfp=20, vbp=20, vsw=4,
               dpi_source=384000000, **kw)
    print("  %-30s bit=%6.3f Gbps/lane  byte=%7.2f MHz  每lane=%6.3f"
          % (label, x.mipi_bit_clock_bps / 1e9, x.mipi_byte_clock_hz / 1e6,
             x.per_lane_required_bps / 1e9))
    # 不变量必须在所有参数下成立
    assert abs(x.mipi_byte_clock_hz * 8 - x.mipi_bit_clock_bps) < 1

print()
print("全部通过")
