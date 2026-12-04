"""常用工具 · 性能 / 稳定性监控

定时采样 CPU 负载、内存占用、温度、电量、帧率与磁盘占用，绘制趋势曲线，
并统计掉帧与采样异常，用于长时间压测时快速判断设备状态。
"""

import csv
import os
import re
from datetime import datetime

from PyQt5.QtCore import Qt, QTimer, QRectF
from PyQt5.QtGui import QPainter, QColor, QPen, QFont
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QComboBox, QCheckBox, QTableWidget, QTableWidgetItem,
                             QHeaderView, QLabel, QAbstractItemView, QFileDialog,
                             QDialog, QDialogButtonBox, QFormLayout, QSpinBox,
                             QDoubleSpinBox)

import app_config
import theme
import toolchain
import ui_widgets as W


SAMPLE_COMMAND = (
    "echo CPU:$(cat /proc/loadavg); "
    "echo MEM:$(cat /proc/meminfo | head -3 | tr '\\n' ' '); "
    "echo TEMP:$(cat /sys/class/thermal/thermal_zone0/temp); "
    "echo BAT:$(dumpsys battery | grep level); "
    "echo FPS:$(dumpsys display | grep -m1 -o 'fps=[0-9.]*'); "
    "echo DF:$(df /data)"
)

SAMPLE_INTERVALS = [("2 秒", 2000), ("5 秒", 5000), ("10 秒", 10000)]
MAX_SAMPLES = 180

#: 阈值告警默认值；可在「阈值设置…」里改，保存到 DisplayTools.json 的 config 段
DEFAULT_THRESHOLDS = {
    "cpu_load": 3.0,   # CPU load（不是百分比）
    "mem": 90,         # 内存占用 %
    "temp": 70,        # 温度 °C
    "bat_min": 15,     # 电量低于此值告警
    "fps_min": 45,     # 帧率低于此值告警
    "data": 90,        # /data 占用 %
}
THRESHOLD_CONFIG_KEYS = {
    "cpu_load": "perf_alert_cpu_load",
    "mem": "perf_alert_mem",
    "temp": "perf_alert_temp",
    "bat_min": "perf_alert_bat_min",
    "fps_min": "perf_alert_fps_min",
    "data": "perf_alert_data",
}

SERIES_DEFS = [
    ("cpu", "CPU Load", theme.PRIMARY),
    ("mem", "内存 %", "#7c5cff"),
    ("temp", "温度 °C", theme.DANGER),
    ("bat", "电量 %", theme.SUCCESS),
]


