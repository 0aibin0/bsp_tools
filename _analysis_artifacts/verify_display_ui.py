"""验证显示调试：读取回调填框 + 可支持刷新率按钮 + 节点项已删。"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bsp_tools"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PyQt5.QtWidgets import QApplication

import theme
from mainwindow import MainWindow
import tools_display as td

FAILED = []


def check(label, ok, detail=""):
    print("  {}  {}{}".format("PASS" if ok else "FAIL", label,
                              "" if ok else "  ← {}".format(detail)))
    if not ok:
        FAILED.append(label)


app = QApplication([])
app.setFont(theme.app_font())
app.setStyleSheet(theme.build_stylesheet())
w = MainWindow()
w.show()
for _ in range(4):
    app.processEvents()

sec = w.pages["tools"].sections["display"]

print("=== 1. PANEL_QUERIES 已删两条节点 ===")
names = [n for n, _c in td.PANEL_QUERIES]
check("「背光节点」已删", "背光节点" not in names, str(names))
check("「DSI 节点」已删", "DSI 节点" not in names, str(names))
check("其余 4 条还在", len(names) == 4, str(names))

print()
print("=== 2. 可支持刷新率按钮 ===")
check("有 read_display_modes 方法", callable(getattr(sec, "read_display_modes", None)))
btns = sec.findChildren(type(sec.res_combo.parent())) if False else []
# 直接找按钮文本
from PyQt5.QtWidgets import QPushButton
found = None
for b in sec.findChildren(QPushButton):
    if b.text() == "可支持刷新率":
        found = b
        break
check("界面上有「可支持刷新率」按钮", found is not None)
if found is not None:
    tip = found.toolTip()
    check("tooltip 带 displayModes 命令", "displayModes" in tip, tip[:60])
    # 点击是否排到正确命令（不真跑，直接看方法体）
    import inspect
    body = inspect.getsource(sec.read_display_modes)
    check("命令是 dumpsys SurfaceFlinger | grep -A8",
          'grep -A8 "displayModes"' in body, body[:120])

print()
print("=== 3. 读取回调能填框 ===")
# 分辨率
sec._on_wm_size(0, "Physical size: 1080x2400\nOverride size: 1220x2712")
check("wm size → 分辨率框（Override 优先）",
      sec.res_combo.currentText() == "1220x2712", sec.res_combo.currentText())
sec._on_wm_size(0, "Physical size: 1080x2400")
check("wm size → 分辨率框（只有 Physical）",
      sec.res_combo.currentText() == "1080x2400", sec.res_combo.currentText())

# 密度
sec._on_density(0, "Physical density: 320\nOverride density: 240")
check("wm density → 密度框（Override 优先）",
      sec.density_combo.currentText() == "240", sec.density_combo.currentText())
sec._on_density(0, "Physical density: 440")
check("wm density → 密度框（只有 Physical）",
      sec.density_combo.currentText() == "440", sec.density_combo.currentText())
sec._on_density(0, "no device")
check("密度无匹配时不乱填",
      sec.density_combo.currentText() == "440", sec.density_combo.currentText())

# 刷新率
sec._on_refresh_rate(0, "fps=90.0")
check("fps=90.0 → 刷新率框 90",
      sec.fps_combo.currentText() == "90", sec.fps_combo.currentText())
sec._on_refresh_rate(0, "fps=120")
check("fps=120 → 刷新率框 120",
      sec.fps_combo.currentText() == "120", sec.fps_combo.currentText())
sec._on_refresh_rate(0, "fps=59.94")
check("fps=59.94 → 保留小数",
      sec.fps_combo.currentText() == "59.94", sec.fps_combo.currentText())
sec._on_refresh_rate(0, "")
check("空输出不乱填",
      sec.fps_combo.currentText() == "59.94", sec.fps_combo.currentText())

print()
print("=== 4. 三个 read 方法都接了回调 ===")
import inspect
for mname, cb in (("read_resolution", "_on_wm_size"),
                  ("read_density", "_on_density"),
                  ("read_refresh_rate", "_on_refresh_rate")):
    src = inspect.getsource(getattr(sec, mname))
    check("{} 接了 {}".format(mname, cb), "on_result=self." + cb in src,
          src[:150])

w.pages["tools"].stop_background()
w.close()
print()
if FAILED:
    print("失败 {} 项: {}".format(len(FAILED), FAILED))
    sys.exit(1)
print("全部通过")
