# -*- coding: utf-8 -*-
"""Fluent 版「显示调试」页对照稿（仅用于观感对比，不进主程序）。

同一份内容分别用现有 QSS（devtools/capture_ui.py 出图）和
qfluentwidgets 组件（本脚本出图）渲染，1360x840、浅色、150% 缩放下比一眼。

用法（仓库根目录）：

    .venv\\Scripts\\python.exe _analysis_artifacts\\fluent_ui_demo.py [输出png]

注意：
- 必须设 QT_QPA_FONTDIR=C:\\Windows\\Fonts，否则 offscreen 下中文不绘制；
- 这是**静态对照稿**：控件不接业务逻辑，只还原布局与视觉密度。
"""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QFont, QColor, QPalette
from PyQt5.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                             QGridLayout, QLabel, QFrame, QSizePolicy, QSpacerItem)

from qfluentwidgets import (setTheme, Theme, CardWidget, PushButton,
                            PrimaryPushButton, TransparentPushButton, ComboBox,
                            LineEdit, SpinBox, CompactSpinBox, Slider, CheckBox,
                            BodyLabel, CaptionLabel, StrongBodyLabel, SubtitleLabel,
                            FluentIcon as FIF, setThemeColor, IconWidget)

DARK = "#0f1729"
SIDEBAR_W = 180
SUBNAV_W = 150
OUTPUT_W = 250


def card(title):
    """Fluent 卡片：标题 + 内容容器。"""
    box = CardWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(14, 10, 14, 12)
    lay.setSpacing(8)
    head = StrongBodyLabel(title)
    head.setStyleSheet("font-size: 13px;")
    lay.addWidget(head)
    return box, lay


def row(*widgets, spacing=8):
    line = QWidget()
    lay = QHBoxLayout(line)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for w in widgets:
        if isinstance(w, int):
            lay.addSpacing(w)
        elif isinstance(w, str):
            if w == "stretch":
                lay.addStretch(1)
            else:
                lay.addWidget(QLabel(w))
        else:
            lay.addWidget(w)
    return line


def field(label, widget, width=None):
    """单行字段：小标题在左、控件在右，贴近现有页面的密度。"""
    if width:
        widget.setFixedWidth(width)
    cap = CaptionLabel(label)
    cap.setStyleSheet("color: #667085;")
    return row(cap, widget, spacing=6)


def combo(text, width=130):
    c = ComboBox()
    c.addItems([text])
    c.setFixedWidth(width)
    c.setFixedHeight(30)
    return c


def edit(text, width=90):
    e = LineEdit()
    e.setText(text)
    e.setFixedWidth(width)
    return e


def spin(value, width=112, ranges=(0, 9999)):
    s = SpinBox()
    s.setRange(*ranges)
    s.setValue(value)
    s.setFixedWidth(width)
    s.setFixedHeight(30)
    return s


def btn(text, primary=False, icon=None, width=None):
    b = PrimaryPushButton(text) if primary else PushButton(text)
    if icon is not None:
        b.setIcon(icon)
    b.setFixedHeight(30)
    if width:
        b.setFixedWidth(width)
    return b


class Sidebar(QFrame):
    def __init__(self):
        super().__init__()
        self.setFixedWidth(SIDEBAR_W)
        self.setStyleSheet("QFrame{background:%s;}" % DARK)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 14, 12, 12)
        lay.setSpacing(3)

        brand = QHBoxLayout()
        brand.setSpacing(9)
        logo = QLabel()
        logo.setFixedSize(32, 32)
        logo.setAlignment(Qt.AlignCenter)
        logo.setPixmap(FIF.SYNC.icon().pixmap(20, 20))
        logo.setStyleSheet("background:#2f6bff;border-radius:9px;")
        brand.addWidget(logo)
        col = QVBoxLayout()
        col.setSpacing(0)
        t = QLabel("DisplayTools")
        t.setStyleSheet("color:#fff;font-size:14px;font-weight:600;")
        s = QLabel("BSP 调试工具集 · v3.2.46")
        s.setStyleSheet("color:#8fa0bd;font-size:10px;")
        col.addWidget(t)
        col.addWidget(s)
        brand.addLayout(col)
        brand.addStretch(1)
        lay.addLayout(brand)
        lay.addSpacing(12)

        def group(text):
            lab = QLabel(text)
            lab.setStyleSheet("color:#6f7f9c;font-size:10px;padding:6px 4px 2px 4px;")
            lay.addWidget(lab)

        def nav(text, selected=False):
            b = PushButton(text)
            b.setMinimumHeight(34)
            b.setIconSize(QSize(15, 15))
            if selected:
                b.setStyleSheet(
                    "QPushButton{border:none;border-radius:7px;background:#2f6bff;"
                    "color:#fff;text-align:left;padding-left:10px;font-weight:600;}")
            else:
                b.setStyleSheet(
                    "QPushButton{border:none;border-radius:7px;background:transparent;"
                    "color:#c3ccdb;text-align:left;padding-left:10px;}")
            lay.addWidget(b)

        group("常用")
        nav("常用工具", True)
        group("调试工具")
        nav("Shell Tools")
        nav("现场包")
        nav("触摸调试")
        nav("系统调试")
        nav("无线调试")
        nav("性能监控")
        nav("文件管理")
        nav("命令收藏")
        group("转换工具")
        nav("Initcode Builder")
        nav("Initcode 格式转换")
        lay.addStretch(1)
        lab = QLabel("按 aibin 的工具箱")
        lab.setStyleSheet("color:#5d6b85;font-size:10px;")
        lab.setAlignment(Qt.AlignCenter)
        lay.addWidget(lab)


