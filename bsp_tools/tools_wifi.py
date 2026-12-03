"""常用工具 · 无线调试（ADB over Wi-Fi）。

插线调试不方便时，先用 USB 把 adbd 切到 TCP 5555，再按设备 IP 连接。
IP 历史存在本机数据文件的 config 段里，下次直接下拉选择。
"""

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QComboBox,
                             QLabel, QMessageBox)

import app_config
import ui_widgets as W
from command_runner import CommandRunner


def wifi_address(text, port=5555):
    """把用户输入的设备地址规整成 `adb connect` 要的形式。

    - 空输入返回空串（调用方负责提示）；
    - `192.168.1.20` → `192.168.1.20:5555`；
    - 已带端口（`192.168.1.20:5555`）原样保留。
    """
    text = (text or "").strip()
    if not text:
        return ""
    if ":" not in text:
        text = "{}:{}".format(text, port)
    return text


def wifi_connected(output):
    """`adb connect` 的退出码经常是 0，真正成功要看输出。"""
    text = (output or "").lower()
    return "connected to" in text and "failed" not in text \
        and "cannot" not in text and "unable" not in text


class WifiSection(QWidget):
    """ADB over Wi-Fi 控制区。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        # runner 会被 CommonToolsPage._inject_runner 换成整页共用的输出面板
        self.runner = CommandRunner(self, title="命令输出")
        self._build_ui()
        self.load_history()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        layout.addWidget(self._build_steps_card())
        layout.addWidget(self._build_control_card())
        layout.addStretch(1)

    def _build_steps_card(self):
        """详细操作步骤放最上面，避免页面顶部只有一行控件、下面一大片空白。"""
        card = W.Card("操作步骤")
        steps = [
            "1. 先用 USB 连接设备，确认右侧「执行结果」里 `adb devices` 能看到设备。",
            "2. 点下面的「开启 5555」，把设备端的 adbd 切到 TCP 模式。",
            "3. 拔掉 USB，确保电脑和设备在同一个局域网（同一网段）。",
            "4. 填写设备 IP（端口默认 5555），点「连接」；出现 "
            "`connected to ...` 就是成功。",
            "5. 需要断开时点「断开」；IP 留空会断开全部无线设备。",
        ]
        for text in steps:
            label = QLabel(text, card)
            label.setWordWrap(True)
            card.add(label)

        note = QLabel(
            "提示：设备重启后 TCP 模式会失效，需要重新用 USB 执行一次「开启 5555」；"
            "公司网络若禁止设备互访，`adb connect` 会超时。", card)
        note.setWordWrap(True)
        note.setProperty("hint", True)
        card.add(note)
        return card

    def _build_control_card(self):
        card = W.Card("ADB over Wi-Fi")

        row = card.add_row()
        row.addWidget(W.field_label("设备 IP", card))
        self.ip_combo = QComboBox(card)
        self.ip_combo.setEditable(True)
        self.ip_combo.setMinimumHeight(28)
        self.ip_combo.setMinimumWidth(180)
        self.ip_combo.lineEdit().setPlaceholderText(
            "如 192.168.1.20（端口默认 5555）")
        row.addWidget(self.ip_combo, 1)

        self.tcpip_btn = W.soft_button("开启 5555", None, card)
        self.tcpip_btn.setToolTip("adb tcpip 5555（需要先用 USB 连着设备）")
        self.tcpip_btn.clicked.connect(self.on_tcpip)
        row.addWidget(self.tcpip_btn)

        self.connect_btn = W.accent_button("连接", "refresh", card)
        self.connect_btn.setToolTip("adb connect <IP>:5555")
        self.connect_btn.clicked.connect(self.on_connect)
        row.addWidget(self.connect_btn)

        self.disconnect_btn = W.soft_button("断开", None, card)
        self.disconnect_btn.setToolTip(
            "adb disconnect <IP>:5555；IP 留空则断开全部无线设备")
        self.disconnect_btn.clicked.connect(self.on_disconnect)
        row.addWidget(self.disconnect_btn)
        return card

    # ---------- 历史 ----------

    def load_history(self):
        """从配置里恢复 IP 下拉历史；输入框保持空白。"""
        history = app_config.config().get("wifi_ip_history", "")
        for item in history.split("\n")[:10]:
            item = item.strip()
            if item:
                self.ip_combo.addItem(item)
        self.ip_combo.setCurrentText("")

    def _remember(self, address):
        address = wifi_address(address)
        if not address:
            return []
        history = [address]
        for index in range(self.ip_combo.count()):
            item = self.ip_combo.itemText(index).strip()
            if item and item != address and item not in history:
                history.append(item)
        for item in app_config.config().get("wifi_ip_history", "").split("\n"):
            item = item.strip()
            if item and item != address and item not in history:
                history.append(item)
        history = history[:10]
        app_config.config().update(wifi_ip_history="\n".join(history))
        self.ip_combo.blockSignals(True)
        self.ip_combo.clear()
        self.ip_combo.addItems(history)
        self.ip_combo.setCurrentText(address)
        self.ip_combo.blockSignals(False)
        return history

    # ---------- 操作 ----------

    def on_tcpip(self):
        self.runner.run("adb tcpip 5555", "开启 5555")

    def on_connect(self):
        host = wifi_address(self.ip_combo.currentText())
        if not host:
            QMessageBox.warning(
                self, "参数缺失",
                "请输入设备 IP（如 192.168.1.20，端口默认 5555）")
            return None

        def on_result(code, output):
            if code == 0 and wifi_connected(output):
                self._remember(host)

        self.runner.run("adb connect {}".format(host),
                        "连接 {}".format(host), on_result=on_result)
        return host

    def on_disconnect(self):
        host = wifi_address(self.ip_combo.currentText())
        command = "adb disconnect {}".format(host) if host else "adb disconnect"
        self.runner.run(command, "断开 {}".format(host or "全部无线设备"))
        return host
