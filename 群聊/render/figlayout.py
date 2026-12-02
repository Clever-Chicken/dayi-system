"""把图数据（figdata.Fig）排成 SVG 加文字标注，防重叠（决策第 153 条，会话 11）。只用标准库。

文字用 KaTeX 排，占多大只有浏览器知道，所以分两步（card.screenshot 本来就跑两趟 Chrome）：
1. prepare(fig)：定坐标范围、列出要标的字（Label）。card 把这些字藏在第一趟的页面里，量出每个的宽高；
2. arrange(prep)：按量到的大小排。每个标注有一串候选位置，落在框外、碰到别的字、压在曲线、谱线、轴上的都不要；
   一圈都放不下就拉一条细引线放远一点；还放不下就把图加高重排；最后仍放不下的不画，记进 problems。所以画出来的图里字不会叠。
   单独标的点在横轴上或横轴上方的，值只放横轴上面，不进下面的刻度那一行（会话 11，决策第 164 条）。
   纵轴刻度的值先放自己那一高度（挤就同一高度往外挪）；不在自己那一高度的，再近也拉引线（会话 11，决策第 166 条）。

坐标系：一张小图（Panel）的画布宽 W、高 H，左上角是原点，单位 CSS px。
"""
from __future__ import annotations

import copy
import math
import time
from dataclasses import dataclass, field

from figdata import Curve, Fig, Mark, Num, Panel

W = 325                                   # 图框里能放的宽，和 card.FIG_BOX_PX 一致
HEIGHTS = {1: 200, 2: 150, 3: 126, 4: 110}   # 一张图里有几张小图时，每张的起始高
BODY = {1: 110, 2: 80, 3: 66, 4: 56}      # 数据从最低到最高至少这么高，标注占得多就把图加高
MAX_H, MAX_LABEL_H = 320, 60              # 图最高、一个字最高多少 px
INK = {"red": "#EE0000", "blue": "#1A5FB4", "gray": "#8C8C8C", "": "#000"}
HARD, SOFT = 1000.0, 5.0                 # 压在线上的代价：实线（曲线、谱线、轴）不许压，灰色虚线尽量不压
CELL = 16
WIDE_NAME = 90                         # 横轴名比这宽就不放在箭头右边
GAP = 2.0                                 # 字和字、字和线至少隔这么多
LEAD = 15                                 # 字离锚点超过这么远就拉引线


@dataclass(eq=False)
class Label:
    text: str
    cls: str = "tick"                     # tick 标值、axis 轴名、name 说明文字
    color: str = ""
    must: bool = True                     # 放不下要记一笔（刻度挤时故意少标的不算）
    w: float = 0.0
    h: float = 0.0
    x: float = 0.0
    y: float = 0.0
    placed: bool = False
    over_soft: bool = False               # 压在灰虚线上，字后面垫白


@dataclass(eq=False)
class Tick:
    at: float
    label: Label | None
    mark: bool = True
    guide: list[tuple[float, float]] = field(default_factory=list)   # 从哪些点往轴上拉虚线


@dataclass(eq=False)
class Tip:
    """谱线、序列、单独标的点旁边的字。pref 是先往哪边放（_DIRS 的键，point 是单独标的点）。"""
    x: float
    y: float
    label: Label
    pref: str


@dataclass(eq=False)
class PanelPrep:
    p: Panel
    h0: int
    body: int = 110
    group: list = field(default_factory=list, repr=False)   # 上下对齐的几张小图
    dots: frozenset = frozenset()         # 左右要不要给省略号留位置；上下对齐的几张小图一起留
    sx: float = 1.0                       # 横轴、纵轴的数先除以它再排（数的大小不影响判断「一样」「是 0」）
    sy: float = 1.0
    xr: tuple[float, float] = (0.0, 1.0)
    yr: tuple[float, float] = (0.0, 1.0)
    cut: float | None = None              # 横轴在 ±cut 处断开
    labels: list[Label] = field(default_factory=list)
    xt: list[Tick] = field(default_factory=list)
    yt: list[Tick] = field(default_factory=list)
    tips: list[Tip] = field(default_factory=list)
    xname: Label | None = None
    yname: Label | None = None
    bands: list[tuple[Mark, Label | None]] = field(default_factory=list)
    vecs: list[tuple[Mark, Label | None]] = field(default_factory=list)
    names: list[tuple[Curve, Label]] = field(default_factory=list)
    notes: list[Label] = field(default_factory=list)
    grid: list[tuple[float, Label]] = field(default_factory=list)   # 序列太密时，值改标在纵轴上
    svg: str = ""
    height: float = 0.0
    problems: list[str] = field(default_factory=list)


def _near(a: float, b: float) -> bool:
    """排版用的数都归一过（最大的是 1 上下），差不到 1e-6 就算同一处。"""
    return abs(a - b) <= 1e-6


# ---------------------------------------------------------------- 第一步：范围和要标的字

def prepare(fig: Fig) -> list[PanelPrep]:
    n = len(fig.panels)
    preps = []
    for raw in fig.panels:
        p, sx, sy = _scaled(raw)
        pz = p.type == "pole-zero"
        dots = frozenset({"left", "right"} if p.dots == "both" else {p.dots} - {""})
        pr = PanelPrep(p, (270 if n == 1 else 200) if pz else HEIGHTS[n], body=BODY[n], dots=dots, sx=sx, sy=sy)
        (_prep_pz if pz else _prep_plot)(pr)
        preps.append(pr)
    _share_x([pr for pr in preps if pr.p.type != "pole-zero" and pr.p.xlim is None and pr.cut is None])
    return preps


def _scaled(raw: Panel) -> tuple[Panel, float, float]:
    """(数归一过的副本, 横向除了多少, 纵向除了多少)。零极点图两个方向一样；z 平面有单位圆，不动。"""
    p = copy.deepcopy(raw)
    marks = p.impulses + p.stems + p.points + p.vlines + p.hlines + p.bands + (p.xticks or []) + (p.yticks or []) + p.poles + p.zeros + p.vectors
    nums = {"x": [m.x for m in marks] + [m.x2 for m in marks], "y": [m.y for m in marks] + [m.y2 for m in marks]}
    for c in p.curves:
        nums["x"] += [a for a, _ in c.keys]
        nums["y"] += [b for _, b in c.keys]
    nums = {k: list({id(q): q for q in v if q is not None}.values()) for k, v in nums.items()}
    xs = [abs(q.v) for q in nums["x"]] + [abs(x) for c in p.curves for part in c.parts for x, _ in part] + [abs(v) for v in p.xlim or ()]
    ys = [abs(q.v) for q in nums["y"]] + [abs(y) for c in p.curves for part in c.parts for _, y in part]
    if p.type == "pole-zero":
        both = 1.0 if p.plane == "z" else max(xs + ys + [abs(v) for v in p.roc or () if v is not None], default=0.0) or 1.0
        sx = sy = both
        p.roc = p.roc and tuple(None if v is None else v / both for v in p.roc)
    else:
        sx, sy = max(xs, default=0.0) or 1.0, max(ys, default=0.0) or 1.0
    for q in nums["x"]:
        q.v /= sx
    for q in nums["y"]:
        q.v /= sy
    for c in p.curves:
        c.parts = [[(x / sx, y / sy) for x, y in part] for part in c.parts]
    p.xlim = p.xlim and (p.xlim[0] / sx, p.xlim[1] / sx)
    return p, sx, sy


def _lab(pr: PanelPrep, text: str | None, cls: str = "tick", color: str = "", must: bool = True) -> Label | None:
    if not text:
        return None
    lab = Label(text, cls, color, must)
    pr.labels.append(lab)
    return lab


def _add_tick(pr: PanelPrep, store: dict[float, Tick], num: Num, label: str | None = None, must: bool = False,
              guide: tuple[float, float] | None = None, mark: bool = True) -> None:
    """轴上标一个值；已经有这个值的只加引导线。"""
    key = next((k for k in store if _near(k, num.v)), None)
    if key is None:
        key = num.v
        store[key] = Tick(key, _lab(pr, num.tex if label is None else label, must=must), mark)
    if guide:
        store[key].guide.append(guide)


