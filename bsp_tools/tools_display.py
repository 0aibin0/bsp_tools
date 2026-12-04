"""常用工具 · 显示调试（LCM）

面向屏体调试的常用操作：背光、分辨率、刷新率，外加时序/带宽
计算——给一组前后沿就能算出 pixel clock 和每 lane 速率，判断这条 DSI 链路
跑不跑得动。命令在本模块内执行并把输出显示在右侧结果面板，不会把用户弹到
Shell Tools 页。

DCS 直接读写节点和 ESD 重置按钮已按 func-list 移除（屏体写入走 Shell Tools
的自定义命令），DCS 包构造整块也已按用户要求删除，这里只负责背光 / 分辨率 /
刷新率 / 时序带宽与屏幕 DPI。
"""

import math
import os
from datetime import datetime

from PyQt5.QtCore import Qt, QProcess
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QComboBox, QLineEdit, QSlider, QLabel, QCheckBox,
                             QSpinBox, QDoubleSpinBox, QSizePolicy, QInputDialog,
                             QFileDialog)

import app_data
import app_presets
import theme
import timing as timing_mod
import toolchain
import ui_widgets as W


# 背光节点：屏体背光在 sysfs 里的位置跟平台有关，别写死一个。
#
# 注意这里**不是** /sys/class/leds/lcd-backlight —— 那个路径在 T820 上根本
# 不存在（/sys/class/leds/ 下只有 mmc0:: / mmc1:: 这类），实测踩过。
BACKLIGHT_DIRS = [
    "/sys/class/backlight/panel0-backlight",   # 通用 / 高通平台
    "/sys/class/backlight/sprd_backlight",     # 展锐 T820
]

#: 背光节点的满量程兜底值。
#:
#: 这两条路径的量程**不一样**，以前共用一个 0..255 的输入框，导致「写节点」
#: 最多只能写到 1023 的 1/4：
#:   - 框架 `settings put system screen_brightness`：Android 默认 0..255
#:   - 节点 `/sys/class/backlight/<node>/brightness`：0..max_brightness
#:     （T820 是 10bit DBV，满量程 1023，即 节点值 = HAL value × 1023）
#: 进页面会自动读一次 max_brightness 覆盖这个兜底值。
NODE_MAX_DEFAULT = 1023
#: 框架侧 screen_brightness 的量程（Android 默认 0..255）
FRAMEWORK_MAX = 255
#: 时序结果区每行放几项。9 项 ÷ 5 列 = 2 行（第 2 行 4 项）；
#: 改 timing.Timing.rows() 的条目数时只需调整这里。
TIMING_COLUMNS = 5

#: 屏体档案导出/导入的字段顺序（名字单独处理）。
TIMING_PRESET_FIELDS = (
    "width", "height", "fps",
    "hfp", "hbp", "hsw", "vfp", "vbp", "vsw",
    "bpp", "lanes", "dpi_source", "dpi_divisor",
    "dpi_mode", "dpi_diag", "dpi_phys_w", "dpi_phys_h", "dpi_target",
)


def _cat_first(name):
    """拼一条"按顺序试"的读取命令：cat a || cat b。

    只有一个能读到时不会报错，读不到的那条错误信息会留在输出面板里，
    方便确认这台设备到底暴露了哪个节点。
    """
    return " || ".join("cat {}/{}".format(d, name) for d in BACKLIGHT_DIRS)


def _write_all(name, value):
    """拼一条"逐个尝试"的写入命令：写第一个成功的。"""
    return " || ".join(
        "echo {} > {}/{}".format(value, d, name) for d in BACKLIGHT_DIRS)


