"""常用工具 · 摄像头调试

相机能不能开、HAL/服务什么状态、配置为什么失败、以及快速抓一张/录一段来复现。
解析 `dumpsys media.camera` 得到相机列表，日志按相机 tag 流式抓取；
所有 adb 调用都走当前选中设备（toolchain 的 -s 机制）。
"""

import os
import re
import subprocess
from datetime import datetime

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox,
                             QFileDialog, QGridLayout, QHBoxLayout, QHeaderView,
                             QLabel, QLineEdit, QPlainTextEdit, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

import app_config
import theme
import toolchain
import ui_widgets as W

# 默认抓取哪些 tag；`Camera3-*` 覆盖 Device/Stream/Log 一族
DEFAULT_TAGS = "CameraService, Camera3-Device, Camera3-Stream, Camera3-*, CameraProvider, CameraHal"

LOG_PRESETS = [
    ("常用相机 tag（推荐）", DEFAULT_TAGS),
    ("只有 CameraService", "CameraService"),
    ("Camera3 全族", "Camera3-*"),
    ("Provider / HAL", "CameraProvider, CameraHal"),
]

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# 相机列表表格的列
_COLUMNS = ["ID", "方向", "最大分辨率", "帧率范围", "状态"]

# `dumpsys media.camera` 里“第 N 个相机”的块头，各家 Android 写法不同：
#   "Camera 0 information:" / "== Camera device 0 static information:"
#   "== Camera HAL device 0 dynamic info:" / "Camera ID: 0"
_BLOCK_RE = re.compile(r"^\s*(?:=+\s*)?camera\s+(?:hal\s+)?(?:device\s+)?(\d+)\b", re.IGNORECASE)
_CAM_ID_RE = re.compile(r"camera\s+id\s*[:=]\s*(\d+)", re.IGNORECASE)
_FACING_RE = re.compile(r"facing\s*[:=]\s*(\w+)", re.IGNORECASE)
_MAXRES_RE = re.compile(
    r"(?:sensor\s+maximum\s+resolution|sensor\s+pixel\s+array(?:\s+size)?|pixel\s+array(?:\s+size)?)"
    r"\s*[:=]\s*(\d+\s*[xX]\s*\d+)", re.IGNORECASE)
_FPS_RE = re.compile(r"fps\s*ranges?\s*[:=]\s*\[?\s*(\d+)\s*,\s*(\d+)", re.IGNORECASE)
_STATUS_RE = re.compile(r"device\s+(\d+)\s+is\s+(\w+)", re.IGNORECASE)

_FACING_TEXT = {
    "back": "后摄", "facing_back": "后摄", "1": "后摄",
    "front": "前摄", "facing_front": "前摄", "0": "前摄",
    "external": "外接", "facing_external": "外接", "2": "外接",
}


