from PyQt5.QtCore import Qt
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QLabel, QTextEdit,
                             QWidget)
from PyQt5.QtWidgets import QShortcut
from ui_initcode_builder import Ui_InitcodeBuilder
from base_tool_page import BaseToolPage
import re

import theme
import ui_widgets as W


# =====================================================================
# 反向解析：initcode 字节序列 → DCS 命令 + 参数
#
# 一条 initcode 固定是「3 字节包头 + 1 字节长度 + N 字节负载」：
# 负载的第一个字节是 DCS 命令（正向上就是 WriteAddr 那一项），其余是参数，
# 长度字节就等于负载的字节数。包头第一个字节决定包类型，后两个字节只是填充
# （正向写 0x78 / 0x00），解析时不参与语义判断：
#     0x05 = DCS short write, no parameter    （负载 1 字节：只有命令）
#     0x15 = DCS short write, 1 parameter     （负载 2 字节：命令 + 1 个参数）
#     0x39 = DCS long write                   （负载 N 字节）
#
# 下面这一段全是纯函数（不依赖 Qt 控件），可以离线单独测试，
# 见 devtools/_check_initcode.py。
# =====================================================================

# 包类型，即 parse_initcode 返回结果里的 kind 字段
KIND_SHORT = "short"        # 短包写，无参数
KIND_SHORT_1P = "short1"    # 短包写，1 个参数
KIND_SHORT_2P = "short2"    # 通用短包写，2 个参数
KIND_LONG = "long"          # 长包写
KIND_UNKNOWN = "unknown"    # 没见过的包头，仍按 3 + 1 + N 的结构解析

# 包头首字节 → (kind, 可读的类型说明)
PACKET_TYPES = {
    0x03: (KIND_SHORT, "Generic short write（通用短包写，无参数）"),
    0x05: (KIND_SHORT, "DCS short write, no parameter（DCS 短包写，无参数）"),
    0x13: (KIND_SHORT_1P, "Generic short write, 1 parameter（通用短包写，1 个参数）"),
    0x15: (KIND_SHORT_1P, "DCS short write, 1 parameter（DCS 短包写，1 个参数）"),
    0x23: (KIND_SHORT_2P, "Generic short write, 2 parameters（通用短包写，2 个参数）"),
    0x29: (KIND_LONG, "Generic long write（通用长包写）"),
    0x39: (KIND_LONG, "DCS long write（DCS 长包写）"),
}

# 短包的负载长度是固定的；长包由长度字节自己说了算
FIXED_PAYLOAD = {0x03: 1, 0x05: 1, 0x13: 2, 0x15: 2, 0x23: 3}

HEADER_SIZE = 3     # 包头字节数
MIN_ENTRY = 4       # 包头 + 长度字节

# 输出风格：和界面「输出格式」下拉框里每一项的 data 一一对应
STYLE_BYTE = "byte"
STYLE_WRITE = "write"
STYLE_RXX = "rxx"
STYLE_GEN_WR = "gen_wr"
STYLE_QCOM = "qcom"
STYLE_LABELS = (
    (STYLE_BYTE, "字节序列 0x39,…"),
    (STYLE_WRITE, "Write(Command)"),
    (STYLE_RXX, "Rxx"),
    (STYLE_GEN_WR, "GEN_WR"),
    (STYLE_QCOM, "QCOM 数组"),
)

_HEX_DIGITS = "0123456789abcdefABCDEF"

#: 「填入示例」用：每种输入格式一段可直接生成的最小样例（key = 界面 radio 序号）
FORMAT_SAMPLES = {
    1: "WriteAddr(0x1a)\nWriteData(0x2b)\nWriteData(0x3c)\n"
       "WriteAddr(0x51)\nWriteData(0x02)\nWriteData(0x03)\n",
    2: "Write(Command,0x1a);\nWrite(Parameter,0x2b);\n"
       "Write(Command,0x51);\nWrite(Parameter,0x02);\n",
    3: "R1a 2b 3c 4d 5e\nR51 02 03\n",
    4: "GEN_WR(0x1a,0x2b,0x3c,0x4d,0x5e);\nGEN_WR(0x51,0x02,0x03);\n",
    5: "mipi.write 0x39 0xD7 0x10 0x0C 0x36 0x19 0x90 0x90\n"
       "mipi.write 0x29 0x75 0x03 0x04\n",
    6: "REGS.WRITE(0,0x39,0x03,0x01)\n"
       "REGS.WRITE(0,0x39,0x53,0x28)\n"
       "REGS.WRITE(0,0x39,0x70,0x11,0x00)\n",
}

# mipi.write 一行一条命令：`mipi.write <块类型> <负载字节...>`。
# 前缀大小写、点/下划线、有没有空格都认（mipi.write / MIPI.WRITE / mipi_write）。
_MIPI_WRITE_RE = re.compile(r"^\s*mipi\s*[._]?\s*write\b", re.IGNORECASE)

# 另外 4 种输入格式的「行首前缀」。和 mipi.write 一样：只有匹配上的行才解析，
# 其余行（# 注释 / // 注释 / 空行 / 日志里抄来的别的前缀）直接丢弃。
_PREFIX_WRITEADDR = re.compile(r"^Write(?:Addr|Data)\s*\(", re.IGNORECASE)
_PREFIX_WRITE_COMMAND = re.compile(
    r"^Write\s*\(\s*(?:Command|Parameter)\s*,", re.IGNORECASE)
_PREFIX_RXX = re.compile(r"^R[0-9a-fA-F]{1,2}(?:\s|$)")


class InitcodeEntry(tuple):
    """一条解析结果：(kind, cmd, params)。

    故意继承 tuple，这样 parse_initcode 的返回值严格就是
    [(kind, cmd, params), ...]，可以 `for kind, cmd, params in ...` 直接拆；
    界面想显示「原始行 / 包头」时再用 entry.raw、entry.header。

    wait：QCOM 包里的 post_wait_ms（包后等待毫秒）。initcode 字节本身不携带
    这个信息，只有从 QCOM 数组解析出来的条目才会带值，默认 0。
    last：QCOM 包里的 last 标志。从 QCOM 解析时保留原值（通常是 1），
    其它来源默认 None（生成时按「是否最后一包」决定）。
    """

    def __new__(cls, kind, cmd, params, raw="", header=0, wait=0, last=None):
        self = super(InitcodeEntry, cls).__new__(cls, (kind, cmd, list(params)))
        self.kind = kind
        self.cmd = cmd
        self.params = list(params)
        self.raw = raw
        self.header = header
        self.wait = int(wait or 0) & 0xff
        self.last = last
        return self


class ParseResult(list):
    """parse_initcode 的返回值：既是 [(kind, cmd, params), ...]，又带错误说明。

    解析失败不抛异常：能认出来的条目照样返回，问题写在 error 里（空串表示没问题）。
    """

    def __init__(self, entries=(), error=""):
        super(ParseResult, self).__init__(entries)
        self.error = error

    @property
    def ok(self):
        return not self.error


def kind_of(header):
    """包头首字节 → 包类型（kind）。"""
    return PACKET_TYPES.get(header, (KIND_UNKNOWN, ""))[0]


def describe_type(header):
    """包头首字节 → 可读的包类型说明。"""
    text = PACKET_TYPES.get(header, (KIND_UNKNOWN, ""))[1]
    if text:
        return text
    return "未知类型 0x{:02x}（按 3 + 1 + N 结构解析）".format(header & 0xff)


def _bytes_from_run(run):
    """把一段连续的十六进制字符按两位一切，切出字节值。"""
    values = []
    index = 0
    while index < len(run):
        values.append(int(run[index:index + 2], 16))
        index += 2
    return values


