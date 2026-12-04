"""常用工具 · 触摸调试

触摸事件实时抓取、点击/滑动注入、按键注入、触摸可视化开关（划线界面 /
指针位置）。输入设备枚举与 dumpsys input 那组查询按钮已按 func-list 移除
（纯查询，命令面板里搜得到）。
"""

import json
import os
import re
import subprocess
import tempfile
from datetime import datetime

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QComboBox, QLineEdit, QCheckBox, QSpinBox, QLabel,
                             QFileDialog, QMessageBox)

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

TAP_PRESETS = [
    ("中心点", "540 1200"),
    ("左上角", "50 50"),
    ("右上角", "1030 50"),
    ("左下角", "50 2350"),
    ("右下角", "1030 2350"),
]

#: getevent -t 的一行（时间戳 / 设备 / type / code / value）
_GETEVENT_RE = re.compile(
    r"\[\s*([0-9.]+)\]\s+(/dev/input/event\d+):\s+"
    r"([0-9a-fA-F]{4})\s+([0-9a-fA-F]{4})\s+([0-9a-fA-F]+)")
#: 回放时只重放触摸相关事件（SYN / KEY / ABS），避免把电源键等一起回放
_REPLAY_TYPES = {0, 1, 3}
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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


def build_replay_script(events, sleep_threshold=0.005):
    """根据录制事件生成设备端 sh 脚本（sendevent + 按时间差 sleep）。"""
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
        delta = current - previous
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


class _GeteventWorker(QThread):
    """录制 N 秒 getevent -t，结束把事件列表交回主线程。"""

    done = pyqtSignal(bool, str, list)

    def __init__(self, seconds, parent=None):
        super(_GeteventWorker, self).__init__(parent)
        self._seconds = int(seconds)

    def run(self):
        program, args = toolchain.adb_program_args(
            ["shell", "timeout", str(self._seconds), "getevent", "-t"])
        try:
            completed = subprocess.run(
                [program] + args, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, timeout=self._seconds + 6,
                creationflags=_CREATE_NO_WINDOW)
            output = completed.stdout.decode(errors="replace")
        except Exception as exc:                            # noqa: BLE001
            self.done.emit(False, "录制失败：{}".format(exc), [])
            return
        events = parse_getevent(output)
        if not events:
            self.done.emit(False,
                           "没有抓到触摸事件；确认已打开触摸上报 / adb 权限正常",
                           [])
            return
        self.done.emit(True, "抓到 {} 个触摸事件".format(len(events)), events)


class _TouchReplayWorker(QThread):
    """把录制事件写成设备端脚本，push 到 /data/local/tmp 后执行。"""

    done = pyqtSignal(bool, str)

    def __init__(self, events, parent=None):
        super(_TouchReplayWorker, self).__init__(parent)
        self._events = list(events or [])

    def run(self):
        script = build_replay_script(self._events)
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