def parse_cameras(text):
    """把 `dumpsys media.camera` 解析成相机列表。

    返回 [{id, facing, max_res, fps, status}]，解析不到就返回空列表
    （调用方负责把原文显示出来，不要假装解析成功）。
    """
    cameras = {}
    order = []
    current = None

    def ensure(cam_id):
        if cam_id not in cameras:
            cameras[cam_id] = {
                "id": cam_id, "facing": "--", "max_res": "--",
                "fps": [], "status": "--",
            }
            order.append(cam_id)
        return cameras[cam_id]

    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _BLOCK_RE.match(line)
        if match:
            current = ensure(match.group(1))
            continue
        match = _CAM_ID_RE.search(line)
        if match:
            current = ensure(match.group(1))
            continue
        if current is None:
            continue
        match = _FACING_RE.search(line)
        if match and current["facing"] == "--":
            key = match.group(1).lower()
            current["facing"] = _FACING_TEXT.get(key, match.group(1))
            continue
        match = _MAXRES_RE.search(line)
        if match and current["max_res"] == "--":
            current["max_res"] = match.group(1).replace(" ", "").lower()
            continue
        match = _FPS_RE.search(line)
        if match:
            lo, hi = int(match.group(1)), int(match.group(2))
            for value in (lo, hi):
                if value not in current["fps"]:
                    current["fps"].append(value)
            continue

    for cam_id in list(cameras):
        cameras[cam_id]["status"] = "--"
    for match in _STATUS_RE.finditer(text or ""):
        cam_id = match.group(1)
        if cam_id in cameras:
            state = match.group(2).lower()
            cameras[cam_id]["status"] = "运行中" if state in ("open", "opened") else "空闲"

    rows = []
    for cam_id in order:
        cam = cameras[cam_id]
        fps = cam["fps"]
        cam["fps_text"] = ("/".join(str(v) for v in fps) + " fps") if fps else "--"
        rows.append(cam)

    if not rows:
        # 字段一个都没认出来时，至少按 "Number of camera devices: N" 列出 N 行，
        # 让用户看到"设备在、只是字段没匹配"，而不是一张空表。
        count = re.search(r"number\s+of\s+camera\s+devices\s*[:=]\s*(\d+)", text or "",
                          re.IGNORECASE)
        if count:
            for index in range(int(count.group(1))):
                rows.append({"id": str(index), "facing": "--", "max_res": "--",
                             "fps": [], "fps_text": "--", "status": "--"})
    return rows


def parse_tags(text):
    """把用户输入/预设的 tag 串拆成列表（去空、去重、保序）。"""
    tags = []
    for part in re.split(r"[,，\s]+", (text or "").strip()):
        if part and part not in tags:
            tags.append(part)
    return tags or parse_tags(DEFAULT_TAGS)


class _CameraLogWorker(QThread):
    """一条 `adb logcat -s <tags>` 流：逐行抛给界面。"""

    line_ready = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, tags, parent=None):
        super(_CameraLogWorker, self).__init__(parent)
        self._tags = list(tags)
        self._proc = None
        self._stopping = False

    def run(self):
        args = [toolchain.adb()] + toolchain.serial_args()
        args += ["logcat", "-v", "time", "-s"] + self._tags
        try:
            self._proc = subprocess.Popen(
                args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=_CREATE_NO_WINDOW)
        except Exception as exc:                                  # noqa: BLE001
            self.failed.emit("启动 logcat 失败：%s" % exc)
            return
        assert self._proc.stdout is not None
        for line in self._proc.stdout:
            if self._stopping:
                break
            self.line_ready.emit(line.rstrip("\n"))
        try:
            self._proc.wait(timeout=2)
        except Exception:                                          # noqa: BLE001
            pass

    def stop(self):
        self._stopping = True
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.terminate()
            except Exception:                                      # noqa: BLE001
                pass


class _PullWorker(QThread):
    """取最新照片：先 ls 出文件名，再 pull 到用户指定目录。"""

    done = pyqtSignal(bool, str)

    def __init__(self, target_dir, parent=None):
        super(_PullWorker, self).__init__(parent)
        self._dir = target_dir

    def _adb(self, *args, timeout=20):
        cmd = [toolchain.adb()] + toolchain.serial_args() + list(args)
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=_CREATE_NO_WINDOW)

    def run(self):
        try:
            listing = self._adb("shell", "ls -t /sdcard/DCIM/Camera")
            if listing.returncode != 0:
                self.done.emit(False, "读取相册失败：%s" % (listing.stdout or "").strip()[:200])
                return
            names = [n.strip() for n in (listing.stdout or "").splitlines() if n.strip()]
            names = [n for n in names if n.lower().endswith((".jpg", ".jpeg", ".png", ".mp4"))]
            if not names:
                self.done.emit(False, "/sdcard/DCIM/Camera 里没有照片")
                return
            newest = names[0]
            os.makedirs(self._dir, exist_ok=True)
            remote = "/sdcard/DCIM/Camera/%s" % newest
            pulled = self._adb("pull", remote, self._dir, timeout=120)
            if pulled.returncode != 0:
                self.done.emit(False, "pull 失败：%s" % (pulled.stdout or "").strip()[:200])
                return
            local = os.path.join(self._dir, newest)
            self.done.emit(True, local)
        except Exception as exc:                                   # noqa: BLE001
            self.done.emit(False, "拉取照片失败：%s" % exc)