def _strip_comments(text):
    """去掉 // 行注释、# 行注释和 /* */ 块注释。

    返回 [(行号, 代码部分, 原始行), ...]：代码部分用于取字节，原始行用于展示。
    """
    rows = []
    in_block = False
    for lineno, raw in enumerate(text.splitlines(), 1):
        out = []
        index = 0
        while index < len(raw):
            if in_block:
                if raw.startswith("*/", index):
                    in_block = False
                    index += 2
                else:
                    index += 1
                continue
            if raw.startswith("//", index) or raw[index] == "#":
                break
            if raw.startswith("/*", index):
                in_block = True
                index += 2
                continue
            out.append(raw[index])
            index += 1
        rows.append((lineno, "".join(out), raw))
    return rows


def _prefix_lines(text, prefix_re):
    """按**行首前缀**过滤输入，返回 [(行号, 代码部分, 原始行), ...]。

    只有匹配上 prefix_re 的行才留下；其余内容（# 注释、// 注释、空行、
    日志里别的前缀、别的片段）**一律直接丢弃**，既不解析也不报错。

    为什么要这道闸：以前是「整段文本到处捞十六进制」，把一段混合日志粘进来时，
    别的模块的十六进制也会被吃进 initcode，而且很难发现。
    """
    rows = []
    for lineno, code, raw in _strip_comments(text):
        line = code.strip()
        if line and prefix_re.match(line):
            rows.append((lineno, line, raw.strip()))
    return rows


def _byte_text(value):
    """把 0x1a / 1A / 1a 统一成 0x1a；不是合法字节（0..0xff）时返回 None。"""
    try:
        number = int(str(value).strip(), 16)
    except (TypeError, ValueError):
        return None
    if not 0 <= number <= 0xff:
        return None
    return "0x{:02x}".format(number)


# =====================================================================
# 丢弃行统计：说明「哪些内容没参与解析」，避免整段日志粘进来时被静默吃掉
# =====================================================================

def line_stats(text, prefix_re):
    """统计按行过滤的格式：有效行数 / 命中前缀的行数 / 被丢弃的行。

    纯注释行和空行不算丢弃（本来就不该解析）；返回值：
        (total, matched, dropped)
        dropped = [(行号, 原始行文本), ...]
    """
    total = matched = 0
    dropped = []
    for lineno, code, raw in _strip_comments(text or ""):
        line = code.strip()
        if not line:
            continue
        total += 1
        if prefix_re.match(line):
            matched += 1
        else:
            dropped.append((lineno, (raw or line).strip()))
    return total, matched, dropped


def regs_line_stats(text):
    """REGS.WRITE 是按语句解析的（可跨行），按「这一行是否属于某条语句」统计。"""
    total = matched = 0
    dropped = []
    depth = 0
    for lineno, code, raw in _strip_comments(text or ""):
        line = code.strip()
        if not line:
            continue
        total += 1
        if depth > 0 or _REGS_WRITE_RE.match(line):
            matched += 1
            depth = max(0, depth + line.count("(") - line.count(")"))
            continue
        dropped.append((lineno, (raw or line).strip()))
    return total, matched, dropped


def dropped_summary(dropped, limit=3):
    """丢弃行 → (一行摘要, 完整清单)；完整清单给 tooltip 用。"""
    if not dropped:
        return "", ""
    brief = "；".join("第 {} 行 {}".format(no, text[:40]) for no, text in dropped[:limit])
    if len(dropped) > limit:
        brief += " 等 {} 行".format(len(dropped))
    lines = ["第 {} 行：{}".format(no, text) for no, text in dropped[:50]]
    if len(dropped) > 50:
        lines.append("……共 {} 行（只列前 50 行）".format(len(dropped)))
    return brief, "\n".join(lines)


def block_header(payload_count):
    """按负载字节数选块类型（**全项目唯一口径**）。

        负载 1 字节        → 0x05（DCS short write, no parameter）
        负载 2 字节        → 0x15（DCS short write, 1 parameter）
        负载 3 字节及以上  → 0x39（DCS long write）

    这里的「负载」包含 DCS 命令字节本身：REGS.WRITE(0,0x39,0x03) 的负载只有
    命令 0x03 一个字节，因此是 0x05；再带一个参数才是 0x15。

    所有输入格式（WriteAddr / Write(Command) / Rxx / GEN_WR / mipi.write /
    REGS.WRITE）和 QCOM 数组的 dtype 都走这里，保证输出一致。
    """
    count = int(payload_count)
    if count <= 1:
        return 0x05
    if count == 2:
        return 0x15
    return 0x39


def header_filler(payload_count):
    """包头后面两个填充字节：沿用老规矩（1 字节负载写 0x78,0x00，其余 0x00,0x00）。"""
    return (0x78, 0x00) if int(payload_count) <= 1 else (0x00, 0x00)


def _initcode_row(command, params):
    """「DCS 命令 + 参数」→ 一行 initcode 字节。正向各种格式共用。"""
    payload = [command] + list(params)
    count = len(payload)
    prefix = [block_header(count)] + list(header_filler(count))
    return ",".join(["{}".format(",".join("0x{:02x}".format(v) for v in prefix)),
                     "0x{:02x}".format(count)] + payload) + ","


def _instruction_re(names):
    """GEN_WR 那类「指令名(...)」的行首前缀（指令名可在界面上改）。"""
    return re.compile(
        r"^(?:" + "|".join(re.escape(name) for name in names) + r")\s*\(",
        re.IGNORECASE)


def _scan_line(code):
    """从一行代码里取出所有字节值。

    认三种写法：0x1a / 0X1A、字符串转义 \\x1a、以及裸十六进制 1a（前后不能紧挨
    字母数字，避免把变量名里的数字当成数据）。
    """
    values = []
    index = 0
    length = len(code)
    while index < length:
        char = code[index]

        # \x1a 形式的转义
        if char == "\\" and index + 2 < length and code[index + 1] in "xX" \
                and code[index + 2] in _HEX_DIGITS:
            index += 2
            start = index
            while index < length and code[index] in _HEX_DIGITS:
                index += 1
            values.extend(_bytes_from_run(code[start:index]))
            continue

        # 0x1a 形式
        if char == "0" and index + 2 < length and code[index + 1] in "xX" \
                and code[index + 2] in _HEX_DIGITS:
            index += 2
            start = index
            while index < length and code[index] in _HEX_DIGITS:
                index += 1
            values.extend(_bytes_from_run(code[start:index]))
            continue

        # 裸十六进制，必须独立成段（39 00 00 05 这种）
        if char in _HEX_DIGITS:
            start = index
            while index < length and code[index] in _HEX_DIGITS:
                index += 1
            run = code[start:index]
            before = code[start - 1] if start else ""
            after = code[index] if index < length else ""
            if (not before or not (before.isalnum() or before == "_")) and \
                    (not after or not (after.isalnum() or after == "_")):
                if len(run) <= 2 or len(run) % 2 == 0:
                    values.extend(_bytes_from_run(run))
            continue

        index += 1
    return values


