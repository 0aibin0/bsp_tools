"""常用工具 · 现场包

一键抓属性 / dmesg / logcat / dumpsys / 显示节点 / 截图 / 显示配置 XML，打包成 zip。

设计要点（v3.2.51）：
- 中文备注要能进文件名（safe_name 允许 CJK），否则"闪屏/花屏"这类分类词全丢；
- 现场包必须带**屏幕截图**与 **/vendor/etc/displayconfig/*.xml**，这是排查显示问题的第一手证据；
- 超时的项保留已抓到的内容并标注「超时截断」，不要整项丢；
- 临时目录用系统 temp（不污染用户的保存目录），完成后校验 zip 非空；
- 卡片结构：保存目录/备注/分组勾选 → 进度与摘要 → 明细（异常橙色、超时红色）。
"""

import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime

from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog,
                             QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                             QLineEdit, QMenu, QMessageBox, QProgressBar,
                             QSpinBox, QTextBrowser, QVBoxLayout, QWidget)

import app_config
import theme
import toolchain
import ui_widgets as W

# 背光节点路径与"按顺序试"的命令只有一处定义（显示调试模块），
# 这里直接复用，免得两边各写一份又走岔
from tools_display import (ACTUAL_BRIGHTNESS_READ,  # noqa: E402
                           BRIGHTNESS_READ, MAX_BRIGHTNESS_READ)

# (key, 界面名, 文件名, 设备端命令, 超时秒)
# 命令写成裸的设备端命令，由 build_command() 统一补 adb shell；
# key 在 BINARY_ITEMS 里的条目走二进制通道（screencap 的 PNG 不能被文本化）。
PACK_ITEMS = [
    # ---- 基础信息 ----
    ("devices", "设备列表", "devices.txt", "adb devices -l", 20),
    ("props", "系统属性", "getprop.txt", "getprop", 30),
    ("props_display", "显示相关属性", "props_display.txt",
     "getprop | grep -i -E 'display|lcm|panel|dsi|backlight'", 20),
    ("dmesg", "内核日志 dmesg", "dmesg.txt", "dmesg", 60),
    ("cmdline", "内核 cmdline", "cmdline.txt", "cat /proc/cmdline", 15),
    ("mount", "挂载信息", "mount.txt", "mount", 20),
    ("ps", "进程列表", "ps.txt", "ps -A", 30),
    ("meminfo", "内存", "meminfo.txt", "cat /proc/meminfo", 20),
    ("interrupts", "中断统计", "interrupts.txt", "cat /proc/interrupts", 20),
    # ---- 显示相关 ----
    ("display", "dumpsys display", "dumpsys_display.txt", "dumpsys display", 45),
    ("sf", "SurfaceFlinger", "dumpsys_surfaceflinger.txt",
     "dumpsys SurfaceFlinger", 60),
    ("sf_latency", "SF 帧耗时", "dumpsys_sf_latency.txt",
     "dumpsys SurfaceFlinger --latency", 40),
    ("sysfs_display", "显示/背光节点", "sysfs_display.txt",
     "ls -l /sys/class/display/ /sys/class/backlight/ /sys/class/leds/", 20),
    # 背光节点路径跟平台有关：panel0-backlight（通用/高通）或
    # sprd_backlight（展锐 T820）。原来写死的 /sys/class/leds/lcd-backlight
    # 在 T820 上不存在（实测 /sys/class/leds/ 下只有 mmc0:: / mmc1::）。
    ("brightness", "背光亮度", "brightness.txt",
     "echo '--- dirs ---'; ls /sys/class/backlight/; "
     "echo '--- brightness ---'; " + BRIGHTNESS_READ + "; "
     "echo '--- max_brightness ---'; " + MAX_BRIGHTNESS_READ + "; "
     "echo '--- actual_brightness ---'; " + ACTUAL_BRIGHTNESS_READ + "; "
     "echo '--- settings ---'; settings get system screen_brightness", 20),
    ("wm", "分辨率/密度", "wm.txt", "wm size; wm density", 20),
    ("gpio", "GPIO 状态", "gpio.txt", "cat /d/gpio", 20),
    ("screenshot", "屏幕截图", "screenshot.png", "screencap -p", 25),
    ("vendor_display", "显示配置 XML", "vendor_displayconfig.txt",
     "ls -l /vendor/etc/displayconfig/; "
     "cat /vendor/etc/displayconfig/*.xml", 25),
    # ---- 日志与状态 ----
    ("logcat", "logcat 全量", "logcat.txt", "logcat -d -v threadtime", 90),
    ("logcat_all", "logcat 全部缓冲区", "logcat_all.txt",
     "logcat -d -v threadtime -b all", 90),
    ("logcat_crash", "logcat 崩溃", "logcat_crash.txt",
     "logcat -d -b crash -v threadtime", 45),
    ("battery", "电池", "dumpsys_battery.txt", "dumpsys battery", 25),
    ("input", "输入子系统", "dumpsys_input.txt", "dumpsys input", 45),
    ("power", "电源", "dumpsys_power.txt", "dumpsys power", 30),
    ("gpu", "GPU", "dumpsys_gpu.txt", "dumpsys gpu", 30),
    ("window", "窗口", "dumpsys_window.txt", "dumpsys window", 45),
    ("meminfo_service", "dumpsys meminfo", "dumpsys_meminfo.txt",
     "dumpsys meminfo", 45),
    ("thermal", "温度服务", "dumpsys_thermalservice.txt",
     "dumpsys thermalservice", 25),
    # `adb bugreport` 是 host 侧命令（会把整份报告写成 zip），走 HOST_ITEMS 通道；
    # 体量大（10~60MB）、耗时长（1~5 分钟），默认不勾。
    ("bugreport", "完整 bugreport", "bugreport.zip", "adb bugreport", 240),
]

#: 按界面分组显示（key 必须覆盖 PACK_ITEMS 全部条目）
GROUP_ORDER = [
    ("基础信息", ["devices", "props", "props_display", "dmesg", "cmdline",
                  "mount", "ps", "meminfo", "interrupts"]),
    ("显示相关", ["display", "sf", "sf_latency", "sysfs_display", "brightness",
                  "wm", "gpio", "screenshot", "vendor_display"]),
    ("日志与状态", ["logcat", "logcat_all", "logcat_crash", "battery", "input",
                  "power", "gpu", "window", "meminfo_service", "thermal",
                  "bugreport"]),
]