class SubNav(QFrame):
    def __init__(self):
        super().__init__()
        self.setFixedWidth(SUBNAV_W)
        self.setStyleSheet("QFrame{background:#ffffff;border-right:1px solid #e3e8ef;}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 12, 10, 12)
        lay.setSpacing(2)
        for text, sel in (("日志分析", False), ("设备信息", False), ("显示调试", True),
                          ("现场包", False), ("触摸调试", False), ("系统调试", False),
                          ("无线调试", False), ("性能监控", False), ("文件管理", False),
                          ("命令收藏", False)):
            b = PushButton(text)
            b.setMinimumHeight(34)
            if sel:
                b.setStyleSheet("QPushButton{border:none;border-radius:7px;"
                                "background:#eaf0ff;color:#2f6bff;text-align:left;"
                                "padding-left:10px;font-weight:600;}")
            else:
                b.setStyleSheet("QPushButton{border:none;border-radius:7px;"
                                "background:transparent;color:#3a465e;text-align:left;"
                                "padding-left:10px;}")
            lay.addWidget(b)
        lay.addStretch(1)


def build_page():
    page = QWidget()
    root = QHBoxLayout(page)
    root.setContentsMargins(0, 0, 0, 0)
    root.setSpacing(0)

    root.addWidget(Sidebar())
    root.addWidget(SubNav())

    body = QWidget()
    body.setObjectName("pageBody")
    # 只给这层底色，别用 QWidget 选择器——它会连 CardWidget（QFrame 子类）一起刷成灰底
    body.setStyleSheet("#pageBody{background:#f4f6fa;}")
    blay = QVBoxLayout(body)
    blay.setContentsMargins(18, 12, 18, 14)
    blay.setSpacing(10)

    # 顶部标题栏
    head = QHBoxLayout()
    head.setSpacing(8)
    tl = QVBoxLayout()
    tl.setSpacing(2)
    title = QLabel("常用工具")
    title.setStyleSheet("font-size:17px;font-weight:600;color:#1b2436;")
    sub = QLabel("日志 · 设备 · 显示 · 现场包 · 触摸 · 系统 · 性能 · 文件 · 收藏")
    sub.setStyleSheet("font-size:11px;color:#67748c;")
    tl.addWidget(title)
    tl.addWidget(sub)
    head.addLayout(tl)
    head.addStretch(1)
    for t in ("搜索命令面板", "帮助", "更新日志", "关于", "设置"):
        head.addWidget(TransparentPushButton(t))
    blay.addLayout(head)

    content_row = QHBoxLayout()
    content_row.setSpacing(12)

    # ---- 左侧两列卡片 ----
    cards_col = QVBoxLayout()
    cards_col.setSpacing(10)

    # 背光
    c1, l1 = card("背景 / 亮度")
    slider = Slider(Qt.Horizontal)
    slider.setFixedWidth(150)
    slider.setValue(50)
    l1.addWidget(row(field("亮度", slider), 8, spin(511), 8,
                     btn("设置", True, width=64), "stretch"))
    l1.addWidget(row(btn("读取", icon=FIF.DOWNLOAD), CheckBox("读 actual 511/1023 · 50% · 框架 127"),
                     "stretch"))
    l1.addWidget(row(btn("写节点", icon=FIF.EDIT),
                     CheckBox("节点值直接写 sysfs... PWM（需 root）"), "stretch"))
    cards_col.addWidget(c1)

    # 分辨率/密度/刷新率
    c2, l2 = card("分辨率 / 密度 / 刷新率")
    for name, value in (("分辨率", "1080 × 2400"), ("密度", "480 dpi"), ("刷新率", "60 Hz")):
        l2.addWidget(row(field(name, combo(value, 200)), btn("读取", icon=FIF.DOWNLOAD),
                         btn("应用", True), "stretch"))
    l2.addWidget(row(btn("复位"), CheckBox("可支持刷新率"), "stretch"))
    cards_col.addWidget(c2)

    # Panel / 显示信息
    c3, l3 = card("Panel / 显示信息")
    l3.addWidget(row(btn("显示信息"), btn("SurfaceFlinger"), btn("分辨率/密度"),
                     "stretch", spacing=10))
    l3.addWidget(row(btn("录屏", primary=True), btn("停止"), btn("导出", icon=FIF.SAVE),
                     CaptionLabel("未开始"), "stretch"))
    cards_col.addWidget(c3)

    # 时序 / 带宽
    c4, l4 = card("时序 / 带宽计算")
    l4.addWidget(row(field("屏体档案", combo("选择档案...", 260)), btn("保存", icon=FIF.SAVE),
                     btn("删除"), btn("导出"), "stretch"))
    l4.addWidget(row(field("屏幕 DPI", combo("对角线 (in)", 120)), 6,
                     spin(640), BodyLabel("411.2 dpi · 点距 0.0618 mm · 6.40 in"),
                     "stretch"))
    l4.addWidget(row(field("分辨率", combo("1080", 90)), "×", field("刷新率", combo("60 Hz", 80)),
                     field("像素格式", combo("RGB888 (24bpp)", 130)), field("Lane", combo("4", 60)),
                     "stretch"))
    l4.addWidget(row(field("HFP", spin(40)), field("HBP", spin(40)),
                     field("HSW", spin(10)), "stretch"))
    l4.addWidget(row(field("VFP", spin(20)), field("VBP", spin(20)),
                     field("VSW", spin(4)), "stretch"))
    l4.addWidget(row(CaptionLabel("DPI 时钟分频"), CaptionLabel("余数 40.86 MHz < 半个像素时钟，取整数商"),
                     btn("剪贴板解析"), btn("设备读取"), btn("复位"), "stretch"))
    l4.addWidget(row(field("时钟源", combo("384 MHz", 110)),
                     CheckBox("自动分频"), spin(2),
                     StrongBodyLabel("实际 pclk 192.00 MHz · 67.1 fps"), "stretch"))
    grid = QGridLayout()
    grid.setHorizontalSpacing(24)
    grid.setVerticalSpacing(2)
    heads = ("水平总计 h_total", "垂直总计 v_total", "需求 pclk", "实际 pclk", "实际帧率")
    vals = ("1170 px", "2444 px", "171.57 MHz", "192.00 MHz", "67.1 fps")
    for i, (h, v) in enumerate(zip(heads, vals)):
        grid.addWidget(CaptionLabel(h), 0, i)
        grid.addWidget(BodyLabel(v), 1, i)
    l4.addLayout(grid)
    l4.addWidget(row(CaptionLabel("DSI 负载"), CaptionLabel("每 lane 需求"), CaptionLabel("消隐占比"),
                     CaptionLabel("mipi clk"), "stretch"))
    l4.addWidget(row(BodyLabel("4.608 Gbps"), BodyLabel("1.280 Gbps"),
                     BodyLabel("9.4%"), BodyLabel("1280.00 MHz"), "stretch"))
    cards_col.addWidget(c4)
    cards_col.addStretch(1)

    left = QWidget()
    left.setLayout(cards_col)
    left.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    content_row.addWidget(left, 1)

    # ---- 右侧执行结果 ----
    right = QWidget()
    right.setFixedWidth(OUTPUT_W)
    rlay = QVBoxLayout(right)
    rlay.setContentsMargins(0, 0, 0, 0)
    rlay.setSpacing(6)
    rhead, rbody = card("执行结果")
    rbody.addWidget(CaptionLabel("就绪"))
    placeholder = QLabel("命令输出会显示在这里...")
    placeholder.setStyleSheet("color:#98a2b3;background:#ffffff;border:1px solid #e3e8ef;"
                              "border-radius:8px;padding:10px;")
    placeholder.setMinimumHeight(560)
    placeholder.setAlignment(Qt.AlignTop | Qt.AlignLeft)
    rbody.addWidget(placeholder)
    rbody.addWidget(row(btn("复制"), btn("导出"), btn("清除"), btn("停止"), "stretch"))
    rlay.addWidget(rhead)
    rlay.addStretch(1)
    content_row.addWidget(right)

    blay.addLayout(content_row)
    root.addWidget(body, 1)
    return page


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "fluent_compare.png")
    app = QApplication(sys.argv)
    setTheme(Theme.LIGHT)
    setThemeColor("#2f6bff")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    page = build_page()
    page.resize(1360, 840)
    page.show()
    app.processEvents()
    app.processEvents()
    page.grab().save(out)
    print("saved:", out)


if __name__ == "__main__":
    main()