def parse_initcode(text):
    """把 initcode 字节序列还原成 [(kind, cmd, params), ...]。

    吃掉的噪声：0x 大小写、逗号 / 空格 / 换行 / 制表符混用、行尾逗号、
    // 与 /* */ 注释、C 数组的 {} 与 []、字符串反斜杠续行、\\x1a 转义。
    一条 initcode 按「3 字节包头 + 1 字节长度 + N 字节负载」消费，长度字节
    对不上会记进返回值的 .error，而不是把数据悄悄丢掉（也不抛异常）。
    """
    result = ParseResult()
    if not text or not text.strip():
        return result                       # 空输入：没有条目，也不算错误

    tokens = []
    line_text = {}
    for lineno, code, raw in _strip_comments(text):
        line_text[lineno] = raw.strip()
        for value in _scan_line(code):
            tokens.append((value, lineno))

    if not tokens:
        result.error = "没有识别到十六进制字节，请确认粘贴的是 initcode 数据。"
        return result

    problems = []
    index = 0
    total = len(tokens)
    entry_no = 0
    while index < total:
        lineno = tokens[index][1]
        if total - index < MIN_ENTRY:
            problems.append(
                "第 {} 条数据不完整：第 {} 行起只剩 {} 个字节，"
                "凑不满 3 字节包头 + 1 字节长度。".format(
                    entry_no + 1, lineno, total - index))
            break

        header = tokens[index][0]
        count = tokens[index + 3][0]
        entry_no += 1

        if count == 0:
            problems.append(
                "第 {} 条（第 {} 行）长度字节是 0x00，没有 DCS 命令，已跳过。".format(
                    entry_no, lineno))
            index += MIN_ENTRY
            continue

        payload = [value for value, _ in tokens[index + MIN_ENTRY:index + MIN_ENTRY + count]]
        if len(payload) < count:
            problems.append(
                "第 {} 条（第 {} 行）长度字节 0x{:02x} 声明 {} 个负载字节，"
                "但后面只剩 {} 个，数据被截断了。".format(
                    entry_no, lineno, count, count, len(payload)))
            break

        fixed = FIXED_PAYLOAD.get(header)
        if fixed is not None and fixed != count:
            problems.append(
                "第 {} 条（第 {} 行）包头 0x{:02x} 固定带 {} 个负载字节，"
                "长度字节却是 0x{:02x}。".format(entry_no, lineno, header, fixed, count))

        result.append(InitcodeEntry(
            kind_of(header), payload[0], payload[1:],
            raw=line_text.get(lineno, ""), header=header))
        index += MIN_ENTRY + count

    result.error = "\n".join(problems)
    return result


def parse_mipi_write(text):
    """把 mipi.write 命令清单转成 initcode 条目（**保留行首的块类型**）。

    mipi.write 的写法和 initcode 的对应关系是一行对一条：

        mipi.write 0x39 0xD7 0x10 0x0C 0x36 0x19 0x90 0x90
        ↓
        0x39,0x00,0x00,0x07,0xd7,0x10,0x0c,0x36,0x19,0x90,0x90,

    即「块类型」直接当包头首字节，负载长度 = 负载字节数，负载第一个字节就是
    DCS 命令（0xD7），其余是参数；包头后面两个字节填 0x00。

    认这几种写法（大小写、逗号/空格混用都行）：

        mipi.write 0x39 0xD7 0x10 0x0C
        mipi.write 0x39,0xD7,0x10,0x0C
        MIPI.WRITE 0x29 0x75 0x03 0x04
        mipi_write 0x29 0x75 0x03 0x04

    **过滤规则**：只有以 mipi.write 开头的行才解析。其余内容——# 注释、// 注释、
    空行、日志里别的前缀（如 `[ 12.3 ] mipi.write …`）、裸字节序列——一律直接
    丢弃，不解析也不报错。前缀匹配上但内容残缺的行才会记进 .error。

    解析失败不抛异常：能认的行照样返回，问题写进返回值的 .error。
    """
    result = ParseResult()
    if not text or not text.strip():
        return result

    problems = []
    entries = []
    for lineno, line, raw in _prefix_lines(text, _MIPI_WRITE_RE):
        body = line[_MIPI_WRITE_RE.match(line).end():]   # 去掉前缀，剩下字节
        values = [value & 0xff for value in _scan_line(body)]
        if not values:
            problems.append(
                "第 {} 行只有 mipi.write 前缀，后面没有字节。".format(lineno))
            continue

        header, payload = values[0], values[1:]
        if not payload:
            problems.append(
                "第 {} 行只有块类型 0x{:02x}，后面没有 DCS 命令。".format(
                    lineno, header))
            continue
        if len(payload) > 0xff:
            problems.append(
                "第 {} 行负载 {} 字节，超过长度字节上限 255，无法表示。".format(
                    lineno, len(payload)))
            continue

        fixed = FIXED_PAYLOAD.get(header)
        if fixed is not None and fixed != len(payload):
            problems.append(
                "第 {} 行块类型 0x{:02x} 固定带 {} 个负载字节，实际给了 {} 个。".format(
                    lineno, header, fixed, len(payload)))

        entries.append(InitcodeEntry(
            kind_of(header), payload[0], payload[1:],
            raw=raw, header=header))

    result.extend(entries)
    result.error = "\n".join(problems)
    return result


def to_dcs(entry):
    """把一条解析结果写回 initcode 字节行。

    写法与正向生成完全一致（逗号分隔、小写两位十六进制、行尾带逗号）：
        0x39,0x00,0x00,0x05,0x1a,0x2b,0x3c,0x4d,0x5e,

    块类型**按负载字节数统一决定**（见 block_header）：1 → 0x05、2 → 0x15、
    ≥3 → 0x39。原始输入里写的块类型（例如 mipi.write / REGS.WRITE 里的
    0x29）不再透传，一律按这条规则重新推导——这是项目约定，输出口径唯一，
    不会被输入写法带偏。
    """
    payload = [entry[1]] + list(entry[2])
    count = len(payload)
    values = [block_header(count)] + list(header_filler(count)) + [count] + payload
    return ",".join("0x{:02x}".format(int(value) & 0xff) for value in values) + ","


def format_as(entries, style=STYLE_BYTE):
    """按指定风格输出文本，风格与正向的四种输入格式一一对应。

    byte   -> 0x39,0x00,0x00,0x05,0x1a,0x2b,…
    write  -> Write(Command,0x1a); + Write(Parameter,0x2b);
    rxx    -> R1a 2b 3c
    gen_wr -> GEN_WR(0x1a,0x2b,0x3c);
    没见过的风格退回字节序列，不抛异常。
    """
    blocks = []
    for entry in entries:
        kind, cmd, params = entry
        payload = [cmd] + list(params)
        if style == STYLE_WRITE:
            lines = ["Write(Command,0x{:02x});".format(int(payload[0]) & 0xff)]
            lines += ["Write(Parameter,0x{:02x});".format(int(value) & 0xff)
                      for value in payload[1:]]
            blocks.append("\n".join(lines))
        elif style == STYLE_RXX:
            blocks.append("R" + " ".join("{:02x}".format(int(value) & 0xff)
                                         for value in payload))
        elif style == STYLE_GEN_WR:
            blocks.append("GEN_WR({});".format(
                ",".join("0x{:02x}".format(int(value) & 0xff) for value in payload)))
        elif style == STYLE_QCOM:
            return format_qcom_array(entries)   # 整条数组一起算（只有最后一包 last=1）
        else:
            blocks.append(to_dcs(entry))
    if style == STYLE_WRITE:
        return "\n\n".join(blocks)          # 每条之间空一行，看着清爽也便于回填正向
    return "\n".join(blocks)


