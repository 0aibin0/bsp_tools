"""常用工具 · 触摸调试

坐标注入（点击 / 长按 / 双击 / 滑动，预设按设备真实分辨率换算）、按键注入、
触摸可视化开关（划线界面 / 指针位置，带状态回显）、触摸事件抓取（可解析成列表、
导出 CSV）、录制 / 回放（自动落盘 + 最近录制 + 倍速）。

设计要点：
- 预设坐标不再写死 1080×2400：进模块读一次 `wm size`，四角与中心按比例算；
- 坐标注入合并成一张卡（分段按钮切换模式），一屏能放下全部功能；
- 「电源键」只在侧边栏快捷操作里保留一份（界面精简原则），本页不再重复。
"""

import csv
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime

from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (QButtonGroup, QComboBox, QCheckBox, QDialog,
                             QFileDialog, QGridLayout, QHBoxLayout, QLabel,
                             QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                             QSpinBox, QVBoxLayout, QWidget)

import app_data
import theme
import toolchain
import ui_widgets as W
from command_runner import CommandRunner

# 触摸可视化开关（系统设置项，1 开 0 关，不需要 root）
TOUCH_SWITCHES = [
    ("show_touches", "划线界面", "触摸时显示白色圆圈轨迹"),
    ("pointer_location", "指针位置", "屏幕顶部显示实时坐标"),
]

#: 坐标预设的边距（像素）：四角离屏幕边缘留这么多，避免点到手势区/圆角
EDGE_MARGIN = 50

#: 抓取时长可选值（秒）
CAPTURE_SECONDS = [3, 5, 10]

#: 回放倍速
REPLAY_SPEEDS = [("0.5x", 0.5), ("1x", 1.0), ("2x", 2.0)]

#: 常用键别名 → KEYCODE（输入 home / 26 都能用）
KEY_ALIASES = {
    "home": "KEYCODE_HOME", "返回": "KEYCODE_BACK", "back": "KEYCODE_BACK",
    "menu": "KEYCODE_MENU", "菜单": "KEYCODE_MENU",
    "power": "KEYCODE_POWER", "电源": "KEYCODE_POWER",
    "wakeup": "KEYCODE_WAKEUP", "唤醒": "KEYCODE_WAKEUP",
    "enter": "KEYCODE_ENTER", "确认": "KEYCODE_ENTER",
    "up": "KEYCODE_DPAD_UP", "down": "KEYCODE_DPAD_DOWN",
    "left": "KEYCODE_DPAD_LEFT", "right": "KEYCODE_DPAD_RIGHT",
    "appswitch": "KEYCODE_APP_SWITCH", "最近": "KEYCODE_APP_SWITCH",
}

#: getevent -t 的一行（时间戳 / 设备 / type / code / value）
_GETEVENT_RE = re.compile(
    r"\[\s*([0-9.]+)\]\s+(/dev/input/event\d+):\s+"
    r"([0-9a-fA-F]{4})\s+([0-9a-fA-F]{4})\s+([0-9a-fA-F]+)")
#: 回放时只重放触摸相关事件（SYN / KEY / ABS），避免把电源键等一起回放
_REPLAY_TYPES = {0, 1, 3}
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

#: wm size 的输出：`Physical size: 1080x2400` / `Override size: 720x1600`
_WM_SIZE_RE = re.compile(r"(?:Physical|Override)\s+size:\s*(\d+)\s*x\s*(\d+)",
                         re.IGNORECASE)


def parse_getevent(output):
    """把 `getevent -t` 输出解析成事件字典列表。"""
    events = []
    for line in (output or "").splitlines():
        match = _GETEVENT_RE.search(line)
        if not match:
            continue
        try:
            events.append({
                "t": float(match.group(1)),
                "dev": match.group(2),
                "type": int(match.group(3), 16),
                "code": int(match.group(4), 16),
                "value": int(match.group(5), 16),
            })
        except ValueError:
            continue
    return events


def build_replay_script(events, sleep_threshold=0.005, speed=1.0):
    """根据录制事件生成设备端 sh 脚本（sendevent + 按时间差 sleep）。

    speed：倍速回放，2.0 表示两倍速（sleep 时间除以 2）。只影响 `sleep`，
    不影响事件顺序。
    """
    speed = float(speed or 1.0)
    if speed <= 0:
        speed = 1.0
    selected = [event for event in (events or [])
                if int(event.get("type", -1)) in _REPLAY_TYPES]
    if not selected:
        return ""
    lines = ["#!/system/bin/sh"]
    previous = float(selected[0].get("t", 0) or 0)
    for event in selected:
        try:
            current = float(event.get("t", 0) or 0)
        except (TypeError, ValueError):
            continue
        delta = (current - previous) / speed
        previous = current
        if delta >= sleep_threshold:
            lines.append("sleep {:.3f}".format(min(delta, 1.0)))
        lines.append("sendevent {} {} {} {}".format(
            event["dev"], event["type"], event["code"], event["value"]))
    return "\n".join(lines) + "\n" if len(lines) > 1 else ""