class _StatusWorker(QThread):
    """读设备与 HAL 的几项状态（一次性，不刷屏）。"""

    done = pyqtSignal(dict)

    def _run(self, *args, timeout=20):
        cmd = [toolchain.adb()] + toolchain.serial_args() + list(args)
        try:
            out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace",
                                 timeout=timeout, creationflags=_CREATE_NO_WINDOW)
            return (out.stdout or "").strip()
        except Exception:                                          # noqa: BLE001
            return ""

    def run(self):
        info = {}
        pid = self._run("shell", "pidof cameraserver", timeout=10)
        info["cameraserver"] = ("pid %s · 运行中" % pid.split()[0]) if pid.strip() else "未运行"

        dump = self._run("shell", "dumpsys media.camera", timeout=25)
        version = "--"
        match = re.search(r"(?:camera\s+module\s+api\s+version|hal\s+version)\s*[:=]\s*([\w.\-]+)",
                          dump, re.IGNORECASE)
        if match:
            version = match.group(1)
        else:
            match = re.search(r"CameraProvider[:\s].*?(\d+\.\d+)", dump)
            if match:
                version = match.group(1)
        info["hal"] = version
        count = re.search(r"Number of camera devices:\s*(\d+)", dump, re.IGNORECASE)
        info["count"] = count.group(1) if count else str(len(parse_cameras(dump)) or "--")

        flash = self._run("shell", "dumpsys media.camera | grep -i flash", timeout=20)
        info["flash"] = "支持" if flash.strip() else "未检测到"

        avc = self._run("shell",
                        "logcat -d -b all -t 600 | grep -i 'avc: denied' | grep -i -c camera",
                        timeout=25)
        try:
            denied = int((avc or "0").strip().split()[-1])
        except Exception:                                          # noqa: BLE001
            denied = 0
        info["selinux"] = "无 avc 拒绝" if denied <= 0 else "%d 条 avc 拒绝（见日志）" % denied
        self.done.emit(info)