#: 「自定义」分组由用户添加的命令项组成，key 形如 custom:0 / custom:1
CUSTOM_GROUP_TITLE = "自定义"

#: 内置方案：名字 → keys（None 表示"全部"）
BUILTIN_PRESETS = [
    ("常用快抓", ["devices", "props", "dmesg", "logcat", "display", "sf",
                "battery", "sysfs_display", "brightness", "wm", "screenshot",
                "vendor_display", "thermal"]),
    ("显示专项", ["devices", "props_display", "display", "sf", "sysfs_display",
                "brightness", "wm", "gpio", "screenshot", "vendor_display"]),
    ("日志专项", ["devices", "logcat", "logcat_all", "logcat_crash", "dmesg",
                "input", "thermal"]),
    ("全部", None),
]

#: 这些项走二进制通道（PNG 不能按文本写）
BINARY_ITEMS = {"screenshot"}

#: 这些项是 host 侧命令（`adb bugreport` 自己写 zip），不套 `adb shell`
HOST_ITEMS = {"bugreport"}

DEFAULT_ON = {"devices", "props", "props_display", "dmesg", "logcat", "logcat_crash",
              "display", "sf", "battery", "sysfs_display", "brightness", "wm",
              "screenshot", "vendor_display", "thermal"}

#: 现场包目录默认保留多少个
KEEP_PACKS = 30

# 这些命令带管道/分号，必须整体交给设备端 shell 解析
_SHELL_CHARS = re.compile(r"[|><&;]")
# 文件名白名单：保留中英文、数字和常见符号（原来只留 ASCII，中文备注会被整个丢掉）
_BAD_NAME_CHARS = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff._()（）-]+")


def build_command(device_command, serial=None):
    """设备端命令 → 可执行的 adb 命令行。

    serial 显式给定时用它（现场包的「每台设备各抓一份」），否则用全局选中的
    设备（toolchain.adb_shell() 已经带了 -s），两边不能叠加，否则会出现
    `adb -s A -s B`。
    """
    if serial:
        adb = "{} -s {}".format(toolchain.shell_exe("adb"), serial)
    else:
        adb = toolchain.adb_shell()
    if _SHELL_CHARS.search(device_command):
        return '{} shell "{}"'.format(adb, device_command)
    return "{} shell {}".format(adb, device_command)


def safe_name(text, fallback="device"):
    """型号/序列号/备注里可能有空格、斜杠、冒号或中文，转成安全的文件名片段。

    中文要保留（备注常写"闪屏/花屏/ESD"），空格与其它符号统一转成 '-'。
    """
    cleaned = _BAD_NAME_CHARS.sub("-", (text or "").strip())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-._")
    return cleaned or fallback


def format_summary(summary):
    """把一次抓取的结果整理成可直接贴进 JIRA 的短文本。"""
    if not summary:
        return ""
    lines = [
        "时间：{}".format(summary.get("time", "")),
        "设备：{} / {}".format(summary.get("model", "-"), summary.get("serial", "-")),
        "工具：DisplayTools {}".format(summary.get("version", "")),
        "现场包：{}（{:.1f} MB）".format(
            summary.get("name", "-"), float(summary.get("bytes", 0)) / (1024.0 * 1024)),
        "结果：成功 {} · 异常 {} · 超时 {}".format(
            summary.get("ok", 0), summary.get("warn", 0), summary.get("timeout", 0)),
    ]
    problems = summary.get("problems") or []
    if problems:
        lines.append("异常项：" + "、".join(problems))
    return "\n".join(lines)


def prune_packs(directory, keep=KEEP_PACKS):
    """只保留最近 keep 个现场包；返回删掉的个数。"""
    try:
        names = [n for n in os.listdir(directory) if n.lower().endswith(".zip")]
    except OSError:
        return 0
    if len(names) <= keep:
        return 0
    paths = [os.path.join(directory, n) for n in names]
    paths.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    removed = 0
    for path in paths[keep:]:
        try:
            os.remove(path)
            removed += 1
        except OSError:
            continue
    return removed


def parse_custom_items(raw):
    """config 里的自定义抓取项 → 和内置项一样的 5 元组（key 为 custom:N）。"""
    items = []
    for index, entry in enumerate(raw or []):
        if not isinstance(entry, dict):
            continue
        command = str(entry.get("command", "")).strip()
        if not command:
            continue
        label = str(entry.get("label", "")).strip() or "自定义项"
        filename = str(entry.get("file", "")).strip() or safe_name(label, "custom")
        if not filename.lower().endswith(".txt"):
            filename += ".txt"
        try:
            timeout = int(entry.get("timeout", 30) or 30)
        except (TypeError, ValueError):
            timeout = 30
        timeout = max(5, min(timeout, 600))
        items.append(("custom:%d" % index, label, filename, command, timeout))
    return items


def load_custom_items():
    return parse_custom_items(app_config.config().get("sitepack_custom_items", []))


def save_custom_items(items):
    app_config.config().update(sitepack_custom_items=list(items or []))


def load_presets():
    """用户保存的方案（内置方案在 BUILTIN_PRESETS 里）。"""
    raw = app_config.config().get("sitepack_presets", []) or []
    presets = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "")).strip()
        keys = entry.get("keys")
        if not name or not isinstance(keys, list):
            continue
        presets.append({"name": name, "keys": [str(k) for k in keys]})
    return presets


def save_presets(presets):
    app_config.config().update(sitepack_presets=list(presets or []))


