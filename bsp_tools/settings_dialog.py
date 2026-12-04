"""设置对话框。

目前主要是「工具链路径」：exe 发给没装 platform-tools 的同事时，这个是能不能
用的分界线——原来全项目写死裸 `adb`，靠 PATH 找，找不到就报 Windows 的
`'adb' is not recognized`，很难自查。

顺带把「本机数据文件」的位置显示出来：设置、命令收藏、路径书签现在都在
exe / 源码同目录的一个 `DisplayTools.json` 里，从这里能直接打开文件夹。
"""

import os
from datetime import datetime

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QLabel, QLineEdit, QPushButton, QFileDialog,
                             QDialogButtonBox, QFrame, QComboBox, QMessageBox)

import app_config
import app_data
import config_transfer
import theme
import toolchain
import ui_widgets as W

THEME_CHOICES = [
    ("system", "跟随系统"),
    ("light", "浅色"),
    ("dark", "深色"),
]


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumWidth(620)
        self.setStyleSheet(theme.build_stylesheet())
        self._config = app_config.config()
        self.restart_requested = False
        self._build()
        self._refresh_status()

    # ---------- 界面 ----------

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(12)

        layout.addWidget(W.heading("工具链路径"))
        tip = QLabel(
            "没装 platform-tools 的机器上，这里指定目录（例如 "
            r"D:\01_tools\platform-tools）或 adb.exe 全路径；留空则使用 PATH。",
            self)
        tip.setObjectName("pageSubtitle")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)

        self.dir_edit = QLineEdit(self._config.get("toolchain_dir", ""), self)
        self.dir_edit.setPlaceholderText("platform-tools 目录（留空 = 用 PATH 里的 adb）")
        self.dir_edit.setMinimumHeight(30)
        self.dir_edit.textChanged.connect(self._refresh_status)
        grid.addWidget(W.field_label("platform-tools", self), 0, 0)
        grid.addWidget(self.dir_edit, 0, 1)

        pick = QPushButton("浏览…", self)
        pick.setMinimumHeight(30)
        pick.clicked.connect(self._pick_dir)
        grid.addWidget(pick, 0, 2)

        detect = QPushButton("自动检测", self)
        detect.setMinimumHeight(30)
        detect.setToolTip("在常见安装位置与 PATH 里找 platform-tools")
        detect.clicked.connect(self._detect)
        grid.addWidget(detect, 0, 3)
        layout.addLayout(grid)

        self.status_box = QFrame(self)
        self.status_box.setObjectName("card")
        status_layout = QVBoxLayout(self.status_box)
        status_layout.setContentsMargins(12, 10, 12, 10)
        status_layout.setSpacing(4)
        self.adb_label = QLabel("", self.status_box)
        self.fastboot_label = QLabel("", self.status_box)
        for label in (self.adb_label, self.fastboot_label):
            label.setWordWrap(True)
            label.setProperty("hint", True)
            status_layout.addWidget(label)
        layout.addWidget(self.status_box)

        diag_row = QHBoxLayout()
        diag_row.setSpacing(8)
        self.diag_btn = W.soft_button("环境自检", "activity", self)
        self.diag_btn.setToolTip(
            "检查 adb / fastboot 路径、版本、adb server 与设备状态，"
            "并给出可执行建议")
        self.diag_btn.clicked.connect(self._open_diagnostics)
        diag_row.addWidget(self.diag_btn)
        diag_hint = QLabel(
            "检查路径、版本、server 与设备状态（不改配置、不装驱动）", self)
        diag_hint.setProperty("hint", True)
        diag_row.addWidget(diag_hint)
        diag_row.addStretch()
        layout.addLayout(diag_row)

        layout.addWidget(W.separator(self))

        layout.addWidget(W.heading("界面"))
        theme_row = QHBoxLayout()
        theme_row.setSpacing(8)
        theme_row.addWidget(W.field_label("主题", self))
        self.theme_combo = QComboBox(self)
        self.theme_combo.setMinimumHeight(30)
        self.theme_combo.setMinimumWidth(160)
        for key, label in THEME_CHOICES:
            self.theme_combo.addItem(label, key)
        current = self._config.get("theme", "system")
        index = max(0, [k for k, _ in THEME_CHOICES].index(current)
                    if current in [k for k, _ in THEME_CHOICES] else 0)
        self.theme_combo.setCurrentIndex(index)
        theme_row.addWidget(self.theme_combo)
        theme_row.addStretch()
        self.restart_btn = W.soft_button("保存并重启", "refresh", self)
        self.restart_btn.setToolTip("保存设置并重启应用，让主题立即生效")
        self.restart_btn.clicked.connect(self._save_and_restart)
        theme_row.addWidget(self.restart_btn)
        layout.addLayout(theme_row)
        note = QLabel("主题切换后需要重启才生效；直接点「保存并重启」即可。", self)
        note.setProperty("hint", True)
        layout.addWidget(note)

        layout.addWidget(W.separator(self))

        layout.addWidget(W.heading("本机数据文件"))
        self.data_label = QLabel("", self)
        self.data_label.setObjectName("pageSubtitle")
        self.data_label.setWordWrap(True)
        self.data_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.data_label)

        data_row = QHBoxLayout()
        data_row.setSpacing(8)
        open_btn = W.soft_button("打开所在文件夹", "folder", self)
        open_btn.setToolTip("设置、命令收藏、路径书签都在这一个文件里，方便备份/迁移")
        open_btn.clicked.connect(self._open_data_dir)
        data_row.addWidget(open_btn)

        copy_btn = W.soft_button("复制路径", "copy", self)
        copy_btn.clicked.connect(self._copy_data_path)
        data_row.addWidget(copy_btn)

        export_btn = W.soft_button("导出…", "download", self)
        export_btn.setToolTip(
            "导出命令收藏、路径书签、时序预设和大部分设置；\n"
            "窗口位置、工具链路径等本机相关项不导出")
        export_btn.clicked.connect(self._export_config)
        data_row.addWidget(export_btn)

        import_btn = W.soft_button("导入…", "upload", self)
        import_btn.setToolTip(
            "合并导入别人导出的文件：命令按文本去重、书签取并集、\n"
            "预设按名字去重，不会覆盖本机已有条目")
        import_btn.clicked.connect(self._import_config)
        data_row.addWidget(import_btn)
        data_row.addStretch()
        layout.addLayout(data_row)
        self._refresh_data_label()

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, self)
        buttons.button(QDialogButtonBox.Ok).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # ---------- 本机数据文件 ----------

    def _refresh_data_label(self):
        """显示唯一数据文件的完整路径与段大小。

        程序是"绿色版"：数据文件就在 exe / 源码同目录，跟着程序走。
        从源码跑和从 exe 跑用的是两个不同目录的文件（这里写清楚，免得改了
        一处看不到另一处）。
        """
        path = app_config.config_path()
        parts = []
        for name, label in ((app_data.SECTION_CONFIG, "设置"),
                            (app_data.SECTION_COMMANDS, "命令收藏"),
                            (app_data.SECTION_BOOKMARKS, "路径书签"),
                            (app_data.SECTION_TIMING_PRESETS, "时序预设"),
                            (app_data.SECTION_LOG_PRESETS, "日志预设")):
            section = app_data.data().get_section(name)
            if isinstance(section, dict):
                parts.append("{} {} 项".format(label, len(section)))
            elif isinstance(section, list):
                parts.append("{} {} 条".format(label, len(section)))
        self.data_label.setText(
            "{}\n（{}）".format(path, " · ".join(parts) if parts else "暂无内容"))

    def _open_data_dir(self):
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices
        folder = os.path.dirname(os.path.abspath(app_config.config_path()))
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _copy_data_path(self):
        from PyQt5.QtWidgets import QApplication
        QApplication.clipboard().setText(app_config.config_path())

    # ---------- 导入 / 导出 ----------

    def _export_config(self):
        default = os.path.join(
            os.path.expanduser("~"),
            "DisplayTools_config_{:%Y%m%d}.json".format(datetime.now()))
        path, _ = QFileDialog.getSaveFileName(
            self, "导出配置 / 命令集", default, "JSON 文件 (*.json)")
        if not path:
            return False
        try:
            config_transfer.export_to(path)
        except Exception as exc:                            # noqa: BLE001
            QMessageBox.warning(self, "导出失败", str(exc))
            return False
        QMessageBox.information(
            self, "已导出",
            "命令收藏、路径书签、预设与设置已导出到：\n{}".format(path))
        return True

    def _import_config(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入配置 / 命令集", os.path.expanduser("~"),
            "JSON 文件 (*.json)")
        if not path:
            return False
        answer = QMessageBox.question(
            self, "确认导入",
            "将把文件里的命令、书签、预设合并进本机，不会覆盖已有条目。\n"
            "设置只补本机没有的键。继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return False
        try:
            result = config_transfer.import_from(path)
        except Exception as exc:                            # noqa: BLE001
            QMessageBox.warning(self, "导入失败", str(exc))
            return False

        self._sync_widgets_from_config()
        self._refresh_data_label()
        QMessageBox.information(
            self, "已导入",
            "新增命令 {} 条、书签 {} 条、预设 {} 条、设置 {} 项。\n"
            "部分设置（如 Shell Tools 的路径）重启后生效。".format(
                result["commands"], result["bookmarks"],
                result["presets"], result["config"]))
        return True

    def _sync_widgets_from_config(self):
        """导入后把对话框里能立即反映的控件同步一下。"""
        current = self._config.get("theme", "system")
        keys = [key for key, _label in THEME_CHOICES]
        if current in keys:
            self.theme_combo.setCurrentIndex(keys.index(current))
        self.dir_edit.setText(self._config.get("toolchain_dir", ""))

    # ---------- 交互 ----------

    def _pick_dir(self):
        start = self.dir_edit.text().strip() or app_config.data_dir()
        folder = QFileDialog.getExistingDirectory(self, "选择 platform-tools 目录", start)
        if folder:
            self.dir_edit.setText(os.path.normpath(folder))

    def _detect(self):
        folder = toolchain.detect_platform_tools()
        if folder:
            self.dir_edit.setText(os.path.normpath(folder))
        else:
            self.dir_edit.setText("")
            self.status_box.setToolTip("没找到 platform-tools，请手动指定目录")

    def _open_diagnostics(self):
        """用当前输入框里的目录做一次环境自检（不要求先保存）。"""
        from env_diagnostics_dialog import EnvDiagnosticsDialog

        EnvDiagnosticsDialog(
            self, toolchain_dir=self.dir_edit.text().strip()).exec_()

    def _refresh_status(self):
        """按当前输入实时试算，避免"保存了才发现路径写错"。"""
        pending = self.dir_edit.text().strip()
        saved = self._config.get("toolchain_dir", "")
        self._config.set("toolchain_dir", pending)
        try:
            for name, label in (("adb", self.adb_label), ("fastboot", self.fastboot_label)):
                ok = toolchain.available(name)
                label.setText("{} {}".format("✓" if ok else "✗", toolchain.describe(name)))
                label.setProperty("tone", "ok" if ok else "bad")
                label.style().unpolish(label)
                label.style().polish(label)
        finally:
            # 只在对话框里试算，不写盘；点了保存才生效
            self._config.set("toolchain_dir", saved)

    # ---------- 结果 ----------

    def values(self):
        return {
            "toolchain_dir": self.dir_edit.text().strip(),
            "theme": self.theme_combo.currentData(),
        }

    def accept(self):
        self._config.update(**self.values())
        super().accept()

    def _save_and_restart(self):
        """保存设置并让主窗口重启自身（主题/图标要重启才重新绘制）。"""
        self.restart_requested = True
        self.accept()