# =====================================================================
# QCOM DSI 命令数组（qcom,mdss-dsi-on-command / -off-command）
#
# 每个包 = 7 字节包头 + 负载，**包长必须正好 = 7 + tx_len**：
#   [0] dtype        —— 数据类型：0x05 短写 / 0x15 单参数短写 / 0x39 长写 / 0x29 通用长写
#   [1] last         —— 是否命令集最后一包（QCOM 里通常是 1）
#   [2] vc           —— 虚拟通道，一般 0
#   [3] ack          —— 一般 0
#   [4] post_wait_ms —— **包后等待毫秒**（0x23 = 35ms、0x14 = 20ms 这类）
#   [5..6] tx_len    —— 负载长度，**大端**（高字节在前）
#   [7..]  payload   —— 负载（首字节 DCS 命令 + 参数）
#
# 参考真实面板配置：
#   15 01 00 00 00 00 02 FE 00                 → dtype 15, wait 0,  tx_len 2
#   05 01 00 00 23 00 02 11 00                 → dtype 05, wait 35, tx_len 2
#
# 踩过的坑：包长对不上时，多余字节在数组**末尾**会被静默丢弃（不报错），
# 在**中间**会让后续包全部错位 → dsi_panel_get_cmd_pkt_count() 返回 -22
# → 整条命令集一条都不下发。
# =====================================================================

QCOM_HEADER = 7
QCOM_DEFAULT_WAIT = 0


def qcom_packet(entry, last=0):
    """一条 initcode 条目 → 一个 QCOM 包（字节列表）。

    **dtype 优先用条目自带的原始包头**：真实面板配置里，同一个负载长度
    可能配不同的 dtype（例如 `05 01 … 02 11 00` 是 2 字节负载配 0x05 的
    "write, no param" 语义，而 `29 01 … 05 2A …` 是 5 字节负载配 0x29 的
    Generic long write）。QCOM 是直接给驱动吃的，必须忠于面板原配置，
    所以从 QCOM 解析来的条目原样写回；只有拿不到原始包头（例如从
    mipi.write / REGS.WRITE 转过来）时才按 `block_header()` 推。

    post_wait_ms 取条目自带的 wait（解析 QCOM 时保留，其它来源默认 0）。
    last 优先用条目自带的原值（从 QCOM 解析来的通常都是 1），否则按位置判断。
    """
    payload = [entry[1]] + list(entry[2])
    length = len(payload)
    wait = getattr(entry, "wait", QCOM_DEFAULT_WAIT) or 0
    keep_last = getattr(entry, "last", None)
    flag = (1 if keep_last else 0) if keep_last is not None else (1 if last else 0)
    dtype = getattr(entry, "header", 0) or block_header(length)
    return [dtype & 0xff, flag, 0x00, 0x00, wait & 0xff,
            (length >> 8) & 0xff, length & 0xff] + [v & 0xff for v in payload]


def format_qcom_array(entries):
    """把若干条目拼成 QCOM DTS 数组（一包一行、逗号分隔、行尾带逗号）。"""
    entries = list(entries)
    lines = []
    for index, entry in enumerate(entries):
        packet = qcom_packet(entry, last=(index == len(entries) - 1))
        lines.append(",".join("0x{:02x}".format(v) for v in packet) + ",")
    return "\n".join(lines)


def parse_qcom_text(text):
    """把粘进来的 QCOM 数组文本扫成字节列表（认注释、逗号、空格、裸十六进制）。"""
    values = []
    for _lineno, code, _raw in _strip_comments(text):
        values.extend(value & 0xff for value in _scan_line(code))
    return values


def split_qcom_packets(values):
    """把字节列表按「7 字节头 + tx_len」切成一个个包。

    返回 [(包头 7 字节, 负载), ...] 和问题列表。长度对不上的包不返回，
    问题写进第二个返回值（这样界面能指出第几包差几个字节）。
    """
    packets = []
    problems = []
    index = 0
    total = len(values)
    while index < total:
        remain = total - index
        if remain < QCOM_HEADER:
            problems.append(
                "第 {} 包只剩 {} 字节，凑不满 {} 字节包头".format(
                    len(packets) + 1, remain, QCOM_HEADER))
            break
        head = list(values[index:index + QCOM_HEADER])
        length = (head[5] << 8) | head[6]
        need = QCOM_HEADER + length
        if need > remain:
            problems.append(
                "第 {} 包声明 tx_len={}（整包应为 {} 字节），实际只剩 {} 字节，"
                "差 {} 字节".format(
                    len(packets) + 1, length, need, remain, need - remain))
            break
        packets.append((head, list(values[index + QCOM_HEADER:index + need])))
        index += need
    return packets, problems


def parse_qcom_array(text):
    """把 QCOM DTS 数组转成 initcode 条目（**保留 post_wait_ms**）。

    真实面板配置长这样（一个包一行）：

        15 01 00 00 00 00 02 FE 00
        05 01 00 00 23 00 02 11 00     ← 第 4 字节 0x23 = 35ms 等待

    解析后 dtype 记进 entry.header（原始包类型），post_wait 记进 entry.wait。
    输出 initcode 时包头统一按长度重推（见 block_header），但 wait 会原样保留，
    再输出成 QCOM 时不会丢。
    """
    result = ParseResult()
    values = parse_qcom_text(text)
    if not values:
        return result
    packets, problems = split_qcom_packets(values)
    for head, payload in packets:
        if not payload:
            problems.append("有一包 tx_len=0，没有 DCS 命令，已跳过")
            continue
        result.append(InitcodeEntry(
            kind_of(head[0]), payload[0], payload[1:],
            raw=" ".join("{:02X}".format(v) for v in head + payload),
            header=head[0], wait=head[4], last=head[1]))
    result.error = "\n".join(problems)
    return result


def validate_qcom_array(values):
    """逐包校验 QCOM 数组，返回 (包数, 问题列表)。

    空问题列表 = 每包都满足「总长 = 7 + tx_len」。
    """
    packets, problems = split_qcom_packets(values)
    return len(packets), problems


# =====================================================================
# REGS.WRITE(addr, dtype, payload...) —— 一字板调试脚本里的写法
#
#   REGS.WRITE(0,0x39,0x03,0x01)        // addr, 块类型, 负载…
#
# 第一个参数是寄存器/通道号（一般是 0），**不进 initcode**；
# 第二个是原包类型（0x39 长包写等）——**只作为参考，不直接抄进输出**：
# 输出包头统一按负载字节数重推（见 block_header；1→0x05 / 2→0x15 / ≥3→0x39），
# 这样六种输入格式的产品口径完全一致。其余字节是负载，
# 负载第一个字节是 DCS 命令、剩下是参数——和 mipi.write 是一回事。
#
# 一条语句从 `REGS.WRITE(` 到配对的 `)` 结束，**允许跨行**：
# DSC PPS 那种一百多字节的长行贴进来一定会被折行，甚至把 `0x2A`
# 拆成 `0x2` + 换行 + `A`，所以参数切分前要把空白全部去掉。
# =====================================================================

_REGS_WRITE_RE = re.compile(
    r"^\s*REGS\s*\.\s*WRITE\s*\(", re.IGNORECASE | re.MULTILINE)


def _regs_tokens(body):
    """把括号里的参数切成字符串 token。

    先去掉所有空白再按逗号切：折行（包括把 `0x2A` 拆成 `0x2`+换行+`A`）
    会自动拼回去；没有逗号的写法退回按空白切。
    """
    compact = re.sub(r"\s+", "", body)
    if "," in compact:
        return [token for token in compact.split(",") if token]
    return [token for token in body.split() if token]


