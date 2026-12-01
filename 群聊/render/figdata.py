"""读「图数据」：模型在 <<<FIG 里写的一段 JSON，查字段和数值，把曲线取成点（决策第 153 条，会话 11）。只用标准库。

模型只给关键点、线段类型和要标的字，不给排版；刻度、标注放哪里由 figlayout.py 排。格式见 docs/群聊机器人计划.md「接口约定」
会话 11 补，和 README.md「图数据」。这里只做三件事：

- loads()：宽松读 JSON。反斜杠一律当普通字符（\\omega、\\\\omega 都行，不用转义），没加引号的 3/4、π/2 自动补引号，
  多余的逗号、全角逗号冒号引号照样认。
- number()：数值字面量。JSON 数，或者 "3/4"、"-π/2"、"0.95π"、"2√5"、"√2/2"、"1/(2π)"，返回 (值, 写成 LaTeX 的样子)。
  只认这一种写法，不是算式求值。
- parse()：整张图 → Fig。字段、个数、数值、字数都有上限，不合的抛 FigError，渲染入口就跳过这张图、卡片照出；
  不认识的字段忽略，记进 Fig.notes。
"""
from __future__ import annotations

import cmath
import json
import math
import re
from dataclasses import dataclass, field

TYPES = ("waveform", "spectrum", "pole-zero", "sequence")
ALIAS = {"impulse": "waveform", "phase": "spectrum", "pole-zero-roc": "pole-zero"}   # 旧模板名写了 JSON 时按哪种画
COLORS = ("red", "blue", "gray")
MAX_BODY, MAX_DEPTH, MAX_PANELS, MAX_CURVES, MAX_ITEMS, MAX_PTS, MAX_LABEL = 8000, 8, 4, 8, 60, 200, 80
MAX_ABS, MAX_SAMPLES, MAX_TOTAL, MAX_LABELS = 1e6, 400, 6000, 160
# 图里的字只是一个量、一个值，TeX 命令按白名单收。会改宏、挪位置、占空白、负间距、画黑块、放大的都不在里面：量出来的大小就不可信了
_TEX = re.compile(r"\\([A-Za-z@]+|.|$)", re.S)
TEX_OK = frozenset("""
alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega
Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega ell hbar infty partial nabla
frac dfrac tfrac sqrt text textbf textrm mathrm mathbf mathit mathbb mathcal boldsymbol operatorname left right bigl bigr Bigl Bigr big Big
cdot times div pm mp ast star circ bullet oplus otimes circledast le leq ge geq lt gt ne neq approx equiv sim simeq cong propto ll gg
to rightarrow leftarrow leftrightarrow longrightarrow Rightarrow Leftarrow Leftrightarrow uparrow downarrow mapsto xrightarrow
sum prod int oint lim sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh log ln lg exp arg max min sup inf det deg gcd Re Im Pr bmod
angle degree prime mid vert Vert lvert rvert lVert rVert lfloor rfloor lceil rceil langle rangle lbrace rbrace ldots cdots dots vdots
overline underline bar hat widehat tilde widetilde vec dot ddot in notin subset subseteq cup cap setminus emptyset forall exists because therefore land lor neg
quad qquad displaystyle textstyle red , ; : { } | % # & _ ( )
""".split()) | {" "}


class FigError(ValueError):
    """这张图画不了：理由给报告看。"""


@dataclass
class Num:
    v: float
    tex: str


@dataclass
class Curve:
    parts: list[list[tuple[float, float]]]            # 一条曲线可以有几截（repeat、断开的段）
    keys: list[tuple[Num, Num]] = field(default_factory=list)   # 折线的关键点，轴上自动标值
    name: str = ""
    color: str = "red"
    dash: bool = False
    fill: bool = False


@dataclass
class Mark:
    """一个带字的东西：x、y 是数据坐标（没有的是 None），label 是要标的字（None = 按数值自动标，"" = 不标）。"""
    x: Num | None = None
    y: Num | None = None
    label: str | None = None
    x2: Num | None = None
    y2: Num | None = None
    color: str = "blue"
    order: int = 1


