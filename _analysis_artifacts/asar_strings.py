# -*- coding: utf-8 -*-
"""在 Electron asar（未压缩归档）里按关键字找字符串并打印上下文。

app.asar 只是「头部 JSON + 原样拼接的成员文件」，文件内容没有压缩，
所以可以直接按字节扫关键字，不用解包整个 200MB 归档。

用法：
    python asar_strings.py opencode-go
    python asar_strings.py opencode.ai "api.opencode"
"""

import sys

ASAR = r"C:\Users\J6001589\AppData\Local\Programs\DeepSeek Harness\resources\app.asar"


def scan(needles, limit=12, width=220):
    data = open(ASAR, "rb").read()
    found = 0
    for needle in needles:
        raw = needle.encode("utf-8")
        start = 0
        while found < limit:
            idx = data.find(raw, start)
            if idx < 0:
                break
            start = idx + 1
            chunk = data[max(0, idx - width): idx + width]
            text = chunk.decode("utf-8", "replace")
            text = "".join(ch if ch.isprintable() or ch in "\n\t" else "." for ch in text)
            print("=" * 78)
            print("[{}] offset {}".format(needle, idx))
            print(text.replace("\n", "\\n"))
            found += 1
        if found >= limit:
            break
    print("matches printed:", found)


if __name__ == "__main__":
    scan(sys.argv[1:] or ["opencode-go"])