def parse_regs_write(text):
    """把 `REGS.WRITE(addr,dtype,payload...)` 清单转成 initcode 条目。

    只解析以 REGS.WRITE 开头的语句；注释、空行、别的日志一律丢弃。
    语句可以跨行（长 PPS 必然被折行）。解析失败不抛异常，问题写进 .error。
    """
    result = ParseResult()
    if not text or not text.strip():
        return result

    # 先按行去掉注释再拼回去：注释里的括号不该参与配对
    joined = "\n".join(code for _lineno, code, _raw in _strip_comments(text))

    problems = []
    entries = []
    index = 0
    while True:
        match = _REGS_WRITE_RE.search(joined, index)
        if match is None:
            break

        start = match.end()                       # 指向 '(' 之后
        depth = 1
        pos = start
        while pos < len(joined) and depth:
            char = joined[pos]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            pos += 1
        if depth:
            problems.append(
                "第 {} 条 REGS.WRITE 没有配对的 ')'，内容被截断了".format(
                    len(entries) + 1))
            break

        body = joined[start:pos - 1]
        lineno = joined.count("\n", 0, match.start()) + 1
        raw = re.sub(r"\s+", " ", joined[match.start():pos]).strip()
        if len(raw) > 60:
            raw = raw[:57] + "…"
        index = pos

        tokens = _regs_tokens(body)
        values = []
        bad = None
        for token in tokens:
            try:
                value = int(token, 16)
            except ValueError:
                bad = token
                break
            if not 0 <= value <= 0xFF:
                bad = token
                break
            values.append(value)
        if bad is not None:
            problems.append(
                "第 {} 行有非法参数 {}（要 0x00..0xff）".format(lineno, bad))
            continue
        if len(values) < 3:
            problems.append(
                "第 {} 行参数不足：需要 addr、块类型、至少 1 个负载字节".format(
                    lineno))
            continue

        # values[0] 是寄存器/通道号，丢弃
        header = values[1]
        payload = values[2:]
        if len(payload) > 0xFF:
            problems.append(
                "第 {} 行负载 {} 字节，超过长度字节上限 255".format(
                    lineno, len(payload)))
            continue

        entries.append(InitcodeEntry(
            kind_of(header), payload[0], payload[1:],
            raw=raw, header=header))

    result.extend(entries)
    result.error = "\n".join(problems)
    return result


def describe_entry(index, entry):
    """一行可读说明：第 N 条 · 类型 · 命令 0x?? · 参数 m 个 · 原始行。"""
    kind, cmd, params = entry
    raw = getattr(entry, "raw", "") or "—"
    return "第 {} 条 · {} · 命令 0x{:02x} · 参数 {} 个 · 原始行 {}".format(
        index, describe_type(getattr(entry, "header", 0)), int(cmd) & 0xff,
        len(params), raw)


def format_list(entries):
    """把解析结果整理成「一条一行」的清单文本。"""
    return "\n".join(describe_entry(index, entry)
                     for index, entry in enumerate(entries, 1))


def summarize_entries(entries):
    """一句话统计解析结果，例如「共 3 条 / 12 字节：DCS 长包写 1 条，短包写 2 条」。"""
    entries = list(entries)
    if not entries:
        return "没有解析到 initcode 数据。"
    order = []
    counts = {}
    total_bytes = 0
    for entry in entries:
        # 一条 = 3 字节包头 + 1 字节长度 + (1 命令 + N 参数)
        total_bytes += 4 + 1 + len(entry[2])
        text = describe_type(getattr(entry, "header", 0))
        if text not in counts:
            counts[text] = 0
            order.append(text)
        counts[text] += 1
    return "共 {} 条 / {} 字节：{}".format(
        len(entries), total_bytes,
        "，".join("{} {} 条".format(t, counts[t]) for t in order))