def _share_x(preps: list[PanelPrep]) -> None:
    """横轴名一样、范围差不到 3 倍的几张小图用同一个横轴范围，上下对得齐。"""
    groups: dict[str, list[PanelPrep]] = {}
    for pr in preps:
        groups.setdefault(pr.p.x, []).append(pr)
    for g in groups.values():
        spans = [(pr.xr[1] - pr.xr[0]) * pr.sx for pr in g]
        if len(g) > 1 and max(spans) <= 3 * min(spans):
            lo, hi = min(pr.xr[0] * pr.sx for pr in g), max(pr.xr[1] * pr.sx for pr in g)
            dots = frozenset().union(*(q.dots for q in g))
            for pr in g:
                pr.xr, pr.group, pr.dots = (lo / pr.sx, hi / pr.sx), g, dots


def _symmetric(xs: list[float]) -> bool:
    pos, neg = sorted(x for x in xs if x > 1e-9), sorted(-x for x in xs if x < -1e-9)
    return bool(pos) and len(pos) == len(neg) and all(_near(a, b) for a, b in zip(pos, neg))


def _clip_x(part: list[tuple[float, float]], lo: float, hi: float) -> list[list[tuple[float, float]]]:
    """把一截曲线裁到横轴范围里，边界上按直线插值；可能裁成几截。"""
    out: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    for (xa, ya), (xb, yb) in zip(part, part[1:]):
        if xb < lo - 1e-9 or xa > hi + 1e-9:
            if cur:
                out.append(cur)
                cur = []
            continue
        at = lambda x: ya if xb - xa < 1e-12 else ya + (yb - ya) * (x - xa) / (xb - xa)   # noqa: B023,E731
        a = (xa, ya) if xa >= lo else (lo, at(lo))
        b = (xb, yb) if xb <= hi else (hi, at(hi))
        if not cur or cur[-1] != a:
            cur.append(a)
        cur.append(b)
    if cur:
        out.append(cur)
    return [q for q in out if len(q) >= 2]


def _prep_plot(pr: PanelPrep) -> None:
    p = pr.p
    if p.xlim:                                # 范围外的不画
        inside = lambda v: p.xlim[0] - 1e-9 <= v <= p.xlim[1] + 1e-9   # noqa: E731
        for c in p.curves:
            c.parts = [q for part in c.parts for q in _clip_x(part, *p.xlim)]
            c.keys = [k for k in c.keys if inside(k[0].v)]
        p.impulses, p.stems, p.points = ([m for m in row if inside(m.x.v)] for row in (p.impulses, p.stems, p.points))
    xs = [0.0] + [x for c in p.curves for part in c.parts for x, _ in part] + [m.x.v for m in p.impulses + p.stems + p.points + p.vlines + (p.xticks or [])]
    xs += [v.v for m in p.bands for v in (m.x, m.x2)]
    ys = [0.0] + [y for c in p.curves for part in c.parts for _, y in part] + [m.y.v for m in p.impulses + p.stems + p.points + p.hlines + (p.yticks or [])]
    pr.xr = p.xlim or (min(xs), max(xs))
    if pr.xr[1] - pr.xr[0] < 1e-6:
        pr.xr = (pr.xr[0] - 1, pr.xr[1] + 1)
    pr.yr = (min(ys), max(ys)) if max(ys) - min(ys) > 1e-6 else (0.0, 1.0)
    # 断轴：只有谱线时，竖线（通带边界）比最外一根谱线远一倍以上，就在中间断开、把竖线拉近
    lines = [abs(m.x.v) for m in p.impulses]
    far = [f for f in [abs(m.x.v) for m in p.vlines] + [abs(v.v) for m in p.bands for v in (m.x, m.x2)] if f > 1e-9]
    if p.type == "spectrum" and lines and max(lines) > 0 and far and not p.curves and max(far) > 2 * max(lines) \
            and min(far) > 1.2 * max(lines) and (p.xlim is None or -p.xlim[0] >= -min(xs) - 1e-9 and p.xlim[1] >= max(xs) - 1e-9):
        pr.cut, pr.xr = 1.15 * max(lines), (min(xs), max(xs))       # 模型给的 xlim 比数据还宽，断开以后用不着
    inx = lambda x: pr.xr[0] - 1e-9 <= x <= pr.xr[1] + 1e-9   # noqa: E731
    # 横轴标值
    want: dict[float, Tick] = {}
    for m in p.vlines:
        if inx(m.x.v):
            _add_tick(pr, want, m.x, m.label, True, mark=False)
    for m in p.xticks or []:
        if inx(m.x.v):
            _add_tick(pr, want, m.x, m.label, True)
    if p.xticks is None:
        for c in p.curves:
            for a, b in c.keys:
                _add_tick(pr, want, a, guide=None if b.v == 0 else (a.v, b.v))
        for m in p.impulses + p.stems:
            _add_tick(pr, want, m.x, mark=False)
        for m in p.points:
            if m.label is None:
                _add_tick(pr, want, m.x, must=True, guide=(m.x.v, m.y.v))
    if inx(0) and not any(_near(k, 0) for k in want):
        want[0.0] = Tick(0.0, _lab(pr, "0", must=False), False)
    pr.xt = sorted(want.values(), key=lambda t: t.at)
    if p.type in ("waveform", "spectrum") and _symmetric([t.at for t in pr.xt if not _near(t.at, 0)]):   # 对称的图只标正半轴
        for t in pr.xt:
            if t.at < -1e-6 and t.label:
                pr.labels.remove(t.label)
                t.label = None
    # 纵轴标值（0 不标）
    wanty: dict[float, Tick] = {}
    for m in p.hlines:
        if not _near(m.y.v, 0):
            _add_tick(pr, wanty, m.y, m.label, True, mark=False)
    for m in p.yticks or []:
        if not _near(m.y.v, 0):
            _add_tick(pr, wanty, m.y, m.label, True)
    if p.yticks is None:
        for c in p.curves:
            for a, b in c.keys:
                if not _near(b.v, 0):
                    _add_tick(pr, wanty, b, guide=(a.v, b.v))
        for m in p.points:
            if m.label is None and not _near(m.y.v, 0):
                _add_tick(pr, wanty, m.y, must=True, guide=(m.x.v, m.y.v))
    pr.yt = sorted(wanty.values(), key=lambda t: t.at)
    for row in (pr.xt, pr.yt):             # 自动标的值不多时，一个都不能少
        if len(row) <= 7:
            for t in row:
                if t.label and not _near(t.at, 0):
                    t.label.must = True
    # 谱线、冲激、序列顶端的值
    half = len(p.impulses) >= 5 and _symmetric([m.x.v for m in p.impulses])   # 5 根以上、左右对称的只标右半边
    for m in p.impulses:
        if not (half and m.x.v < -1e-6):
            _tip(pr, m, m.y.tex if m.label is None else m.label, "left" if half and _near(m.x.v, 0) and m.y.v > 0 else "")
    for m in p.stems:
        if m.label is not None or m.y.v != 0:
            _tip(pr, m, m.y.tex if m.label is None else m.label)
    for m in p.points:
        _tip(pr, m, m.label or "", "point")
    grid = sorted({m.y.v: m.y for m in p.stems if m.y.v}.values(), key=lambda q: q.v) if p.yticks is None else []
    if len(grid) <= 8 and all(m.label is None for m in p.stems):
        pr.grid = [(q.v, _lab(pr, q.tex)) for q in grid]
    pr.bands = [(m, _lab(pr, m.label, "name", "blue")) for m in p.bands]
    pr.names = [(c, lab) for c in p.curves if (lab := _lab(pr, c.name, "name", c.color))]
    pr.notes = [lab for s in p.notes if (lab := _lab(pr, s, "name"))]
    pr.xname, pr.yname = _lab(pr, p.x, "axis"), _lab(pr, p.y, "axis")


