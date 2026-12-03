"""设置 · 环境自检对话框。"""

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                             QPlainTextEdit, QApplication)

import theme
import ui_widgets as W
from env_diagnostics import DiagnosticsWorker


class EnvDiagnosticsDialog(QDialog):
    """检查 adb / fastboot 路径、版本、server 与设备状态。"""

    def __init__(self, parent=None, toolchain_dir=None):
        super(EnvDiagnosticsDialog, self).__init__(parent)
        self._toolchain_dir = toolchain_dir
        self._worker = None
        self.setWindowTitle("环境自检")
        self.setMinimumSize(720, 520)
        self.setStyleSheet(theme.build_stylesheet())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(10)

        self.status = QLabel("正在检测 adb / fastboot 环境…", self)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.view = QPlainTextEdit(self)
        self.view.setObjectName("logView")
        self.view.setReadOnly(True)
        self.view.setFont(theme.mono_font(9))
        self.view.setPlaceholderText("检测结果会显示在这里…")
        layout.addWidget(self.view, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.redetect_btn = W.soft_button("重新检测", "refresh", self)
        self.redetect_btn.clicked.connect(self.run_checks)
        buttons.addWidget(self.redetect_btn)

        self.copy_btn = W.soft_button("复制报告", "file", self)
        self.copy_btn.setToolTip("复制完整自检报告，方便发给同事排查")
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self.copy_report)
        buttons.addWidget(self.copy_btn)

        buttons.addStretch()
        close_btn = W.soft_button("关闭", None, self)
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        QTimer.singleShot(0, self.run_checks)

    def run_checks(self):
        if self._worker is not None:
            return
        self.status.setText("正在检测 adb / fastboot 环境…")
        self.status.setStyleSheet(
            "color: {}; font-weight: 600;".format(theme.TEXT))
        self.view.setPlainText("检测中…（会执行 adb version / start-server / devices）")
        self.copy_btn.setEnabled(False)
        self.redetect_btn.setEnabled(False)

        worker = DiagnosticsWorker(self._toolchain_dir, self)
        worker.reportReady.connect(self._on_report)
        worker.finished.connect(self._on_worker_finished)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_report(self, summary, report, tone):
        colors = {"ok": theme.SUCCESS, "warn": theme.WARNING,
                  "bad": theme.DANGER}
        self.status.setText(summary)
        self.status.setStyleSheet(
            "color: {}; font-weight: 600;".format(colors.get(tone, theme.TEXT)))
        self.view.setPlainText(report)
        self.copy_btn.setEnabled(True)

    def _on_worker_finished(self):
        self._worker = None
        self.redetect_btn.setEnabled(True)

    def copy_report(self):
        text = self.view.toPlainText()
        if text.strip():
            QApplication.clipboard().setText(text)
            self.status.setText("自检报告已复制到剪贴板")
            self.status.setStyleSheet(
                "color: {}; font-weight: 600;".format(theme.SUCCESS))

    def closeEvent(self, event):
        # 命令都有超时，最多等几秒；避免窗口先销毁、线程还在发信号。
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(8000)
        super(EnvDiagnosticsDialog, self).closeEvent(event)