class InitcodeBuilderPage(BaseToolPage, Ui_InitcodeBuilder):
    def __init__(self, parent=None):
        super(InitcodeBuilderPage, self).__init__(parent)
        self.setupUi(self)

        self.textEdit.setPlaceholderText(
            "Enter hex WriteAddr/WriteData strings\n**********\nWriteAddr(0x1a)\n"
            "WriteData(0x2b)\nWriteData(0x3c)\nWriteData(0x4d)\nWriteData(0x5e)\n"
            "**********\n只解析以 WriteAddr( / WriteData( 开头的行，其余自动丢弃")
        self.textEdit_2.setReadOnly(True)
        self.textEdit_2.setPlaceholderText(
            "→ 生成结果（只读）\n(e.g. 0x39,0x00,0x00,0x05,0x1a,0x2b,0x3c,0x4d,0x5e)")
        self.textEdit_2.setToolTip("左边输入 → 点「Build」→ 结果落在这里，可直接复制或保存")
        self.lineEdit.setPlaceholderText("GEN_WR")
        self.format_hint.setProperty("hint", True)

        # .ui 里两个文本框写死了 minimumHeight=260；多出状态行后，小窗口（1280×800）
        # 的竖向空间不够，布局会把 format_hint 压到文本框上（实测重叠 12px）。
        # 这里允许它们缩到 160，大窗口仍会自动长回原来的高度。
        self.textEdit.setMinimumHeight(160)
        self.textEdit_2.setMinimumHeight(160)
        # 一行就是一条 initcode：开着自动换行时，一条 30+ 字节的包会被折成两三行，
        # 视觉上分不清每条从哪开始（用户 2026-12-10 反馈）。关掉换行改用横向滚动。
        for edit in (self.textEdit, self.textEdit_2,
                     self.reverse_input, self.reverse_output):
            edit.setLineWrapMode(QTextEdit.NoWrap)

        # 生成结果的状态行（格式提示归 format_hint，这里只放「生成了多少 / 丢了多少」）。
        # 插到 format_hint 下面，不挪其它控件。
        self.build_status = QLabel(self)
        self.build_status.setProperty("hint", True)
        self.build_status.setWordWrap(True)
        self.build_status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.build_status.clear()
        hint_index = self.verticalLayout.indexOf(self.format_hint)
        self.verticalLayout.insertWidget(
            hint_index + 1 if hint_index >= 0 else 1, self.build_status)

        self.radioButton.setChecked(True)
        self.lineEdit.setEnabled(False)          # 只有 GEN_WR 格式才用得上指令名

        self.pushButton.clicked.connect(self.initcodebuilder_1)
        self.pushButton_clear.clicked.connect(self.on_clear)
        self.pushButton_copy.clicked.connect(self.on_copy)

        self.radioButton.clicked.connect(self.select_command)
        self.radioButton_2.clicked.connect(self.select_command)
        self.radioButton_3.clicked.connect(self.select_command)
        self.radioButton_4.clicked.connect(self.select_command)
        self.radioButton_5.clicked.connect(self.select_command)
        self.radioButton_6.clicked.connect(self.select_command)

        # 反向解析区块（控件本体在 ui_initcode_builder.py 里创建）
        self._reverse_entries = []
        self.reverse_input.setPlaceholderText(
            "粘贴已生成的 initcode，例如：\n"
            "0x39,0x00,0x00,0x05,0x1a,0x2b,0x3c,0x4d,0x5e,\n"
            "也认 C 数组 {0x39,0x00,…}、裸十六进制 39 00 00 05、"
            "adb dcs 写命令以及 // 与 /* */ 注释")
        for style_key, style_label in STYLE_LABELS:
            self.combo_reverse_style.addItem(style_label, style_key)
        self.reverse_list.setPlaceholderText(
            "解析清单：第 N 条 · 类型 · 命令 0x?? · 参数 m 个 · 原始行")
        self.reverse_output.setPlaceholderText("按选定的输出格式生成，可直接对照屏体 spec")
        self._set_reverse_status("等待输入：粘贴 initcode 后点「解析」", "muted")

        self.pushButton_parse.clicked.connect(self.on_reverse_parse)
        self.pushButton_qcom_check.clicked.connect(self.on_validate_qcom)
        self.pushButton_reverse_copy.clicked.connect(self.on_reverse_copy)
        self.pushButton_output_copy.clicked.connect(self.on_output_copy)
        self.pushButton_reverse_clear.clicked.connect(self.on_reverse_clear)
        self.combo_reverse_style.currentIndexChanged.connect(self.on_reverse_style_changed)

        # ---- 顶栏：复制语义、示例 / 载入 / 保存、行尾逗号（P1/P2） ----
        self.pushButton_copy.setText("复制 initcode")
        self.pushButton_copy.setToolTip("把右侧生成的 initcode 复制到剪贴板")
        # 格式卡里的两条分隔线只起视觉分组作用，实测把 6 个格式切成了不均匀的几段
        self.line.setVisible(False)
        self.line_2.setVisible(False)
        self.gridLayout_2.setVerticalSpacing(6)
        # .ui 的 groupBox 标题「命令格式」会占掉顶部一条（QSS 里 margin-top 10 +
        # padding-top 14 是给标题让位的），卡片内容因此比左边文本框低 24px。
        # 去掉标题后把这部分让位也去掉，边框和首行才真正与左侧对齐。
        self.groupBox.setTitle("")
        self.groupBox.setStyleSheet("QGroupBox { margin-top: 0px; padding: 0px; }")
        self.gridLayout_2.setContentsMargins(12, 10, 12, 10)

        self._output_raw = ""
        self._reverse_raw = ""

        # 第二排按钮：示例 / 载入 / 保存 / 行尾逗号。
        # 放在新的一行而不是塞进 Build 那行 —— 五个控件并排会把页面最小宽度
        # 从 666 撑到 919，1100 宽窗口就放不下了。
        self.buttonLayout_aux = QHBoxLayout()
        self.buttonLayout_aux.setSpacing(8)
        self.verticalLayout.addLayout(self.buttonLayout_aux)

        self.pushButton_sample = W.soft_button("填入示例", parent=self)
        self.pushButton_sample.setToolTip("按当前格式填一段可直接生成的示例")
        self.pushButton_sample.clicked.connect(self.on_fill_sample)
        self.buttonLayout_aux.addWidget(self.pushButton_sample)

        self.pushButton_load = W.soft_button("载入…", parent=self)
        self.pushButton_load.setToolTip("从 txt / c / h 文件读入待转换内容")
        self.pushButton_load.clicked.connect(self.on_load_file)
        self.buttonLayout_aux.addWidget(self.pushButton_load)

        self.pushButton_save = W.soft_button("保存输出…", parent=self)
        self.pushButton_save.setToolTip("把生成的 initcode 存成文件")
        self.pushButton_save.clicked.connect(self.on_save_output)
        self.buttonLayout_aux.addWidget(self.pushButton_save)

        self.check_keep_comma = QCheckBox("行尾逗号", self)
        self.check_keep_comma.setChecked(True)
        self.check_keep_comma.setToolTip(
            "关掉后输出行尾不带逗号（往 C 数组里贴时可少一步手工删）")
        self.check_keep_comma.toggled.connect(self._on_comma_toggled)
        self.buttonLayout_aux.addWidget(self.check_keep_comma)
        self.buttonLayout_aux.addStretch()

        QShortcut(QKeySequence("Ctrl+Return"), self, self._run_build)
        QShortcut(QKeySequence("Ctrl+Enter"), self, self._run_build)
        QShortcut(QKeySequence("Ctrl+Shift+C"), self, self.on_output_copy)

    def on_clear(self):
        self.clear_textedits(self.textEdit, self.textEdit_2)
        self._output_raw = ""
        self._clear_build_status()

    def on_reverse_clear(self):
        """清空反向解析区（输入 / 清单 / 输出 / 状态）。"""
        self.reverse_input.clear()
        self.reverse_list.clear()
        self.reverse_output.clear()
        self._reverse_entries = []
        self._reverse_raw = ""
        self._set_reverse_status("等待输入：粘贴 initcode 后点「解析」", "muted")

    def on_copy(self):
        self.copy_to_clipboard(self.textEdit_2)

    # ---------- 生成状态（生成多少 / 丢了多少） ----------

    def _clear_build_status(self):
        if hasattr(self, "build_status"):
            self.build_status.clear()
            self.build_status.setToolTip("")

    def _show_status_text(self, text, tooltip="", tone="muted"):
        """状态行统一入口：文本 + tooltip + 颜色（ok/warn/bad/muted）。"""
        colors = {"ok": theme.SUCCESS, "warn": theme.WARNING,
                  "bad": theme.DANGER, "muted": theme.TEXT_MUTED}
        self.build_status.setText(text)
        self.build_status.setToolTip(tooltip)
        self.build_status.setStyleSheet(
            "color: {}; font-size: 12px; background: transparent;".format(
                colors.get(tone, theme.TEXT_MUTED)))

    def _set_build_status(self, entries, matched, total, dropped, problems=""):
        """一行摘要 + tooltip 全文：丢了多少行、问题在哪。

        format_hint 只负责「当前格式」，状态一律写这里，避免两边互相覆盖。
        """
        problem_lines = [line for line in (problems or "").splitlines() if line.strip()]
        if not total:
            text = "没有可解析的内容（空输入或全是注释）"
            tone = "muted"
        elif not entries:
            if matched:
                text = "未生成 initcode：{} 行匹配到前缀，但都有问题".format(matched)
            else:
                text = "未生成 initcode：{} 行都不符合当前格式".format(total)
            tone = "bad"
        else:
            parts = ["已生成 {} 条".format(entries)]
            if matched and matched != entries:
                parts.append("参与解析 {} 行".format(matched))
            if dropped:
                parts.append("丢弃 {} 行".format(len(dropped)))
            elif not problem_lines:
                parts.append("没有丢弃行")
            if problem_lines:
                parts.append("有 {} 处问题".format(len(problem_lines)))
            text = " · ".join(parts)
            tone = "warn" if (dropped or problem_lines) else "ok"

        tooltip = []
        if dropped:
            brief, full = dropped_summary(dropped)
            text += "\n丢弃示例：{}".format(brief)
            tooltip.append("被丢弃的行：\n" + full)
        if problem_lines:
            tooltip.append("解析问题：\n" + "\n".join(problem_lines))
        self._show_status_text(text, "\n\n".join(tooltip), tone)

    # ---------- 顶栏按钮 / 快捷键 / 逗号 ----------

    def _current_index(self):
        radios = (self.radioButton, self.radioButton_2, self.radioButton_3,
                  self.radioButton_4, self.radioButton_5, self.radioButton_6)
        for index, radio in enumerate(radios, 1):
            if radio.isChecked():
                return index
        return 1

    def _run_build(self):
        """Ctrl+Enter：按当前选中的格式跑一次生成。"""
        index = self._current_index()
        builder = getattr(self, "initcodebuilder_{}".format(index), None)
        if builder is not None:
            builder()

    def on_fill_sample(self):
        sample = FORMAT_SAMPLES.get(self._current_index(), "")
        if not sample:
            return
        self.textEdit.setPlainText(sample)
        self._set_build_status(0, 0, 0, [])          # 清掉上一次的状态
        self.textEdit.setFocus()

    def on_load_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "载入待转换内容", "",
            "文本 / 源码 (*.txt *.c *.h *.log);;所有文件 (*.*)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError as exc:
            self._show_status_text("读取失败：{}".format(exc), tone="bad")
            return
        self.textEdit.setPlainText(text)
        self._show_status_text("已载入 {}（{} 行）".format(
            path, len(text.splitlines())), tone="ok")

    def on_save_output(self):
        text = self.textEdit_2.toPlainText()
        if not text.strip():
            self._show_status_text("还没有可保存的输出", "先点一次生成", "warn")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "保存 initcode", "initcode.txt",
            "文本 (*.txt);;C 源码 (*.c *.h);;所有文件 (*.*)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(text if text.endswith("\n") else text + "\n")
        except OSError as exc:
            self._show_status_text("保存失败：{}".format(exc), tone="bad")
            return
        self._show_status_text("已保存到 {}".format(path), tone="ok")

    def _apply_commas(self, text):
        """按「行尾逗号」开关处理输出文本（默认保留，与原行为一致）。"""
        if self.check_keep_comma.isChecked():
            return text or ""
        return "\n".join(line.rstrip().rstrip(",")
                         for line in (text or "").splitlines())

    def _set_output_text(self, text):
        """正向生成统一出口：记住原始文本，按逗号开关渲染。"""
        self._output_raw = text or ""
        self.textEdit_2.setPlainText(self._apply_commas(self._output_raw))

    def _on_comma_toggled(self, _checked):
        self.textEdit_2.setPlainText(self._apply_commas(self._output_raw))
        if self._reverse_raw:
            self.reverse_output.setPlainText(self._apply_commas(self._reverse_raw))


    # ================= 反向解析：initcode → DCS 命令 + 参数 =================

    def on_reverse_parse(self):
        """解析左边输入框里的 initcode，列出 DCS 命令与参数，并按格式输出。"""
        try:
            result = parse_initcode(self.reverse_input.toPlainText())
        except Exception as exc:                      # 兜底：绝不让异常冒到界面
            self._reverse_entries = []
            self.reverse_list.setPlainText("解析失败：{}".format(exc))
            self.reverse_output.clear()
            self._set_reverse_status("解析失败：{}".format(exc), "bad")
            return

        self._reverse_entries = list(result)
        if not self._reverse_entries:
            self.reverse_list.setPlainText(
                result.error or "没有解析到 initcode 数据。")
            self.reverse_output.clear()
            self._set_reverse_status(
                result.error or "没有解析到 initcode 数据。",
                "warn" if result.error else "muted")
            return

        self.reverse_list.setPlainText(format_list(self._reverse_entries))
        self._render_reverse_output()
        summary = summarize_entries(self._reverse_entries)
        if result.error:
            self._set_reverse_status("{}；解析中有问题：{}".format(summary, result.error),
                                     "warn")
        else:
            self._set_reverse_status(summary, "ok")

    def on_reverse_style_changed(self):
        """切换输出格式：只重画右边输出，不用重新解析。"""
        self._render_reverse_output()

    def on_reverse_copy(self):
        """复制解析清单。"""
        self.copy_to_clipboard(self.reverse_list)

    def on_output_copy(self):
        """复制按当前格式生成的 initcode。"""
        self.copy_to_clipboard(self.reverse_output)

    def on_validate_qcom(self):
        """把输入当作 QCOM DSI 命令数组逐包校验（包长必须 = 7 + tx_len）。

        校验通过时顺手把包解析成条目放进 `self._reverse_entries`，
        这样切到「QCOM 数组」输出格式再生成，能原样还原（含 post_wait）。
        """
        values = parse_qcom_text(self.reverse_input.toPlainText())
        if not values:
            self.reverse_list.setPlainText("没有读到字节：先粘贴 QCOM 数组")
            self._set_reverse_status("没有读到字节", "muted")
            return (0, [])

        packets, problems = validate_qcom_array(values)
        lines = []
        if not problems:
            entries = parse_qcom_array(self.reverse_input.toPlainText())
            self._reverse_entries = list(entries)
            for index, entry in enumerate(entries, 1):
                wait = getattr(entry, "wait", 0)
                lines.append(
                    "第 {} 包 · dtype 0x{:02x} · 命令 0x{:02x} · 参数 {} 个"
                    "{}".format(
                        index, getattr(entry, "header", 0) or 0,
                        int(entry[1]) & 0xff, len(entry[2]),
                        " · 等待 {} ms".format(wait) if wait else ""))
            self._render_reverse_output()

        if problems:
            self.reverse_list.setPlainText(
                "共 {} 字节，识别 {} 包，发现 {} 处问题：\n{}".format(
                    len(values), packets, len(problems), "\n".join(problems)))
            self._set_reverse_status(
                "QCOM 数组有 {} 处问题：{}".format(len(problems), problems[0]),
                "warn")
        else:
            self.reverse_list.setPlainText(
                "共 {} 字节，{} 包，逐包对齐（每包 = 7 + tx_len），没有发现问题。\n"
                "{}".format(len(values), packets, "\n".join(lines)))
            self._set_reverse_status(
                "QCOM 数组对齐正常（{} 包）".format(packets), "ok")
        return packets, problems

    def _render_reverse_output(self):
        style = self.combo_reverse_style.currentData() or STYLE_BYTE
        self._reverse_raw = format_as(self._reverse_entries, style)
        self.reverse_output.setPlainText(self._apply_commas(self._reverse_raw))

    def _set_reverse_status(self, text, tone="muted"):
        """状态提示：ok / warn / bad / muted，颜色只用 theme 里的 token。"""
        colors = {"ok": theme.SUCCESS, "warn": theme.WARNING,
                  "bad": theme.DANGER, "muted": theme.TEXT_MUTED}
        self.reverse_status.setText(text)
        self.reverse_status.setStyleSheet(
            "color: {}; font-size: 12px; background: transparent;".format(
                colors.get(tone, theme.TEXT_MUTED)))

    def select_command(self):
        """根据选中的单选按钮更新文本框和连接的槽函数"""
        self.textEdit.clear()
        self.textEdit_2.clear()
        self._clear_build_status()

        # 断开 build 按钮的所有连接
        try:
            self.pushButton.clicked.disconnect()
        except TypeError:
            pass

        if self.radioButton.isChecked():
            self.format_hint.setText("当前格式: WriteAddr")
            self.lineEdit.setEnabled(False)
            self.textEdit.setPlaceholderText(
                "Enter hex WriteAddr/WriteData strings\n**********\nWriteAddr(0x1a)\n"
                "WriteData(0x2b)\nWriteData(0x3c)\nWriteData(0x4d)\nWriteData(0x5e)\n"
                "**********\n只解析以 WriteAddr( / WriteData( 开头的行，"
                "其余（# 与 // 注释、空行、别的日志）自动丢弃")
            self.pushButton.clicked.connect(self.initcodebuilder_1)
        elif self.radioButton_2.isChecked():
            self.format_hint.setText("当前格式: Write(Command)")
            self.lineEdit.setEnabled(False)
            self.textEdit.setPlaceholderText(
                "Enter hex Write(Command,0xxx)strings\n**********\nWrite(Command,0x1a);\n"
                "Write(Parameter,0x2b);\nWrite(Parameter,0x3c);\nWrite(Parameter,0x4d);\n"
                "Write(Parameter,0x5e);\n"
                "**********\n只解析以 Write(Command, / Write(Parameter, 开头的行，"
                "其余自动丢弃")
            self.pushButton.clicked.connect(self.initcodebuilder_2)
        elif self.radioButton_3.isChecked():
            self.format_hint.setText("当前格式: Rxx")
            self.lineEdit.setEnabled(False)
            self.textEdit.setPlaceholderText(
                "Enter hex Rxx strings\n**********\nR1a 2b 3c 4d 5e\n"
                "**********\n只解析以 R + 十六进制字节开头的行，其余自动丢弃")
            self.pushButton.clicked.connect(self.initcodebuilder_3)
        elif self.radioButton_4.isChecked():
            self.format_hint.setText("当前格式: GEN_WR")
            self.lineEdit.setEnabled(True)
            self.textEdit.setPlaceholderText(
                "Enter hex GEN_WR strings\n**********\nGEN_WR(0x1a,0x2b,0x3c,0x4d,0x5e);\n"
                "**********\n只解析以右侧指令名（默认 GEN_WR）+ ( 开头的行，其余自动丢弃")
            self.pushButton.clicked.connect(self.initcodebuilder_4)
        elif self.radioButton_5.isChecked():
            self.format_hint.setText("当前格式: mipi.write")
            self.lineEdit.setEnabled(False)
            self.textEdit.setPlaceholderText(
                "Enter mipi.write strings\n**********\n"
                "mipi.write 0x39 0xD7 0x10 0x0C 0x36 0x19 0x90 0x90\n"
                "mipi.write 0x29 0x75 0x03 0x04\n**********\n"
                "只解析以 mipi.write 开头的行；# 与 // 注释、空行、别的前缀"
                "（含日志时间戳）一律丢弃。输出包头按负载字节数重推："
                "1→0x05、2→0x15、≥3→0x39")
            self.pushButton.clicked.connect(self.initcodebuilder_5)
        elif self.radioButton_6.isChecked():
            self.format_hint.setText("当前格式: REGS.WRITE")
            self.lineEdit.setEnabled(False)
            self.textEdit.setPlaceholderText(
                "Enter REGS.WRITE strings\n**********\n"
                "REGS.WRITE(0,0x39,0x03,0x01)   // 块内注释会被忽略\n"
                "REGS.WRITE(0,0x39,0x53,0x28)\n"
                "REGS.WRITE(0,0x39,0x70,0x11,0x00,…)  // 长 PPS 折行也能认\n"
                "**********\n"
                "第一个参数是寄存器/通道号，不进 initcode；第二个是原包类型"
                "（只作参考）。输出包头按负载字节数重推：1→0x05、2→0x15、"
                "≥3→0x39。只解析 REGS.WRITE 开头的语句，其余自动丢弃")
            self.pushButton.clicked.connect(self.initcodebuilder_6)

    def initcodebuilder_1(self):
        """处理 WriteAddr / WriteData 格式。

        只解析以 WriteAddr( / WriteData( 开头的行；# 注释、// 注释、空行、
        别的日志片段一律直接丢弃。
        """
        output_rows = []
        current = None
        values = []

        def flush():
            if current is not None:
                output_rows.append(_initcode_row(current, values))

        for _lineno, line, _raw in _prefix_lines(
                self.textEdit.toPlainText(), _PREFIX_WRITEADDR):
            name, _, rest = line.partition("(")
            value = _byte_text(rest.split(")")[0])
            if value is None:
                continue
            if name.strip().lower() == "writeaddr":
                flush()
                current, values = value, []
            elif current is not None:          # WriteData 要跟在 WriteAddr 后面
                values.append(value)
        flush()
        self._set_output_text("\n".join(output_rows))
        total, matched, dropped = line_stats(
            self.textEdit.toPlainText(), _PREFIX_WRITEADDR)
        self._set_build_status(len(output_rows), matched, total, dropped)

    def initcodebuilder_2(self):
        """处理 Write(Command) / Write(Parameter) 格式。

        只解析以 Write(Command, / Write(Parameter, 开头的行，其余直接丢弃。
        """
        output_rows = []
        current = None
        values = []

        def flush():
            if current is not None:
                output_rows.append(_initcode_row(current, values))

        for _lineno, line, _raw in _prefix_lines(
                self.textEdit.toPlainText(), _PREFIX_WRITE_COMMAND):
            kind, _, rest = line.split("(", 1)[1].partition(",")
            value = _byte_text(rest.split(")")[0])
            if value is None:
                continue
            if kind.strip().lower() == "command":
                flush()
                current, values = value, []
            elif current is not None:          # Parameter 要跟在 Command 后面
                values.append(value)
        flush()
        self._set_output_text("\n".join(output_rows))
        total, matched, dropped = line_stats(
            self.textEdit.toPlainText(), _PREFIX_WRITE_COMMAND)
        self._set_build_status(len(output_rows), matched, total, dropped)

    def initcodebuilder_3(self):
        """处理 Rxx 格式。

        只解析以 R + 1~2 位十六进制字节开头的行（R1a 2b 3c）；其余直接丢弃。
        以前是先把全文的 "R" 全删掉再逐行切，粘一段混合文本时会连别的字母一起
        吃进来，现在按行首前缀卡住。
        """
        output_rows = []
        for _lineno, line, _raw in _prefix_lines(
                self.textEdit.toPlainText(), _PREFIX_RXX):
            values = [_byte_text(token) for token in line[1:].split()]
            values = [value for value in values if value is not None]
            if not values:
                continue
            output_rows.append(_initcode_row(values[0], values[1:]))
        self._set_output_text("\n".join(output_rows))
        total, matched, dropped = line_stats(
            self.textEdit.toPlainText(), _PREFIX_RXX)
        self._set_build_status(len(output_rows), matched, total, dropped)

    def initcodebuilder_4(self):
        """处理 GEN_WR 等格式。

        指令名可在右侧输入框里改（逗号分隔多个，默认 GEN_WR）。只解析以这些
        指令名 + "(" 开头的行，其余直接丢弃——以前没匹配上的行会原样透传到
        输出里，粘一段混合文本时输出会跟着脏。
        """
        names = [name.strip() for name in
                 (self.lineEdit.text() or "GEN_WR").split(",") if name.strip()]
        if not names:
            names = ["GEN_WR"]
        output_rows = []
        for _lineno, line, _raw in _prefix_lines(
                self.textEdit.toPlainText(), _instruction_re(names)):
            body = line.split("(", 1)[1].split(")", 1)[0]
            values = [_byte_text(token) for token in body.split(",")]
            values = [value for value in values if value is not None]
            if not values:
                continue
            output_rows.append(_initcode_row(values[0], values[1:]))
        self._set_output_text("\n".join(output_rows))
        total, matched, dropped = line_stats(
            self.textEdit.toPlainText(), _instruction_re(names))
        self._set_build_status(len(output_rows), matched, total, dropped)

    def initcodebuilder_5(self):
        """处理 mipi.write 格式：一行一条命令 → 一条 initcode。

        行首那个字节是**原始包类型**，只用来切出负载，**不抄进输出**：
        输出包头统一按负载字节数重推（1→0x05 / 2→0x15 / ≥3→0x39），
        保证和另外五种输入格式的产物口径一致。
        有问题的行不会静默丢掉——条数照样生成，问题写在格式提示里。
        """
        result = parse_mipi_write(self.textEdit.toPlainText())
        entries = list(result)
        self._set_output_text("\n".join(to_dcs(entry) for entry in entries))
        total, matched, dropped = line_stats(
            self.textEdit.toPlainText(), _MIPI_WRITE_RE)
        self._set_build_status(len(entries), matched, total, dropped, result.error)

    def initcodebuilder_6(self):
        """处理 REGS.WRITE 格式：一条语句 → 一条 initcode。

        第一个参数（寄存器/通道号）丢弃；第二个是原包类型，只作参考，
        **不抄进输出**——包头统一按负载字节数重推（1→0x05 / 2→0x15 / ≥3→0x39）。
        语句可跨行（长 PPS 一定被折行），解析器内部已处理。
        """
        result = parse_regs_write(self.textEdit.toPlainText())
        entries = list(result)
        self._set_output_text("\n".join(to_dcs(entry) for entry in entries))
        total, matched, dropped = regs_line_stats(self.textEdit.toPlainText())
        self._set_build_status(len(entries), matched, total, dropped, result.error)