@dataclass
class Panel:
    type: str
    title: str = ""
    x: str = ""
    y: str = ""
    xlim: tuple[float, float] | None = None
    curves: list[Curve] = field(default_factory=list)
    impulses: list[Mark] = field(default_factory=list)
    stems: list[Mark] = field(default_factory=list)
    points: list[Mark] = field(default_factory=list)
    vlines: list[Mark] = field(default_factory=list)
    hlines: list[Mark] = field(default_factory=list)
    bands: list[Mark] = field(default_factory=list)
    xticks: list[Mark] | None = None
    yticks: list[Mark] | None = None
    notes: list[str] = field(default_factory=list)
    dots: str = ""
    plane: str = "z"
    poles: list[Mark] = field(default_factory=list)
    zeros: list[Mark] = field(default_factory=list)
    vectors: list[Mark] = field(default_factory=list)
    roc: tuple[float | None, float | None] | None = None


@dataclass
class Fig:
    template: str
    panels: list[Panel]
    notes: list[str] = field(default_factory=list)


def is_data(body: str) -> bool:
    """<<<FIG 里写的是图数据（JSON）还是 TikZ（{\\small\\begin{tikzpicture}…} 这种花括号开头的也是 TikZ）。"""
    return body.lstrip().startswith("{") and "\\begin" not in body


# ---------------------------------------------------------------- 读 JSON

_RUN = re.compile(r'[^\s\[\]{},:"]+')
_JSON_ATOM = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?\Z|true\Z|false\Z|null\Z")
_UNI = re.compile(r"\\u((?!d[89a-f])[0-9a-f]{4})", re.I)      # JSON 的 \\u03c9 照认（孤立代理项不认）
_WIDE = {"，": ",", "：": ":", "“": '"', "”": '"', "【": "[", "】": "]"}


def loads(body: str) -> dict:
    if len(body) > MAX_BODY:
        raise FigError(f"图数据 {len(body)} 个字符，上限 {MAX_BODY}")
    out, i, depth, n = [], 0, 0, len(body)
    while i < n:
        raw = body[i]
        c = _WIDE.get(raw, raw)
        if c == '"':
            close, j = "”" if raw == "“" else '"', i + 1      # 字里面的中文引号不算结尾
            while j < n and body[j] != close:
                if body[j] in "\r\n":
                    raise FigError("图数据不是合法的 JSON：字符串没写完")
                j += 1
            s = _UNI.sub(lambda m: chr(int(m.group(1), 16)), body[i + 1:j].replace("\\\\", "\\"))
            out.append(json.dumps(s, ensure_ascii=False))
            i = j + 1
            continue
        if c in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                raise FigError(f"图数据嵌套超过 {MAX_DEPTH} 层")
        elif c in "]}":
            depth -= 1
            while out and out[-1].isspace():
                out.pop()
            if out and out[-1] == ",":      # 多余的逗号
                out.pop()
        elif not c.isspace() and c not in ",:":
            run = _RUN.match(body, i).group(0)
            run = run[:min([run.find(w) for w in _WIDE if w in run] or [len(run)])]
            out.append(run if _JSON_ATOM.match(run) else json.dumps(run.replace("\\\\", "\\"), ensure_ascii=False))
            i += len(run)
            continue
        out.append(c)
        i += 1

    def bad(name: str):
        raise ValueError(name)
    try:
        data = json.loads("".join(out), parse_constant=bad)
    except (ValueError, RecursionError) as exc:
        raise FigError(f"图数据不是合法的 JSON：{str(exc)[:80]}") from None
    if not isinstance(data, dict):
        raise FigError("图数据最外层不是 {…}")
    return data


# ---------------------------------------------------------------- 数值

