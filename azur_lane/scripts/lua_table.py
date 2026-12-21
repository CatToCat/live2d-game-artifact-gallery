"""极简 Lua 表字面量解析器，用于读取 AzurLaneLuaScripts 导出的配置表。

支持的语句形态（两种导出风格都覆盖）：
    _G.pg.base.<table>[<id>] = { ... }        # sharecfgdata/*.lua（大表，顶格）
    pg.base.<table>[<id>] = { ... }           # sharecfg/*.lua（包在 function 里，缩进）
    pg.base.<table>.<key> = { ... }           # character_voice 等以字符串为键的表

只解析表字面量本身（字符串 / 数字 / true / false / nil / 嵌套表），不执行任何 Lua。
"""
import re

_HEAD = r"(?:_G\.)?pg\.base\.%s(?:\[(-?\d+)\]|\.(\w+))\s*=\s*\{"
_TOKEN = re.compile(r"""
    \s*(?:
      (?P<str>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
     |(?P<num>-?(?:0[xX][0-9a-fA-F]+|\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+))
     |(?P<name>[A-Za-z_]\w*)
     |(?P<sym>[{}\[\]=,;])
    )""", re.S | re.X)
_ESC = re.compile(rb"\\(\d{1,3}|x[0-9a-fA-F]{2}|.)", re.S)
_ESC_MAP = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"a": b"\a", b"b": b"\b", b"f": b"\f", b"v": b"\v"}


def _unescape(body):
    if "\\" not in body:
        return body

    def rep(m):
        e = m.group(1)
        if e[:1].isdigit():
            return bytes([int(e) & 0xFF])
        if e[:1] == b"x":
            return bytes([int(e[1:], 16)])
        return _ESC_MAP.get(e, e)

    return _ESC.sub(rep, body.encode("utf-8")).decode("utf-8", "replace")


class _Parser:
    def __init__(self, src, pos):
        self.src, self.pos = src, pos

    def next(self):
        m = _TOKEN.match(self.src, self.pos)
        if not m:
            raise ValueError(f"Lua 解析失败 @ {self.pos}: {self.src[self.pos:self.pos + 40]!r}")
        self.pos = m.end()
        return m.lastgroup, m.group(m.lastgroup)

    def peek(self):
        m = _TOKEN.match(self.src, self.pos)
        return (m.lastgroup, m.group(m.lastgroup)) if m else (None, None)

    def value(self, tok=None):
        kind, v = tok or self.next()
        if kind == "str":
            return _unescape(v[1:-1])
        if kind == "num":
            if v.lower().startswith(("0x", "-0x")):
                return int(v, 16)
            return float(v) if any(c in v for c in ".eE") else int(v)
        if kind == "name":
            return {"true": True, "false": False, "nil": None}.get(v, v)
        if v == "{":
            return self.table()
        raise ValueError(f"意外的符号 {v!r} @ {self.pos}")

    def table(self):
        """已消费 '{'。全是顺序元素时返回 list，否则返回 dict。"""
        d, arr = {}, []
        while True:
            kind, v = self.next()
            if v == "}":
                break
            if v in (",", ";"):
                continue
            if v == "[":
                key = self.value()
                self.next()                      # ]
                self.next()                      # =
                d[key] = self.value()
            elif kind == "name" and self.peek()[1] == "=":
                self.next()
                d[v] = self.value()
            else:
                arr.append(self.value((kind, v)))
        if not d:
            return arr
        for i, x in enumerate(arr, 1):
            d.setdefault(i, x)
        return d


def parse_table(src, table):
    """返回 {id 或 key: dict}。"""
    out = {}
    for m in re.finditer(_HEAD % re.escape(table), src):
        key = int(m.group(1)) if m.group(1) is not None else m.group(2)
        p = _Parser(src, m.end())
        out[key] = p.table()
    return out


def parse_file(path, table):
    with open(path, encoding="utf-8") as f:
        return parse_table(f.read(), table)


def parse_all_list(src, table):
    """读取 `pg.<table>.all = { ... }`（游戏内的顺序表）。"""
    m = re.search(r"pg\.%s\.all\s*=\s*\{" % re.escape(table), src)
    if not m:
        return []
    return _Parser(src, m.end()).table()