def screen_dpi(width_px, height_px, diagonal_in=0.0,
               phys_w_mm=0.0, phys_h_mm=0.0):
    """按物理尺寸算屏幕 DPI（PPI），物理尺寸给对角线或宽×高都行。

    注意这里的 DPI 是「每英寸像素数」，和下面时序卡里的「DPI 时钟分频」
    不是一回事——后者是显示控制器像素时钟的整数分频。

    规则：
    - 给了对角线（inch）就直接用，同时按分辨率比例反推物理宽高；
    - 只给了物理宽或高时，按分辨率比例补齐另一边；
    - 都没有（或像素尺寸非法）返回 None。

    PPI = sqrt(w² + h²) ÷ 对角线(inch)，点距 = 25.4 ÷ PPI。
    """
    width_px = max(int(width_px), 0)
    height_px = max(int(height_px), 0)
    if width_px <= 0 or height_px <= 0:
        return None

    diag_px = math.hypot(width_px, height_px)
    phys_w = float(phys_w_mm or 0)
    phys_h = float(phys_h_mm or 0)
    if phys_w > 0 and phys_h <= 0:
        phys_h = phys_w * height_px / width_px
    elif phys_h > 0 and phys_w <= 0:
        phys_w = phys_h * width_px / height_px

    if diagonal_in and float(diagonal_in) > 0:
        diag_in = float(diagonal_in)
        if phys_w <= 0 or phys_h <= 0:
            phys_w = diag_in * 25.4 * width_px / diag_px
            phys_h = diag_in * 25.4 * height_px / diag_px
    elif phys_w > 0 and phys_h > 0:
        diag_in = math.hypot(phys_w, phys_h) / 25.4
    else:
        return None

    if diag_in <= 0:
        return None

    dpi = diag_px / diag_in
    divisor = math.gcd(width_px, height_px) or 1
    return {
        "dpi": dpi,
        "dot_pitch_mm": 25.4 / dpi if dpi else 0.0,
        "diagonal_in": diag_in,
        "phys_w_mm": phys_w,
        "phys_h_mm": phys_h,
        "aspect": "{}:{}".format(width_px // divisor, height_px // divisor),
    }


def screen_size_for_ppi(width_px, height_px, target_ppi):
    """已知分辨率与目标 PPI，反推需要的物理尺寸（选屏/评估用）。

    由 `PPI = 对角线像素 ÷ 对角线(inch)` 得 对角线 = 对角线像素 ÷ 目标 PPI，
    再交给 `screen_dpi()` 按分辨率比例分摊出物理宽高。
    """
    width_px = max(int(width_px), 0)
    height_px = max(int(height_px), 0)
    if width_px <= 0 or height_px <= 0 or not target_ppi or target_ppi <= 0:
        return None
    diag_px = math.hypot(width_px, height_px)
    return screen_dpi(width_px, height_px,
                      diagonal_in=diag_px / float(target_ppi))


BRIGHTNESS_READ = _cat_first("brightness")
MAX_BRIGHTNESS_READ = _cat_first("max_brightness")
ACTUAL_BRIGHTNESS_READ = _cat_first("actual_brightness")

REFRESH_RATES = ["60", "90", "120", "144"]
RESOLUTIONS = ["1080x2400", "1220x2712", "1260x2800", "1440x3200"]
DENSITIES = ["240", "280", "320", "360", "400", "420", "440", "480"]

# 显示子系统查询：原来是 Shell Tools 的 adb 卡（wm size / dumpsys / device info），
# 按「侧边栏有 = 页面上不重复」的原则收拢到显示调试里
# 「背光节点」「DSI 节点」已按用户要求移除：亮度卡里有「读取」直接给
# brightness/max_brightness，节点路径也写在提示里，再摆一条 ls 纯属重复。
# 「显示相关属性」也移除（getprop 那条 grep 命中率低，日常用不上）。
PANEL_QUERIES = [
    ("显示信息", "dumpsys display"),
    ("SurfaceFlinger", "dumpsys SurfaceFlinger | head -60"),
    ("分辨率/密度", "wm size; wm density"),
]


class DisplayDebugSection(QWidget):
    """显示 / LCM 调试区。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        # runner 由 CommonToolsPage 在 _inject_runner 中注入（本页共享的输出面板）
        self._rec_process = None
        self._recording = False
        self._build_ui()

    # ================= 界面 =================

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(self._build_backlight_card(), 1)
        top.addWidget(self._build_mode_card(), 1)
        layout.addLayout(top)

        # DCS 包构造整块已按用户要求移除；Panel 信息改成整宽横排，
        # 省下来的高度留给下方时序卡，避免结果网格被压扁。
        layout.addWidget(self._build_panel_info_card())

        layout.addWidget(self._build_timing_card())
        layout.addStretch()

    def _build_backlight_card(self):
        card = W.Card("背光 / 亮度")

        # 滑块按**节点量程**走（默认 1023，进页面读到 max_brightness 会更正）：
        # 「写节点」要能直接填 818 这种真实 DBV 值，0..255 根本到不了。
        self.node_max = NODE_MAX_DEFAULT

        # 第 1 行：滑块保持固定长度，不再被右边的按钮挤成一条缝
        row = card.add_row()
        row.setSpacing(6)
        row.addWidget(W.field_label("亮度", card))
        self.bright_slider = QSlider(Qt.Horizontal, card)
        self.bright_slider.setRange(0, self.node_max)
        self.bright_slider.setValue(self.node_max // 2)
        self.bright_slider.setFixedWidth(150)
        self.bright_slider.setMinimumHeight(28)
        self.bright_slider.setToolTip(
            "节点亮度（0..max_brightness）；「设置」会折算成框架的 0..{}".format(
                FRAMEWORK_MAX))
        self.bright_slider.valueChanged.connect(self._on_bright_changed)
        row.addWidget(self.bright_slider)

        self.bright_value = QLineEdit(card)
        self.bright_value.setText(str(self.node_max // 2))
        self.bright_value.setAlignment(Qt.AlignCenter)
        self.bright_value.setFixedWidth(54)
        self.bright_value.setToolTip("节点值，可直接填 818 这类 DBV 值")
        self.bright_value.returnPressed.connect(self._on_bright_typed)
        row.addWidget(self.bright_value)

        self.bright_set_btn = W.accent_button("设置", None, card)
        self.bright_set_btn.setToolTip(
            "走框架：settings put system screen_brightness（按 {}:{} 折算）".format(
                FRAMEWORK_MAX, self.node_max))
        self.bright_set_btn.setFixedWidth(58)
        self.bright_set_btn.clicked.connect(self.set_brightness)
        row.addWidget(self.bright_set_btn)
        row.addStretch()

        # 第 2 行：读取 + 量程提示
        row2 = card.add_row()
        row2.setSpacing(6)
        get_btn = W.soft_button("读取", "refresh", card)
        get_btn.setToolTip("读 settings 值 + 背光节点的 brightness / max_brightness")
        get_btn.clicked.connect(self.get_brightness)
        row2.addWidget(get_btn)

        self.bright_max_check = QCheckBox("读 actual", card)
        self.bright_max_check.setToolTip(
            "勾选后额外读 actual_brightness（max_brightness 每次都会读，用来对齐量程）")
        row2.addWidget(self.bright_max_check)

        self.bright_hint = QLabel("", card)
        self.bright_hint.setStyleSheet(
            "color: {}; font-size: 12px; background: transparent;".format(
                theme.TEXT_FAINT))
        row2.addWidget(self.bright_hint)
        row2.addStretch()
        self._update_bright_hint()

        # 第 3 行：写节点 + 一句短说明（完整路径在 tooltip 里）
        row3 = card.add_row()
        row3.setSpacing(6)
        self.bright_node_btn = W.soft_button("写节点", "upload", card)
        self.bright_node_btn.setFixedWidth(96)
        self.bright_node_btn.setToolTip(
            "直接写 {}（按顺序试），需要 root".format(" / ".join(BACKLIGHT_DIRS)))
        self.bright_node_btn.clicked.connect(self.set_brightness_node)
        row3.addWidget(self.bright_node_btn)

        self.bright_node_note = W.ElidedLabel(
            "节点值直接写 sysfs，改的是真实 PWM（需 root）", card)
        self.bright_node_note.setStyleSheet(
            "color: {}; font-size: 12px; background: transparent;".format(
                theme.TEXT_FAINT))
        self.bright_node_note.setToolTip(
            "节点路径按平台不同：{}".format(" / ".join(BACKLIGHT_DIRS)))
        row3.addWidget(self.bright_node_note, 1)
        return card

    def _build_mode_card(self):
        """分辨率 / 密度 / 刷新率。

        这三个是同一类东西（显示模式参数），原来散在 Shell Tools 的 adb 卡里
        （wm size）和系统调试里，现在收拢到这里：
        - 分辨率：wm size 读/应用/复位
        - 密度：  wm density 读/应用/复位
        - 刷新率：settings 读写

        版式上每行只放「读取 / 应用」两个按钮，复位收成底下一颗——三行各挂三颗
        按钮时，行最小宽度 340px，比下拉框内容宽度（112px）还吃紧，窗口一窄
        下拉框就被压到 72px 显示成「2400×10…」（check_layout 会报"宽度不足"）。
        两按钮后整张卡 324px，下拉框任何窗口尺寸下都能完整显示。
        """
        card = W.Card("分辨率 / 密度 / 刷新率")

        row = card.add_row()
        row.addWidget(W.field_label("分辨率", card))
        self.res_combo = QComboBox(card)
        self.res_combo.setEditable(True)
        self.res_combo.addItems(RESOLUTIONS)
        self.res_combo.setCurrentText("")
        self.res_combo.setToolTip("填 宽x高，例如 1080x2400")
        row.addWidget(self.res_combo, 1)

        read_res = W.soft_button("读取", "refresh", card)
        read_res.setToolTip("wm size")
        read_res.clicked.connect(self.read_resolution)
        row.addWidget(read_res)

        apply_res = W.soft_button("应用", None, card)
        apply_res.clicked.connect(self.apply_resolution)
        row.addWidget(apply_res)

        row2 = card.add_row()
        row2.addWidget(W.field_label("密度", card))
        self.density_combo = QComboBox(card)
        self.density_combo.setEditable(True)
        self.density_combo.addItems(DENSITIES)
        self.density_combo.setCurrentText("")
        self.density_combo.setToolTip("dpi 数值，例如 320")
        row2.addWidget(self.density_combo, 1)

        read_density = W.soft_button("读取", "refresh", card)
        read_density.setToolTip("wm density")
        read_density.clicked.connect(self.read_density)
        row2.addWidget(read_density)

        apply_density = W.soft_button("应用", None, card)
        apply_density.clicked.connect(self.apply_density)
        row2.addWidget(apply_density)

        row3 = card.add_row()
        row3.addWidget(W.field_label("刷新率", card))
        self.fps_combo = QComboBox(card)
        self.fps_combo.setEditable(True)
        self.fps_combo.addItems(REFRESH_RATES)
        self.fps_combo.setCurrentText("")
        self.fps_combo.setToolTip("设备支持的刷新率，例如 60 / 90 / 120")
        row3.addWidget(self.fps_combo, 1)

        read_fps = W.soft_button("读取", "refresh", card)
        read_fps.setToolTip("读设备的刷新率；需要设备支持 fps 节点，"
                            "部分平台返回为空属正常")
        read_fps.clicked.connect(self.read_refresh_rate)
        row3.addWidget(read_fps)

        apply_fps = W.soft_button("应用", None, card)
        apply_fps.clicked.connect(self.apply_refresh_rate)
        row3.addWidget(apply_fps)

        row4 = card.add_row()
        reset_btn = W.soft_button("复位", None, card)
        reset_btn.setToolTip("wm size reset + wm density reset：分辨率与密度恢复设备默认"
                             "（刷新率没有对应的 reset 节点，不受影响）")
        reset_btn.clicked.connect(self.reset_mode)
        row4.addWidget(reset_btn)

        # 设备实际支持哪些刷新率：从 SurfaceFlinger 的 displayModes 里看，
        # 比「读取」那个 fps（只给当前值）信息全。放这行是因为 row4 有 stretch，
        # 不会把卡片撑宽（卡片宽度是按两按钮那三行定的，见本方法 docstring）。
        modes_btn = W.soft_button("可支持刷新率", "monitor", card)
        modes_btn.setToolTip(
            'dumpsys SurfaceFlinger | grep -A8 "displayModes"\n'
            "列出设备声明的显示模式（各档 fps / 分辨率），结果在下方输出面板")
        modes_btn.clicked.connect(self.read_display_modes)
        row4.addWidget(modes_btn)
        row4.addStretch()
        return card

    def read_display_modes(self):
        """列出设备支持的刷新率档位（SurfaceFlinger 的 displayModes）。"""
        self.runner.run(
            'dumpsys SurfaceFlinger | grep -A8 "displayModes"',
            "读取可支持刷新率")

    def reset_mode(self):
        """分辨率 + 密度一起复位（wm size reset / wm density reset）。"""
        self.runner.run("wm size reset", "分辨率已复位")
        self.runner.run("wm density reset", "密度已复位")

    def _build_panel_info_card(self):
        """Panel / 显示子系统查询：这些命令以前散在 Shell Tools 的 adb 卡里。"""
        card = W.Card("Panel / 显示信息")
        row = card.add_row()
        row.setSpacing(8)
        # 整宽横排：三条命令各占一列，窗口再窄也放得下完整命令名
        for label, command in PANEL_QUERIES:
            btn = W.soft_button(label, None, card)
            btn.setToolTip(command)
            btn.clicked.connect(
                lambda _c=False, cmd=command, l=label: self.runner.run(cmd, l))
            row.addWidget(btn, 1)

        record_row = card.add_row()
        record_row.setSpacing(6)
        record_row.addWidget(W.field_label("录屏", card))
        self.rec_start_btn = W.accent_button("开始", None, card)
        self.rec_start_btn.setFixedWidth(58)
        self.rec_start_btn.setToolTip("开始 screenrecord，最长 3 分钟")
        self.rec_start_btn.clicked.connect(self.start_recording)
        record_row.addWidget(self.rec_start_btn)

        self.rec_stop_btn = W.soft_button("停止", None, card)
        self.rec_stop_btn.setFixedWidth(60)
        self.rec_stop_btn.setToolTip("停止录屏，文件在 /sdcard/demo.mp4")
        self.rec_stop_btn.clicked.connect(self.stop_recording)
        record_row.addWidget(self.rec_stop_btn)

        self.rec_export_btn = W.soft_button("导出", "download", card)
        self.rec_export_btn.setFixedWidth(72)
        self.rec_export_btn.setToolTip("把 /sdcard/demo.mp4 导出到本地")
        self.rec_export_btn.clicked.connect(self.export_recording)
        record_row.addWidget(self.rec_export_btn)

        self.rec_status = QLabel("未开始", card)
        self.rec_status.setStyleSheet(
            "color: {}; font-size: 12px; background: transparent;".format(
                theme.TEXT_FAINT))
        record_row.addWidget(self.rec_status)
        record_row.addStretch()
        return card

    def _build_timing_card(self):
        """时序 / 带宽计算：给一组参数算 pclk 与每 lane 速率。

        输入框用 QSpinBox 而不是下拉框——屏体 spec 给的数值千奇百怪，
        下拉框选不到。所有数值改动都即时重算，不需要再点一次「计算」。

        版式分三段（对应 t820-lcm-porch.xlsx 的算表）：
          1. 屏体参数：分辨率/刷新率/格式/lane + 水平与垂直共 6 个 porch
          2. DPI 分频：时钟源 + 自动或手动分频 → 实际 pclk 与实际帧率
          3. 结果：8 项派生量，4 列 × 2 行
        """
        card = W.Card("时序 / 带宽计算")
        # 行距从默认 9 收到 7：这张卡现在要放「屏体参数 + 屏幕 DPI + 时钟分频
        # + 8 项结果」四段，默认行距会把整页顶到 721 视口之外——一旦超出，
        # Qt 会先压结果网格（标签从 17px 压到 12px，看着就是糊成一团）
        card.body.setSpacing(7)

        def spin(value, low, high, width=52, suffix=""):
            box = QSpinBox(card)
            box.setRange(low, high)
            box.setValue(value)
            box.setFixedWidth(width)
            box.setMinimumHeight(28)
            # 去掉箭头后数字居中更好看，也让一列数字对得齐
            box.setAlignment(Qt.AlignCenter)
            if suffix:
                box.setSuffix(suffix)
            box.valueChanged.connect(self._recalc_timing)
            return box

        def dspin(value, low, high, width, suffix, step=0.1, decimals=1):
            """带小数与单位后缀的输入框（屏幕 DPI 用）。"""
            box = QDoubleSpinBox(card)
            box.setRange(low, high)
            box.setDecimals(decimals)
            box.setSingleStep(step)
            box.setValue(value)
            box.setSuffix(suffix)
            box.setFixedWidth(width)
            box.setMinimumHeight(28)
            box.setAlignment(Qt.AlignCenter)
            box.valueChanged.connect(self._recalc_dpi)
            return box

        # 宽度按"最多几位数字 + 单位后缀"给：箭头收掉后不需要再留那 18px，
        # 上限也用 9999（4 位数）——5 位数会把最小宽度顶到 80px，窄窗口下
        # 会把整行挤成"被压缩"状态
        self.t_w = spin(1080, 1, 9999, 58)
        self.t_h = spin(2400, 1, 9999, 58)
        self.t_fps = spin(60, 1, 480, 62, " Hz")
        self.t_hfp = spin(40, 0, 4096)
        self.t_hbp = spin(40, 0, 4096)
        self.t_hsw = spin(10, 0, 4096)
        self.t_vfp = spin(20, 0, 4096)
        self.t_vbp = spin(20, 0, 4096)
        self.t_vsw = spin(4, 0, 4096)

        # ---- 第 1 段：屏体参数 ----
        # 不再给这段加分组标题：字段名（分辨率/水平/垂直）本身已经说明结构，
        # 加一行标题 + 分隔线要多占 30px，模块就会顶出纵向滚动条
        row1 = card.add_row()
        # 同 porch 行：字段多、默认 8px 行距白占宽度，4px + 组间 addSpacing(10)
        # 的层次反而更清楚，也把这张卡的最小宽度压回模块视口之内
        row1.setSpacing(4)
        row1.addWidget(W.field_label("分辨率", card))
        row1.addWidget(self.t_w)
        row1.addWidget(QLabel("×", card))
        row1.addWidget(self.t_h)
        row1.addSpacing(10)
        row1.addWidget(W.field_label("刷新率", card))
        row1.addWidget(self.t_fps)
        row1.addSpacing(10)
        row1.addWidget(W.field_label("像素格式", card))
        self.t_bpp = QComboBox(card)
        self.t_bpp.setMinimumHeight(28)
        for label, value in timing_mod.BPP_PRESETS.items():
            self.t_bpp.addItem(label, value)
        self.t_bpp.currentIndexChanged.connect(self._recalc_timing)
        row1.addWidget(self.t_bpp)
        row1.addSpacing(10)
        row1.addWidget(W.field_label("Lane", card))
        self.t_lanes = QComboBox(card)
        self.t_lanes.setMinimumHeight(28)
        for value in ("1", "2", "3", "4", "8"):
            self.t_lanes.addItem(value, int(value))
        self.t_lanes.setCurrentText("4")
        self.t_lanes.currentIndexChanged.connect(self._recalc_timing)
        row1.addWidget(self.t_lanes)
        row1.addStretch()

        # ---- 屏体档案：选一个立即载入；保存/删除/导出常驻 ----
        preset_row = card.add_row()
        preset_row.setSpacing(4)
        preset_row.addWidget(W.field_label("屏体档案", card))
        self.timing_preset = QComboBox(card)
        self.timing_preset.setMinimumWidth(150)
        self.timing_preset.setToolTip(
            "选择已保存的屏体档案（时序 + 屏幕 DPI），立即填入上面的输入框")
        self.timing_preset.activated.connect(self._on_timing_preset_chosen)
        preset_row.addWidget(self.timing_preset, 1)

        preset_save = W.soft_button("保存", "star", card)
        preset_save.setToolTip("把当前时序参数和屏幕 DPI 命名保存成屏体档案")
        preset_save.clicked.connect(self.save_timing_preset)
        preset_row.addWidget(preset_save)

        preset_delete = W.soft_button("删除", "trash", card)
        preset_delete.setToolTip("删除当前选中的屏体档案")
        preset_delete.clicked.connect(self.delete_timing_preset)
        preset_row.addWidget(preset_delete)

        preset_export = W.soft_button("导出", "file", card)
        preset_export.setToolTip("把所有屏体档案导出成文本文件（方便贴 spec / 发给同事）")
        preset_export.clicked.connect(self.export_timing_presets)
        preset_row.addWidget(preset_export)

        # ---- 屏幕 DPI：按物理尺寸换算 ----
        # 像素尺寸直接复用上面的「分辨率」，这里只需要再给一个物理尺寸：
        # 对角线（inch）或宽×高（mm），两种填法随模式切换。
        dpi_calc = card.add_row()
        dpi_calc.setSpacing(4)
        dpi_calc.addWidget(W.field_label("屏幕 DPI", card))

        self.dpi_mode = QComboBox(card)
        self.dpi_mode.addItem("对角线 (in)", "diag")
        self.dpi_mode.addItem("宽 × 高 (mm)", "wh")
        self.dpi_mode.addItem("目标 PPI", "ppi")
        self.dpi_mode.setFixedWidth(128)
        self.dpi_mode.setMinimumHeight(28)
        self.dpi_mode.currentIndexChanged.connect(self._on_dpi_mode_changed)
        dpi_calc.addWidget(self.dpi_mode)
        dpi_calc.addSpacing(6)

        self.dpi_diag = dspin(6.40, 0.5, 40.0, 82, " in", 0.1, 2)
        self.dpi_diag.setToolTip("屏体物理对角线长度，例如手机 6.4 英寸")
        dpi_calc.addWidget(self.dpi_diag)

        self.dpi_phys_w = dspin(68.0, 1.0, 1200.0, 84, " mm", 1.0, 1)
        self.dpi_phys_w.setToolTip("屏体物理宽度（毫米），例如 68.0")
        dpi_calc.addWidget(self.dpi_phys_w)

        self.dpi_times = QLabel("×", card)
        dpi_calc.addWidget(self.dpi_times)

        self.dpi_phys_h = dspin(151.0, 1.0, 1200.0, 84, " mm", 1.0, 1)
        self.dpi_phys_h.setToolTip("屏体物理高度（毫米），例如 151.0")
        dpi_calc.addWidget(self.dpi_phys_h)

        # 反算模式：给定目标 PPI，求需要多大的屏
        self.dpi_target = dspin(400.0, 50.0, 1200.0, 84, " ppi", 10.0, 0)
        self.dpi_target.setToolTip(
            "想要达到的像素密度；用来反推需要多大的对角线 / 物理尺寸")
        dpi_calc.addWidget(self.dpi_target)

        self.dpi_calc_label = QLabel("--", card)
        self.dpi_calc_label.setObjectName("kvValue")
        self.dpi_calc_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dpi_calc.addWidget(self.dpi_calc_label)
        dpi_calc.addStretch()

        # 默认按对角线；切换模式时把另一组输入框藏起来（隐藏控件不占布局）
        self._on_dpi_mode_changed()

        # 六个 porch 一行：HFP/HBP/HSW 是水平、VFP/VBP/VSW 是垂直，前缀已经说明
        # 方向，不再额外加「水平 / 垂直」两个分组词——那两个词占 56px，而这张卡
        # 的最小宽度正好卡在模块视口边上（多了就出横向滚动条）
        row_h = card.add_row()
        # 这一行有 12 个控件，默认 8px 行距会白吃掉 ~90px，把最小宽度顶到视口
        # 之外（窗口拉到 1300 就出横向滚动条）。4px 已经足够分辨「标签+输入框」
        # 这一组，组内 4px、组间 12px 的层次也还看得出来。
        row_h.setSpacing(4)
        for label, box in (("HFP", self.t_hfp), ("HBP", self.t_hbp),
                           ("HSW", self.t_hsw)):
            row_h.addWidget(W.field_label(label, card))
            row_h.addWidget(box)
            row_h.addSpacing(4)
        row_h.addSpacing(12)
        for label, box in (("VFP", self.t_vfp), ("VBP", self.t_vbp),
                           ("VSW", self.t_vsw)):
            row_h.addWidget(W.field_label(label, card))
            row_h.addWidget(box)
            row_h.addSpacing(4)
        row_h.addStretch()

        card.add(W.separator(card))

        # ---- 第 2 段：DPI 分频（标题行右侧放操作按钮，省一行高度）----
        dpi_head = card.add_row()
        # 标题也必须单行：这行右侧挤着 3 个按钮，自动换行时它会被压成
        # 「DPI 时钟分」/「频」两行，既难看又把行高顶上去
        dpi_title = W.heading("DPI 时钟分频", card)
        dpi_title.setWordWrap(False)
        dpi_title.setMinimumWidth(96)
        dpi_head.addWidget(dpi_title)
        dpi_head.addSpacing(10)
        # 这行说明必须**单行省略**：放在横排里的自动换行标签高度会随宽度变，
        # 而 QHBoxLayout 不处理 heightForWidth——窄窗口时它从 30px 涨到 60px，
        # 多出来的高度是从下面的结果网格抢的（标签 17 → 12，数值被压扁）。
        # 完整说明放 tooltip。
        self.dpi_note_label = W.ElidedLabel("", card)
        self.dpi_note_label.setStyleSheet(
            "color: {}; font-size: 12px; background: transparent;".format(
                theme.TEXT_FAINT))
        self.dpi_note_label.setMinimumWidth(64)
        self.dpi_note_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        dpi_head.addWidget(self.dpi_note_label, 1)
        dpi_head.addStretch()

        # 按钮名从「从剪贴板解析 / 从设备读取」缩短：这两个名字加起来占了
        # 235px，是这张卡最小宽度的主要来源，而模块宽度刚好卡在视口边上
        paste_btn = W.soft_button("剪贴板解析", "download", card)
        paste_btn.setToolTip("把屏体 spec / dmesg / DTS 片段粘进剪贴板，自动填好上面的参数")
        paste_btn.clicked.connect(self.parse_timing_clipboard)
        dpi_head.addWidget(paste_btn)
        grab_btn = W.soft_button("设备读取", "refresh", card)
        grab_btn.setToolTip("执行 dumpsys display 并尝试解析分辨率与刷新率")
        grab_btn.clicked.connect(self.grab_timing_from_device)
        dpi_head.addWidget(grab_btn)
        reset_btn = W.soft_button("复位", None, card)
        reset_btn.setToolTip("恢复成 1080x2400@60 / RGB888 / 4 lane 的默认值")
        reset_btn.clicked.connect(self.reset_timing)
        dpi_head.addWidget(reset_btn)

        dpi_row = card.add_row()
        dpi_row.addWidget(W.field_label("时钟源", card))
        self.t_dpi_src = QSpinBox(card)
        self.t_dpi_src.setRange(1, 4000)
        self.t_dpi_src.setValue(384)
        self.t_dpi_src.setSuffix(" MHz")
        self.t_dpi_src.setFixedWidth(78)
        self.t_dpi_src.setMinimumHeight(28)
        self.t_dpi_src.setAlignment(Qt.AlignCenter)
        self.t_dpi_src.setToolTip(
            "SoC 的 DPI 时钟源频率；T820 是 384 MHz。\n"
            "屏体需求的 pclk 由它整数分频得到，凑不出整数就会掉帧。")
        self.t_dpi_src.valueChanged.connect(self._recalc_timing)
        dpi_row.addWidget(self.t_dpi_src)

        self.t_dpi_auto = QCheckBox("自动分频", card)
        self.t_dpi_auto.setChecked(True)
        self.t_dpi_auto.setToolTip(
            "按 INT(源/需求) 取整数商；余数超过半个像素时钟时商 +1")
        self.t_dpi_auto.stateChanged.connect(self._on_dpi_auto_toggled)
        dpi_row.addWidget(self.t_dpi_auto)

        dpi_row.addWidget(W.field_label("分频", card))
        self.t_dpi_div = QSpinBox(card)
        self.t_dpi_div.setRange(1, 255)
        self.t_dpi_div.setValue(1)
        self.t_dpi_div.setFixedWidth(52)
        self.t_dpi_div.setMinimumHeight(28)
        self.t_dpi_div.setAlignment(Qt.AlignCenter)
        self.t_dpi_div.setEnabled(False)
        self.t_dpi_div.valueChanged.connect(self._recalc_timing)
        dpi_row.addWidget(self.t_dpi_div)

        dpi_row.addSpacing(12)
        self.dpi_result_label = QLabel("--", card)
        self.dpi_result_label.setObjectName("kvValue")
        self.dpi_result_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dpi_row.addWidget(self.dpi_result_label)
        dpi_row.addStretch()

        card.add(W.separator(card))

        # ---- 第 3 段：结果（按实际条目数排成 2 行，每行等宽）----
        # 原来写死 4 列（8 项）；现在多了 MIPI 两种口径共 10 项，
        # 用 COLUMNS_PER_ROW 统一算，加减条目时不用再改布局代码。
        result_grid = QGridLayout()
        result_grid.setHorizontalSpacing(10)
        result_grid.setVerticalSpacing(4)
        self.timing_values = {}
        placeholders = self._timing_rows_placeholder()
        columns = TIMING_COLUMNS
        for index, (name, _value, _note) in enumerate(placeholders):
            name_label = W.field_label(name, card)
            value_label = QLabel("--", card)
            value_label.setObjectName("kvValue")
            value_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.timing_values[name] = value_label
            result_grid.addWidget(name_label, index // columns * 2, index % columns)
            result_grid.addWidget(value_label, index // columns * 2 + 1, index % columns)
        for col in range(columns):
            result_grid.setColumnStretch(col, 1)
        card.add_layout(result_grid)

        # 以前这里还有一行 timing_hint（"实际 pclk × bpp ÷ 0.9 ÷ N lane"）：
        # 它和「每 lane 需求」数值的 tooltip 完全重复，而它也是自动换行标签，
        # 放在纵向布局里同样会抢高度，已经删掉。
        # 版式顺序按用户要求：屏体档案 / 屏幕 DPI 提到前两行，分辨率第三行，
        # 六个 porch 保持第四行。控件创建顺序不变（DPI 行要用到 t_w/t_h），
        # 最后把三个布局重新插到卡片头部。
        for layout in (row1, preset_row, dpi_calc):
            card.body.removeItem(layout)
        card.body.insertLayout(1, preset_row)
        card.body.insertLayout(2, dpi_calc)
        card.body.insertLayout(3, row1)

        self._refresh_timing_presets()
        self._recalc_timing()
        return card

    @staticmethod
    def _timing_rows_placeholder():
        """先按最终行名建一遍标签，数值后面再填。"""
        return timing_mod.Timing().rows()

    # 「Panel 参数查询」卡片已按 func-list 移除（编号 38）：
    # 那 6 个按钮都是纯查询命令，Ctrl+K 命令面板里搜得到，不必占一块版面。

    # ================= 交互 =================

    def _on_bright_typed(self):
        try:
            value = int(self.bright_value.text())
        except ValueError:
            self.bright_value.setText(str(self.bright_slider.value()))
            return
        self.bright_slider.setValue(max(0, min(self.node_max, value)))

    def _on_bright_changed(self, value):
        """滑块是节点量程：同步输入框与「节点/百分比/框架」提示。"""
        self.bright_value.setText(str(value))
        self._update_bright_hint()

    def _percent(self, value):
        return value / self.node_max * 100.0 if self.node_max else 0.0

    def _to_framework(self, value):
        """节点值 → 框架 screen_brightness 的 0..255。"""
        if not self.node_max:
            return 0
        return int(round(value / self.node_max * FRAMEWORK_MAX))

    def _to_node(self, framework):
        """框架 0..255 → 节点值。"""
        return int(round(framework / FRAMEWORK_MAX * self.node_max))

    def _update_bright_hint(self):
        """一行量程提示：节点值 / 满量程 / 百分比 / 折算出的框架值。"""
        if not getattr(self, "bright_hint", None):
            return
        value = self.bright_slider.value()
        self.bright_hint.setText("{}/{} · {:.0f}% · 框架 {}".format(
            value, self.node_max, self._percent(value),
            self._to_framework(value)))

    def _apply_node_max(self):
        """按 max_brightness 重置滑块量程（保留位置：按百分比迁移）。"""
        old_max = getattr(self, "node_max", NODE_MAX_DEFAULT) or NODE_MAX_DEFAULT
        percent = self.bright_slider.value() / old_max if old_max else 0.0
        self.bright_slider.blockSignals(True)
        self.bright_slider.setRange(0, self.node_max)
        self.bright_slider.setValue(int(round(percent * self.node_max)))
        self.bright_slider.blockSignals(False)
        self.bright_value.setText(str(self.bright_slider.value()))
        self._update_bright_hint()

    @staticmethod
    def _last_int(text):
        """从命令输出里取最后一个纯整数行。

        `cat a || cat b` 失败的那条会把 "No such file" 写进输出，成功那条的
        数字在最后，所以倒着找。
        """
        for line in reversed((text or "").splitlines()):
            line = line.strip()
            if line.isdigit():
                return int(line)
        return None

    def _on_node_max(self, _code, output):
        value = self._last_int(output)
        if value and value > 0 and value != self.node_max:
            self.node_max = value
            self._apply_node_max()

    def _on_brightness(self, _code, output):
        value = self._last_int(output)
        if value is not None:
            self.bright_slider.setValue(max(0, min(self.node_max, value)))

    def refresh_from_device(self, quiet=True):
        """静默读一次设备当前状态（进页面时调，不写结果面板也不弹 toast）。

        亮度/分辨率是进来第一眼就要看的，以前必须手动点「读取」。
        """
        runner = getattr(self, "runner", None)
        if runner is None:
            return
        runner.run(MAX_BRIGHTNESS_READ, "读取 max_brightness",
                   quiet=quiet, on_result=self._on_node_max)
        runner.run(BRIGHTNESS_READ, "读取 brightness",
                   quiet=quiet, on_result=self._on_brightness)
        runner.run("wm size", "读取分辨率", quiet=quiet,
                   on_result=self._on_wm_size)

    def _on_wm_size(self, _code, output):
        """把 wm size 读到的分辨率填进下拉框（优先 Override，其次 Physical）。"""
        override = physical = None
        for line in (output or "").splitlines():
            line = line.strip()
            if ":" not in line:
                continue
            head, _, value = line.partition(":")
            value = value.strip()
            if "x" not in value.lower():
                continue
            if "override" in head.lower():
                override = value
            elif "physical" in head.lower():
                physical = value
        value = override or physical
        if value:
            self.res_combo.setCurrentText(value)

    # ---------- 时序 / 带宽 ----------

    def current_timing(self):
        return timing_mod.Timing(
            width=self.t_w.value(), height=self.t_h.value(), fps=self.t_fps.value(),
            hfp=self.t_hfp.value(), hbp=self.t_hbp.value(), hsw=self.t_hsw.value(),
            vfp=self.t_vfp.value(), vbp=self.t_vbp.value(), vsw=self.t_vsw.value(),
            bpp=self.t_bpp.currentData(), lanes=self.t_lanes.currentData(),
            dpi_source=self.t_dpi_src.value() * 1000000,
            dpi_divisor=0 if self.t_dpi_auto.isChecked() else self.t_dpi_div.value())

    @staticmethod
    def _retone(label, tone):
        label.setProperty("tone", tone)
        label.style().unpolish(label)
        label.style().polish(label)

    def _on_dpi_auto_toggled(self, _state):
        """自动分频时把分频框锁上，并显示当前自动算出来的值。"""
        self._recalc_timing()

    def reset_timing(self):
        """回到默认屏体参数。"""
        for box, value in ((self.t_w, 1080), (self.t_h, 2400), (self.t_fps, 60),
                           (self.t_hfp, 40), (self.t_hbp, 40), (self.t_hsw, 10),
                           (self.t_vfp, 20), (self.t_vbp, 20), (self.t_vsw, 4)):
            box.setValue(value)
        self.t_bpp.setCurrentIndex(0)
        self.t_lanes.setCurrentText("4")
        self.t_dpi_src.setValue(384)
        self.t_dpi_auto.setChecked(True)
        # 屏幕 DPI 的物理尺寸也一起复位（模式回到「按对角线」）
        self.dpi_mode.setCurrentIndex(0)
        self.dpi_diag.setValue(6.40)
        self.dpi_phys_w.setValue(68.0)
        self.dpi_phys_h.setValue(151.0)
        self.dpi_target.setValue(400.0)
        self._recalc_timing()
        self._toast("时序参数已复位", "info", 1800)

    def _recalc_timing(self, *_args):
        if not getattr(self, "timing_values", None):
            return
        timing = self.current_timing()

        # --- DPI 分频区：自动时把算出来的分频填进框里（只读展示）---
        divisor = timing.divisor
        if self.t_dpi_auto.isChecked():
            if self.t_dpi_div.value() != divisor:
                self.t_dpi_div.blockSignals(True)
                self.t_dpi_div.setValue(divisor)
                self.t_dpi_div.blockSignals(False)
            self.t_dpi_div.setEnabled(False)
        else:
            self.t_dpi_div.setEnabled(True)

        self.dpi_result_label.setText(
            "实际 pclk {:.2f} MHz · {:.1f} fps".format(
                timing.actual_pclk_hz / 1e6, timing.actual_fps))
        # 实际帧率比需求低 5% 以上就值得看一眼：屏体可能会闪或者被上层限帧
        fps_error = (timing.actual_fps - timing.fps) / timing.fps if timing.fps else 0
        self._retone(self.dpi_result_label,
                     "ok" if fps_error > -0.05 else "warn")
        self.dpi_note_label.setText(timing.divisor_note)
        self.dpi_note_label.setToolTip(
            "需求 pclk {:.2f} MHz ÷ 时钟源 {:.0f} MHz = {:.3f}\n"
            "取整后的余数决定分频比：余数超过半个像素时钟就商 +1。".format(
                timing.pclk_hz / 1e6, timing.dpi_source / 1e6,
                timing.pclk_hz / timing.dpi_source if timing.dpi_source else 0))

        # --- 结果区 ---
        for name, value, note in timing.rows():
            label = self.timing_values.get(name)
            if label is None:
                continue
            label.setText(value)
            # 链路跑不跑得动：每 lane / mipi clk 都按 D-PHY 上限标色
            tone = "default"
            if name in ("每 lane 需求", "mipi clk"):
                tone = timing.mipi_clk_tone()
            elif name == "实际帧率":
                tone = "ok" if fps_error > -0.05 else "warn"
            label.setToolTip(note)
            self._retone(label, tone)
        # 分辨率改了，屏幕 DPI 也要跟着更新
        self._recalc_dpi()

    # ---------- 屏幕 DPI ----------

    def _on_dpi_mode_changed(self, *_args):
        """切换三种模式：隐藏的输入不占布局宽度。"""
        mode = self.dpi_mode.currentData()
        self.dpi_diag.setVisible(mode == "diag")
        self.dpi_phys_w.setVisible(mode == "wh")
        self.dpi_times.setVisible(mode == "wh")
        self.dpi_phys_h.setVisible(mode == "wh")
        self.dpi_target.setVisible(mode == "ppi")
        self._recalc_dpi()

    def _recalc_dpi(self, *_args):
        """按当前分辨率 + 物理尺寸算 PPI；反算模式下由目标 PPI 求物理尺寸。"""
        if not getattr(self, "dpi_calc_label", None):
            return
        width_px, height_px = self.t_w.value(), self.t_h.value()
        mode = self.dpi_mode.currentData()
        if mode == "diag":
            info = screen_dpi(width_px, height_px,
                              diagonal_in=self.dpi_diag.value())
        elif mode == "wh":
            info = screen_dpi(width_px, height_px,
                              phys_w_mm=self.dpi_phys_w.value(),
                              phys_h_mm=self.dpi_phys_h.value())
        else:
            info = screen_size_for_ppi(width_px, height_px,
                                       self.dpi_target.value())

        if info is None:
            self.dpi_calc_label.setText("--")
            self.dpi_calc_label.setToolTip("")
            return

        if mode == "ppi":
            self.dpi_calc_label.setText(
                "需对角线 {:.2f} in · 物理 {:.1f}×{:.1f} mm".format(
                    info["diagonal_in"], info["phys_w_mm"], info["phys_h_mm"]))
        else:
            self.dpi_calc_label.setText(
                "{:.1f} dpi · 点距 {:.4f} mm · {:.2f} in".format(
                    info["dpi"], info["dot_pitch_mm"], info["diagonal_in"]))
        self.dpi_calc_label.setToolTip(
            "{}×{} px · 物理 {:.1f}×{:.1f} mm · 对角线 {:.2f} in · "
            "宽高比 {} · {:.1f} dpi\n"
            "PPI = sqrt(宽² + 高²) ÷ 对角线；点距 = 25.4 ÷ PPI".format(
                width_px, height_px, info["phys_w_mm"], info["phys_h_mm"],
                info["diagonal_in"], info["aspect"], info["dpi"]))

    # 解析结果的中文名：给用户看"解析到了什么"，比一堆英文键名有用
    TIMING_FIELD_NAMES = {
        "width": "分辨率宽", "height": "分辨率高", "fps": "刷新率",
        "hfp": "水平前肩", "hbp": "水平后肩", "hsw": "水平同步",
        "vfp": "垂直前肩", "vbp": "垂直后肩", "vsw": "垂直同步",
        "bpp": "像素格式", "lanes": "lane 数",
    }
    # 这几项缺了就算"没解析成功"，其余缺项只是保留原值
    TIMING_REQUIRED = ("width", "height", "hfp", "hbp", "hsw", "vfp", "vbp", "vsw")

    def parse_timing_clipboard(self):
        """从剪贴板解析时序，解析到几个就填几个。"""
        from PyQt5.QtWidgets import QApplication

        text = QApplication.clipboard().text()
        if not text.strip():
            self._toast("剪贴板是空的", "warning")
            return {}
        found = timing_mod.parse_timing_text(text)
        if not found:
            self._toast("没从剪贴板里认出时序参数——可以贴 DTS 片段、"
                        "spec 表格或 dumpsys 输出", "warning", 4200)
            return {}
        self._fill_timing(found)
        names = [self.TIMING_FIELD_NAMES.get(k, k) for k in sorted(found)]
        missing = [self.TIMING_FIELD_NAMES[k] for k in self.TIMING_REQUIRED
                   if k not in found]
        if missing:
            # 只认出一半时要说清楚缺什么，否则用户以为界面没反应
            self._toast("解析到 {} 项：{}；缺 {}".format(
                len(found), "、".join(names), "、".join(missing)),
                "warning", 5200)
        else:
            self._toast("解析到 {} 项：{}".format(len(found), "、".join(names)),
                        "success", 4200)
        return found

    def grab_timing_from_device(self):
        """抓 dumpsys display，能解析出分辨率/刷新率就直接填上。"""
        def on_result(_code, output):
            hits = timing_mod.parse_timing_text(output or "")
            if not hits:
                self._toast("dumpsys display 里没找到可解析的时序字段", "warning", 3600)
                return
            self._fill_timing(hits)

        self.runner.run("dumpsys display", "读取显示时序", on_result=on_result)

    # ================= 时序预设 =================

    def _timing_preset_values(self):
        """当前输入框里的这组参数（屏体档案，存盘 / 导出用）。"""
        return {
            "width": self.t_w.value(), "height": self.t_h.value(),
            "fps": self.t_fps.value(),
            "hfp": self.t_hfp.value(), "hbp": self.t_hbp.value(),
            "hsw": self.t_hsw.value(),
            "vfp": self.t_vfp.value(), "vbp": self.t_vbp.value(),
            "vsw": self.t_vsw.value(),
            "bpp": self.t_bpp.currentData(),
            "lanes": self.t_lanes.currentData(),
            "dpi_source": self.t_dpi_src.value(),
            "dpi_divisor": (0 if self.t_dpi_auto.isChecked()
                            else self.t_dpi_div.value()),
            "dpi_mode": self.dpi_mode.currentData(),
            "dpi_diag": self.dpi_diag.value(),
            "dpi_phys_w": self.dpi_phys_w.value(),
            "dpi_phys_h": self.dpi_phys_h.value(),
            "dpi_target": self.dpi_target.value(),
        }

    def _refresh_timing_presets(self, select=""):
        """把文件里的预设灌进下拉框；select 指定要选中的名字。"""
        box = getattr(self, "timing_preset", None)
        if box is None:
            return []
        items = app_presets.load(app_data.SECTION_TIMING_PRESETS)
        box.blockSignals(True)
        box.clear()
        box.addItem("选择档案…", "")
        for item in items:
            box.addItem(item["name"], item["name"])
        if select:
            index = box.findData(select)
            if index >= 0:
                box.setCurrentIndex(index)
        box.blockSignals(False)
        return items

    def _on_timing_preset_chosen(self, index):
        """下拉框选中一个屏体档案：立即填进输入框。"""
        name = self.timing_preset.itemData(index)
        if not name:
            return None
        for item in app_presets.load(app_data.SECTION_TIMING_PRESETS):
            if item.get("name") == name:
                self._apply_timing_preset(item)
                self._toast("已载入屏体档案「{}」".format(name), "success", 2200)
                return item
        return None

    def _apply_timing_preset(self, item):
        """把一条屏体档案写进各输入框（缺字段就保留原值）。"""
        mapping = {
            "width": self.t_w, "height": self.t_h, "fps": self.t_fps,
            "hfp": self.t_hfp, "hbp": self.t_hbp, "hsw": self.t_hsw,
            "vfp": self.t_vfp, "vbp": self.t_vbp, "vsw": self.t_vsw,
        }
        for key, box in mapping.items():
            if key not in item:
                continue
            try:
                value = int(round(float(item[key])))
            except (TypeError, ValueError):
                continue
            box.setValue(max(box.minimum(), min(box.maximum(), value)))

        for key, combo in (("bpp", self.t_bpp), ("lanes", self.t_lanes)):
            if key not in item:
                continue
            try:
                value = int(item[key])
            except (TypeError, ValueError):
                continue
            index = combo.findData(value)
            if index >= 0:
                combo.setCurrentIndex(index)

        try:
            source = int(round(float(item.get("dpi_source", 384))))
            divisor = int(round(float(item.get("dpi_divisor", 0))))
        except (TypeError, ValueError):
            source, divisor = 384, 0
        self.t_dpi_src.setValue(
            max(self.t_dpi_src.minimum(), min(self.t_dpi_src.maximum(), source)))
        self.t_dpi_auto.setChecked(divisor <= 0)
        if divisor > 0:
            self.t_dpi_div.setValue(
                max(self.t_dpi_div.minimum(), min(self.t_dpi_div.maximum(), divisor)))

        mode = str(item.get("dpi_mode", "")).strip()
        if mode:
            index = self.dpi_mode.findData(mode)
            if index >= 0:
                self.dpi_mode.setCurrentIndex(index)
        for key, box in (("dpi_diag", self.dpi_diag),
                         ("dpi_phys_w", self.dpi_phys_w),
                         ("dpi_phys_h", self.dpi_phys_h),
                         ("dpi_target", self.dpi_target)):
            if key not in item:
                continue
            try:
                value = float(item[key])
            except (TypeError, ValueError):
                continue
            box.setValue(max(box.minimum(), min(box.maximum(), value)))
        self._on_dpi_mode_changed()
        self._recalc_timing()
        return item

    def save_timing_preset(self):
        """把当前参数命名存进 DisplayTools.json 的 timing_presets 段。"""
        current = self.timing_preset.currentData() or ""
        name, ok = QInputDialog.getText(
            self, "保存屏体档案", "档案名称：", QLineEdit.Normal, current)
        if not ok or not name.strip():
            return False
        item = {"name": name.strip()}
        item.update(self._timing_preset_values())
        saved, items = app_presets.upsert(app_data.SECTION_TIMING_PRESETS, item)
        self._refresh_timing_presets(select=item["name"])
        if saved:
            self._toast("屏体档案「{}」已保存（共 {} 条）".format(
                item["name"], len(items)), "success", 2600)
        else:
            self._toast("保存失败：数据文件不可写", "error", 3200)
        return saved

    def delete_timing_preset(self):
        """删除当前选中的屏体档案。"""
        name = self.timing_preset.currentData()
        if not name:
            self._toast("请先在下拉框里选一个档案", "warning", 2200)
            return False
        saved, items = app_presets.remove(
            app_data.SECTION_TIMING_PRESETS, name)
        self._refresh_timing_presets()
        if saved:
            self._toast("已删除屏体档案「{}」（剩 {} 条）".format(
                name, len(items)), "success", 2400)
        else:
            self._toast("删除失败：数据文件不可写", "error", 3200)
        return saved

    def export_timing_presets(self):
        """把所有屏体档案导出成文本文件。"""
        items = app_presets.load(app_data.SECTION_TIMING_PRESETS)
        if not items:
            self._toast("还没有屏体档案可导出", "warning", 2200)
            return None
        default = os.path.join(
            os.path.expanduser("~"),
            "DisplayTools_panel_profiles_{:%Y%m%d}.txt".format(datetime.now()))
        path, _ = QFileDialog.getSaveFileName(
            self, "导出屏体档案", default, "文本文件 (*.txt)")
        if not path:
            return None
        lines = ["# DisplayTools 屏体档案（{} 条）".format(len(items)), ""]
        for item in items:
            lines.append("[{}]".format(item["name"]))
            for key in TIMING_PRESET_FIELDS:
                if key in item:
                    lines.append("{} = {}".format(key, item[key]))
            lines.append("")
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("\n".join(lines))
        except Exception as exc:                            # noqa: BLE001
            self._toast("导出失败：{}".format(exc), "error", 3600)
            return None
        self._toast("已导出 {} 条屏体档案到 {}".format(len(items), path),
                    "success", 3600)
        return path

    def _fill_timing(self, found):
        """把解析结果填进输入框（剪贴板与设备读取共用）。"""
        mapping = {
            "width": self.t_w, "height": self.t_h, "fps": self.t_fps,
            "hfp": self.t_hfp, "hbp": self.t_hbp, "hsw": self.t_hsw,
            "vfp": self.t_vfp, "vbp": self.t_vbp, "vsw": self.t_vsw,
        }
        for key, box in mapping.items():
            if key in found:
                box.setValue(max(box.minimum(), min(box.maximum(), found[key])))
        if "bpp" in found:
            index = self.t_bpp.findData(found["bpp"])
            if index >= 0:
                self.t_bpp.setCurrentIndex(index)
        if "lanes" in found:
            index = self.t_lanes.findData(found["lanes"])
            if index >= 0:
                self.t_lanes.setCurrentIndex(index)
        self._recalc_timing()

    # ---------- 录屏 ----------

    def start_recording(self):
        if (self._rec_process is not None
                and self._rec_process.state() != QProcess.NotRunning):
            self._toast("已经在录屏了", "info", 2200)
            return
        self._rec_process = QProcess(self)
        program, args = toolchain.adb_program_args(
            ["shell", "screenrecord", "/sdcard/demo.mp4",
             "--time-limit", "180"])
        self._rec_process.setProgram(program)
        self._rec_process.setArguments(args)
        self._rec_process.setProcessChannelMode(QProcess.MergedChannels)
        self._rec_process.finished.connect(self._on_recording_finished)
        self._rec_process.start()
        self._recording = True
        self.rec_status.setText("录屏中…（最长 3 分钟）")
        self._toast("开始录屏，点「停止」结束", "success", 2600)

    def _on_recording_finished(self, _code, _status):
        self._recording = False
        self._rec_process = None
        self.rec_status.setText("已停止，可点「导出」")

    def stop_recording(self):
        if not self._recording and self._rec_process is None:
            self._toast("当前没有在录屏", "info", 2200)
            return
        self._recording = False
        self.rec_status.setText("正在停止…")
        self.runner.run(
            'adb shell pkill -SIGINT screenrecord', "停止录屏",
            on_result=lambda _code, _out: self.rec_status.setText(
                "已停止，可点「导出」"))

    def export_recording(self):
        default = os.path.join(
            os.path.expanduser("~"),
            "screenrecord_{:%Y%m%d_%H%M%S}.mp4".format(datetime.now()))
        path, _ = QFileDialog.getSaveFileName(
            self, "导出录屏", default, "MP4 视频 (*.mp4)")
        if not path:
            return
        command = 'adb pull /sdcard/demo.mp4 "{}"'.format(path)
        self.rec_status.setText("正在导出…")
        self.runner.run(
            command, "导出录屏",
            on_result=lambda code, _out: self.rec_status.setText(
                "已导出 {}".format(path) if code == 0 else "导出失败（文件不存在或路径不可写）"))

    def stop_background(self):
        process = self._rec_process
        if process is not None:
            try:
                if process.state() != QProcess.NotRunning:
                    process.kill()
                    process.waitForFinished(1500)
            except Exception:                              # noqa: BLE001
                pass
        self._rec_process = None
        self._recording = False

    def _toast(self, message, kind="info", duration=2200):
        window = self.window()
        if hasattr(window, "toast"):
            window.toast(message, kind, duration)

    def _current_node_value(self):
        """当前要下发的节点值：输入框优先（用户可能敲完没按回车）。"""
        text = self.bright_value.text().strip()
        if text.isdigit():
            return max(0, min(self.node_max, int(text)))
        return self.bright_slider.value()

    def set_brightness(self):
        """走框架设置亮度（会被系统的亮度曲线处理）。

        输入框是**节点量程**（0..max_brightness），这里折算成框架的 0..255
        再下发——两条路径量程不同，以前直接把节点值当框架值发，等于写错了。
        """
        value = self._current_node_value()
        framework = self._to_framework(value)
        self.runner.run(
            'settings put system screen_brightness {}'.format(framework),
            "背光设置为 {}（节点 {} / {}，{:.0f}%）".format(
                framework, value, self.node_max, self._percent(value)))

    def set_brightness_node(self):
        """直接写背光 sysfs 节点（真实 PWM 值，需要 root）。

        节点位置跟平台有关，所以按 panel0-backlight → sprd_backlight 顺序试，
        第一个写成功就停；写不进去（没有节点 / 没 root）时错误信息会留在输出面板。
        写的是节点原值，不做折算。
        """
        value = self._current_node_value()
        self.runner.run(
            _write_all("brightness", value),
            "写背光节点 {} / {}（{:.0f}%）（{}）".format(
                value, self.node_max, self._percent(value),
                " 或 ".join(BACKLIGHT_DIRS)))

    def get_brightness(self):
        """读当前亮度：框架值 + 节点值（两个来源经常不一致，都看才知道谁在生效）。

        max_brightness 每次都会读——节点量程要靠它对，不能只在勾选时才读。
        """
        self.runner.run('settings get system screen_brightness',
                        "读取 settings 亮度")
        self.runner.run(BRIGHTNESS_READ, "读取背光节点 brightness",
                        on_result=self._on_brightness)
        self.runner.run(MAX_BRIGHTNESS_READ, "读取 max_brightness",
                        on_result=self._on_node_max)
        if self.bright_max_check.isChecked():
            self.runner.run(ACTUAL_BRIGHTNESS_READ, "读取 actual_brightness")

    def read_resolution(self):
        """读当前分辨率并填进「分辨率」下拉框。

        原来这里只 runner.run(...)，结果只进日志面板——_on_wm_size 明明能解析
        填框，却没接上（refresh_from_device 那条路是接了的）。现在补上回调。
        """
        self.runner.run("wm size", "读取分辨率",
                        on_result=self._on_wm_size)

    def apply_resolution(self):
        value = self.res_combo.currentText().strip()
        if value:
            self.runner.run(f'wm size {value}', f"分辨率设置为 {value}")

    def read_density(self):
        """读当前密度并填进「密度」下拉框。"""
        self.runner.run("wm density", "读取屏幕密度",
                        on_result=self._on_density)

    def _on_density(self, _code, output):
        """把 wm density 的结果填进密度框（优先 Override，其次 Physical）。"""
        override = physical = None
        for line in (output or "").splitlines():
            line = line.strip()
            if ":" not in line:
                continue
            head, _, value = line.partition(":")
            value = value.strip()
            if not value.isdigit():
                continue
            if "override" in head.lower():
                override = value
            elif "physical" in head.lower():
                physical = value
        value = override or physical
        if value:
            self.density_combo.setCurrentText(value)

    def apply_density(self):
        value = self.density_combo.currentText().strip()
        if not value:
            return
        if not value.isdigit():
            self._toast("密度要是数字（dpi），例如 320", "warning", 2800)
            return
        self.runner.run(f'wm density {value}', f"密度设置为 {value}")

    def apply_refresh_rate(self):
        value = self.fps_combo.currentText().strip()
        if value:
            self.runner.run(
                f'settings put system peak_refresh_rate {value}',
                f"刷新率设置为 {value}")

    def read_refresh_rate(self):
        """读当前刷新率并填进「刷新率」下拉框。"""
        self.runner.run(
            "dumpsys display | grep -m1 -o 'fps=[0-9.]*'",
            "读取刷新率",
            on_result=self._on_refresh_rate)

    def _on_refresh_rate(self, _code, output):
        """把 `fps=90.0` 这类输出填进刷新率框。

        grep -o 只会输出 `fps=<数字>` 一行；预设值是整数字符串
        （60/90/120/144），所以 90.0 要规整成 90，否则下拉框里匹配不上。
        """
        import re
        match = re.search(r"fps=([0-9.]+)", output or "")
        if not match:
            return
        raw = match.group(1)
        try:
            number = float(raw)
        except ValueError:
            return
        # 整数去掉小数点（90.0 → 90）；非整数保留（有些面板是 59.94）
        text = str(int(number)) if number.is_integer() else raw
        if text:
            self.fps_combo.setCurrentText(text)

    # DCS 读写节点、DCS 包构造与 ESD 重置已按 func-list / 用户要求移除：
    # 屏体写入现在统一走 Shell Tools 的自定义命令。

    def on_page_shown(self):
        """进页面就静默读一次设备状态：亮度量程、当前亮度、分辨率。

        以前这里只 setFocus，用户每次进来都得手动点「读取」。
        """
        self.bright_slider.setFocus()
        self.refresh_from_device(quiet=True)

    def stop_background(self):
        """用的是共享 runner，由 CommonToolsPage 统一停止。"""
        pass
