"""读取 MIPI CLK计算表 的完整标签与数值（B 列标签 + 值），不猜单元格含义。"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from openpyxl import load_workbook

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
XLSX = os.path.join(ROOT, "t820-lcm-porch.xlsx")

wb = load_workbook(XLSX, data_only=False)
ws = wb["MIPI CLK计算表"]

print("=== 全表（公式模式，A1:H15）===")
for row in ws.iter_rows(min_row=1, max_row=15, min_col=1, max_col=8):
    cells = []
    for c in row:
        if c.value is not None:
            cells.append("{}={!r}".format(c.coordinate, c.value))
    if cells:
        print("  " + "  ".join(cells))

print()
print("=== 全表（缓存值模式 data_only=True）===")
try:
    wb2 = load_workbook(XLSX, data_only=True)
    ws2 = wb2["MIPI CLK计算表"]
    for row in ws2.iter_rows(min_row=1, max_row=15, min_col=1, max_col=8):
        cells = []
        for c in row:
            if c.value is not None:
                cells.append("{}={!r}".format(c.coordinate, c.value))
        if cells:
            print("  " + "  ".join(cells))
except Exception as exc:
    print("  读缓存值失败:", exc)