class TrendChart(QWidget):
    """轻量趋势图：自绘折线，避免引入额外图表依赖。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.series = {key: [] for key, _label, _color in SERIES_DEFS}
        self.visible = {key: True for key, _label, _color in SERIES_DEFS}
        self.setMinimumHeight(120)
        self.setStyleSheet(
            f"background: {theme.SURFACE}; border: 1px solid {theme.BORDER};"
            f" border-radius: {theme.RADIUS_SM}px;")

    def set_visible(self, key, shown):
        self.visible[key] = shown
        self.update()

    def append(self, key, value):
        if value is None:
            return
        self.series[key].append(value)
        if len(self.series[key]) > MAX_SAMPLES:
            self.series[key] = self.series[key][-MAX_SAMPLES:]

    def clear(self):
        for key in self.series:
            self.series[key] = []
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect().adjusted(10, 10, -10, -18)
        if rect.width() <= 10 or rect.height() <= 10:
            return

        # ---- 网格 ----
        grid_pen = QPen(QColor(theme.BORDER))
        grid_pen.setWidth(1)
        painter.setPen(grid_pen)
        for i in range(5):
            y = rect.top() + rect.height() * i / 4
            painter.drawLine(int(rect.left()), int(y), int(rect.right()), int(y))

        # ---- 轴标签 ----
        font = QFont()
        font.setPointSize(8)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT_FAINT))
        for i in range(5):
            value = 100 - i * 25
            y = rect.top() + rect.height() * i / 4
            painter.drawText(int(rect.left()) + 2, int(y) - 3, f"{value}")

        values = [v for key in self.series if self.visible.get(key)
                  for v in self.series[key]]
        if not values:
            painter.setPen(QColor(theme.TEXT_FAINT))
            painter.drawText(rect, Qt.AlignCenter, "开始监控后显示趋势曲线")
            return

        total = max(len(self.series[key]) for key in self.series)
        if total < 2:
            total = 2

        def point_x(index):
            return rect.left() + rect.width() * index / (total - 1)

        def point_y(value):
            clamped = max(0.0, min(100.0, value))
            return rect.bottom() - rect.height() * clamped / 100.0

        # ---- 曲线 ----
        for key, _label, color in SERIES_DEFS:
            if not self.visible.get(key):
                continue
            data = self.series[key]
            if len(data) < 2:
                continue
            pen = QPen(QColor(color))
            pen.setWidth(2)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            offset = total - len(data)
            points = [(point_x(offset + i), point_y(v)) for i, v in enumerate(data)]
            for i in range(1, len(points)):
                painter.drawLine(
                    int(points[i - 1][0]), int(points[i - 1][1]),
                    int(points[i][0]), int(points[i][1]))


class PerfThresholdDialog(QDialog):
    """性能阈值设置对话框。"""

    def __init__(self, thresholds, parent=None):
        super(PerfThresholdDialog, self).__init__(parent)
        self.setWindowTitle("性能阈值设置")
        self.setMinimumWidth(420)
        self.setStyleSheet(theme.build_stylesheet())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)

        self.cpu_load = QDoubleSpinBox(self)
        self.cpu_load.setRange(0.5, 8.0)
        self.cpu_load.setDecimals(1)
        self.cpu_load.setSingleStep(0.1)
        self.cpu_load.setValue(float(thresholds.get("cpu_load", 3.0)))
        form.addRow("CPU load 超过", self.cpu_load)

        self.mem = QSpinBox(self)
        self.mem.setRange(1, 100)
        self.mem.setSuffix(" %")
        self.mem.setValue(int(thresholds.get("mem", 90)))
        form.addRow("内存占用超过", self.mem)

        self.temp = QSpinBox(self)
        self.temp.setRange(1, 120)
        self.temp.setSuffix(" °C")
        self.temp.setValue(int(thresholds.get("temp", 70)))
        form.addRow("温度超过", self.temp)

        self.bat_min = QSpinBox(self)
        self.bat_min.setRange(0, 100)
        self.bat_min.setSuffix(" %")
        self.bat_min.setValue(int(thresholds.get("bat_min", 15)))
        form.addRow("电量低于", self.bat_min)

        self.fps_min = QSpinBox(self)
        self.fps_min.setRange(1, 240)
        self.fps_min.setSuffix(" fps")
        self.fps_min.setValue(int(thresholds.get("fps_min", 45)))
        form.addRow("帧率低于", self.fps_min)

        self.data = QSpinBox(self)
        self.data.setRange(1, 100)
        self.data.setSuffix(" %")
        self.data.setValue(int(thresholds.get("data", 90)))
        form.addRow("Data 分区超过", self.data)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.button(QDialogButtonBox.Ok).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return {
            "cpu_load": round(self.cpu_load.value(), 1),
            "mem": self.mem.value(),
            "temp": self.temp.value(),
            "bat_min": self.bat_min.value(),
            "fps_min": self.fps_min.value(),
            "data": self.data.value(),
        }


class PerfSection(QWidget):
    """性能监控面板。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process = None
        self._running = False
        self.samples = []
        self.total_frames_gap = 0.0
        self.anomalies = 0
        self._alert_state = {}
        self.thresholds = self._load_thresholds()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._sample)
        self._build_ui()

    # ================= 界面 =================

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # ---- 控制栏 ----
        bar = W.Card("采样控制")
        row = bar.add_row()

        self.start_btn = W.accent_button("开始监控", "activity", bar)
        self.start_btn.clicked.connect(self.toggle)
        row.addWidget(self.start_btn)

        self.reset_btn = W.soft_button("清空数据", "trash", bar)
        self.reset_btn.clicked.connect(self.reset)
        row.addWidget(self.reset_btn)

        self.export_btn = W.soft_button("导出 CSV", "file", bar)
        self.export_btn.setToolTip("把当前采样记录导出成 CSV（Excel 可直接打开）")
        self.export_btn.clicked.connect(self.export_csv)
        row.addWidget(self.export_btn)

        row.addWidget(W.field_label("间隔", bar))
        self.interval_combo = QComboBox(bar)
        for label, _ms in SAMPLE_INTERVALS:
            self.interval_combo.addItem(label)
        self.interval_combo.setCurrentIndex(1)
        row.addWidget(self.interval_combo)

        row.addStretch()
        self.status_label = QLabel("未开始", bar)
        self.status_label.setStyleSheet(
            f"color: {theme.TEXT_FAINT}; font-size: 12px; background: transparent;")
        row.addWidget(self.status_label)

        # 曲线开关单独一行：和上方按钮挤在一行会把模块撑到 900px 以上
        series_row = bar.add_row()
        series_row.addWidget(W.field_label("曲线", bar))
        self.series_checks = {}
        for key, label, color in SERIES_DEFS:
            check = QCheckBox(label, bar)
            check.setChecked(True)
            check.setStyleSheet(f"color: {color}; font-weight: 600;")
            check.stateChanged.connect(
                lambda state, k=key: self.chart.set_visible(k, state == Qt.Checked))
            self.series_checks[key] = check
            series_row.addWidget(check)
        self.alert_check = QCheckBox("阈值告警", bar)
        self.alert_check.setChecked(True)
        self.alert_check.setToolTip(self._threshold_tooltip())
        series_row.addWidget(self.alert_check)

        self.threshold_btn = W.soft_button("阈值设置…", "settings", bar)
        self.threshold_btn.setToolTip("设置 CPU / 内存 / 温度 / 电量 / 帧率 / Data 告警阈值")
        self.threshold_btn.clicked.connect(self.open_thresholds)
        series_row.addWidget(self.threshold_btn)
        series_row.addStretch()
        layout.addWidget(bar)

        # ---- 指标卡 ----
        stats_card = W.Card("实时指标")
        grid = QGridLayout()
        grid.setSpacing(10)
        self.cards = {}
        card_defs = [
            ("cpu", "CPU 负载", ""),
            ("mem", "内存", " %"),
            ("temp", "温度", " °C"),
            ("bat", "电量", " %"),
            ("fps", "帧率", " fps"),
            ("df", "Data", " %"),
            ("gap", "掉帧", " 帧"),
            ("samples", "采样点", ""),
        ]
        for index, (key, label, unit) in enumerate(card_defs):
            card = W.StatCard(label, "--", unit, stats_card)
            self.cards[key] = card
            grid.addWidget(card, index // 4, index % 4)
        for col in range(4):
            grid.setColumnStretch(col, 1)
        stats_card.add_layout(grid)
        layout.addWidget(stats_card)

        # ---- 趋势图 ----
        chart_card = W.Card("趋势")
        chart_card.add_trailing(W.heading("最多保留 180 个采样点", chart_card))
        self.chart = TrendChart(chart_card)
        chart_card.add(self.chart, 1)
        layout.addWidget(chart_card, 3)

        # ---- 历史 ----
        history_card = W.Card("采样记录")
        self.table = QTableWidget(0, 7, history_card)
        self.table.setHorizontalHeaderLabels(
            ["时间", "CPU", "内存 %", "温度 °C", "电量 %", "帧率", "Data %"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setMinimumHeight(96)
        history_card.add(self.table, 1)
        layout.addWidget(history_card, 2)

    # ================= 采样 =================

    def toggle(self):
        if self._running:
            self.stop()
        else:
            self.start()

    def start(self):
        self._running = True
        self.start_btn.setText("停止监控")
        self.start_btn.setProperty("accent", False)
        self.start_btn.setProperty("danger", True)
        self._restyle(self.start_btn)
        interval = SAMPLE_INTERVALS[self.interval_combo.currentIndex()][1]
        self._timer.start(interval)
        self._sample()

    def stop(self):
        self._running = False
        self._timer.stop()
        self.start_btn.setText("开始监控")
        self.start_btn.setProperty("danger", False)
        self.start_btn.setProperty("accent", True)
        self._restyle(self.start_btn)
        self.status_label.setText(f"已停止 · 共 {len(self.samples)} 个采样点")

    @staticmethod
    def _restyle(widget):
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    # ---------- 阈值 ----------

    def _load_thresholds(self):
        cfg = app_config.config()
        result = dict(DEFAULT_THRESHOLDS)
        for key, config_key in THRESHOLD_CONFIG_KEYS.items():
            raw = cfg.get(config_key, "")
            try:
                result[key] = (float(raw) if key == "cpu_load"
                               else int(float(raw)))
            except (TypeError, ValueError):
                pass
        return result

    def _threshold_tooltip(self):
        t = self.thresholds
        return ("CPU load≥{:.1f}、内存≥{}%、温度≥{}°C、电量≤{}%、"
                "帧率<{}fps、Data≥{}%；只在刚越过阈值时提示一次").format(
                    t["cpu_load"], t["mem"], t["temp"], t["bat_min"],
                    t["fps_min"], t["data"])

    def set_thresholds(self, values):
        merged = dict(DEFAULT_THRESHOLDS)
        merged.update(self.thresholds)
        merged.update(values)
        self.thresholds = merged
        app_config.config().update(**{
            THRESHOLD_CONFIG_KEYS[key]: merged[key]
            for key in DEFAULT_THRESHOLDS})
        self.alert_check.setToolTip(self._threshold_tooltip())
        self._alert_state = {}
        return merged

    def open_thresholds(self):
        dialog = PerfThresholdDialog(self.thresholds, self)
        if dialog.exec_() == QDialog.Accepted:
            self.set_thresholds(dialog.values())
            self.status_label.setText("阈值已更新")

    def reset(self):
        self.samples = []
        self.total_frames_gap = 0.0
        self.anomalies = 0
        self._alert_state = {}
        self.chart.clear()
        self.table.setRowCount(0)
        for card in self.cards.values():
            card.set_value("--", "muted")
        self.status_label.setText("已清空")

    def _sample(self):
        from PyQt5.QtCore import QProcess
        if self._process is not None and self._process.state() != QProcess.NotRunning:
            return
        self._process = QProcess(self)
        program, args = toolchain.adb_program_args(["shell", SAMPLE_COMMAND])
        self._process.setProgram(program)
        self._process.setArguments(args)
        self._process.setProcessChannelMode(QProcess.MergedChannels)
        self._process.finished.connect(self._on_sample_done)
        self._process.start()
    def _on_sample_done(self, _code, _status):
        if self._process is None:
            return
        output = bytes(self._process.readAllStandardOutput()).decode(errors='replace')
        sample = self._parse(output)
        if sample is None:
            self.anomalies += 1
            connected = self.anomalies < 3
            self.status_label.setText(
                "读取失败，请确认 adb 连接" if not connected else "等待设备…")
            if self.anomalies >= 3 and self._running:
                self.stop()
            return

        self.anomalies = 0
        self.samples.append(sample)
        if len(self.samples) > MAX_SAMPLES:
            self.samples = self.samples[-MAX_SAMPLES:]

        for key, _label, _color in SERIES_DEFS:
            self.chart.append(key, sample.get(key))
        self.chart.update()

        self._update_cards(sample)
        self._check_alerts(sample)
        self._append_table(sample)
        self.status_label.setText(
            f"监控中 · {len(self.samples)} 个采样点 · 掉帧累计 "
            f"{self.total_frames_gap:.0f} 帧")

    # ================= 解析 =================

    def _parse(self, output):
        if not output.strip():
            return None
        sample = {
            "time": self._now(),
            "cpu": None, "mem": None, "temp": None,
            "bat": None, "fps": None, "df": None,
        }

        load = re.search(r"CPU:\s*([\d.]+)", output)
        if load:
            sample["cpu"] = min(float(load.group(1)) * 100.0, 100.0 * 4)

        mem_total = re.search(r"MemTotal:\s*(\d+)", output)
        mem_avail = re.search(r"MemAvailable:\s*(\d+)", output)
        if mem_total and mem_avail:
            total = int(mem_total.group(1))
            available = int(mem_avail.group(1))
            if total:
                sample["mem"] = (total - available) / total * 100.0

        temp = re.search(r"TEMP:\s*(\d+)", output)
        if temp:
            raw = float(temp.group(1))
            sample["temp"] = raw / 1000.0 if raw > 1000 else raw

        bat = re.search(r"level:\s*(\d+)", output)
        if bat:
            sample["bat"] = float(bat.group(1))

        fps = re.search(r"FPS:\s*fps=([\d.]+)", output)
        if fps:
            sample["fps"] = float(fps.group(1))

        df_lines = [ln for ln in output.splitlines() if ln.startswith('/data') or ' /data' in ln]
        if df_lines:
            parts = df_lines[-1].split()
            try:
                sample["df"] = float(parts[4].rstrip('%'))
            except (IndexError, ValueError):
                pass

        if all(sample[k] is None for k in ("cpu", "mem", "temp", "bat", "fps", "df")):
            return None
        return sample

    @staticmethod
    def _now():
        from datetime import datetime
        return datetime.now().strftime("%H:%M:%S")

    def _update_cards(self, sample):
        cpu = sample.get("cpu")
        if cpu is not None:
            load1 = cpu / 100.0
            tone = "bad" if load1 >= 3.0 else ("warn" if load1 >= 1.5 else "ok")
            self.cards["cpu"].set_value(f"{load1:.2f}", tone)

        mem = sample.get("mem")
        if mem is not None:
            tone = "bad" if mem >= 90 else ("warn" if mem >= 75 else "ok")
            self.cards["mem"].set_value(f"{mem:.0f}", tone)

        temp = sample.get("temp")
        if temp is not None:
            tone = "bad" if temp >= 70 else ("warn" if temp >= 55 else "ok")
            self.cards["temp"].set_value(f"{temp:.1f}", tone)

        bat = sample.get("bat")
        if bat is not None:
            tone = "bad" if bat <= 15 else ("warn" if bat <= 30 else "ok")
            self.cards["bat"].set_value(f"{bat:.0f}", tone)

        fps = sample.get("fps")
        if fps is not None:
            self.cards["fps"].set_value(f"{fps:.0f}", "ok" if fps >= 55 else "warn")
            if fps < 55:
                self.total_frames_gap += (60.0 - fps)
            self.cards["gap"].set_value(f"{self.total_frames_gap:.0f}",
                                        "bad" if self.total_frames_gap > 120 else
                                        ("warn" if self.total_frames_gap > 30 else "ok"))
        df = sample.get("df")
        if df is not None:
            tone = "bad" if df >= 90 else ("warn" if df >= 75 else "ok")
            self.cards["df"].set_value(f"{df:.0f}", tone)

        self.cards["samples"].set_value(str(len(self.samples)))

    def _check_alerts(self, sample):
        """跨过阈值时提示一次；回落到阈值内后重置状态。"""
        if not self.alert_check.isChecked():
            return []
        t = self.thresholds
        cpu = sample.get("cpu")
        mem = sample.get("mem")
        temp = sample.get("temp")
        bat = sample.get("bat")
        fps = sample.get("fps")
        df = sample.get("df")
        checks = [
            ("cpu", cpu is not None and cpu / 100.0 >= t["cpu_load"],
             "CPU 负载偏高：{:.2f}".format(cpu / 100.0 if cpu else 0)),
            ("mem", mem is not None and mem >= t["mem"],
             "内存占用偏高：{:.0f}%".format(mem or 0)),
            ("temp", temp is not None and temp >= t["temp"],
             "温度偏高：{:.1f}°C".format(temp or 0)),
            ("bat", bat is not None and bat <= t["bat_min"],
             "电量偏低：{:.0f}%".format(bat or 0)),
            ("fps", fps is not None and fps < t["fps_min"],
             "帧率偏低：{:.0f} fps".format(fps or 0)),
            ("df", df is not None and df >= t["data"],
             "Data 分区占用偏高：{:.0f}%".format(df or 0)),
        ]
        fired = []
        for key, triggered, message in checks:
            if triggered and not self._alert_state.get(key):
                self._alert_state[key] = True
                fired.append(message)
                window = self.window()
                if hasattr(window, "toast"):
                    window.toast(message, "warning", 4200)
            elif not triggered:
                self._alert_state[key] = False
        return fired

    def _csv_rows(self):
        """当前采样记录的 CSV 行（表头 + 数据）。"""
        rows = [["时间", "CPU", "内存 %", "温度 °C", "电量 %", "帧率", "Data %"]]
        for sample in self.samples:
            rows.append([
                sample.get("time", ""),
                "{:.2f}".format(sample["cpu"] / 100.0)
                if sample.get("cpu") is not None else "",
                "{:.0f}".format(sample["mem"])
                if sample.get("mem") is not None else "",
                "{:.1f}".format(sample["temp"])
                if sample.get("temp") is not None else "",
                "{:.0f}".format(sample["bat"])
                if sample.get("bat") is not None else "",
                "{:.0f}".format(sample["fps"])
                if sample.get("fps") is not None else "",
                "{:.0f}".format(sample["df"])
                if sample.get("df") is not None else "",
            ])
        return rows

    def export_csv(self):
        if not self.samples:
            self.status_label.setText("还没有采样数据，先点「开始监控」")
            return None
        default = os.path.join(
            os.path.expanduser("~"),
            "DisplayTools_perf_{:%Y%m%d_%H%M%S}.csv".format(datetime.now()))
        path, _ = QFileDialog.getSaveFileName(
            self, "导出性能采样", default, "CSV 文件 (*.csv)")
        if not path:
            return None
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as handle:
                csv.writer(handle).writerows(self._csv_rows())
        except Exception as exc:                            # noqa: BLE001
            self.status_label.setText("导出失败：{}".format(exc))
            return None
        self.status_label.setText("已导出 {} 个采样点".format(len(self.samples)))
        window = self.window()
        if hasattr(window, "toast"):
            window.toast("性能采样已导出：{}".format(path), "success", 3600)
        return path

    def _append_table(self, sample):
        row = self.table.rowCount()
        self.table.insertRow(row)
        values = [
            sample.get("time", ""),
            f"{sample['cpu'] / 100.0:.2f}" if sample.get("cpu") is not None else "--",
            f"{sample['mem']:.0f}" if sample.get("mem") is not None else "--",
            f"{sample['temp']:.1f}" if sample.get("temp") is not None else "--",
            f"{sample['bat']:.0f}" if sample.get("bat") is not None else "--",
            f"{sample['fps']:.0f}" if sample.get("fps") is not None else "--",
            f"{sample['df']:.0f}" if sample.get("df") is not None else "--",
        ]
        for col, text in enumerate(values):
            item = QTableWidgetItem(text)
            item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, col, item)
        self.table.scrollToBottom()
        while self.table.rowCount() > MAX_SAMPLES:
            self.table.removeRow(0)

    def on_page_shown(self):
        if not self.samples:
            self.status_label.setText("未开始 · 点击「开始监控」采集数据")

    def stop_sampling(self):
        self.stop()
        # 采样用的 QProcess 也要收掉，否则退出时会报
        # "QProcess: Destroyed while process is still running"
        process = getattr(self, "_process", None)
        if process is not None:
            try:
                from PyQt5.QtCore import QProcess
                if process.state() != QProcess.NotRunning:
                    process.kill()
                    process.waitForFinished(1500)
            except Exception:
                pass