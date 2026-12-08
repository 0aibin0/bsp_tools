# -*- coding: utf-8 -*-
"""从 Electron app.asar（未压缩）里按路径取文件内容。

asar = 16 字节头 + JSON 索引 + 原样拼接的文件数据。这里不依赖 asar 工具：
先定位索引 JSON（"{\\"files\\"" 开头），用括号配平读出整段，再按条目里的
offset/size 取数据。

用法：
    python asar_extract.py node_modules/@earendil-works/pi-ai/dist/providers/opencode-go.js
    python asar_extract.py --list opencode-go
    python asar_extract.py --save node_modules/.../opencode-go.js _analysis_artifacts/_asar/opencode-go.js
"""

import json
import os
import sys

ASAR = r"C:\Users\J6001589\AppData\Local\Programs\DeepSeek Harness\resources\app.asar"
_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_asar")


def load():
    data = open(ASAR, "rb").read()
    start = data.find(b'{"files"')
    if start < 0:
        raise SystemExit("header not found")
    depth = 0
    in_str = False
    esc = False
    end = -1
    for i in range(start, len(data)):
        ch = data[i:i + 1]
        if in_str:
            if esc:
                esc = False
            elif ch == b"\\":
                esc = True
            elif ch == b'"':
                in_str = False
            continue
        if ch == b'"':
            in_str = True
        elif ch == b"{":
            depth += 1
        elif ch == b"}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    header = json.loads(data[start:end].decode("utf-8"))
    # 数据区紧跟索引，4 字节对齐
    base = end
    while base % 4:
        base += 1
    return data, header, base


def walk(node, prefix=""):
    for name, item in (node.get("files") or {}).items():
        path = prefix + "/" + name if prefix else name
        if "files" in item:
            yield from walk(item, path)
        else:
            yield path, item


def lookup(header, needle):
    hits = [(p, e) for p, e in walk(header) if needle in p]
    return hits


def main(argv):
    data, header, base = load()
    if not argv:
        print("entries:", sum(1 for _ in walk(header)), "base:", base)
        return 0
    if argv[0] == "--list":
        for path, item in lookup(header, argv[1]):
            print(path, item.get("size"))
        return 0
    save = None
    if argv[0] == "--save":
        path, save = argv[1], argv[2]
    else:
        path = argv[0]
    hits = lookup(header, path)
    if not hits:
        print("not found:", path)
        return 1
    exact = [h for h in hits if h[0] == path]
    target, item = (exact or hits)[0]
    size = int(item.get("size") or 0)
    offset = int(item.get("offset") or 0)
    content = data[base + offset: base + offset + size]
    if save:
        os.makedirs(os.path.dirname(os.path.abspath(save)), exist_ok=True)
        open(save, "wb").write(content)
        print("saved", save, size)
    else:
        sys.stdout.write(content.decode("utf-8", "replace"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
