"""读取 t820-lcm-porch.xlsx 里 mipiclk / 时钟相关单元格的公式。

按 skill 要求：脚本放工作区，用相对路径（os.path.dirname(__file__)）。
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

try:
    from openpyxl import load_workbook
except ImportError:
    sys.exit("openpyxl 不可用")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)          # _analysis_artifacts/ 的上一级 = 仓库根
XLSX = os.path.join(ROOT, "t820-lcm-porch.xlsx")

if not os.path.exists(XLSX):
    sys.exit("找不到 {}".format(XLSX))

wb = load_workbook(XLSX, data_only=False)
print("工作表:", wb.sheetnames)

KEYS = ("mipi", "clk", "clock", "lane", "byte", "bps", "hz", "freq")

for ws in wb.worksheets:
    print("\n=== sheet: {}  ({}) ===".format(ws.title, ws.dimensions))
    for row in ws.iter_rows():
        for cell in row:
            v = cell.value
            if v is None:
                continue
            text = str(v)
            # 只打公式单元格 + 命中关键词的单元格
            is_formula = text.startswith("=")
            hit = any(k in text.lower() for k in KEYS)
            if is_formula or hit:
                coord = cell.coordinate
                print("  {:>6} | {}".format(coord, text[:160]))
