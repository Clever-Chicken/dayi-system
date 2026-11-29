#!/usr/bin/env python3
"""量一张卡片配图的 PDF：宽（卡片里会不会缩得太小）、墨迹高，坐标图再量轴、空档、刻度数和冲激箭长。只记问题，不拦。

从波哥画图 skill 的 figure_geometry.py 改来：Word 排版的规则（图高补到档、宽 16.6 cm、同组等高、下放、单位舍入、分图号、
对规格查横轴 lo、hi）都去掉了；没有规格，种类按模板名定（KIND）。保留的几项照波哥绘图流程：
- 纵轴：箭尖伸过最高的数据（红墨除刻度线、黑虚线、黑点）不少于 RISE_CM[0]，伸过数据上方的字不少于 CLEAR_CM[0]，
  轴名下沿高过左侧挨着的数不到 NAME_GAP_CM 报；照这几样算出该到的高，再高出 SLACK_CM 报伸多了。
- 冲激箭长：只有冲激、箭长都一样的在 ARROW_CM 里。
- 横轴两端离最外的墨和字（让给横轴名的不算）超过 SPAN_CM 警告；伸过最外的字不到 CLEAR_CM[0] 报。
- 空档：投影之间连续超过 BREAK_CM 报，有断轴斜线的超过 CUT_CM 报断口。
- 刻度数：贴着横轴那一行相邻两个数的字框隔不到 NUM_GAP_CM 报（叠过 2pt 的不报，留给 check_overlap 的「字近」）。
- 斜线分式：公式里写成 a/b 的报，波哥的图写 \\dfrac。
- 卡片宽：图宽超过 CARD_CM 时卡片里会按比例缩小，字跟着变小，报缩到多少。
要 pymupdf；没装就不量（render_reply.py 在报告里写「没跑」）。
"""

from __future__ import annotations

import argparse
import re
import sys
from functools import reduce
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_overlap import page_labels  # noqa: E402

PT_PER_CM = 72 / 2.54
COORD_KINDS = {"waveform", "sequence", "impulse", "spectrum", "polezero"}
KIND = {"waveform": "waveform", "spectrum": "spectrum", "phase": "spectrum", "sequence": "sequence", "impulse": "impulse",
        "pole-zero": "polezero", "pole-zero-roc": "polezero", "signal-flow-graph": "flow", "block-diagram": "block",
        "circuit": "circuit", "nocarry": "nocarry"}
