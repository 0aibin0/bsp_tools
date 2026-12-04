"""配置 / 命令集的导入导出（同事共享命令、换机迁移）。

导出的是本机唯一数据文件 `DisplayTools.json` 里的**可迁移内容**：

- `commands`：命令收藏（Ctrl+K 与命令收藏页共用）
- `path_bookmarks`：设备路径书签
- `timing_presets`：时序 / 屏体档案
- `log_filter_presets`：日志过滤自定义预设
- `config`：大部分设置（窗口位置、工具链路径等跟机器绑定的键除外）

导入一律是**合并**，不覆盖本机已有条目：命令按命令文本去重，书签取并集，
预设按名字去重，设置只补本机没有的键。这样拿同事的文件过来不会把自己
辛苦攒的命令冲掉。
"""

import json
import os

import app_data
import app_presets
import command_store


#: 这些设置跟当前机器 / 当前会话绑定，导入时跳过；换机导入不该改窗口位置
#: 或指向别人电脑上的 platform-tools。
CONFIG_IMPORT_SKIP = {
    "window_width", "window_height", "window_x", "window_y",
    "last_page", "layout_min_size", "content_min_width", "content_min_height",
    "toolchain_dir", "update_token",
}
#: 更新 token 属于凭据，导出文件时一并排除。
CONFIG_EXPORT_SKIP = {"update_token"}


def export_payload():
    """收集当前数据，返回可直接 json.dump 的字典。"""
    data = app_data.data()
    payload = {"version": 1}
    for name in app_data.TRANSFER_SECTIONS:
        value = data.get_section(name, [])
        payload[name] = value if isinstance(value, list) else []
    config = data.get_section(app_data.SECTION_CONFIG, {})
    payload[app_data.SECTION_CONFIG] = {
        key: value for key, value in (config or {}).items()
        if key not in CONFIG_EXPORT_SKIP
    }
    return payload


def export_to(path):
    """写导出文件；失败抛异常，由界面提示原因。"""
    payload = export_payload()
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return payload


def import_from(path):
    """合并导入；返回各段的实际新增条数。文件不合法时抛 ValueError。"""
    with open(path, "r", encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        raise ValueError("文件内容不是 JSON 对象")

    data = app_data.data()
    result = {"commands": 0, "bookmarks": 0, "presets": 0, "config": 0}

    # ---- 命令收藏 ----
    store = command_store.store()
    existing = {item["command"] for item in store.items}
    for item in command_store.normalize(raw.get(app_data.SECTION_COMMANDS)):
        if item["command"] in existing:
            continue
        store.items.append(item)
        existing.add(item["command"])
        result["commands"] += 1
    if result["commands"]:
        store.save()

    # ---- 路径书签 ----
    incoming = raw.get(app_data.SECTION_BOOKMARKS)
    if isinstance(incoming, list):
        current = data.get_section(app_data.SECTION_BOOKMARKS, None)
        if current is None:
            current = list(app_data.DEFAULT_BOOKMARKS)
        merged = list(current)
        for item in incoming:
            text = str(item).strip()
            if text and text not in merged:
                merged.append(text)
                result["bookmarks"] += 1
        if result["bookmarks"]:
            data.set_section(app_data.SECTION_BOOKMARKS, merged)

    # ---- 时序 / 日志预设 ----
    result["presets"] += app_presets.merge(
        app_data.SECTION_TIMING_PRESETS,
        raw.get(app_data.SECTION_TIMING_PRESETS))
    result["presets"] += app_presets.merge(
        app_data.SECTION_LOG_PRESETS,
        raw.get(app_data.SECTION_LOG_PRESETS))

    # ---- 设置：只补本机没有的键，跳过机器相关项 ----
    incoming_config = raw.get(app_data.SECTION_CONFIG)
    if isinstance(incoming_config, dict):
        current_config = dict(data.get_section(app_data.SECTION_CONFIG, {}) or {})
        for key, value in incoming_config.items():
            if key in CONFIG_IMPORT_SKIP or key in current_config:
                continue
            current_config[key] = value
            result["config"] += 1
        if result["config"]:
            data.set_section(app_data.SECTION_CONFIG, current_config)

    data.save()
    return result
