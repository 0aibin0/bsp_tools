"""DisplayTools 主窗口。

v3.1.0 起改为「左侧边栏导航 + 右侧卡片内容区」的现代桌面工具布局：
- 侧边栏切换页面（替代原顶部 Tab）
- 顶部标题栏显示当前页面说明 + 全局操作
- 状态栏显示设备状态、时钟
- Ctrl+K 打开命令面板，快速执行常用命令
"""

import json
import os
import sys

from PyQt5.QtCore import (Qt, QTimer, QDateTime, QPropertyAnimation, QEasingCurve,
                          QRect, QPoint, QUrl, QProcess)
from PyQt5.QtGui import QIcon, QKeySequence, QDesktopServices
from PyQt5.QtWidgets import QApplication, QMainWindow, QLabel, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QStackedWidget, QShortcut, QComboBox

import app_config
import app_runtime
import command_palette
import command_store
import info_dialog
import theme
import toolchain
from sidebar import Sidebar


#: 窗口最小尺寸的绝对下限：再小内容会挤成一团，宁可让页内滚动条兜底
MIN_WINDOW_WIDTH = 960
MIN_WINDOW_HEIGHT = 560
#: 正常屏幕的默认 / 舒适尺寸
DEFAULT_WINDOW_WIDTH = 1360
DEFAULT_WINDOW_HEIGHT = 840
#: 默认窗口尺寸版本：老版本存过的大尺寸只迁移一次，之后用户拖多大就记多大
WINDOW_DEFAULT_VERSION = 3
#: 逻辑尺寸低于这里视为窄屏/小屏，启用紧凑布局
COMPACT_BREAKPOINT_WIDTH = 1360
COMPACT_BREAKPOINT_HEIGHT = 800
#: 估算窗口边框/标题栏占用的像素：resize() 设的是客户区，外框还要再占一圈
WINDOW_FRAME_WIDTH = 16
WINDOW_FRAME_HEIGHT = 48


def compute_window_min_size(available):
    """按屏幕可用区收最小窗口尺寸，避免窗口比屏幕还大。

    1200×700 是内容按三列排布时的舒适下限；但在 1920×1080@150% 下
    逻辑可用区只有 1280×693，硬性 1300×700 会让窗口超出屏幕，右侧
    状态栏和设备下拉框看不到。页内（常用工具 / Shell Tools）已有滚动兜底，
    所以这里可以按可用区收。返回值再夹到绝对下限，防止极端小屏把布局压烂。
    """
    width, height = 1200, 700
    if available is not None and available.width() > 0:
        width = min(width, available.width() - 40)
        height = min(height, available.height() - 60)
    return max(width, MIN_WINDOW_WIDTH), max(height, MIN_WINDOW_HEIGHT)


def is_compact_screen(available):
    """屏幕逻辑尺寸不足时启用紧凑布局（侧边栏/模块导航收窄）。"""
    if available is None:
        return False
    return (available.width() < COMPACT_BREAKPOINT_WIDTH
            or available.height() < COMPACT_BREAKPOINT_HEIGHT)