CARD_CM = 9.8           # 卡片图框里按原大放得下的宽（card.py：289px ÷ 29.5px/cm）
INK_MIN_CM = {"waveform": 1.8, "sequence": 1.8, "impulse": 1.8, "spectrum": 1.8, "polezero": 2.5}
AXIS_KINDS = COORD_KINDS - {"polezero"}   # 零极点的纵轴另裁
RISE_CM, CLEAR_CM, SLACK_CM, ARROW_CM = (0.45, 0.6), (0.1, 0.2), 0.15, (1.16, 1.59)
SPAN_CM, BREAK_CM, CUT_CM, NUM_GAP_CM, NAME_GAP_CM, GROUP_TOL = 1.6, 3.0, 1.5, 0.1, 0.15, 0.05   # GROUP_TOL 同波哥画图 skill
ROW_CM = 0.4   # 贴着横轴那一行数离轴不超过 ROW_CM
XTICK_CM = 0.15   # 刻度挤自动修的目标：贴着横轴那一行相邻两个数的字框隔约 0.15 cm（同「刻度数」那行的提示）
BLACK, RED, SOLID = (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (None, "", "[] 0")   # SOLID：PDF 实线的 dashes
_COMMENT = re.compile(r"(?<!\\)%.*")
_MATH = re.compile(r"\(\$[^$]*\$\)|\$([^$]+)\$|\\\((.+?)\\\)")   # 头一支是 calc 的坐标 ($(a)!1/3!(b)$)，不是公式
_UPRIGHT = re.compile(r"\\(?:mathrm|text)\s*\{[^{}]*\}")


def _arrows(draws: list[dict], color: tuple) -> list[tuple[dict, pymupdf.Rect, pymupdf.Point, pymupdf.Point]]:
    """color 色的一段直线一端接同色实心箭头：(线, 箭头框, 箭头那端, 另一端)。"""
    heads = [d["rect"] for d in draws if d["type"] == "fs" and d.get("fill") == color]
    out = []
    for d in (d for d in draws if d["type"] == "s" and d.get("color") == color and [i[0] for i in d["items"]] == ["l"]):
        a, b = d["items"][0][1:]
        for tip, base in ((a, b), (b, a)):
            if head := next((h for h in heads if (h + (-1, -1, 1, 1)).contains(tip)), None):
                out.append((d, head, tip, base))
    return out


def _paths(page: pymupdf.Page) -> list[dict]:
    """get_drawings 的路径，rect 截到它所在的 \\clip 里，截没了的丢掉；路径和 seqno 跟不带 extended 的一样。"""
    boxes, out = {}, []
    for d in page.get_drawings(extended=True):
        r, box = d.get("scissor") or d["rect"], boxes.get(d.get("level", 0) - 1, page.rect)
        r = pymupdf.Rect(max(r.x0, box.x0), max(r.y0, box.y0), min(r.x1, box.x1), min(r.y1, box.y1))
        if d["type"] in ("clip", "group"):
            boxes[d["level"]] = r
        elif r.x0 <= r.x1 and r.y0 <= r.y1:
            out.append({**d, "rect": r})
    return out


def _data(d: dict) -> bool:
    """数据的墨：红（含浅红粗线，不含 1pt 的刻度线）、黑虚线、黑点；轴、黑箭头不算。"""
    red = (c := d.get("color") or d.get("fill")) and c[0] > 0.9 and c[1] < 0.6 and abs((d.get("width") or 0) - 1) > 0.05
    dot = d["type"] == "f" and any(i[0] == "c" for i in d["items"])
    return bool(red or c == BLACK and (dot or d["type"] == "s" and d.get("dashes") not in SOLID))


def _axes(draws: list[dict]) -> tuple | None:
    """(纵轴, 横轴)，各是 _arrows 的一项（线, 箭头框, 箭头那端, 另一端）；找不到带箭头的两根轴给 None。"""
    black = _arrows([d for d in draws if d.get("dashes") in SOLID], BLACK)
    up = [a for a in black if abs(a[2].x - a[3].x) < 0.1 and a[2].y < a[3].y]
    right = [a for a in black if abs(a[2].y - a[3].y) < 0.1 and a[2].x > a[3].x]
    return (max(up, key=lambda a: a[3].y - a[2].y), max(right, key=lambda a: a[2].x - a[3].x)) if up and right else None


def _open(pdf: Path) -> tuple[pymupdf.Page, list[dict], tuple | None]:
    try:
        page = pymupdf.open(pdf)[0]
    except RuntimeError as exc:
        raise ValueError(f"读不了 {pdf.name}") from exc
    return page, (draws := _paths(page)), _axes(draws)


def _cm(v: float) -> float:
    return v / PT_PER_CM


def axis_lines(labels: list[tuple], draws: list[dict], axes: tuple, exam: bool = False, cap: float = 0,
               hints: list | None = None) -> list[str]:
    """labels：(字, 各字形框并成的框, 是不是轴名)；exam：照题图画的（不量数据上方的字）；cap：允许的纵轴高（厘米），放长到它为止不算伸多了。
    hints：给了的话，能自动修的问题（轴名）往里记 {"what": "name", "cm": 纵轴要放长几厘米, "top_cm": 横轴到纵轴箭尖量出来多长}，figure_fix.py 用。"""
    cm, pt = _cm, lambda v: v * PT_PER_CM
    (vline, vhead, _, _), (_, _, _, base) = axes
    tip, x0, y0 = vhead.y0, vline["rect"].x0, base.y   # 箭尖、纵轴、横轴（PDF 坐标往下为正）
    imps = [(d, h, t, b) for d, h, t, b in _arrows(draws, RED) if abs(t.x - b.x) < 0.1 and abs(b.y - y0) < 0.6]
    lines, top = [], min((d["rect"].y0 for d in draws if _data(d)), default=y0)
    if top < y0 - pt(0.1):
        name = next((box for _, box, axis in labels if axis and box.x0 > x0 - 2 and box.y0 < tip + 6), None)   # 纵轴名挂在箭尖右下
        nums, depth = [(text, box) for text, box, axis in labels if not axis], name.y1 - tip if name else 0
        above = [(t, b) for t, b in nums if b.y0 < top]
        side = [(t, b) for t, b in nums if name and b.x1 > x0 - pt(0.5) and b.x0 < name.x1 + pt(0.3)]
        under = [d["rect"].y0 for d in draws if name and _data(d) and d["rect"].x1 > name.x0 and d["rect"].x0 < name.x1]
        need = min([top - pt(RISE_CM[1])] + [b.y0 - pt(CLEAR_CM[1]) for _, b in above]
                   + [y - pt(CLEAR_CM[1]) - depth for y in [b.y0 for _, b in side] + under])
        rise = cm(top - tip)
        lines.append(f"不合 纵轴：箭尖伸过最高的数据 {rise:.2f} cm，要约 0.6 cm" if rise < RISE_CM[0]
                     else f"通过 纵轴：箭尖伸过最高的数据 {rise:.2f} cm")
        lines += [f"不合 纵轴：箭尖只伸过「{t}」{cm(b.y0 - tip):.2f} cm，要约 0.2 cm"
                  for t, b in above if not exam and cm(b.y0 - tip) < CLEAR_CM[0]]
        if left := [(cm(b.y0 - name.y1), t) for t, b in side if (b.x0 + b.x1) / 2 < x0 and b.y1 < y0]:   # 纵轴上的数
            gap, near = min(left)
            if gap < NAME_GAP_CM and hints is not None:
                hints.append({"what": "name", "cm": round(CLEAR_CM[1] - gap, 3), "top_cm": round(cm(y0 - tip), 3)})
            lines.append(f"不合 轴名：纵轴名下沿只高过左侧的「{near}」{gap:.2f} cm，纵轴放长到约 0.2 cm" if gap < NAME_GAP_CM
                         else f"通过 轴名：纵轴名下沿高过左侧的「{near}」{gap:.2f} cm")
        if cm(need - tip) > SLACK_CM and cm(y0 - tip) > cap + GROUP_TOL:
            lines.append(f"不合 纵轴：照数据、端头的字和轴名该伸约 {cm(top - need):.2f} cm，多伸了 {cm(need - tip):.2f} cm")
    wave = [d for d in draws if d["type"] == "s" and d.get("color") == RED and _data(d) and all(d is not a[0] for a in imps)]
    lens = [cm(abs((h.y0 if t.y < b.y else h.y1) - y0)) for _, h, t, b in imps]
    if lens and not wave and max(lens) - min(lens) <= 0.05:
        lines.append(f"警告 冲激箭长：只有冲激、强度一样，箭长 {lens[0]:.2f} cm，要约 1.5 cm（1.2–1.6 cm）"
                     if not ARROW_CM[0] <= lens[0] <= ARROW_CM[1] else f"通过 冲激箭长：{lens[0]:.2f} cm")
    return lines


def _runs(boxes: list[tuple[float, float]], lo: float, hi: float) -> list[tuple[float, float]]:
    """[lo, hi] 里各框投影并成的几段，按次序。"""
    runs: list[list[float]] = []
    for a, b in sorted((max(a, lo), min(b, hi)) for a, b in boxes if b > lo and a < hi):
        if runs and a <= runs[-1][1]:
            runs[-1][1] = max(runs[-1][1], b)
        else:
            runs.append([a, b])
    return runs


def frame_lines(labels: list[tuple], draws: list[dict], axes: tuple, pointwise: bool = False, over: tuple | None = None,
                hints: list | None = None) -> list[str]:
    """横轴两端（空白、伸过端头的字）、两根轴上的空档和断口、贴着横轴那一行相邻数的间距。pointwise：逐点对照的图，空档只警告。
    hints：给了的话，横轴哪端伸得不够往里记 {"what": "xaxis", "side": "left"/"right", "cm": 要伸长几厘米, "axis_cm": 横轴量出来多长}；
    贴着横轴那一行有相邻两个数的字框隔不到 XTICK_CM（叠着的也算）时记 {"what": "xtick", "pairs": [[字框间距, 中心距], …]（厘米，只列不够的），
    "texts": 这一行的字, "y_cm": [这一行上沿, 下沿]（离页顶）, "axis_cm": 横轴量出来多长}，figure_fix.py 按它算横向单位要放大几倍。"""
    (_, vhead, vtip, _), (_, hhead, htip, _) = axes
    x0, y0, pt = vtip.x, htip.y, lambda v: v * PT_PER_CM
    straight = [d for d in draws if d["type"] == "s" and d.get("color") == BLACK and d.get("dashes") in SOLID
                and [i[0] for i in d["items"]] == ["l"]]
    hseg = [d for d in straight if all(abs(q.y - y0) < 0.1 for q in d["items"][0][1:])]
    vseg = [d for d in straight if all(abs(q.x - x0) < 0.1 for q in d["items"][0][1:])]
    cuts = [d["rect"] for d in straight   # \spanbreak 的斜线：长约 0.28 cm，不横不竖
            if 6 < abs(d["items"][0][1] - d["items"][0][2]) < 10 and min(d["rect"].width, d["rect"].height) > 0.5]
    left, right, top, bottom = min(d["rect"].x0 for d in hseg), hhead.x1, vhead.y0, max(d["rect"].y1 for d in vseg)
    vname = next((b for _, b, axis in labels if axis and b.x0 > x0 - 2 and b.y0 < vhead.y1 + 6), None)
    hname = next((b for _, b, axis in labels if axis and b is not vname), None)
    skip = {id(d) for d in draws if d["type"] == "fs" and d["rect"] in (hhead, vhead) or d["rect"] in cuts}   # 断轴的斜线不算墨
    ink = [(d["rect"], id(d)) for d in draws if id(d) not in skip] + [(b, id(b)) for _, b, _ in labels]
    hid, vid = {id(d) for d in hseg} | {id(hname)}, {id(d) for d in vseg} | {id(vname)}
    xs = _runs([(r.x0, r.x1) for r, k in ink if k not in hid], left, right)
    ys = _runs([(r.y0, r.y1) for r, k in ink if k not in vid], top, bottom)
    lines = []
    for axis, start, runs, marks in (("横轴", left, xs, [(r.x0 + r.x1) / 2 for r in cuts if abs((r.y0 + r.y1) / 2 - y0) < 3]),
                                     ("纵轴（从箭尖量）", top, ys, [(r.y0 + r.y1) / 2 for r in cuts if abs((r.x0 + r.x1) / 2 - x0) < 3])):
        for (_, a), (b, _) in zip(runs, runs[1:]):
            cut, gap, at = any(a < c < b for c in marks), _cm(b - a), f"{axis}{_cm(a - start):.2f}–{_cm(b - start):.2f} cm 处"
            if gap > (CUT_CM if cut else BREAK_CM):   # 逐点对照的同伴那一段可能有墨，只警告
                lines.append(f"{('不合', '警告')[pointwise]} 空档：{at}" + (f"断口 {gap:.2f} cm，两侧平移到约 1 cm" if cut
                             else f"连续 {gap:.2f} cm 没墨没字，用 \\spanbreak 断开、断口留约 1 cm"))
    words = [(text, b) for text, b, axis in labels if not axis]
    row = lambda b: 0 <= _cm(b.y0 - y0) <= ROW_CM or 0 <= _cm(y0 - b.y1) <= ROW_CM   # noqa: E731  贴着横轴那一行
    far = [(text, b) for text, b in words if min(abs(b.x1 - x0), abs(b.x0 - x0)) > pt(ROW_CM)   # 纵轴旁的数、原点的 0、图名和选项号不算
           and (row(b) or any(_data(d) and (d["rect"] + (-pt(0.3), -pt(0.3), pt(0.3), pt(0.3))).intersects(b) for d in draws))]
    outer = [(side, text, _cm(b.x0 - left if side == "左" else right - b.x1))
             for side, (text, b) in (("左", min(far, key=lambda w: w[1].x0)), ("右", max(far, key=lambda w: w[1].x1)))] if far else []
    lines += [f"不合 横轴：{side}端只伸过「{text}」{gap:.2f} cm，要约 0.2 cm（纵轴名不算）"
              for side, text, gap in outer if gap < CLEAR_CM[0]]
    if hints is not None:
        hints += [{"what": "xaxis", "side": {"左": "left", "右": "right"}[side], "cm": round(CLEAR_CM[1] - gap, 3),
                   "axis_cm": round(_cm(right - left), 3)} for side, text, gap in outer if gap < CLEAR_CM[0]]
    if xs:   # 让给横轴名的一截不算空白
        ends = (_cm(xs[0][0] - left), _cm((min(right, hname.x0 - pt(CLEAR_CM[1])) if hname else right) - xs[-1][1]))
        bare = [f"{'左右'[i]}端离最外的墨和字 {gap:.2f} cm" for i, gap in enumerate(ends) if gap > SPAN_CM and not pointwise]
        lines.append(f"警告 横轴空白：{'、'.join(bare)}，收到约 0.6 cm" if bare else
                     f"通过 横轴两端：离最外的墨和字 {ends[0]:.2f}、{ends[1]:.2f} cm"
                     + "".join(f"，{s}端伸过「{u}」{g:.2f} cm" for s, u, g in outer))
    line = sorted((b.y0 > y0, b.x0, text, b) for text, b in words if row(b))   # 轴下、轴上各比各的
    if near := [(_cm(c.x0 - b.x1), f"「{s}」和「{u}」") for (k, _, s, b), (m, _, u, c) in zip(line, line[1:])
                if k == m and c.x0 > b.x1 - 2 and min(b.y1, c.y1) > max(b.y0, c.y0)]:
        gap, pair = min(near)
        lines.append(f"不合 刻度数：{pair}的字框只隔 {gap:.2f} cm，横向拉宽到约 0.15 cm" if gap < NUM_GAP_CM
                     else f"通过 刻度数：相邻两个数最近隔 {gap:.2f} cm（{pair}）")
    if hints is not None:   # 刻度挤自动修用：叠过 2pt 的（上面「刻度数」跳过的）也算，拉宽后间距 = 原间距 + (倍数 − 1) × 中心距
        tight = [(round(_cm(c.x0 - b.x1), 3), round(_cm((c.x0 + c.x1 - b.x0 - b.x1) / 2), 3))
                 for (k, _, _, b), (m, _, _, c) in zip(line, line[1:]) if k == m and min(b.y1, c.y1) > max(b.y0, c.y0)]
        if tight := [[g, d] for g, d in tight if g < XTICK_CM and d > 0]:
            hints.append({"what": "xtick", "pairs": tight, "texts": sorted({t for _, _, t, _ in line}),
                          "y_cm": [round(_cm(min(w[3].y0 for w in line)), 3), round(_cm(max(w[3].y1 for w in line)), 3)],
                          "axis_cm": round(_cm(right - left), 3)})
    return lines


def slashes(body: str) -> list[str]:
    """公式里写成斜线的分式，一种只报一次。calc 的坐标 ($(a)!1/3!(b)$) 不是公式。"""
    tex = _COMMENT.sub("", body)
    maths = [m[0] for m in _MATH.finditer(tex) if (b := m[1] or m[2]) and re.search(r"/[\s(){}]*[^\s(){}]", _UPRIGHT.sub("", b))]
    return [f"警告 斜线分式：{'、'.join(dict.fromkeys(maths))} 写成分数线上下排的 \\dfrac"] if maths else []


def check(pdf: Path, template: str, body: str = "", hints: list | None = None) -> list[str]:
    """一张图的结论行，「不合」「警告」开头的是问题。hints 见 axis_lines、frame_lines：能自动修的三类（轴名、横轴两端、刻度挤）。"""
    kind = KIND.get(template, "")
    page, draws, axes = _open(pdf)
    width, height = _cm(page.rect.width), _cm(page.rect.height)
    lines = [f"尺寸 {width:.2f} cm × {height:.2f} cm"]
    lines.append(f"警告 宽：{width:.2f} cm，卡片里缩到 {CARD_CM / width:.0%}，图里的字约 {12.5 * CARD_CM / width:.1f}px"
                 if width > CARD_CM + 0.05 else f"通过 宽：{width:.2f} cm，卡片里按原大放")
    if least := INK_MIN_CM.get(kind, 0):
        pix = page.get_pixmap(dpi=220, colorspace=pymupdf.csGRAY, alpha=False)
        data, w = pix.samples, pix.width
        rows = [y for y in range(pix.height) if min(data[y * w:(y + 1) * w]) < 250]
        ink = (rows[-1] - rows[0] + 1) / 220 * 2.54 if rows else 0.0
        lines.append(f"{'通过' if ink >= least else '不合'} 墨迹高：{ink:.2f} cm，下限 {least} cm")
    lines += slashes(body)
    if kind in COORD_KINDS:
        if not axes:
            return lines + ["警告 轴：PDF 里找不到带箭头的两根轴，没量"]
        labels = [(text, reduce(lambda a, b: a | b, rects), axis) for text, rects, axis in page_labels(page, draws) if rects]
        lines += axis_lines(labels, draws, axes, hints=hints) if kind in AXIS_KINDS else []
        lines += frame_lines(labels, draws, axes, False, None, hints=hints)
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="量卡片配图的 PDF")
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--template", default="waveform")
    a = ap.parse_args(argv)
    lines = check(a.pdf, a.template)
    print("\n".join(lines))
    return 1 if any(l.startswith("不合") for l in lines) else 0


if __name__ == "__main__":
    sys.exit(main())