_FRAC = re.compile(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
_FRAC1 = re.compile(r"\\[dt]?frac\s*(\d)\s*(\d)")
_SQRT = re.compile(r"\\sqrt\s*\{?\s*(\d+)\s*\}?|sqrt\s*\(?\s*(\d+)\s*\)?")
_LIT = re.compile(r"(?P<sign>[+-]?)(?P<n>\d{0,9}(?:\.\d{1,9})?)(?P<r>√\d{1,6})?(?P<p>π)?"
                  r"(?:/(?P<o>\()?(?P<dn>\d{0,9}(?:\.\d{1,9})?)(?P<dr>√\d{1,6})?(?P<dp>π)?(?(o)\)))?\Z")


def _trim(x: float) -> str:
    if x != 0 and abs(x) < 1e-3:
        m, e = f"{x:.2e}".split("e")
        return f"{m.rstrip('0').rstrip('.')}\\times10^{{{int(e)}}}"
    s = f"{x:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _mono(n: str, r: str | None, p: str | None) -> tuple[float, str]:
    v = float(n) if n not in ("", ".") else 1.0
    val = v * (math.sqrt(int(r[1:])) if r else 1) * (math.pi if p else 1)
    head = "" if n in ("", ".") or (v == 1 and (r or p)) else _trim(v)
    return val, (head + (f"\\sqrt{{{r[1:]}}}" if r else "") + ("\\pi" if p else "")) or "1"


def number(raw, what: str = "数") -> Num:
    """JSON 数或字面量 → Num。"""
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise FigError(f"{what}不是数：{str(raw)[:30]}")
    if isinstance(raw, (int, float)):
        try:
            v = float(raw)
        except OverflowError:
            raise FigError(f"{what}太大") from None
        if not math.isfinite(v) or abs(v) > MAX_ABS:
            raise FigError(f"{what}超出范围")
        return Num(v, _trim(v))
    s = raw.strip()
    if len(s) > 40:
        raise FigError(f"{what}不是数：{s[:30]}…")
    s = s.strip("$").replace("\\(", "").replace("\\)", "").replace("−", "-").replace("–", "-")
    s = _FRAC1.sub(r"\1/\2", _FRAC.sub(r"\1/\2", s))
    s = _SQRT.sub(lambda m: "√" + (m.group(1) or m.group(2)), s)
    s = re.sub(r"\\?pi(?![a-z])", "π", s)
    s = re.sub(r"(?<=\d)\s*[*·]\s*(?=[π√])", "", s)
    s = re.sub(r"[\s{}]", "", s)
    m = _LIT.match(s)
    if not m or not s.strip("+-"):
        raise FigError(f"{what}不是数：{raw[:30]}")
    val, tex = _mono(m["n"], m["r"], m["p"])
    if "/" in s:
        if not (m["dn"] or m["dr"] or m["dp"]):
            raise FigError(f"{what}的分母是空的：{raw[:30]}")
        d, dtex = _mono(m["dn"], m["dr"], m["dp"])
        if d == 0:
            raise FigError(f"{what}的分母是 0：{raw[:30]}")
        val, tex = val / d, f"\\dfrac{{{tex}}}{{{dtex}}}"
    if m["sign"] == "-" and val != 0:
        val, tex = -val, "-" + tex
    if not math.isfinite(val) or abs(val) > MAX_ABS:
        raise FigError(f"{what}超出范围：{raw[:30]}")
    return Num(val, tex if val != 0 else "0")


# ---------------------------------------------------------------- 字段

def _label(raw, what: str) -> str:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        raw = number(raw, what).tex
    if not isinstance(raw, str):
        raise FigError(f"{what}不是文字")
    s = "".join(ch for ch in raw if ch >= " " and ch != "\x7f").strip()
    if len(s) > MAX_LABEL:
        raise FigError(f"{what}超过 {MAX_LABEL} 个字符")
    bad = next((m.group(1) for m in _TEX.finditer(s) if m.group(1) not in TEX_OK), None)
    if any(ord(ch) > 0xFFFF for ch in s):
        raise FigError(f"{what}里有表情或生僻字符")
    if bad is not None or "**" in s:        # ** 会在 card.clean 里删掉，删完可能拼出别的命令
        raise FigError(f"{what}里有不能用的 TeX 命令 {bad or '**'}"[:80])
    return s


def _list(raw, what: str, cap: int = MAX_ITEMS) -> list:
    if not isinstance(raw, list):
        raise FigError(f"{what}不是列表")
    if len(raw) > cap:
        raise FigError(f"{what}有 {len(raw)} 项，上限 {cap}")
    return raw


def _bool(raw) -> bool:
    return raw is True or (isinstance(raw, str) and raw.lower() == "true")


def _color(raw, default: str) -> str:
    return raw if isinstance(raw, str) and raw in COLORS else default


def _lim(raw, what: str) -> tuple[float, float]:
    r = _list(raw, what, 2)
    if len(r) != 2:
        raise FigError(f"{what}要写 [左, 右]")
    a, b = number(r[0], what).v, number(r[1], what).v
    if not b - a > 1e-9:
        raise FigError(f"{what}左边要比右边小")
    return a, b


def _xy_marks(raw, what: str, color: str = "blue") -> list[Mark]:
    """[[x, y, 字?, 颜色?], …]"""
    out = []
    for r in _list(raw, what):
        r = _list(r, what + "里的一项", 5)
        if len(r) < 2:
            raise FigError(f"{what}里的一项要写 [x, y]")
        lab = _label(r[2], what) if len(r) > 2 and r[2] is not None else None
        out.append(Mark(number(r[0], what), number(r[1], what), lab, color=_color(r[3] if len(r) > 3 else None, color)))
    return out


def _ticks(raw, what: str, axis: str) -> list[Mark]:
    """[1, "π/2", [2, "字"], …]；横轴放进 x，纵轴放进 y。"""
    out = []
    for r in _list(raw, what):
        pair = r if isinstance(r, list) else [r]
        if not 1 <= len(pair) <= 2:
            raise FigError(f"{what}里的一项要写数或 [数, 字]")
        v = number(pair[0], what)
        lab = _label(pair[1], what) if len(pair) == 2 and pair[1] is not None else None
        out.append(Mark(**{axis: v}, label=lab))
    return out


def _cx(raw, what: str) -> complex:
    r = _list(raw, what, 5)
    if len(r) < 2:
        raise FigError(f"{what}要写 [实部, 虚部]")
    return complex(number(r[0], what).v, number(r[1], what).v)


def _check_xy(pts: list[tuple[float, float]], what: str) -> list[tuple[float, float]]:
    for x, y in pts:
        if not (math.isfinite(x) and math.isfinite(y)) or abs(x) > MAX_ABS or abs(y) > MAX_ABS:
            raise FigError(f"{what}算出来的值超出范围")
    return pts


def _pchip(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """过给的点的光滑曲线（保单调的三次插值，不会冲过头）。横坐标要递增。"""
    n = len(pts)
    if n < 3:
        return pts
    h = [pts[i + 1][0] - pts[i][0] for i in range(n - 1)]
    if min(h) <= 0:
        raise FigError("smooth 曲线的横坐标要从小到大、不能重复")
    d = [(pts[i + 1][1] - pts[i][1]) / h[i] for i in range(n - 1)]
    m = [0.0] * n
    for i in range(1, n - 1):
        if d[i - 1] * d[i] > 0:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])

    def end(h0, h1, d0, d1):
        e = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
        if e * d0 <= 0:
            return 0.0
        return 3 * d0 if d0 * d1 < 0 and abs(e) > abs(3 * d0) else e
    m[0], m[-1] = end(h[0], h[1], d[0], d[1]), end(h[-1], h[-2], d[-1], d[-2])
    out, k = [], max(4, min(24, MAX_SAMPLES // (n - 1)))
    for i in range(n - 1):
        for j in range(k):
            t = j / k
            out.append((pts[i][0] + t * h[i],
                        (1 + 2 * t) * (1 - t) ** 2 * pts[i][1] + t * (1 - t) ** 2 * h[i] * m[i]
                        + t * t * (3 - 2 * t) * pts[i + 1][1] + t * t * (t - 1) * h[i] * m[i + 1]))
    out.append(pts[-1])
    return out


_SEG_KEYS = {"from", "to", "line", "A", "a", "w", "p", "C", "x0", "sa", "mag", "abs"}


def _segment(raw: dict, notes: list[str]) -> tuple[list[tuple[float, float]], list[tuple[Num, Num]]]:
    """一段：直线 line，指数和正余弦 A·e^{a(x−x0)}·cos(w(x−x0)+p)+C，抽样函数 sa，幅频 mag。返回 (点, 自动标值的关键点)。"""
    if not isinstance(raw, dict):
        raise FigError("segs 里的一段不是 {…}")
    _unknown(raw, _SEG_KEYS, "segs", notes)
    if "from" not in raw or "to" not in raw:
        raise FigError("segs 里的一段要有 from 和 to")
    a, b = number(raw["from"], "from"), number(raw["to"], "to")
    if not b.v > a.v:
        raise FigError("segs 里的一段 from 要比 to 小")
    if "line" in raw:
        ys = [number(y, "line") for y in _list(raw["line"], "line", 2)]
        if len(ys) != 2:
            raise FigError("line 要写 [起点的值, 终点的值]")
        return [(a.v, ys[0].v), (b.v, ys[1].v)], [(a, ys[0]), (b, ys[1])]
    x0 = number(raw.get("x0", 0), "x0").v
    keys: list[tuple[Num, Num]] = []
    if "sa" in raw:
        s = [number(v, "sa").v for v in _list(raw["sa"], "sa", 2)]
        if len(s) != 2:
            raise FigError("sa 要写 [A, w]，表示 A·sin(wx)/(wx)")
        rate = abs(s[1])

        def f(x):
            u = s[1] * (x - x0)
            return s[0] * (math.sin(u) / u if abs(u) > 1e-12 else 1.0)
    elif "mag" in raw:
        g = raw["mag"]
        if not isinstance(g, dict):
            raise FigError("mag 要写 {zeros, poles, k, plane}")
        _unknown(g, {"zeros", "poles", "k", "plane"}, "mag", notes)
        zs = [_cx(z, "mag 的零点") for z in _list(g.get("zeros", []), "mag 的 zeros", 12)]
        ps = [_cx(z, "mag 的极点") for z in _list(g.get("poles", []), "mag 的 poles", 12)]
        k, plane = number(g.get("k", 1), "mag 的 k").v, g.get("plane", "z")
        rate = 12 * math.pi / (b.v - a.v)

        def f(x):
            z = cmath.exp(1j * x) if plane != "s" else 1j * x
            num, den = abs(k), 1.0
            for q in zs:
                num *= abs(z - q)
            for q in ps:
                den *= abs(z - q)
            return num / den if den > 1e-12 else math.inf
    elif "A" in raw:
        A, dec, w, p, C = (number(raw.get(n, 0), n).v for n in ("A", "a", "w", "p", "C"))
        rate = abs(w)

        def f(x):
            return A * math.exp(dec * (x - x0)) * math.cos(w * (x - x0) + p) + C
        if p == 0 and C == 0 and abs(a.v - x0) < 1e-9:   # 指数、余弦从 A 起，纵轴上标 A
            keys = [(a, number(raw["A"], "A"))]
    else:
        raise FigError("segs 里的一段要写 line、A、sa 或 mag 之一")
    cycles = rate * (b.v - a.v) / (2 * math.pi)
    if cycles > 40:
        raise FigError(f"一段里有 {cycles:.0f} 个周期，太密")
    n = int(min(MAX_SAMPLES, max(60, 24 * cycles)))
    absolute = _bool(raw.get("abs", False))
    try:
        pts = [(x, abs(y) if absolute else y) for x, y in
               ((x, f(x)) for x in (a.v + (b.v - a.v) * i / n for i in range(n + 1)))]
    except OverflowError:
        raise FigError("曲线的值超出范围") from None
    return pts, [] if absolute else keys


def _curve(raw, notes: list[str]) -> Curve:
    if not isinstance(raw, dict):
        raise FigError("curves 里的一条不是 {…}")
    _unknown(raw, {"pts", "smooth", "segs", "name", "color", "dash", "fill", "repeat"}, "curves", notes)
    keys: list[tuple[Num, Num]] = []
    if "pts" in raw:
        rows = [_list(r, "pts 里的一点", 3) for r in _list(raw["pts"], "pts", MAX_PTS)]
        if len(rows) < 2 or any(len(r) < 2 for r in rows):
            raise FigError("pts 至少两个点，每点写 [x, y]")
        nums = [(number(r[0], "pts"), number(r[1], "pts")) for r in rows]
        pts = [(a.v, b.v) for a, b in nums]
        if _bool(raw.get("smooth", False)):
            parts = [_pchip(pts)]
        else:
            if any(pts[i + 1][0] < pts[i][0] - 1e-12 for i in range(len(pts) - 1)):
                raise FigError("pts 的横坐标要从小到大（跳变写两个横坐标相同的点）")
            parts, keys = [pts], nums
    elif "segs" in raw:
        parts = []
        for s in _list(raw["segs"], "segs", 20):
            seg, k = _segment(s, notes)
            keys += k
            last = parts[-1][-1] if parts else None
            if last and abs(last[0] - seg[0][0]) < 1e-9:   # 接上一段；值不等就是跳变，连一条竖边
                parts[-1] += seg
            else:
                parts.append(seg)
        if not parts:
            raise FigError("segs 是空的")
    else:
        raise FigError("curves 里的一条要有 pts 或 segs")
    if sum(map(len, parts)) > MAX_TOTAL:
        raise FigError(f"一条曲线有 {sum(map(len, parts))} 个点，上限 {MAX_TOTAL}")
    if "repeat" in raw:
        r = _list(raw["repeat"], "repeat", 3)
        if len(r) != 3:
            raise FigError("repeat 要写 [周期, 从第几个, 到第几个]")
        T, k1, k2 = number(r[0], "repeat"), round(number(r[1], "repeat").v), round(number(r[2], "repeat").v)
        if not T.v > 0 or not 0 <= k2 - k1 <= 20:
            raise FigError("repeat 的周期要大于 0，最多重复 21 个")
        if sum(map(len, parts)) * (k2 - k1 + 1) > MAX_TOTAL:
            raise FigError(f"重复以后的点超过 {MAX_TOTAL}")
        base, parts = parts, []
        for k in range(k1, k2 + 1):
            for p in base:
                q = [(x + k * T.v, y) for x, y in p]
                if parts and abs(parts[-1][-1][0] - q[0][0]) < 1e-9 and abs(parts[-1][-1][1] - q[0][1]) < 1e-9:
                    parts[-1] += q
                else:
                    parts.append(q)
    for p in parts:
        _check_xy(p, "曲线")
    return Curve(parts, keys, _label(raw.get("name", ""), "曲线的名字"), _color(raw.get("color"), "red"),
                 _bool(raw.get("dash", False)), _bool(raw.get("fill", False)))


def _unknown(raw: dict, known: set[str], where: str, notes: list[str]) -> None:
    extra = [str(k)[:20] for k in raw if k not in known]
    if extra:
        notes.append(f"{where} 里不认识的字段 {'、'.join(extra[:5])}，已忽略")


_COMMON = {"type", "title", "x", "y", "xticks", "yticks", "notes", "points"}
_PLOT = _COMMON | {"xlim", "curves", "impulses", "vlines", "hlines", "bands", "dots", "from", "values"}
_PZ = _COMMON | {"plane", "poles", "zeros", "vectors", "roc"}


def _panel(raw, default: str, notes: list[str]) -> Panel:
    if not isinstance(raw, dict):
        raise FigError("panels 里的一张不是 {…}")
    typ = raw.get("type", default)
    typ = ALIAS.get(typ, typ) if isinstance(typ, str) else typ
    if typ not in TYPES:
        raise FigError(f"图的种类「{str(raw.get('type', default))[:20]}」不能用数据画，只有 {'、'.join(TYPES)}")
    p = Panel(typ)
    _unknown(raw, _PZ if typ == "pole-zero" else _PLOT, typ, notes)
    p.title = _label(raw.get("title", ""), "title")
    plane = raw.get("plane", "z")
    p.plane = "s" if plane == "s" else "z"
    if typ == "pole-zero":
        defx, defy = ("\\mathrm{Re}[z]", "j\\,\\mathrm{Im}[z]") if p.plane == "z" else ("\\sigma", "j\\omega")
    else:
        defx, defy = {"waveform": ("t", ""), "spectrum": ("\\omega", ""), "sequence": ("n", "")}[typ]
    p.x, p.y = _label(raw.get("x", defx), "x"), _label(raw.get("y", defy), "y")
    p.xticks = _ticks(raw["xticks"], "xticks", "x") if raw.get("xticks") is not None else None
    p.yticks = _ticks(raw["yticks"], "yticks", "y") if raw.get("yticks") is not None else None
    p.points = _xy_marks(raw.get("points", []), "points", "red")
    p.notes = [_label(s, "notes") for s in _list(raw.get("notes", []), "notes", 4)]
    if typ == "pole-zero":
        for name in ("poles", "zeros"):
            for r in _list(raw.get(name, []), name, 20):
                r = _list(r, name + "里的一项", 4)
                if len(r) < 2:
                    raise FigError(f"{name}里的一项要写 [实部, 虚部]")
                order = 1
                if len(r) > 3:
                    order = round(number(r[3], name + "的阶数").v)
                    if not 1 <= order <= 9:
                        raise FigError(f"{name}的阶数要在 1 到 9 之间")
                getattr(p, name).append(Mark(number(r[0], name), number(r[1], name),
                                             _label(r[2], name) if len(r) > 2 and r[2] is not None else None, order=order))
        for r in _list(raw.get("vectors", []), "vectors", 20):
            r = _list(r, "vectors 里的一项", 4)
            if len(r) < 2:
                raise FigError("vectors 里的一项要写 [[x1, y1], [x2, y2], 字]")
            (a, b), (c, d) = (_point(e, "vectors 的端点") for e in r[:2])
            p.vectors.append(Mark(a, b, _label(r[2], "vectors") if len(r) > 2 and r[2] is not None else "", c, d,
                                  _color(r[3] if len(r) > 3 else None, "blue")))
        if raw.get("roc") is not None:
            r = _list(raw["roc"], "roc", 2)
            if len(r) != 2:
                raise FigError("roc 要写 [内, 外]，没有的一边写 null")
            lo, hi = (None if v is None else number(v, "roc").v for v in r)
            if lo is not None and hi is not None and not hi > lo:
                raise FigError("roc 左边要比右边小")
            p.roc = (lo, hi)
        if not (p.poles or p.zeros or p.points or p.vectors or p.roc):
            raise FigError("零极点图里没有零点、极点")
    else:
        p.xlim = _lim(raw["xlim"], "xlim") if raw.get("xlim") is not None else None
        p.curves = [_curve(c, notes) for c in _list(raw.get("curves", []), "curves", MAX_CURVES)]
        p.impulses = _xy_marks(raw.get("impulses", []), "impulses", "red")
        if "values" in raw:
            n0 = number(raw.get("from", 0), "from").v
            if n0 != round(n0):
                raise FigError("from 要是整数")
            for k, v in enumerate(_list(raw["values"], "values")):
                v = v if isinstance(v, list) else [v]
                if not 1 <= len(v) <= 2:
                    raise FigError("values 里的一项要写数或 [数, 字]")
                n = int(n0) + k
                p.stems.append(Mark(Num(n, str(n)), number(v[0], "values"), _label(v[1], "values") if len(v) == 2 else None))
        p.vlines, p.hlines = _ticks(raw.get("vlines", []), "vlines", "x"), _ticks(raw.get("hlines", []), "hlines", "y")
        for r in _list(raw.get("bands", []), "bands", 8):
            r = _list(r, "bands 里的一项", 3)
            if len(r) < 2:
                raise FigError("bands 里的一项要写 [左, 右, 字]")
            a, b = number(r[0], "bands"), number(r[1], "bands")
            if not b.v > a.v:
                raise FigError("bands 左边要比右边小")
            p.bands.append(Mark(a, None, _label(r[2], "bands") if len(r) > 2 and r[2] is not None else "", b))
        d = raw.get("dots", "")
        p.dots = d if d in ("left", "right", "both") else ("both" if d is True else "")
        if not (p.curves or p.impulses or p.stems or p.points):
            raise FigError("图里没有曲线、冲激或序列")
    return p


def _point(raw, what: str) -> tuple[Num, Num]:
    r = _list(raw, what, 2)
    if len(r) != 2:
        raise FigError(f"{what}要写 [x, y]")
    return number(r[0], what), number(r[1], what)


def parse(body: str, template: str) -> Fig:
    raw = loads(body)
    notes: list[str] = []
    default = ALIAS.get(template, template)
    if "panels" in raw:
        rows = _list(raw["panels"], "panels", MAX_PANELS)
        if not rows:
            raise FigError("panels 是空的")
        shared = {k: v for k, v in raw.items() if k in ("x", "y", "type", "plane")}
        _unknown(raw, {"panels", "x", "y", "type", "plane"}, "最外层", notes)
        panels = [_panel({**shared, **r} if isinstance(r, dict) else r, default, notes) for r in rows]
    else:
        panels = [_panel(raw, default, notes)]
    total = sum(len(p.impulses) + len(p.stems) + len(p.points) + len(p.vlines) + len(p.hlines) + len(p.bands) + len(p.poles)
                + len(p.zeros) + len(p.vectors) + len(p.xticks or []) + len(p.yticks or []) + len(p.notes) + sum(1 + len(c.keys) for c in p.curves) for p in panels)
    if total > MAX_LABELS:
        raise FigError(f"要标的东西有 {total} 个，上限 {MAX_LABELS}")
    samples = sum(len(part) for p in panels for c in p.curves for part in c.parts)
    if samples > MAX_TOTAL:
        raise FigError(f"曲线一共 {samples} 个点，上限 {MAX_TOTAL}")
    return Fig(template, panels, notes)