class TouchSection(QWidget):
    """触摸 / 输入调试。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.runner = CommandRunner(self, title="命令输出")
        self._record_worker = None
        self._replay_worker = None
        self._build_ui()

    # ================= 界面 =================

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(self._build_tap_card(), 1)
        top.addWidget(self._build_swipe_card(), 1)
        layout.addLayout(top)

        layout.addWidget(self._build_key_card())
        layout.addWidget(self._build_switch_card())
        layout.addWidget(self._build_query_card())
        layout.addWidget(self.runner, 1)

    def _build_tap_card(self):
        card = W.Card("点击测试")

        row = card.add_row()
        row.addWidget(W.field_label("坐标 X", card))
        self.tap_x = QSpinBox(card)
        self.tap_x.setRange(0, 9999)
        self.tap_x.setValue(540)
        self.tap_x.setMinimumHeight(28)
        row.addWidget(self.tap_x)

        row.addWidget(W.field_label("Y", card))
        self.tap_y = QSpinBox(card)
        self.tap_y.setRange(0, 9999)
        self.tap_y.setValue(1200)
        self.tap_y.setMinimumHeight(28)
        row.addWidget(self.tap_y)

        tap_btn = W.accent_button("点击", None, card)
        tap_btn.clicked.connect(self.do_tap)
        row.addWidget(tap_btn)
        row.addStretch()

        preset_row = card.add_row()
        preset_row.addWidget(W.field_label("快捷位置", card))
        preset_grid = QGridLayout()
        preset_grid.setSpacing(6)
        for index, (label, coords) in enumerate(TAP_PRESETS):
            btn = W.soft_button(label, None, card)
            btn.clicked.connect(lambda _c=False, l=label, c=coords: self.tap_preset(l, c))
            preset_grid.addWidget(btn, index // 3, index % 3)
        for col in range(3):
            preset_grid.setColumnStretch(col, 1)
        preset_row.addLayout(preset_grid, 1)
        return card

    def _build_swipe_card(self):
        card = W.Card("滑动测试")

        # 坐标两两一行：四个数字框挤在一行会把卡片撑到 600px 以上，
        # 并排布局时会顶出横向滚动条
        coord_grid = QGridLayout()
        coord_grid.setSpacing(6)
        for index, (label, default, attr) in enumerate(
                (("X1", 540, "sw_x1"), ("Y1", 1800, "sw_y1"),
                 ("X2", 540, "sw_x2"), ("Y2", 600, "sw_y2"))):
            coord_grid.addWidget(W.field_label(label, card), index // 2, (index % 2) * 2)
            box = QSpinBox(card)
            box.setRange(0, 9999)
            box.setValue(default)
            box.setMinimumHeight(32)
            box.setMinimumWidth(78)
            setattr(self, attr, box)
            coord_grid.addWidget(box, index // 2, (index % 2) * 2 + 1)
        for col in range(4):
            coord_grid.setColumnStretch(col, 1)
        card.add_layout(coord_grid)

        row = card.add_row()
        row.addWidget(W.field_label("时长ms", card))
        self.sw_duration = QSpinBox(card)
        self.sw_duration.setRange(50, 5000)
        self.sw_duration.setValue(300)
        self.sw_duration.setMinimumHeight(32)
        self.sw_duration.setMinimumWidth(84)
        row.addWidget(self.sw_duration)

        swipe_btn = W.accent_button("滑动", None, card)
        swipe_btn.clicked.connect(self.do_swipe)
        row.addWidget(swipe_btn)
        row.addStretch()

        dir_row = card.add_row()
        dir_row.addWidget(W.field_label("方向", card))
        dir_grid = QGridLayout()
        dir_grid.setSpacing(6)
        for index, (label, coords) in enumerate(
                (("上滑", (540, 1800, 540, 600)),
                 ("下滑", (540, 600, 540, 1800)),
                 ("左滑", (900, 1200, 200, 1200)),
                 ("右滑", (200, 1200, 900, 1200)))):
            btn = W.soft_button(label, None, card)
            btn.clicked.connect(lambda _c=False, c=coords: self.swipe_direction(c))
            dir_grid.addWidget(btn, index // 4, index % 4)
        for col in range(4):
            dir_grid.setColumnStretch(col, 1)
        dir_row.addLayout(dir_grid, 1)
        return card

    def _build_key_card(self):
        card = W.Card("按键注入")

        row = card.add_row()
        row.addWidget(W.field_label("keyevent", card))
        self.key_input = QLineEdit(card)
        self.key_input.setPlaceholderText("键名或键码，例如 HOME / 26")
        self.key_input.setMinimumHeight(28)
        self.key_input.setMaximumWidth(220)
        self.key_input.returnPressed.connect(self.send_key)
        row.addWidget(self.key_input)

        send_btn = W.accent_button("发送", None, card)
        send_btn.clicked.connect(self.send_key)
        row.addWidget(send_btn)
        row.addStretch()

        # 常用键排成 2 行网格：7 个挤一行会把模块撑到 495px
        key_grid = QGridLayout()
        key_grid.setSpacing(6)
        for index, (label, key) in enumerate(
                (("返回", "KEYCODE_BACK"), ("主页", "KEYCODE_HOME"),
                 ("菜单", "KEYCODE_MENU"), ("电源", "KEYCODE_POWER"),
                 ("音量+", "KEYCODE_VOLUME_UP"), ("音量-", "KEYCODE_VOLUME_DOWN"),
                 ("唤醒", "KEYCODE_WAKEUP"))):
            btn = W.soft_button(label, None, card)
            btn.clicked.connect(lambda _c=False, k=key: self.send_key(k))
            key_grid.addWidget(btn, index // 4, index % 4)
        for col in range(4):
            key_grid.setColumnStretch(col, 1)
        card.add_layout(key_grid)
        return card

    def _build_switch_card(self):
        """触摸可视化开关：划线界面 / 指针位置。

        这两个是系统 settings，开完立刻在设备屏幕上生效，调试触摸时很常用。
        按钮排成网格（5 个挤一行会把模块撑到 765px）。
        """
        card = W.Card("触摸可视化")

        grid = QGridLayout()
        grid.setSpacing(6)

        # 开关按钮按行摆：打开/关闭 一行，省横向空间
        for index, (key, label, tip) in enumerate(TOUCH_SWITCHES):
            block = QHBoxLayout()
            block.setSpacing(5)
            on_btn = W.accent_button(f"打开{label}", None, card)
            on_btn.setToolTip(f"{tip}\nsettings put system {key} 1")
            on_btn.clicked.connect(
                lambda _c=False, k=key, l=label: self.set_touch_switch(k, l, True))
            block.addWidget(on_btn)
            off_btn = W.soft_button(f"关闭{label}", None, card)
            off_btn.setToolTip(f"settings put system {key} 0")
            off_btn.clicked.connect(
                lambda _c=False, k=key, l=label: self.set_touch_switch(k, l, False))
            block.addWidget(off_btn)
            grid.addLayout(block, index, 0)

        read_btn = W.soft_button("读取状态", "refresh", card)
        read_btn.setToolTip("读取两个开关的当前值")
        read_btn.clicked.connect(self.read_touch_switches)
        grid.addWidget(read_btn, 0, 1, 2, 1)
        grid.setColumnStretch(0, 1)
        card.add_layout(grid)

        card.add(W.heading(
            "划线界面 = show_touches（触摸显示圆圈），"
            "指针位置 = pointer_location（顶部显示坐标）；"
            "调试完记得关闭，否则会影响正常使用。", card))
        return card

    def _build_query_card(self):
        """事件抓取 / 录制 / 回放合并成一张卡，避免页面过高。"""
        card = W.Card("触摸事件抓取 / 录制")

        row = card.add_row()
        self.event_btn = W.accent_button("抓取事件 (5s)", "activity", card)
        self.event_btn.setToolTip("getevent 监听 5 秒后自动结束，用于确认触摸是否上报")
        self.event_btn.clicked.connect(self.capture_events)
        row.addWidget(self.event_btn)

        self.axis_check = QCheckBox("只看 ABS_MT 轴", card)
        self.axis_check.setChecked(True)
        self.axis_check.setToolTip("只抓 ABS_MT 触摸轴与 SYN_REPORT")
        row.addWidget(self.axis_check)
        row.addStretch()

        record_row = card.add_row()
        record_row.addWidget(W.field_label("录制时长", card))
        self.record_seconds = QSpinBox(card)
        self.record_seconds.setRange(3, 60)
        self.record_seconds.setValue(10)
        self.record_seconds.setSuffix(" s")
        self.record_seconds.setMinimumHeight(28)
        record_row.addWidget(self.record_seconds)

        self.record_btn = W.accent_button("开始录制", "activity", card)
        self.record_btn.setToolTip("执行 getevent -t，录制期间在设备上做手势")
        self.record_btn.clicked.connect(self.record_touch)
        record_row.addWidget(self.record_btn)

        self.replay_btn = W.soft_button("回放…", "refresh", card)
        self.replay_btn.setToolTip("选择之前保存的 JSON 录制，按原始事件回放")
        self.replay_btn.clicked.connect(self.replay_touch)
        record_row.addWidget(self.replay_btn)

        self.record_status = QLabel("未开始", card)
        self.record_status.setStyleSheet(
            "color: {}; font-size: 12px; background: transparent;".format(
                theme.TEXT_FAINT))
        record_row.addWidget(self.record_status)
        record_row.addStretch()
        return card

    # ================= 行为 =================

    def do_tap(self):
        x, y = self.tap_x.value(), self.tap_y.value()
        self.runner.run(f'input tap {x} {y}', f"点击 ({x}, {y})")

    def tap_preset(self, label, coords):
        x, y = coords.split()
        self.tap_x.setValue(int(x))
        self.tap_y.setValue(int(y))
        self.runner.run(f'input tap {x} {y}', f"点击{label} ({x}, {y})")

    def do_swipe(self):
        x1, y1 = self.sw_x1.value(), self.sw_y1.value()
        x2, y2 = self.sw_x2.value(), self.sw_y2.value()
        duration = self.sw_duration.value()
        self.runner.run(
            f'input swipe {x1} {y1} {x2} {y2} {duration}',
            f"滑动 ({x1},{y1})→({x2},{y2})")

    def swipe_direction(self, coords):
        x1, y1, x2, y2 = coords
        self.sw_x1.setValue(x1)
        self.sw_y1.setValue(y1)
        self.sw_x2.setValue(x2)
        self.sw_y2.setValue(y2)
        self.do_swipe()

    def send_key(self, key=None):
        value = key if isinstance(key, str) and key else self.key_input.text().strip()
        if not value:
            return
        self.runner.run(f'input keyevent {value}', f"按键 {value}")

    def capture_events(self):
        seconds = 5
        if self.axis_check.isChecked():
            command = f"timeout {seconds} getevent -lt | grep -E 'ABS_MT|SYN_REPORT'"
            label = f"抓取触摸事件 {seconds}s（仅 ABS_MT）"
        else:
            command = f"timeout {seconds} getevent -lt"
            label = f"抓取触摸事件 {seconds}s（全部）"
        self.runner.run(command, label)

    # ---------- 触摸录制 / 回放 ----------

    def _notify(self, message, kind="info"):
        window = self.window()
        if hasattr(window, "toast"):
            window.toast(message, kind, 3200)

    def record_touch(self):
        if self._record_worker is not None:
            return
        seconds = self.record_seconds.value()
        self.record_btn.setEnabled(False)
        self.replay_btn.setEnabled(False)
        self.record_status.setText("录制中… 请在设备上做手势")
        worker = _GeteventWorker(seconds, self)
        worker.done.connect(self._on_record_done)
        worker.finished.connect(self._on_record_worker_finished)
        worker.finished.connect(worker.deleteLater)
        self._record_worker = worker
        worker.start()

    def _on_record_worker_finished(self):
        self._record_worker = None
        self.record_btn.setEnabled(True)
        self.replay_btn.setEnabled(True)

    def _on_record_done(self, ok, message, events):
        if not ok:
            self.record_status.setText(message)
            self._notify(message, "warning")
            return
        default_dir = os.path.join(app_data.data_dir(), "touch_recordings")
        try:
            os.makedirs(default_dir, exist_ok=True)
        except OSError:
            default_dir = os.path.expanduser("~")
        default = os.path.join(
            default_dir,
            "touch_{:%Y%m%d_%H%M%S}.json".format(datetime.now()))
        path, _ = QFileDialog.getSaveFileName(
            self, "保存触摸录制", default, "JSON 文件 (*.json)")
        if not path:
            self.record_status.setText("已取消保存（事件未落盘）")
            return
        try:
            count = save_touch_recording(path, events)
        except Exception as exc:                            # noqa: BLE001
            self.record_status.setText("保存失败：{}".format(exc))
            self._notify("保存失败：{}".format(exc), "error")
            return
        self.record_status.setText("已保存 {} 个事件".format(count))
        self._notify("触摸录制已保存：{}".format(path), "success")

    def replay_touch(self):
        if self._replay_worker is not None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择触摸录制", os.path.join(app_data.data_dir(),
                                            "touch_recordings"),
            "JSON 文件 (*.json)")
        if not path:
            return
        try:
            events = load_touch_recording(path)
        except Exception as exc:                            # noqa: BLE001
            QMessageBox.warning(self, "读取失败", str(exc))
            return
        if not events:
            QMessageBox.information(self, "提示", "这个录制里没有事件")
            return
        confirm = QMessageBox.question(
            self, "回放触摸",
            "将通过 sendevent 重放 {} 个事件；部分机型需要 root 权限。继续？".format(
                len(events)),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if confirm != QMessageBox.Yes:
            return
        self.record_btn.setEnabled(False)
        self.replay_btn.setEnabled(False)
        self.record_status.setText("回放中…")
        worker = _TouchReplayWorker(events, self)
        worker.done.connect(self._on_replay_done)
        worker.finished.connect(self._on_replay_worker_finished)
        worker.finished.connect(worker.deleteLater)
        self._replay_worker = worker
        worker.start()

    def _on_replay_worker_finished(self):
        self._replay_worker = None
        self.record_btn.setEnabled(True)
        self.replay_btn.setEnabled(True)

    def _on_replay_done(self, ok, message):
        self.record_status.setText(message)
        self._notify(message, "success" if ok else "error")

    # ---------- 触摸可视化开关 ----------

    def set_touch_switch(self, key, label, enabled):
        value = 1 if enabled else 0
        self.runner.run(
            f"settings put system {key} {value}",
            f"{'打开' if enabled else '关闭'}{label}")

    def read_touch_switches(self):
        # settings get 一次只接一个键，所以两个开关分别读
        for key, label, _tip in TOUCH_SWITCHES:
            self.runner.run(f"settings get system {key}", f"读取{label}状态")

    def on_page_shown(self):
        self.tap_x.setFocus()

    def stop_background(self):
        """关闭页面前等录制/回放线程结束，避免 QThread 销毁时还在跑。"""
        for worker in (self._record_worker, self._replay_worker):
            if worker is not None and worker.isRunning():
                worker.wait(3000)
