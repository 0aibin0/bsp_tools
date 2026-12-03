"""启动耗时拆解（分析用，不入产品）。

在仓库根执行：
    $env:PYTHONUTF8='1'; $env:QT_QPA_FONTDIR='C:\Windows\Fonts'
    $env:QT_QPA_PLATFORM='offscreen'
    ..\.venv\Scripts\python.exe _analysis_artifacts\startup_profile.py

输出各阶段毫秒数 + 每页首次构建耗时。
"""

import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "bsp_tools"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

marks = []


def mark(name, t0):
    now = time.perf_counter()
    marks.append((name, (now - t0) * 1000.0))
    return now


def main():
    t = time.perf_counter()
    from PyQt5.QtWidgets import QApplication
    t = mark("import PyQt5", t)

    import theme
    t = mark("import theme", t)

    app = QApplication([])
    t = mark("QApplication()", t)

    theme.set_mode("light")
    app.setFont(theme.app_font())
    t = mark("setFont", t)

    stylesheet = theme.build_stylesheet()
    t = mark("build_stylesheet (%d chars)" % len(stylesheet), t)

    app.setStyleSheet(stylesheet)
    t = mark("setStyleSheet", t)

    import mainwindow
    t = mark("import mainwindow (all pages)", t)

    window = mainwindow.MainWindow()
    t = mark("MainWindow()", t)

    window.show()
    app.processEvents()
    t = mark("show + processEvents", t)

    page_times = []
    for key in list(window._page_factories):
        start = time.perf_counter()
        window._ensure_page(key)
        app.processEvents()
        page_times.append((key, (time.perf_counter() - start) * 1000.0))

    print("\n=== 启动阶段 ===")
    total = 0.0
    for name, ms in marks:
        total += ms
        print(f"{ms:9.1f} ms  {name}")
    print(f"{total:9.1f} ms  TOTAL (到首帧)")

    print("\n=== 页面首次构建 ===")
    for key, ms in page_times:
        print(f"{ms:9.1f} ms  {key}")
    print(f"{sum(ms for _, ms in page_times):9.1f} ms  ALL PAGES")

    window.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
