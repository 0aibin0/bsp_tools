"""运行时杂项：单实例守卫、崩溃日志、上次异常提示。

Qt 没有现成的单实例方案。不用 QSharedMemory 是因为它在"进程被强杀"时会
留下没释放的共享内存，下次启动会误判成"已有实例在跑"；QLocalServer 的
残骸可以用 removeServer 清掉，而且能顺手把已有窗口激活到前台。
"""

import os
import shutil
import sys
import time
import traceback
from datetime import datetime

from PyQt5.QtCore import QObject
from PyQt5.QtNetwork import QLocalSocket, QLocalServer

import app_config

# 带用户名：同一台机器上多用户各自跑一份互不干扰
SERVER_NAME = "DisplayTools-single-instance-{}".format(
    os.environ.get("USERNAME") or os.environ.get("USER") or "default")

_ACTIVATE = b"activate"


class SingleInstance(QObject):
    """第二个实例启动时，请求第一个实例把窗口激活，然后自己退出。"""

    def __init__(self, on_activate=None, parent=None):
        super().__init__(parent)
        self._on_activate = on_activate
        self._pending_activate = False
        self._server = None

    def set_on_activate(self, callback):
        """设置「第二个实例来敲门」时的回调。

        main() 里先 acquire 再建窗口：窗口还没建好时回调可以是空的，
        建好后用这个方法补上，避免为了拿回调引用而把建窗口提前。
        窗口构建期间收到的激活请求先记下来，回调补上后立即执行。
        """
        self._on_activate = callback
        if callable(callback) and self._pending_activate:
            self._pending_activate = False
            callback()

    def acquire(self):
        """True = 本进程是第一个实例；False = 已有实例在跑（已请求它激活）。"""
        socket = QLocalSocket()
        socket.connectToServer(SERVER_NAME)
        if socket.waitForConnected(300):
            socket.write(_ACTIVATE)
            socket.flush()
            socket.waitForBytesWritten(300)
            socket.disconnectFromServer()
            return False

        # 连不上：可能真没实例，也可能是上次崩溃留下的僵尸 server
        QLocalServer.removeServer(SERVER_NAME)
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._on_connection)
        return bool(self._server.listen(SERVER_NAME))

    def release(self):
        """释放单实例名（重启前调用，让新进程能立刻成为第一个实例）。

        正常情况下靠进程退出由系统回收；但「设置里点保存并重启」时新旧
        进程会短暂重叠，不先释放的话新进程会连到旧实例并请求激活，
        然后旧实例退出——结果一个窗口都不剩。
        """
        if self._server is not None:
            try:
                self._server.close()
            finally:
                self._server = None
            QLocalServer.removeServer(SERVER_NAME)
        self._pending_activate = False

    def _on_connection(self):
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            conn = self._server.nextPendingConnection()
            try:
                conn.waitForReadyRead(200)
                conn.readAll()
            except Exception:                              # noqa: BLE001
                pass
            conn.disconnectFromServer()
        if callable(self._on_activate):
            self._on_activate()
        else:
            # 窗口还没建好：先记下，等 set_on_activate 补上回调再激活
            self._pending_activate = True


def cleanup_stale_boot_dirs(min_age_seconds=1800):
    """删掉 exe 旁边遗留的 `_MEI*` 解包目录（单文件版专用）。

    单文件版按 spec 里的 `runtime_tmpdir='.'` 把自身解包到**exe 所在目录**，
    正常退出时 PyInstaller 会自己清掉；被强杀或崩溃就会留下一个约 100MB
    的目录。这里在启动时顺手清一次。

    两条保险：
    - 只在打包运行时做（源码跑没有 _MEI，也不该动源码目录）；
    - 只删 30 分钟前的，且跳过当前正在用的那个，避免误删另一个刚启动的实例。
    """
    if not getattr(sys, "frozen", False):
        return []
    current = os.path.abspath(getattr(sys, "_MEIPASS", "") or "")
    base = os.path.dirname(os.path.abspath(sys.executable))
    removed = []
    try:
        names = os.listdir(base)
    except OSError:
        return removed

    now = time.time()
    for name in names:
        if not name.startswith("_MEI"):
            continue
        path = os.path.join(base, name)
        if not os.path.isdir(path) or os.path.abspath(path) == current:
            continue
        try:
            if now - os.path.getmtime(path) < min_age_seconds:
                continue
            shutil.rmtree(path, ignore_errors=True)
            if not os.path.isdir(path):
                removed.append(name)
        except OSError:
            pass
    return removed


# ================= 崩溃日志 =================


def write_crash_log(text):
    """把异常写到 exe 同目录的 crash.log（追加，保留最近几次）。"""
    path = app_config.crash_log_path()
    try:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n===== {} · {} =====\n".format(stamp, _context()))
            handle.write(text)
            if not text.endswith("\n"):
                handle.write("\n")
        _trim(path)
        return True
    except Exception:                                      # noqa: BLE001
        return False


def _context():
    from PyQt5.QtCore import QT_VERSION_STR
    return "{} {} / PyQt {} / Python {}".format(
        "exe" if getattr(sys, "frozen", False) else "source",
        _version(), QT_VERSION_STR, sys.version.split()[0])


def _version():
    try:
        import theme
        return theme.APP_VERSION
    except Exception:                                      # noqa: BLE001
        return "?"


def _trim(path, keep_bytes=64 * 1024):
    """日志别无限长，只留最后 64KB。"""
    try:
        if os.path.getsize(path) <= keep_bytes:
            return
        with open(path, "rb") as handle:
            handle.seek(-keep_bytes, os.SEEK_END)
            tail = handle.read()
        with open(path, "wb") as handle:
            handle.write(b"[... earlier crash log trimmed ...]\n")
            handle.write(tail)
    except Exception:                                      # noqa: BLE001
        pass


def install_excepthook(on_crash=None):
    """接管未捕获异常。

    PyQt5 在槽函数里抛异常时会先打印（走 sys.excepthook）再 abort，
    所以这里能抓到槽里的异常——GUI 崩溃不再是"什么都没留下"。
    """

    def hook(exc_type, exc_value, exc_tb):
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        write_crash_log(text)
        if callable(on_crash):
            try:
                on_crash(text)
            except Exception:                              # noqa: BLE001
                pass
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = hook
    return hook


def take_crash_notice(max_lines=6):
    """上次运行崩过就返回一段摘要（只提示一次，之后归档成 .old）。"""
    path = app_config.crash_log_path()
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            content = handle.read().strip()
    except Exception:                                      # noqa: BLE001
        return None
    if not content:
        return None
    try:
        os.replace(path, path + ".old")
    except Exception:                                      # noqa: BLE001
        pass
    lines = [ln for ln in content.splitlines() if ln.strip()]
    return "\n".join(lines[-max_lines:])
