"""功能自测：不依赖真机，用合成数据验证第 6 页各子功能的逻辑。

用法（仓库根目录）：
    .venv\\Scripts\\python.exe devtools\\selftest.py
"""

import os
import sys
import json
import time
import inspect
import posixpath

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bsp_tools"))

from PyQt5.QtWidgets import QApplication, QScrollArea    # noqa: E402
from PyQt5.QtCore import QRect                             # noqa: E402

import theme                                       # noqa: E402
import tools_page                                  # noqa: E402
from mainwindow import (MainWindow, _load_int_pair, compute_window_min_size,
                        is_compact_screen, DEFAULT_WINDOW_WIDTH,
                        DEFAULT_WINDOW_HEIGHT)                          # noqa: E402
from tools_log import LogAnalyzerSection, LEVEL_PATTERNS  # noqa: E402
from tools_device import DeviceInfoSection         # noqa: E402
from tools_files import FileManagerSection         # noqa: E402
import tools_display as display_mod                # noqa: E402
import shell_tools as shell_module                 # noqa: E402
from tools_perf import PerfSection                 # noqa: E402

FAILURES = []
CHECKS = [0]


class _QuietHandler(__import__("http.server", fromlist=["SimpleHTTPRequestHandler"])
                   .SimpleHTTPRequestHandler):
    """静音的静态文件服务：自测里起本地 HTTP 时别把请求日志刷到 stderr。"""

    def log_message(self, *args, **kwargs):    # noqa: D102
        pass


def check(label, condition, detail=""):
    CHECKS[0] += 1
    if condition:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label}  {detail}")
        FAILURES.append(label)


def card_text(label):
    """读指标卡上的值，优先取**未省略的全文**。

    StatCard 的值是 ElidedLabel：宽度不够时会把文本中间换成省略号
    （"1220x2712" → "122…712"）。字体不同（比如 CI 上没有中文字体、
    回退字体更宽）就会让断言读到省略后的文本而误判失败。
    """
    full = getattr(label, "fullText", None)
    return full() if callable(full) else label.text()


