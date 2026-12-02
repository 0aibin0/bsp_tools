"""验证：显示查询竖排 + power-key 挪侧边栏 + 电源图标开口方向。"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bsp_tools"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PyQt5.QtWidgets import QApplication, QPushButton

import theme
from mainwindow import MainWindow
import tools_display as td

FAILED = []


def check(label, ok, detail=""):
    print("  {}  {}{}".format("PASS" if ok else "FAIL", label,
                              "" if ok else "  <- {}".format(detail)))
    if not ok:
        FAILED.append(label)


app = QApplication([])
app.setFont(theme.app_font())
app.setStyleSheet(theme.build_stylesheet())
w = MainWindow()
w.show()
# 配置里 last_page=transform，启动时 tools 页不可见 → 不切过去的话
# display 分区的几何永远是 0（量竖排必须先让它真正显示）
w.nav.select("tools")
for _ in range(4):
    app.processEvents()

print("=== 1. PANEL_QUERIES 只剩三条 ===")
names = [n for n, _c in td.PANEL_QUERIES]
check("共 3 条", len(names) == 3, str(names))
check("「显示相关属性」已删", "显示相关属性" not in names, str(names))
check("「背光节点」已删", "背光节点" not in names, str(names))
check("「DSI 节点」已删", "DSI 节点" not in names, str(names))
check("剩下三条是显示信息/SurfaceFlinger/分辨率密度",
      names == ["显示信息", "SurfaceFlinger", "分辨率/密度"], str(names))

print()
print("=== 2. 三条按钮竖排（同一列、逐行下移）===")
# display 分区在 QStackedWidget 里，不先 show 它几何就没布局（y 全是 0）
w.pages["tools"].show_section("display")
w.layout().activate()
for _ in range(6):
    app.processEvents()
sec = w.pages["tools"].sections["display"]
btns = [b for b in sec.findChildren(QPushButton)
        if b.text() in ("显示信息", "SurfaceFlinger", "分辨率/密度")]
check("找到 3 个查询按钮", len(btns) == 3,
      str([(b.text(), b.x(), b.y()) for b in btns]))
if len(btns) == 3:
    xs = {b.x() for b in btns}
    ys = [b.y() for b in sorted(btns, key=lambda b: b.y())]
    check("三条左对齐（同一 x）", len(xs) == 1, str(xs))
    check("三条纵向下移（y 严格递增）",
          all(ys[i] < ys[i + 1] for i in range(len(ys) - 1)), str(ys))
    # 每行只有一条：相邻按钮的水平区间不重叠（竖排的实质）
    sorted_b = sorted(btns, key=lambda b: b.y())
    overlap = any(sorted_b[i].x() < sorted_b[i + 1].x() + sorted_b[i + 1].width()
                  and sorted_b[i + 1].x() < sorted_b[i].x() + sorted_b[i].width()
                  and sorted_b[i].y() == sorted_b[i + 1].y()
                  for i in range(len(sorted_b) - 1))
    check("没有两条挤在同一行", not overlap)

print()
print("=== 3. power-key 已从 func 卡移走、进了侧边栏 ===")
shell = w.pages["shell"]
check("func 卡不再有 func_power", not hasattr(shell, "func_power"))
check("ShellToolsPage 不再有 on_power",
      not hasattr(type(shell), "on_power"))
for name in ("func_screencap", "func_rec_start", "func_rec_stop"):
    check("func 卡保留 {}".format(name), hasattr(shell, name))

nav = w.nav
nav_texts = [b.text() for b in nav.findChildren(QPushButton) if b.isVisible()]
check("侧边栏有「电源键」", "电源键" in nav_texts, str(nav_texts))

import inspect
src = inspect.getsource(w.on_quick_action)
check("on_quick_action 接了 power → keyevent 26",
      '"power": ("adb shell input keyevent 26"' in src, src[:400])
check("help 文本已更新（不再说 func 有电源键）",
      "电源键、截图" not in inspect.getsource(w.show_help)
      if hasattr(w, "show_help") else True)

print()
print("=== 4. 电源图标：开口必须在 12 点方向（像素采样）===")
check("ICONS 注册了 power", "power" in theme.ICONS)
qi = theme.icon("power", size=48)
img = qi.pixmap(48, 48).toImage()


def ink(x, y):
    """该点有没有画上（透明背景 → alpha 0 表示没画）。"""
    return img.pixelColor(x, y).alpha() > 40


# 圆心 (24,24)，半径约 21.1（rect 2.9..45.1），弧带 ±0.85：
# 左右极点在 x=2.9 / 45.1，采样取 3 和 45（落在带内）
top_gap = ink(32, 5)        # 12 点偏右：开口处应无圆弧
bottom = ink(32, 43)        # 6 点偏右：应有圆弧
left = ink(3, 24)           # 9 点：应有圆弧
right = ink(45, 24)         # 3 点：应有圆弧
line_top = ink(24, 6)       # 竖线应从顶部开口插进来
print("    采样: top_gap={} bottom={} left={} right={} line_top={}".format(
    top_gap, bottom, left, right, line_top))
check("12 点方向是开口（无圆弧）", not top_gap, "top_gap 有笔画=开口不在顶部")
check("6 点方向有圆弧", bottom)
check("9 点方向有圆弧", left)
check("3 点方向有圆弧", right)
check("竖线从顶部开口插入", line_top)

w.pages["tools"].stop_background()
w.close()
print()
if FAILED:
    print("失败 {} 项: {}".format(len(FAILED), FAILED))
    sys.exit(1)
print("全部通过")
