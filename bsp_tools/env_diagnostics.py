"""adb / fastboot 环境自检（Doctor）。

只读诊断：不修改配置、不安装驱动，只把「路径、版本、server、设备状态」
查清楚并给一句可执行的建议，方便把 exe 发给别人后快速定位环境问题。

真正执行命令的部分放在 QThread 里（`DiagnosticsWorker`），避免启动 server
或等待 adb 响应时卡住界面。
"""

import subprocess
from datetime import datetime

from PyQt5.QtCore import QThread, pyqtSignal

import toolchain

# Windows 下别让 adb / fastboot 弹黑框
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(program, args, timeout):
    """执行一个诊断命令，返回 (是否成功, 输出, 错误说明)。"""
    try:
        completed = subprocess.run(
            [program] + list(args),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, creationflags=_CREATE_NO_WINDOW)
        return (completed.returncode == 0,
                completed.stdout.decode(errors="replace").strip(), None)
    except FileNotFoundError:
        return False, "", "找不到可执行文件"
    except subprocess.TimeoutExpired:
        return False, "", "执行超时（{} 秒）".format(timeout)
    except Exception as exc:                               # noqa: BLE001
        return False, "", str(exc)


def _first_line(text):
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def device_advice(devices):
    """根据 `adb devices` 解析结果，给设备状态的处理建议。"""
    if not devices:
        return ["未检测到设备：确认 USB 线、设备端「USB 调试」开关，"
                "以及 Windows 驱动是否安装。"]
    notes = []
    for serial, state in devices:
        if state == "device":
            continue
        if state == "unauthorized":
            notes.append("{}：设备未授权，请在设备屏幕上点「允许 USB 调试」。"
                         .format(serial))
        elif state == "offline":
            notes.append("{}：设备离线，尝试重新插拔 USB、重启 adb server，"
                         "或换线 / 换 USB 口。".format(serial))
        else:
            notes.append("{}：状态为 {}，不是正常的 device。".format(serial, state))
    if len(devices) > 1:
        notes.append("检测到多台设备：工具会自动带 -s，请确认下拉框选的是目标设备。")
    return notes or ["设备状态正常。"]


def judge(adb_ok, devices, fastboot_ok):
    """给出 (结论, 色调)。色调用于对话框标题：ok / warn / bad。"""
    if not adb_ok:
        return "ADB 环境异常：请先解决 adb 路径、版本或 server 启动问题", "bad"
    if any(state != "device" for _serial, state in devices):
        return "ADB 可用，但设备状态需要处理", "warn"
    if not devices:
        return "ADB 环境正常，当前未连接设备", "ok"
    return "环境正常，已连接 {} 台设备".format(len(devices)), "ok"


def collect_report(toolchain_dir=None):
    """执行完整自检，返回 (结论, 报告文本, 色调)。

    toolchain_dir 用于设置对话框里还没保存的临时目录；None 表示读配置。
    """
    adb_path = toolchain.exe_path("adb", toolchain_dir)
    adb_desc = toolchain.describe("adb", toolchain_dir)
    fast_desc = toolchain.describe("fastboot", toolchain_dir)
    fast_path = toolchain.exe_path("fastboot", toolchain_dir)

    adb_version_ok, adb_version_out, adb_error = _run(
        adb_path, ["version"], 4)
    adb_ok = adb_version_ok

    server_text = "未执行（adb version 失败）"
    devices_text = "未执行"
    devices = []
    if adb_version_ok:
        server_ok, server_out, server_error = _run(
            adb_path, ["start-server"], 6)
        server_text = (server_out.strip() or
                       ("正常" if server_ok else (server_error or "启动失败")))
        # server 起不来就没法谈设备状态，结论按环境异常处理
        adb_ok = server_ok
        if server_ok:
            devices_ok, devices_out, devices_error = _run(
                adb_path, ["devices", "-l"], 6)
            devices_text = devices_out or devices_error or "(空)"
            devices = toolchain.parse_devices(devices_out)

    fast_ok = False
    fast_version_text = "未找到（不影响 adb 调试）"
    fast_devices_text = "未执行"
    if toolchain.available("fastboot", toolchain_dir):
        fast_version_ok, fast_version_out, fast_error = _run(
            fast_path, ["--version"], 4)
        fast_ok = fast_version_ok
        fast_version_text = (_first_line(fast_version_out) or
                             fast_error or "未获取")
        if fast_ok:
            _ok, fast_devices_out, fast_devices_error = _run(
                fast_path, ["devices"], 5)
            fast_devices_text = fast_devices_out or fast_devices_error or "(空)"

    advice = device_advice(devices)
    summary, tone = judge(adb_ok, devices, fast_ok)

    lines = [
        "DisplayTools 环境自检",
        "时间：{}".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        "结论：{}".format(summary),
        "",
        "ADB",
        "  路径：{}".format(adb_desc),
        "  版本：{}".format(
            _first_line(adb_version_out) or adb_error or "未获取"),
        "  Server：",
    ]
    lines.extend("    " + line for line in server_text.splitlines() if line.strip())
    lines.append("  设备：")
    lines.extend("    " + line for line in devices_text.splitlines() if line.strip())
    lines.append("  建议：")
    lines.extend("    " + item for item in advice)
    lines.extend([
        "",
        "Fastboot",
        "  路径：{}".format(fast_desc),
        "  版本：{}".format(fast_version_text),
        "  设备：",
    ])
    lines.extend("    " + line for line in fast_devices_text.splitlines()
                 if line.strip())
    lines.extend([
        "",
        "说明：本自检只读取环境，不安装驱动、不修改配置。",
    ])
    return summary, "\n".join(lines), tone


class DiagnosticsWorker(QThread):
    """后台跑 `collect_report`，避免 adb start-server 卡住界面。"""

    #: 结论、完整报告、色调
    reportReady = pyqtSignal(str, str, str)

    def __init__(self, toolchain_dir=None, parent=None):
        super(DiagnosticsWorker, self).__init__(parent)
        self._toolchain_dir = toolchain_dir

    def run(self):
        try:
            summary, report, tone = collect_report(self._toolchain_dir)
        except Exception as exc:                           # noqa: BLE001
            summary = "环境自检失败"
            report = "环境自检时发生异常：\n{}".format(exc)
            tone = "bad"
        self.reportReady.emit(summary, report, tone)