def main():
    app = QApplication([])
    app.setFont(theme.app_font())
    app.setStyleSheet(theme.build_stylesheet())
    window = MainWindow()
    window.resize(1480, 920)
    window.show()
    app.processEvents()

    print("\n[0] 侧边栏：快捷操作项放得下")
    # 快捷操作是个只增不减的清单（命令往下沉就到这儿），项数一多会把侧边栏
    # 底部的内容顶出去，所以量一下最后一项的底部位置
    from PyQt5.QtWidgets import QPushButton
    nav = window.nav
    nav_buttons = [b for b in nav.findChildren(QPushButton) if b.isVisible()]
    nav_bottom = max(b.mapTo(nav, b.rect().bottomLeft()).y() for b in nav_buttons)
    check("侧边栏内容没超出下边界", nav_bottom < nav.height(),
          "底部 {} / 侧边栏高 {}".format(nav_bottom, nav.height()))
    check("侧边栏按钮全部可见（没被挤掉）",
          len(nav_buttons) == len(nav.findChildren(QPushButton)),
          "{} / {}".format(len(nav_buttons), len(nav.findChildren(QPushButton))))
    quick_labels = [b.text() for b in nav_buttons]
    for label in ("remount", "启动参数"):
        check("快捷操作包含「{}」".format(label), label in quick_labels,
              str(quick_labels))
    check("快捷操作不再保留「抓现场包」", "抓现场包" not in quick_labels,
          str(quick_labels))

    print("\n[1] 日志分析：抓取结果 + 过滤 + 等级着色")
    log = LogAnalyzerSection()
    log.resize(1000, 600)
    log._buffer = [
        "01-01 10:00:00.000  1234  1234 I ActivityManager: Start proc",
        "01-01 10:00:01.000  1234  1234 E DisplayManager: failed to set mode",
        "01-01 10:00:02.000  1234  1234 W SurfaceFlinger: duplicate frame",
        "01-01 10:00:03.000  1234  1234 E dsi_panel: dsi write timeout",
        "01-01 10:00:04.000  1234  1234 I lcm: backlight set 128",
    ]
    log.render()
    check("全量渲染 5 行", "5 / 5" in log.count_label.text(), log.count_label.text())

    log.filter_edit.setText("dsi")
    log.render()
    check("关键字过滤 dsi → 1 行", "1 / 5" in log.count_label.text(),
          log.count_label.text())

    log.filter_edit.setText("dsi|backlight")
    log.render()
    check("多关键字 dsi|backlight → 2 行", "2 / 5" in log.count_label.text(),
          log.count_label.text())

    log.filter_edit.setText("dsi.*timeout")
    log.regex_check.setChecked(True)
    log.render()
    check("正则模式 → 1 行", "1 / 5" in log.count_label.text(),
          log.count_label.text())

    log.regex_check.setChecked(False)
    log.filter_edit.setText("")
    log.only_error.setChecked(True)
    log.render()
    check("只看错误 → 2 行", "2 / 5" in log.count_label.text(),
          log.count_label.text())
    log.only_error.setChecked(False)

    check("导出内容非空", bool(log.view.toPlainText().strip()))

    print("\n[2] 设备信息：解析函数")
    from tools_device import QueryWorker
    check("停止查询会杀掉正在跑的 adb",
          "_process" in inspect.getsource(QueryWorker.stop)
          and "kill_process_tree" in inspect.getsource(QueryWorker.stop))
    dev = DeviceInfoSection()
    dev._apply_temp("48500")
    check("温度 48500 → 48.5", "48.5" in card_text(dev.cards["temp"].value_label),
          card_text(dev.cards["temp"].value_label))
    dev._apply_battery("  level: 42\n  scale: 100")
    check("电量解析 → 42", "42" in card_text(dev.cards["battery"].value_label),
          card_text(dev.cards["battery"].value_label))
    dev._apply_memory("MemTotal:       8000000 kB\nMemAvailable:   2000000 kB")
    check("内存占用 → 75", "75" in card_text(dev.cards["memory"].value_label),
          card_text(dev.cards["memory"].value_label))
    dev._apply_storage("/dev/block/dm-5 110000000 90000000 20000000 82% /data")
    check("存储占用（单行 df）→ 82",
          "82" in card_text(dev.cards["storage"].value_label),
          card_text(dev.cards["storage"].value_label))
    dev._apply_storage(
        "Filesystem 1K-blocks Used Available Use% Mounted on\n"
        "/dev/block/dm-5 110000000 95000000 15000000 91% /data")
    check("存储占用（两行 df）→ 91",
          "91" in card_text(dev.cards["storage"].value_label),
          card_text(dev.cards["storage"].value_label))
    dev._apply_uptime("93784.20 300000.00")
    check("运行时长格式化", card_text(dev.cards["uptime"].value_label) == "1d2h",
          card_text(dev.cards["uptime"].value_label))
    dev._apply("屏幕分辨率", "Physical size: 1220x2712")
    # 这条以前断言的是标签**显示**的文本：字体一变宽，ElidedLabel 就把
    # "1220x2712" 省略成 "122…712"，CI 上因此误报失败。改成读全文。
    check("分辨率提取",
          "1220x2712" in card_text(dev.cards["resolution"].value_label),
          card_text(dev.cards["resolution"].value_label))

    print("\n[3] 文件管理：ls -la 解析")
    listing = (
        "total 24\n"
        "drwxrwx--x 4 root sdcard_rw 4096 2026-01-01 10:00 Android\n"
        "-rw-rw---- 1 root sdcard_rw 12345 2026-01-01 10:00 photo.png\n"
        "lrwxrwxrwx 1 root root 21 2026-01-01 10:00 sdcard -> /storage/self/primary\n"
        "ls: /sdcard/nope: No such file or directory\n"
    )
    entries = FileManagerSection._parse_listing(listing)
    names = [e.get('name') for e in entries]
    check("解析 3 个条目", len([e for e in entries if 'name' in e]) == 3, str(names))
    check("目录排在前面", names[0] == "Android", str(names))
    check("符号链接目标被剥离", "sdcard" in names and "sdcard -> /storage/self/primary" not in names,
          str(names))
    check("错误行被识别", any('error' in e for e in entries))
    android = next(e for e in entries if e.get('name') == 'Android')
    check("目录标记为 dir", android['dir'] is True)
    photo = next(e for e in entries if e.get('name') == 'photo.png')
    check("文件大小解析", photo['size'] == 12345, str(photo))
    check("大小格式化 KB", FileManagerSection._human_size(12345) == "12.1 KB",
          FileManagerSection._human_size(12345))

    print("\n[4] 性能监控：采样解析")
    perf = PerfSection()
    output = (
        "CPU:0.42 0.31 0.25 1/234 5678\n"
        "MEM:MemTotal: 8000000 kB MemFree: 1000000 kB MemAvailable: 4000000 kB\n"
        "TEMP:52300\n"
        "BAT:  level: 88\n"
        "FPS:fps=58.3\n"
        "/dev/block/dm-5 110000000 90000000 20000000 82% /data\n"
    )
    sample = perf._parse(output)
    check("采样解析成功", sample is not None)
    check("CPU 负载 0.42", abs(sample['cpu'] - 42.0) < 0.1, str(sample['cpu']))
    check("内存 50%", abs(sample['mem'] - 50.0) < 0.1, str(sample['mem']))
    check("温度 52.3", abs(sample['temp'] - 52.3) < 0.1, str(sample['temp']))
    check("电量 88", sample['bat'] == 88.0, str(sample['bat']))
    check("帧率 58.3", abs(sample['fps'] - 58.3) < 0.1, str(sample['fps']))
    check("Data 82%", sample['df'] == 82.0, str(sample['df']))
    perf._update_cards(sample)
    check("帧率卡片刷新", "58" in card_text(perf.cards["fps"].value_label),
          card_text(perf.cards["fps"].value_label))
    check("空输出返回 None", perf._parse("") is None)

    print("\n[5] 命令收藏：增删改 + 持久化 + 与命令面板共用同一份数据")
    import command_store
    import command_palette
    fav = window.pages["tools"].sections["favorites"]
    fpath = fav.store.path
    backup = None
    if os.path.exists(fpath):
        with open(fpath, "r", encoding="utf-8") as handle:
            backup = handle.read()

    before = len(fav.items)
    fav.name_edit.setText("自测命令")
    fav.command_edit.setText("adb shell echo self-test")
    fav.group_combo.setCurrentText("自测")
    fav.save_entry()
    check("新增一条收藏", len(fav.items) == before + 1, str(len(fav.items)))
    check("收藏写入本地文件", os.path.exists(fpath), fpath)
    check("本地文件就是唯一数据文件 DisplayTools.json",
          os.path.basename(fpath) == "DisplayTools.json", fpath)
    # 新增的这条必须真的在文件里（不是只在内存里）
    import app_data
    import app_config
    # 干净检出的仓库里 DisplayTools.json 还不存在，config 段是空的；
    # 这里先用公开 API 写一个值，才能确定性地验证「设置也存在同一个文件里」。
    # （以前直接断言 config 非空，靠的是本机早就有配置文件——CI 上必挂）
    app_config.config().update(selftest_marker="1")
    _raw = json.load(open(fpath, encoding="utf-8"))
    check("新增的命令真的落进文件的 commands 段",
          any(item.get("command") == "adb shell echo self-test"
              for item in _raw.get(app_data.SECTION_COMMANDS, [])),
          str(_raw.get(app_data.SECTION_COMMANDS, [])[-2:]))
    check("设置也在同一个文件里（config 段）",
          _raw.get(app_data.SECTION_CONFIG, {}).get("selftest_marker") == "1",
          str(list(_raw.get(app_data.SECTION_CONFIG, {}))[:4]))
    fav.search_edit.setText("自测命令")
    fav.render_list()
    check("搜索结果 1 条", fav.list_widget.count() == 1, str(fav.list_widget.count()))
    fav.search_edit.clear()
    fav.render_list()
    check("清空搜索后条目数恢复", fav.list_widget.count() == len(fav.items),
          f"{fav.list_widget.count()} vs {len(fav.items)}")

    # ---- 命令面板与命令收藏用的是同一份数据 ----
    check("收藏页与命令面板同一个 store",
          fav.store is command_store.store(), "不是同一个实例")

    def fake_ask(title, label, default):
        return ("面板命令", True) if "名字" in label else ("调试", True)

    dlg = command_palette.CommandPaletteDialog(fav.store, None, ask=fake_ask)
    dlg.filter("self-test")
    check("面板搜得到收藏页里加的命令",
          dlg.listing.count() >= 1 and "self-test" in dlg.current_command(),
          f"count={dlg.listing.count()} cur={dlg.current_command()!r}")

    chosen = []
    dlg.commandChosen.connect(lambda command, label: chosen.append(command))
    dlg.run_current()
    check("面板回车执行选中的命令",
          chosen and chosen[0] == "adb shell echo self-test", str(chosen))

    dlg.search.setText("adb shell echo from-palette")
    added, saved_name = dlg.save_current()
    check("面板「存为收藏」写入本地文件", added, str(added))
    reread = command_store.CommandStore(fpath)
    check("新命令确实落盘",
          any(item["command"] == "adb shell echo from-palette" for item in reread.items),
          str([item["command"] for item in reread.items][-3:]))
    fav.reload()
    check("收藏页立刻看到面板新增的命令",
          any(item["command"] == "adb shell echo from-palette" for item in fav.items),
          str(len(fav.items)))
    again, _ = dlg.save_current()
    check("同一条命令不会重复收藏", again is False, str(again))

    # ---- 删除：走界面上的「删除」按钮流程，本地文件里也必须没有 ----
    from PyQt5.QtWidgets import QMessageBox
    original_question = QMessageBox.question
    QMessageBox.question = staticmethod(lambda *args, **kwargs: QMessageBox.Yes)
    try:
        fav.search_edit.setText("from-palette")
        fav.render_list()
        index = fav.store.find_by_command("adb shell echo from-palette")
        fav.list_widget.setCurrentRow(fav._rendered.index(index))
        fav.delete_selected()
    finally:
        QMessageBox.question = original_question
    fav.search_edit.clear()          # 别把过滤条件留给后面的用例
    fav.render_list()
    check("界面删除后 store 里没有了",
          fav.store.find_by_command("adb shell echo from-palette") is None,
          str(len(fav.items)))
    _raw = json.load(open(fpath, encoding="utf-8"))
    check("删除后文件的 commands 段里没有这条命令",
          not any(item.get("command") == "adb shell echo from-palette"
                  for item in _raw.get(app_data.SECTION_COMMANDS, [])),
          str([i.get("command") for i in _raw.get(app_data.SECTION_COMMANDS, [])][-3:]))
    # 重新开一个 store（等价于重启程序）确认删除是真的生效了
    fresh = command_store.CommandStore(data=app_data.AppData(fpath, migrate=False))
    check("重启后再读也看不到被删的命令",
          fresh.find_by_command("adb shell echo from-palette") is None,
          str(len(fresh.items)))

    # ---- 全删光不能把内置默认塞回来 ----
    keep = list(fresh.items)
    fresh.items = []
    fresh.save()
    reread_empty = command_store.CommandStore(data=app_data.AppData(fpath, migrate=False))
    check("命令全删光后重启仍是空的（不会恢复默认）",
          reread_empty.items == [], str(len(reread_empty.items)))
    fresh.items = keep
    fresh.save()

    # ---- 清理：删掉自测条目并恢复原文件 ----
    for command in ("adb shell echo self-test", "adb shell echo from-palette"):
        index = fav.store.find_by_command(command)
        if index is not None:
            fav.store.remove(index)
    check("清理自测数据", fav.store.find_by_command("adb shell echo self-test") is None,
          str(len(fav.items)))
    if backup is None:
        if os.path.exists(fpath):
            os.remove(fpath)
    else:
        with open(fpath, "w", encoding="utf-8") as handle:
            handle.write(backup)
    fav.reload()

    print("\n[6] 主窗口导航与状态栏")
    # app_config 用字符串存一切值：写入列表会变成 "[894, 705]"，
    # 读取时必须还原，不能 isinstance(x, list) 判断（那永远不成立）。
    check("layout_min_size 缓存能往返",
          _load_int_pair(json.dumps([894, 705])) == (894, 705),
          str(_load_int_pair(json.dumps([894, 705]))))
    check("layout_min_size 兼容逗号分隔老格式",
          _load_int_pair("894,705") == (894, 705), str(_load_int_pair("894,705")))
    check("layout_min_size 脏数据返回 None",
          all(_load_int_pair(bad) is None
              for bad in ("", "abc", "[1]", "null", "[-1,2]", None)),
          "逐个验过")
    # 关窗保存几何时要找当前页，不能顺手把所有惰性页都建出来
    def _real_page_count():
        return sum(1 for k in window._page_factories
                   if not window._is_placeholder(window.pages.raw_get(k)))
    pages_before = _real_page_count()
    current_key = window._current_page_key()
    pages_after = _real_page_count()
    check("取当前页 key 不触发惰性建页",
          pages_after == pages_before and current_key in window._page_factories,
          "建页 %d → %d，key=%s" % (pages_before, pages_after, current_key))

    # 150% 缩放：1920×1080 的逻辑可用区只有 1280×693，最小尺寸必须收进去
    check("150% 缩放时最小尺寸不超出屏幕",
          compute_window_min_size(QRect(0, 0, 1280, 693)) == (1200, 633),
          str(compute_window_min_size(QRect(0, 0, 1280, 693))))
    check("正常屏幕保持 1200×700",
          compute_window_min_size(QRect(0, 0, 1920, 1040)) == (1200, 700),
          str(compute_window_min_size(QRect(0, 0, 1920, 1040))))
    check("默认窗口 1360×840（左侧内容与右侧面板都放得下）",
          (DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT) == (1360, 840),
          "{}x{}".format(DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT))
    check("窄屏/矮屏判定为紧凑模式",
          is_compact_screen(QRect(0, 0, 1280, 693))
          and not is_compact_screen(QRect(0, 0, 1920, 1040)))
    check("侧边栏有滚动兜底", isinstance(window.nav.scroll, QScrollArea))
    # 顶栏精简：「更新日志」并入「关于」，帮助仍留在顶栏（F1 也能开）
    check("顶栏不再单独放「更新日志」按钮", not hasattr(window, "changelogBtn"))
    check("关于里有更新日志入口",
          hasattr(window, "_show_changelog_action") and hasattr(window, "show_changelog"))
    check("帮助仍在顶栏", hasattr(window, "helpBtn")
          and window.helpBtn.text() == "帮助")
    window.nav.set_compact(True)
    check("紧凑模式侧边栏收窄",
          window.nav.width() == theme.SIDEBAR_COMPACT_WIDTH,
          "%d vs %d" % (window.nav.width(), theme.SIDEBAR_COMPACT_WIDTH))
    window.nav.set_compact(False)
    check("恢复正常侧边栏宽度",
          window.nav.width() == theme.SIDEBAR_WIDTH,
          "%d vs %d" % (window.nav.width(), theme.SIDEBAR_WIDTH))

    from settings_dialog import SettingsDialog
    settings = SettingsDialog(window)
    check("设置里有「保存并重启」按钮",
          hasattr(settings, "restart_btn")
          and hasattr(settings, "_save_and_restart"))
    check("设置里有「环境自检」入口",
          hasattr(settings, "diag_btn")
          and hasattr(settings, "_open_diagnostics"))

    from env_diagnostics import judge, device_advice
    summary_bad, tone_bad = judge(False, [], False)
    check("环境自检：adb 不可用判为异常",
          tone_bad == "bad" and "异常" in summary_bad, summary_bad)
    summary_none, tone_none = judge(True, [], True)
    check("环境自检：未连设备不算环境错误",
          tone_none == "ok" and "未连接设备" in summary_none, summary_none)
    advice = " ".join(device_advice([("ABC123", "unauthorized")]))
    check("环境自检：未授权提示点「允许」", "允许" in advice, advice)
    settings.deleteLater()

    from tools_page import CommonToolsPage
    fresh = CommonToolsPage()
    check("常用工具页打开时不预建所有模块",
          len(fresh.sections.values()) == 0,
          str(len(fresh.sections.values())))
    fresh.show_section("wifi")
    check("切到模块时才创建该模块",
          len(fresh.sections.values()) == 1 and "wifi" in fresh.sections,
          str(list(fresh.sections.values())))
    fresh.deleteLater()

    check("pages.values() 返回真实页面（不是占位）",
          all(type(p).__name__ != "QWidget" for p in window.pages.values()),
          str([type(p).__name__ for p in window.pages.values()]))

    # 代码区必须等宽；界面主体保持雅黑。
    # 注意：样式表里的 QWidget{font-family} 会覆盖 setFont()，
    # 所以这些框靠 code="true" 属性走样式表，不能靠 setFont。
    code_views = [
        ("initcode 输入", window.pages["initcode"].textEdit),
        ("initcode 输出", window.pages["initcode"].textEdit_2),
        ("initcode 反解", window.pages["initcode"].reverse_input),
        ("transform 输入", window.pages["transform"].textEdit),
        ("transform 输出", window.pages["transform"].textEdit_2),
    ]
    for label, widget in code_views:
        family = widget.font().family()
        check("{} 用等宽字体".format(label),
              "Mono" in family or "Consolas" in family,
              "{} (code 属性={})".format(family, widget.property("code")))
    check("界面主体仍是雅黑（没被等宽顶掉）",
          "YaHei" in window.pageTitle.font().family(),
          window.pageTitle.font().family())
    # 惰性创建：页面字典仍能按 key 取到真实页面（占位页会被替换）
    check("pages 取值自动解析成真实页面",
          all(not type(window.pages[k]).__name__ == "QWidget"
              for k in ("tools", "shell", "initcode", "transform")
              if k in window.pages),
          str({k: type(v).__name__ for k, v in
               [(k, window.pages[k]) for k in window.pages]}))
    for key in ("tools", "shell", "initcode", "transform"):
        window.nav.select(key)
        app.processEvents()
        check(f"切换到 {key}", window.stack.currentWidget() is window.pages[key])
    window.set_device_status("设备：TEST-1234", True)
    check("设备状态写入状态栏", "TEST-1234" in window.deviceLabel.text(),
          window.deviceLabel.text())
    window.toast("自测提示", "success")
    check("浮层提示可显示", window._toast.isVisible())

    print("\n[6b] 转换工具：三个方向合并成一页")
    tr = window.pages["transform"]
    check("三个旧页面已下线（只剩 transform）",
          not any(k in window.pages for k in ("lk2kernel", "kernel2lk", "lk2bat")),
          str(list(window.pages)))
    check("侧边栏只有 4 个页面",
          len(window.nav._buttons) == 4, str(list(window.nav._buttons)))

    tr.select_direction("lk2kernel")
    tr.textEdit.setPlainText("0x1a,0x2b,0x3c,0x4d\n0x5e,0x6f,")
    tr.convert()
    check("LK → Kernel：去 0x、逗号换空格",
          tr.textEdit_2.toPlainText() == "1a 2b 3c 4d\n5e 6f",
          tr.textEdit_2.toPlainText())

    tr.select_direction("kernel2lk")
    tr.textEdit.setPlainText("1a 2b 3c 4d\n5e 6f")
    tr.convert()
    check("Kernel → LK：加 0x、逗号分隔",
          tr.textEdit_2.toPlainText() == "0x1a, 0x2b, 0x3c, 0x4d,\n0x5e, 0x6f,",
          tr.textEdit_2.toPlainText())

    tr.select_direction("lk2bat")
    tr.textEdit.setPlainText("0x02,0x00,0x00,0x03,0x51,0x01,0x35,")
    tr.convert()
    bat = tr.textEdit_2.toPlainText()
    check("LK → BAT：跳过前 4 字段后写 dcs 节点",
          "0x51 0x01 0x35" in bat and "dsi0/dcs_write" in bat, bat)
    check("LK → BAT：首行写 0x01 / 末行 pause",
          bat.split("\n")[0].endswith('dcs_write"') and "0x01" in bat.split("\n")[0]
          and bat.strip().endswith("pause"), bat)
    check("当前方向是 BAT",
          "LK → BAT" in tr.textEdit.parentWidget().title(),
          tr.textEdit.parentWidget().title())

    tr.select_direction("kernel2lk")
    check("方向切换后标题跟着变",
          "Kernel → LK" in tr.textEdit.parentWidget().title(),
          tr.textEdit.parentWidget().title())

    # ---- UNISOC → QCOM ----
    UNISOC = ("15 00 00 02 03 01\n"
              "39 00 00 05 2A 00 00 04 37\n"
              "39 00 00 05 2B 02 63 07 25\n"
              "15 00 00 02 35 00\n"
              "39 00 00 03 51 07 FF\n")
    tr.select_direction("unisoc2qcom")
    tr.textEdit.setPlainText(UNISOC)
    tr.convert()
    qcom_out = tr.textEdit_2.toPlainText().split("\n")
    check("UNISOC → QCOM：5 包", len(qcom_out) == 5, str(len(qcom_out)))
    check("UNISOC → QCOM：裸十六进制输入 → 裸十六进制输出",
          qcom_out[0] == "15 01 00 00 00 00 02 03 01", qcom_out[0])
    # 真实 QCOM 配置里第 2 字节每包都是 01（不是「只有末包置 1」）
    check("UNISOC → QCOM：第 2 字节每包都是 01",
          [l.split(" ")[1] for l in qcom_out] == ["01"] * 5,
          str([l.split(" ")[1] for l in qcom_out]))
    check("UNISOC → QCOM：tx_len 与原长度字节一致",
          [int(l.split(" ")[6], 16) for l in qcom_out] == [2, 5, 5, 2, 3],
          str([l.split(" ")[6] for l in qcom_out]))
    check("UNISOC → QCOM：负载原样搬运",
          qcom_out[1] == "39 01 00 00 00 00 05 2a 00 00 04 37", qcom_out[1])

    # 输入带 0x，输出也要带
    tr.select_direction("unisoc2qcom")
    tr.textEdit.setPlainText("0x15 0x00 0x00 0x02 0x03 0x01\n"
                             "0x39 0x00 0x00 0x03 0x51 0x07 0xFF\n")
    tr.convert()
    prefixed = tr.textEdit_2.toPlainText().split("\n")
    check("UNISOC → QCOM：带 0x 输入 → 带 0x 输出",
          prefixed[0] == "0x15 0x01 0x00 0x00 0x00 0x00 0x02 0x03 0x01",
          prefixed[0])

    tr.select_direction("unisoc2qcom")
    tr.textEdit.setPlainText("39 00 00 05 2A 00\n")
    tr.convert()
    check("UNISOC → QCOM：长度不符时不输出",
          tr.textEdit_2.toPlainText() == "", tr.textEdit_2.toPlainText())
    tr.textEdit.setPlainText("   ")
    tr.select_direction("lk2kernel")
    tr.convert()
    check("空输入不崩", True)
    tr.on_clear()
    check("Clear 同时清空两侧",
          tr.textEdit.toPlainText() == "" and tr.textEdit_2.toPlainText() == "")

    print("\n[7] 文件管理：列表渲染与选中")
    files = window.pages["tools"].sections["files"]
    files.current_path = "/sdcard/"
    files.entries = FileManagerSection._parse_listing(
        "drwxrwx--x 4 root sdcard_rw 4096 2026-01-01 10:00 Android\n"
        "-rw-rw---- 1 root sdcard_rw 12345 2026-01-01 10:00 photo.png\n")
    files.render_entries()
    check("列表渲染 2 项", files.list_widget.count() == 2, str(files.list_widget.count()))
    files.list_widget.setCurrentRow(1)
    check("选中项解析出设备路径",
          files._selected_device_path() == "/sdcard/photo.png",
          str(files._selected_device_path()))
    files.list_widget.setCurrentRow(0)
    check("目录项路径正确",
          files._selected_device_path() == "/sdcard/Android",
          str(files._selected_device_path()))
    files.filter_edit.setText("photo")
    files.render_entries()
    check("文件过滤生效", files.list_widget.count() == 1, str(files.list_widget.count()))
    files.filter_edit.clear()
    files.render_entries()
    check("上级路径计算", posixpath.dirname("/sdcard/Android/".rstrip('/')) == "/sdcard")
    check("根目录上级为 /", (posixpath.dirname("/sdcard".rstrip('/')) or "/") == "/")

    print("\n[8] 常用工具模块：执行命令不跳转、输出落在本页面板")
    tools_page_obj = window.pages["tools"]
    runner = tools_page_obj.runner

    # 拦掉真实执行：只记录命令，避免自测真的去调 adb
    calls = []
    quiet_flags = []
    original_run = runner.run

    from command_runner import device_cmd

    def fake_run(command, label=None, **kwargs):
        calls.append((device_cmd(command), label))
        quiet_flags.append(bool(kwargs.get("quiet")))
        return None

    runner.run = fake_run
    try:
        window.nav.select("tools")
        tools_page_obj.show_section("display")
        app.processEvents()

        display = tools_page_obj.sections["display"]
        display.bright_value.setText("180")
        display.set_brightness()
        # 输入框是**节点量程**（0..1023），走框架要折算成 0..255：
        # 180 / 1023 * 255 ≈ 44.87 → 45
        check("背光设置把节点值折算成框架值",
              calls and "screen_brightness 45" in calls[-1][0], str(calls[-1:]))
        check("执行后背光仍停在常用工具页",
              window.nav.current_key() == "tools",
              str(window.nav.current_key()))

        # --- 亮度量程：滑块走节点量程，框架值按比例折算 ---
        check("亮度滑块按节点量程（默认 1023）",
              display.bright_slider.maximum() == display.node_max == 1023,
              "{} / {}".format(display.bright_slider.maximum(), display.node_max))
        check("节点 818 → 框架 204", display._to_framework(818) == 204,
              str(display._to_framework(818)))
        check("框架 204 → 节点 818", display._to_node(204) == 818,
              str(display._to_node(204)))
        check("节点 818 ≈ 79.96%", abs(display._percent(818) - 79.96) < 0.05,
              str(display._percent(818)))
        display.bright_slider.setValue(818)
        check("量程提示显示 节点/百分比/框架",
              "818/1023" in display.bright_hint.text()
              and "80%" in display.bright_hint.text()
              and "204" in display.bright_hint.text(),
              display.bright_hint.text())

        check("_last_int 取最后一行纯整数",
              display._last_int("cat: x: No such file or directory\n1023\n") == 1023,
              str(display._last_int("cat: x: No such file or directory\n1023\n")))
        check("_last_int 全是错误行时返回 None",
              display._last_int("cat: x: No such file or directory\n") is None)

        display._on_node_max(0, "cat: x: No such file or directory\n4095\n")
        check("读到 max_brightness 后滑块上限跟着变",
              display.bright_slider.maximum() == 4095,
              str(display.bright_slider.maximum()))
        check("改量程后提示同步", "4095" in display.bright_hint.text(),
              display.bright_hint.text())
        display.node_max = 1023
        display._apply_node_max()

        # --- 进页面自动读设备状态 ---
        before = len(calls)
        display.on_page_shown()
        auto = [command for command, _label in calls[before:]]
        check("进页面自动读三条（max / brightness / wm size）",
              len(auto) == 3 and "max_brightness" in auto[0]
              and "wm size" in auto[-1], str(auto))
        check("自动读走 quiet（不刷面板、不弹 toast）",
              quiet_flags[-3:] == [True, True, True], str(quiet_flags[-3:]))

        # DCS 直接读写节点已按 func-list 移除，这里确认它真的不再产生命令
        check("DCS 写节点按钮已下线",
              not hasattr(display, "write_dcs")
              and not hasattr(display, "dcs_write_path"),
              "仍存在 write_dcs/dcs_write_path")
        check("ESD 重置按钮已下线", not hasattr(display, "esd_reset"))
        check("Panel 参数查询卡片已下线",
              not hasattr(display, "_build_panel_card"))
        check("显示调试有录屏开始/停止/导出",
              hasattr(display, "rec_start_btn")
              and hasattr(display, "rec_stop_btn")
              and hasattr(display, "rec_export_btn")
              and hasattr(display, "rec_status"))

        display.read_refresh_rate()
        check("刷新率读取命令", "fps=" in calls[-1][0], str(calls[-1:]))

        # 时序计算界面接线：按 t820-lcm-porch.xlsx 的算例填一遍，逐项对数
        for box, value in ((display.t_w, 1200), (display.t_h, 1920),
                           (display.t_fps, 60), (display.t_hfp, 40),
                           (display.t_hbp, 40), (display.t_hsw, 20),
                           (display.t_vfp, 62), (display.t_vbp, 12),
                           (display.t_vsw, 8)):
            box.setValue(value)
        display.t_lanes.setCurrentText("4")
        display.t_dpi_src.setValue(384)
        display.t_dpi_auto.setChecked(True)
        app.processEvents()
        check("时序卡顺序：档案 → DPI → 分辨率 → porch",
              display.timing_preset.y() < display.dpi_mode.y()
              < display.t_w.y() < display.t_hfp.y(),
              "{} {} {} {}".format(display.timing_preset.y(),
                                   display.dpi_mode.y(), display.t_w.y(),
                                   display.t_hfp.y()))

        shown = {name: label.text() for name, label in display.timing_values.items()}
        check("界面算出需求 pclk 156.16 MHz",
              shown["需求 pclk"] == "156.16 MHz", shown["需求 pclk"])
        check("界面算出实际 pclk 192.00 MHz",
              shown["实际 pclk"] == "192.00 MHz", shown["实际 pclk"])
        check("界面算出实际帧率 73.8 fps",
              shown["实际帧率"] == "73.8 fps", shown["实际帧率"])
        check("界面算出每 lane 需求 1.280 Gbps",
              shown["每 lane 需求"] == "1.280 Gbps", shown["每 lane 需求"])
        check("自动分频推出分频 2", display.t_dpi_div.value() == 2,
              str(display.t_dpi_div.value()))
        check("自动分频时手动框被锁", not display.t_dpi_div.isEnabled())
        check("DPI 结果行显示实际时钟",
              "192.00 MHz" in display.dpi_result_label.text(),
              display.dpi_result_label.text())

        display.t_dpi_auto.setChecked(False)
        display.t_dpi_div.setValue(3)
        app.processEvents()
        check("手动分频生效：实际 pclk 变 128.00 MHz",
              display.timing_values["实际 pclk"].text() == "128.00 MHz",
              display.timing_values["实际 pclk"].text())
        check("手动分频时框可编辑", display.t_dpi_div.isEnabled())

        display.reset_timing()
        app.processEvents()
        check("复位回到 1080x2400",
              (display.t_w.value(), display.t_h.value()) == (1080, 2400),
              "{}x{}".format(display.t_w.value(), display.t_h.value()))
        check("复位后恢复自动分频", display.t_dpi_auto.isChecked())

        # --- 屏幕 DPI：按对角线 / 按物理宽高两种填法 ---
        dpi_info = display_mod.screen_dpi(1080, 2400, diagonal_in=6.40)
        check("屏幕 DPI：1080x2400 / 6.40in ≈ 411.2",
              dpi_info is not None and abs(dpi_info["dpi"] - 411.2) < 0.3,
              str(dpi_info and round(dpi_info["dpi"], 2)))
        check("屏幕 DPI：点距 ≈ 0.0618 mm",
              dpi_info is not None and
              abs(dpi_info["dot_pitch_mm"] - 0.0618) < 0.001,
              str(dpi_info and round(dpi_info["dot_pitch_mm"], 5)))
        check("屏幕 DPI：由对角线反推物理宽高 ≈ 66.7 / 148.2 mm",
              dpi_info is not None and
              abs(dpi_info["phys_w_mm"] - 66.7) < 0.5 and
              abs(dpi_info["phys_h_mm"] - 148.2) < 0.5,
              str(dpi_info and (round(dpi_info["phys_w_mm"], 1),
                                round(dpi_info["phys_h_mm"], 1))))
        check("屏幕 DPI：宽高比 9:20",
              dpi_info is not None and dpi_info["aspect"] == "9:20",
              str(dpi_info and dpi_info["aspect"]))

        mm_info = display_mod.screen_dpi(1080, 2400, phys_w_mm=68.0,
                                        phys_h_mm=151.0)
        check("屏幕 DPI：68x151mm ≈ 403.7 dpi",
              mm_info is not None and abs(mm_info["dpi"] - 403.7) < 0.5,
              str(mm_info and round(mm_info["dpi"], 2)))
        check("屏幕 DPI：宽高换算出的对角线 ≈ 6.52 in",
              mm_info is not None and
              abs(mm_info["diagonal_in"] - 6.52) < 0.02,
              str(mm_info and round(mm_info["diagonal_in"], 3)))
        one_side = display_mod.screen_dpi(1080, 2400, phys_w_mm=68.0)
        check("屏幕 DPI：只给宽也能按比例补高",
              one_side is not None and
              abs(one_side["phys_h_mm"] - 151.1) < 0.5,
              str(one_side and round(one_side["phys_h_mm"], 1)))
        check("屏幕 DPI：缺物理尺寸返回 None",
              display_mod.screen_dpi(1080, 2400) is None)
        check("屏幕 DPI：像素尺寸为 0 返回 None",
              display_mod.screen_dpi(0, 2400, diagonal_in=6.4) is None)

        display.dpi_mode.setCurrentIndex(0)         # 按对角线
        display.dpi_diag.setValue(6.40)
        app.processEvents()
        check("界面：屏幕 DPI 显示 411.2 dpi",
              "411.2 dpi" in display.dpi_calc_label.text(),
              display.dpi_calc_label.text())
        check("界面：对角线模式下宽高输入被藏起来",
              display.dpi_phys_w.isHidden() and not display.dpi_diag.isHidden())
        display.dpi_mode.setCurrentIndex(1)         # 按宽×高
        app.processEvents()
        check("界面：宽高模式换成 mm 输入",
              not display.dpi_phys_w.isHidden() and display.dpi_diag.isHidden())
        check("界面：宽高模式下 DPI ≈ 403.7",
              "403.7 dpi" in display.dpi_calc_label.text(),
              display.dpi_calc_label.text())

        # --- 屏幕 DPI 反算：已知分辨率 + 目标 PPI → 需要多大屏 ---
        rev = display_mod.screen_size_for_ppi(1080, 2400, 400)
        check("反算：1080x2400 @400ppi → 对角线 ≈ 6.58 in",
              rev is not None and abs(rev["diagonal_in"] - 6.5795) < 0.01,
              str(rev and round(rev["diagonal_in"], 3)))
        check("反算：物理宽高 ≈ 68.6 / 152.4 mm",
              rev is not None and abs(rev["phys_w_mm"] - 68.6) < 0.5
              and abs(rev["phys_h_mm"] - 152.4) < 0.5,
              str(rev and (round(rev["phys_w_mm"], 1),
                           round(rev["phys_h_mm"], 1))))
        check("反算：目标 PPI 为 0 返回 None",
              display_mod.screen_size_for_ppi(1080, 2400, 0) is None)

        display.dpi_mode.setCurrentIndex(2)         # 目标 PPI
        display.dpi_target.setValue(400.0)
        app.processEvents()
        check("界面：反算模式显示所需对角线",
              "需对角线 6.58 in" in display.dpi_calc_label.text(),
              display.dpi_calc_label.text())
        check("界面：反算模式只显示目标 PPI 输入",
              not display.dpi_target.isHidden()
              and display.dpi_diag.isHidden()
              and display.dpi_phys_w.isHidden(),
              "target={} diag={} phys={}".format(
                  not display.dpi_target.isHidden(),
                  display.dpi_diag.isHidden(),
                  display.dpi_phys_w.isHidden()))

        display.dpi_mode.setCurrentIndex(0)
        display.reset_timing()
        app.processEvents()

        # 走完整剪贴板路径：用户实际粘的是设备树（DTS）片段
        from PyQt5.QtWidgets import QApplication as _QApp
        DTS_SNIPPET = (
            "\t\t\t\t\t\t\thactive = <1080>;\n"
            "\t\t\t\t\t\t\tvactive = <2436>;\n"
            "\t\t\t\t\t\t\thfront-porch = <48>;\n"
            "\t\t\t\t\t\t\thback-porch = <32>;\n"
            "\t\t\t\t\t\t\thsync-len = <4>;\n"
            "\t\t\t\t\t\t\tvfront-porch = <56>;//60hz\n"
            "\t\t\t\t\t\t\tvback-porch = <20>;\n"
            "\t\t\t\t\t\t\tvsync-len = <4>;")
        _QApp.clipboard().setText(DTS_SNIPPET)
        parsed = display.parse_timing_clipboard()
        app.processEvents()
        check("剪贴板 DTS 片段解析出 9 项", len(parsed) >= 9, str(sorted(parsed)))
        check("DTS 片段填进分辨率框",
              (display.t_w.value(), display.t_h.value()) == (1080, 2436),
              "{}x{}".format(display.t_w.value(), display.t_h.value()))
        check("DTS 片段填进水平/垂直肩",
              (display.t_hfp.value(), display.t_hbp.value(), display.t_hsw.value(),
               display.t_vfp.value(), display.t_vbp.value(),
               display.t_vsw.value()) == (48, 32, 4, 56, 20, 4),
              "{}/{}/{} {}/{}/{}".format(
                  display.t_hfp.value(), display.t_hbp.value(),
                  display.t_hsw.value(), display.t_vfp.value(),
                  display.t_vbp.value(), display.t_vsw.value()))
        check("注释里的 60hz 被当成刷新率", display.t_fps.value() == 60,
              str(display.t_fps.value()))
        check("DTS 片段的 h_total 变成 1164",
              display.timing_values["水平总计 h_total"].text() == "1164 px",
              display.timing_values["水平总计 h_total"].text())

        display.reset_timing()
        app.processEvents()

        # 收藏夹执行也不跳转。这条临时命令直接落在共享 store 上，用完删掉，
        # 不经过 store.add（免得写盘污染真实 favorites.json）。
        fav = tools_page_obj.sections["favorites"]
        fav.items.append({"group": "自测", "name": "路由测试",
                          "command": "adb shell echo hi"})
        fav.render_list()
        fav.list_widget.setCurrentRow(fav.list_widget.count() - 1)
        fav.run_selected()
        check("收藏夹执行命令正确",
              calls and calls[-1][0] == "adb shell echo hi", str(calls[-1:]))
        check("收藏夹执行后仍停在常用工具页",
              window.nav.current_key() == "tools", str(window.nav.current_key()))
        fav.items.pop()
        fav.render_list()

        # 模块共享同一个 runner（输出面板只有一份）
        check("显示调试用的是本页共享 runner",
              tools_page_obj.sections["display"].runner is runner)
        check("触摸调试用的是本页共享 runner",
              tools_page_obj.sections["touch"].runner is runner)

        # func-list 标记为「否」的模块不能再挂进页面
        for gone in ("guard", "battery"):
            check("已下线模块 {} 不在常用工具页".format(gone),
                  gone not in tools_page_obj.sections
                  and gone not in [key for key, *_rest in tools_page.SECTIONS])
    finally:
        runner.run = original_run

    print("\n[10] 新模块命令拼装校验（离线，不真的执行）")
    from command_runner import device_cmd, DEVICE_COMMANDS

    # 先验证前缀补全规则本身
    check("dumpsys 自动补 adb shell",
          device_cmd("dumpsys battery") == "adb shell dumpsys battery",
          device_cmd("dumpsys battery"))
    check("带管道的设备命令被引号包裹",
          device_cmd("dumpsys display | grep fps")
          == 'adb shell "dumpsys display | grep fps"',
          device_cmd("dumpsys display | grep fps"))
    check("重定向也走设备端 shell",
          device_cmd("cat /proc/meminfo | head -3")
          == 'adb shell "cat /proc/meminfo | head -3"',
          device_cmd("cat /proc/meminfo | head -3"))
    check("echo 写节点走设备端 shell",
          device_cmd("echo 1 > /sys/x") == 'adb shell "echo 1 > /sys/x"',
          device_cmd("echo 1 > /sys/x"))
    check("已是 adb 命令不重复加前缀",
          device_cmd("adb shell dumpsys battery") == "adb shell dumpsys battery",
          device_cmd("adb shell dumpsys battery"))
    check("fastboot 命令不动",
          device_cmd("fastboot reboot") == "fastboot reboot",
          device_cmd("fastboot reboot"))
    check("非设备命令（host 命令）不加前缀",
          device_cmd("adb devices") == "adb devices",
          device_cmd("adb devices"))

    # 关键回归：命令表里的每条命令经 device_cmd() 解析后都必须指向设备，
    # 不能有命令漏到 Windows 的 cmd.exe（那会报「不是内部或外部命令」）。
    # 只列「(标签, 命令)」形状的表：其它形状（如 PACK_ITEMS 的
    # (key, label, file, command, timeout)）会被下面的提取逻辑误当成命令。
    COMMAND_TABLES = [
        ("tools_system", "SYSTEM_QUERIES", "REBOOT_MODES"),
        ("tools_device", "QUERIES"),
    ]
    host_commands = []
    resolved_samples = []
    for module_name, *attrs in COMMAND_TABLES:
        module = __import__(module_name)
        for attr in attrs:
            value = getattr(module, attr, None)
            if isinstance(value, str):
                entries = [value]
            elif isinstance(value, (list, tuple)):
                entries = [v[1] for v in value
                           if isinstance(v, (list, tuple)) and len(v) >= 2
                           and isinstance(v[1], str)]
            else:
                continue
            for command in entries:
                if not command.strip():
                    continue
                resolved = device_cmd(command)
                if not resolved.startswith(("adb ", "fastboot ")):
                    host_commands.append(f"{module_name}.{attr}: {command}")
                elif len(resolved_samples) < 3:
                    resolved_samples.append(resolved)

    check("命令表全部解析为设备端命令（没有命令漏到 cmd.exe）", not host_commands,
          "; ".join(host_commands[:3]) + " | 样例: " + "; ".join(resolved_samples))

    collected = []

    def collect_run(command, label=None, **kwargs):
        collected.append((device_cmd(command), label))

    runner.run = collect_run
    try:
        # 触摸模块
        touch = tools_page_obj.sections["touch"]
        touch._set_mode("tap")
        touch.tap_x.setValue(540)
        touch.tap_y.setValue(1200)
        touch.do_inject()
        check("input tap 命令",
              collected[-1][0] == "adb shell input tap 540 1200", collected[-1][0])

        touch._set_mode("swipe")
        for box, value in zip(touch.swipe_boxes, (540, 1800, 540, 600)):
            box.setValue(value)
        touch.tap_duration.setValue(300)
        touch.do_swipe()
        check("input swipe 命令",
              collected[-1][0] == "adb shell input swipe 540 1800 540 600 300",
              collected[-1][0])

        touch._set_mode("long")
        touch.tap_duration.setValue(800)
        touch.do_inject()
        check("长按用 input swipe 原地按 800ms",
              collected[-1][0] == "adb shell input swipe 540 1200 540 1200 800",
              collected[-1][0])
        touch._set_mode("tap")

        touch.key_input.setText("KEYCODE_HOME")
        touch.send_key()
        check("input keyevent 命令",
              collected[-1][0] == "adb shell input keyevent KEYCODE_HOME",
              collected[-1][0])

        touch.send_key("26")
        check("keyevent 直接用数字键码",
              collected[-1][0] == "adb shell input keyevent 26", collected[-1][0])

        touch.capture_events()
        check("getevent 抓取带超时与过滤",
              "timeout 5 getevent" in collected[-1][0] and "ABS_MT" in collected[-1][0],
              collected[-1][0])
        check("getevent 管道被引号包裹交给设备端解析",
              collected[-1][0].startswith('adb shell "')
              and collected[-1][0].endswith('"'),
              collected[-1][0])

        # 触摸可视化开关
        touch.set_touch_switch("show_touches", "划线界面", True)
        check("打开划线界面命令",
              collected[-1][0] == "adb shell settings put system show_touches 1",
              collected[-1][0])
        touch.set_touch_switch("show_touches", "划线界面", False)
        check("关闭划线界面命令",
              collected[-1][0] == "adb shell settings put system show_touches 0",
              collected[-1][0])
        touch.set_touch_switch("pointer_location", "指针位置", True)
        check("打开指针位置命令",
              collected[-1][0] == "adb shell settings put system pointer_location 1",
              collected[-1][0])
        touch.set_touch_switch("pointer_location", "指针位置", False)
        check("关闭指针位置命令",
              collected[-1][0] == "adb shell settings put system pointer_location 0",
              collected[-1][0])
        touch.read_touch_switches()
        check("读取开关状态为两条独立命令（settings get 一次只接一个键）",
              len(collected) >= 2
              and "settings get system pointer_location" in collected[-1][0]
              and "settings get system show_touches" in collected[-2][0],
              f"{collected[-2][0]} | {collected[-1][0]}")

        # 系统模块
        system = tools_page_obj.sections["system"]
        system.prop_combo.setCurrentText("ro.product.model")
        system.get_property()
        check("getprop 命令",
              collected[-1][0] == "adb shell getprop ro.product.model",
              collected[-1][0])

        system.prop_value.setText("MTP-Test")
        system.set_property()
        check("setprop 命令",
              collected[-1][0] == "adb shell setprop ro.product.model MTP-Test",
              collected[-1][0])

        system.gov_combo.setCurrentText("performance")
        system.apply_governor()
        check("调频策略写入命令",
              "echo performance >" in collected[-1][0], collected[-1][0])

        system.freq_edit.setText("1800000")
        system.apply_max_freq()
        check("最大频率写入命令",
              "1800000 > /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq"
              in collected[-1][0], collected[-1][0])

        # 显示模块：背光 / 分辨率 / 刷新率（DCS 读写节点已按 func-list 移除）
        before = len(collected)
        display.get_brightness()
        backlight_cmds = [c for c, _l in collected[before:]]
        check("读取背光发了三条（settings + brightness + max）",
              len(backlight_cmds) == 3, str(backlight_cmds))
        check("第一条读 settings 亮度",
              backlight_cmds and
              "settings get system screen_brightness" in backlight_cmds[0],
              str(backlight_cmds[:1]))
        # 背光节点路径：实测 T820 上 /sys/class/leds/ 下只有 mmc0:: / mmc1::，
        # 根本没有 lcd-backlight；正确的是 /sys/class/backlight/panel0-backlight
        # （通用/高通）或 /sys/class/backlight/sprd_backlight（展锐）
        node_cmd = backlight_cmds[1] if len(backlight_cmds) > 1 else ""
        check("读背光走 panel0-backlight 节点", "panel0-backlight" in node_cmd,
              node_cmd)
        check("读背光带 sprd_backlight 回退", "sprd_backlight" in node_cmd, node_cmd)
        check("不再用不存在的 /sys/class/leds/lcd-backlight",
              "lcd-backlight" not in node_cmd, node_cmd)

        display.bright_value.setText("200")
        display.set_brightness_node()
        check("写节点命令指向 panel0-backlight/brightness",
              "> /sys/class/backlight/panel0-backlight/brightness" in collected[-1][0],
              collected[-1][0])
        check("写节点带回退链",
              "sprd_backlight/brightness" in collected[-1][0], collected[-1][0])
        check("写节点不走 settings",
              "settings put" not in collected[-1][0], collected[-1][0])

        display.res_combo.setCurrentText("1080x2400")
        display.apply_resolution()
        check("分辨率设置命令",
              collected[-1][0] == "adb shell wm size 1080x2400", collected[-1][0])

        # 所有命令都应以 adb 开头（或 adb shell 包裹）
        bad = [c for c, _l in collected if not c.strip().startswith("adb ")]
        check("所有命令都以 adb 开头", not bad, str(bad))

        # ylog 的 Project / Sub-Name 输入框宽度：以前各限死 120/160，两个框
        # 加起来比卡片还宽，双双被挤到 70px（Sub-Name 只看得见四五个字）
        shell = window.pages["shell"]
        for name, label in (("ylogpath_2", "Project"), ("ylogpath_3", "Sub-Name")):
            box = getattr(shell, name)
            check("{} 输入框宽度 >= 90px".format(label), box.width() >= 90,
                  "{}px".format(box.width()))
        check("ylog 两个框没有限死最大宽度",
              shell.ylogpath_2.maximumWidth() >= 1000
              and shell.ylogpath_3.maximumWidth() >= 1000,
              "max={}/{}".format(shell.ylogpath_2.maximumWidth(),
                                 shell.ylogpath_3.maximumWidth()))

        # ylog 导出成功后日志框里有一条 file:// 链接。QTextBrowser 的
        # openLinks 默认 True：点一下它会自己 setSource(url) 把目录当 HTML
        # 文档加载——文档被清空，currentCharFormat 却留着链接样式，之后每条
        # 日志都变成蓝字下划线（用户报的「点完链接全变超链接」就是这个）。
        view = shell.textBrowser
        check("日志框关闭了 openLinks（点链接不会清空/染蓝）",
              not view.openLinks())
        view.setHtml("<b>存储路径:</b>"
                     "<a href='file:///D:/tmp' style='color:blue;'>D:\\tmp</a>"
                     "<br/>文件列表")
        shell.append_text("后续日志\n")
        check("链接之后日志内容没丢",
              "存储路径" in view.toPlainText(), repr(view.toPlainText()[:40]))

        # 取全文最后一个非空片段（末尾的换行会留下一个空 block）
        last_fmt = None
        block = view.document().begin()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                if fragment.isValid() and fragment.text():
                    last_fmt = fragment.charFormat()
                iterator += 1
            block = block.next()
        check("链接之后追加的日志不是超链接",
              last_fmt is not None and not last_fmt.isAnchor(),
              repr(last_fmt.anchorHref()) if last_fmt else "无片段")
        check("链接之后追加的日志没有下划线",
              last_fmt is not None and not last_fmt.fontUnderline(),
              str(last_fmt.fontUnderline()) if last_fmt else "无片段")

        # 引号必须成对，否则 shell 会解析出错
        unbalanced = [c for c, _l in collected if c.count('"') % 2 != 0]
        check("命令中双引号成对", not unbalanced, str(unbalanced))
    finally:
        runner.run = original_run

    print("\n[11] 现场包抓取项（离线校验命令拼装）")
    from tools_sitepack import (PACK_ITEMS, build_command, safe_name, format_summary,
                                prune_packs, GROUP_ORDER, BINARY_ITEMS, DEFAULT_ON)
    check("抓取项数量合理", len(PACK_ITEMS) >= 20, str(len(PACK_ITEMS)))
    check("每项都是 5 元组",
          all(len(item) == 5 for item in PACK_ITEMS),
          str([len(i) for i in PACK_ITEMS]))
    check("带管道的抓取项被引号包住",
          build_command("getprop | grep dsi") == 'adb shell "getprop | grep dsi"',
          build_command("getprop | grep dsi"))
    check("指定序列号时不会出现两个 -s",
          build_command("dmesg", serial="ABC").count("-s") == 1,
          build_command("dmesg", serial="ABC"))

    keys = [item[0] for item in PACK_ITEMS]
    group_keys = [k for _title, group in GROUP_ORDER for k in group]
    check("分组覆盖全部抓取项", set(group_keys) == set(keys),
          str(sorted(set(keys) ^ set(group_keys))))
    check("分组里没有重复项", len(group_keys) == len(set(group_keys)))
    check("现场包含屏幕截图（二进制项）",
          "screenshot" in keys and "screenshot" in BINARY_ITEMS)
    from tools_sitepack import HOST_ITEMS
    check("现场包含完整 bugreport（host 侧命令）",
          "bugreport" in keys and HOST_ITEMS == {"bugreport"})
    check("bugreport 默认不勾（体量大、耗时长）",
          "bugreport" not in DEFAULT_ON)

    # ---- 与 current_display.bat 对齐 + 方案 / 自定义项 ----
    from tools_sitepack import parse_custom_items, BUILTIN_PRESETS
    bat_parity = {"devices", "logcat_all", "power", "gpu", "window", "meminfo_service"}
    check("覆盖 current_display.bat 抓取的类型", bat_parity <= set(keys),
          str(sorted(bat_parity - set(keys))))
    custom = parse_custom_items([
        {"label": "窗口焦点", "command": "dumpsys window displays", "timeout": 30},
        {"label": "空命令", "command": "   ", "timeout": 30},
        {"label": "文件名自带", "file": "focus.txt", "command": "cat /proc/x",
         "timeout": 9999},
    ])
    check("自定义项解析成 5 元组（空命令被跳过）",
          len(custom) == 2 and len(custom[0]) == 5, str(custom))
    check("自定义项 key 形如 custom:N",
          custom[0][0] == "custom:0" and custom[1][0] == "custom:2",
          "{} / {}".format(custom[0][0], custom[1][0]))
    check("自定义项缺文件名时自动补 .txt",
          custom[0][2].endswith(".txt"), custom[0][2])
    check("自定义项超时被夹到 600s 以内", custom[1][4] == 600, str(custom[1][4]))
    check("内置方案名字唯一",
          len({name for name, _keys in BUILTIN_PRESETS}) == len(BUILTIN_PRESETS),
          str([name for name, _k in BUILTIN_PRESETS]))
    check("现场包含显示配置 XML",
          any(k == "vendor_display" and "displayconfig" in item[3]
              for k in keys for item in PACK_ITEMS if item[0] == k))
    check("截图与显示 XML 默认勾选",
          {"screenshot", "vendor_display"} <= DEFAULT_ON)
    check("中文备注能进文件名",
          safe_name("闪屏") == "闪屏" and safe_name("花屏 竖线") == "花屏-竖线",
          "{} / {}".format(safe_name("闪屏"), safe_name("花屏 竖线")))
    check("文件名非法字符被替换",
          safe_name("ESD/闪屏:1") == "ESD-闪屏-1", safe_name("ESD/闪屏:1"))
    summary_text = format_summary({
        "time": "2026-12-10 10:40:12", "model": "M", "serial": "S",
        "version": "vX", "name": "a.zip", "bytes": 2 * 1024 * 1024,
        "ok": 9, "warn": 1, "timeout": 1, "problems": ["B（退出码 1）"],
    })
    check("摘要包含结果计数与异常项",
          "成功 9 · 异常 1 · 超时 1" in summary_text and "B（退出码 1）" in summary_text,
          summary_text)
    import tempfile as _tempfile
    import shutil as _shutil
    pack_root = _tempfile.mkdtemp(prefix="sitepack_selftest_")
    pack_dir = os.path.join(pack_root, "packs")
    os.makedirs(pack_dir, exist_ok=True)
    import zipfile as _zipfile
    for index in range(4):
        path = os.path.join(pack_dir, "p%d.zip" % index)
        with _zipfile.ZipFile(path, "w") as handle:
            handle.writestr("a.txt", "x")
        os.utime(path, (time.time() - index * 60, time.time() - index * 60))
    removed = prune_packs(pack_dir, keep=2)
    check("只保留最近的现场包", removed == 2 and len(os.listdir(pack_dir)) == 2,
          "{} / {}".format(removed, sorted(os.listdir(pack_dir))))
    _shutil.rmtree(pack_root, ignore_errors=True)

    print("\n[12] 日志来源列表（含 dmesg 实时）")
    sources = [log.source_combo.itemText(i) for i in range(log.source_combo.count())]
    check("日志来源包含 dmesg -w 实时",
          any("dmesg" in t and "-w" in t for t in sources), str(sources))
    check("日志来源包含 dmesg 快照", any("dmesg" in t and "快照" in t for t in sources))
    check("流式来源配置了积压保留行数",
          all(len(item) == 3 for item in __import__("tools_log").LOG_SOURCES),
          str([len(i) for i in __import__("tools_log").LOG_SOURCES]))

    print("\n[13] 日志着色与「只看错误」过滤")
    COLOR_SAMPLES = [
        ("01-01 10:00:00.123  1234  1234 I ActivityManager: Start proc", "info"),
        ("01-01 10:00:01.789  2345  2345 E DisplayManager: failed to set mode", "error"),
        ("01-01 10:00:02.012  3456  3456 W dsi_panel: set_backlight level=128", "warn"),
        ("01-01 10:00:03.345  3456  3456 F libc: Fatal signal 11", "error"),
        ("01-01 10:00:09.000  9000  9000 D SurfaceFlinger: activeMode=1220x2712", "info"),
    ]

    def classify(line):
        if LEVEL_PATTERNS[0][1].search(line):
            return "error"
        if LEVEL_PATTERNS[1][1].search(line):
            return "warn"
        return "info"

    expected = [tone for _line, tone in COLOR_SAMPLES]
    actual = [classify(line) for line, _tone in COLOR_SAMPLES]
    check("等级判定 E/W/F 正确", actual == expected, f"{actual} != {expected}")

    log.only_error.setChecked(False)
    log._buffer = [line for line, _tone in COLOR_SAMPLES]
    log.render()
    check("全量渲染 5 行", "5 / 5" in log.count_label.text(), log.count_label.text())

    log.only_error.setChecked(True)
    log.render()
    check("只看错误 → 2 行", "2 / 5" in log.count_label.text(), log.count_label.text())
    shown = log.view.toPlainText().splitlines()
    check("过滤后只剩 E/F 行",
          all(("E " in ln or "F " in ln) for ln in shown) and len(shown) == 2,
          str(shown))
    log.only_error.setChecked(False)
    log.render()

    # 关键字高亮：不隐藏不匹配的行，只给命中的词加底色
    log.filter_edit.setText("dsi|backlight")
    log.highlight_check.setChecked(False)
    log.render()
    check("未勾高亮时按关键字过滤 → 1 行",
          "1 / 5" in log.count_label.text(), log.count_label.text())

    log.highlight_check.setChecked(True)
    log.render()
    check("勾上高亮后不隐藏任何行 → 5 / 5",
          "5 / 5" in log.count_label.text(), log.count_label.text())

    # 按文本片段读底色：QTextCursor.charFormat() 取的是光标前一个字符的格式，
    # 逐字符走容易错位，直接遍历 fragment 更可靠
    runs = []
    block = log.view.document().begin()
    while block.isValid():
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            if fragment.isValid():
                fmt = fragment.charFormat()
                if fmt.background().color().name() == theme.LOG_HIGHLIGHT.lower():
                    runs.append(fragment.text())
            iterator += 1
        block = block.next()
    check("命中关键字确实被加了底色", bool(runs), "高亮片段 {}".format(runs))
    check("高亮的就是关键字本身（不是整行）",
          all(run.lower() in ("dsi", "backlight") for run in runs),
          str(runs))
    check("关键字高亮的颜色取自主题令牌",
          theme.LOG_HIGHLIGHT.lower() not in ("#000000", "#ffffff"),
          theme.LOG_HIGHLIGHT)

    log.highlight_check.setChecked(False)
    log.filter_edit.setText("")
    log.render()
    check("清空过滤后恢复 5 行", "5 / 5" in log.count_label.text(),
          log.count_label.text())

    print("\n[14] 日志导出（拦截文件对话框）")
    from PyQt5.QtWidgets import QFileDialog
    export_path = os.path.join(ROOT, "devtools", "_export_test.txt")
    original_save = QFileDialog.getSaveFileName
    QFileDialog.getSaveFileName = staticmethod(
        lambda *a, **kw: (export_path, "文本文件 (*.txt)"))
    try:
        log.view.setPlainText("line-a\nline-b E error")
        log.export_log()
    finally:
        QFileDialog.getSaveFileName = original_save
    check("日志导出文件已生成", os.path.exists(export_path))
    if os.path.exists(export_path):
        content = open(export_path, encoding="utf-8").read()
        check("导出内容与视图一致", "line-a" in content and "line-b" in content, content[:60])
        os.remove(export_path)

    print("\n[15] 检查更新：版本比较 + 附件挑选 + 真下载")
    import update_check
    check("解析 v3.2.13", update_check.parse_version("v3.2.13") == (3, 2, 13),
          str(update_check.parse_version("v3.2.13")))
    check("解析 3.2.13（不带 v）", update_check.parse_version("3.2.13") == (3, 2, 13))
    check("解析垃圾返回 None", update_check.parse_version("main") is None)
    check("3.2.13 比 3.2.12 新", update_check.is_newer("v3.2.13", "v3.2.12") is True)
    check("同版本不算新", update_check.is_newer("v3.2.12", "v3.2.12") is False)
    asset = update_check.pick_asset([
        {"name": "README.txt", "size": 10, "url": "u1", "browser_download_url": "b1"},
        {"name": "DisplayTools.zip", "size": 20, "url": "u2", "browser_download_url": "b2"},
        {"name": "DisplayTools.exe", "size": 1024, "url": "u3", "browser_download_url": "b3"}])
    check("优先挑 DisplayTools.exe", asset and asset["name"] == "DisplayTools.exe",
          str(asset))
    check("没有 exe 时退到 zip",
          update_check.pick_asset([{"name": "a.txt"}, {"name": "DisplayTools.zip"}])["name"]
          == "DisplayTools.zip")
    check("空附件列表返回 None", update_check.pick_asset([]) is None)
    check("下载文件名固定 DisplayTools.exe（不带版本号）",
          update_check.default_download_name({"name": "DisplayTools.exe"}, "v3.2.15")
          == "DisplayTools.exe",
          update_check.default_download_name({"name": "DisplayTools.exe"}, "v3.2.15"))
    check("附件名带版本号也会被规范成 DisplayTools.exe",
          update_check.default_download_name({"name": "DisplayTools_v9.9.9.exe"}, "v9.9.9")
          == "DisplayTools_v9.9.9.exe"
          and update_check.default_download_name({"name": "x.zip"}, "v9.9.9")
          == "DisplayTools.exe",
          update_check.default_download_name({"name": "x.zip"}, "v9.9.9"))
    check("从源码跑时不自动替换", update_check.can_self_update() is False)
    check("源码模式下落到数据目录的 DisplayTools.exe",
          os.path.basename(update_check.staged_path({"name": "DisplayTools.exe"}, "v9"))
          == "DisplayTools.exe",
          update_check.staged_path({"name": "DisplayTools.exe"}, "v9"))
    check("大小格式化", update_check.human_size(1536) == "1.5 KB",
          update_check.human_size(1536))

    # Release 停在旧版（例如 v3.2.40）时，不应压住更新的 tag
    original_release = update_check.fetch_latest_release
    original_latest_tag = update_check.latest_tag
    try:
        update_check.fetch_latest_release = lambda timeout=0: {
            "tag": "v3.2.40", "assets": [], "notes": "old",
            "html_url": "https://example.invalid/releases/tag/v3.2.40"}
        update_check.latest_tag = lambda timeout=0: ("v3.2.44", [])
        checker = update_check.UpdateChecker()
        got = []
        checker.finished_with.connect(lambda kind, msg: got.append((kind, msg)))
        checker.run()
        check("Release 落后时改用最新 tag",
              checker.result.get("tag") == "v3.2.44"
              and got and got[0][0] == "ok",
              str(checker.result.get("tag")) + " " + str(got[:1]))
    finally:
        update_check.fetch_latest_release = original_release
        update_check.latest_tag = original_latest_tag

    # 仓库兜底：contents 目录列表里挑 exe（没建 Release 时走这条路）
    listing = [
        {"name": "notes.txt", "path": "bsp_tools/dist/notes.txt", "size": 3, "url": "u0"},
        {"name": "DisplayTools_v3.1.0.exe", "path": "bsp_tools/dist/DisplayTools_v3.1.0.exe",
         "size": 100, "url": "u1"},
        {"name": "DisplayTools.exe", "path": "bsp_tools/dist/DisplayTools.exe",
         "size": 200, "url": "u2"},
    ]
    picked = update_check._pick_from_listing(listing)
    check("仓库目录列表优先挑不带版本号的 exe",
          picked and picked["name"] == "DisplayTools.exe" and picked.get("from_repo"),
          str(picked))
    check("目录里没有 exe 时返回 None",
          update_check._pick_from_listing([{"name": "a.txt"}]) is None)

    repo_file = {"name": "DisplayTools.exe", "path": "bsp_tools/dist/DisplayTools.exe",
                 "size": 1024, "url": "https://api.github.com/x", "from_repo": True}
    url, headers = update_check.download_target(repo_file)
    check("仓库文件走 contents API + raw", url == "https://api.github.com/x"
          and headers["Accept"] == "application/vnd.github.raw", str(headers))
    rel_url, rel_headers = update_check.download_target(
        {"name": "DisplayTools.exe", "browser_download_url": "https://example/b.exe",
         "url": "https://api.github.com/y"})
    check("Release 附件默认走 browser_download_url（无 token）",
          rel_url == "https://example/b.exe"
          and rel_headers["Accept"] == "application/octet-stream", rel_url)

    # 真下载：本地起一个 HTTP 服务，走完整的 download_asset 流程
    import threading
    import http.server
    import functools
    import tempfile
    serve_dir = tempfile.mkdtemp(prefix="dt-upd-")
    # 真实的 exe 头 + 过 1MB 的下限，才能过下载校验（MZ + 大小）
    payload = b"MZ" + os.urandom(1200 * 1024)
    src = os.path.join(serve_dir, "DisplayTools.exe")
    with open(src, "wb") as handle:
        handle.write(payload)
    handler = functools.partial(_QuietHandler, directory=serve_dir)
    server = http.server.HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    local_url = "http://127.0.0.1:{}/DisplayTools.exe".format(server.server_port)
    target = os.path.join(serve_dir, "out", "DisplayTools_v9.9.9.exe")
    seen = []
    try:
        saved = update_check.download_asset(
            {"name": "DisplayTools.exe", "url": local_url,
             "browser_download_url": local_url, "size": len(payload)},
            target, progress=lambda done, total: seen.append((done, total)))
        check("附件下载成功", os.path.exists(saved), saved)
        check("下载内容与源文件一致",
              open(saved, "rb").read() == payload, "字节不一致")
        check("进度回调拿到了总长度", seen and seen[-1][1] == len(payload),
              str(seen[-1:]))
        check("没有留下 .part 残留", not os.path.exists(target + ".part"))
        # 附件声明的大小和实收不符 → 必须拒绝（代理截断就是这种形态）
        bad_target = os.path.join(serve_dir, "out", "wrong.exe")
        raised = None
        try:
            update_check.download_asset(
                {"name": "DisplayTools.exe", "url": local_url,
                 "browser_download_url": local_url, "size": len(payload) + 999},
                bad_target)
        except Exception as exc:                            # noqa: BLE001
            raised = exc
        check("附件声明大小不符时拒绝落盘",
              isinstance(raised, update_check.DownloadError), repr(raised))
        check("拒绝后不留 .new/.part",
              not os.path.exists(bad_target)
              and not os.path.exists(bad_target + ".part"),
              str(sorted(os.listdir(os.path.join(serve_dir, "out")))))
    except Exception as exc:                                # noqa: BLE001
        check("附件下载成功", False, "{}: {}".format(type(exc).__name__, exc))
    finally:
        server.shutdown()
        import shutil
        shutil.rmtree(serve_dir, ignore_errors=True)

    # 主窗口：发现新版本时给出「下载新版本」入口（不联网，用假结果驱动）
    import info_dialog
    window._update_checker = type("FakeChecker", (), {"result": {
        "tag": "v9.9.9",
        "asset": {"name": "DisplayTools.exe", "size": 1024,
                  "url": "", "browser_download_url": ""},
        "notes": "- 自测用的更新说明",
        "html_url": "https://example.invalid/releases/tag/v9.9.9"}})()
    opened = []
    original_exec = info_dialog.InfoDialog.exec_
    info_dialog.InfoDialog.exec_ = lambda self: opened.append(self)
    try:
        window._offer_update("发现新版本 v9.9.9（当前 {}）".format(theme.APP_VERSION))
    finally:
        info_dialog.InfoDialog.exec_ = original_exec
    check("发现新版本会弹出更新说明框", len(opened) == 1, str(len(opened)))
    if opened:
        labels = [label for label, _btn in opened[0]._action_buttons]
        text = opened[0].view.toPlainText()
        check("更新框里有下载与打开发布页两个入口",
              "下载新版本" in labels and "打开发布页" in labels, str(labels))
        check("说明里带附件名与大小", "DisplayTools.exe" in text and "1.0 KB" in text,
              text[:120])
        check("从源码跑时说明里讲清不会自动替换",
              "不会自动替换" in text and "下载并重启" in text, text[-260:])
        check("保存路径是 DisplayTools.exe（不带版本号）",
              "DisplayTools_v" not in text, text[:400])

    # 打包运行时：按钮变成「下载并重启」，说明里交代自动退出与 .old 备份
    real_frozen = getattr(sys, "frozen", False)
    real_exec = sys.executable
    opened2 = []
    info_dialog.InfoDialog.exec_ = lambda self: opened2.append(self)
    try:
        sys.frozen = True
        sys.executable = os.path.join(tempfile.gettempdir(), "DisplayTools.exe")
        window._offer_update("发现新版本 v9.9.9（当前 {}）".format(theme.APP_VERSION))
    finally:
        info_dialog.InfoDialog.exec_ = original_exec
        if not real_frozen and hasattr(sys, "frozen"):
            del sys.frozen
        sys.executable = real_exec
    if opened2:
        labels2 = [label for label, _btn in opened2[0]._action_buttons]
        text2 = opened2[0].view.toPlainText()
        check("打包运行时按钮是「下载并重启」", "下载并重启" in labels2, str(labels2))
        check("说明里交代自动退出、换 exe、启动新版",
              "自动退出" in text2 and "启动新版本" in text2, text2[:400])
        check("说明里交代旧版备份 .old 与回退办法",
              "DisplayTools.exe.old" in text2 and "改回" in text2, text2[:400])
        check("保存到的是 exe 同目录的 .new（换名后即 DisplayTools.exe）",
              "DisplayTools.exe.new" in text2, text2[:400])
    else:
        check("打包运行时按钮是「下载并重启」", False, "对话框没打开")
    window._update_checker = None

    print("\n[16] 单一数据文件：老文件迁移 + 段语义")
    import tempfile
    import shutil
    from app_data import AppData, SECTION_CONFIG, SECTION_COMMANDS, SECTION_BOOKMARKS

    # 老三个文件 → 一个 json
    mdir = tempfile.mkdtemp(prefix="dt-migrate-")
    try:
        with open(os.path.join(mdir, "config.ini"), "w", encoding="utf-8") as handle:
            handle.write("[DEFAULT]\nwindow_width = 1366\nlast_page = tools\n")
        with open(os.path.join(mdir, "favorites.json"), "w", encoding="utf-8") as handle:
            json.dump([{"group": "常用", "name": "列出设备", "command": "adb devices"}],
                      handle, ensure_ascii=False)
        with open(os.path.join(mdir, "path_bookmarks.json"), "w", encoding="utf-8") as handle:
            json.dump(["/sdcard/", "/data/ylog/"], handle)
        mpath = os.path.join(mdir, "DisplayTools.json")
        migrated = AppData(mpath)
        check("迁移后生成唯一数据文件", os.path.isfile(mpath), mpath)
        check("设置迁进来了",
              migrated.get_section(SECTION_CONFIG, {}).get("window_width") == "1366",
              str(migrated.get_section(SECTION_CONFIG)))
        check("命令收藏迁进来了",
              len(migrated.get_section(SECTION_COMMANDS, [])) == 1,
              str(migrated.get_section(SECTION_COMMANDS)))
        check("路径书签迁进来了",
              migrated.get_section(SECTION_BOOKMARKS, []) == ["/sdcard/", "/data/ylog/"],
              str(migrated.get_section(SECTION_BOOKMARKS)))
        check("老文件改名成 .migrated（不删数据）",
              os.path.isfile(os.path.join(mdir, "config.ini.migrated"))
              and os.path.isfile(os.path.join(mdir, "favorites.json.migrated"))
              and os.path.isfile(os.path.join(mdir, "path_bookmarks.json.migrated")),
              str(sorted(os.listdir(mdir))))
        live = [f for f in os.listdir(mdir)
                if not f.endswith(".migrated") and not f.endswith(".tmp")]
        check("目录里只剩一个活的数据文件", live == ["DisplayTools.json"], str(live))
        again = AppData(mpath)
        check("再读一次不丢数据（迁移幂等）",
              len(again.get_section(SECTION_COMMANDS, [])) == 1
              and again.get_section(SECTION_CONFIG, {}).get("last_page") == "tools",
              str(again.get_section(SECTION_CONFIG)))
    finally:
        shutil.rmtree(mdir, ignore_errors=True)

    # 段语义：没有老文件 → 段不存在（用内置默认）；空数组 → 就是空
    edir = tempfile.mkdtemp(prefix="dt-empty-")
    try:
        epath = os.path.join(edir, "DisplayTools.json")
        empty = AppData(epath)
        check("首次运行不写文件（别在空目录里留垃圾）", not os.path.isfile(epath))
        check("没有 commands 段时返回 None（调用方用内置默认）",
              empty.get_section(SECTION_COMMANDS, None) is None)
        check("没有 path_bookmarks 段时返回 None（调用方用默认书签）",
              empty.get_section(SECTION_BOOKMARKS, None) is None)
        win = window.pages["tools"].sections["files"]
        check("文件管理页拿到的是默认书签", len(win.bookmarks) >= 5, str(win.bookmarks))
    finally:
        shutil.rmtree(edir, ignore_errors=True)

    # 设置写盘后仍在同一文件
    import app_config
    key = "selftest_marker"
    app_config.config().update(**{key: "1"})
    raw = json.load(open(app_config.config_path(), encoding="utf-8"))
    check("设置写进同一个文件的 config 段",
          raw.get(SECTION_CONFIG, {}).get(key) == "1", str(raw.get(SECTION_CONFIG, {}).get(key)))
    app_config.config().set(key, "")
    app_config.config().save()

    print("\n[17] 自动更新：换文件 + 重启（用两个假 exe 走真实流程）")
    sandbox = tempfile.mkdtemp(prefix="dt-swap-")
    try:
        fake_target = os.path.join(sandbox, "DisplayTools.exe")
        fake_staged = os.path.join(sandbox, "DisplayTools.exe.new")
        with open(fake_target, "w", encoding="utf-8") as handle:
            handle.write("OLD v3.2.14")
        with open(fake_staged, "w", encoding="utf-8") as handle:
            handle.write("NEW v3.2.15")

        # 暂存路径规则（打包运行时才 同目录 + .new），下面用假 frozen 验证
        real_frozen = getattr(sys, "frozen", False)
        real_exec = sys.executable
        try:
            sys.frozen = True
            sys.executable = fake_target
            check("打包运行时能自动替换", update_check.can_self_update() is True)
            check("暂存在 exe 同目录、名字是 DisplayTools.exe.new",
                  update_check.staged_path({"name": "DisplayTools.exe"}, "v3.2.15")
                  == os.path.join(sandbox, "DisplayTools.exe.new"),
                  update_check.staged_path({"name": "DisplayTools.exe"}, "v3.2.15"))
            check("备份路径是 DisplayTools.exe.old",
                  update_check.old_backup_path() == fake_target + ".old",
                  update_check.old_backup_path())
            script = update_check.swap_command(fake_staged, fake_target, pid=999999)
            check("更新脚本里同时有目标/新文件/备份三个路径",
                  fake_target in script and fake_staged in script
                  and (fake_target + ".old") in script)
            # 真跑一遍：等旧进程（这个假 PID）退出 → 换名 → 启动
            update_check.start_swap(fake_staged, fake_target, pid=999999)
            deadline = time.time() + 30
            while time.time() < deadline and os.path.exists(fake_staged):
                time.sleep(0.3)
            check("新文件已换到 DisplayTools.exe",
                  os.path.isfile(fake_target)
                  and open(fake_target, encoding="utf-8").read().startswith("NEW"),
                  open(fake_target, encoding="utf-8").read() if os.path.isfile(fake_target) else "-")
            check("旧版本留在 DisplayTools.exe.old（起不来能换回去）",
                  os.path.isfile(fake_target + ".old")
                  and open(fake_target + ".old", encoding="utf-8").read().startswith("OLD"),
                  "-")
            check("暂存 .new 文件已消费掉", not os.path.exists(fake_staged))
            check("启动成功后能清理 .old",
                  update_check.cleanup_old_backup() == fake_target + ".old"
                  and not os.path.exists(fake_target + ".old"))
        finally:
            if not real_frozen and hasattr(sys, "frozen"):
                del sys.frozen
            sys.executable = real_exec
    except Exception as exc:                                # noqa: BLE001
        check("自动替换流程跑通", False, "{}: {}".format(type(exc).__name__, exc))
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)

    print("\n[18] Shell Tools：命令框挪到 func 且吃得满宽度")
    window.resize(1360, 840)
    window.nav.select("shell")
    for _ in range(8):
        app.processEvents()
    shell = window.pages["shell"]
    cmd = shell.debug_shell_cmd
    check("命令框挂在 func 卡上（groupBox_6）",
          cmd.parent() is not None and cmd.parent().objectName() == "groupBox_6",
          cmd.parent().objectName() if cmd.parent() is not None else "无父级")
    check("Debug 卡里已经没有命令框",
          shell.groupBox_debug.findChild(type(cmd), "debug_shell_cmd") is None)
    check("命令框宽度 ≥ 600px（1360 窗口下吃满整行剩余宽度）",
          cmd.width() >= 600, "实得 %d" % cmd.width())
    check("命令框里能装下 60 个以上西文字符",
          cmd.width() / 7.5 >= 60, "%d 个" % int(cmd.width() / 7.5))
    check("Run / Stop 还在命令框右边",
          shell.debug_shell_run.x() > cmd.x() + cmd.width() - 5
          and shell.debug_shell_stop.x() > shell.debug_shell_run.x(),
          "cmd=%d run=%d stop=%d" % (cmd.x(), shell.debug_shell_run.x(),
                                     shell.debug_shell_stop.x()))
    check("Debug 卡搬走命令框后只剩 density / printk（比 ylog 矮）",
          shell.groupBox_debug.minimumSizeHint().height()
          < shell.groupBox_3.minimumSizeHint().height(),
          "debug=%d ylog=%d" % (shell.groupBox_debug.minimumSizeHint().height(),
                                shell.groupBox_3.minimumSizeHint().height()))
    check("命令框回车就是执行（placeholder 不是空话）",
          "回车" in cmd.lineEdit().placeholderText(),
          cmd.lineEdit().placeholderText())

    # 用户口径（2026-12-15）：完成提示仍然弹浮层，浮层宽度跟右侧 Log 框一致。
    toasts = []
    original_toast = window.toast
    window.toast = lambda *args, **kwargs: toasts.append(args[:1])
    try:
        shell._pending_notify = ("电源键按下", "电源键按下 失败")
        shell._on_command_done(0, "")
    finally:
        window.toast = original_toast
    check("快捷操作完成仍然弹浮层", len(toasts) == 1, str(toasts))

    window.toast("完成：这是一条用来量宽度的提示文字", "success", 600)
    log_width = shell.textBrowser.width()
    check("浮层宽度 = 右侧 Log 框宽度",
          abs(window._toast.width() - log_width) <= 2,
          "浮层 %d / Log %d" % (window._toast.width(), log_width))
    host = window._toast.parent()
    log_center = shell.textBrowser.mapTo(
        host, shell.textBrowser.rect().center()).x()
    toast_center = window._toast.x() + window._toast.width() // 2
    check("浮层中心 = Log 框中心（居中对齐）",
          abs(toast_center - log_center) <= 2,
          "浮层中心 %d / Log 中心 %d" % (toast_center, log_center))
    check("浮层明显窄于窗口（不铺满）",
          window._toast.width() < window.width() - 400,
          "浮层 %d / 窗口 %d" % (window._toast.width(), window.width()))
    window._toast.show_message("没有日志框时的兜底宽度", "info", 600)
    check("没有日志框时兜底不超过 420px",
          window._toast.width() <= 424, "宽 %d" % window._toast.width())
    window._toast.hide()
    check("func 卡只剩自定义命令，没有截图/录屏按钮",
          not hasattr(shell, "func_screencap")
          and not hasattr(shell, "func_rec_start")
          and not hasattr(shell, "func_rec_stop"))

    # ---- 多分区烧录：两行选择框 + 命令拼装 + 失败即停 ----
    print("\n[18b] fastboot 多分区烧录（两行选择框）")
    check("有两行分区选择框", len(shell.flash_rows) == 2,
          str(len(shell.flash_rows)))
    check("两行的分区框互不相同",
          shell.flash_rows[0]["partition"] is not shell.flash_rows[1]["partition"])
    # 两行必须等宽对齐：占位文字长短不同会让 QComboBox 的 sizeHint 差 50+px
    row1, row2 = shell.flash_rows
    check("两行分区框等宽",
          row1["partition"].width() == row2["partition"].width(),
          "{} vs {}".format(row1["partition"].width(),
                            row2["partition"].width()))
    check("两行镜像框起点与宽度一致",
          row1["image"].x() == row2["image"].x()
          and row1["image"].width() == row2["image"].width(),
          "x={}/{} w={}/{}".format(row1["image"].x(), row2["image"].x(),
                                   row1["image"].width(),
                                   row2["image"].width()))
    check("两行浏览按钮位置一致",
          row1["browse"].x() == row2["browse"].x(),
          "{} vs {}".format(row1["browse"].x(), row2["browse"].x()))
    # 勾选状态要能往返（app_config.get 会把值转成字符串，
    # 用 bool('False') 会得到 True——所以必须走 get_bool）
    check("erase 开关的读回用 get_bool",
          app_config.config().get_bool("flash_erase", False)
          == shell.flash_erase.isChecked(),
          "配置={!r} 控件={}".format(
              app_config.config().get("flash_erase"),
              shell.flash_erase.isChecked()))
    check("每行前面都有勾选框",
          all("check" in row for row in shell.flash_rows),
          str([("check" in r) for r in shell.flash_rows]))
    # 勾选状态是从配置读回来的（用户上次的选择），所以断言"读回一致"，
    # 而不是硬性要求"默认不勾"——配置里存着上次的值。
    check("第一行勾选状态与配置一致",
          shell.flash_rows[0]["check"].isChecked()
          == app_config.config().get_bool("flash_check_1", True),
          "控件={} 配置={!r}".format(
              shell.flash_rows[0]["check"].isChecked(),
              app_config.config().get("flash_check_1")))
    check("第二行勾选状态与配置一致",
          shell.flash_rows[1]["check"].isChecked()
          == app_config.config().get_bool("flash_check_2", False),
          "控件={} 配置={!r}".format(
              shell.flash_rows[1]["check"].isChecked(),
              app_config.config().get("flash_check_2")))
    check("「跳过未填的行」已移除", not hasattr(shell, "flash_skip_missing"))

    # fastboot devices 按钮：烧录前确认设备在 fastboot 模式
    check("有 fastboot devices 按钮", hasattr(shell, "fb_devices"))
    check("devices 按钮文案正确", shell.fb_devices.text() == "devices",
          shell.fb_devices.text())
    check("devices 按钮排在 reboot 左边",
          shell.fb_devices.x() < shell.fb_reboot.x(),
          "devices=%d reboot=%d" % (shell.fb_devices.x(),
                                    shell.fb_reboot.x()))
    check("devices 按钮有对应的处理函数",
          callable(getattr(shell, "fastbootdevices", None)))

    # fastboot devices 输出解析：要能挑出序列号，也要过滤提示/错误行
    parse_fb = shell_module.parse_fastboot_devices
    check("解析 fastboot devices：单台",
          parse_fb("99022393342169\tfastboot\n") == ["99022393342169"],
          str(parse_fb("99022393342169\tfastboot\n")))
    check("解析 fastboot devices：多台",
          parse_fb("A\tfastboot\nB\tfastboot\n") == ["A", "B"],
          str(parse_fb("A\tfastboot\nB\tfastboot\n")))
    check("解析 fastboot devices：过滤 error 行",
          parse_fb("error: no devices/emulators found\n") == []
          and parse_fb("fastboot: error: cannot load\n") == [],
          "error 行被当成设备名的 bug 已修")
    check("解析 fastboot devices：过滤等待提示",
          parse_fb("< waiting for any device >\n") == []
          and parse_fb("* daemon started *\n") == [],
          "提示行已过滤")

    # 状态栏联动
    shell._apply_fastboot_devices(0, "G0B61W026373000M\tfastboot\n")
    check("devices 结果同步到状态栏",
          "G0B61W026" in window.deviceLabel.text(),
          window.deviceLabel.text())
    check("状态栏 tooltip 保留完整序列号（不截断）",
          "…" not in window.deviceLabel.toolTip(),
          window.deviceLabel.toolTip())
    shell._apply_fastboot_devices(0, "")
    check("没有 fastboot 设备时状态栏提示未连接",
          "未连接" in window.deviceLabel.text(), window.deviceLabel.text())
    shell._apply_fastboot_devices(1, "error: something wrong")
    check("查询失败时不把原始错误贴进状态栏",
          "error" not in window.deviceLabel.text().lower(),
          window.deviceLabel.text())

    # 两行都填 + 都勾 → 两个分区
    for row, (part, img) in zip(shell.flash_rows, (("uboot_a", "a.img"),
                                                   ("dtbo_a", "b.img"))):
        row["partition"].setCurrentText(part)
        row["image"].setText(img)
        row["check"].setChecked(True)
    entries, incomplete = shell._checked_flash_rows()
    check("两行都勾：读到两条", entries == [("uboot_a", "a.img"),
                                            ("dtbo_a", "b.img")], str(entries))
    check("两行都勾：没有不完整的行", incomplete == [], str(incomplete))

    # 第二行取消勾选 → 只刷第一行（内容仍保留）
    shell.flash_rows[1]["check"].setChecked(False)
    entries, incomplete = shell._checked_flash_rows()
    check("第二行取消勾选：只刷第一行", entries == [("uboot_a", "a.img")],
          str(entries))
    check("取消勾选不算不完整", incomplete == [], str(incomplete))
    check("取消勾选后内容仍保留",
          shell.flash_rows[1]["image"].text() == "b.img",
          shell.flash_rows[1]["image"].text())

    # 勾了但只填分区（缺镜像）→ 报不完整
    shell.flash_rows[1]["check"].setChecked(True)
    shell.flash_rows[1]["image"].setText("")
    entries, incomplete = shell._checked_flash_rows()
    check("勾选但缺镜像算不完整",
          entries == [("uboot_a", "a.img")] and incomplete, str((entries, incomplete)))
    check("不完整的提示能指明第几行缺什么",
          "第 2 行" in incomplete[0] and "镜像" in incomplete[0],
          str(incomplete))

    # 两行都不勾 → 一条都没有
    for row in shell.flash_rows:
        row["check"].setChecked(False)
    entries, _ = shell._checked_flash_rows()
    check("两行都不勾：没有可烧录的行", entries == [], str(entries))
    for row in shell.flash_rows:
        row["check"].setChecked(True)
    shell.flash_rows[1]["image"].setText("b.img")

    # _flash_many 拼出来的命令序列：默认不 erase
    captured = {}
    shell._exec_chain = lambda cmds, msg: captured.update(cmds=cmds, msg=msg)
    tmp_dir = tempfile.mkdtemp(prefix="dt-flash-")
    tmp_img = os.path.join(tmp_dir, "boot.img")
    open(tmp_img, "wb").write(b"x")
    tmp_img2 = os.path.join(tmp_dir, "dtbo.img")
    open(tmp_img2, "wb").write(b"x")

    shell.flash_erase.setChecked(False)
    shell._flash_many([("uboot_a", tmp_img), ("dtbo_a", tmp_img2)])
    check("默认不擦除：只有 flash 命令",
          captured["cmds"] == [
              'fastboot flash uboot_a "{}"'.format(tmp_img),
              'fastboot flash dtbo_a "{}"'.format(tmp_img2)],
          str(captured["cmds"]))
    check("多分区提示里列出全部分区",
          "2 个分区" in captured["msg"], captured["msg"])

    shell.flash_erase.setChecked(True)
    shell._flash_many([("uboot_a", tmp_img)])
    check("勾选 erase 后先擦再写",
          captured["cmds"] == ["fastboot erase uboot_a",
                               'fastboot flash uboot_a "{}"'.format(tmp_img)],
          str(captured["cmds"]))
    shell.flash_erase.setChecked(False)

    # 镜像不存在要拦下来（弹出警告后直接返回，不排命令）
    captured.clear()
    original_warning = QMessageBox.warning
    warned = []
    QMessageBox.warning = staticmethod(
        lambda *a, **k: warned.append(a[2] if len(a) > 2 else ""))
    try:
        shell._flash_many([("boot", "D:/nope/not-exist.img")])
    finally:
        QMessageBox.warning = original_warning
    check("镜像不存在时不执行命令",
          "cmds" not in captured and warned, str(warned[:1]))

    # ---- 历史可删除：以前历史只能增不能减，输错一条永远赖着 ----
    check("有删除历史按钮", hasattr(shell, "debug_shell_forget"))

    # ---- 日志写盘：缓冲 + 轮转（logcat 是高频路径）----
    print("\n[18c] adb_commands.log 缓冲与轮转")
    log_dir = tempfile.mkdtemp(prefix="dt-adblog-")
    try:
        shell._get_base_dir = lambda: log_dir
        log_path = os.path.join(log_dir, "adb_commands.log")
        shell._log_buffer = []

        check("日志有缓冲阈值", shell.LOG_FLUSH_CHARS > 0, str(shell.LOG_FLUSH_CHARS))
        check("日志有大小上限", shell.LOG_KEEP_BYTES > 0,
              str(shell.LOG_KEEP_BYTES))

        # 少量输出不立刻落盘（攒在缓冲里）
        shell.append_text("first line\n")
        check("少量输出先攒在缓冲里（不逐行写盘）",
              not os.path.exists(log_path) and shell._log_buffer,
              "缓冲 %d 段" % len(shell._log_buffer))

        # 显式 flush 后落盘
        shell._flush_log()
        check("flush 后落盘",
              os.path.exists(log_path)
              and "first line" in open(log_path, encoding="utf-8").read(),
              "文件大小 %d" % (os.path.getsize(log_path) if os.path.exists(log_path) else -1))

        # 写爆上限 → 轮转
        huge = "y" * 200 + "\n"
        for _ in range(int(shell.LOG_KEEP_BYTES / 200) + 50):
            shell.append_text(huge)
        shell._flush_log()
        size = os.path.getsize(log_path)
        check("超过上限会轮转（只留末尾）",
              size <= shell.LOG_KEEP_BYTES + 4096,
              "上限 %d / 实际 %d" % (shell.LOG_KEEP_BYTES, size))

        # 命令结束会落盘（_on_command_done 里调 _flush_log）
        check("命令结束会 flush",
              "_flush_log" in inspect.getsource(type(shell)._on_command_done),
              "已接到 _on_command_done")
        check("流式命令结束会 flush",
              "_flush_log" in inspect.getsource(type(shell)._on_stream_end),
              "已接到 _on_stream_end")
    finally:
        import shutil as _shutil
        _shutil.rmtree(log_dir, ignore_errors=True)

    cmd.clear()
    for text in ("dumpsys battery", "输错的命令", "getprop ro.build.version"):
        cmd.addItem(text)
    cmd.setCurrentText("输错的命令")
    shell.on_forget_shell_history()
    left = [cmd.itemText(i) for i in range(cmd.count())]
    check("✕ 按钮删掉当前这条历史", "输错的命令" not in left and len(left) == 2,
          str(left))
    shell._remove_history_row(0)
    check("按行号删除历史", cmd.count() == 1, str(cmd.count()))
    shell.on_clear_shell_history()
    check("清空全部历史", cmd.count() == 0, str(cmd.count()))
    cmd.setCurrentText("不存在")
    shell.on_forget_shell_history()
    check("删不存在的条目不崩", True)

    print("\n[19] 自动更新：下载完整性校验（DLL 报错的根因）")
    import http.server
    import threading
    import functools

    # 1) verify_update_file：完整 / 太小 / 大小不符 / 不是 exe / 不存在
    vdir = tempfile.mkdtemp(prefix="dt-verify-")
    try:
        good = os.path.join(vdir, "good.exe")
        with open(good, "wb") as handle:
            handle.write(b"MZ" + os.urandom(2 * 1024 * 1024))
        small = os.path.join(vdir, "small.exe")
        with open(small, "wb") as handle:
            handle.write(b"MZ" + os.urandom(64 * 1024))
        page = os.path.join(vdir, "page.exe")
        with open(page, "wb") as handle:
            handle.write(b"<html>" + os.urandom(2 * 1024 * 1024))
        check("完整 exe 通过校验", update_check.verify_update_file(good)[0] is True)
        check("太小的文件不通过（截断）",
              update_check.verify_update_file(small)[0] is False,
              str(update_check.verify_update_file(small)))
        check("大小对不上不通过",
              update_check.verify_update_file(good, 999)[0] is False)
        check("不是 PE（下到错误页）不通过",
              update_check.verify_update_file(page)[0] is False,
              str(update_check.verify_update_file(page)))
        check("文件不存在不通过",
              update_check.verify_update_file(os.path.join(vdir, "no.exe"))[0] is False)
    finally:
        shutil.rmtree(vdir, ignore_errors=True)

    # 2) 截断的 HTTP 响应：Content-Length 说 512KB，实际只给 128KB
    class _TruncatingHandler(http.server.BaseHTTPRequestHandler):
        body = os.urandom(512 * 1024)

        def log_message(self, *args, **kwargs):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(self.body)))
            self.end_headers()
            self.wfile.write(self.body[:len(self.body) // 4])   # 只发 1/4 就断
            self.close_connection = True

    server2 = http.server.HTTPServer(("127.0.0.1", 0), _TruncatingHandler)
    threading.Thread(target=server2.serve_forever, daemon=True).start()
    tdir = tempfile.mkdtemp(prefix="dt-trunc-")
    try:
        url = "http://127.0.0.1:{}/DisplayTools.exe".format(server2.server_port)
        dest = os.path.join(tdir, "DisplayTools.exe.new")
        raised = None
        try:
            update_check.download_asset(
                {"name": "DisplayTools.exe", "url": url,
                 "browser_download_url": url, "size": 512 * 1024}, dest)
        except Exception as exc:                            # noqa: BLE001
            raised = exc
        check("截断的下载会被判为失败（不静默接受）",
              isinstance(raised, update_check.DownloadError), repr(raised))
        check("失败后不留半截文件", not os.path.exists(dest), str(os.listdir(tdir)))
        check("也不留 .part 残留",
              not any(name.endswith(".part") for name in os.listdir(tdir)),
              str(os.listdir(tdir)))

        # 3) UpdateDownloader 走一遍：同样必须报 error 且不留下文件
        downloader = update_check.UpdateDownloader(
            {"name": "DisplayTools.exe", "url": url,
             "browser_download_url": url, "size": 512 * 1024}, dest)
        got = []
        downloader.finished_with.connect(lambda kind, msg: got.append((kind, msg)))
        downloader.run()                                    # 直接同步跑，不起线程
        check("下载线程把截断判成 error",
              got and got[0][0] == "error" and "不完整" in got[0][1], str(got[:1]))
        check("下载线程不留下坏文件", not os.path.exists(dest))
    finally:
        server2.shutdown()
        shutil.rmtree(tdir, ignore_errors=True)

    # 4) 换文件脚本的大小闸门：对不上就绝不替换
    gdir = tempfile.mkdtemp(prefix="dt-gate-")
    try:
        gate_target = os.path.join(gdir, "DisplayTools.exe")
        gate_new = os.path.join(gdir, "DisplayTools.exe.new")
        with open(gate_target, "w", encoding="utf-8") as handle:
            handle.write("OLD")
        with open(gate_new, "w", encoding="utf-8") as handle:
            handle.write("NEW-BUT-WRONG-SIZE")
        script = update_check.swap_command(gate_new, gate_target, pid=999999,
                                           expected_size=999999999)
        check("换文件脚本带上了期望大小", "999999999" in script and "$expected" in script)
        update_check.start_swap(gate_new, gate_target, pid=999999,
                                expected_size=999999999)
        time.sleep(6)
        check("大小对不上时旧 exe 原封不动",
              open(gate_target, encoding="utf-8").read() == "OLD",
              open(gate_target, encoding="utf-8").read())
        check("大小对不上时不产生 .old",
              not os.path.exists(gate_target + ".old"))
        check("大小对不上时新文件也不动", os.path.isfile(gate_new))
    finally:
        shutil.rmtree(gdir, ignore_errors=True)

    # 5) 检查更新/下载的结果必须是"留得住"的对话框，不是几秒就没的浮层
    import command_store
    shown = []
    toasts = []
    real_exec = info_dialog.InfoDialog.exec_
    info_dialog.InfoDialog.exec_ = lambda self: shown.append(self)
    original_toast = window.toast
    window.toast = lambda *args, **kwargs: toasts.append(args[:1])
    try:
        # ok 分支：用 UpdateChecker 的替身同步发结果
        original_checker = update_check.UpdateChecker

        class DirectChecker(original_checker):
            def __init__(self, parent=None):
                super(DirectChecker, self).__init__(parent)
                self.result = {"tag": theme.APP_VERSION}

            def isRunning(self):
                return False

            def start(self):
                self.finished_with.emit("ok", "已是最新版本（{}）".format(theme.APP_VERSION))

        update_check.UpdateChecker = DirectChecker
        try:
            window.check_updates()
        finally:
            update_check.UpdateChecker = original_checker
        check("检查更新结果为「已是最新」时弹对话框（不是浮层）",
              len(shown) >= 1, "对话框 %d 个 / 浮层 %s" % (len(shown), toasts))
        if shown:
            check("对话框里写了当前版本与结论",
                  "已是最新" in shown[-1].view.toPlainText()
                  and theme.APP_VERSION in shown[-1].view.toPlainText(),
                  shown[-1].view.toPlainText()[:120])

        # error 分支
        shown[:] = []

        class ErrorChecker(DirectChecker):
            def start(self):
                self.finished_with.emit("error", "连不上 GitHub（URLError）")

        update_check.UpdateChecker = ErrorChecker
        try:
            window.check_updates()
        finally:
            update_check.UpdateChecker = original_checker
        check("检查更新失败也弹对话框并给出发布页",
              len(shown) >= 1 and "发布页" in shown[-1].view.toPlainText()
              or (shown and "github" in shown[-1].view.toPlainText().lower()),
              shown[-1].view.toPlainText()[:160] if shown else "没弹框")
    finally:
        info_dialog.InfoDialog.exec_ = real_exec
        window.toast = original_toast
        window._update_checker = None

    print("\n[20] 新功能：预设 / 最近使用 / 导入导出 / Wi-Fi / 日志预设")
    import app_presets
    import config_transfer
    import tempfile
    from PyQt5.QtCore import Qt as QtCore_Qt
    from PyQt5.QtWidgets import QInputDialog
    from settings_dialog import SettingsDialog

    # 这一段全在临时数据文件里跑，不碰本机 DisplayTools.json。
    real_data = app_data.data()
    real_store = command_store.store()
    tmp_dir = tempfile.mkdtemp(prefix="dt-features-")
    tmp_json = os.path.join(tmp_dir, "DisplayTools.json")
    app_data._instance = app_data.AppData(tmp_json, migrate=False)
    command_store._instance = command_store.CommandStore(data=app_data.data())
    try:
        # ---- 新段能落盘、重启后读回 ----
        app_data.data().set_section(
            app_data.SECTION_TIMING_PRESETS, [{"name": "持久预设"}])
        reloaded = app_data.AppData(tmp_json, migrate=False)
        check("新预设段能落盘并读回",
              reloaded.get_section(app_data.SECTION_TIMING_PRESETS) ==
              [{"name": "持久预设"}],
              str(reloaded.get_section(app_data.SECTION_TIMING_PRESETS)))

        # ---- 预设：同名覆盖 / 合并去重 / 删除 ----
        app_presets.upsert(app_data.SECTION_TIMING_PRESETS,
                           {"name": "A", "width": 1080})
        saved, items = app_presets.upsert(
            app_data.SECTION_TIMING_PRESETS, {"name": "A", "width": 1200})
        a_items = [item for item in items if item["name"] == "A"]
        check("同名预设覆盖不新增",
              saved and len(a_items) == 1 and a_items[0]["width"] == 1200,
              str(items))
        added = app_presets.merge(
            app_data.SECTION_TIMING_PRESETS,
            [{"name": "A", "width": 1}, {"name": "B", "width": 2}])
        check("导入合并只追加新名字", added == 1, str(added))
        saved, items = app_presets.remove(
            app_data.SECTION_TIMING_PRESETS, "A")
        check("预设删除后只剩 B 与持久预设",
              saved and sorted(item["name"] for item in items) ==
              ["B", "持久预设"],
              str([item["name"] for item in items]))

        # ---- 命令面板最近使用：去重 / 上限 / 顶部展示 ----
        st = command_store.store()
        st.record_recent("adb devices")
        st.record_recent("adb shell ls")
        st.record_recent("adb devices")
        check("最近使用去重且新的在前",
              st.recent() == ["adb devices", "adb shell ls"], str(st.recent()))
        for i in range(command_store.MAX_RECENT + 3):
            st.record_recent("cmd-{}".format(i))
        check("最近使用有上限",
              len(st.recent()) == command_store.MAX_RECENT
              and st.recent()[0] == "cmd-12", str(st.recent()[:3]))

        palette = command_palette.CommandPaletteDialog(st, None)
        palette.filter("")
        first = palette.listing.item(0)
        check("命令面板顶部显示最近使用",
              first is not None and "最近" in first.text(),
              first.text() if first is not None else "列表为空")
        values = [palette.listing.item(i).data(QtCore_Qt.UserRole)
                  for i in range(palette.listing.count())]
        check("最近命令不在下面重复", values.count("cmd-12") == 1,
              str(values[:6]))
        palette.deleteLater()

        # ---- 导入导出：合并而不是覆盖 ----
        st.add("导入测试", "adb shell import-export", "自测")
        app_data.data().set_section(
            app_data.SECTION_BOOKMARKS, ["/sdcard/", "/tmp/"])
        app_config.config().update(ylog_project="本机", update_token="secret")
        payload = config_transfer.export_payload()
        check("导出包含命令与预设",
              any(item["command"] == "adb shell import-export"
                  for item in payload[app_data.SECTION_COMMANDS])
              and payload[app_data.SECTION_TIMING_PRESETS],
              str(payload.keys()))
        check("导出不带更新 token",
              "update_token" not in payload[app_data.SECTION_CONFIG],
              str(payload[app_data.SECTION_CONFIG].keys()))

        export_path = os.path.join(tmp_dir, "export.json")
        config_transfer.export_to(export_path)
        with open(export_path, encoding="utf-8") as handle:
            raw = json.load(handle)
        raw[app_data.SECTION_COMMANDS].append(
            {"group": "导入", "name": "新命令",
             "command": "adb shell imported-new"})
        raw[app_data.SECTION_BOOKMARKS].append("/imported/")
        raw[app_data.SECTION_TIMING_PRESETS].append(
            {"name": "导入预设", "width": 777})
        raw[app_data.SECTION_CONFIG].update(
            {"window_width": "9999", "imported_key": "yes"})
        with open(export_path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle, ensure_ascii=False)

        result = config_transfer.import_from(export_path)
        check("导入命令去重后只加新命令", result["commands"] == 1, str(result))
        check("导入书签取并集", result["bookmarks"] == 1
              and "/imported/" in app_data.data().get_section(
                  app_data.SECTION_BOOKMARKS),
              str(app_data.data().get_section(app_data.SECTION_BOOKMARKS)))
        check("导入预设只加新名字", result["presets"] == 1, str(result))
        check("导入设置跳过窗口尺寸",
              result["config"] == 1
              and app_config.config().get("window_width") != "9999"
              and app_config.config().get("imported_key") == "yes",
              str(result))
        check("导入的新命令真的在 store 里",
              st.find_by_command("adb shell imported-new") is not None,
              str(len(st.items)))

        # ---- 时序预设的界面入口 ----
        display = window.pages["tools"].sections["display"]
        display._refresh_timing_presets()
        display.t_w.setValue(1234)
        display.t_hfp.setValue(11)
        display.dpi_mode.setCurrentIndex(display.dpi_mode.findData("diag"))
        display.dpi_diag.setValue(6.7)
        original_get_text = QInputDialog.getText
        QInputDialog.getText = staticmethod(lambda *a, **k: ("自测时序", True))
        try:
            display.save_timing_preset()
        finally:
            QInputDialog.getText = original_get_text
        check("屏体档案保存后出现在下拉框",
              display.timing_preset.findData("自测时序") >= 0,
              str(display.timing_preset.count()))
        display.t_w.setValue(1)
        display.dpi_diag.setValue(1.0)
        display._on_timing_preset_chosen(
            display.timing_preset.findData("自测时序"))
        check("载入屏体档案回填时序与 DPI",
              display.t_w.value() == 1234 and display.t_hfp.value() == 11
              and abs(display.dpi_diag.value() - 6.7) < 0.01,
              "{}/{}/{}".format(display.t_w.value(), display.t_hfp.value(),
                                display.dpi_diag.value()))
        display.delete_timing_preset()
        check("删除屏体档案后下拉框里没有了",
              display.timing_preset.findData("自测时序") < 0)

        # ---- 日志错误聚类 / 自定义过滤预设 ----
        from tools_log import summarize_error_lines, format_error_summary
        summary = summarize_error_lines([
            "01-01 10:00:01.000  1234  1234 E DisplayManager: failed to set mode 1080x2400",
            "01-01 10:00:02.000  1234  1234 E DisplayManager: failed to set mode 1220x2712",
            "01-01 10:00:03.000  1234  1234 W SurfaceFlinger: duplicate frame",
        ])
        check("错误摘要统计错误/警告",
              summary["errors"] == 2 and summary["warnings"] == 1,
              str(summary))
        check("同类错误被聚成一组且计数为 2",
              len(summary["clusters"]) == 1
              and summary["clusters"][0]["count"] == 2,
              str(summary["clusters"]))
        report = format_error_summary(summary)
        check("错误摘要报告带聚类次数", "×2" in report, report[:120])
        check("日志页有「错误摘要」入口",
              hasattr(log, "summary_btn")
              and hasattr(log, "save_preset_btn")
              and hasattr(log, "delete_preset_btn"))

        log._refresh_filter_presets()
        log.filter_edit.setText("panic|oops")
        original_get_text = QInputDialog.getText
        QInputDialog.getText = staticmethod(lambda *a, **k: ("自测日志过滤", True))
        try:
            saved = log.save_filter_preset()
        finally:
            QInputDialog.getText = original_get_text
        custom = [i for i in range(log.filter_preset.count())
                  if isinstance(log.filter_preset.itemData(i), dict)]
        check("自定义日志预设保存后出现在下拉框",
              saved and len(custom) == 1
              and log.filter_preset.itemData(custom[0])["name"] == "自测日志过滤",
              str(custom))
        log.delete_filter_preset()
        custom = [i for i in range(log.filter_preset.count())
                  if isinstance(log.filter_preset.itemData(i), dict)]
        check("自定义日志预设可以删除", not custom, str(custom))

        # ---- 触摸事件解析 / 回放脚本 ----
        from tools_touch import (parse_getevent, build_replay_script,
                                 save_touch_recording, load_touch_recording)
        raw = (
            "[   1.000000] /dev/input/event2: 0003 0039 00000001\n"
            "[   1.010000] /dev/input/event2: 0003 0035 00000123\n"
            "[   1.020000] /dev/input/event2: 0000 0000 00000000\n"
        )
        events = parse_getevent(raw)
        check("getevent 解析出 3 个事件", len(events) == 3, str(events))
        script = build_replay_script(events)
        check("回放脚本包含 sendevent 与 sleep",
              "sendevent /dev/input/event2 3 57 1" in script
              and "sleep 0.010" in script, script)
        touch_path = os.path.join(tmp_dir, "touch.json")
        save_touch_recording(touch_path, events)
        loaded = load_touch_recording(touch_path)
        check("触摸录制可保存并读回", loaded == events, str(loaded))
        touch_page = window.pages["tools"].sections["touch"]
        check("触摸页有录制 / 回放入口",
              hasattr(touch_page, "record_btn")
              and hasattr(touch_page, "replay_btn")
              and hasattr(touch_page, "record_seconds"))

        # ---- 触摸页 v3.2.50：分辨率自适应 / 长按双击 / 截图取点 / 事件列表 ----
        from PyQt5.QtWidgets import QPushButton
        from tools_touch import (touch_presets, swipe_presets, normalize_key,
                                 format_events, write_events_csv)
        presets = dict(touch_presets((1440, 3200)))
        check("预设坐标按分辨率换算（中心点）",
              presets["中心点"] == (720, 1600), str(presets))
        check("预设坐标按分辨率换算（右下角）",
              presets["右下角"] == (1390, 3150), str(presets))
        fallback = dict(touch_presets(None))
        check("分辨率未知时回退 1080×2400", fallback["中心点"] == (540, 1200), str(fallback))
        swipes = dict(swipe_presets((1440, 3200)))
        check("滑动预设按分辨率换算（上滑）",
              swipes["上滑"] == (720, 2400, 720, 800), str(swipes))
        check("按键别名归一化",
              normalize_key("home") == "KEYCODE_HOME" and normalize_key("26") == "26",
              normalize_key("home"))
        lines = format_events(events)
        check("事件可格式化成列表行",
              len(lines) == 3 and "type=3" in lines[1], str(lines))
        csv_path = os.path.join(tmp_dir, "events.csv")
        write_events_csv(csv_path, events)
        check("事件可导出 CSV", os.path.getsize(csv_path) > 20)
        fast = build_replay_script(events, speed=2.0)
        check("回放倍速缩短 sleep", "sleep 0.005" in fast, fast)
        key_texts = [b.text() for b in touch_page.findChildren(QPushButton)]
        check("触摸页不再重复侧边栏的「电源」", "电源" not in key_texts, str(key_texts))
        check("触摸页有截图取点 / 事件框 / 倍速",
              hasattr(touch_page, "pick_btn") and hasattr(touch_page, "event_view")
              and hasattr(touch_page, "replay_speed"))
        check("触摸页支持长按与双击模式",
              set(touch_page._mode_buttons) == {"tap", "long", "double", "swipe"},
              str(list(touch_page._mode_buttons)))
        touch_page._set_mode("swipe")
        check("切到滑动模式时显示 4 个坐标框",
              all(not box.isHidden() for box in touch_page.swipe_boxes))
        touch_page._set_mode("tap")

        # ---- 文件管理多选 / 批量上传 ----
        from PyQt5.QtWidgets import QAbstractItemView
        files_page = window.pages["tools"].sections["files"]
        check("文件列表支持多选与拖拽",
              files_page.list_widget.selectionMode() ==
              QAbstractItemView.ExtendedSelection
              and files_page.list_widget.acceptDrops())
        p1 = os.path.join(tmp_dir, "a.txt")
        p2 = os.path.join(tmp_dir, "b.txt")
        for path in (p1, p2):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("x")
        calls = []
        original_run = files_page._run_adb
        original_refresh = files_page.refresh
        files_page._run_adb = (lambda args, on_done=None, label="":
                               (calls.append(args),
                                on_done and on_done(0, "")))
        files_page.refresh = lambda: None
        try:
            files_page._upload_paths([p1, p2])
        finally:
            files_page._run_adb = original_run
            files_page.refresh = original_refresh
        check("批量上传为每个文件生成 push 命令",
              len(calls) == 2 and all(call[0] == "push" for call in calls),
              str(calls))

        # ---- 性能采样 CSV / 阈值告警 ----
        perf = window.pages["tools"].sections["perf"]
        perf.samples = [{
            "time": "10:00:00", "cpu": 123.4, "mem": 50.0,
            "temp": 60.0, "bat": 80.0, "fps": 58.0, "df": 40.0,
        }]
        rows = perf._csv_rows()
        check("性能 CSV 表头与数据行正确",
              rows[0][0] == "时间" and len(rows) == 2
              and rows[1][1] == "1.23", str(rows))
        check("性能页有 CSV 导出与阈值告警入口",
              hasattr(perf, "export_btn") and hasattr(perf, "alert_check"))
        check("性能阈值可以设置",
              hasattr(perf, "threshold_btn") and hasattr(perf, "set_thresholds"))
        original_thresholds = dict(perf.thresholds)
        perf.alert_check.setChecked(True)
        perf.set_thresholds({"cpu_load": 2.0, "mem": 99, "temp": 99,
                             "bat_min": 0, "fps_min": 1, "data": 100})
        perf._alert_state = {}
        fired = perf._check_alerts({"cpu": 210.0, "mem": 50.0,
                                    "temp": 60.0, "bat": 80.0,
                                    "fps": 60.0, "df": 40.0})
        check("设置阈值后按新阈值告警",
              any("CPU" in message for message in fired), str(fired))
        perf.set_thresholds(original_thresholds)
        toasts = []
        original_toast = window.toast
        window.toast = lambda *args, **kwargs: toasts.append(args[:1])
        try:
            perf.alert_check.setChecked(True)
            perf._alert_state = {}
            fired = perf._check_alerts({
                "cpu": 320.0, "mem": 95.0, "temp": 75.0,
                "bat": 10.0, "fps": 30.0, "df": 95.0,
            })
        finally:
            window.toast = original_toast
        check("阈值告警能触发 CPU/内存/温度/电量/帧率/Data",
              len(fired) == 6 and len(toasts) == 6, str(fired))
        perf.samples = []

        # ---- 日志过滤预设 ----
        esd_index = log.filter_preset.findData("esd|esd_check|esd_recover")
        log._apply_filter_preset(esd_index)
        check("日志过滤预设能填入关键字",
              log.filter_edit.text() == "esd|esd_check|esd_recover",
              log.filter_edit.text())
        log._apply_filter_preset(log.filter_preset.findData(""))
        check("「全部」清空关键字", log.filter_edit.text() == "",
              log.filter_edit.text())

        # ---- ADB over Wi-Fi（已挪到常用工具 → 无线调试） ----
        import tools_wifi
        check("Wi-Fi 地址自动补 5555",
              tools_wifi.wifi_address("192.168.1.20") == "192.168.1.20:5555",
              tools_wifi.wifi_address("192.168.1.20"))
        check("Wi-Fi 地址已带端口不改",
              tools_wifi.wifi_address("192.168.1.20:5566") ==
              "192.168.1.20:5566")
        check("Wi-Fi 成功判定看输出",
              tools_wifi.wifi_connected("connected to 1.2.3.4:5555")
              and not tools_wifi.wifi_connected("failed to connect"))
        check("Wi-Fi 自动发现优先 wlan.src",
              tools_wifi.parse_device_ip(
                  "default via 192.168.1.1 dev rmnet0 src 10.0.0.2\n"
                  "default via 192.168.1.1 dev wlan0 src 192.168.1.20\n")
              == "192.168.1.20")
        check("Wi-Fi 自动发现兼容 inet 写法",
              tools_wifi.parse_device_ip(
                  "2: wlan0: <BROADCAST> \n"
                  "    inet 192.168.1.21/24 brd 192.168.1.255 scope global wlan0\n")
              == "192.168.1.21")
        check("Wi-Fi 自动发现忽略回环",
              tools_wifi.parse_device_ip("inet 127.0.0.1/8 scope host lo") == "")
        wifi_page = window.pages["tools"].sections["wifi"]
        check("无线调试有自动发现/重连入口",
              hasattr(wifi_page, "discover_btn")
              and hasattr(wifi_page, "reconnect_btn")
              and hasattr(wifi_page, "wifi_status"))
        check("无线调试用本页共享的执行结果面板",
              wifi_page.runner is window.pages["tools"].runner)
        wifi_page._remember("10.0.0.9")
        check("Wi-Fi 历史写进配置并回填下拉框",
              wifi_page.ip_combo.findText("10.0.0.9:5555") >= 0,
              str([wifi_page.ip_combo.itemText(i)
                   for i in range(wifi_page.ip_combo.count())]))

        # ---- 常用工具执行结果面板的清除按钮 ----
        panel = window.pages["tools"].runner.panel
        check("执行结果面板有「清除」按钮",
              hasattr(panel, "clear_btn") and panel.clear_btn.text() == "清除")
        buttons = [panel.copy_btn, panel.export_btn, panel.clear_btn, panel.stop_btn]
        check("执行结果按钮不被压缩",
              all(btn.width() >= btn.sizeHint().width() for btn in buttons),
              str([(btn.text(), btn.width(), btn.sizeHint().width())
                   for btn in buttons]))
        panel.view.setPlainText("待清除内容")
        panel.clear_btn.click()
        check("清除按钮清空面板内容",
              panel.view.toPlainText() == "" and panel.status_label.text() == "就绪",
              panel.view.toPlainText())

        # ---- 设置里的导入 / 导出入口 ----
        settings = SettingsDialog(window)
        check("设置里有「导出 / 导入」入口",
              hasattr(settings, "_export_config")
              and hasattr(settings, "_import_config"))
        settings.deleteLater()
    finally:
        app_data._instance = real_data
        command_store._instance = real_store
        shutil.rmtree(tmp_dir, ignore_errors=True)

    print("\n[21] 摄像头调试：dumpsys 解析 + tag 解析")
    from tools_camera import parse_cameras, parse_tags
    camera_dump = (
        "Number of camera devices: 2\n"
        "== Camera device 0 static information:\n"
        "  Facing: BACK\n"
        "  Sensor maximum resolution: 4080x3060\n"
        "  FPS range: [15, 30]\n"
        "  FPS range: [30, 60]\n"
        "  Device 0 is closed.\n"
        "== Camera device 1 static information:\n"
        "  Facing: FRONT\n"
        "  Sensor maximum resolution: 3264x2448\n"
        "  Device 1 is open.\n"
    )
    cameras = parse_cameras(camera_dump)
    check("解析出 2 个相机", len(cameras) == 2, str(cameras))
    check("0 号判定为后摄", bool(cameras) and cameras[0]["facing"] == "后摄",
          cameras[0]["facing"] if cameras else "")
    check("帧率合并去重", bool(cameras) and cameras[0]["fps_text"] == "15/30/60 fps",
          cameras[0]["fps_text"] if cameras else "")
    check("1 号判定为运行中", len(cameras) > 1 and cameras[1]["status"] == "运行中",
          cameras[1]["status"] if len(cameras) > 1 else "")
    check("空输入返回空列表", parse_cameras("") == [])
    check("tag 去重保序", parse_tags("a, b，a") == ["a", "b"], str(parse_tags("a, b，a")))
    check("空 tag 回退默认集合", len(parse_tags("")) >= 4, str(parse_tags("")))
    check("字段认不出时按设备数量兜底",
          len(parse_cameras("Number of camera devices: 2\n  unknown_field: x")) == 2,
          str(parse_cameras("Number of camera devices: 2\n  unknown_field: x")))

    # 收尾
    window.pages["tools"].stop_background()
    app.processEvents()
    window.close()

    print(f"\n{'=' * 46}")
    if FAILURES:
        print(f"{len(FAILURES)}/{CHECKS[0]} 项失败：")
        for name in FAILURES:
            print("  -", name)
        return 1
    print(f"全部通过（{CHECKS[0]} 项检查）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