def _tip(pr: PanelPrep, m: Mark, text: str, pref: str = "") -> None:
    lab = _lab(pr, text)
    if lab:
        pr.tips.append(Tip(m.x.v, m.y.v, lab, pref or ("down" if m.y.v < 0 else "up")))


def _stems_crowded(pr: PanelPrep) -> bool:
    """序列顶端的值挨着放会不会打架：相邻两根同侧、两个字的一半加起来比间距还宽。"""
    per = (W - 70) / (pr.xr[1] - pr.xr[0])
    row = sorted((t for t in pr.tips if t.pref != "point"), key=lambda t: t.x)
    return len(pr.p.stems) > 2 and any((b.x - a.x) * per < (a.label.w + b.label.w) / 2 + 3 and a.y * b.y > 0 for a, b in zip(row, row[1:]))


def _prep_pz(pr: PanelPrep) -> None:
    p = pr.p
    spots = p.poles + p.zeros + p.points
    pts = [(m.x.v, m.y.v) for m in spots + p.vectors] + [(m.x2.v, m.y2.v) for m in p.vectors] + [(0.0, 0.0)]
    edges = [v for v in p.roc or () if v is not None]
    if p.plane == "z":
        pts += [(a, b) for r in [1.0] + [abs(v) for v in edges] for a, b in ((r, 0), (-r, 0), (0, r), (0, -r))]
    else:
        pts += [(v, 0.0) for v in edges]
    xs, ys = [a for a, _ in pts], [b for _, b in pts]
    pr.xr, pr.yr = (min(xs), max(xs)), (min(ys), max(ys))
    span = max(pr.xr[1] - pr.xr[0], pr.yr[1] - pr.yr[0], 1e-6)
    pr.xr, pr.yr = _grow(pr.xr, 0.75 * span), _grow(pr.yr, 0.6 * span)
    want: dict[float, Tick] = {}
    wanty: dict[float, Tick] = {}
    for t in p.xticks or []:
        _add_tick(pr, want, t.x, t.label, True)
    for t in p.yticks or []:
        _add_tick(pr, wanty, t.y, t.label, True)
    for m in spots:
        on_x, on_y = _near(m.y.v, 0), _near(m.x.v, 0)
        if m.label is None and not (on_x and on_y):   # 没给名字的标在两根轴上
            if not on_y:
                _add_tick(pr, want, m.x, must=on_x, guide=None if on_x else (m.x.v, m.y.v))
            if not on_x:
                _add_tick(pr, wanty, m.y, must=on_y, guide=None if on_y else (m.x.v, m.y.v))
    if p.plane == "z":
        _add_tick(pr, want, Num(1.0, "1"), mark=False)
    for v in edges:
        _add_tick(pr, want, Num(v, f"{v * pr.sx:.4g}"), must=True)
    if p.plane == "s":
        _add_tick(pr, want, Num(0.0, "0"), mark=False)
    pr.xt, pr.yt = sorted(want.values(), key=lambda t: t.at), sorted(wanty.values(), key=lambda t: t.at)
    for m in spots:
        text = m.label or ""
        if m.order > 1:
            text += f"\\,({m.order})" if text else f"({m.order})"
        _tip(pr, m, text, "pz")
    pr.vecs = [(m, _lab(pr, m.label, "tick", m.color)) for m in p.vectors]
    pr.notes = [lab for s in p.notes if (lab := _lab(pr, s, "name"))]
    pr.xname, pr.yname = _lab(pr, p.x, "axis"), _lab(pr, p.y, "axis")


def _grow(r: tuple[float, float], least: float) -> tuple[float, float]:
    d = least - (r[1] - r[0])
    return r if d <= 0 else (r[0] - d / 2, r[1] + d / 2)


# ---------------------------------------------------------------- 第二步：排

def _seg_hits(x1, y1, x2, y2, l, t, r, b) -> bool:
    """线段碰不碰矩形（Liang–Barsky）。"""
    dx, dy, lo, hi = x2 - x1, y2 - y1, 0.0, 1.0
    for q, d in ((x1 - l, -dx), (r - x1, dx), (y1 - t, -dy), (b - y1, dy)):
        if abs(d) < 1e-12:
            if q < 0:
                return False
            continue
        k = q / d
        if d < 0:
            lo = max(lo, k)
        else:
            hi = min(hi, k)
        if lo > hi:
            return False
    return True


def _clip_seg(a, b, w: float, h: float):
    """线段裁到画布里（外面留一点），全在外面或不是有限数的给 None。"""
    if not all(math.isfinite(v) for v in (*a, *b)):
        return None
    lo, hi, dx, dy = 0.0, 1.0, b[0] - a[0], b[1] - a[1]
    for q, d in ((a[0] + CELL, -dx), (w + CELL - a[0], dx), (a[1] + CELL, -dy), (h + CELL - a[1], dy)):
        if abs(d) < 1e-12:
            if q < 0:
                return None
        elif d < 0:
            lo = max(lo, q / d)
        else:
            hi = min(hi, q / d)
    if lo > hi:
        return None
    return (a[0] + lo * dx, a[1] + lo * dy), (a[0] + hi * dx, a[1] + hi * dy)


