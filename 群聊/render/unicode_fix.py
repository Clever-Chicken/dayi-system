#!/usr/bin/env python3
"""第 1 条纯文字的 Unicode 兜底转写（决策第 74 条）。只用标准库，能单独 import：会话 4 的插件读到 <<<CARD 先发文字时调它，
render_reply.py 写 text.txt 前也调它。

    from unicode_fix import fix_text
    text, changes = fix_text(text)      # changes：[{"line": 行号, "before": 原行, "after": 新行}]

    python3 unicode_fix.py 文件...       # 打印每个文件改了哪些行

只转改了也不会变意思的写法：
- ½ ¼ ¾ ⅓ ⅔ ⅛（和别的 Unicode 分数字符）写成 1/2：
  - 两边都在安全名单里才直接写：前面是行首、空格、汉字和全角标点、= + − · < > 和左括号，后面是行尾、空格、汉字和全角标点、
    = + − · < > 和右括号；比如 斜率 ½，→ 斜率 1/2，、(−½)ᵏ → (−1/2)ᵏ；
  - 别的一律加括号：½F(ω) → (1/2)F(ω)、½|X(ω)|² → (1/2)|X(ω)|²、√½ → √(1/2)、2×½ → 2×(1/2)；
    隔一个空格挨着字母、数字、括号的也加：½ r(t) → (1/2) r(t)；
  - 前面紧挨数字的（3½ 是带分数）不转，记进 skipped。
- 积分上下限写成 ∫[a→b]：∫₀¹、∫₀^∞、∫₀^{+∞}、∫_(a)^(b)、∫_{a}^{b}，以及下标串、上标串、_x、^x 的组合；上下限要都有、都认得出才转。
  _x、^x 只认 ±∞、一个数或一个字母，而且上限后面得是空白、行尾或汉字：∫₀^2π、∫₀^T/2、∫₀^t₀ 这种认不全的不转。
  限里的 0₋、0_-、0^- 写成 0⁻（0₊ 同理）。
- 0₋、0₊ 写成 0⁻、0⁺（前面紧挨数字或小数点的不转）。
Σ、lim、下标这几种程序判断不准，不转。转两遍和转一遍结果一样。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

FRACS = {"½": "1/2", "⅓": "1/3", "⅔": "2/3", "¼": "1/4", "¾": "3/4", "⅕": "1/5", "⅖": "2/5", "⅗": "3/5", "⅘": "4/5",
         "⅙": "1/6", "⅚": "5/6", "⅐": "1/7", "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8", "⅑": "1/9", "⅒": "1/10"}
SUB = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜᵢᵣᵤᵥⱼᵦᵧᵨᵩᵪ", "0123456789+−=()aeoxhklmnpstiruvjβγρφχ"))
SUP = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱᵃᵇᶜᵈᵉᶠᵍʰʲᵏˡᵐᵒᵖʳˢᵗᵘᵛʷˣʸᶻᵝᵞᵟᵠᵡᶿ", "0123456789+−=()niabcdefghjklmoprstuvwxyzβγδφχθ"))
_SUBS, _SUPS = "".join(SUB), "".join(SUP)

_FRAC = re.compile("[" + "".join(FRACS) + "]")
_END = r"(?=\s|$|[\u2e80-\uffff])"   # 单个数或字母当限时，后面得是空白、行尾或汉字（∫₀^2π、∫₀^T/2、∫₀^t₀ 不认）
_LOW = (r"(?:(?P<ls>[" + _SUBS + r"]+)|_\{(?P<lb>[^{}\n]+)\}|_\((?P<lp>[^()\n]+)\)"
        r"|_(?P<l1>[+\-−]?(?:∞|\d+(?:\.\d+)?|[A-Za-z])(?=\^|[" + _SUPS + r"])))")
_UP = (r"(?:(?P<us>[" + _SUPS + r"]+)|\^\{(?P<ub>[^{}\n]+)\}|\^\((?P<up>[^()\n]+)\)"
       r"|\^(?P<u1>[+\-−]?∞|[+\-−]?(?:\d+(?:\.\d+)?|[A-Za-z])" + _END + r"))")
_INT = re.compile("∫" + _LOW + _UP)
_ZERO = re.compile(r"(?<![0-9.])0([₋₊])(?![" + _SUBS + "])")
_ZLIM = re.compile(r"0(?:[₋₊]|[_^][-+−]|[_^]\{[-+−]\})")


def _latin(c: str) -> bool:
    """字母（拉丁、希腊）或数字；汉字不算。"""
    return bool(c) and (c.isdigit() or (c.isalpha() and ord(c) < 0x2E80))


def _has(chars: str, c: str) -> bool:
    """c 是 chars 里的一个字符；空串不算（"" in "abc" 是 True）。"""
    return len(c) == 1 and c in chars


def _limit(s: str) -> str:
    """积分限里的 0₋、0_-、0^-、0_{-} 写成 0⁻（+ 同理）。"""
    return _ZLIM.sub(lambda m: "0⁻" if m.group(0)[-1] in "₋-−" or m.group(0).endswith(("-}", "−}")) else "0⁺", s)


def _bound(m: re.Match, sub: str, br: str, par: str, one: str, table: dict) -> str:
    if m.group(sub):
        raw = m.group(sub)
        if raw.endswith(("₀₋", "₀₊")) and table is SUB:   # 下标串末尾的 ₀₋：是 0⁻ 不是 0−
            return "".join(table[c] for c in raw[:-2]) + ("0⁻" if raw[-1] == "₋" else "0⁺")
        return "".join(table[c] for c in raw)
    return _limit((m.group(br) or m.group(par) or m.group(one)).strip())


def _integrals(line: str) -> str:
    def rep(m: re.Match) -> str:
        lo = _bound(m, "ls", "lb", "lp", "l1", SUB)
        hi = _bound(m, "us", "ub", "up", "u1", SUP)
        return f"∫[{lo}→{hi}]"
    return _INT.sub(rep, line)


_SAFE_PREV = " =+−-·<>≤≥≈≠±,([{"     # 分数前面是这些（或行首、汉字和全角标点）才可能不加括号
_SAFE_NEXT = " =+−-·<>≤≥≈≠,.)]}"     # 后面是这些（或行尾、汉字和全角标点）才可能不加括号


def _safe(c: str, chars: str) -> bool:
    return c == "" or c in chars or ord(c) >= 0x2E80


def _fracs(line: str, skipped: list[str]) -> str:
    """两边都在安全名单里才直接写 a/b，别的一律加括号（½|X|²、½√2、√½、a÷½、2×½ 都加）。
    挨着空格的再往外看一个字：「½ r(t)」「x ½」这种空格那边是字母、数字、括号的，也加括号。"""
    out, last = [], 0
    for m in _FRAC.finditer(line):
        i = m.start()
        prev = line[i - 1] if i else ""
        nxt = line[i + 1] if i + 1 < len(line) else ""
        if prev.isdigit():   # 3½ 是带分数，写成 3(1/2) 会变意思
            skipped.append(m.group(0))
            continue
        before = line[i - 2] if prev == " " and i >= 2 else ""
        after = line[i + 2] if nxt == " " and i + 2 < len(line) else ""
        bare = (_safe(prev, _SAFE_PREV) and _safe(nxt, _SAFE_NEXT)
                and not (_latin(before) or _has(")]}", before)) and not (_latin(after) or _has("([{√|", after)))
        val = FRACS[m.group(0)]
        out.append(line[last:i] + (val if bare else f"({val})"))
        last = m.end()
    out.append(line[last:])
    return "".join(out)


def fix_line(line: str, skipped: list[str] | None = None) -> str:
    skipped = [] if skipped is None else skipped
    line = _integrals(line)
    line = _ZERO.sub(lambda m: "0⁻" if m.group(1) == "₋" else "0⁺", line)
    return _fracs(line, skipped)


def fix_text(text: str) -> tuple[str, list[dict]]:
    """返回 (转写后的文字, 改动)。改动每项 {"line": 从 1 数的行号, "before", "after"}；带分数这类认出但没转的，
    记成 {"line", "before", "after": 同 before, "skipped": [字符]}。"""
    lines, changes = text.split("\n"), []
    for n, line in enumerate(lines, 1):
        skipped: list[str] = []
        new = fix_line(line, skipped)
        if new != line or skipped:
            row = {"line": n, "before": line, "after": new}
            if skipped:
                row["skipped"] = skipped
            changes.append(row)
            lines[n - 1] = new
    return "\n".join(lines), changes


def main(argv: list[str]) -> int:
    for name in argv:
        _, changes = fix_text(Path(name).read_text(encoding="utf-8"))
        for c in changes:
            print(f"{name}:{c['line']}\n  - {c['before']}\n  + {c['after']}" + (f"\n  没转：{c['skipped']}" if c.get("skipped") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