def _load_int_pair(raw):
    """把配置里存的 "[894, 705]" 还原成 (894, 705)；不合法返回 None。

    app_config 用字符串存一切值，列表读回来是 JSON 文本，不能直接当序列用。
    兼容老数据：也接受 "894,705" 这种逗号分隔写法。
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        parsed = [part for part in text.strip("[]").split(",")]
    if not isinstance(parsed, (list, tuple)) or len(parsed) != 2:
        return None
    try:
        width, height = int(parsed[0]), int(parsed[1])
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


class _LazyModule(object):
    """把模块导入推迟到第一次真正使用。

    update_check 一被导入就会连带拉起 urllib.request + zipfile，实测约 60ms
    （冷启动时更贵）。但启动阶段根本用不到它——只有用户点「检查更新」或者
    3 秒后的自动检查才需要。这里保持 `update_check.xxx` 的写法不变，
    只在首次访问属性时才真正 import。
    """

    def __init__(self, name):
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_module", None)

    def _load(self):
        module = object.__getattribute__(self, "_module")
        if module is None:
            import importlib
            module = importlib.import_module(
                object.__getattribute__(self, "_name"))
            object.__setattr__(self, "_module", module)
        return module

    def __getattr__(self, item):
        return getattr(self._load(), item)


update_check = _LazyModule("update_check")

from initcode_builder import InitcodeBuilderPage
from transform_tools import TransformPage
from shell_tools import ShellToolsPage
from tools_page import CommonToolsPage


# 页面注册表：key -> (标题, 副标题, 构造类, 侧边栏分组, 图标)
PAGE_DEFS = [
    # 用户要求：Shell Tools 在第一行，常用工具在第二行（同属「常用」分组，
    # 原来的「调试工具」分组因此并入「常用」）。
    ("shell", "Shell Tools", "adb / fastboot 设备控制与调试",
     ShellToolsPage, "常用", "terminal"),
    ("tools", "常用工具", "日志 · 设备 · 显示 · 现场包 · 触摸 · 系统 · 性能 · 文件 · 收藏",
     CommonToolsPage, "常用", "grid"),
    ("initcode", "Initcode Builder", "把寄存器读写描述转换成 initcode",
     InitcodeBuilderPage, "转换工具", "code"),
    # LK→Kernel / Kernel→LK / LK→BAT 合并成一页：三者界面结构完全相同，
    # 各占一行把侧边栏撑得很长。方向在页面顶部切换。
    ("transform", "Initcode 格式转换", "LK ↔ Kernel 互转 · LK → BAT · UNISOC → QCOM",
     TransformPage, "转换工具", "arrow_right"),
]

# 命令面板的可选命令清单已并入 command_store（与「常用工具 · 命令收藏」
# 共用 DisplayTools.json 的 commands 段）：面板里能搜、能新增、能改。


def resource_path(*parts):
    """兼容 PyInstaller 打包后的资源路径。"""
    if getattr(sys, 'frozen', False):
        base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(sys.executable)))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, *parts)


class Toast(QLabel):
    """右下角浮层提示。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.hide()
        self._anim = QPropertyAnimation(self, b"geometry", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_message(self, text, kind="info", duration=2200, width_hint=None,
                     center_x=None):
        self._center_x = center_x
        palette = {
            "info": (theme.SURFACE, theme.TEXT, theme.BORDER_STRONG),
            "success": (theme.SUCCESS_SOFT, "#0b7a3d", "#bfe6cd"),
            "warning": (theme.WARNING_SOFT, "#8a5a10", "#f0dcb4"),
            "error": (theme.DANGER_SOFT, "#b3383c", "#f3c5c6"),
        }[kind if kind in ("info", "success", "warning", "error") else "info"]
        bg, fg, border = palette
        self.setStyleSheet(
            f"QLabel#toast {{ background: {bg}; color: {fg};"
            f" border: 1px solid {border}; border-radius: 10px;"
            f" padding: 10px 16px; font-size: 13px; }}")
        self.setText(text)
        self.adjustSize()
        # 用户口径（2026-12-15）：浮层宽度跟当前页右侧的日志/结果框一致；
        # 没有日志框的页面退回到「按内容收窄、最宽 420px」。
        limit = min(420, max(self.parent().width() - 40, 200))
        if width_hint:
            limit = max(min(width_hint, self.parent().width() - 40), 200)
            width = limit
        else:
            width = min(max(self.width() + 8, 200), limit)
        self.setFixedWidth(width)
        height = self.heightForWidth(width)
        if height <= 0:
            height = self.sizeHint().height()
        self.setFixedSize(width, height)
        self._reposition()
        self.show()
        self.raise_()
        self._anim.stop()
        self._anim.setStartValue(QRect(self.x(), self.y() + 14, width, height))
        self._anim.setEndValue(QRect(self.x(), self.y(), width, height))
        self._anim.start()
        self._hide_timer.start(duration)

    def _reposition(self):
        parent = self.parent()
        if parent is None:
            return
        # 有日志框时按它的中心对齐（左右边都跟日志框齐），否则贴右下角
        center = getattr(self, "_center_x", None)
        if center is not None:
            x = center - self.width() // 2
        else:
            x = parent.width() - self.width() - 22
        y = parent.height() - self.height() - 60
        self.move(max(x, 10), max(y, 10))


class _LazyPageMap(dict):
    """页面字典：取值时自动把占位页换成真实页面。

    启动时只建当前页，其余是空占位（页面惰性创建）。但代码里大量地方是
    直接 `window.pages[key]` 取页面的——自测、截图脚本、快捷操作都这么写。
    这里重载取值，让那些写法照旧能用，取到的一定是真实页面。
    """

    def __init__(self, host):
        super().__init__()
        self._host = host

    def raw_get(self, key, default=None):
        """不做惰性解析的原始取值（内部用，避免递归）。"""
        return dict.get(self, key, default)

    def __getitem__(self, key):
        page = dict.__getitem__(self, key)
        host = self._host
        if type(page) is QWidget and key in host._page_factories:
            return host._ensure_page(key)
        return page

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    # 遍历时也解析成真实页面：调用方（自测、check_layout、capture_ui）默认
    # 认为遍历出来的是"能用的页面"，拿到裸 QWidget 占位就会炸
    # （例如 check_layout 里 page.sections 直接 AttributeError）。
    # 惰性加载的收益在**启动**，不在遍历——会遍历的场景本来就要把所有页面都用上。
    def values(self):
        return [self[key] for key in list(dict.keys(self))]

    def items(self):
        return [(key, self[key]) for key in list(dict.keys(self))]

    def keys(self):
        return list(dict.keys(self))


class _DeviceStatusProbe(object):
    """后台查 adb 设备状态，避免启动/切页时同步等子进程。

    用 Python threading 而不是 QThread：QThread 是 QObject，父窗口销毁时
    如果还在跑会触发 "QThread: Destroyed while thread is still running"。
    多窗口场景（自测里连续建好几个 MainWindow）很容易踩到。
    这里用 daemon 线程 + 主线程定时轮询，窗口销毁时线程自然脱离、不影响退出。
    """

    def __init__(self):
        self._result = None
        self._thread = None

    def start(self):
        import threading
        if self._thread is not None and self._thread.is_alive():
            return
        def work():
            ok, desc, devices = False, "未连接设备", []
            try:
                # 一次 `adb devices` 同时拿到「有没有设备」和「哪些在线」。
                # 原来分别调 probe_device() 和 online_devices()，启动时白跑
                # 两遍 adb（每次都要等 server 握手，冷启动能差出几百毫秒）。
                found, error = toolchain.list_devices_checked()
            except Exception as exc:                  # noqa: BLE001
                found, error = [], str(exc)
            if error:
                desc = "adb 不可用（{}）".format(error)
            elif found:
                serials = [serial for serial, _state in found]
                ok = True
                desc = serials[0] + (" +%d" % (len(serials) - 1)
                                     if len(serials) > 1 else "")
                devices = [serial for serial, state in found if state == "device"]
            self._result = (ok, desc, list(devices))

        self._thread = threading.Thread(target=work, daemon=True,
                                        name="device-status-probe")
        self._thread.start()

    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    def take(self):
        """取结果（只取一次）。"""
        result, self._result = self._result, None
        return result


class MainWindow(QMainWindow):
    def __init__(self, parent=None):
        super(MainWindow, self).__init__(parent)
        self.setWindowTitle(f"{theme.APP_NAME} {theme.APP_VERSION}")
        icon_path = resource_path('icon_img', 'classification.png')
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.resize(DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT)

        self.pages = _LazyPageMap(self)
        self._page_factories = {}
        self._device_probe = None
        self._toast = None

        # 屏幕逻辑可用区：150% 缩放下 1920×1080 只有 1280×693，
        # 硬编码 1300×700 会放不下。紧凑布局也按这个判断。
        screen = QApplication.primaryScreen()
        self._screen_available = (screen.availableGeometry()
                                  if screen is not None else None)
        self._compact = is_compact_screen(self._screen_available)

        self._build_ui()
        self.nav.set_compact(self._compact)
        self._build_shortcuts()
        self._start_clock()

        # 最小尺寸跟随内容：Shell Tools 的三列网格在更小的窗口里会互相
        # 重叠，所以这里量一遍**真实页面**的最小需求。
        # 注意：QStackedWidget.minimumSizeHint() 只算当前页，必须临时切到
        # 每个页面量一遍，否则会漏掉 Shell Tools 的高度需求。
        # 这些数值与窗口大小无关，测一次就缓存到配置里，后续启动直接用，
        # 不必为了量尺寸把所有页面都建出来（那会让惰性创建白做）。
        #
        # 注意：app_config.get() 永远返回**字符串**（内部是 str(value)），
        # 所以这里存进去的列表读回来是 "[894, 705]"。必须 json.loads 还原，
        # 不能判断 isinstance(cached, (list, tuple)) —— 那样永远不成立，
        # 缓存等于没做，每次启动都会重新测量。
        cached = _load_int_pair(app_config.config().get("layout_min_size"))
        if cached is not None:
            self.content_min_width, self.content_min_height = cached
        else:
            max_w, max_h = self._measure_pages()
            # 默认 1360x840：执行结果面板固定 240px + 内容区最宽模块 600px
            # 需要这个宽度，再窄内容区会出现横向滚动条（最小 1300 是底线）。
            self.content_min_width = max_w + theme.SIDEBAR_WIDTH + 20
            self.content_min_height = max_h + 96
            app_config.config().update(
                layout_min_size=json.dumps(
                    [self.content_min_width, self.content_min_height]))
            app_config.config().save()

        self.setMinimumSize(*compute_window_min_size(self._screen_available))
        self._restore_geometry()

        self.nav.select(self._restore_page(), emit=True)
        QTimer.singleShot(300, self.refresh_device_status)
        QTimer.singleShot(400, self._startup_selfcheck)
        QTimer.singleShot(1200, self._notify_last_crash)

    # ================= 配置读写 =================

    def _restore_geometry(self):
        """恢复上次窗口位置与大小；没有记录或超出屏幕就退回默认尺寸。"""
        config = app_config.config()
        width = config.get_int("window_width", 0)
        height = config.get_int("window_height", 0)
        # 老版本默认 1360×840（实际常被拖到 1471×906）。升级后把旧尺寸
        # 只忽略一次，让所有人先看到新的 1240×800；之后再拖多大都照常记住。
        version = config.get_int("window_default_version", 1)
        if version < WINDOW_DEFAULT_VERSION:
            width = height = 0
            # 同时把旧尺寸清掉：迁移后用户如果直接强杀进程，下次启动也不会
            # 又捡回 1920×1080 这种大尺寸。正常关窗会写入新的实际尺寸。
            config.update(window_default_version=WINDOW_DEFAULT_VERSION,
                          window_width=0, window_height=0)
        min_width, min_height = self.minimumWidth(), self.minimumHeight()
        if width >= min_width and height >= min_height:
            screen = QApplication.primaryScreen()
            if screen is not None:
                available = screen.availableGeometry()
                # 换到更小的屏幕或改了缩放后，上次的尺寸可能比屏幕还大；
                # 先夹到可用区（扣掉边框），再判断坐标是否还在屏幕里。
                width = min(width, available.width() - WINDOW_FRAME_WIDTH)
                height = min(height, available.height() - WINDOW_FRAME_HEIGHT)
                if not available.intersects(QRect(
                        config.get_int("window_x", 0), config.get_int("window_y", 0),
                        width, height)):
                    self.resize(width, height)
                    return
            self.resize(width, height)
            x = config.get_int("window_x", -1)
            y = config.get_int("window_y", -1)
            if x >= 0 and y >= 0:
                if screen is not None:
                    # 别把窗口挪到可用区外面（右下角最容易露出去）
                    x = max(available.left(), min(
                        x, available.right() - width + 1))
                    y = max(available.top(), min(
                        y, available.bottom() - height + 1))
                self.move(x, y)
            return

        default_width = min(max(DEFAULT_WINDOW_WIDTH, self.content_min_width), 1700)
        default_height = min(max(DEFAULT_WINDOW_HEIGHT, self.content_min_height), 1000)
        if self._screen_available is not None:
            default_width = min(default_width,
                                self._screen_available.width() - WINDOW_FRAME_WIDTH)
            default_height = min(default_height,
                                 self._screen_available.height() - WINDOW_FRAME_HEIGHT)
        self.resize(max(default_width, min_width), max(default_height, min_height))

    def _restore_page(self):
        key = app_config.config().get("last_page", "tools")
        return key if key in self.pages else "tools"

    def _save_geometry(self):
        config = app_config.config()
        normal = self.normalGeometry()
        config.update(
            window_width=normal.width(),
            window_height=normal.height(),
            window_x=normal.x(),
            window_y=normal.y(),
            last_page=self._current_page_key(),
            toolchain_dir=config.get("toolchain_dir", ""),
        )

    def _current_page_key(self):
        """当前页 key：读 objectName，别遍历 pages.items()。

        `_LazyPageMap.items()` 会把占位页解析成真实页面——关窗保存几何时
        为了找当前页把所有惰性页面都建出来，白花 100~300ms，页面构造异常
        还会让关窗变崩。占位页和真实页的 objectName 都是 `page_<key>`，
        直接取名字是 O(1)，不触发任何构造。
        """
        current = self.stack.currentWidget()
        name = current.objectName() if current is not None else ""
        if name.startswith("page_"):
            key = name[len("page_"):]
            if key in self._page_factories:
                return key
        return "tools"

    # ================= 启动自检 =================

    def _startup_selfcheck(self):
        """adb 找不到就得马上说，否则用户点任何按钮都只看到一句系统报错。"""
        missing = [name for name, ok in toolchain.detect_report().items() if not ok]
        if not missing:
            return
        names = " / ".join(missing)
        self.toolchainLabel.setText("⚠ 未找到 {}".format(names))
        self.toolchainLabel.setToolTip(
            "{}。点击这里指定 platform-tools 目录。".format(
                "\n".join(toolchain.describe(n) for n in missing)))
        self.toolchainLabel.setProperty("tone", "bad")
        self.toolchainLabel.style().unpolish(self.toolchainLabel)
        self.toolchainLabel.style().polish(self.toolchainLabel)
        self.toolchainLabel.show()
        self.toast("未找到 {}，点状态栏提示可设置路径".format(names), "error", 4200)

    def _notify_last_crash(self):
        """上次运行崩过就提示一次，并把 crash.log 归档。"""
        notice = app_runtime.take_crash_notice()
        if not notice:
            return
        self.toast("上次运行异常退出，详情见 crash.log", "warning", 3600)
        self.crash_notice = notice

    def show_settings(self):
        from settings_dialog import SettingsDialog

        before = app_config.config().get("toolchain_dir", "")
        dialog = SettingsDialog(self)
        result = dialog.exec_()
        # 导入配置是立即生效的（即使随后点了取消），让收藏页刷新一下
        self.on_commands_changed()
        if result != dialog.Accepted:
            return
        if getattr(dialog, "restart_requested", False):
            self.restart_application()
            return
        after = app_config.config().get("toolchain_dir", "")
        if after != before:
            ok = toolchain.available("adb")
            self.toolchainLabel.setVisible(not ok)
            if ok:
                self.toast("adb 已找到：{}".format(toolchain.adb()), "success", 3200)
            else:
                self.toast("这个路径下没找到 adb，请再确认", "error", 3200)
        else:
            self.toast("设置已保存", "success", 1800)

    def show_crash_log(self):
        path = app_config.crash_log_path()
        if not os.path.isfile(path):
            self._info_box("崩溃日志", "没有崩溃记录。")
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                content = handle.read()[-2000:]
        except Exception as exc:                           # noqa: BLE001
            content = "读取失败：{}".format(exc)
        self._info_box("崩溃日志", "文件位置：{}\n\n{}".format(path, content))

    def refresh_device_status(self):
        """后台查询 adb 设备连接状态，避免阻塞界面启动。

        以前这里其实是同步调 `check_device_connected()`（注释写"后台"但没做），
        adb 首次启动要 100~400ms，启动后 300ms 正好卡在用户第一次操作上。
        现在真的丢到线程里跑，结果回主线程再更新 UI。
        """
        shell_page = self.pages.raw_get("shell")
        if getattr(shell_page, "_busy", False) is True:
            return
        probe = getattr(self, "_device_probe", None)
        if probe is not None and probe.is_running():
            return
        probe = _DeviceStatusProbe()
        self._device_probe = probe
        probe.start()
        QTimer.singleShot(120, self._poll_device_status)

    def _poll_device_status(self):
        """等后台探测出结果，回主线程更新状态栏与下拉框。"""
        probe = getattr(self, "_device_probe", None)
        if probe is None:
            return
        if probe.is_running():
            QTimer.singleShot(120, self._poll_device_status)
            return
        result = probe.take()
        if result is not None:
            self._apply_device_status(*result)

    def _apply_device_status(self, ok, desc, devices):
        """后台探测结果回到主线程后更新状态栏与设备下拉框。"""
        self.set_device_status(f"设备：{desc}", ok)
        self._fill_device_combo(devices)

    def _fill_device_combo(self, devices):
        """用已知的设备列表填充下拉框，保持当前选择不丢。

        设备列表由后台探测线程查好传进来——下拉框的更新只在主线程做。
        """
        devices = list(devices or [])
        current = toolchain.selected_serial()
        self.deviceCombo.blockSignals(True)
        self.deviceCombo.clear()
        self.deviceCombo.addItem("默认设备（不指定 -s）", "")
        for serial in devices:
            self.deviceCombo.addItem(serial, serial)
        index = self.deviceCombo.findData(current)
        self.deviceCombo.setCurrentIndex(index if index >= 0 else 0)
        self.deviceCombo.blockSignals(False)

        # 选了具体设备但它已经掉线：退回默认并提示，避免命令全打到空气里
        if current and current not in devices:
            toolchain.set_serial("")
            self.toast("设备 {} 已离线，已切回默认设备".format(current), "warning", 3600)
            self.deviceCombo.setCurrentIndex(0)

    def _on_device_changed(self, _index):
        serial = self.deviceCombo.currentData() or ""
        if serial == toolchain.selected_serial():
            return
        toolchain.set_serial(serial)
        app_config.config().update(device_serial=serial)
        if serial:
            self.toast("已切换到设备 {}".format(serial), "success", 2600)
        else:
            self.toast("已切回默认设备", "info", 2000)
        # 状态栏跟着显示当前设备
        self.set_device_status("设备：{}".format(serial or "默认设备"), True)

    # ================= 界面搭建 =================

    def _build_ui(self):
        root = QWidget(self)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ---- 侧边栏 ----
        self.nav = Sidebar(root)
        self.nav.pageSelected.connect(self.on_nav_selected)
        self._populate_nav()

        # ---- 右侧内容区 ----
        content = QWidget(root)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        content_layout.addWidget(self._build_header())

        self.stack = QStackedWidget(content)
        self.stack.setContentsMargins(0, 0, 0, 0)
        content_layout.addWidget(self.stack, 1)

        # 页面惰性创建：只有当前页在启动时真正构建，其余等首次切换时再建。
        # 常用工具页有 1033 个控件，构造一个 ResultPanel 第一次要 ~148ms
        # （首个 QPlainTextEdit 的字体/样式初始化），全部预建会让启动多花
        # 1 秒多；切页时再建，用户几乎感知不到（单页 20~200ms）。
        for key, _title, _subtitle, _cls, _section, _icon in PAGE_DEFS:
            placeholder = QWidget()
            placeholder.setObjectName(f"page_{key}")
            self.pages[key] = placeholder
            self._page_factories[key] = _cls
            self.stack.addWidget(placeholder)

        root_layout.addWidget(self.nav)
        root_layout.addWidget(content, 1)
        self.setCentralWidget(root)
        # ---- 状态栏 ----
        self._build_statusbar()

        self._toast = Toast(root)

    def _populate_nav(self):
        current_section = None
        for key, _title, _subtitle, _cls, section, icon_name in PAGE_DEFS:
            if section != current_section:
                self.nav.add_section(section)
                current_section = section
            self.nav.add_page(key, _title, icon_name)

        self.nav.add_quick_actions("快捷操作", [
            ("devices", "列出设备", "terminal"),
            ("root", "获取 root", "refresh"),
            ("remount", "remount", "upload"),
            ("debugfs", "挂载 debugfs", "folder"),
            ("cmdline", "启动参数", "file"),
            ("screencap", "截图并保存", "monitor"),
            ("power", "电源键", "power"),
            ("reboot", "重启设备", "history"),
        ])
        self.nav.quickAction.connect(self.on_quick_action)
        self.nav.add_footer()

    def on_quick_action(self, key):
        """侧边栏快捷操作。"""
        shell_page = self.pages.get("shell")
        if key == "screencap":
            self.nav.select("shell")
            shell_page.on_sc_pull()
            return
        command, label = {
            "devices": ("adb devices", "列出设备"),
            "root": ("adb root", "获取 root"),
            "remount": ("adb remount", "remount"),
            "debugfs": ("adb shell mount -t debugfs none /d", "挂载 debugfs"),
            "cmdline": ("cat /proc/cmdline", "读取启动参数"),
            "reboot": ("adb reboot", "重启设备"),
            # 电源键原来在 Shell Tools 的 func 卡上，挪到侧边栏（页面不再摆一份）
            "power": ("adb shell input keyevent 26", "电源键按下"),
        }.get(key, (None, None))
        if command is None:
            return
        self.nav.select("shell")
        shell_page.run_command(command, label)

    def _build_header(self):
        bar = QWidget(self)
        bar.setObjectName("headerBar")
        bar.setFixedHeight(64)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(22, 8, 18, 8)
        layout.setSpacing(10)

        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        self.pageTitle = QLabel("常用工具", bar)
        self.pageTitle.setObjectName("pageTitle")
        self.pageSubtitle = QLabel("", bar)
        self.pageSubtitle.setObjectName("pageSubtitle")
        texts.addWidget(self.pageTitle)
        texts.addWidget(self.pageSubtitle)
        layout.addLayout(texts)
        layout.addStretch()

        self.paletteBtn = self._header_button("命令面板", "search", "Ctrl+K 快速执行常用命令")
        self.paletteBtn.clicked.connect(self.show_command_palette)
        layout.addWidget(self.paletteBtn)

        self.helpBtn = self._header_button("帮助", "help", "查看各功能说明")
        self.helpBtn.clicked.connect(self.show_help)
        layout.addWidget(self.helpBtn)

        self.aboutBtn = self._header_button("关于", "info", "关于本工具（含版本记录）")
        self.aboutBtn.clicked.connect(self.show_about)
        layout.addWidget(self.aboutBtn)

        self.settingsBtn = self._header_button("设置", "settings", "工具链路径 / 主题")
        self.settingsBtn.clicked.connect(self.show_settings)
        layout.addWidget(self.settingsBtn)

        return bar

    def _header_button(self, text, icon_name, tooltip):
        btn = QPushButton(text, self)
        btn.setIcon(theme.icon(icon_name, theme.TEXT_MUTED, 16, 1.6))
        btn.setCursor(Qt.PointingHandCursor)
        btn.setProperty("compact", True)
        btn.setProperty("ghost", True)
        btn.setToolTip(tooltip)
        return btn

    def _build_statusbar(self):
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)

        self.deviceLabel = QLabel("设备：检测中…", self)
        self.deviceLabel.setObjectName("statusChip")
        bar.addWidget(self.deviceLabel)

        # 多设备切换：工位上常同时插着几台板子，不加 -s 时 adb 会随机挑一台，
        # 调试结果对不上号。这里选一次，之后所有命令（含 QProcess 的）都带 -s。
        self.deviceCombo = QComboBox(self)
        self.deviceCombo.setObjectName("deviceCombo")
        self.deviceCombo.setMinimumHeight(22)
        self.deviceCombo.setMinimumWidth(150)
        self.deviceCombo.setToolTip("选择要操作的设备（切换后所有命令都会带上 -s）")
        self.deviceCombo.currentIndexChanged.connect(self._on_device_changed)
        bar.addWidget(self.deviceCombo)

        self.refreshDevicesBtn = QPushButton("刷新", self)
        self.refreshDevicesBtn.setProperty("compact", True)
        self.refreshDevicesBtn.setProperty("ghost", True)
        self.refreshDevicesBtn.setToolTip("重新扫描已连接设备")
        self.refreshDevicesBtn.setCursor(Qt.PointingHandCursor)
        self.refreshDevicesBtn.clicked.connect(self.refresh_device_status)
        bar.addWidget(self.refreshDevicesBtn)

        self.busyLabel = QLabel("", self)
        self.busyLabel.setObjectName("statusChip")
        self.busyLabel.hide()          # 空闲时不占位，见 set_busy
        bar.addWidget(self.busyLabel)

        # adb 没找到时才显示，点了直接进设置——否则用户只会看到一堆
        # 「不是内部或外部命令」，不知道该改什么
        self.toolchainLabel = QLabel("", self)
        self.toolchainLabel.setObjectName("statusChip")
        self.toolchainLabel.setCursor(Qt.PointingHandCursor)
        self.toolchainLabel.hide()
        self.toolchainLabel.mousePressEvent = lambda _e: self.show_settings()
        bar.addWidget(self.toolchainLabel)

        self.clockLabel = QLabel("", self)
        self.clockLabel.setObjectName("statusChip")
        bar.addPermanentWidget(self.clockLabel)

        self.authorLabel = QLabel(theme.APP_AUTHOR, self)
        self.authorLabel.setObjectName("statusChip")
        bar.addPermanentWidget(self.authorLabel)

    def _build_shortcuts(self):
        QShortcut(QKeySequence("Ctrl+K"), self, self.show_command_palette)
        QShortcut(QKeySequence("F1"), self, self.show_help)
        # 快捷键跟随侧边栏顺序：Ctrl+1 永远是第一行，避免改顺序后对不上
        for index, (key, *_) in enumerate(PAGE_DEFS, start=1):
            QShortcut(QKeySequence("Ctrl+%d" % index), self,
                      lambda k=key: self.nav.select(k))

    def _start_clock(self):
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_clock)
        self.timer.start(1000)
        self._update_clock()

    def _update_clock(self):
        now = QDateTime.currentDateTime()
        self.clockLabel.setText(now.toString("yyyy-MM-dd HH:mm:ss"))

    # ================= 导航 =================

    def _measure_pages(self):
        """把所有页面建出来量一遍最小尺寸，返回 (max_w, max_h)。

        只在配置里没有缓存值时调用一次（首次启动，或缓存被清掉）。
        量完把这些页面留在 self.pages 里——已经建好了，直接用掉，
        不要为了"保持惰性"再扔掉。

        量尺寸用 minimumSizeHint 而不是 sizeHint：后者受当前窗口大小影响，
        在窄窗口里会给出偏小的值，导致之后真实切换到该页时挤成一团。
        """
        self.stack.setUpdatesEnabled(False)
        current_key = None
        for key, page in list(self.pages.items()):
            if page is self.stack.currentWidget():
                current_key = key
                break
        max_w = max_h = 0
        try:
            for key in list(self._page_factories):
                page = self._ensure_page(key)
                if page is None:
                    continue
                self.stack.setCurrentWidget(page)
                self.stack.adjustSize()
                hint = page.minimumSizeHint()
                max_w = max(max_w, hint.width())
                max_h = max(max_h, hint.height())
        finally:
            if current_key is not None:
                restored = self.pages.raw_get(current_key)
                if restored is not None and self.stack.indexOf(restored) >= 0:
                    self.stack.setCurrentWidget(restored)
            self.stack.setUpdatesEnabled(True)
        return max_w, max_h

    def _ensure_page(self, key):
        """返回 key 对应的真实页面；第一次访问时才真正构建。

        启动时只建当前页，其余是空占位。这样常用工具页那 1033 个控件
        不会拖慢启动；切到哪页建哪页，页内构建 20~200ms。
        """
        page = self.pages.raw_get(key)          # 不用 .get，那会递归回这里
        if page is not None and not self._is_placeholder(page):
            return page
        factory = self._page_factories.get(key)
        if factory is None:
            return page
        page = factory()
        page.setObjectName(f"page_{key}")
        setter = getattr(page, "set_compact", None)
        if self._compact and callable(setter):
            setter(True)
        placeholder = self.pages.raw_get(key)
        self.pages[key] = page
        if placeholder is not None:
            index = self.stack.indexOf(placeholder)
            if index >= 0:
                # 先插入新页接管原位置，再移除占位页：先删会让 index 失效，
                # 后面 insertWidget(-1) 会跑到末尾，尺寸测量时切页就对不上。
                self.stack.insertWidget(index, page)
                self.stack.removeWidget(placeholder)
                placeholder.deleteLater()
            else:
                self.stack.addWidget(page)
        else:
            self.stack.addWidget(page)
        return page

    def _is_placeholder(self, page):
        """占位页是没有子类的裸 QWidget；真实页面都继承 BaseToolPage 等。"""
        return type(page) is QWidget

    def on_nav_selected(self, key):
        page = self._ensure_page(key)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        for pkey, title, subtitle, _cls, _section, _icon in PAGE_DEFS:
            if pkey == key:
                self.pageTitle.setText(title)
                self.pageSubtitle.setText(subtitle)
                break
        if hasattr(page, "on_page_shown"):
            page.on_page_shown()

    # ================= 全局提示 =================

    def toast(self, message, kind="info", duration=2200):
        if self._toast is not None:
            width, center = self._toast_anchor()
            self._toast.show_message(message, kind, duration, width, center)

    def _toast_anchor(self):
        """浮层的锚点：当前页右侧日志框的 (宽度, 中心 x)。

        宽度跟日志框一致，水平位置也按日志框中心对齐（用户 2026-12-15：
        浮层要跟 Log 框居中对齐）。找不到日志框时返回 (None, None)。
        """
        page = self.stack.currentWidget()
        if page is None:
            return None, None
        for name in ("textBrowser", "logView", "detail", "console", "preview"):
            widget = getattr(page, name, None)
            if isinstance(widget, QWidget) and widget.isVisible():
                width = widget.width()
                if width >= 160:
                    host = self._toast.parent() or self
                    center = widget.mapTo(host, widget.rect().center()).x()
                    return width, center
        return None, None

    def set_device_status(self, text, ok=True):
        # 序列号很长（如 99022393342169），状态栏在 1400px 窗口下会被挤，
        # 超过 14 字符时截断**显示**，完整值放 tooltip。
        # 注意：之前是先截断 text 再拿去 setToolTip，导致 tooltip 也是省略号，
        # 长序列号根本看不到全的。这里保留原值给 tooltip。
        full = text
        if len(full) > 14:
            text = full[:12] + "…"
        self.deviceLabel.setText(f"● {text}")
        self.deviceLabel.setToolTip(full)
        self.deviceLabel.setProperty("tone", "ok" if ok else "muted")
        self.deviceLabel.style().unpolish(self.deviceLabel)
        self.deviceLabel.style().polish(self.deviceLabel)

    def set_busy(self, busy):
        self.busyLabel.setText("执行中…" if busy else "")
        # 空闲时整块隐藏：胶囊样式下空标签会显示成一个空框（看起来像坏掉了）
        self.busyLabel.setVisible(bool(busy))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._toast is not None:
            self._toast._reposition()

    def closeEvent(self, event):
        """关闭前停掉后台线程，避免 QThread 在运行中被销毁。"""
        try:
            self._save_geometry()
        except Exception:
            pass
        # 设备探测用 daemon 线程，窗口销毁不需要等它：进程退出时系统回收。
        # 这里只清引用，不做阻塞等待（等待会卡住关闭）。
        self._device_probe = None
        # 只处理**已经创建**的页面：惰性加载下大部分还是占位页，
        # 用 raw_get 逐个判断，避免为了关闭把所有页面都建出来。
        for key in list(self._page_factories):
            page = self.pages.raw_get(key)
            if page is None or self._is_placeholder(page):
                continue
            for name in ('stop_background', 'stop'):
                hook = getattr(page, name, None)
                if callable(hook):
                    try:
                        hook()
                    except Exception:
                        pass
                    break
        super().closeEvent(event)

    # ================= 命令面板 =================

    def show_command_palette(self):
        """命令面板（Ctrl+K）。

        数据源和「常用工具 · 命令收藏」是同一份数据（command_store → DisplayTools.json）：
        面板里搜得到收藏页里加的命令；面板里现敲的命令也能直接存进收藏。
        """
        dlg = command_palette.CommandPaletteDialog(command_store.store(), self)
        dlg.commandChosen.connect(self._run_on_shell)
        dlg.manageRequested.connect(self._open_favorites)
        dlg.commandSaved.connect(self._on_command_saved)
        dlg.exec_()
        return dlg

    def _on_command_saved(self, name, added):
        if added:
            self.toast(f"已收藏命令「{name}」", "success")
        else:
            self.toast("这条命令已经在收藏里了", "info")
        self.on_commands_changed()

    def _open_favorites(self):
        """跳到常用工具的「命令收藏」页。"""
        self.nav.select("tools")
        page = self.pages.get("tools")
        if page is not None:
            page.show_section("favorites")

    def on_commands_changed(self):
        """命令收藏有任何增删改时调用：让命令收藏页刷新，两处始终一致。"""
        page = self.pages.get("tools")
        section = getattr(page, "sections", {}).get("favorites") if page else None
        if section is not None and hasattr(section, "reload"):
            section.reload()

    def _run_on_shell(self, command, label):
        page = self.pages.get("shell")
        if page is None:
            return
        command_store.store().record_recent(command)
        self.nav.select("shell")
        # 执行结果、完成/失败都只在 Shell Tools 右侧的 Log 框里显示，不弹浮层
        page.run_command(command, label)

    # ================= 对话框 =================

    def _info_box(self, title, text, width=None, height=None, actions=None):
        """说明框：固定尺寸 + 正文可滚动。

        以前用 QMessageBox.setText()，正文是 QLabel，文字一长对话框就跟着长，
        超出屏幕的部分完全看不到（更新日志就是这么"看不全"的）。

        更新检查的结果都走这里：结果必须留在屏幕上让用户看清，不能像浮层那样
        几秒就消失（"点了一下弹窗一闪而过"就是这么来的）。
        """
        dialog = info_dialog.InfoDialog(
            title, text, self, actions=actions,
            **({} if width is None else {"width": width}),
            **({} if height is None else {"height": height}))
        dialog.exec_()
        return dialog

    def show_changelog(self):
        self._info_box("更新日志",
                       "v3.2.57 (2026-12-15, 当前)\n"
                       "  - 浮层位置修正：宽度跟着当前页右侧日志框之外，水平中心也对齐\n"
                       "    日志框（_toast_anchor 返回宽度 + 中心，实测 Log 中心 1204 /\n"
                       "    浮层中心 1204，差 0），不再按窗口右边距定位。\n"
                       "  - selftest 447 → 448 项（新增「浮层中心 = Log 框中心」）。\n\n"
                       "v3.2.56 (2026-12-15)\n"
                       "  - 浮层保留，宽度改成跟当前页右侧的日志/结果框一致（Shell 页\n"
                       "    实测 240×240 一致，正好压在 Log 卡片下方对齐），不再按\n"
                       "    窗口宽度铺满；没有日志框的页面退回「按内容收窄、最宽 420px」。\n"
                       "  - 恢复 v3.2.55 去掉的完成浮层（快捷操作、命令线程报错、\n"
                       "    CommandRunner 面板页），Log 框仍写结果、不再重复 [完成] 行。\n"
                       "  - selftest 447 项（含「浮层宽度 = Log 框宽度」断言）。\n\n"
                       "v3.2.55 (2026-12-14)\n"
                       "  - 完成/失败提示只写右侧 Log 框：快捷操作（电源键 / reboot /\n"
                       "    root / remount…）、自定义命令、GPIO 查询等执行完只在\n"
                       "    Log 末尾加一行「[完成] xxx（退出码 0）」/「[失败] …」，\n"
                       "    不再另外弹浮层。\n"
                       "  - CommandRunner 有结果面板的页面同样不再 toast；命令面板执行\n"
                       "    收藏命令时去掉「已在 Shell Tools 执行」提示。\n"
                       "  - 浮层宽度按内容收窄、最宽 420px（长文本在框内换行），\n"
                       "    不再按窗口宽度铺满；设置保存 / 更新检查 / 性能告警等\n"
                       "    提醒仍然保留。\n"
                       "  - selftest 443 → 447 项。\n\n"
                       "v3.2.54 (2026-12-10)\n"
                       "  - 全项目清理无引用代码：删除 37 个死函数/常量/方法、45 个未用\n"
                       "    import（+148 / -290 行），功能不变（selftest 443 项、\n"
                       "    check_initcode 154 项全过）。\n"
                       "  - 打包精简：修掉 Qt 翻译文件过滤 bug（qtbase_*.qm 25 个一直没被\n"
                       "    跳过）、去掉 Qt5Svg/Qt5DBus、excludes 补 argparse/tarfile/\n"
                       "    decimal/bz2/lzma、开启 optimize=2。\n"
                       "  - exe 22.01 MB → 20.04 MB（-2.06 MB / -8.9%）。\n\n"
                       "v3.2.53 (2026-12-10)\n"
                       "  - Initcode Builder 大改：\n"
                       "    · 生成后报出「已生成 N 条 · 丢弃 M 行」，丢弃行的行号与原文\n"
                       "      在 tooltip 里（注释和空行不算丢弃），不再静默吃数据\n"
                       "    · 「当前格式」与生成状态分成两行，状态可选中复制、三色分级\n"
                       "    · 新增 填入示例 / 载入… / 保存输出… / 行尾逗号开关；\n"
                       "      Ctrl+Enter 生成、Ctrl+Shift+C 复制输出\n"
                       "    · GEN_WR 指令名输入框只在选中 GEN_WR 时可编辑\n"
                       "    · 反向区加「清空」，「输出格式」下拉挪到输出框标题旁，\n"
                       "      状态补上字节数统计\n"
                       "    · 去掉格式卡「命令格式」标题、分隔线，卡片与左侧文本框对齐\n"
                       "    · 输入/输出四个 hex 框关掉自动换行，一行严格一条 initcode\n"
                       "  - check_initcode 140 → 154 项；selftest 443 项。\n\n"
                       "v3.2.52 (2026-12-10)\n"
                       "  - 顶栏精简：去掉「更新日志」按钮，版本记录并入「关于」\n"
                       "    （看完更新日志关掉后回到关于框）；顶栏现在是\n"
                       "    命令面板 / 帮助 / 关于 / 设置 四个按钮。\n"
                       "  - 新增 F1 打开使用说明（帮助正文的快捷键表已补）。\n"
                       "  - selftest 440 → 443 项。\n\n"
                       "v3.2.51 (2026-12-10)\n"
                       "  - 现场包大改：抓取项 18 → 29（补截图、显示配置 XML、温度、bugreport、\n"
                       "    logcat 全部缓冲区、电源 / GPU / 窗口 / dumpsys meminfo 等）；\n"
                       "    中文备注能进文件名，超时项保留已抓内容，空包校验、保留最近 30 个。\n"
                       "  - 现场包勾选分「基础 / 显示 / 日志与状态 / 自定义」四组，带每项超时提示；\n"
                       "    支持保存勾选组合为「方案」、添加自定义抓取项（右键删除）。\n"
                       "  - 完成摘要（成功/异常/超时）+ 打开 ZIP + 复制摘要；异常橙、超时红。\n"
                       "  - selftest 423 → 440 项。\n\n"
                       "v3.2.50 (2026-12-09)\n"
                       "  - 触摸调试改版：快捷位置按设备真实分辨率换算（不再写死 1080×2400），\n"
                       "    坐标注入合并成一张卡（点击 / 长按 / 双击 / 滑动），支持截图点选坐标，\n"
                       "    页面一屏放下；触摸可视化带开关状态回显。\n"
                       "  - 事件抓取可选 3/5/10 秒并支持停止，结果解析成列表，可复制、导出 CSV。\n"
                       "  - 录制可手动停止并自动落盘，回放支持最近录制与 0.5x/1x/2x 倍速。\n"
                       "  - 删掉与侧边栏重复的「电源」，按键支持 KEYCODE 自动补全；selftest 423 项。\n\n"
                       "v3.2.49 (2026-12-09)\n"
                       "  - 常用工具新增「摄像头调试」：相机列表（解析 dumpsys media.camera，\n"
                       "    兼容 Camera / Camera device / Camera HAL device 几种写法）、\n"
                       "    设备与 HAL 状态（cameraserver / HAL 版本 / 闪光灯 / SELinux）、\n"
                       "    快速操作（打开相机 / 拍照 / 录像 / 拉取最新照片 / adb root /\n"
                       "    重启相机服务）、相机 tag 日志抓取（过滤 / 复制 / 导出）。\n"
                       "  - 拉取照片的保存目录可自定义，记入 DisplayTools.json。\n"
                       "  - selftest 402 → 410 项。\n\n"
                       "v3.2.48 (2026-12-09)\n"
                       "  - 整体 UI 重构：卡片加淡阴影与主色强调条，按钮/输入统一\n"
                       "    圆角与悬停、聚焦、禁用三态，侧边栏与模块导航激活态重做，\n"
                       "    滚动条、表格、状态栏、日志区一并精修；深色主题同步。\n"
                       "  - 布局密度不变（1360×840 下显示调试页仍一屏放下）。\n\n"
                       "v3.2.47 (2026-12-08)\n"
                       "  - 侧边栏顺序调整：Shell Tools 移到第一行、常用工具第二行；\n"
                       "    Ctrl+1~4 改为跟随侧边栏顺序，不再写死。\n"
                       "  - 日志分析新增「复制」按钮：把日志框当前内容（已过过滤）\n"
                       "    复制到剪贴板，空内容时给出提示。\n"
                       "  - CI：推 tag 自动建 GitHub Release 并挂 exe 附件。\n\n"
                       "v3.2.46 (2026-12-04)\n"
                       "  - 修「检查更新」被旧 Release 压住：/releases/latest 仍返回\n"
                       "    旧版（v3.2.40）时，再查 tags 取较新的版本号；tags 更新时\n"
                       "    从仓库 bsp_tools/dist 取 exe。\n"
                       "  - selftest 401 → 402 项。\n\n"
                       "v3.2.45 (2026-12-04)\n"
                       "  - 单文件 exe 裁剪未使用的 Qt 组件：多语言翻译、\n"
                       "    qminimal/qoffscreen/qwebgl 平台插件、未用图片插件。\n"
                       "  - exe 体积 25.1MB → 23.0MB，启动解包量减少。\n"
                       "  - 继续保留单文件分发方式。\n\n"
                       "v3.2.44 (2026-12-04)\n"
                       "  - 常用工具页模块按需创建：打开页面只建容器和导航，\n"
                       "    切到哪个模块才构造哪个；共享执行器在模块创建时注入，\n"
                       "    关闭时只停已经创建的模块。\n"
                       "  - 实测常用工具页容器构建 124~140ms → 8ms 左右；\n"
                       "    新增模块不再拖慢打开常用工具页。\n"
                       "  - selftest 399 → 401 项。\n\n"
                       "v3.2.43 (2026-12-04)\n"
                       "  - 无线调试：自动读取设备 IP（ip route / ip addr），新增一键重连。\n"
                       "  - 性能监控：新增 CSV 导出；阈值告警支持在「阈值设置…」里\n"
                       "    修改 CPU / 内存 / 温度 / 电量 / 帧率 / Data 六项阈值。\n"
                       "  - 快捷入口整理：侧边栏删除「抓现场包」；Shell Tools 的 func\n"
                       "    只保留自定义命令，screencap 删除，录屏移到显示调试并增加导出。\n"
                       "  - selftest 388 → 399 项。\n\n"
                       "v3.2.42 (2026-12-04)\n"
                       "  - 时序 / 带宽计算卡片行顺序调整：屏体档案第一行、\n"
                       "    屏幕 DPI 第二行、分辨率/刷新率第三行，porch 行保持第四行。\n"
                       "  - selftest 387 → 388 项。\n\n"
                       "v3.2.41 (2026-12-04)\n"
                       "  - 日志分析：新增「错误摘要」，按 tag + 归一化消息聚类，\n"
                       "    显示每组次数和最后一条样例；过滤预设可保存 / 删除。\n"
                       "  - 触摸调试：新增事件录制 / 回放，getevent -t 保存原始事件，\n"
                       "    回放通过 sendevent 重放（部分机型需要 root）。\n"
                       "  - 文件管理：支持多选批量上传 / 下载，本地文件可直接拖进\n"
                       "    目录列表上传。\n"
                       "  - 显示调试：时序预设升级为「屏体档案」，同时保存时序和\n"
                       "    屏幕 DPI 参数。\n"
                       "  - selftest 375 → 387 项。\n\n"
                       "v3.2.40 (2026-12-03)\n"
                       "  - 设置里新增「环境自检」：检查 adb / fastboot 实际路径、\n"
                       "    版本、adb server 与设备状态（device / unauthorized /\n"
                       "    offline），并给出处理建议；支持后台检测和复制报告。\n"
                       "  - 不随包分发 platform-tools，文件大小不变。\n"
                       "  - selftest 371 → 375 项。\n\n"
                       "v3.2.39 (2026-12-03)\n"
                       "  - 显示调试 · 背光卡重新排版：亮度条固定 150px，不再被\n"
                       "    右侧按钮挤成一条缝；读取 / 读 actual / 写节点分两行摆放；\n"
                       "  - 删除亮度表功能：移除「亮度表…」按钮、brightness_map.py、\n"
                       "    brightness_map_dialog.py 及相关自测。\n"
                       "  - selftest 388 → 371 项。\n\n"
                       "v3.2.38 (2026-12-03)\n"
                       "  - 新功能：\n"
                       "    · 时序参数预设：命名保存 / 载入 / 删除 / 导出 txt；\n"
                       "    · 常用工具新增「无线调试」：tcpip 5555 / connect /\n"
                       "      disconnect，IP 历史自动保存；\n"
                       "    · Ctrl+K 命令面板顶部显示最近使用（最多 10 条，去重）；\n"
                       "    · 设置里支持配置 / 命令集导出与合并导入；\n"
                       "    · 日志分析新增过滤预设（显示/DSI、ESD、Panic、闪屏、触摸）。\n"
                       "  - 界面：\n"
                       "    · 默认窗口 1360×840（老版本存过的大尺寸只忽略一次），\n"
                       "      Shell Tools 内容可完整显示；\n"
                       "    · 执行结果面板加宽到 280px（文本框 250px），复制 / 导出 /\n"
                       "      清除 / 停止不再被压缩；\n"
                       "    · 执行结果面板新增「清除」按钮；\n"
                       "    · 显示调试删除 DCS 包构造整块，Panel 信息改横排，\n"
                       "      时序 / 带宽卡不再被压扁。\n"
                       "  - selftest 364 → 388 项。\n\n"
                       "v3.2.37 (2026-12-03)\n"
                       "  - 启动 / 关窗稳定性：\n"
                       "    · 关窗保存几何时不再遍历所有惰性页面（原来会把 4 个页面\n"
                       "      全建出来，实测多花 122ms，页面构造异常还会让关窗变崩）；\n"
                       "    · 启动设备探测只跑一次 adb devices（原来 probe_device 与\n"
                       "      online_devices 各跑一遍）；\n"
                       "    · 设备信息查询线程改成可杀进程，关窗不再干等 4 秒\n"
                       "      （实测 0.32s 结束）；\n"
                       "    · adb_commands.log 超过 512KB 时截到 384KB，留出余量，\n"
                       "      减少反复整文件重写；\n"
                       "    · 单实例锁提前到建窗口之前，重复双击不再白建界面。\n"
                       "  - 界面适配：\n"
                       "    · 最小窗口尺寸按屏幕逻辑可用区自动收：1920×1080@150%\n"
                       "      下从硬性 1300×700 改为 1240×633，窗口不再超出屏幕；\n"
                       "    · 窄屏自动紧凑模式：侧边栏 208→184、模块导航 150→132；\n"
                       "    · 侧边栏套滚动区，快捷操作变多或窗口变矮时出滚动条，\n"
                       "      不再压扁底栏；\n"
                       "    · 设置里新增「保存并重启」，改主题后不用手动关开。\n"
                       "  - selftest 355 → 364 项。\n\n"
                       "v3.2.36 (2026-12-02)\n"
                       "  - mipi clk 对齐计算表格 t820-lcm-porch.xlsx：结果区去掉\n"
                       "    byte clock（表格里没有它，徒增困惑），只留 mipi clk 一项，\n"
                       "    单位改成 MHz（对齐表 F11=INT(H11/1e6)）。24bpp 时与表格\n"
                       "    完全同值（1280.00 MHz，实测差 0）。\n"
                       "  - 显示调试精简：删掉「背光节点」「DSI 节点」「显示相关属性」\n"
                       "    三条查询（亮度卡的读取已给节点值，再摆 ls 是重复入口），\n"
                       "    剩余三条改成一行一条竖排，窗口再窄命令名也放得下。\n"
                       "  - 新增「可支持刷新率」按钮：dumpsys SurfaceFlinger |\n"
                       "    grep -A8 \"displayModes\"，列设备声明的显示模式档位。\n"
                       "  - 修分辨率/密度/刷新率的「读取」不回填：原来只把结果打进\n"
                       "    日志面板，没接 on_result 回调（_on_wm_size 明明能填框）。\n"
                       "    现在三个读取都会把值填进对应下拉框，Override 优先、\n"
                       "    fps=90.0 规整成 90。\n"
                       "  - power-key 从 Shell Tools 的 func 卡挪到侧边栏「快捷操作」\n"
                       "    （页面不再摆重复入口），侧边栏新增电源图标。\n\n"
                       "v3.2.35 (2026-11-05)\n"
                       "  - 性能复盘后修掉一个真实瓶颈：adb_commands.log 的写入方式。\n"
                       "    原来每行输出都 open + write + close 一次文件（logcat 滚动时\n"
                       "    是高频路径），而且文件只增不减——本机实测已涨到 682KB。\n"
                       "    现在改成攒够 8KB 再落盘、超过 512KB 只保留末尾，命令结束时\n"
                       "    强制 flush 保证不丢内容。\n"
                       "    实测 5000 行日志：2563ms → 107ms（约 24 倍）。\n"
                       "  - 其余路径复查结论：启动与切页已优化到位。MainWindow 构造\n"
                       "    951ms 里有 170ms 是 Qt 首次创建状态栏的一次性成本（第二次\n"
                       "    调用就是 0ms），属于固有开销；空闲事件循环 3 秒 185 次采样、\n"
                       "    中位 15ms、无超过 50ms 的卡顿。\n"
                       "  - selftest 348 → 355 项。\n\n"
                       "v3.2.34 (2026-10-27)\n"
                       "  - fastboot flash 卡片新增 devices 按钮（fastboot devices）：\n"
                       "    烧录前确认设备在 fastboot 模式，不用等 flash 报\n"
                       "    \"no devices/emulators found\"。按钮排布：Flash ·\n"
                       "    bootloader · devices · reboot，正好是操作顺序。\n"
                       "  - 查询结果会同步到状态栏：有设备显示序列号（多台显示 +N）、\n"
                       "    没设备显示「未连接（fastboot）」、失败显示「查询失败」。\n"
                       "  - 修两个问题：\n"
                       "    · fastboot 的 error 行会被当成设备名（状态栏显示「设备：error:」），\n"
                       "      现在过滤 error / fastboot: / < waiting > / * daemon * 这些行；\n"
                       "    · 状态栏 tooltip 一直是省略号——原先把截断后的文字设给\n"
                       "      toolTip，长序列号根本看不到完整值。现在保留原值。\n"
                       "  - selftest 340 → 348 项。\n\n"
                       "v3.2.33 (2026-10-27)\n"
                       "  - fastboot flash 的两个分区行前面各加了一个勾选框：勾上就刷\n"
                       "    这一行，不勾就跳过。比原来「按填没填来判断」直观——\n"
                       "    取消勾选时填好的分区和镜像会保留，下次勾上直接刷。\n"
                       "  - 去掉「跳过未填的行」选项（勾选框的语义已经覆盖它了）。\n"
                       "  - 勾了但没填全时仍然报错，并指明「第 N 行缺什么」，不会静默跳过。\n"
                       "  - 两行的勾选状态也会记忆（第一行默认勾上，第二行默认不勾）。\n"
                       "  - selftest 330 → 336 项。\n\n"
                       "v3.2.32 (2026-10-24)\n"
                       "  - 代码/十六进制文本框改用等宽字体，字节和序列能逐列对齐：\n"
                       "    Initcode 的输入/输出与反解三个框、转换工具的输入/输出、\n"
                       "    亮度表对话框，都从雅黑换成 Cascadia Mono（回退 Consolas\n"
                       "    → 雅黑，保证中文不回退到宋体）。\n"
                       "  - 界面主体（菜单、按钮、标题、状态栏）保持微软雅黑不变——\n"
                       "    实测纯等宽会让中文回退、整体宽度 +13%，会撑破按像素定宽\n"
                       "    的卡片布局。\n"
                       "  - 两个实现要点：\n"
                       "      · 样式表里的 QWidget{font-family} 会覆盖控件 setFont()，\n"
                       "        所以这些框靠样式表的 code=\"true\" 属性选择器生效；\n"
                       "      · 用动态属性而不是改 objectName（后者被大量代码用于定位\n"
                       "        控件，改名会连带破坏）。\n"
                       "  - selftest 324 → 330 项。\n\n"
                       "v3.2.31 (2026-10-23)\n"
                       "  - 排查「开关打开后关不掉」这类问题，修了三处：\n"
                       "    ① layout_min_size 启动缓存从来没生效过——app_config 用字符串\n"
                       "       存一切值，写入的 [894,705] 读回来是 \"[894, 705]\"，而代码用\n"
                       "       isinstance(x, list) 判断，永远不成立，于是每次启动都在重新\n"
                       "       测量所有页面的最小尺寸。现在改成 json.dumps/json.loads，\n"
                       "       实测第二次启动从 398ms 降到 9ms（省 389ms）。\n"
                       "    ② pages.values() / items() 返回的是占位 QWidget，导致布局检查\n"
                       "       脚本直接崩（page.sections AttributeError）——也就是说文件\n"
                       "       管理页从来没被真正检查过。现在遍历也会解析成真实页面。\n"
                       "    ③ 因此暴露：文件管理页的「N 项 · /路径」标签路径一长就被裁切\n"
                       "       （控件 46px 放不下），换成 ElidedLabel 自动省略。\n"
                       "  - 顺带确认：全项目 12 个勾选框里，只有 flash 的两个会存配置，\n"
                       "    都已用 get_bool；没有其它 bool(config.get(...)) 的写法。\n"
                       "  - 三条新规则见 docs/analysis/CONFIG_TYPE_TRAPS_ANALYSIS.md：\n"
                       "    布尔用 get_bool()、列表用 json 往返、config.get() 永远是字符串。\n"
                       "  - selftest 320 → 324 项。\n\n"
                       "v3.2.30 (2026-10-23)\n"
                       "  - fastboot flash 支持一次刷两个分区：卡片里改成两行独立的\n"
                       "    「分区 + 镜像 + 浏览」，两行都填就依次刷，第二行留空就只刷\n"
                       "    第一行。每行填的分区和镜像都会记住，下次打开还在。\n"
                       "  - 两行加「先 erase」开关（默认不勾）和「跳过未填的行」\n"
                       "    （默认勾选）。默认不勾 erase 是因为 flash 本身是覆盖写，\n"
                       "    而 boot/dtbo 这类分区 erase 后万一 flash 失败，设备会起不来。\n"
                       "  - 烧录命令改成「失败即停」：原来无论成功失败都继续执行队列里的\n"
                       "    下一条，多分区场景下前面刷失败后面照样往下刷，可能把设备\n"
                       "    刷成半残。现在第一条失败就中止，并说明还剩几条没执行。\n"
                       "  - 烧录前先检查镜像文件是否存在，不存在直接拦下，不用等\n"
                       "    fastboot 逐条报错。\n"
                       "  - 修「先 erase」勾选状态存不回去：app_config.get() 会把值转成\n"
                       "    字符串，bool('False') 是 True，所以下次打开永远是勾选的。\n"
                       "    改用 get_bool()。\n"
                       "  - 两行等宽对齐：分区框固定 128px、两行用同一句占位文字——\n"
                       "    原来占位文字长短不同会让 QComboBox 的 sizeHint 差 54px，\n"
                       "    中间分割点错开。\n"
                       "  - selftest 304 → 320 项。\n\n"
                       "v3.2.29 (2026-10-23)\n"
                       "  - 修上一版「延迟导入」没生效的问题：v3.2.28 把 update_check\n"
                       "    改成用到才导入，但 download_dialog 在启动时就被 import，\n"
                       "    而它内部又要 update_check，整条链（urllib.request + zipfile，\n"
                       "    合计约 67ms）又被拉起来了，等于白做。\n"
                       "    现在 download_dialog 也挪到真正创建下载进度框时才导入。\n"
                       "    验证：启动后 update_check 未加载、download_dialog 不在\n"
                       "    sys.modules；点「检查更新」时才加载。\n"
                       "  - 顺带把启动链路量了一遍：空闲时事件循环健康（3 秒内 185 次\n"
                       "    采样，中位 15ms，无超过 50ms 的卡顿）；常用工具页各分区\n"
                       "    首次切换 37~101ms 是 Qt 首次渲染的固有成本，预热后 1~11ms，\n"
                       "    不再改动。\n\n"
                       "v3.2.28 (2026-10-23)\n"
                       "  - 整体提速（实测主窗口构造 1063ms → 333ms，切页 173~335ms →\n"
                       "    2~3ms，exe 体积 37.3MB → 23.9MB）：\n"
                       "      · 页面改成「首次访问才创建」——以前启动时把 4 个页面全建完，\n"
                       "        其中常用工具页有 1033 个控件，白等 1 秒多；\n"
                       "      · 切页时不再同步跑 adb devices（每次卡 100~400ms），改后台\n"
                       "        线程查询；启动后那次设备探测也一并改成真异步；\n"
                       "      · update_check 延迟导入（省 60ms，启动时用不到）；\n"
                       "      · 打包剔除用不到的 Qt 二进制（软件 OpenGL、QML 引擎、\n"
                       "        Designer 等），解包量 93MB → 58MB，冷启动快约 0.6s。\n"
                       "  - 最小尺寸测量结果缓存在 DisplayTools.json（layout_min_size），\n"
                       "    避免每次启动为了量尺寸把所有页面都建出来。\n\n"
                       "v3.2.27 (2026-10-23)\n"
                       "  - 修 ylog 导出后 Log 面板整块变成蓝色超链接：点「存储路径」\n"
                       "    进文件夹之后，面板里每一行都变成蓝字带下划线，连原来抓到的\n"
                       "    结果也没了。根因是 QTextBrowser 的 openLinks 默认为 True——\n"
                       "    点 file:// 链接时它会自己 setSource(url)，把目录当 HTML 文档\n"
                       "    加载；加载失败后文档被清空，但 currentCharFormat 还留着链接\n"
                       "    格式（anchor + 下划线 + 蓝色），而 append_text 用的\n"
                       "    insertPlainText 会继承当前格式，于是之后每条日志都成了超链接。\n"
                       "      · Log 面板关闭 openLinks，点击只走 anchorClicked 交给系统打开\n"
                       "      · append_text 每次输出前重置字符格式，并先移到末尾——以前\n"
                       "        光标停在链接上时，新日志会被插进链接中间，把链接劈成两截\n"
                       "      · ylog 成功提示里的路径 / 文件名做 HTML 转义，含 & < 的路径\n"
                       "        不会再被当成标签吃掉\n"
                       "  - selftest 299 → 303 项。\n\n"
                       "v3.2.26 (2026-10-20)\n"
                       "  - Shell Tools · func 卡片：自定义命令的历史记录现在可以删了。\n"
                       "    以前历史只增不减——执行时前插、满 10 条丢最旧的，界面上却\n"
                       "    没有任何删除入口，输错一条就永远赖在列表里。\n"
                       "      · Run / Stop 右边新增 ✕ 按钮：删除输入框里当前这条历史\n"
                       "      · 历史下拉里右键：删除选中项 / 清空全部历史\n"
                       "      · 删除立即写盘，重启不会复活\n"
                       "  - selftest 294 → 299 项。\n\n"
                       "v3.2.25 (2026-10-19)\n"
                       "  - 修 UNISOC → QCOM 转换里 QCOM 包头第 2 字节的语义：\n"
                       "    真实面板配置里每一包都是 0x01（15 01 … / 29 01 … / 05 01 …），\n"
                       "    不分长包短包、不分位置。上一版按「只有最后一包置 1」推导，\n"
                       "    会让前面几条包的标志变成 0x00——如果驱动靠这个字节判断\n"
                       "    命令集边界，前面那些初始化命令就不会被执行。\n"
                       "  - 现在每包固定写 0x01，与面板原配置一致。\n"
                       "  - selftest 断言改为「第 2 字节每包都是 01」。\n\n"
                       "v3.2.24 (2026-10-19)\n"
                       "  - 转换工具页改名为「Initcode 格式转换」，并新增第 4 个方向\n"
                       "    UNISOC → QCOM：把 UNISOC 平台的 kernel 命令集转成 QCOM 的\n"
                       "    mdss-dsi-on-command 格式。\n"
                       "      · UNISOC 每包 4 字节头（dtype + 2 字节填充 + 负载长度）\n"
                       "      · QCOM 每包 7 字节头（dtype/last/vc/ack/post_wait/tx_len 大端）\n"
                       "      · 负载原样搬运，只有最后一包 last=1\n"
                       "      · 长度字节与实际负载不符、非法十六进制会报错并跳过该行\n"
                       "  - 输出风格跟随输入：输入带 0x 就输出 0x，输入是裸十六进制就输出\n"
                       "    裸十六进制（贴进 DTS 不用再手改），分隔符也统一成空格。\n"
                       "  - 项目分析文档统一收进 docs/analysis/，根目录只留 README 与\n"
                       "    func-list。\n"
                       "  - selftest 287 → 294 项。\n\n"
                       "v3.2.23 (2026-10-19)\n"
                       "  - 转换工具：LK → Kernel / Kernel → LK / LK → BAT 三个页面合并成\n"
                       "    一页「LK 转换」。三者界面结构本来完全一样（左输入右输出 +\n"
                       "    Convert/Clear/Copy），各占一行把侧边栏撑得很长；现在顶部一排\n"
                       "    「转换方向」单选切换，三个转换函数原样保留。侧边栏从 6 页\n"
                       "    降到 4 页，快捷键收敛为 Ctrl+1~4。\n"
                       "  - Initcode Builder 新增 REGS.WRITE 输入格式（见下）：\n"
                       "    REGS.WRITE(0,0x39,0x03,0x01) 直接转 initcode，支持跨行语句、\n"
                       "    折行把 0x2A 劈成「0x2」+「A」也能拼回。\n"
                       "  - 块类型统一口径：负载 1 字节 → 0x05、2 字节 → 0x15、3 字节及\n"
                       "    以上 → 0x39（含 DCS 命令字节）。六种输入格式与 QCOM 输出一致。\n"
                       "  - QCOM 数组按真实面板配置修正：\n"
                       "      · 第 4 字节是 post_wait_ms（例如 sleep out 35ms、display on\n"
                       "        20ms），以前被写死成 0，初始化时序会丢等待；\n"
                       "      · last 标志原样保留（QCOM 语义里每包通常都是 1）；\n"
                       "      · dtype 保留原始值——真实配置里 05 可以配 2 字节负载、29 可以\n"
                       "        配 5 字节负载，按长度重推会改掉面板原值。\n"
                       "    用真实 mdss-dsi-on-command 验证：10 包往返逐字节一致。\n"
                       "  - 「校验 QCOM」现在通过后会列出每包 dtype / 命令 / 参数个数 /\n"
                       "    等待时间，切到「QCOM 数组」即可原样还原。\n"
                       "  - check_initcode 111 → 140 项；selftest 279 → 287 项。\n\n"
                       "v3.2.22 (2026-10-19)\n"
                       "  - Initcode Builder 新增第 6 种输入格式 REGS.WRITE：一字板调试\n"
                       "    脚本里 REGS.WRITE(0,0x39,0x03,0x01) 这种写法可以直接粘进来。\n"
                       "    第一个参数（寄存器/通道号）丢弃，第二个是块类型、当包头原样\n"
                       "    保留，其余是负载（首字节为 DCS 命令）。\n"
                       "  - 支持跨行语句：从 REGS.WRITE( 到配对的 ) 才算一条，长命令折行\n"
                       "    不影响；DSC PPS 那种一百多字节的行，即使折行把 0x2A 劈成\n"
                       "    「0x2」+换行+「A」也能正确拼回（切参数前先去掉全部空白）。\n"
                       "  - 过滤规则与其它格式一致：只解析 REGS.WRITE 开头的语句，注释 /\n"
                       "    空行 / 别的日志一律丢弃；参数不足、缺 ')'、非十六进制会报错。\n"
                       "  - check_initcode 111 → 128 项：真实 8 条（含 95 字节 DSC PPS）、\n"
                       "    折行拼接、通道号忽略、异常输入、界面全链路。\n\n"
                       "v3.2.21 (2026-10-19)\n"
                       "  - 修「自动更新后启动弹 Failed to load Python DLL … 找不到指定的\n"
                       "    模块」：单文件版以前解包到 %TEMP%（系统盘），部分机器上的安全\n"
                       "    策略会拦「从系统盘临时目录加载 DLL」——解包目录里 python311.dll\n"
                       "    明明完整（5.7MB）也照样加载失败。现在改成解包到 exe 所在目录\n"
                       "    （spec 的 runtime_tmpdir='.'），不碰系统 Temp；更新器启动新版本\n"
                       "    时会显式设置工作目录。\n"
                       "  - 顺带确认：这个报错与下载完整性无关——出问题的 exe 与构建产物\n"
                       "    SHA256 完全一致、大小也对。以前三道校验防的是「半截 exe」，\n"
                       "    这次是环境拦截，症状一样但根因不同。\n\n"
                       "v3.2.20 (2026-10-17)\n"
                       "  - 显示调试新增「亮度表…」：生成 / 校验 screenBrightnessMap。\n"
                       "    value 与 nits 强制非递减（只要有一处递减，loadBrightnessMap\n"
                       "    会丢整张表 → getBrightnessFromBacklight NPE → system_server\n"
                       "    崩溃重启、进不了 launcher）；HBM 要求连续且在末尾，并算出\n"
                       "    transitionPoint（写外层 highBrightnessMode，不要内嵌）。\n"
                       "  - Initcode Builder 新增第 5 种输出风格「QCOM 数组」：按\n"
                       "    dtype/last/vc/ack/post_wait/tx_len(大端) 拼包，只有最后一包\n"
                       "    last=1；另加「校验 QCOM」按钮，按「包长 = 7 + tx_len」逐包核对，\n"
                       "    直接报出第几包差几个字节（错位的后果就是 rc=-22、一条不下发）。\n"
                       "  - 屏幕 DPI 增加反算模式：给目标 PPI 反推需要的对角线 / 物理尺寸。\n"
                       "  - 修 porch 六个输入框长期被 inspect_ui 误报「压缩」（定宽 48 → 52）。\n"
                       "  - scrcpy / APK 路径改成自动探测（配置 → 已知位置 → 常见目录 → 留空），\n"
                       "    不再写死本机 D:\\ 路径。\n"
                       "  - 工程：补 requirements.txt / requirements-dev.txt、GitHub Actions\n"
                       "    离线自查、run_checks 的 .venv 兜底、main.ico 换成真 ICO、\n"
                       "    .gitignore 补 ~$* 与 .claude/。selftest 257 → 279 项，\n"
                       "    check_initcode 100 → 111 项。\n\n"
                       "v3.2.19 (2026-10-17)\n"
                       "  - Initcode Builder 五种输入格式全部改成「按行首前缀过滤」：只有以\n"
                       "    各格式前缀开头的行才解析，其余内容（# 注释、// 注释、空行、\n"
                       "    日志时间戳之类的前缀、裸字节序列）一律直接丢弃，不再往 initcode\n"
                       "    里掺别的数据。以前是整段文本到处捞十六进制，粘一段混合日志时\n"
                       "    别的模块的字节也会被吃进来。\n"
                       "  - mipi.write 只认 mipi.write 开头；WriteAddr / Write(Command) /\n"
                       "    Rxx / GEN_WR 各自只认自己的前缀。Rxx 以前是先把全文的 R 删掉\n"
                       "    再切字节，混合文本会串味，现在按 ^R<十六进制> 卡行首。\n"
                       "  - 前缀对上但内容残缺仍然报错（只有块类型 / 只有前缀 / 0x05 却给\n"
                       "    3 字节）；一行都不匹配时输出为空，并在格式提示里说明原因。\n"
                       "  - 反向解析保持宽松（它本来就要从 C 数组、adb 命令、裸十六进制里\n"
                       "    捞字节），不受这次过滤影响。\n"
                       "  - check_initcode 91 → 100 项：五种格式的过滤用例、裸文字静默丢弃、\n"
                       "    # 注释与日志前缀不参与解析。\n\n"
                       "v3.2.18 (2026-10-17)\n"
                       "  - Initcode Builder 新增第 5 种输入格式 mipi.write：把驱动日志 /\n"
                       "    屏体 spec 里一行一条的 mipi.write 命令直接粘进来，Build 就得到\n"
                       "    initcode 字节行（一行对一条，长度字节 = 1 个命令 + N 个参数）。\n"
                       "  - 块类型原样保留：行首那个字节（0x39 DCS 长包写 / 0x29 通用长包写\n"
                       "    / 0x05 / 0x15 …）直接当包头，不再按负载长度重推。原来 0x29 和\n"
                       "    0x39 负载长度相同时会被悄悄重推成 0x39——那是真正下发到屏体的\n"
                       "    DSI 数据类型，改了就是改了屏体收到的指令。\n"
                       "  - 容错：注释 / 空行 / 逗号 / 大小写 / 省略前缀都认；某一行有问题\n"
                       "    只在格式提示里报出来，其余行照常生成，不静默丢数据。\n"
                       "  - check_initcode 65 → 91 项：真实 10 条 T820 点亮序列、往返解析\n"
                       "    后块类型一致、容错与异常输入、界面 Build 全链路。\n\n"
                       "v3.2.17 (2026-09-17)\n"
                       "  - 修「自动更新完重启报 DLL 错误」：根因是下载被代理中途掐断，\n"
                       "    半截 exe 被换了上去（实测复现：39MB 的包只收到 20MB，换完\n"
                       "    新版本启动只剩一个 Error 弹窗）。现在三道关：\n"
                       "      1) 下载时对比 Content-Length 和实收字节，对不上直接报\n"
                       "         「下载不完整」并删掉半截文件；\n"
                       "      2) 换文件前校验大小 + MZ 头（防止下到错误页），不合格\n"
                       "         的文件丢掉、当前版本不动；\n"
                       "      3) 换文件脚本自己再核一次期望大小，对不上就照旧启动旧版。\n"
                       "  - 修「点检查更新弹窗一闪而过」：结果不再用几秒就消失的浮层，\n"
                       "    一律弹「留得住」的对话框——已是最新 / 检查失败 / 发现新版本\n"
                       "    都写明结论和版本号，失败时附发布页；下载也换成常驻进度框\n"
                       "    （百分比 + 已下载/总大小），下完弹「更新就绪」框：8 秒倒计时\n"
                       "    自动重启，也可以点「立即重启」或先不重启。\n"
                       "  - 上次下载了但没重启的包会在启动时提示一次（可立即重启 / 删除），\n"
                       "    不会白下载；顺手清掉校验不过的残留文件。\n"
                       "  - selftest 211 → 228 项：截断下载必须被拒（真的起一个只发 1/4\n"
                       "    响应体的 HTTP 服务）、换文件大小闸门（不替换旧 exe）、\n"
                       "    校验函数四种坏输入、结果对话框（不是浮层）。\n\n"
                       "v3.2.16 (2026-09-17)\n"
                       "  - Shell Tools 的 adb shell 命令框从 Debug 卡搬到 func 卡，\n"
                       "    宽度吃满整行剩余宽度：1360 窗口下 674px（约 89 个西文字符），\n"
                       "    1920 窗口下 1234px（约 164 个）——以前挤在半宽卡里只有 250px，\n"
                       "    长命令根本看不全，得左右拖着看。Run / Stop 仍在右边紧挨着。\n"
                       "  - func 卡改叫「func / 自定义命令」，Debug 卡只剩 density / printk\n"
                       "    （命令框搬走后自然矮了一行）。两卡高度基本不变，整页仍无纵向\n"
                       "    滚动条（1360x840 下左列底部 653 / 可用 721）。\n"
                       "  - 命令框的下限宽度从写死的 250px 降到 160px，窄窗口下不再顶宽模块。\n"
                       "  - selftest 204 → 211 项：断言命令框挂在 func、Debug 里已无命令框、\n"
                       "    宽度 ≥600px、Run/Stop 顺序、回车能执行。\n\n"
                       "v3.2.15 (2026-09-17)\n"
                       "  - 检查更新改成「下载并重启」：安装包名字固定 DisplayTools.exe\n"
                       "    （不再叫 DisplayTools_vX.Y.Z.exe）；下载完成后自动退出旧进程、\n"
                       "    换掉旧 exe、启动新版本，不用再手动改名覆盖。\n"
                       "  - 换文件的顺序：新版本先落成 DisplayTools.exe.new（运行中的 exe\n"
                       "    锁着，覆盖不了）→ 旧 exe 改名成 DisplayTools.exe.old → 新文件\n"
                       "    就位成 DisplayTools.exe → 启动。新版启动 3 秒后自己删掉 .old；\n"
                       "    万一新版起不来，把 .old 改回 DisplayTools.exe 就能回退。\n"
                       "  - 换文件和重启交给一个后台 PowerShell 脚本（-EncodedCommand，\n"
                       "    UTF-16LE base64），不写 .bat、不留文件，也避开中文路径的编码坑。\n"
                       "    踩过一个坑：spawn 时用 DETACHED_PROCESS 起的 powershell 会立刻\n"
                       "    带 rc=0 退出、一行不执行（换文件静默失败），改用 CREATE_NO_WINDOW。\n"
                       "  - 退出前先存窗口几何 / 上次页面 / 输入框记忆；下载失败会清掉半截\n"
                       "    的 .part 文件。\n"
                       "  - selftest 189 → 204 项：用两个假 exe 真跑一遍换文件流程（新文件\n"
                       "    就位 / 旧版留 .old / 暂存被消费 / .old 能清理）、下载名与文案。\n\n"
                       "v3.2.14 (2026-09-17)\n"
                       "  - 本机文件从三个合成一个：原来 exe 同目录有 config.ini（设置）、\n"
                       "    favorites.json（命令收藏）、path_bookmarks.json（路径书签），\n"
                       "    现在只有 DisplayTools.json 一个，里面分 config / commands /\n"
                       "    path_bookmarks 三段。首次运行会自动把老文件并进来，并把老文件\n"
                       "    改名成 *.migrated（不删数据，确认没用可以自己删）。\n"
                       "  - 命令收藏的增删改一律**立即写回文件**，并补上两个坑：\n"
                       "      · 以前「把命令全删光」后重启会变回内置默认清单（空数组被\n"
                       "        当成没数据）——现在段不存在才用默认，空数组就是空；\n"
                       "      · 写盘失败（exe 放在只读目录等）以前是静默吞掉，现在会弹\n"
                       "        提示，不会让你以为存上了。\n"
                       "  - 「设置」里新增「本机数据文件」：显示完整路径 + 三个段各有多少\n"
                       "    项，带「打开所在文件夹 / 复制路径」。程序是绿色版，数据文件\n"
                       "    跟着 exe 走——从源码跑和从 exe 跑用的是两个目录的文件，\n"
                       "    这里能看到当前到底在用哪个。\n"
                       "  - 「关于」里的目录信息同样改成显示数据文件全名。\n"
                       "  - selftest 189 项：新增老文件迁移（三合一、幂等、只剩一个活文件）、\n"
                       "    段语义（缺段用默认 / 空数组就是空）、界面删除后文件里也没有。\n\n"
                       "v3.2.13 (2026-09-16)\n"
                       "  - 显示调试收拢显示模式参数：dumpsys display / wm size / wm density\n"
                       "    从 Shell Tools 的 adb 卡搬进「分辨率 / 密度 / 刷新率」卡片，\n"
                       "    三行各留「读取 / 应用」，复位收成底下一颗（wm size reset +\n"
                       "    wm density reset）。三行各挂三颗按钮时行宽 340px，比下拉框\n"
                       "    内容宽度（112px）还紧，窗口一窄下拉框就被压成「2400×10…」；\n"
                       "    两按钮后整张卡 324px，任何窗口尺寸下都能完整显示。\n"
                       "  - Shell Tools 去掉 adb 框（命令都已在侧边栏快捷操作 / 命令面板里），\n"
                       "    控制区按卡片高度重新配对：GPIO + Download Mode（87/87）、\n"
                       "    Debug + ylog（155/160）、fastboot flash 整宽，右边只留 Log。\n"
                       "  - 侧边栏「重新挂载」改叫 remount（和命令名一致，一看就知道敲什么）。\n"
                       "  - 命令面板（Ctrl+K）与「命令收藏」统一成一份数据：\n"
                       "    面板里搜得到收藏页加的命令，面板里现敲的命令也能「存为收藏」\n"
                       "    直接落盘；多了「管理收藏」跳转，重复命令不会收两遍。\n"
                       "  - 打包产物统一叫 DisplayTools.exe（不带版本号）：版本号只在\n"
                       "    theme.APP_VERSION 和 git tag 里；旧的带版本号 spec 全部删掉，\n"
                       "    只留 DisplayTools.spec（单文件）与 DisplayTools_onedir.spec（目录版）。\n"
                       "  - 检查更新能直接下载新版本：优先 Release 附件，没有 Release 就\n"
                       "    从仓库 bsp_tools/dist 里拿提交好的 exe（仓库是公开的，无需 token）。\n"
                       "    下载到 exe 同目录，文件名带版本号（免得顶掉正在运行的自己，\n"
                       "    也留着旧版方便回退），下完可一键打开所在文件夹。\n"
                       "  - 常用工具页修掉「切到任何模块都多一条纵向滚动条」：QStackedWidget\n"
                       "    的尺寸提示按所有模块里最高的那个算（763px），内容区被撑高。\n"
                       "    改成按当前模块的需求定尺（放得下就不出滚动条），9 个模块在\n"
                       "    1360x840 下全部无滚动条。\n"
                       "  - selftest 从 140 项加到 170 项：命令面板/收藏共用一份数据、\n"
                       "    更新检查的附件挑选与真实下载（本地 HTTP 服务跑通全流程）。\n\n"
                       "v3.2.12 (2026-09-16)\n"
                       "  - remount 与 cmdline 也移到侧边栏「快捷操作」（现在 8 项）：\n"
                       "    这两个是「随手敲一下」的命令，侧边栏点一下就走，不必先进\n"
                       "    Shell Tools 页。Shell Tools 的 adb 卡只剩 wm size / dumpsys /\n"
                       "    device info 三个查询。\n"
                       "  - adb 卡从 5 个按钮变 3 个后底下空出 68px，顺势把控制区网格按\n"
                       "    卡片高度重新配对：adb + GPIO（都是 adb shell 查询，87/87）、\n"
                       "    Debug + ylog（155/164）、Download Mode + fastboot flash\n"
                       "    （都是刷机相关，87/121）。空白从 68px 降到 43px。\n"
                       "  - adb 卡三个按钮与 Download Mode 的两个按钮改成撑满整行宽度，\n"
                       "    不再右边空一截。\n"
                       "  - selftest 增加侧边栏断言（快捷操作放得下、按钮没被挤掉）。\n\n"
                       "v3.2.11 (2026-09-16)\n"
                       "  - 修背光节点路径：原来读 /sys/class/leds/lcd-backlight，\n"
                       "    实测 T820 上 /sys/class/leds/ 下只有 mmc0:: / mmc1::，\n"
                       "    该节点根本不存在。正确的是 /sys/class/backlight/panel0-backlight/\n"
                       "    （通用/高通）或 /sys/class/backlight/sprd_backlight/（展锐），\n"
                       "    现在按顺序试，读不到会继续试下一个。\n"
                       "  - 背光卡片新增「写节点」：直接写 sysfs 的 brightness（真实 PWM 值，\n"
                       "    需要 root），和走框架的「设置」区分开；「读取」改成同时读\n"
                       "    settings 值与节点值（两者经常不一致，都看才知道谁在生效）；\n"
                       "    勾选框从 max_brightness 扩成 max / actual。\n"
                       "  - ylog 的 Project / Sub-Name 改各占一行：原来挤一行且各限死宽度，\n"
                       "    双双被压到 70px（Sub-Name 只看得到四五个字）；现在各约 260-290px。\n"
                       "  - 现场包的背光项跟着换节点，并一次把 dirs / brightness /\n"
                       "    max_brightness / actual_brightness / settings 都抓进 brightness.txt\n"
                       "  - 顺带修 verify_commands.py：它引用的 INPUT_QUERIES / PANEL_QUERIES\n"
                       "    在早先精简模块时已删除，脚本一直在 AttributeError（只在真机模式\n"
                       "    下跑，所以没暴露）\n\n"
                       "v3.2.10 (2026-09-15)\n"
                       "  - 帮助 / 更新日志 / 关于 / 崩溃日志改用固定尺寸的说明框：\n"
                       "    以前用 QMessageBox.setText()，正文是 QLabel，文字一长对话框\n"
                       "    就跟着长，超出屏幕的部分完全看不到、也没法滚——更新日志\n"
                       "    就是这么「看不全」的。现在窗口尺寸固定（820x620，小屏自动收），\n"
                       "    正文放进只读文本区，滚轮 / 方向键 / PageUp·PageDown / 拖滚动条都能翻。\n"
                       "  - 「关于」里的检查更新 / 打开仓库 / 崩溃日志 三个按钮保留\n"
                       "  - 新增 check_info_dialog.py：断言对话框真的固定尺寸、长文本可滚、\n"
                       "    尺寸不超过屏幕\n\n"
                       "v3.2.9 (2026-09-14)\n"
                       "  - 真正修好 Log 面板宽度：上一版改了算法，但启动就停在\n"
                       "    Shell Tools 时（程序记住了上次页面），分栏是在窗口构造期算的——\n"
                       "    那会儿布局还没算完、splitter 只有 100px 宽，_apply_split_sizes()\n"
                       "    会因太窄直接返回，而页面之后不会再触发，日志框就一直是兜底值：\n"
                       "    360px → 文本框 314px。现在页面 showEvent 里补算一次（sizes 变\n"
                       "    [左, 286]，文本框 240）。\n"
                       "  - ui_shell_tools 里的兜底分栏从 [780, 360] 改成 [800, 286]：\n"
                       "    兜底值必须和约定一致，否则一旦补算没跑成就直接暴露给用户。\n"
                       "  - check_panel_width.py 增加「启动即停在 Shell Tools」回归场景\n\n"
                       "v3.2.8 (2026-09-14)\n"
                       "  - Shell Tools 的 Log 面板改回固定宽度：分隔条分配 286px，\n"
                       "    文本框实测 240px，和常用工具页的「执行结果」面板（270 → 240）\n"
                       "    对齐。原先按窗口宽度的 25% 算，最大化到 1920 时会涨到 400px\n"
                       "    （文本框 354），加上程序会记住窗口尺寸，下次启动就更宽了。\n"
                       "  - 新增 check_panel_width.py：在 6 种窗口尺寸下断言两个面板的\n"
                       "    文本框都是 240px，防止这个约定再被改回去\n\n"
                       "v3.2.7 (2026-09-14)\n"
                       "  - Debug 卡去掉 push / pull（「文件管理」是超集：浏览 + 上传 +\n"
                       "    下载 + 删除 + 路径书签）与 I2C/SPI（板级一次性确认，\n"
                       "    需要时用上面的自定义命令跑），从 4 行收到 3 行\n"
                       "  - Debug 卡重新排版：density / dpi / Set 三等分撑满整行，\n"
                       "    不再挤在左边留一截空白\n"
                       "  - GPIO 卡重新排版：输入框撑满剩余宽度（64px 定宽 → 自适应）\n"
                       "  - 顺带效果：adb 卡的行高落差从 67px 降到 33px\n\n"
                       "v3.2.6 (2026-09-14)\n"
                       "  - 按「侧边栏已有 = 页面上就是重复入口」的原则清掉 3 处：\n"
                       "  · Shell Tools · func 的 pull（截图+拉取）——侧边栏「截图并保存」\n"
                       "    调的是同一个 on_sc_pull()；只截图不拉取的 screencap 保留\n"
                       "  · 常用工具 · 系统调试 →「重启设备」——侧边栏已有\n"
                       "  · 常用工具 · 系统调试 →「挂载 debugfs」——侧边栏已有\n"
                       "  - func 卡剩 4 个按钮改排一行（高 123 → 87）\n\n"
                       "v3.2.5 (2026-09-14)\n"
                       "  - Shell Tools 继续精简：\n"
                       "  · adb 卡片去掉 adb devices / adb root / debugfs / adb reboot 四个按钮，\n"
                       "    剩 remount / wm size / cmdline / dumpsys / device info 排两行\n"
                       "    （前三个在侧边栏「快捷操作」和 Ctrl+K 命令面板里都有，\n"
                       "      reboot 属于危险操作，不该挨着常用按钮放）\n"
                       "  · func 卡片去掉背光滑块（常用工具页的「显示调试」里有更完整的）\n"
                       "  - 按钮行改为垂直居中：这一行高度由旁边的 Debug 决定，按钮少了两行后\n"
                       "    底部会空出来，居中比顶对齐更像刻意留白\n\n"
                       "v3.2.4 (2026-09-14)\n"
                       "  - 修「从剪贴板解析」认不出设备树（DTS）片段的问题：\n"
                       "  · 键名分隔符补上连字符（hfront-porch / hback-porch /\n"
                       "    hsync-len，以及 qcom 的 h-pulse-width 这类词序）\n"
                       "  · 值支持尖括号 <1080>、方括号 [62]、引号 \"12\"\n"
                       "  · 同步宽度补上 len / pulse 两种叫法，lane 数补上 lane_num\n"
                       "  · 刷新率只在注释里时（vfront-porch = <56>;//60hz）也能认\n"
                       "  - 解析反馈改成中文逐项列出，只认出一部分时明确提示缺哪些\n\n"
                       "v3.2.3 (2026-09-14)\n"
                       "  - 数字输入框去掉上下调节小箭头（时序计算十来个框、触摸坐标等都受影响）：\n"
                       "    箭头一排排立着既占宽度又碎；数字照样能手输、滚轮调、上下键调\n"
                       "  - 时序计算的输入框随之收窄一档（70/74/96 → 54/58/78），数字居中更整齐\n\n"
                       "v3.2.2 (2026-09-14)\n"
                       "  - 时序/带宽计算按 t820-lcm-porch.xlsx 的算表重写并重排 UI\n"
                       "  · 新增 DPI 时钟分频：给时钟源（T820 = 384MHz）自动算整数分频比\n"
                       "    ——「需求 pclk ÷ 时钟源」取整，余数超过半个像素时钟就商 +1\n"
                       "  · 新增「实际 pclk」与「实际帧率」：分频凑不出整数时屏体实际跑\n"
                       "    多少帧一目了然（例：1200x1920@60 实际 73.8fps）\n"
                       "  · 每 lane 速率改为「每 lane 需求」，补上 DSI 的 0.9 带宽效率\n"
                       "    （对应表的 H11：实际pclk×bpp÷0.9÷lane），判定式与表一致\n"
                       "  · 界面重排为三段：屏体参数（水平/垂直分两行）→ DPI 时钟分频\n"
                       "    → 结果 8 项 4 列网格；操作按钮移到 DPI 行右侧\n"
                       "  · 新增「复位」按钮；手动分频与自动分频可切换（自动时锁住输入框）\n"
                       "  · 实测与表格逐格对齐：156156000 / 2 / 73 / 1280000000\n\n"
                       "v3.2.1 (2026-09-14)\n"
                       "  - 按 func-list 精简：下线 2 个模块、精简 3 处卡片\n"
                       "  · 异常守护（ESD 不做，其余规则与日志分析/现场包重叠）\n"
                       "  · 电池调试（本阶段用不到）\n"
                       "  · 显示调试里的 DCS 读/写节点与 ESD 重置按钮\n"
                       "  · 显示调试里的 Panel 参数查询卡片（命令面板可替代）\n"
                       "  · 触摸调试里的输入设备枚举/属性查询按钮\n"
                       "  - DCS 卡片改为纯「DCS 包构造」：只算字节序列 + 一键复制，\n"
                       "    不再直接写节点\n"
                       "  - 常用工具：11 → 9 个模块\n\n"
                       "v3.2.0 (2026-09-14)\n"
                       "  【交付健壮性】\n"
                       "  - 新增「设置」：可指定 platform-tools 目录，不再只能靠 PATH\n"
                       "    （发给没装 adb 的同事时这是能不能用的分界线）\n"
                       "  - 启动自检 adb/fastboot，找不到时状态栏给出可点击提示\n"
                       "  - 单实例：重复启动会激活已有窗口，不再两个实例抢设备锁\n"
                       "  - 记住窗口位置/大小与上次打开的页面\n"
                       "  - 崩溃写 crash.log（含 Qt/Python 版本），下次启动提示一次\n"
                       "  - 「关于」里可检查更新（读 GitHub tag）\n"
                       "  【新增功能】\n"
                       "  - 现场包：一键抓属性/dmesg/logcat/dumpsys/显示节点/中断，\n"
                       "    打包成带型号与序列号的 zip，可对每台在线设备各抓一份\n"
                       "  - 异常守护：实时盯 ESD / DSI 超时 / underrun / panic 等关键字，\n"
                       "    命中记录自动合并重复项并可导出\n"
                       "  - 时序 / 带宽计算：算 pclk、DSI 总速率、每 lane 速率，\n"
                       "    支持从剪贴板或 dumpsys 解析参数，超 D-PHY 上限会标红\n"
                       "  - DCS 包构造：给命令和参数自动生成短包/长包字节序列\n"
                       "  - Initcode 反向解析：从字节序列还原 DCS 命令，\n"
                       "    可转回 WriteAddr / Write / Rxx / GEN_WR 四种格式\n"
                       "  - 多设备：状态栏可切换设备，所有命令自动带 -s\n"
                       "  - 日志「高亮关键字」：不隐藏上下文，只标记命中\n"
                       "  【修复】\n"
                       "  - 结果面板新增「停止」与「导出会话」；修正 shell=True 下\n"
                       "    只杀 cmd.exe 导致子进程继续占管道、停止无反应的 bug\n"
                       "  - 深色主题：设置里可切浅色/深色/跟随系统（重启生效）\n\n"
                       "v3.1.2 (2026-09-14)\n"
                       "  - Shell Tools 重排：原布局左列留了 320px 空白，现改为\n"
                       "    两列等高网格，控制区最小需求 989px → 721px\n"
                       "  - 日志面板默认宽度对齐常用工具的「执行结果」面板（240px）\n"
                       "  - 修复电池电压误读：dumpsys 里 “Max charging voltage” 排在\n"
                       "    “voltage” 之前，被当成实时电压显示成 12000 mV；现在按行首\n"
                       "    匹配，设备不上报时改用充电上限并标注「（上限）」\n"
                       "  - 修复电流为 0 时不回退到充电上限的问题\n"
                       "  - fastboot 分区下拉框加占位提示，不再显示为空白\n"
                       "  - 全页面复查：5 种窗口尺寸下均无重叠 / 压缩 / 越界\n\n"
                       "v3.1.1 (2026-09-14)\n"
                       "  - 修复点击常用工具里的按钮会跳到 Shell Tools 页的问题\n"
                       "    （原因：显示调试/收藏夹调用了 nav.select('shell')，\n"
                       "      现在命令输出统一显示在常用工具页底部面板，不再跳转）\n"
                       "  - 新增 3 个调试模块：触摸调试、电池调试、系统调试\n"
                       "  - 常用工具改为「左侧模块导航 + 底部输出面板」，共 9 个模块\n"
                       "  - 修复 Shell Tools 界面控件挤在一起的问题\n"
                       "    （原因：原布局最小高度需求 989px，普通窗口只有约 774px）\n"
                       "  - 重排 Shell Tools：adb 按钮 3 列网格、Debug 合并为 3 行、\n"
                       "    fastboot/func 双列；按钮内边距收紧\n"
                       "  - 各页面加滚动兜底：窗口缩小时滚动查看，不再压扁控件\n"
                       "  - 设备信息的型号/内核/Panel 等长文本改为中途省略并带完整 tooltip\n"
                       "  - 修复「掉帧累计」单位错误显示为 fps（应为帧数）\n\n"
                       "v3.1.0 (2026-09-12)\n"
                       "  - 全新界面：左侧边栏导航 + 卡片式布局 + 矢量图标\n"
                       "  - 新增「常用工具」页：日志分析、设备信息、收藏夹、文件管理、显示调试、性能监控\n"
                       "  - 新增命令面板（Ctrl+K）：一键执行常用 adb 命令\n"
                       "  - 统一设计系统 theme.py，配色/间距/圆角全局一致\n"
                       "  - 状态栏新增设备连接状态指示\n"
                       "  - 操作结果以浮层提示反馈\n\n"
                       "v3.0.2 (2026-07-07)\n"
                       "  - 修复 adb push/pull 设备路径历史丢失问题\n"
                       "  - save_config 增量更新，不再覆盖历史键\n"
                       "  - 修复按钮点击红框（focus outline）\n"
                       "  - 导出 ylog 按钮高度与输入框齐平\n"
                       "  - 作者名 AIBIN 改为 a1bin\n\n"
                       "v3.0.1 (2026-07-02)\n"
                       "  - 新增更新日志面板\n"
                       "  - adb push/pull 设备路径共享历史（10条）\n"
                       "  - 修复 dmesg -w 闪退问题，Stop 可终止所有命令\n"
                       "  - 优化布局：ylog/APK 高度缩减，Log 区域增大\n"
                       "  - 删除菜单栏，关于/Help/更新日志移至顶部\n"
                       "  - 新增 fastboot flash 路径记忆、GPIO 状态查询\n\n"
                       "v3.0.0 (2026-06-27)\n"
                       "  - 全面重构 UI：单窗口 Tab 切换，全局样式\n"
                       "  - Shell Tools 新增：adb/fastboot/Debug/func/Download Mode\n"
                       "  - 自定义 shell 输入：支持流式输出、管道命令、历史记录\n"
                       "  - fastboot flash：分区烧录（erase + flash）\n"
                       "  - Debug：density、printk、I2C/SPI 检测\n\n"
                       "v2.2.0 (2026-06-23)\n"
                       "  - 首版 Shell Tools 集成\n"
                       "  - adb/fastboot 基本操作\n"
                       "  - ylog 导出、APK 安装、投屏")

    def show_help(self):
        lines = [
            '【常用工具】10 个模块，命令输出显示在右侧面板（不会跳页）',
            '  日志分析   - 抓取 logcat/dmesg/ylog，过滤/高亮、错误聚类摘要、自定义预设、导出',
            '  设备信息   - 设备型号 / 系统 / 屏幕 / 温度 / 电量，可导出报告',
            '  显示调试   - 背光、分辨率、刷新率、时序/带宽计算（含 DPI 分频）、屏幕 DPI、屏体档案、录屏/导出',
            '  现场包     - 一键抓全现场证据并打包 zip（可对每台设备各抓一份）',
            '  触摸调试   - 点击/滑动/按键注入、触摸可视化、getevent 抓取、事件录制/回放',
            '  系统调试   - 属性读写、CPU 调频、内存/进程/挂载、SELinux、重启到 bootloader',
            '  无线调试   - ADB over Wi-Fi：tcpip / connect / disconnect、自动读 IP、一键重连',
            '  性能监控   - CPU/内存/温度/帧率采样、趋势曲线、CSV 导出、阈值告警',
            '  文件管理   - 浏览设备目录、批量上传/下载、拖拽上传、路径书签',
            '  命令收藏   - 常用命令增删改查，双击直接执行',
            '',
            '【Shell Tools】',
            '  adb        - wm size / dumpsys / device info（其余命令见左侧「快捷操作」）',
            '  Download Mode - UNISOC autodloader、QCOM EDL',
            '  Debug      - 自定义命令、density/dpi、printk 读写',
            '  fastboot   - 分区烧录（erase + flash）、bootloader / reboot',
            '  func       - 只保留自定义命令（截图/录屏已移走）',
            '  GPIO       - 查询 GPIO 状态（留空查全部）',
            '  ylog / APK - 导出日志、安装 APK、投屏',
            '',
            '  注：侧边栏「快捷操作」是这些命令的常驻入口——',
            '      adb devices / root / remount / debugfs / reboot / cmdline、截图并保存',
            '      都在那儿，页面上不再重复放按钮；背光在常用工具页的「显示调试」里。',
            '      func 现在只保留自定义命令；截图/录屏都已挪到更合适的入口，',
            '      页面不再重复。',
            '      Debug 的 push/pull 也下线了——「文件管理」是超集（浏览 + 上传 +',
            '      下载 + 删除 + 路径书签），文件传输统一走那边。',
            '',
            '【转换工具】',
            '  Initcode Builder - 寄存器读写描述 ↔ initcode 字节序列（双向）',
            '  LK / Kernel 互转 - 两种十六进制序列互转',
            '  LK → BAT         - 生成 DCS 写入批处理',
            '',
            '【多设备】状态栏下拉框选设备，之后所有命令都会带 -s',
            '',
            '【快捷键】',
            '  Ctrl+K  命令面板      Ctrl+1~6  切换页面      F1  本页帮助',
            '  左侧边栏「快捷操作」会在 Shell Tools 页执行并显示',
            '',
            '【设置】顶部「设置」按钮',
            '  工具链路径 - 没装 platform-tools 的机器在这里指定目录或 adb.exe',
            '  主题       - 跟随系统 / 浅色 / 深色（重启后生效）',
            '  崩溃日志   - 异常退出会写到 exe 同目录的 crash.log',
            '',
            '【版本记录】顶部「关于」→「更新日志」',
        ]
        self._info_box("使用说明", chr(10).join(lines))

    def show_about(self):
        crash = getattr(self, "crash_notice", None)
        extra = ""
        if crash:
            extra = "\n\n⚠ 上次运行异常退出，最近一次堆栈末行：\n{}".format(
                crash.strip().splitlines()[-1][:160])
        text = (
            "{}\n"
            "版本：{}\n"
            "作者：{}\n\n"
            "adb：{}\n"
            "fastboot：{}\n"
            "数据目录：{}\n"
            "数据文件：{}（设置 / 命令收藏 / 路径书签都在这一个文件里，{}\n"
            "          命令收藏与 Ctrl+K 命令面板共用它）\n\n"
            "常用工具：日志分析 | 设备信息 | 显示调试 | 现场包 | 触摸调试 |\n"
            "          系统调试 | 无线调试 | 性能监控 | 文件管理 | 命令收藏\n"
            "Shell 工具：fastboot 控制 | 自定义命令 | density | printk |\n"
            "            烧录 | ylog | APK | 投屏\n"
            "转换工具：Initcode 构建（双向） | LK↔Kernel 互转 | LK→BAT\n\n"
            "版本记录点下方「更新日志」；功能说明点顶栏「帮助」（或按 F1）{}".format(
                "{} - BSP-LCM 调试工具集".format(theme.APP_NAME),
                theme.APP_VERSION, theme.APP_AUTHOR,
                toolchain.describe("adb"), toolchain.describe("fastboot"),
                app_config.data_dir(), os.path.basename(app_config.config_path()),
                "程序是绿色版，数据跟着 exe 走；从源码跑和从 exe 跑是两个目录",
                extra))
        # 关于框不需要那么高，内容短
        dialog = info_dialog.InfoDialog(
            "关于", text, self, width=760, height=460,
            actions=[("更新日志", self._show_changelog_action),
                     ("检查更新", self.check_updates),
                     ("打开仓库", self._open_repo),
                     ("崩溃日志", self._open_crash_log)])
        dialog.exec_()

    def _show_changelog_action(self):
        """在「关于」里看版本记录：关掉更新日志后回到关于框。"""
        self.show_changelog()
        return True             # True = 保持关于框打开

    def _open_repo(self):
        QDesktopServices.openUrl(QUrl(update_check.repo_url()))
        return False            # 点完就关掉关于框

    def _open_crash_log(self):
        self.show_crash_log()
        return False

    # ================= 更新检查 =================

    def check_updates(self):
        """手动触发一次版本检查（后台线程）。

        结果**一律用对话框弹出来**，不再用右下角浮层：浮层几秒就消失，
        用户看到的只是"弹窗一闪而过"，根本来不及看结论。
        """
        if getattr(self, "_update_checker", None) is not None \
                and self._update_checker.isRunning():
            self.toast("正在检查更新…", "info", 1500)
            return
        self.toast("正在检查更新…", "info", 2500)

        checker = update_check.UpdateChecker(self)

        def done(kind, message):
            if kind == "newer":
                self._offer_update(message)
            elif kind == "ok":
                self._info_box(
                    "检查更新",
                    "{}\n\n当前版本：{}\n远端最新版本：{}".format(
                        message, theme.APP_VERSION,
                        getattr(checker, "result", {}).get("tag") or "-"),
                    actions=[("打开仓库", self._open_repo)])
            else:
                self._info_box(
                    "检查更新失败",
                    "{}\n\n网络不通时可以直接在浏览器里看：\n{}".format(
                        message, update_check.releases_url()),
                    actions=[("打开发布页", self._open_release)])

        checker.finished_with.connect(done)
        checker.finished.connect(lambda: setattr(self, "_update_checker", None))
        self._update_checker = checker
        checker.start()

    def _offer_update(self, message):
        """发现新版本：列出说明和附件大小，给「下载 / 打开发布页」两个按钮。"""
        result = getattr(self._update_checker, "result", {}) or {}
        tag = result.get("tag") or ""
        asset = result.get("asset") or {}
        lines = [message, ""]
        if asset:
            where = "仓库" if result.get("source") == "repo" else "Release 附件"
            if asset.get("path"):
                where = "{}里的 {}".format(where, asset["path"])
            lines.append("下载来源：{}".format(where))
            lines.append("安装包：{}（{}）".format(
                update_check.default_download_name(asset, tag),
                update_check.human_size(asset.get("size"))))
            lines.append("保存到：{}".format(update_check.staged_path(asset, tag)))
            if update_check.can_self_update():
                lines.append("")
                lines.append("点「下载并重启」→ 下载完成后自动退出、换掉旧 exe 并启动"
                             "新版本（文件名固定 DisplayTools.exe，不带版本号）。")
                lines.append("旧的 exe 会先改名成 DisplayTools.exe.old；新版启动正常后"
                             "自动清理，万一新版起不来，把它改回 DisplayTools.exe 即可。")
                lines.append("更新前会先保存窗口位置、上次页面与输入框记忆。")
            else:
                lines.append("")
                lines.append("当前是从源码运行（python mainwindow.py），不会自动替换；"
                             "打包成 exe 运行时才能「下载并重启」。")
        else:
            lines.append("这个版本没有可下载的安装包，点「打开发布页」在浏览器里下载。")
        if result.get("notes"):
            lines.extend(["", "本次更新说明：", result["notes"].strip()])
        lines.extend(["", "发布页：{}".format(result.get("html_url") or update_check.releases_url())])

        actions = [("打开发布页", self._open_release)]
        if asset:
            label = "下载并重启" if update_check.can_self_update() else "下载新版本"
            # 点了下载就把这个框关掉：下载进度框会接管（两层模态叠着容易看花眼）
            actions.insert(0, (label,
                               lambda: (self.download_update(result), False)[1]))
        dialog = info_dialog.InfoDialog("发现新版本 {}".format(tag or ""),
                                        chr(10).join(lines), self,
                                        width=760, height=480, actions=actions)
        dialog.exec_()

    def _open_release(self):
        result = getattr(self._update_checker, "result", {}) or {}
        QDesktopServices.openUrl(QUrl(result.get("html_url")
                                      or update_check.releases_url()))
        return False

    def download_update(self, result=None):
        """后台下载新版本，好了就自动换文件并重启（打包运行时）。

        落盘位置见 update_check.staged_path()：运行中的 exe 锁着，先下成
        `DisplayTools.exe.new`，由更新脚本在旧进程退出后换成正式的
        `DisplayTools.exe`（**不带版本号**）。
        """
        result = result or (getattr(self, "_update_checker", None).result or {})
        asset = result.get("asset") or {}
        if not asset:
            self._info_box(
                "没有可下载的安装包",
                "这个版本没有可下载的安装包，点「打开发布页」在浏览器里下载。\n\n{}"
                .format(update_check.releases_url()),
                actions=[("打开发布页", self._open_release)])
            return False
        if getattr(self, "_update_downloader", None) is not None \
                and self._update_downloader.isRunning():
            self.toast("正在下载…", "info", 1500)
            return True
        dest = update_check.staged_path(asset, result.get("tag") or "")
        expected = update_check.asset_size(asset)

        downloader = update_check.UpdateDownloader(asset, dest, self)
        self._update_downloader = downloader

        # 下载期间一直开着进度框（不是 1.5 秒就消失的浮层）
        # download_dialog 延迟到这里导入：它连带 update_check + urllib，
        # 启动阶段完全用不到（只在真正下载时才需要）。
        import download_dialog
        progress_dialog = download_dialog.DownloadDialog(
            os.path.basename(dest), expected, self)

        def on_progress(done, total):
            progress_dialog.set_progress(done, total)

        def on_done(kind, message):
            self._update_downloader = None
            try:
                progress_dialog.accept()
            except Exception:                               # noqa: BLE001
                pass
            if kind != "ok":
                # 失败原因留在对话框里（含"下载不完整"这类校验结论）
                self._info_box("下载失败", message,
                               actions=[("打开发布页", self._open_release)])
                return
            self._finish_update(message, expected)

        downloader.progress.connect(on_progress)
        downloader.finished_with.connect(on_done)
        downloader.start()
        progress_dialog.open()
        return True

    def _finish_update(self, downloaded, expected=0):
        """下载完成：先确认文件没问题，再重启（默认 8 秒后自动重启）。"""
        # 最后一道关：不完整/不像 exe 的文件绝不拿去替换（DLL 报错的根因）
        ok, detail = update_check.verify_update_file(downloaded, expected)
        if not ok:
            update_check._remove_quietly(downloaded)
            self._info_box(
                "下载的文件不可用",
                "校验没通过：{}\n\n文件已丢弃，当前版本没有被改动。\n"
                "可以重试，或到发布页手动下载：\n{}".format(
                    detail, update_check.releases_url()),
                actions=[("打开发布页", self._open_release)])
            return

        if not update_check.can_self_update():
            info_dialog.InfoDialog(
                "下载完成",
                "新版本已保存到：\n{}\n\n校验通过（{}）。\n\n"
                "（当前是从源码运行，不会自动替换；打包成 exe 后点下载会退出并"
                "启动新版本。）".format(downloaded, detail),
                self, width=640, height=380,
                actions=[("打开所在文件夹",
                          lambda: (self._open_folder(downloaded), False)[1])]).exec_()
            return

        target = update_check.running_exe_path()
        exe_name = os.path.basename(target)
        base = (
            "新版本已下载并通过校验（{}）：\n{}\n\n"
            "点「立即重启」会退出当前程序 → 旧 exe 改名成 {} → 新文件就位成 {} "
            "→ 启动新版本。\n"
            "（新版起来 3 秒后会删掉 .old；万一新版起不来，把 .old 改回 {} 就能回退。）"
            "\n\n".format(detail, downloaded, exe_name + ".old", exe_name, exe_name))
        dialog = info_dialog.InfoDialog(
            "更新就绪", base + "8 秒后自动重启…", self, width=720, height=440,
            actions=[("立即重启", self._restart_for_update),
                     ("稍后自己重启（打开所在文件夹）",
                      lambda: (self._open_folder(downloaded), False)[1])])

        # 倒计时：结果一直在屏幕上，不点也会继续（不是"一闪而过"）
        state = {"left": 8}

        def tick():
            state["left"] -= 1
            if state["left"] <= 0:
                timer.stop()
                if dialog.isVisible():
                    dialog.accept()
                self._restart_for_update()
                return
            try:
                dialog.view.setPlainText(
                    base + "{} 秒后自动重启…（点「关闭」可先不重启，文件已就绪，"
                           "下次启动会提示）".format(state["left"]))
            except Exception:                               # noqa: BLE001
                pass

        timer = QTimer(dialog)
        timer.setInterval(1000)
        timer.timeout.connect(tick)
        timer.start()
        dialog.exec_()

    def _restart_for_update(self):
        """换文件 + 退出（换文件和启动新版交给后台 PowerShell 脚本）。"""
        pending = update_check.pending_update_path()
        if not pending:
            self._info_box("没找到已下载的新版本",
                           "没找到已下载的新版本（{}），请重新检查更新。".format(
                               update_check.staged_path()))
            return False
        target = update_check.running_exe_path()
        try:
            update_check.start_swap(pending, target,
                                    expected_size=os.path.getsize(pending))
        except Exception as exc:                            # noqa: BLE001
            self._info_box("启动更新脚本失败",
                           "启动更新脚本失败（{}）。\n文件已就绪：{}".format(
                               type(exc).__name__, pending))
            return False
        self.toast("正在退出并启动新版本…", "success", 3000)
        QTimer.singleShot(900, self._quit_for_update)
        return False

    def notify_pending_update(self):
        """启动时提示"上次下载了但还没重启"的新版本。"""
        pending = update_check.pending_update_path()
        if not pending:
            return
        ok, detail = update_check.verify_update_file(pending)
        if not ok:
            # 半截文件（老版本留下的）直接清掉，免得一直被提示
            update_check._remove_quietly(pending)
            return
        dialog = info_dialog.InfoDialog(
            "有已下载好的新版本",
            "上次下载的新版本还没换上：\n{}\n（校验通过，{}）\n\n"
            "点「立即重启」就会退出当前程序、换掉 {} 并启动新版本；"
            "点「关闭」则继续用当前版本（文件留着，下次启动再问）。".format(
                pending, detail, os.path.basename(update_check.running_exe_path() or "")),
            self, width=660, height=380,
            actions=[("立即重启", self._restart_for_update),
                     ("删除下载的文件", self._discard_pending_update)])
        dialog.exec_()

    def _discard_pending_update(self):
        update_check._remove_quietly(update_check.pending_update_path())
        self.toast("已删除待更新的文件", "info", 3000)
        return False

    def restart_application(self):
        """重启自身：主题/图标在启动时绘制，改完只能重启才生效。"""
        if getattr(sys, "frozen", False):
            program = sys.executable
            args = list(sys.argv[1:])
            workdir = os.path.dirname(os.path.abspath(program))
        else:
            program = sys.executable
            script = os.path.abspath(__file__)
            args = [script] + list(sys.argv[1:])
            workdir = os.path.dirname(script)

        # 先保存几何/当前页：新进程可能比旧进程退出更早开始读配置，
        # 不先写盘的话它会拿到上一次会话的窗口位置。
        try:
            self._save_geometry()
        except Exception:                                   # noqa: BLE001
            pass

        # 先释放单实例名：新进程要能在旧进程退出前完成 acquire。
        guard = getattr(self, "_single_instance", None)
        if guard is not None:
            guard.release()
        started, _pid = QProcess.startDetached(program, args, workdir)
        if not started:
            if guard is not None:
                guard.acquire()          # 没起来就把单实例保护抢回来
            self.toast("重启失败，请手动关闭后重新打开", "error", 3200)
            return False
        self.toast("正在重启…", "success", 2000)
        QTimer.singleShot(0, self._quit_for_restart)
        return True

    def _quit_for_restart(self):
        """关窗（停后台线程）后退出，新进程已经由 restart_application 拉起。"""
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _quit_for_update(self):
        """退出前把该存的存上（窗口几何 / 上次页面 / 输入框记忆）。

        换文件和启动新版由后台的 PowerShell 脚本负责：它先用 PID 等这个进程
        退出，再把旧 exe 改名成 .old、新文件就位、启动新版本。
        """
        try:
            self._save_geometry()
        except Exception:                                   # noqa: BLE001
            pass
        app = QApplication.instance()
        if app is not None:
            app.quit()
        else:
            self.close()

    @staticmethod
    def _open_folder(path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(os.path.abspath(path))))