class _CustomItemDialog(QDialog):
    """添加一条自定义抓取项：名称 / 文件名 / 设备端命令 / 超时。"""

    def __init__(self, parent=None):
        super(_CustomItemDialog, self).__init__(parent)
        self.setWindowTitle("添加自定义抓取项")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(8)

        layout.addWidget(W.heading("命令按设备端写法填，例如 dumpsys window displays", self))
        self.label_edit = QLineEdit(self)
        self.label_edit.setPlaceholderText("名称，例如 窗口焦点")
        self.file_edit = QLineEdit(self)
        self.file_edit.setPlaceholderText("文件名（可留空，自动用名称）")
        self.command_edit = QLineEdit(self)
        self.command_edit.setPlaceholderText("设备端命令，例如 dumpsys window displays")
        self.timeout_spin = QSpinBox(self)
        self.timeout_spin.setRange(5, 600)
        self.timeout_spin.setValue(30)
        self.timeout_spin.setSuffix(" s")

        for label, widget in (("名称", self.label_edit), ("文件名", self.file_edit),
                              ("命令", self.command_edit), ("超时", self.timeout_spin)):
            row = QHBoxLayout()
            row.addWidget(W.field_label(label, self))
            row.addWidget(widget, 1)
            layout.addLayout(row)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = W.soft_button("取消", None, self)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        ok = W.accent_button("添加", None, self)
        ok.clicked.connect(self._accept)
        buttons.addWidget(ok)
        layout.addLayout(buttons)

    def _accept(self):
        if not self.command_edit.text().strip():
            QMessageBox.warning(self, "缺少命令", "设备端命令不能为空")
            return
        self.accept()

    def result_entry(self):
        return {
            "label": self.label_edit.text().strip() or "自定义项",
            "file": self.file_edit.text().strip(),
            "command": self.command_edit.text().strip(),
            "timeout": self.timeout_spin.value(),
        }