def save_touch_recording(path, events):
    """保存录制；返回写入的事件数。"""
    payload = {
        "version": 1,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "events": list(events or []),
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    return len(payload["events"])


def load_touch_recording(path):
    """读取录制文件；格式不对抛 ValueError。"""
    with open(path, "r", encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict) or not isinstance(raw.get("events"), list):
        raise ValueError("不是有效的触摸录制文件")
    return [event for event in raw["events"] if isinstance(event, dict)]


def touch_presets(size):
    """按设备分辨率算点击预设；size=(w, h)，无效时回退 1080×2400。"""
    try:
        width, height = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError):
        width, height = 1080, 2400
    if width < 2 * EDGE_MARGIN or height < 2 * EDGE_MARGIN:
        width, height = 1080, 2400
    return [
        ("中心点", (width // 2, height // 2)),
        ("左上角", (EDGE_MARGIN, EDGE_MARGIN)),
        ("右上角", (width - EDGE_MARGIN, EDGE_MARGIN)),
        ("左下角", (EDGE_MARGIN, height - EDGE_MARGIN)),
        ("右下角", (width - EDGE_MARGIN, height - EDGE_MARGIN)),
    ]


def swipe_presets(size):
    """按设备分辨率算四个方向的滑动坐标。"""
    try:
        width, height = int(size[0]), int(size[1])
    except (TypeError, ValueError, IndexError):
        width, height = 1080, 2400
    if width < 2 * EDGE_MARGIN or height < 2 * EDGE_MARGIN:
        width, height = 1080, 2400
    cx, cy = width // 2, height // 2
    quarter_h, three_quarter_h = height // 4, height * 3 // 4
    quarter_w, three_quarter_w = width // 4, width * 3 // 4
    return [
        ("上滑", (cx, three_quarter_h, cx, quarter_h)),
        ("下滑", (cx, quarter_h, cx, three_quarter_h)),
        ("左滑", (three_quarter_w, cy, quarter_w, cy)),
        ("右滑", (quarter_w, cy, three_quarter_w, cy)),
    ]


def normalize_key(text):
    """把 `home` / `返回` / `26` 统一成 `input keyevent` 能吃的写法。"""
    raw = (text or "").strip()
    if not raw:
        return ""
    lowered = raw.lower()
    if lowered in KEY_ALIASES:
        return KEY_ALIASES[lowered]
    if raw.isdigit():
        return raw
    if lowered.startswith("keycode_"):
        return raw.upper()
    return raw.upper()


def format_events(events):
    """事件列表 → 可读文本行（时间 / 设备 / type / code / value）。"""
    lines = []
    for event in events or []:
        lines.append("{:>10.3f}  {:<20} type={:<2} code={:<4} value={}".format(
            float(event.get("t", 0.0)), event.get("dev", "?"),
            event.get("type", -1), event.get("code", -1), event.get("value", 0)))
    return lines


def write_events_csv(path, events):
    """事件列表写 CSV；返回写入行数。"""
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["t", "dev", "type", "code", "value"])
        for event in events or []:
            writer.writerow([event.get("t"), event.get("dev"), event.get("type"),
                             event.get("code"), event.get("value")])
    return len(events or [])


class _GeteventWorker(QThread):
    """录制 getevent -t：到点自动结束，也可以手动 stop()。"""

    done = pyqtSignal(bool, str, list)

    def __init__(self, seconds, parent=None):
        super(_GeteventWorker, self).__init__(parent)
        self._seconds = int(seconds)
        self._proc = None
        self._stopping = False

    def run(self):
        program, args = toolchain.adb_program_args(
            ["shell", "timeout", str(self._seconds), "getevent", "-t"])
        try:
            self._proc = subprocess.Popen(
                [program] + args, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, creationflags=_CREATE_NO_WINDOW)
            output, _ = self._proc.communicate(timeout=self._seconds + 6)
        except subprocess.TimeoutExpired:
            self.stop()
            output = b""
        except Exception as exc:                            # noqa: BLE001
            self.done.emit(False, "录制失败：{}".format(exc), [])
            return
        text = (output or b"").decode(errors="replace")
        events = parse_getevent(text)
        if not events:
            self.done.emit(False,
                           "没有抓到触摸事件；确认已打开触摸上报 / adb 权限正常",
                           [])
            return
        self.done.emit(True, "抓到 {} 个触摸事件".format(len(events)), events)

    def stop(self):
        self._stopping = True
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.terminate()
            except Exception:                              # noqa: BLE001
                pass


class _TouchReplayWorker(QThread):
    """把录制事件写成设备端脚本，push 到 /data/local/tmp 后执行。"""

    done = pyqtSignal(bool, str)

    def __init__(self, events, speed=1.0, parent=None):
        super(_TouchReplayWorker, self).__init__(parent)
        self._events = list(events or [])
        self._speed = float(speed or 1.0)

    def run(self):
        script = build_replay_script(self._events, speed=self._speed)
        if not script:
            self.done.emit(False, "录制里没有可回放的触摸事件")
            return
        local = None
        remote = "/data/local/tmp/displaytools_touch_replay.sh"
        adb = toolchain.exe_path("adb")
        args = toolchain.serial_args()
        try:
            handle = tempfile.NamedTemporaryFile(
                mode="w", suffix=".sh", delete=False, encoding="utf-8")
            local = handle.name
            handle.write(script)
            handle.close()

            pushed = subprocess.run(
                [adb] + args + ["push", local, remote],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=15, creationflags=_CREATE_NO_WINDOW)
            if pushed.returncode != 0:
                self.done.emit(
                    False, "推送回放脚本失败：{}".format(
                        pushed.stdout.decode(errors="replace").strip()))
                return
            played = subprocess.run(
                [adb] + args + ["shell", "sh", remote],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=60, creationflags=_CREATE_NO_WINDOW)
            output = played.stdout.decode(errors="replace").strip()
            if played.returncode == 0:
                self.done.emit(True, "回放完成（{}）".format(
                    output[-200:] if output else "无输出"))
            else:
                self.done.emit(False, "回放失败：{}".format(
                    output[-300:] or "退出码 {}".format(played.returncode)))
        except Exception as exc:                            # noqa: BLE001
            self.done.emit(False, "回放失败：{}".format(exc))
        finally:
            try:
                subprocess.run(
                    [adb] + args + ["shell", "rm", "-f", remote],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=8, creationflags=_CREATE_NO_WINDOW)
            except Exception:                              # noqa: BLE001
                pass
            if local:
                try:
                    os.remove(local)
                except OSError:
                    pass


class _ScreenSizeWorker(QThread):
    """读设备真实分辨率（wm size）。"""

    done = pyqtSignal(object)

    def run(self):
        program, args = toolchain.adb_program_args(["shell", "wm", "size"])
        try:
            completed = subprocess.run(
                [program] + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=15, creationflags=_CREATE_NO_WINDOW)
            text = completed.stdout.decode(errors="replace")
        except Exception:                                  # noqa: BLE001
            self.done.emit(None)
            return
        matches = _WM_SIZE_RE.findall(text)
        if not matches:
            self.done.emit(None)
            return
        width, height = matches[-1]           # Override 在后，优先用 Override
        self.done.emit((int(width), int(height)))


class _ScreencapWorker(QThread):
    """抓一张设备截图（adb exec-out screencap -p），用于点选坐标。"""

    done = pyqtSignal(bool, object)

    def run(self):
        program, args = toolchain.adb_program_args(["exec-out", "screencap", "-p"])
        try:
            completed = subprocess.run(
                [program] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=30, creationflags=_CREATE_NO_WINDOW)
        except Exception as exc:                           # noqa: BLE001
            self.done.emit(False, "截图失败：{}".format(exc))
            return
        data = completed.stdout or b""
        if completed.returncode != 0 or not data.startswith(b"\x89PNG"):
            self.done.emit(False, "截图失败：{}".format(
                (completed.stderr or b"").decode(errors="replace")[:120]))
            return
        self.done.emit(True, data)


class _ScreenshotPicker(QDialog):
    """显示截图，点哪里就返回哪里的设备像素坐标。"""

    def __init__(self, png_bytes, parent=None):
        super(_ScreenshotPicker, self).__init__(parent)
        self.setWindowTitle("点选坐标（点哪就填哪）")
        self.picked = None
        self._pixmap = QPixmap()
        self._pixmap.loadFromData(png_bytes)
        self._scale = 1.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.label = QLabel(self)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setCursor(Qt.CrossCursor)
        self.label.mousePressEvent = self._on_click
        layout.addWidget(self.label)

        hint = QLabel("原图 {}×{}；点选后会把坐标填到 X / Y".format(
            self._pixmap.width(), self._pixmap.height()), self)
        hint.setStyleSheet("color:%s;background:transparent;font-size:12px;"
                           % theme.TEXT_MUTED)
        layout.addWidget(hint)
        self._fit()

    def _fit(self):
        if self._pixmap.isNull():
            return
        max_w, max_h = 860, 640
        ratio = min(max_w / float(self._pixmap.width()),
                    max_h / float(self._pixmap.height()), 1.0)
        self._scale = ratio
        scaled = self._pixmap.scaled(
            int(self._pixmap.width() * ratio), int(self._pixmap.height() * ratio),
            Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.label.setPixmap(scaled)
        self.resize(scaled.width() + 40, scaled.height() + 90)

    def _on_click(self, event):
        if self._pixmap.isNull() or self._scale <= 0:
            return
        point = event.pos()
        x = int(point.x() / self._scale)
        y = int(point.y() / self._scale)
        x = max(0, min(x, self._pixmap.width() - 1))
        y = max(0, min(y, self._pixmap.height() - 1))
        self.picked = (x, y)
        self.accept()


class TouchSection(QWidget):
    """触摸 / 输入调试。"""

    def __init__(self, parent=None):
        super(TouchSection, self).__init__(parent)
        self.runner = CommandRunner(self, title="命令输出")
        self._record_worker = None
        self._replay_worker = None
        self._size_worker = None
        self._cap_worker = None
        self._size = app_data.data().get_section("touch_screen") or None
        self._mode = "tap"
        self._durations = {"tap": 300, "long": 800, "swipe": 300}
        self._events = []
        self.swipe_boxes = []
        self._build_ui()

    # ================= 界面 =================

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # 坐标注入独占一行（预设 5 个 + 取点按钮放得下），按键与可视化并排
        layout.addWidget(self._build_inject_card())

        mid = QHBoxLayout()
        mid.setSpacing(10)
        mid.addWidget(self._build_key_card(), 1)
        mid.addWidget(self._build_switch_card(), 1)
        layout.addLayout(mid)

        layout.addWidget(self._build_capture_card())
        layout.addStretch()

    # ---------- 坐标注入 ----------

    def _build_inject_card(self):
        card = W.Card("坐标注入")
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        # 第 0 行：模式分段 + 注入 + 截图取点
        mode_box = QHBoxLayout()
        mode_box.setSpacing(6)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_buttons = {}
        for index, (key, label) in enumerate(
                (("tap", "点击"), ("long", "长按"), ("double", "双击"), ("swipe", "滑动"))):
            btn = QPushButton(label, card)
            btn.setCheckable(True)
            btn.setProperty("segment", True)
            btn.setChecked(key == self._mode)
            btn.clicked.connect(lambda _c=False, k=key: self._set_mode(k))
            self._mode_group.addButton(btn, index)
            self._mode_buttons[key] = btn
            mode_box.addWidget(btn)
        grid.addLayout(mode_box, 0, 0, 1, 3)

        self.inject_btn = W.accent_button("执行", "activity", card)
        self.inject_btn.setToolTip("按当前模式把坐标注入到设备")
        self.inject_btn.clicked.connect(self.do_inject)
        grid.addWidget(self.inject_btn, 0, 3, 1, 2)

        self.pick_btn = W.soft_button("截图取点", "monitor", card)
        self.pick_btn.setToolTip("抓一张设备截图，点哪就把坐标填进 X / Y")
        self.pick_btn.clicked.connect(self.pick_from_screenshot)
        grid.addWidget(self.pick_btn, 0, 5, 1, 2)

        # 第 1 行：点击 / 长按 / 双击的 X、Y、时长
        self.tap_fields = []
        for column, (label, attr, value, low, high) in enumerate(
                (("X", "tap_x", 540, 0, 99999), ("Y", "tap_y", 1200, 0, 99999),
                 ("时长ms", "tap_duration", 800, 100, 5000))):
            field = W.field_label(label, card)
            box = QSpinBox(card)
            box.setRange(low, high)
            box.setValue(value)
            box.setMinimumHeight(28)
            setattr(self, attr, box)
            grid.addWidget(field, 1, column * 2)
            grid.addWidget(box, 1, column * 2 + 1)
            self.tap_fields.extend([field, box])

        # 第 2 行：滑动的 X1/Y1 → X2/Y2（复用「时长ms」）
        self.swipe_fields = []
        for column, label in enumerate(("X1", "Y1", "X2", "Y2")):
            field = W.field_label(label, card)
            box = QSpinBox(card)
            box.setRange(0, 99999)
            box.setMinimumHeight(28)
            box.setMinimumWidth(76)
            self.swipe_boxes.append(box)
            grid.addWidget(field, 2, column * 2)
            grid.addWidget(box, 2, column * 2 + 1)
            self.swipe_fields.extend([field, box])

        # 第 3 行：快捷位置（按钮只建一次，切换模式时改文字/提示）
        grid.addWidget(W.field_label("快捷位置", card), 3, 0)
        self._preset_buttons = []
        for index in range(5):
            btn = W.soft_button("", None, card)
            btn.setMinimumWidth(74)
            btn.clicked.connect(lambda _c=False, i=index: self._on_preset_clicked(i))
            grid.addWidget(btn, 3, 1 + index)
            self._preset_buttons.append(btn)

        # 第 4 行：当前分辨率 + 刷新
        self.size_label = QLabel(self._size_text(), card)
        self.size_label.setStyleSheet(
            "color:%s;background:transparent;font-size:12px;" % theme.TEXT_MUTED)
        grid.addWidget(self.size_label, 4, 0, 1, 4)
        refresh_btn = W.soft_button("刷新", "refresh", card)
        refresh_btn.setToolTip("读取设备真实分辨率，快捷位置按它换算")
        refresh_btn.clicked.connect(self.refresh_screen_size)
        grid.addWidget(refresh_btn, 4, 4, 1, 3)

        grid.setColumnStretch(6, 1)
        card.add_layout(grid)
        self._set_mode(self._mode)
        return card

    def _build_key_card(self):
        card = W.Card("按键注入")

        row = card.add_row()
        row.addWidget(W.field_label("keyevent", card))
        self.key_input = QLineEdit(card)
        self.key_input.setPlaceholderText("键名或键码，例如 HOME / 26")
        self.key_input.setMinimumHeight(28)
        self.key_input.returnPressed.connect(self.send_key)
        row.addWidget(self.key_input, 1)

        send_btn = W.accent_button("发送", None, card)
        send_btn.clicked.connect(self.send_key)
        row.addWidget(send_btn)

        # 常用键排成 2 行网格；「电源」只在侧边栏快捷操作里保留一份，这里不再重复
        key_grid = QGridLayout()
        key_grid.setSpacing(6)
        for index, (label, key) in enumerate(
                (("返回", "KEYCODE_BACK"), ("主页", "KEYCODE_HOME"),
                 ("菜单", "KEYCODE_MENU"), ("唤醒", "KEYCODE_WAKEUP"),
                 ("音量+", "KEYCODE_VOLUME_UP"), ("音量-", "KEYCODE_VOLUME_DOWN"),
                 ("最近", "KEYCODE_APP_SWITCH"))):
            btn = W.soft_button(label, None, card)
            btn.setToolTip(key)
            btn.clicked.connect(lambda _c=False, k=key: self.send_key(k))
            key_grid.addWidget(btn, index // 4, index % 4)
        for col in range(4):
            key_grid.setColumnStretch(col, 1)
        card.add_layout(key_grid)
        card.add(W.heading("输入 home / back / 26 都可以；会自动补成 KEYCODE。", card))
        return card

    def _build_switch_card(self):
        """触摸可视化开关：开/关 + 当前状态回显。"""
        card = W.Card("触摸可视化")
        self._switch_chips = {}

        for key, label, tip in TOUCH_SWITCHES:
            row = card.add_row()
            row.addWidget(W.field_label(label, card))
            on_btn = QPushButton("开", card)
            on_btn.setProperty("segment", True)
            on_btn.setCheckable(True)
            on_btn.setToolTip("{}\nsettings put system {} 1".format(tip, key))
            on_btn.clicked.connect(
                lambda _c=False, k=key, l=label: self.set_touch_switch(k, l, True))
            row.addWidget(on_btn)
            off_btn = QPushButton("关", card)
            off_btn.setProperty("segment", True)
            off_btn.setCheckable(True)
            off_btn.setToolTip("settings put system {} 0".format(key))
            off_btn.clicked.connect(
                lambda _c=False, k=key, l=label: self.set_touch_switch(k, l, False))
            row.addWidget(off_btn)
            chip = QLabel("当前：未知", card)
            chip.setObjectName("statusChip")
            row.addWidget(chip)
            self._switch_chips[key] = {"chip": chip, "on": on_btn, "off": off_btn}
            row.addStretch()

        read_btn = W.soft_button("读取状态", "refresh", card)
        read_btn.setToolTip("读取两个开关的当前值")
        read_btn.clicked.connect(self.read_touch_switches)
        card.add(read_btn)
        card.add(W.heading(
            "划线界面 = show_touches（触摸显示圆圈），指针位置 = pointer_location"
            "（顶部显示坐标）；调试完记得关闭。", card))
        return card

    def _build_capture_card(self):
        """事件抓取 + 录制/回放合并成一张卡，右侧同一个结果框。"""
        card = W.Card("触摸事件抓取 / 录制")

        row = card.add_row()
        row.addWidget(W.field_label("抓取", card))
        self.capture_seconds = QComboBox(card)
        for seconds in CAPTURE_SECONDS:
            self.capture_seconds.addItem("{} s".format(seconds), seconds)
        self.capture_seconds.setCurrentIndex(1)
        self.capture_seconds.setMinimumWidth(70)
        row.addWidget(self.capture_seconds)

        self.capture_btn = W.accent_button("抓取事件", "activity", card)
        self.capture_btn.setToolTip("getevent -lt 抓取指定时长，结果解析成列表")
        self.capture_btn.clicked.connect(self.capture_events)
        row.addWidget(self.capture_btn)

        self.capture_stop_btn = W.soft_button("停止", "stop", card)
        self.capture_stop_btn.setEnabled(False)
        self.capture_stop_btn.clicked.connect(self.stop_capture)
        row.addWidget(self.capture_stop_btn)

        self.axis_check = QCheckBox("仅触摸轴", card)
        self.axis_check.setChecked(True)
        self.axis_check.setToolTip("只保留 ABS_MT 触摸轴与 SYN_REPORT")
        row.addWidget(self.axis_check)

        self.copy_btn = W.soft_button("复制", "copy", card)
        self.copy_btn.clicked.connect(self.copy_events)
        row.addWidget(self.copy_btn)

        self.export_btn = W.soft_button("导出", "download", card)
        self.export_btn.setToolTip("把解析后的事件导出成 CSV")
        self.export_btn.clicked.connect(self.export_events)
        row.addWidget(self.export_btn)
        row.addStretch()

        rec_row = card.add_row()
        rec_row.addWidget(W.field_label("录制", card))
        self.record_seconds = QSpinBox(card)
        self.record_seconds.setRange(3, 60)
        self.record_seconds.setValue(10)
        self.record_seconds.setSuffix(" s")
        self.record_seconds.setMinimumHeight(28)
        rec_row.addWidget(self.record_seconds)

        self.record_btn = W.accent_button("开始录制", "activity", card)
        self.record_btn.setToolTip("录制期间在设备上做手势；再点一次可提前结束")
        self.record_btn.clicked.connect(self.record_touch)
        rec_row.addWidget(self.record_btn)

        rec_row.addWidget(W.field_label("回放", card))
        self.replay_combo = QComboBox(card)
        self.replay_combo.setMinimumWidth(150)
        rec_row.addWidget(self.replay_combo)
        self.replay_speed = QComboBox(card)
        for label, _speed in REPLAY_SPEEDS:
            self.replay_speed.addItem(label, _speed)
        self.replay_speed.setCurrentIndex(1)
        rec_row.addWidget(self.replay_speed)
        self.replay_btn = W.soft_button("回放", "refresh", card)
        self.replay_btn.setToolTip("回放选中的录制（部分机型需要 root）")
        self.replay_btn.clicked.connect(self.replay_touch)
        rec_row.addWidget(self.replay_btn)
        rec_row.addStretch()

        self.record_status = QLabel("未开始", card)
        self.record_status.setStyleSheet(
            "color: {}; font-size: 12px; background: transparent;".format(
                theme.TEXT_FAINT))
        card.add(self.record_status)

        self.event_view = QPlainTextEdit(card)
        self.event_view.setObjectName("logView")
        self.event_view.setReadOnly(True)
        self.event_view.setFont(theme.mono_font(9))
        self.event_view.setPlaceholderText("抓取到的事件会按「时间 / 设备 / type / code / value」列在这里")
        self.event_view.setMinimumHeight(64)
        self.event_view.setMaximumHeight(130)
        card.add(self.event_view)
        return card

    # ================= 模式与坐标 =================

    def _set_mode(self, mode):
        if hasattr(self, "tap_duration"):
            self._durations[self._mode] = self.tap_duration.value()
        self._mode = mode
        # 分段按钮：再点一次同一个按钮会取消选中，这里强制保持选中态
        button = getattr(self, "_mode_buttons", {}).get(mode)
        if button is not None and not button.isChecked():
            button.setChecked(True)
        if not hasattr(self, "tap_fields"):
            return
        tap_like = mode in ("tap", "long", "double")
        for widget in self.tap_fields:
            widget.setVisible(tap_like)
        # 「时长ms」只在长按 / 滑动时出现；长按/双击共用 X、Y
        for index, widget in enumerate(self.tap_fields):
            if index >= 4:                      # 时长 label + spin
                widget.setVisible(mode in ("long", "swipe"))
        for widget in self.swipe_fields:
            widget.setVisible(mode == "swipe")
        if mode in ("long", "swipe"):
            # 每种模式记住自己的时长（长按 800ms、滑动 300ms）
            self.tap_duration.setValue(self._durations.get(mode, 300))
        self._refresh_presets()

    def _refresh_presets(self):
        """快捷位置按钮只建一次，切换模式时改文字与提示。"""
        if not self._preset_buttons:
            return
        size = self._current_size()
        if self._mode == "swipe":
            pairs = swipe_presets(size)
            for index, (btn, (label, coords)) in enumerate(zip(self._preset_buttons, pairs)):
                btn.setText(label)
                btn.setToolTip("{} ({},{})→({},{})".format(label, *coords))
                btn.setVisible(True)
            for btn in self._preset_buttons[len(pairs):]:
                btn.setVisible(False)            # 滑动只有 4 个方向
            if all(box.value() == 0 for box in self.swipe_boxes):
                for box, value in zip(self.swipe_boxes, pairs[0][1]):
                    box.setValue(value)
        else:
            pairs = touch_presets(size)
            for btn, (label, coords) in zip(self._preset_buttons, pairs):
                btn.setText(label)
                btn.setToolTip("{} ({}, {})".format(label, coords[0], coords[1]))
                btn.setVisible(True)

    def _on_preset_clicked(self, index):
        if self._mode == "swipe":
            labels = [label for label, _coords in swipe_presets(self._current_size())]
            if index < len(labels):
                self.swipe_direction(labels[index])
        else:
            labels = [label for label, _coords in touch_presets(self._current_size())]
            if index < len(labels):
                self.tap_preset(labels[index])

    def _current_size(self):
        if isinstance(self._size, (tuple, list)) and len(self._size) == 2:
            return int(self._size[0]), int(self._size[1])
        return 1080, 2400

    def _size_text(self):
        width, height = self._current_size()
        if self._size:
            return "屏幕 {}×{}".format(width, height)
        return "屏幕 {}×{}（默认）".format(width, height)

    def refresh_screen_size(self):
        if self._size_worker is not None and self._size_worker.isRunning():
            return
        self._size_worker = _ScreenSizeWorker(self)
        self._size_worker.done.connect(self._on_screen_size)
        self._size_worker.start()

    def _on_screen_size(self, size):
        if size:
            self._size = size
            try:
                app_data.data().set_section("touch_screen", list(size))
            except Exception:                              # noqa: BLE001
                pass
        self.size_label.setText(self._size_text())
        self._refresh_presets()
        if size:
            width, height = size
            self.tap_x.setValue(width // 2)
            self.tap_y.setValue(height // 2)
            self._notify("分辨率 {}×{}".format(width, height), "success")
        else:
            self._notify("没读到分辨率，快捷位置暂按 1080×2400", "warning")

    def on_page_shown(self):
        # 不主动 setFocus：会把滚动区滚到输入框，首次进来看不到卡片标题
        if not self._size:
            self.refresh_screen_size()

    # ================= 注入 =================

    def _guard_bounds(self, x, y):
        width, height = self._current_size()
        if not (0 <= x < width and 0 <= y < height):
            self._notify("坐标 ({}, {}) 超出屏幕 {}×{}，仍会执行".format(x, y, width, height),
                         "warning")

    def _flash_disable(self, button, ms=450):
        button.setEnabled(False)
        QTimer.singleShot(ms, lambda: button.setEnabled(True))

    def do_inject(self):
        if self._mode == "swipe":
            self.do_swipe()
            return
        x, y = self.tap_x.value(), self.tap_y.value()
        self._guard_bounds(x, y)
        self._flash_disable(self.inject_btn)
        if self._mode == "tap":
            self.runner.run("input tap {} {}".format(x, y), "点击 ({}, {})".format(x, y))
        elif self._mode == "long":
            duration = self.tap_duration.value()
            self.runner.run("input swipe {} {} {} {} {}".format(x, y, x, y, duration),
                            "长按 ({}, {}) {}ms".format(x, y, duration))
        else:  # double
            commands = ["input tap {} {}".format(x, y)] * 2
            if hasattr(self.runner, "run_sequence"):
                self.runner.run_sequence(commands, "双击 ({}, {})".format(x, y))
            else:
                for command in commands:
                    self.runner.run(command, "双击 ({}, {})".format(x, y))

    def tap_preset(self, label):
        if self._mode == "swipe":
            self.swipe_direction(label)
            return
        coords = dict(touch_presets(self._current_size()))[label]
        x, y = coords
        self.tap_x.setValue(x)
        self.tap_y.setValue(y)
        self._flash_disable(self.inject_btn, 250)
        self.runner.run("input tap {} {}".format(x, y),
                        "点击{} ({}, {})".format(label, x, y))

    def do_swipe(self):
        x1, y1 = self.swipe_boxes[0].value(), self.swipe_boxes[1].value()
        x2, y2 = self.swipe_boxes[2].value(), self.swipe_boxes[3].value()
        duration = self.tap_duration.value()
        self._guard_bounds(x1, y1)
        self._flash_disable(self.inject_btn)
        self.runner.run(
            "input swipe {} {} {} {} {}".format(x1, y1, x2, y2, duration),
            "滑动 ({},{})→({},{})".format(x1, y1, x2, y2))

    def swipe_direction(self, label):
        coords = dict(swipe_presets(self._current_size())).get(label)
        if not coords:
            return
        for box, value in zip(self.swipe_boxes, coords):
            box.setValue(value)
        self._flash_disable(self.inject_btn, 250)
        self.runner.run(
            "input swipe {} {} {} {}".format(*coords),
            "{} ({},{})→({},{})".format(label, *coords))

    # ---------- 截图取点 ----------

    def pick_from_screenshot(self):
        if self._cap_worker is not None and self._cap_worker.isRunning():
            return
        self._cap_worker = _ScreencapWorker(self)
        self._cap_worker.done.connect(self._on_screencap)
        self._cap_worker.start()
        self._notify("正在抓取设备截图…", "info")

    def _on_screencap(self, ok, payload):
        if not ok:
            self._notify(str(payload), "warning")
            return
        picker = _ScreenshotPicker(payload, self)
        if picker.exec_() != QDialog.Accepted or not picker.picked:
            return
        x, y = picker.picked
        self.tap_x.setValue(x)
        self.tap_y.setValue(y)
        self._notify("已取坐标 ({}, {})".format(x, y), "success")

    # ================= 按键 =================

    def send_key(self, key=None):
        value = key if isinstance(key, str) and key else self.key_input.text()
        value = normalize_key(value)
        if not value:
            return
        self.runner.run("input keyevent {}".format(value), "按键 {}".format(value))

    # ================= 事件抓取 =================

    def capture_events(self):
        seconds = self.capture_seconds.currentData() or 5
        self.capture_stop_btn.setEnabled(True)
        self.capture_btn.setEnabled(False)
        if self.axis_check.isChecked():
            command = "timeout {} getevent -lt | grep -E 'ABS_MT|SYN_REPORT'".format(seconds)
            label = "抓取触摸事件 {}s（仅 ABS_MT）".format(seconds)
        else:
            command = "timeout {} getevent -lt".format(seconds)
            label = "抓取触摸事件 {}s（全部）".format(seconds)
        self.runner.run(command, label, on_result=self._on_capture_result)

    def stop_capture(self):
        self.runner.stop_all() if hasattr(self.runner, "stop_all") else None
        self.capture_btn.setEnabled(True)
        self.capture_stop_btn.setEnabled(False)

    def _on_capture_result(self, code, output, label=None):
        # CommandRunner.done 是 (exit_code, output, label) 三参信号
        self.capture_btn.setEnabled(True)
        self.capture_stop_btn.setEnabled(False)
        if code != 0:
            self._notify("抓取失败（exit {}）".format(code), "warning")
            return
        events = parse_getevent(output)
        self._events = events
        if not events:
            self.event_view.setPlainText("没有解析出事件；确认设备已打开触摸上报。")
            return
        self.event_view.setPlainText("\n".join(format_events(events)))
        self._notify("解析到 {} 个事件".format(len(events)), "success")

    def copy_events(self):
        text = self.event_view.toPlainText().strip()
        if not text:
            self._notify("结果框还没有内容", "warning")
            return
        from PyQt5.QtWidgets import QApplication
        QApplication.clipboard().setText(text)
        self._notify("已复制到剪贴板", "success")

    def export_events(self):
        if not self._events:
            self._notify("先抓取一次事件", "warning")
            return
        default = os.path.join(
            os.path.expanduser("~"),
            "touch_events_{:%Y%m%d_%H%M%S}.csv".format(datetime.now()))
        path, _ = QFileDialog.getSaveFileName(self, "导出事件", default, "CSV (*.csv)")
        if not path:
            return
        try:
            count = write_events_csv(path, self._events)
        except Exception as exc:                           # noqa: BLE001
            self._notify("导出失败：{}".format(exc), "warning")
            return
        self._notify("已导出 {} 行 → {}".format(count, path), "success")

    # ================= 录制 / 回放 =================

    def recording_dir(self):
        path = os.path.join(app_data.data_dir(), "touch_recordings")
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            path = os.path.expanduser("~")
        return path

    def _recent_recordings(self, limit=5):
        directory = self.recording_dir()
        try:
            names = [n for n in os.listdir(directory) if n.lower().endswith(".json")]
        except OSError:
            return []
        names.sort(key=lambda n: os.path.getmtime(os.path.join(directory, n)),
                   reverse=True)
        return [os.path.join(directory, n) for n in names[:limit]]

    def _refresh_replay_combo(self):
        self.replay_combo.clear()
        self.replay_combo.addItem("选择文件…", None)
        for path in self._recent_recordings():
            self.replay_combo.addItem(os.path.basename(path), path)
        if self.replay_combo.count() > 1:
            self.replay_combo.setCurrentIndex(1)

    def record_touch(self):
        if self._record_worker is not None:
            self._record_worker.stop()
            self.record_status.setText("正在结束录制…")
            return
        seconds = self.record_seconds.value()
        self.record_btn.setText("停止录制")
        self.record_status.setText("录制中… 请在设备上做手势（再点一次可提前结束）")
        worker = _GeteventWorker(seconds, self)
        worker.done.connect(self._on_record_done)
        worker.finished.connect(self._on_record_worker_finished)
        worker.finished.connect(worker.deleteLater)
        self._record_worker = worker
        worker.start()

    def _on_record_worker_finished(self):
        self._record_worker = None
        self.record_btn.setText("开始录制")

    def _on_record_done(self, ok, message, events):
        if not ok:
            self.record_status.setText(message)
            self._notify(message, "warning")
            return
        path = os.path.join(self.recording_dir(),
                            "touch_{:%Y%m%d_%H%M%S}.json".format(datetime.now()))
        try:
            count = save_touch_recording(path, events)
        except Exception as exc:                           # noqa: BLE001
            self.record_status.setText("保存失败：{}".format(exc))
            return
        self.record_status.setText("已保存 {} 个事件".format(count))
        self._refresh_replay_combo()
        self._notify("录制已保存：{}".format(os.path.basename(path)), "success")

    def replay_touch(self):
        if self._replay_worker is not None:
            return
        path = self.replay_combo.currentData()
        if not path:
            path, _ = QFileDialog.getOpenFileName(
                self, "选择触摸录制", self.recording_dir(), "JSON 文件 (*.json)")
        if not path:
            return
        try:
            events = load_touch_recording(path)
        except Exception as exc:                           # noqa: BLE001
            QMessageBox.warning(self, "读取失败", str(exc))
            return
        if not events:
            QMessageBox.information(self, "提示", "这个录制里没有事件")
            return
        speed = self.replay_speed.currentData() or 1.0
        confirm = QMessageBox.question(
            self, "回放触摸",
            "将通过 sendevent 重放 {} 个事件（{}）；部分机型需要 root。继续？".format(
                len(events), self.replay_speed.currentText()),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if confirm != QMessageBox.Yes:
            return
        self.replay_btn.setEnabled(False)
        self.record_btn.setEnabled(False)
        self.record_status.setText("回放中…（{}）".format(self.replay_speed.currentText()))
        worker = _TouchReplayWorker(events, speed, self)
        worker.done.connect(self._on_replay_done)
        worker.finished.connect(self._on_replay_worker_finished)
        worker.finished.connect(worker.deleteLater)
        self._replay_worker = worker
        worker.start()

    def _on_replay_worker_finished(self):
        self._replay_worker = None
        self.replay_btn.setEnabled(True)
        self.record_btn.setEnabled(True)

    def _on_replay_done(self, ok, message):
        self.record_status.setText(message)
        self._notify(message, "success" if ok else "error")

    # ================= 触摸可视化开关 =================

    def _set_switch_chip(self, key, value):
        entry = self._switch_chips.get(key)
        if not entry:
            return
        entry["chip"].setText("当前：{}".format("开" if value else "关"))
        entry["on"].setChecked(bool(value))
        entry["off"].setChecked(not value)

    def set_touch_switch(self, key, label, enabled):
        value = 1 if enabled else 0
        self.runner.run("settings put system {} {}".format(key, value),
                        "{}{}".format("打开" if enabled else "关闭", label))
        self._set_switch_chip(key, enabled)

    def read_touch_switches(self):
        for key, label, _tip in TOUCH_SWITCHES:
            self.runner.run(
                "settings get system {}".format(key),
                "读取{}状态".format(label),
                on_result=lambda code, output, lbl=None, k=key: self._on_switch_read(k, code, output))

    def _on_switch_read(self, key, code, output):
        text = (output or "").strip()
        if code != 0 or text not in ("0", "1"):
            return
        self._set_switch_chip(key, text == "1")

    # ================= 杂项 =================

    def _notify(self, message, kind="info"):
        window = self.window()
        if hasattr(window, "toast"):
            window.toast(message, kind, 3000)

    def stop_background(self):
        """关闭页面前等录制/回放/抓图线程结束，避免 QThread 销毁时还在跑。"""
        for worker in (self._record_worker, self._replay_worker,
                       self._size_worker, self._cap_worker):
            if worker is not None and worker.isRunning():
                if hasattr(worker, "stop"):
                    worker.stop()
                worker.wait(3000)