def main():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)

    # 主题必须在任何控件之前定下来：图标是按当时颜色画好的 QIcon，
    # 控件的内联样式也在构造时就把颜色烤进去了
    theme.set_mode(app_config.config().get("theme", "system"))
    app.setFont(theme.app_font())
    app.setStyleSheet(theme.build_stylesheet())

    # 上次选中的设备要恢复：多设备工位上每次启动都重选很烦
    toolchain.set_serial(app_config.config().get("device_serial", ""))

    # 异常兜底要在建窗口之前装上：窗口构造期崩了同样是"什么都没留下"
    app_runtime.install_excepthook()

    # 单实例先抢：重复双击时，第二个进程不要在退出前白建整个界面；
    # 先 acquire 也能把「第一个实例还没 listen」的竞态窗口缩到最小。
    guard = app_runtime.SingleInstance()
    if not guard.acquire():
        print("DisplayTools 已在运行，已激活原窗口。")
        return 0

    window = MainWindow()
    guard.set_on_activate(lambda: (window.showNormal(), window.raise_(),
                                   window.activateWindow()))
    window._single_instance = guard          # 保住引用，否则会被回收

    # 单文件版解包到 exe 旁边；上一次要是被强杀/崩了，会留下 ~100MB 的 _MEI*
    # 目录，这里顺手清掉（只清 30 分钟前的、跳过当前这个）
    app_runtime.cleanup_stale_boot_dirs()

    window.show()

    # 自动更新留下的旧版备份：新版能正常起来（3 秒后事件循环还活着）才清掉，
    # 万一新版启动就崩，DisplayTools.exe.old 还在，改回名字就能用
    QTimer.singleShot(3000, lambda: update_check.cleanup_old_backup())

    # 上次下载了但没重启：提示一下，别让已经下好的文件白放着
    QTimer.singleShot(6000, window.notify_pending_update)

    return app.exec_()


if __name__ == '__main__':
    sys.exit(main())