class Collector(QThread):
    """逐个执行抓取项；单项失败不中断，结果全部回传给界面。"""

    step = pyqtSignal(int, int, str)            # 已完成数, 总数, 当前项名
    line = pyqtSignal(str, str)                 # 级别(ok/warn/timeout), 文本
    finished_pack = pyqtSignal(bool, str)       # 成功?, 结果路径或错误

    def __init__(self, items, out_dir, note="", serial=None, parent=None):
        super(Collector, self).__init__(parent)
        self.items = items                       # [(key, label, filename, cmd, timeout)]
        self.out_dir = out_dir
        self.note = note
        self.serial = serial
        self.summary = {}
        self._stop = False
        self._process = None

    def stop(self):
        self._stop = True
        from command_runner import kill_process_tree
        kill_process_tree(self._process)

    # ---------- 主流程 ----------

    def run(self):
        tmp_dir = tempfile.mkdtemp(prefix="displaytools_sitepack_")
        meta = []
        results = []
        total = len(self.items)
        try:
            for index, (key, label, filename, command, timeout) in enumerate(self.items, 1):
                if self._stop:
                    self.finished_pack.emit(False, "已取消")
                    return
                self.step.emit(index - 1, total, label)
                started = datetime.now()
                if key in HOST_ITEMS:
                    exit_code, payload = self._run_bugreport(tmp_dir, timeout)
                    elapsed = (datetime.now() - started).total_seconds()
                    if exit_code == 0 and payload > 0:
                        meta.append((label, filename, command, exit_code, elapsed, payload))
                        results.append((label, "ok", ""))
                        self.line.emit("ok", "{} · {:.1f} MB · {:.1f}s".format(
                            label, payload / (1024.0 * 1024), elapsed))
                    else:
                        detail = payload if isinstance(payload, str) else "bugreport 失败"
                        meta.append((label, filename, command, exit_code, elapsed, 0))
                        level = "timeout" if exit_code == -9 else "warn"
                        results.append((label, level, detail))
                        self.line.emit(level, "{} · {}".format(label, detail))
                    continue
                if key in BINARY_ITEMS:
                    exit_code, payload = self._run_binary(key, timeout)
                    elapsed = (datetime.now() - started).total_seconds()
                    if exit_code == 0 and payload:
                        try:
                            with open(os.path.join(tmp_dir, filename), "wb") as handle:
                                handle.write(payload)
                        except Exception as exc:               # noqa: BLE001
                            self.line.emit("warn", "{} 写入失败：{}".format(label, exc))
                            continue
                        size = len(payload)
                        meta.append((label, filename, command, exit_code, elapsed, size))
                        results.append((label, "ok", ""))
                        self.line.emit("ok", "{} · {:.0f} KB · {:.1f}s".format(
                            label, size / 1024.0, elapsed))
                    else:
                        detail = payload if isinstance(payload, str) else "截图失败"
                        meta.append((label, filename, command, exit_code, elapsed, 0))
                        level = "timeout" if exit_code == -9 else "warn"
                        results.append((label, level, detail))
                        self.line.emit(level, "{} · {}".format(label, detail))
                    continue

                exit_code, output = self._run_one(
                    build_command(command, self.serial), timeout)
                elapsed = (datetime.now() - started).total_seconds()
                try:
                    with open(os.path.join(tmp_dir, filename), "w",
                              encoding="utf-8", errors="replace") as handle:
                        handle.write(output or "")
                except Exception as exc:                       # noqa: BLE001
                    self.line.emit("warn", "{} 写入失败：{}".format(label, exc))
                    continue
                ok = exit_code == 0 and bool((output or "").strip())
                level = "ok" if ok else ("timeout" if exit_code == -9 else "warn")
                meta.append((label, filename, command, exit_code, elapsed,
                             len(output or "")))
                results.append((label, level,
                                "" if ok else "退出码 {}".format(exit_code)))
                self.line.emit(level, "{} · {} 行 · {:.1f}s{}".format(
                    label, len((output or "").splitlines()), elapsed,
                    "" if ok else "（退出码 {}，可能该平台不支持）".format(exit_code)))

            self._write_manifest(tmp_dir, meta, results)
            self._write_meta(os.path.join(tmp_dir, "meta.txt"),
                             self.out_dir, self.note, self.serial, meta)
            if self._stop:
                self.finished_pack.emit(False, "已取消")
                return
            pack_path = self._zip(tmp_dir)
            if pack_path is None:
                self.finished_pack.emit(False, "打包后校验失败：包是空的")
                return
            self.summary = self._build_summary(pack_path, results)
            self.step.emit(total, total, "完成")
            self.finished_pack.emit(True, pack_path)
        except Exception as exc:                               # noqa: BLE001
            self.finished_pack.emit(False, "抓取失败：{}".format(exc))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # ---------- 单条命令 ----------

    def _run_one(self, command, timeout):
        """执行一条命令，返回 (exit_code, 文本)。超时也带回已抓到的内容。"""
        try:
            self._process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                shell=True)
            out, _ = self._process.communicate(timeout=timeout)
            text = re.sub(r"\r+\n", "\n", out.decode(errors="replace"))
            return self._process.returncode, text
        except subprocess.TimeoutExpired:
            from command_runner import kill_process_tree
            kill_process_tree(self._process)
            partial = b""
            try:
                partial, _ = self._process.communicate(timeout=5)
            except Exception:                                  # noqa: BLE001
                pass
            text = re.sub(r"\r+\n", "\n", (partial or b"").decode(errors="replace"))
            return -9, text + "\n[超时截断：{}s 未跑完，以上为已抓到的部分]".format(timeout)
        except Exception as exc:                               # noqa: BLE001
            return -1, "[错误] {}".format(exc)
        finally:
            self._process = None

    def _adb_args(self):
        adb = toolchain.exe_path("adb")
        if self.serial:
            return [adb, "-s", self.serial]
        return [adb] + toolchain.serial_args()

    def _run_binary(self, key, timeout):
        """二进制抓取（目前只有 screencap）。返回 (exit_code, bytes|错误文本)。"""
        if key != "screenshot":
            return -1, "不支持的二进制项：{}".format(key)
        args = self._adb_args() + ["exec-out", "screencap", "-p"]
        try:
            completed = subprocess.run(args, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, timeout=timeout)
        except subprocess.TimeoutExpired:
            return -9, "截图超时（{}s）".format(timeout)
        except Exception as exc:                               # noqa: BLE001
            return -1, "截图失败：{}".format(exc)
        data = completed.stdout or b""
        if completed.returncode != 0 or not data.startswith(b"\x89PNG"):
            detail = (completed.stderr or b"").decode(errors="replace")[:120]
            return (completed.returncode or -1), "截图失败：{}".format(
                detail or "设备无权限")
        return 0, data

    def _run_bugreport(self, tmp_dir, timeout):
        """跑 `adb bugreport`（host 侧），把它生成的 zip 收进现场包。

        返回 (exit_code, 文件字节数) 或 (exit_code, 错误文本)。
        老版本 adb 不支持传路径，所以把工作目录指到临时目录、不给路径参数，
        再从目录里找它自己写出来的 zip。
        """
        args = self._adb_args() + ["bugreport"]
        try:
            completed = subprocess.run(
                args, cwd=tmp_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=timeout)
        except subprocess.TimeoutExpired:
            return -9, "bugreport 超时（{}s 未完成）".format(timeout)
        except Exception as exc:                               # noqa: BLE001
            return -1, "bugreport 失败：{}".format(exc)
        if completed.returncode != 0:
            tail = (completed.stdout or b"").decode(errors="replace").strip()[-200:]
            return completed.returncode, "bugreport 失败：{}".format(tail or "未知错误")
        try:
            names = [n for n in os.listdir(tmp_dir) if n.lower().endswith(".zip")]
        except OSError:
            names = []
        if not names:
            return -1, "bugreport 没有生成 zip（adb 版本过旧？）"
        names.sort(key=lambda n: os.path.getsize(os.path.join(tmp_dir, n)), reverse=True)
        source = os.path.join(tmp_dir, names[0])
        target = os.path.join(tmp_dir, "bugreport.zip")
        try:
            if os.path.abspath(source) != os.path.abspath(target):
                os.replace(source, target)
            return 0, os.path.getsize(target)
        except OSError as exc:
            return -1, "bugreport 收集失败：{}".format(exc)

    # ---------- 打包 ----------

    def _zip(self, tmp_dir):
        """打包并校验；空包返回 None（不生成垃圾 zip）。"""
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        model = safe_name(self._read_device("ro.product.model"), "device")
        serial = self.serial or self._read_device("ro.serialno")
        suffix = "_{}".format(safe_name(self.note)) if self.note.strip() else ""
        name = "{}_{}{}_{}.zip".format(model, safe_name(serial, "noserial"),
                                       suffix, stamp)
        path = os.path.join(self.out_dir, name)
        entries = [entry for entry in sorted(os.listdir(tmp_dir))
                   if os.path.isfile(os.path.join(tmp_dir, entry))]
        if len(entries) <= 1:                     # 只有 manifest / meta ⇒ 空包
            return None
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for entry in entries:
                archive.write(os.path.join(tmp_dir, entry), entry)
        try:
            with zipfile.ZipFile(path) as check:
                if len(check.namelist()) != len(entries):
                    os.remove(path)
                    return None
        except Exception:                                      # noqa: BLE001
            try:
                os.remove(path)
            except OSError:
                pass
            return None
        return path

    def _build_summary(self, path, results):
        problems = ["{}（{}）".format(label, detail or "异常")
                    for label, level, detail in results
                    if level in ("warn", "timeout")]
        return {
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "model": self._read_device("ro.product.model") or "-",
            "serial": self.serial or self._read_device("ro.serialno") or "-",
            "version": theme.APP_VERSION,
            "path": path,
            "name": os.path.basename(path),
            "bytes": os.path.getsize(path) if os.path.isfile(path) else 0,
            "ok": sum(1 for _label, level, _d in results if level == "ok"),
            "warn": sum(1 for _label, level, _d in results if level == "warn"),
            "timeout": sum(1 for _label, level, _d in results if level == "timeout"),
            "problems": problems,
        }

    def _read_device(self, prop):
        try:
            out = subprocess.run(
                build_command("getprop {}".format(prop), self.serial),
                shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=10).stdout.decode(errors="replace")
            return out.strip()
        except Exception:                                      # noqa: BLE001
            return ""

    # ---------- 清单文件 ----------

    def _write_manifest(self, tmp_dir, meta, results):
        """机器可读的清单：项 / 文件 / 命令 / 退出码 / 耗时 / 级别。"""
        levels = {label: level for label, level, _detail in results}
        items = []
        for label, filename, command, code, elapsed, size in meta:
            items.append({
                "label": label,
                "file": filename,
                "command": "adb shell {}".format(command),
                "exit_code": code,
                "elapsed": round(elapsed, 2),
                "bytes": size,
                "level": levels.get(label, "warn"),
            })
        payload = {
            "tool": "DisplayTools",
            "version": theme.APP_VERSION,
            "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "serial": self.serial or self._read_device("ro.serialno"),
            "note": self.note,
            "items": items,
        }
        try:
            with open(os.path.join(tmp_dir, "manifest.json"), "w",
                      encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
        except Exception:                                      # noqa: BLE001
            pass

    def _write_meta(self, path, out_dir, note, serial, meta):
        device_serial = serial or self._read_device("ro.serialno")
        lines = [
            "# DisplayTools 现场包",
            "抓取时间：{}".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            "工具版本：{}".format(theme.APP_VERSION),
            "adb 路径：{}".format(toolchain.exe_path("adb")),
            "设备序列号：{}".format(device_serial or "(默认设备)"),
            "备注：{}".format(note or "(无)"),
            "",
            "## 设备概况",
        ]
        for prop in ("ro.product.model", "ro.product.brand", "ro.build.display.id",
                     "ro.build.version.release", "ro.build.version.sdk",
                     "ro.hardware", "ro.board.platform"):
            lines.append("{:<28} {}".format(prop, self._read_device(prop) or "(空)"))
        lines += ["", "## 抓取清单", ""]
        lines.append("{:<18} {:<26} {:>6} {:>8} {:>9}".format(
            "项目", "文件", "退出码", "耗时(s)", "字节数"))
        for label, filename, command, code, elapsed, size in meta:
            lines.append("{:<18} {:<26} {:>6} {:>8.1f} {:>9}".format(
                label, filename, code, elapsed, size))
        lines += ["", "## 命令原文"]
        for label, _filename, command, *_rest in meta:
            lines.append("{:<18} adb shell {}".format(label, command))
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
        except Exception:                                      # noqa: BLE001
            pass


class SitePackSection(QWidget):
    """现场包抓取区。"""

    def __init__(self, parent=None):
        super(SitePackSection, self).__init__(parent)
        self._collector = None
        self._queue = []
        self._last_summary = {}
        self._group_counters = []
        self._total_selected = 0
        self._estimated_seconds = 0
        self._custom_unchecked = set()
        self.custom_items = load_custom_items()
        self.presets = load_presets()
        self.boxes = {}
        self._build_ui()
        self._refresh_counts()

    # ---------- 界面 ----------

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        layout.addWidget(self._build_main_card())
        layout.addWidget(self._build_progress_card(), 1)

    def _build_main_card(self):
        card = W.Card("一键抓取现场包")
        card.setToolTip(
            "出问题时点一下：属性 / dmesg / logcat（含崩溃）/ dumpsys / 显示节点 / "
            "截图 / 显示配置 XML 一次性抓全，打包成 zip 直接发给屏厂或贴问题单。")

        row = card.add_row()
        row.addWidget(W.field_label("保存到", card))
        self.out_edit = QLineEdit(card)
        self.out_edit.setMinimumHeight(28)
        self.out_edit.setText(app_config.config().get("sitepack_dir", ""))
        self.out_edit.setPlaceholderText("默认保存到 exe 同目录的 sitepack 文件夹")
        row.addWidget(self.out_edit, 1)
        browse = W.soft_button("浏览…", None, card)
        browse.clicked.connect(self._pick_dir)
        row.addWidget(browse)
        open_btn = W.soft_button("打开目录", "folder", card)
        open_btn.clicked.connect(self._open_dir)
        row.addWidget(open_btn)
        self.all_devices_check = QCheckBox("每台设备", card)
        self.all_devices_check.setToolTip(
            "多设备工位用：对每台已连接设备分别抓一次，文件名带各自序列号；"
            "某台失败会继续下一台")
        row.addWidget(self.all_devices_check)

        note_row = card.add_row()
        note_row.addWidget(W.field_label("备注", card))
        self.note_combo = QComboBox(card)
        self.note_combo.setEditable(True)
        self.note_combo.setMinimumHeight(28)
        self.note_combo.lineEdit().setPlaceholderText(
            "可选，会拼进文件名，例如 闪屏 / 花屏 / ESD")
        for text in app_config.config().get("sitepack_notes", []) or []:
            self.note_combo.addItem(text)
        self.note_combo.setCurrentText("")
        note_row.addWidget(self.note_combo, 1)
        clear_note = W.soft_button("清空", None, card)
        clear_note.setToolTip("清空备注")
        clear_note.clicked.connect(lambda: self.note_combo.setCurrentText(""))
        note_row.addWidget(clear_note)

        # 方案（勾选组合）：内置几个 + 用户保存的
        preset_row = card.add_row()
        preset_row.addWidget(W.field_label("方案", card))
        self.preset_combo = QComboBox(card)
        self.preset_combo.setMinimumHeight(28)
        self.preset_combo.setToolTip("选一个方案会套用它的勾选组合")
        self.preset_combo.activated.connect(self._apply_preset)
        preset_row.addWidget(self.preset_combo, 1)
        save_preset_btn = W.soft_button("保存当前…", None, card)
        save_preset_btn.setToolTip("把当前的勾选组合存成一个方案（存在 DisplayTools.json）")
        save_preset_btn.clicked.connect(self._save_preset)
        preset_row.addWidget(save_preset_btn)
        delete_preset_btn = W.soft_button("删除", None, card)
        delete_preset_btn.setToolTip("删除当前选中的自定义方案（内置方案不可删）")
        delete_preset_btn.clicked.connect(self._delete_preset)
        preset_row.addWidget(delete_preset_btn)
        add_item_btn = W.soft_button("添加自定义项…", None, card)
        add_item_btn.setToolTip("加一条自己的抓取命令，会出现在「自定义」分组里")
        add_item_btn.clicked.connect(self._add_custom_item)
        preset_row.addWidget(add_item_btn)

        for title, keys in GROUP_ORDER:
            head = QHBoxLayout()
            head.setContentsMargins(0, 6, 0, 0)     # 组与组之间留一点呼吸
            head.setSpacing(6)
            head.addWidget(W.heading(title, card))
            head.addStretch()
            counter = W.heading("", card)
            counter.setStyleSheet(
                "color:%s;background:transparent;font-size:11px;" % theme.TEXT_FAINT)
            head.addWidget(counter)
            self._group_counters.append(counter)
            card.add_layout(head)

            grid = QGridLayout()
            grid.setHorizontalSpacing(10)
            grid.setVerticalSpacing(0)
            for index, key in enumerate(keys):
                item = next((i for i in PACK_ITEMS if i[0] == key), None)
                if item is None:
                    continue
                box = QCheckBox(item[1], card)
                box.setChecked(key in DEFAULT_ON)
                command_text = item[3] if key in HOST_ITEMS else "adb shell " + item[3]
                extra = ""
                if key == "bugreport":
                    extra = "\n体量 10~60MB、耗时 1~5 分钟，会明显拉长抓取时间"
                box.setToolTip("{}\n超时：{}s\n{}{}".format(
                    item[1], item[4], command_text, extra))
                box.toggled.connect(self._refresh_counts)
                self.boxes[key] = box
                grid.addWidget(box, index // 4, index % 4)
            for col in range(4):
                grid.setColumnStretch(col, 1)
            card.add_layout(grid)

        # 自定义分组（内容随用户添加的项变化）
        self.custom_container = QWidget(card)
        self.custom_layout = QVBoxLayout(self.custom_container)
        self.custom_layout.setContentsMargins(0, 0, 0, 0)
        self.custom_layout.setSpacing(0)
        card.add(self.custom_container)
        self._rebuild_custom_group()
        self._refresh_preset_combo()

        actions = card.add_row()
        self.start_btn = W.accent_button("开始抓取", "package", card)
        self.start_btn.setMinimumWidth(110)
        self.start_btn.clicked.connect(self.start)
        actions.addWidget(self.start_btn)
        self.stop_btn = W.danger_button("取消", None, card)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        actions.addWidget(self.stop_btn)
        self.select_all = W.soft_button("全选", None, card)
        self.select_all.clicked.connect(lambda: self._check_all(True))
        actions.addWidget(self.select_all)
        self.select_none = W.soft_button("全不选", None, card)
        self.select_none.clicked.connect(lambda: self._check_all(False))
        actions.addWidget(self.select_none)
        actions.addStretch()
        self.estimate_label = W.heading("", card)
        self.estimate_label.setStyleSheet(
            "color:%s;background:transparent;font-size:11px;" % theme.TEXT_FAINT)
        actions.addWidget(self.estimate_label)
        return card

    def _build_progress_card(self):
        card = W.Card("抓取进度")
        self.progress = QProgressBar(card)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setMinimumHeight(18)
        self.progress.setTextVisible(True)
        card.add(self.progress)

        status_row = card.add_row()
        self.status_label = W.heading("就绪", card)
        self.status_label.setWordWrap(False)
        status_row.addWidget(self.status_label)
        self.summary_label = W.heading("", card)
        self.summary_label.setWordWrap(False)
        self.summary_label.setStyleSheet(
            "color:%s;background:transparent;font-size:11px;" % theme.TEXT_MUTED)
        status_row.addWidget(self.summary_label)
        status_row.addStretch()

        self.open_zip_btn = W.soft_button("打开 ZIP", "download", card)
        self.open_zip_btn.setToolTip("打开这次生成的现场包")
        self.open_zip_btn.clicked.connect(self._open_last_zip)
        self.open_zip_btn.setEnabled(False)
        status_row.addWidget(self.open_zip_btn)

        self.copy_summary_btn = W.soft_button("复制摘要", "copy", card)
        self.copy_summary_btn.setToolTip("把结果摘要复制到剪贴板（可直接贴 JIRA）")
        self.copy_summary_btn.clicked.connect(self._copy_summary)
        self.copy_summary_btn.setEnabled(False)
        status_row.addWidget(self.copy_summary_btn)

        self.detail = QTextBrowser(card)
        self.detail.setObjectName("logView")
        self.detail.setReadOnly(True)
        self.detail.setOpenExternalLinks(False)
        self.detail.setFont(theme.mono_font(9))
        self.detail.setPlaceholderText("抓取明细会显示在这里…")
        self.detail.setMinimumHeight(60)
        card.add(self.detail, 1)
        return card

    # ---------- 勾选 / 预估 ----------

    def _all_items(self):
        return list(PACK_ITEMS) + list(self.custom_items)

    def _check_all(self, checked):
        for box in self.boxes.values():
            box.setChecked(checked)

    def _group_items(self):
        """(标题, keys) 列表，内置分组 + 自定义分组。"""
        groups = list(GROUP_ORDER)
        if self.custom_items:
            groups.append((CUSTOM_GROUP_TITLE,
                           [item[0] for item in self.custom_items]))
        return groups

    def _refresh_counts(self):
        """每组右侧显示「已选 n/m」，操作行右侧显示预估的项数与最慢单项。"""
        selected = 0
        slowest = 0
        items = {item[0]: item for item in self._all_items()}
        for _title, keys in self._group_items():
            boxes = [self.boxes[k] for k in keys if k in self.boxes]
            selected += sum(1 for b in boxes if b.isChecked())
            for key in keys:
                box = self.boxes.get(key)
                if box is not None and box.isChecked():
                    slowest = max(slowest, items.get(key, (None,) * 5)[4] or 0)
        for counter, (_title, keys) in zip(self._group_counters, self._group_items()):
            boxes = [self.boxes[k] for k in keys if k in self.boxes]
            counter.setText("{}/{}".format(
                sum(1 for b in boxes if b.isChecked()), len(boxes)))
        self._total_selected = selected
        self._estimated_seconds = slowest
        if not hasattr(self, "estimate_label"):
            return
        if selected:
            self.estimate_label.setText("已选 {} 项 · 最慢单项 {}s".format(selected, slowest))
        else:
            self.estimate_label.setText("未选中任何项")

    # ---------- 自定义项 ----------

    def _rebuild_custom_group(self):
        """重建「自定义」分组（添加/删除项后调用）。"""
        while self.custom_layout.count():
            item = self.custom_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            layout = item.layout()
            if layout is not None:
                while layout.count():
                    child = layout.takeAt(0)
                    if child.widget() is not None:
                        child.widget().deleteLater()
        for item in self.custom_items:
            self.boxes.pop(item[0], None)
        self._group_counters = [c for c in self._group_counters
                                if not getattr(c, "_is_custom_counter", False)]
        if not self.custom_items:
            return

        head = QHBoxLayout()
        head.setContentsMargins(0, 6, 0, 0)
        head.setSpacing(6)
        head.addWidget(W.heading(CUSTOM_GROUP_TITLE, self.custom_container))
        head.addStretch()
        counter = W.heading("", self.custom_container)
        counter._is_custom_counter = True
        counter.setStyleSheet(
            "color:%s;background:transparent;font-size:11px;" % theme.TEXT_FAINT)
        head.addWidget(counter)
        self._group_counters.append(counter)
        holder = QWidget(self.custom_container)
        holder.setLayout(head)
        self.custom_layout.addWidget(holder)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(0)
        for index, item in enumerate(self.custom_items):
            key, label, _filename, command, timeout = item
            box = QCheckBox(label, self.custom_container)
            box.setChecked(key not in self._custom_unchecked)
            box.setToolTip("{}\n超时：{}s\nadb shell {}\n右键可删除".format(
                label, timeout, command))
            box.toggled.connect(self._refresh_counts)
            box.setContextMenuPolicy(Qt.CustomContextMenu)
            box.customContextMenuRequested.connect(
                lambda _pos, k=key, w=box: self._custom_menu(k, w))
            self.boxes[key] = box
            grid.addWidget(box, index // 4, index % 4)
        for col in range(4):
            grid.setColumnStretch(col, 1)
        grid_holder = QWidget(self.custom_container)
        grid_holder.setLayout(grid)
        self.custom_layout.addWidget(grid_holder)
        self._refresh_counts()

    def _custom_menu(self, key, widget):
        menu = QMenu(widget)
        action = menu.addAction("删除这个自定义项")
        action.triggered.connect(lambda: self._remove_custom_item(key))
        menu.exec_(widget.mapToGlobal(widget.rect().bottomLeft()))

    def _add_custom_item(self):
        dialog = _CustomItemDialog(self)
        if dialog.exec_() != QDialog.Accepted:
            return
        entry = dialog.result_entry()
        entries = list(app_config.config().get("sitepack_custom_items", []) or [])
        entries.append(entry)
        save_custom_items(entries)
        self.custom_items = parse_custom_items(entries)
        self._rebuild_custom_group()
        self._toast("已添加自定义项：{}".format(entry["label"]), "success")

    def _remove_custom_item(self, key):
        try:
            index = int(str(key).split(":", 1)[1])
        except (IndexError, ValueError):
            return
        entries = list(app_config.config().get("sitepack_custom_items", []) or [])
        if not (0 <= index < len(entries)):
            return
        label = str(entries[index].get("label", "")) or "该项"
        if QMessageBox.question(self, "删除自定义项", "确认删除「{}」？".format(label),
                                QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        entries.pop(index)
        save_custom_items(entries)
        self.custom_items = parse_custom_items(entries)
        self._rebuild_custom_group()
        self._toast("已删除 {}".format(label), "info")

    # ---------- 方案 ----------

    def _refresh_preset_combo(self):
        current = self.preset_combo.currentText()
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem("（手动勾选）", {"name": "（手动勾选）", "builtin": True,
                                                 "keys": "current"})
        for name, _keys in BUILTIN_PRESETS:
            self.preset_combo.addItem(name, {"name": name, "builtin": True,
                                             "keys": _keys})
        for preset in self.presets:
            self.preset_combo.addItem(preset["name"], {"name": preset["name"],
                                                       "builtin": False,
                                                       "keys": preset["keys"]})
        index = self.preset_combo.findText(current)
        if index >= 0:
            self.preset_combo.setCurrentIndex(index)
        self.preset_combo.blockSignals(False)

    def _apply_preset(self, _index=None):
        data = self.preset_combo.currentData() or {}
        keys = data.get("keys")
        if keys == "current":
            return                                   # 「手动勾选」不改动现有勾选
        wanted = {item[0] for item in self._all_items()} if keys is None else set(keys)
        for key, box in self.boxes.items():
            box.setChecked(key in wanted)
        self._refresh_counts()

    def _save_preset(self):
        name, ok = QInputDialog.getText(self, "保存方案", "方案名（会覆盖同名方案）：")
        name = (name or "").strip()
        if not ok or not name:
            return
        keys = [key for key, box in self.boxes.items() if box.isChecked()]
        if not keys:
            self._toast("当前没有勾选任何项", "warning")
            return
        presets = [p for p in self.presets if p["name"] != name]
        presets.append({"name": name, "keys": keys})
        save_presets(presets)
        self.presets = presets
        self._refresh_preset_combo()
        self._refresh_counts()
        self._toast("方案已保存：{}（{} 项）".format(name, len(keys)), "success")

    def _delete_preset(self):
        data = self.preset_combo.currentData() or {}
        if data.get("builtin"):
            self._toast("内置方案不能删除", "warning")
            return
        name = data.get("name")
        if not name:
            return
        if QMessageBox.question(self, "删除方案", "确认删除方案「{}」？".format(name),
                                QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        presets = [p for p in self.presets if p["name"] != name]
        save_presets(presets)
        self.presets = presets
        self._refresh_preset_combo()
        self._toast("已删除方案：{}".format(name), "info")

    # ---------- 目录 ----------

    def _target_dir(self):
        path = self.out_edit.text().strip()
        if not path:
            path = os.path.join(app_config.data_dir(), "sitepack")
        return os.path.normpath(path)

    def _pick_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "选择保存目录", self._target_dir())
        if folder:
            self.out_edit.setText(os.path.normpath(folder))

    def _open_dir(self):
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices
        path = self._target_dir()
        os.makedirs(path, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _open_last_zip(self):
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices
        path = (self._last_summary or {}).get("path")
        if path and os.path.isfile(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        else:
            self._toast("还没生成现场包", "warning")

    # ---------- 备注历史 ----------

    def _remember_note(self, note):
        note = (note or "").strip()
        if not note:
            return
        notes = [n for n in (app_config.config().get("sitepack_notes", []) or [])
                 if n != note]
        notes.insert(0, note)
        notes = notes[:5]
        app_config.config().update(sitepack_notes=notes)
        current = self.note_combo.currentText()
        self.note_combo.blockSignals(True)
        self.note_combo.clear()
        for text in notes:
            self.note_combo.addItem(text)
        self.note_combo.setCurrentText(current)
        self.note_combo.blockSignals(False)

    # ---------- 抓取 ----------

    def selected_items(self):
        return [item for item in self._all_items() if self.boxes[item[0]].isChecked()]

    def start(self):
        if self._collector is not None and self._collector.isRunning():
            return
        items = self.selected_items()
        if not items:
            self._toast("至少选一项要抓的内容", "warning")
            return
        out_dir = self._target_dir()
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as exc:                               # noqa: BLE001
            self._toast("目录不可用：{}".format(exc), "error")
            return
        note = self.note_combo.currentText().strip()
        app_config.config().update(sitepack_dir=self.out_edit.text().strip())
        if note:
            self._remember_note(note)

        self.detail.clear()
        self.progress.setValue(0)
        self.summary_label.setText("")
        self.open_zip_btn.setEnabled(False)
        self.copy_summary_btn.setEnabled(False)
        self.status_label.setText("开始抓取…")
        self._set_busy(True)

        collector = Collector(items, out_dir, note, serial=self._target_serial())
        collector.step.connect(self._on_step)
        collector.line.connect(self._on_line)
        collector.finished_pack.connect(self._on_finished)
        self._collector = collector
        collector.start()

    def _target_serial(self):
        """勾了「每台设备」就逐台抓，否则只抓当前选中的那台。

        返回 None 表示用 adb 默认设备（唯一设备时就是它）。
        """
        if not self.all_devices_check.isChecked():
            self._queue = []
            return toolchain.selected_serial() or None
        if not self._queue:
            devices = toolchain.online_devices()
            if not devices:
                return toolchain.selected_serial() or None
            self._queue = list(devices)
            self.detail.append(
                "多设备模式：{} 台（{}）".format(len(self._queue), "、".join(self._queue)))
            self._queue_total = len(self._queue)
        return self._queue[0]

    def stop(self):
        if self._collector is not None and self._collector.isRunning():
            self.status_label.setText("正在取消…")
            self._collector.stop()

    def _set_busy(self, busy):
        self.start_btn.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)
        for box in self.boxes.values():
            box.setEnabled(not busy)

    # ---------- 回调 ----------

    def _on_step(self, done, total, label):
        percent = int(done * 100 / total) if total else 0
        self.progress.setValue(percent)
        queue_total = getattr(self, "_queue_total", 0) or 0
        device_part = ""
        if queue_total > 1 and self._queue:
            device_part = "第 {}/{} 台 · ".format(
                queue_total - len(self._queue) + 1, queue_total)
        self.status_label.setText("({}{}/{}) {}".format(
            device_part, done + 1, total, label))

    def _on_line(self, level, text):
        color = {"ok": theme.TEXT, "warn": theme.WARNING,
                 "timeout": theme.DANGER}.get(level, theme.TEXT)
        mark = {"ok": "✓", "warn": "!", "timeout": "⏱"}.get(level, "·")
        self.detail.append(
            '<span style="color:{}">{} {}</span>'.format(
                color, mark, html.escape(text)))

    def _on_finished(self, ok, path):
        # 多设备模式：一台抓完接着抓下一台（失败的也继续，最后汇总）
        queue = self._queue
        if queue:
            finished = getattr(self._collector, "serial", None)
            if finished and finished in queue:
                queue.remove(finished)
            elif queue:
                queue.pop(0)
            if queue:
                self.detail.append(
                    '<span style="color:{}">--- 继续抓下一台：{} ---</span>'.format(
                        theme.TEXT_MUTED, html.escape(queue[0])))
                self._collector = None
                QTimer.singleShot(200, self.start)
                return
            self._queue = []
            self._queue_total = 0

        self._set_busy(False)
        summary = getattr(self._collector, "summary", None) or {}
        self._collector = None
        if ok:
            self.progress.setValue(100)
            self._last_summary = summary
            self.summary_label.setText(
                "✓ {} · ! {} · ⏱ {}".format(
                    summary.get("ok", 0), summary.get("warn", 0),
                    summary.get("timeout", 0)))
            self.open_zip_btn.setEnabled(True)
            self.copy_summary_btn.setEnabled(True)
            size_mb = float(summary.get("bytes", 0)) / (1024.0 * 1024)
            self.status_label.setText("完成：{}（{:.1f} MB）".format(
                os.path.basename(path), size_mb))
            self.detail.append(
                '<span style="color:{}">现场包：{}</span>'.format(
                    theme.SUCCESS, html.escape(path)))
            removed = prune_packs(os.path.dirname(path))
            if removed:
                self.detail.append(
                    '<span style="color:{}">已清理 {} 个旧现场包（保留最近 {} 个）</span>'.format(
                        theme.TEXT_FAINT, removed, KEEP_PACKS))
            self._toast("现场包已生成：{}".format(os.path.basename(path)), "success", 4200)
        else:
            self.status_label.setText("未完成：{}".format(path))
            self.detail.append(
                '<span style="color:{}">[未完成] {}</span>'.format(
                    theme.DANGER, html.escape(str(path))))
            self._toast("现场包未生成：{}".format(path), "warning", 3600)

    # ---------- 摘要 ----------

    def _copy_summary(self):
        text = format_summary(self._last_summary)
        if not text:
            self._toast("还没有可复制的摘要", "warning")
            return
        from PyQt5.QtWidgets import QApplication
        QApplication.clipboard().setText(text)
        self._toast("摘要已复制到剪贴板", "success")

    def _toast(self, message, kind="info", duration=2200):
        window = self.window()
        if hasattr(window, "toast"):
            window.toast(message, kind, duration)

    # ---------- 生命周期 ----------

    def stop_background(self):
        if self._collector is not None and self._collector.isRunning():
            self._collector.stop()
            self._collector.wait(3000)