class Placer:
    def __init__(self, w: float, h: float, deadline: float):
        self.w, self.h, self.deadline = w, h, deadline
        self.rects: list[tuple[float, float, float, float]] = []
        self.cells: dict[tuple[int, int], list[tuple]] = {}   # 线段按 CELL px 的格子存，查起来快

    def line(self, pts: list[tuple[float, float]], cost: float, half: float = 1.0) -> None:
        keep = [pts[0]]
        for q in pts[1:-1]:
            if math.dist(q, keep[-1]) >= 3:
                keep.append(q)
        keep.append(pts[-1])
        for a, b in zip(keep, keep[1:]):
            clipped = _clip_seg(a, b, self.w, self.h)
            if clipped is None:
                continue
            a, b = clipped
            seg = (*a, *b, cost, half)
            for cx in range(int(min(a[0], b[0]) // CELL), int(max(a[0], b[0]) // CELL) + 1):
                for cy in range(int(min(a[1], b[1]) // CELL), int(max(a[1], b[1]) // CELL) + 1):
                    self.cells.setdefault((cx, cy), []).append(seg)

    def box(self, cx: float, cy: float, r: float) -> None:
        self.rects.append((cx - r, cy - r, cx + r, cy + r))

    def cost(self, l: float, t: float, w: float, h: float) -> float:
        r, b = l + w, t + h
        if l < 0 or t < 0 or r > self.w or b > self.h:
            return math.inf
        for a in self.rects:
            if l < a[2] + GAP and r > a[0] - GAP and t < a[3] + GAP * 0.5 and b > a[1] - GAP * 0.5:
                return math.inf
        c, seen = 0.0, set()
        for cx in range(int((l - 4) // CELL), int((r + 4) // CELL) + 1):
            for cy in range(int((t - 4) // CELL), int((b + 4) // CELL) + 1):
                for seg in self.cells.get((cx, cy), ()):
                    x1, y1, x2, y2, k, half = seg
                    g = GAP + half
                    if id(seg) in seen or max(x1, x2) < l - g or min(x1, x2) > r + g or max(y1, y2) < t - g or min(y1, y2) > b + g:
                        continue
                    if _seg_hits(x1, y1, x2, y2, l - g, t - g, r + g, b + g):
                        if k >= HARD:
                            return math.inf
                        seen.add(id(seg))
                        c += k
        return c

    def put(self, lab: Label, cands: list[tuple[float, float, float]], anchor: tuple[float, float] | None = None,
            avoid: tuple[float, float, float, float] | None = None) -> bool:
        """放到代价最小的候选位置；都放不下、又给了 anchor 的，在整个框里找离 anchor 最近的空处（再拉引线）。
        avoid 是这一个字不许进的一块 (左, 上, 右, 下)，只管这一次。"""
        if avoid:
            self.rects.append(avoid)
        best = self._best(lab, cands)
        if best is None and anchor and lab.must:
            grid = [(x, y, math.dist((x + lab.w / 2, y + lab.h / 2), anchor)) for x in range(0, int(self.w - lab.w) + 1, 6)
                    for y in range(0, int(self.h - lab.h) + 1, 5)]
            best = self._best(lab, sorted(grid, key=lambda c: c[2]))
        if avoid:
            self.rects.remove(avoid)
        if best is None:
            return False
        _, lab.x, lab.y, base = best
        lab.placed, lab.over_soft = True, best[0] - base >= SOFT - 1e-9
        self.rects.append((lab.x, lab.y, lab.x + lab.w, lab.y + lab.h))
        return True

    def _best(self, lab: Label, cands) -> tuple[float, float, float, float] | None:
        best = None
        if time.monotonic() > self.deadline:     # 到点了：剩下的字不排，记成放不下
            return None
        for l, t, base in cands:
            if best and base >= best[0]:
                continue
            c = base + self.cost(l, t, lab.w, lab.h)
            if c < math.inf and (best is None or c < best[0]):
                best = (c, l, t, base)
        return best


_DIRS = {   # 各方向的 (横向, 纵向) 锚点：-1 在左（上），0 居中，1 在右（下）
    "up": [(0, -1), (1, -1), (-1, -1), (1, 0), (-1, 0), (0, 1), (1, 1), (-1, 1)],
    "down": [(0, 1), (1, 1), (-1, 1), (1, 0), (-1, 0), (0, -1), (1, -1), (-1, -1)],
    "left": [(-1, -1), (-1, 0), (1, -1), (1, 0), (0, -1), (-1, 1), (1, 1), (0, 1)],   # 只标右半边时，原点那根的值放左边
    "pz": [(1, -1), (-1, -1), (1, 1), (-1, 1), (0, -1), (0, 1), (1, 0), (-1, 0)],
}


def _around(cx: float, cy: float, w: float, h: float, pref: str, r: float = 3.0) -> list[tuple[float, float, float]]:
    out = []
    for d in (0, 5, 11, 18, 27, 38, 52, 70):
        for i, (ax, ay) in enumerate(_DIRS[pref]):
            off = r + d * (0.75 if ax and ay else 1)
            x = cx - w / 2 if ax == 0 else (cx + off if ax > 0 else cx - off - w)
            y = cy - h / 2 if ay == 0 else (cy + off if ay > 0 else cy - off - h)
            out.append((x, y, i * 0.8 + d * 1.2))
    return out


def _forget(pr: PanelPrep, labels: list[Label]) -> None:
    """这几个字不画（量出来太大）。"""
    gone = set(map(id, labels))
    if not gone:
        return
    keep = lambda lab: lab is not None and id(lab) not in gone   # noqa: E731
    for t in pr.xt + pr.yt:
        t.label = t.label if keep(t.label) else None
    pr.labels = [l for l in pr.labels if keep(l)]
    pr.tips = [t for t in pr.tips if keep(t.label)]
    pr.grid = [g for g in pr.grid if keep(g[1])]
    pr.bands, pr.vecs = ([(m, l if keep(l) else None) for m, l in row] for row in (pr.bands, pr.vecs))
    pr.names, pr.notes = [(c, l) for c, l in pr.names if keep(l)], [l for l in pr.notes if keep(l)]
    pr.xname, pr.yname = (l if keep(l) else None for l in (pr.xname, pr.yname))


def _beside(a, b, w: float, h: float) -> list[tuple[float, float, float, float, float]]:
    """线段旁边：沿垂直方向离开线段，从中点起往两头找。后两个数是引线从线段上哪一点拉出来。"""
    L = math.dist(a, b) or 1.0
    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    out = []
    for frac in (0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8):
        px, py = a[0] + (b[0] - a[0]) * frac, a[1] + (b[1] - a[1]) * frac
        for d in (4, 8, 13, 20, 28, 38):
            for nx, ny in ((uy, -ux), (-uy, ux)):
                reach = d + abs(nx) * w / 2 + abs(ny) * h / 2
                out.append((px + nx * reach - w / 2, py + ny * reach - h / 2, d * 1.2 + abs(frac - 0.5) * 10, px, py))
    return out


def arrange(preps: list[PanelPrep], deadline: float) -> None:
    """按量到的大小（Label.w、h 已填）排好每张小图：填 svg、height、problems。到了 deadline（time.monotonic）就用已经排好的最好的一遍。"""
    for pr in preps:
        huge = [l for l in pr.labels if not (0 < l.w <= W and 0 < l.h <= MAX_LABEL_H)]
        _forget(pr, huge)
        tall = max([t.label.h for t in pr.tips], default=0) if pr.p.type != "pole-zero" else 0
        h, best = pr.h0 + 1.5 * max(0.0, tall - 16), None   # 顶端标的是分式时多留点高
        for _ in range(4):
            svg, missing = (_draw_pz if pr.p.type == "pole-zero" else _draw_plot)(pr, h, deadline)
            real = pr.height
            if best is None or len(missing) < len(best[1]):
                best = (svg, missing, real, [(l, l.x, l.y, l.placed, l.over_soft) for l in pr.labels])
            if not missing or h >= MAX_H or time.monotonic() > deadline:
                break
            h = min(MAX_H, h * 1.2)
        pr.svg, missing, pr.height, state = best
        for l, x, y, ok, soft in state:
            l.x, l.y, l.placed, l.over_soft = x, y, ok, soft
        for lab in [l for l in missing if l in pr.notes and l.w <= W]:   # 说明文字没空处：图下面加一行
            lab.x, lab.y, lab.placed = (W - lab.w) / 2, pr.height + 2, True
            pr.height += lab.h + 4
            missing.remove(lab)
        pr.problems = [f"放不下、没标：{l.text[:40]}" for l in huge + missing]


def _f(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _line(x1, y1, x2, y2, color: str = "#000", w: float = 1.2, dash: str = "") -> str:
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{_f(x1)}" y1="{_f(y1)}" x2="{_f(x2)}" y2="{_f(y2)}" stroke="{color}" stroke-width="{w}"{d}/>'


def _poly(pts, color: str, w: float, dash: str = "", fill: str = "none", opacity: str = "") -> str:
    d = " ".join(f"{_f(x)},{_f(y)}" for x, y in pts)
    tag = "polyline" if fill == "none" else "polygon"
    stroke = f'stroke="{color}" stroke-width="{w}" stroke-linejoin="round" stroke-linecap="round"' if fill == "none" else 'stroke="none"'
    return (f'<{tag} points="{d}" fill="{fill}" {stroke}' + (f' stroke-dasharray="{dash}"' if dash else "")
            + (f' fill-opacity="{opacity}"' if opacity else "") + "/>")


def _arrow(x, y, ang: float, color: str, size: float = 7) -> str:
    """箭头尖在 (x, y)，指向 ang（弧度，屏幕坐标）。"""
    pts = [(x, y)] + [(x - size * math.cos(ang + s), y - size * math.sin(ang + s)) for s in (0.36, -0.36)]
    return _poly(pts, color, 0, fill=color)


def _dot(x, y, r: float = 3, fill: str = "#000") -> str:
    return f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{r}" fill="{fill}"/>'


def _reset(pr: PanelPrep) -> None:
    for l in pr.labels:
        l.placed = l.over_soft = False


def _name_room(pr: PanelPrep) -> tuple[float, float]:
    """给轴名留的地方：横轴名在箭头右边占多宽（太长的不留，另找空处），纵轴名在箭头上面占多高。"""
    xw = pr.xname.w if pr.xname and pr.xname.w <= WIDE_NAME else 2
    return xw, (pr.yname.h if pr.yname and pr.yname.w <= W else 0)


def _place_axis_names(pr: PanelPrep, pl: Placer, ax_x: float, ay: float, H: float) -> None:
    x, y = pr.xname, pr.yname
    if y and y.w <= W:
        _fix(pl, y, min(max(ax_x - y.w / 2, 0), W - y.w), 0)
    if x and x.w <= WIDE_NAME:
        _fix(pl, x, W - x.w, min(max(ay - x.h / 2, 0), H - x.h))
    elif x:
        pl.put(x, [(W - x.w, ay + 6, 0), (W - x.w, ay - x.h - 6, 5)], (W - x.w / 2, ay))


def _fix(pl: Placer, lab: Label, x: float, y: float) -> None:
    """位置已经留好的字（轴名），直接放。"""
    lab.x, lab.y, lab.placed = x, y, True
    pl.rects.append((x, y, x + lab.w, y + lab.h))


def _nearest(lab: Label, x: float, y: float) -> tuple[float, float]:
    """字框上离 (x, y) 最近的点，引线拉到这里。"""
    return min(max(x, lab.x), lab.x + lab.w), min(max(y, lab.y), lab.y + lab.h)


def _ytick_anchor(pl: Placer, t: Tick, ax_x: float, Y: float, anchors: list) -> None:
    """纵轴刻度的字放好以后记锚点。不在自己那一高度的（字框上下没盖住刻度），再近也拉引线，不然看着像标的是别的高度
    （会话 11 test-55 的「1」，决策第 166 条）；横线自带的刻度（没有小横线）线本身标出了高度，照旧。引线登记成灰线，后放的字尽量不压。"""
    lab = t.label
    far = 2 if t.mark and not lab.y - 0.5 <= Y <= lab.y + lab.h + 0.5 else LEAD
    end = _nearest(lab, ax_x, Y)
    if math.dist((ax_x, Y), end) > far:
        pl.line([(ax_x, Y), end], SOFT, 0)
    anchors.append((lab, ax_x, Y, far))


def _finish(pr: PanelPrep, svg: list[str], anchors: list[tuple]) -> tuple[str, list[Label]]:
    """引线、没放下的字。anchors 每项 (字, 锚点 x, 锚点 y[, 离锚点多远就拉引线，默认 LEAD])。"""
    lead = []
    for lab, ax, ay, *far in anchors:
        if lab.placed:
            nx, ny = _nearest(lab, ax, ay)
            if math.dist((ax, ay), (nx, ny)) > (far[0] if far else LEAD):
                lead.append(_line(ax, ay, nx, ny, "#9A9A9A", 0.8))
    return "".join(lead + svg), [l for l in pr.labels if l.must and not l.placed]


def _draw_plot(pr: PanelPrep, H: float, deadline: float) -> tuple[str, list[Label]]:
    p = pr.p
    _reset(pr)
    x0, x1 = pr.xr
    y0, y1 = pr.yr
    xh = max([t.label.h for t in pr.xt if t.label], default=0)
    yw = max([t.label.w for t in pr.yt if t.label], default=0)
    grid = bool(pr.grid) and _stems_crowded(pr)
    for _, lab in pr.grid:
        lab.must = grid
    for t in pr.tips:
        t.label.must = not grid or t.pref == "point"
    tips = [t for t in pr.tips if t.label.must]
    if grid:
        yw = max([yw] + [lab.w for _, lab in pr.grid])
    tiph = max([t.label.h for t in tips], default=0)
    xnw, ynh = _name_room(pr)
    discrete = bool(p.stems or p.impulses)
    # 左右
    right = W - (xnw + 6)
    pad_l = (20 if x0 < -1e-9 else (14 if discrete else 8)) + (24 if "left" in pr.dots else 0)
    last = max([t.label.w for q in pr.group or [pr] for t in q.xt if t.label and _near(t.at, q.xr[1])], default=0)   # 对齐的几张一起算
    pad_r = max(22 + (24 if "right" in pr.dots else 0), last / 2 + 4)
    left = 2.0

    def maps():
        a, b = left + pad_l, right - pad_r
        if pr.cut is None:
            return lambda x: a + (x - x0) / (x1 - x0) * (b - a)
        c, far_l, far_r = pr.cut, x0 < -pr.cut, x1 > pr.cut
        tail = 44.0                        # 断轴外面留多宽
        la, rb = a + (tail if far_l else 0), b - (tail if far_r else 0)
        lo, hi = (-c if far_l else x0), (c if far_r else x1)

        def fx(x):
            if far_l and x < -c:
                return la - tail * (-c - x) / (-c - x0)
            if far_r and x > c:
                return rb + tail * (x - c) / (x1 - c)
            return la + (x - lo) / (hi - lo) * (rb - la)
        return fx
    fx = maps()
    has_y = x0 - 1e-9 <= 0 <= x1 + 1e-9
    need = max([yw] + [t.label.w for q in pr.group for t in q.yt if t.label]) + 8   # 对齐的几张按最宽的留
    if has_y and need > 8 and fx(0) < need:
        left += need - fx(0)
        fx = maps()
    ax_x = fx(0) if has_y else left + 4
    # 上下
    top = ynh + 6 if pr.yname else 4
    pad_t = 18 + (tiph + 3 if tips and y1 > 1e-9 else 0)
    if y0 < -1e-9:
        low = max([t.label.h for t in tips if t.y < 0], default=0)
        pad_b = 8 + (low + 4 if low else 0)
        rows = xh + 8                      # 横轴下面至少放得下一行刻度
    else:
        named = [t for t in pr.xt if t.label and (p.xticks is not None or any(_near(t.at, m.x.v) for m in p.vlines))]
        tight = any(fx(b.at) - fx(a.at) < (a.label.w + b.label.w) / 2 + 4 for a, b in zip(named, named[1:]))
        pad_b, rows = 0, xh + 9 + (xh + 2 if tight else 0)
    if y0 < -1e-9:                         # 横轴下面的数据不够高时，下边多留一点给刻度
        f = -y0 / (y1 - y0)
        pad_b = max(pad_b, min(rows, (rows - f * pr.body) / (1 - f) if f < 0.95 else 0))
    pr.height = H = max(H, top + pad_t + pr.body + 3 + (pad_b if y0 < -1e-9 else rows))
    pl = Placer(W, H, deadline)
    ya, yb = top + pad_t, H - 3 - pad_b
    if y0 >= -1e-9:
        yb = H - 3 - rows
    fy = lambda y: yb - (y - y0) / (y1 - y0) * (yb - ya)   # noqa: E731
    ay = fy(0)
    svg: list[str] = []
    # 底色
    for m, _ in pr.bands:
        a, b = max(fx(max(m.x.v, x0)), left), min(fx(min(m.x2.v, x1)), right)
        if b > a:
            t, bt = top + 2, (ay if y0 >= -1e-9 else H - 3)
            svg.append(f'<rect x="{_f(a)}" y="{_f(t)}" width="{_f(b - a)}" height="{_f(bt - t)}" fill="{INK["blue"]}" fill-opacity="0.09"/>')
            for x in (a, b):
                svg.append(_line(x, t, x, bt, INK["blue"], 1, "4 3"))
                pl.line([(x, t), (x, bt)], HARD)
    curve_px: list[tuple[Curve, list[list[tuple[float, float]]]]] = []
    for c in p.curves:
        parts = [[(fx(x), fy(y)) for x, y in part] for part in c.parts if len(part) >= 2]
        curve_px.append((c, parts))
        if c.fill:
            for q in parts:
                svg.append(_poly([(q[0][0], ay), *q, (q[-1][0], ay)], INK[c.color], 0, fill=INK[c.color], opacity="0.10"))
    # 引导虚线
    guides = [((fx(gx), fy(gy)), (fx(gx), ay)) for t in pr.xt for gx, gy in t.guide if t.label] \
        + [((fx(gx), fy(gy)), (ax_x, fy(gy))) for t in pr.yt for gx, gy in t.guide if t.label and has_y]
    for a, b in dict.fromkeys((tuple(map(lambda v: (round(v[0], 1), round(v[1], 1)), g))) for g in guides):
        if math.dist(a, b) > 3 and not _on_curve(a, b, curve_px):
            svg.append(_line(*a, *b, "#A8A8A8", 1, "3 3"))
            pl.line([a, b], SOFT, 0)
    if grid:
        for v, _ in pr.grid:
            svg.append(_line(left, fy(v), right - 8, fy(v), "#DADADA", 0.9))
    # 轴
    svg += [_line(left, ay, right, ay), _arrow(right + 0.5, ay, 0, "#000")]
    pl.line([(left, ay), (right, ay)], HARD)
    if has_y:
        bot = H - 2 if y0 < -1e-9 else min(H - 2, ay + 7)
        svg += [_line(ax_x, bot, ax_x, top), _arrow(ax_x, top - 0.5, -math.pi / 2, "#000")]
        pl.line([(ax_x, bot), (ax_x, top)], HARD)
    svg += [_line(fx(t.at), ay - 3, fx(t.at), ay + 3) for t in pr.xt if t.mark and not _near(t.at, 0)]
    if has_y:
        svg += [_line(ax_x - 3, fy(t.at), ax_x + 3, fy(t.at)) for t in pr.yt if t.mark]
    if pr.cut is not None:
        for s in (-1, 1):
            if (s < 0 and x0 < -pr.cut) or (s > 0 and x1 > pr.cut):
                cx = fx(s * pr.cut) + s * 12
                svg.append(f'<rect x="{_f(cx - 3)}" y="{_f(ay - 3)}" width="6" height="6" fill="#fff"/>')
                for dx in (-3, 3):
                    svg.append(_line(cx + dx - 2.5, ay + 6, cx + dx + 2.5, ay - 6))
                pl.rects.append((cx - 7, ay - 7, cx + 7, ay + 7))
    # 竖线、横线
    for m in p.vlines:
        if x0 - 1e-9 <= m.x.v <= x1 + 1e-9:
            x = fx(m.x.v)
            svg.append(_line(x, top + 4, x, ay if y0 >= -1e-9 else H - 3, INK["blue"], 1.2, "5 3"))
            pl.line([(x, top + 4), (x, ay if y0 >= -1e-9 else H - 3)], HARD)
    for m in p.hlines:
        if y0 - 1e-9 <= m.y.v <= y1 + 1e-9:
            y = fy(m.y.v)
            svg.append(_line(left, y, right - 6, y, INK["blue"], 1.2, "5 3"))
            pl.line([(left, y), (right - 6, y)], HARD)
    # 曲线
    for c, parts in curve_px:
        for q in parts:
            svg.append(_poly(q, INK[c.color], 1.6 if c.dash or c.color == "gray" else 2.2, "5 4" if c.dash else ""))
            pl.line(q, HARD)
    # 谱线、序列、点
    anchors: list[tuple] = []
    for m in p.impulses:
        if x0 - 1e-9 <= m.x.v <= x1 + 1e-9:
            x, y = fx(m.x.v), fy(m.y.v)
            up = y <= ay
            svg += [_line(x, ay, x, y + (4 if up else -4), INK["red"], 2.2), _arrow(x, y, -math.pi / 2 if up else math.pi / 2, INK["red"], 8)]
            pl.line([(x, ay), (x, y)], HARD)
            pl.rects.append((x - 3.5, min(y, y + (8 if up else -8)), x + 3.5, max(y, y + (8 if up else -8))))
    for m in p.stems:
        if x0 - 1e-9 <= m.x.v <= x1 + 1e-9:
            x, y = fx(m.x.v), fy(m.y.v)
            if m.y.v != 0:
                svg.append(_line(x, ay, x, y, INK["red"], 2.2))
                pl.line([(x, ay), (x, y)], HARD)
            svg.append(_dot(x, y))
            pl.box(x, y, 3)
    for m in p.points:
        if x0 - 1e-9 <= m.x.v <= x1 + 1e-9 and y0 - 1e-9 <= m.y.v <= y1 + 1e-9:
            x, y = fx(m.x.v), fy(m.y.v)
            svg.append(_dot(x, y, 3.2, INK[m.color]))
            pl.box(x, y, 3.2)
    for side in ("left", "right"):
        if p.dots in (side, "both"):
            cx = (left + 12) if side == "left" else (right - 18)
            for k in (-6, 0, 6):
                svg.append(_dot(cx + k, ay - 12, 1.5))
            pl.rects.append((cx - 8, ay - 14, cx + 8, ay - 10))
    # 轴名：横轴名在箭头右边，纵轴名在箭头上面，位置都是留好的
    _place_axis_names(pr, pl, ax_x, ay, H)
    _place_xticks(pr, pl, fx, ay, ax_x, xh, anchors)
    _place_yticks(pr, pl, fy, ax_x, anchors)
    if grid:
        for v, lab in sorted(pr.grid, key=lambda q: -abs(q[0])):
            Y = fy(v)
            pl.put(lab, [(ax_x - 6 - lab.w, Y - lab.h / 2, 0), (left, Y - lab.h / 2, 4), (ax_x + 6, Y - lab.h / 2, 5),
                         (left, Y - lab.h - 1, 6), (ax_x - 6 - lab.w, Y - lab.h - 1, 6), (ax_x + 6, Y - lab.h - 1, 7)])
            lab.over_soft = True
    lines = sorted((t for t in tips if t.pref != "point"), key=lambda t: (abs(t.x), t.x))
    step = next((k for k in range(1, len(lines) + 1) if _fits(pl, _every(lines, k), fx, fy)), 1) if p.impulses else 1
    shown = _every(lines, step)             # 谱线挤：从离 0 最近的一根起隔几根标一根，标的都紧挨着自己那根
    for t in lines:
        t.label.must = t in shown
    for t in shown + [t for t in tips if t.pref == "point"]:
        cx, cy = fx(t.x), fy(t.y)
        cands = _around(cx, cy, t.label.w, t.label.h, "up" if t.pref == "point" else t.pref, 5)
        # 轴上和轴上方的点，值只放横轴上面（近处没空就拉引线放远一点）：横轴下面那一行是刻度，值放进去像刻度
        # （会话 11 test-48：ω=−π/2 处零点的「0」）。整个上半边都放不下，才照原来的办法放
        below_axis = (0.0, ay, W, H + MAX_LABEL_H)
        if not (t.pref == "point" and t.y >= -1e-9 and pl.put(t.label, cands, (cx, cy), avoid=below_axis)):
            pl.put(t.label, cands, (cx, cy))
        anchors.append((t.label, cx, cy))
    for m, lab in pr.bands:
        if lab:
            a, b = fx(max(m.x.v, x0)), fx(min(m.x2.v, x1))
            mid = (a + b) / 2 - lab.w / 2
            pl.put(lab, [(mid + dx, top + 4 + dy, abs(dx) * 0.3 + dy) for dy in range(0, int(H * 0.6), 8) for dx in (0, -14, 14, -30, 30)]
                   + [(x, top + 2 + dy, 60 + dy) for dy in range(0, int(H * 0.6), 8) for x in (b + 4, a - lab.w - 4)], ((a + b) / 2, top + 14))
            anchors.append((lab, min(max(lab.x, a + 3), b - 3), min(max(lab.y, top + 8), ay - 8)))
    for c, lab in pr.names:
        _place_name(pl, lab, next(v for k, v in curve_px if k is c), anchors)
    for lab in pr.notes:
        _place_free(pl, lab, H)
    return _finish(pr, svg, anchors)


def _on_curve(a, b, curve_px) -> bool:
    """竖的引导线正好和曲线的竖边重合就不画。"""
    for _, parts in curve_px:
        for q in parts:
            for s, t in zip(q, q[1:]):
                if abs(s[0] - t[0]) < 0.6 and abs(a[0] - b[0]) < 0.6 and abs(s[0] - a[0]) < 0.6 \
                        and min(s[1], t[1]) - 1 <= min(a[1], b[1]) and max(a[1], b[1]) <= max(s[1], t[1]) + 1:
                    return True
    return False


def _place_xticks(pr: PanelPrep, pl: Placer, fx, ay, ax_x, xh, anchors) -> None:
    ticks = [t for t in pr.xt if t.label]
    auto = pr.p.xticks is None and (pr.p.stems or pr.p.impulses)
    if auto and not pr.p.stems:             # 谱线：挤的时候从离 0 最近的一根起隔几根标一根
        ticks = _thin_lines(pr, ticks, fx)
    elif auto and len(ticks) > 1:            # 序列：隔几个标一个，全都放得下的最小间隔
        gaps = [fx(b.at) - fx(a.at) for a, b in zip(ticks, ticks[1:])]
        need = max(t.label.w for t in ticks) + 5
        step = next((s for s in (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20) if s * min(gaps) >= need), 20)
        ticks = [t for t in ticks if round(t.at * pr.sx) % step == 0] or ticks[:1]
        shown = {id(t) for t in ticks}
        for t in pr.xt:
            if t.label and id(t) not in shown:
                t.label.must = False
    for t in sorted(ticks, key=lambda t: (not t.label.must, abs(t.at), -t.at)):
        lab, X = t.label, fx(t.at)
        w, h = lab.w, lab.h
        if _near(t.at, 0):
            c = [(ax_x - w - 4, ay + 4, 0), (ax_x + 4, ay + 4, 2), (ax_x - w - 4, ay - h - 4, 4), (ax_x + 4, ay - h - 4, 6)]
        else:
            c = [(X - w / 2, ay + 5, 0), (X - w / 2, ay - h - 5, 6)]
            near = min([abs(fx(o.at) - X) for o in pr.xt if o is not t], default=99)
            if near > 1.7 * w:          # 旁边空才往左右挪，不然分不清标的是哪一根
                c += [(X + 4, ay + 5, 7), (X - w - 4, ay + 5, 7), (X + 4, ay - h - 5, 9), (X - w - 4, ay - h - 5, 9)]
            if not auto:
                c += [(X - w / 2, ay + 6 + xh, 10)]
                c += [(x, y, 16 + k) for x, y, k in _around(X, ay, w, h, "down", 6)]
        if pl.put(lab, c, None if _near(t.at, 0) else (X, ay)) and not _near(t.at, 0):
            anchors.append((lab, X, ay))


def _every(lines: list[Tip], k: int) -> list[Tip]:
    """从离 0 最近的一根起，左右各隔 k 根取一根。"""
    out = []
    for side in (0, 1, -1):
        row = [t for t in lines if (t.x > 1e-6) - (t.x < -1e-6) == side]
        out += row[::k] if side else row
    return out


def _fits(pl: Placer, lines: list[Tip], fx, fy) -> bool:
    """这些值能不能都紧挨着自己那根标（不拉引线）。试放，不留痕迹。"""
    keep, ok = list(pl.rects), True
    for t in lines:
        near = [c for c in _around(fx(t.x), fy(t.y), t.label.w, t.label.h, t.pref, 5) if c[2] <= 5 * 0.8 + 11 * 1.2]
        if not pl.put(t.label, near):
            ok = False
            break
    pl.rects = keep
    for t in lines:
        t.label.placed = t.label.over_soft = False
    return ok


def _thin_lines(pr: PanelPrep, ticks: list[Tick], fx) -> list[Tick]:
    fixed = {m.x.v for m in pr.p.vlines}
    keep = [t for t in ticks if _near(t.at, 0) or any(_near(t.at, v) for v in fixed)]
    for side in (1, -1):
        row = sorted((t for t in ticks if t not in keep and t.at * side > 0), key=lambda t: abs(t.at))
        while len(row) > 1 and abs(fx(row[0].at) - fx(0)) < row[0].label.w / 2 + 4:   # 贴着原点的标不下，从下一根起
            row.pop(0).label.must = False
        for step in range(1, len(row) + 1):
            some = row[::step]
            if all(abs(fx(b.at) - fx(a.at)) >= (a.label.w + b.label.w) / 2 + 5 for a, b in zip(some, some[1:])):
                break
        else:
            some = row[:1]
        keep += some
        for t in row:
            t.label.must = t.label.must and t in some
    return keep


def _place_yticks(pr: PanelPrep, pl: Placer, fy, ax_x, anchors) -> None:
    for t in sorted((t for t in pr.yt if t.label), key=lambda t: (not t.label.must, -abs(t.at))):
        lab, Y = t.label, fy(t.at)
        w, h = lab.w, lab.h
        # 先放自己那一高度：紧挨着轴，左边优先；紧挨着的被曲线占了，就在同一高度往外挪（拉引线）。整行都放不下才往上下挪
        c = [(ax_x - 6 - w, Y - h / 2, 0), (ax_x + 7, Y - h / 2, 5)]
        c += [(x, Y - h / 2, 6 + d * 0.05 + s) for d in range(6, 66, 6) for x, s in ((ax_x - 6 - w - d, 0), (ax_x + 7 + d, 1))]
        c += [(ax_x - 6 - w, Y - h - 4, 12), (ax_x + 7, Y - h - 4, 13), (ax_x - 6 - w, Y + 4, 14), (ax_x + 7, Y + 4, 15)]
        if pl.put(lab, c, (ax_x, Y)):
            _ytick_anchor(pl, t, ax_x, Y, anchors)


def _place_name(pl: Placer, lab: Label, parts, anchors) -> None:
    cands, where = [], {}
    total = [pt for q in parts for pt in q]
    if not total:
        return
    for q in parts:
        for frac in (0.5, 0.35, 0.65, 0.2, 0.8, 0.08, 0.92):
            px, py = _along(q, frac)
            for x, y, base in _around(px, py, lab.w, lab.h, "up", 4):
                cands.append((x, y, base + abs(frac - 0.5) * 2))
                where[(x, y)] = (px, py)
    if pl.put(lab, cands, _along(parts[0], 0.5)):
        anchors.append((lab, *where.get((lab.x, lab.y), _along(parts[0], 0.5))))


def _along(q, frac: float) -> tuple[float, float]:
    d = [math.dist(a, b) for a, b in zip(q, q[1:])]
    s = frac * sum(d)
    for (a, b), k in zip(zip(q, q[1:]), d):
        if s <= k and k > 0:
            return a[0] + (b[0] - a[0]) * s / k, a[1] + (b[1] - a[1]) * s / k
        s -= k
    return q[-1]


def _place_free(pl: Placer, lab: Label, H: float) -> None:
    """说明文字：放在空处，右上角优先。"""
    cands = []
    for yi in range(0, int(H - lab.h), 6):
        for xi in range(0, int(W - lab.w), 8):
            cands.append((W - lab.w - xi, yi, yi * 0.35 + xi * 0.15))
    pl.put(lab, sorted(cands, key=lambda c: c[2]))


def _draw_pz(pr: PanelPrep, H: float, deadline: float) -> tuple[str, list[Label]]:
    p = pr.p
    _reset(pr)
    xnw, ynh = _name_room(pr)
    (x0, x1), (y0, y1) = pr.xr, pr.yr
    padx, pady = 26, 22
    top, right = ynh + 6, W - xnw - 6
    k = min((right - 2 * padx - 2) / (x1 - x0), (H - top - 2 * pady) / (y1 - y0))
    pr.height = H = min(H, top + 2 * pady + k * (y1 - y0))
    pl = Placer(W, H, deadline)
    left = 2.0
    cx0 = (left + right) / 2 - k * (x0 + x1) / 2
    cy0 = top + pady + k * y1
    fx, fy = (lambda x: cx0 + k * x), (lambda y: cy0 - k * y)   # noqa: E731
    ax_x, ay = fx(0), fy(0)
    svg: list[str] = []
    if p.roc:
        lo, hi = p.roc
        if p.plane == "z":
            def ring(r):
                return f"M{_f(ax_x - r)},{_f(ay)}a{_f(r)},{_f(r)} 0 1,0 {_f(2 * r)},0a{_f(r)},{_f(r)} 0 1,0 {_f(-2 * r)},0Z"
            outer = ring(k * hi) if hi is not None else f"M{_f(left)},{_f(top)}H{_f(right)}V{_f(H - 2)}H{_f(left)}Z"
            svg.append(f'<path d="{outer}{ring(k * lo) if lo else ""}" fill="{INK["red"]}" fill-opacity="0.10" fill-rule="evenodd"/>')
            for r in (lo, hi):
                if r:
                    svg.append(f'<circle cx="{_f(ax_x)}" cy="{_f(ay)}" r="{_f(k * r)}" fill="none" stroke="{INK["red"]}" stroke-width="1.2" stroke-dasharray="5 3"/>')
                    pl.line(_circle(ax_x, ay, k * r), SOFT, 0)
        else:
            a, b = (fx(lo) if lo is not None else left), (fx(hi) if hi is not None else right)
            svg.append(f'<rect x="{_f(a)}" y="{_f(top)}" width="{_f(max(0.0, b - a))}" height="{_f(H - 2 - top)}" fill="{INK["red"]}" fill-opacity="0.10"/>')
            for v in (lo, hi):
                if v is not None:
                    svg.append(_line(fx(v), top, fx(v), H - 2, INK["red"], 1.2, "5 3"))
                    pl.line([(fx(v), top), (fx(v), H - 2)], HARD)
    if p.plane == "z":
        svg.append(f'<circle cx="{_f(ax_x)}" cy="{_f(ay)}" r="{_f(k)}" fill="none" stroke="#000" stroke-width="1" stroke-dasharray="4 3"/>')
        pl.line(_circle(ax_x, ay, k), HARD)
    for t, vert in [(t, True) for t in pr.xt] + [(t, False) for t in pr.yt]:
        for gx, gy in t.guide:
            a, b = (fx(gx), fy(gy)), ((fx(gx), ay) if vert else (ax_x, fy(gy)))
            svg.append(_line(*a, *b, "#A8A8A8", 1, "3 3"))
            pl.line([a, b], SOFT, 0)
    svg += [_line(left, ay, right, ay), _arrow(right + 0.5, ay, 0, "#000"), _line(ax_x, H - 2, ax_x, top), _arrow(ax_x, top - 0.5, -math.pi / 2, "#000")]
    pl.line([(left, ay), (right, ay)], HARD)
    pl.line([(ax_x, H - 2), (ax_x, top)], HARD)
    for m, _ in pr.vecs:
        a, b = (fx(m.x.v), fy(m.y.v)), (fx(m.x2.v), fy(m.y2.v))
        svg += [_line(*a, *b, INK[m.color], 1.8), _arrow(*b, math.atan2(b[1] - a[1], b[0] - a[0]), INK[m.color], 7)]
        pl.line([a, b], HARD)
    for m in p.zeros:
        svg.append(f'<circle cx="{_f(fx(m.x.v))}" cy="{_f(fy(m.y.v))}" r="4.6" fill="#fff" stroke="{INK["red"]}" stroke-width="2"/>')
        pl.box(fx(m.x.v), fy(m.y.v), 5)
    for m in p.poles:
        x, y = fx(m.x.v), fy(m.y.v)
        svg += [_line(x - 4.5, y - 4.5, x + 4.5, y + 4.5, INK["red"], 2.2), _line(x - 4.5, y + 4.5, x + 4.5, y - 4.5, INK["red"], 2.2)]
        pl.box(x, y, 5)
    for m in p.points:
        svg.append(_dot(fx(m.x.v), fy(m.y.v), 3.4, INK[m.color]))
        pl.box(fx(m.x.v), fy(m.y.v), 3.4)
    _place_axis_names(pr, pl, ax_x, ay, H)
    anchors: list[tuple] = []
    for m, lab in pr.vecs:
        if lab:
            a, b = (fx(m.x.v), fy(m.y.v)), (fx(m.x2.v), fy(m.y2.v))
            cands = _beside(a, b, lab.w, lab.h)
            if pl.put(lab, [c[:3] for c in cands]):
                anchors.append((lab, *next(c[3:] for c in cands if (c[0], c[1]) == (lab.x, lab.y))))
    for t in pr.tips:
        pl.put(t.label, _around(fx(t.x), fy(t.y), t.label.w, t.label.h, t.pref, 5), (fx(t.x), fy(t.y)))
        anchors.append((t.label, fx(t.x), fy(t.y)))
    on_axis = [m.x.v for m in p.poles + p.zeros if _near(m.y.v, 0)]
    for t in pr.xt:
        if t.mark and not _near(t.at, 0) and not any(_near(t.at, v) for v in on_axis):
            svg.append(_line(fx(t.at), ay - 3, fx(t.at), ay + 3))
        if t.label:
            lab, X = t.label, fx(t.at)
            zero = _near(t.at, 0)
            c = [(X - lab.w / 2, ay + 5, 0), (X + 5, ay + 3, 3), (X - lab.w - 5, ay + 3, 4), (X - lab.w / 2, ay - lab.h - 5, 6),
                 (X + 5, ay - lab.h - 3, 7), (X - lab.w - 5, ay - lab.h - 3, 8)]
            c += [(X - lab.w / 2 + dx, ay + 5 + dy, 9 + abs(dx) * 0.4 + dy * 0.3) for dy in (0, 6, 12) for dx in (-14, -8, 8, 14)]
            if pl.put(lab, c[1:] if zero else c, None if zero else (X, ay)):
                anchors.append((lab, X, ay))
    for t in pr.yt:
        if t.mark and not any(_near(t.at, m.y.v) and _near(m.x.v, 0) for m in p.poles + p.zeros):
            svg.append(_line(ax_x - 3, fy(t.at), ax_x + 3, fy(t.at)))
        if t.label:
            lab, Y = t.label, fy(t.at)
            c = [(ax_x - 6 - lab.w, Y - lab.h / 2, 0), (ax_x + 7, Y - lab.h / 2, 3)]
            c += [(ax_x + s, Y + dy, 6 + abs(dy + lab.h / 2) * 0.3) for dy in (-lab.h - 2, 2, -lab.h - 8, 8) for s in (-6 - lab.w, 7)]
            if pl.put(lab, c, (ax_x, Y)):
                _ytick_anchor(pl, t, ax_x, Y, anchors)
    for lab in pr.notes:
        _place_free(pl, lab, H)
    return _finish(pr, svg, anchors)


def _circle(cx, cy, r, n: int = 48):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


# ---------------------------------------------------------------- 出 HTML

def panel_html(pr: PanelPrep, label_html, measured: bool) -> str:
    """一张小图。measured=False 时只放占位和藏起来量大小的字；label_html 由 card 给（转义、KaTeX 占位都在那边）。"""
    title = f'<div class="ftitle">{label_html(pr.p.title)}</div>' if pr.p.title else ""
    if not measured:
        labs = "".join(f'<span class="flab m {l.cls}">{label_html(l.text)}</span>' for l in pr.labels)
        return f'{title}<div class="fplot" style="height:{pr.h0}px">{labs}</div>'
    labs = "".join(f'<span class="flab {l.cls}{" bg" if l.over_soft else ""}" style="left:{_f(l.x)}px;top:{_f(l.y)}px;color:{INK[l.color]}">'
                   f"{label_html(l.text)}</span>" for l in pr.labels if l.placed)
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{_f(pr.height)}" viewBox="0 0 {W} {_f(pr.height)}">{pr.svg}</svg>'
    return f'{title}<div class="fplot" style="height:{_f(pr.height)}px">{svg}{labs}</div>'


def extra_height(preps: list[PanelPrep]) -> float:
    return sum(pr.height - pr.h0 for pr in preps)
