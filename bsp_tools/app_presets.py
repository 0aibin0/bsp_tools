"""命名预设的通用读写（时序参数）。

预设都存在本机唯一的数据文件 `DisplayTools.json` 里（和设置、命令收藏、
路径书签同一个文件），每段是一个列表：

```json
"timing_presets": [{"name": "T820 6.4 寸", "width": 1080, ...}]
```

这里只做「按 name 去重」的增删改与合并，具体字段由调用方决定。
"""

import app_data


def normalize(items):
    """只保留有名字的字典项，字段原样保留。"""
    result = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        entry = dict(item)
        entry["name"] = name
        result.append(entry)
    return result


def load(section):
    """读一个预设段；段不存在或损坏时返回空列表。"""
    raw = app_data.data().get_section(section, [])
    return normalize(raw if isinstance(raw, list) else [])


def save(section, items):
    """整段写盘；失败返回 False。"""
    return app_data.data().set_section(section, normalize(items))


def upsert(section, item):
    """同名覆盖，没有就追加。返回 (是否写盘成功, 当前列表)。"""
    items = load(section)
    name = str((item or {}).get("name", "")).strip()
    if not name:
        return False, items
    entry = dict(item)
    entry["name"] = name
    for index, current in enumerate(items):
        if current.get("name") == name:
            items[index] = entry
            break
    else:
        items.append(entry)
    return save(section, items), items


def remove(section, name):
    """按名字删除；返回 (是否写盘成功, 当前列表)。"""
    items = [item for item in load(section) if item.get("name") != name]
    return save(section, items), items


def merge(section, incoming):
    """导入用：只追加文件里还没有的名字，不覆盖本机预设。

    返回新增条数。
    """
    items = load(section)
    existing = {item.get("name") for item in items}
    added = 0
    for item in normalize(incoming):
        if item["name"] in existing:
            continue
        items.append(item)
        existing.add(item["name"])
        added += 1
    if added:
        save(section, items)
    return added