class CameraSection(QWidget):
    """常用工具 · 摄像头调试。"""

    def __init__(self, page=None):
        super(CameraSection, self).__init__(page)
        self.page = page
        self.runner = None                  # 由 CommonToolsPage 注入
        self._cameras = []
        self._status_worker = None
        self._log_worker = None
        self._pull_worker = None
        self._lines = []
        self._current_id = app_config.config().get("camera_id", "")

        self._build_ui()

    # ================= 界面 =================

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        root.addLayout(self._build_top())
        root.addWidget(self._build_quick())
        root.addWidget(self._build_log(), 1)

    def _build_top(self):
        row = QHBoxLayout()
        row.setSpacing(10)
        self._info = {}

        card = W.Card("相机列表")
        self.table = QTableWidget(0, len(_COLUMNS), card)
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(120)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        card.add(self.table, 1)

        buttons = card.add_row()
        read_btn = W.accent_button("读取列表", "refresh", card)
        read_btn.setToolTip("解析 dumpsys media.camera 列出所有相机")
        read_btn.clicked.connect(self.read_cameras)
        buttons.addWidget(read_btn)

        all_btn = W.soft_button("全部信息", "info", card)
        all_btn.setToolTip("dumpsys media.camera 原文，输出到右侧执行结果")
        all_btn.clicked.connect(self.show_all_dump)
        buttons.addWidget(all_btn)

        export_btn = W.soft_button("导出", "download", card)
        export_btn.setToolTip("把当前相机列表导出成 CSV")
        export_btn.clicked.connect(self.export_table)
        buttons.addWidget(export_btn)
        buttons.addStretch()
        row.addWidget(card, 58)

        info_card = W.Card("设备与 HAL")
        # 每行一项「名称 + 值」：窗口窄的时候也不会互相挤（两列布局在 900px 内容区就裁字）
        for key, label in [
            ("cameraserver", "cameraserver"), ("hal", "Camera HAL"),
            ("flash", "闪光灯"), ("count", "相机数量"),
            ("selinux", "SELinux"),
        ]:
            line_row = info_card.add_row()
            key_label = QLabel(label, info_card)
            key_label.setStyleSheet(
                "color:%s;background:transparent;font-size:12px;" % theme.TEXT_MUTED)
            value_label = QLabel("--", info_card)
            value_label.setStyleSheet(
                "color:%s;background:transparent;font-size:13px;font-weight:600;" % theme.TEXT)
            value_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self._info[key] = value_label
            line_row.addWidget(key_label)
            line_row.addStretch()
            line_row.addWidget(value_label)

        id_row = info_card.add_row()
        id_label = QLabel("当前 cameraId", info_card)
        id_label.setStyleSheet(
            "color:%s;background:transparent;font-size:12px;" % theme.TEXT_MUTED)
        self._info["id"] = QLabel(self._current_id or "--", info_card)
        self._info["id"].setStyleSheet(
            "color:%s;background:transparent;font-size:13px;font-weight:600;" % theme.TEXT)
        id_row.addWidget(id_label)
        id_row.addStretch()
        id_row.addWidget(self._info["id"])

        status_row = info_card.add_row()
        refresh_btn = W.soft_button("刷新状态", "refresh", info_card)
        refresh_btn.setToolTip("一次性读取 cameraserver / HAL / 闪光灯 / SELinux")
        refresh_btn.clicked.connect(self.refresh_status)
        status_row.addWidget(refresh_btn)

        service_btn = W.soft_button("相机服务状态", "cpu", info_card)
        service_btn.setToolTip("dumpsys media.camera 的服务段，输出到右侧执行结果")
        service_btn.clicked.connect(self.show_service_state)
        status_row.addWidget(service_btn)
        status_row.addStretch()
        row.addWidget(info_card, 42)
        return row

    def _build_quick(self):
        card = W.Card("快速操作")
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        actions = [
            ("打开相机", "camera", self.open_camera,
             "am start -a android.media.action.STILL_IMAGE_CAMERA"),
            ("拍照", "camera", self.take_photo,
             "input keyevent KEYCODE_CAMERA（需要相机在前台）"),
            ("开始录像", "play", self.start_record,
             "am start -a android.media.action.VIDEO_CAMERA 后按快门键"),
            ("拉取最新照片", "download", self.pull_latest,
             "把 /sdcard/DCIM/Camera 里最新的照片 pull 到下面的目录"),
            ("adb root", "shield", self.adb_root,
             "adb root：以 root 重启 adbd（部分机器需要先允许）"),
            ("重启相机服务", "power", self.restart_camera_service,
             "su -c 'setprop ctl.restart cameraserver'（需要 root）"),
            ("清空日志", "trash", self.clear_log, "只清空下面的日志框"),
        ]
        for index, (text, icon, slot, tip) in enumerate(actions):
            btn = W.soft_button(text, icon, card)
            btn.setToolTip(tip)
            btn.clicked.connect(slot)
            grid.addWidget(btn, index // 4, index % 4)

        self.photo_dir = QLineEdit(card)
        self.photo_dir.setText(app_config.config().get(
            "camera_photo_dir", os.path.join(os.path.expanduser("~"), "Desktop", "camera_shots")))
        self.photo_dir.setToolTip("拉取照片保存到这里")
        self.photo_dir.editingFinished.connect(self._save_photo_dir)

        browse = W.soft_button("选择目录…", "folder", card)
        browse.clicked.connect(self.choose_photo_dir)

        dir_row = QHBoxLayout()
        dir_row.setContentsMargins(0, 0, 0, 0)
        dir_row.setSpacing(8)
        label = W.field_label("照片保存到", card)
        dir_row.addWidget(label)
        dir_row.addWidget(self.photo_dir, 1)
        dir_row.addWidget(browse)
        card.add_layout(dir_row)
        card.add_layout(grid)
        return card

    def _build_log(self):
        card = W.Card("相机日志")

        controls = card.add_row()
        self.tag_combo = QComboBox(card)
        self.tag_combo.setEditable(True)
        self.tag_combo.setMinimumWidth(230)
        for label, tags in LOG_PRESETS:
            self.tag_combo.addItem(label, tags)
        self.tag_combo.setToolTip("要抓的 logcat tag；可编辑，多个用逗号分隔")
        controls.addWidget(self.tag_combo)

        self.start_btn = W.accent_button("开始抓取", "play", card)
        self.start_btn.setToolTip("按当前 tag 开始抓相机日志")
        self.start_btn.clicked.connect(self.start_log)
        controls.addWidget(self.start_btn)

        self.stop_btn = W.soft_button("停止", "stop", card)
        self.stop_btn.setToolTip("停止抓取（已抓到的内容保留）")
        self.stop_btn.clicked.connect(self.stop_log)
        self.stop_btn.setEnabled(False)
        controls.addWidget(self.stop_btn)

        clear_btn = W.soft_button("清空", "trash", card)
        clear_btn.clicked.connect(self.clear_log)
        controls.addWidget(clear_btn)

        self.count_label = W.heading("0 行", card)
        controls.addWidget(self.count_label)
        controls.addStretch()

        controls2 = card.add_row()
        export_btn = W.soft_button("导出", "download", card)
        export_btn.clicked.connect(self.export_log)
        controls2.addWidget(export_btn)

        copy_btn = W.soft_button("复制", "copy", card)
        copy_btn.setToolTip("把日志框内容复制到剪贴板")
        copy_btn.clicked.connect(self.copy_log)
        controls2.addWidget(copy_btn)

        self.errors_only = QCheckBox("只看错误", card)
        self.errors_only.toggled.connect(lambda _checked: self._render())
        controls2.addWidget(self.errors_only)

        self.auto_scroll = QCheckBox("自动滚动", card)
        self.auto_scroll.setChecked(True)
        controls2.addWidget(self.auto_scroll)
        controls2.addStretch()

        filter_row = card.add_row()
        filter_row.addWidget(W.field_label("关键字", card))
        self.keyword = QLineEdit(card)
        self.keyword.setPlaceholderText("多个用 | 分隔，例如 error|timeout|fail")
        self.keyword.textChanged.connect(lambda _text: self._render())
        filter_row.addWidget(self.keyword, 1)

        self.view = QPlainTextEdit(card)
        self.view.setObjectName("logView")
        self.view.setReadOnly(True)
        self.view.setFont(theme.mono_font(9))
        self.view.setPlaceholderText("选择日志来源后点「开始抓取」…")
        self.view.setMinimumHeight(150)
        card.add(self.view, 1)
        return card

    # ================= 相机列表 =================

    def read_cameras(self):
        if self.runner is None:
            return
        self.runner.run("dumpsys media.camera", "读取相机列表",
                        on_result=self._on_camera_dump)

    def _on_camera_dump(self, code, output, label=None):
        # CommandWorker.done 是 (exit_code, output, label) 三参信号，槽函数必须收满三个
        if code != 0:
            self._notify("读取失败（exit %s）：%s" % (code, (output or "").strip()[:80]), "warning")
            return
        cameras = parse_cameras(output)
        self._cameras = cameras
        self.table.setRowCount(len(cameras))
        for r, cam in enumerate(cameras):
            values = [cam["id"], cam["facing"], cam["max_res"], cam["fps_text"], cam["status"]]
            for c, text in enumerate(values):
                item = QTableWidgetItem(text)
                if c in (0, 4):
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(r, c, item)
        if not cameras:
            lines = len((output or "").splitlines())
            self._notify("没解析出相机（原文 %d 行已输出到右侧），点「全部信息」核对字段" % lines,
                         "warning")
            return
        detailed = any(c["facing"] != "--" or c["max_res"] != "--" for c in cameras)
        self._select_camera(self._current_id)
        self._info["count"].setText(str(len(cameras)))
        if detailed:
            self._notify("已读到 %d 个相机" % len(cameras), "success")
        else:
            self._notify("认出 %d 个相机但字段没匹配，点「全部信息」看原文" % len(cameras),
                         "warning")

    def _on_row_selected(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return
        row = rows[0].row()
        if 0 <= row < len(self._cameras):
            cam_id = self._cameras[row]["id"]
            self._current_id = cam_id
            self._info["id"].setText(cam_id)
            app_config.config().set("camera_id", cam_id)

    def _select_camera(self, cam_id):
        for row, cam in enumerate(self._cameras):
            if cam["id"] == str(cam_id):
                self.table.selectRow(row)
                self._info["id"].setText(cam["id"])
                return
        if self._cameras:
            self.table.selectRow(0)
            self._info["id"].setText(self._cameras[0]["id"])

    def show_all_dump(self):
        if self.runner is not None:
            self.runner.run("dumpsys media.camera", "全部相机信息")

    def show_service_state(self):
        if self.runner is not None:
            self.runner.run("dumpsys media.camera | grep -i -A 3 'Camera module'",
                            "相机服务状态")

    def export_table(self):
        if not self._cameras:
            self._notify("先点「读取列表」", "warning")
            return
        default = os.path.join(
            os.path.expanduser("~"),
            "displaytools_cameras_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M%S"))
        path, _ = QFileDialog.getSaveFileName(self, "导出相机列表", default, "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as handle:
                handle.write(",".join(_COLUMNS) + "\n")
                for cam in self._cameras:
                    handle.write(",".join(str(cam[k]) for k in
                                          ("id", "facing", "max_res", "fps_text", "status")) + "\n")
        except Exception as exc:                                   # noqa: BLE001
            self._notify("导出失败：%s" % exc, "warning")
            return
        self._notify("已导出到 %s" % path, "success")

    # ================= 状态 =================

    def refresh_status(self):
        if self._status_worker is not None and self._status_worker.isRunning():
            return
        self._status_worker = _StatusWorker(self)
        self._status_worker.done.connect(self._on_status)
        self._status_worker.start()

    def _on_status(self, info):
        self._info["cameraserver"].setText(info.get("cameraserver", "--"))
        self._info["hal"].setText(info.get("hal", "--"))
        self._info["flash"].setText(info.get("flash", "--"))
        self._info["selinux"].setText(info.get("selinux", "--"))
        if info.get("count"):
            self._info["count"].setText(str(info["count"]))
        self._info["id"].setText(self._current_id or "--")

    # ================= 快速操作 =================

    def _run(self, command, label):
        if self.runner is None:
            return
        if hasattr(self.page, "show_output"):
            self.page.show_output()
        self.runner.run(command, label)

    def open_camera(self):
        self._run("am start -a android.media.action.STILL_IMAGE_CAMERA", "打开相机")

    def take_photo(self):
        self._run("input keyevent KEYCODE_CAMERA", "拍照")

    def start_record(self):
        self._run("am start -a android.media.action.VIDEO_CAMERA", "打开录像")

    def adb_root(self):
        self._run("adb root", "adb root")

    def restart_camera_service(self):
        self._run("su -c 'setprop ctl.restart cameraserver'", "重启相机服务")

    def choose_photo_dir(self):
        path = QFileDialog.getExistingDirectory(self, "选择照片保存目录", self.photo_dir.text())
        if path:
            self.photo_dir.setText(path)
            self._save_photo_dir()

    def _save_photo_dir(self):
        path = self.photo_dir.text().strip()
        if not path:
            return
        app_config.config().set("camera_photo_dir", path)

    def pull_latest(self):
        if self._pull_worker is not None and self._pull_worker.isRunning():
            return
        target = self.photo_dir.text().strip()
        if not target:
            self._notify("先选一个照片保存目录", "warning")
            return
        self._save_photo_dir()
        if not os.path.isdir(target):
            try:
                os.makedirs(target, exist_ok=True)
            except Exception as exc:                               # noqa: BLE001
                self._notify("目录创建失败：%s" % exc, "warning")
                return
        self._pull_worker = _PullWorker(target, self)
        self._pull_worker.done.connect(self._on_pulled)
        self._pull_worker.start()

    def _on_pulled(self, ok, message):
        if ok:
            self._notify("已保存到 %s" % message, "success")
        else:
            self._notify(message, "warning")

    # ================= 日志 =================

    def start_log(self):
        if self._log_worker is not None and self._log_worker.isRunning():
            return
        text = self.tag_combo.currentText().strip()
        preset_labels = [label for label, _tags in LOG_PRESETS]
        if text in preset_labels:
            source = dict(LOG_PRESETS)[text]
        else:
            source = text
        tags = parse_tags(source)
        self._append_system("开始抓取：%s" % ", ".join(tags))
        self._log_worker = _CameraLogWorker(tags, self)
        self._log_worker.line_ready.connect(self._on_line)
        self._log_worker.failed.connect(self._on_log_failed)
        self._log_worker.finished.connect(self._on_log_finished)
        self._log_worker.start()
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

    def stop_log(self):
        if self._log_worker is not None:
            self._log_worker.stop()
            self._append_system("已停止抓取（保留已抓内容）")

    def _on_log_failed(self, message):
        self._append_system(message)

    def _on_log_finished(self):
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)

    def _append_system(self, text):
        self._lines.append("[camera] %s" % text)
        self._trim_buffer()
        self._render()

    def _on_line(self, line):
        self._lines.append(line)
        self._trim_buffer()
        if self._passes(line):
            self._append_view(line)

    def _trim_buffer(self):
        if len(self._lines) > 5000:
            del self._lines[:len(self._lines) - 5000]

    def _matches_keyword(self, line):
        text = self.keyword.text().strip()
        if not text:
            return True
        try:
            return re.search(text, line, re.IGNORECASE) is not None
        except re.error:
            return text.lower() in line.lower()

    def _passes(self, line):
        if self.errors_only.isChecked() and not re.search(r"\s[EF]\s", line):
            return False
        return self._matches_keyword(line)

    def _append_view(self, line):
        self.view.appendPlainText(line)
        if self.auto_scroll.isChecked():
            bar = self.view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _render(self):
        """按当前过滤条件重画（切换"只看错误"/改关键字时用）。"""
        shown = [line for line in self._lines if self._passes(line)]
        self.view.setPlainText("\n".join(shown))
        self.count_label.setText("%d / %d 行" % (len(shown), len(self._lines)))
        if self.auto_scroll.isChecked():
            bar = self.view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def clear_log(self):
        self._lines = []
        self.view.clear()
        self.count_label.setText("0 行")

    def copy_log(self):
        text = self.view.toPlainText()
        if not text.strip():
            self._notify("日志框还没有内容", "warning")
            return
        QApplication.clipboard().setText(text)
        self._notify("已复制日志内容到剪贴板", "success")

    def export_log(self):
        text = self.view.toPlainText()
        if not text.strip():
            self._notify("日志框还没有内容", "warning")
            return
        default = os.path.join(
            os.path.expanduser("~"),
            "displaytools_camera_%s.txt" % datetime.now().strftime("%Y%m%d_%H%M%S"))
        path, _ = QFileDialog.getSaveFileName(self, "导出相机日志", default, "文本文件 (*.txt)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        except Exception as exc:                                   # noqa: BLE001
            self._notify("导出失败：%s" % exc, "warning")
            return
        self._notify("已导出到 %s" % path, "success")

    # ================= 杂项 =================

    def _notify(self, message, kind="info"):
        window = self.window()
        if hasattr(window, "toast"):
            window.toast(message, kind, 2600)

    def on_page_shown(self):
        """切到本模块时不做自动采集：状态由「刷新状态」显式触发（避免每次切页都跑 adb）。"""
        return
