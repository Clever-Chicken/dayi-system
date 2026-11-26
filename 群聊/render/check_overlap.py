#!/usr/bin/env python3
"""压线检查：字和笔画相交、贴近，字和字挨得太近就报。从波哥画图 skill 拷来，只记不拦；弧的检查只对信号流图跑（种类由调用方按模板名给）。

读 render_tikz.py 留下的 PDF，同一页渲两张 600 dpi 图：一张只留笔画，一张只留字，红线也算有墨（overlap_core.layer）。
- 压线：同一像素两张都有墨，相邻的并成一处，附上那里的字。
- 近距：笔画逐像素外扩（overlap_core.reach），字的墨在 NEAR_CM 内碰上就报，和压线连成一片的不另报。
  跑通记录第 201 条「−」离箭头底角 0.014 cm 被打回；\\examaxis 的轴名离箭头约 0.025 cm，图审都过。
- 字近：两个标注（page_labels 分）各字的墨框间横、竖数空白，小于 LABEL_CM 就报，一方是轴名用 AXIS_CM。
  第 174 条两个分数竖成一列隔 0.064 cm 被打回，过了图审的现成图最近 0.089 cm（叠放的两个分数、电源圈里的 ±）；
  第 202 条横轴末端的数字和轴名 w 隔 0.13–0.14 cm 被打回（第 7 条要约 0.2 cm），改到 0.2 cm 才过；
  第 174 条首审纵轴名 f(t) 和 1/2 隔 0.16 cm 算合。
- 弧（只查流图，找不到同主名规格的也查）：sfgarc 的 to[out,in] 在 PDF 里是只描不填、只有一段三次曲线的红路径。
  两端在同一行的要左右对称（绘图流程第 22 条），两条弧除了在结点上（离端点 ARC_TOUCH_CM 内）汇合不相交，
  在结点上汇合的两条切线差约 15°。同一行端点两两交错的两条放同侧必交，许交一次；逐一试各弧换不换侧，
  同侧交错的对数比最少的多就报「弧可少交」，印出最少要换的几条。
  波哥跑通记录第 558 条：8、18 共终点，外弧进结点比内弧平，在 R 前交叉。
"""
from __future__ import annotations

import argparse
import math
import sys
from itertools import combinations, product
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from overlap_core import DPI, PX_PER_CM, chars_on, clusters, gap, inkbox, is_bar, layer, reach  # noqa: E402

INK_WIDTHS = [w * 72 / 72.27 for w in (0.5, 0.65, 1.0)]  # 预导言的黑线线宽（换成 PDF 的 bp）；TeX 的分数线约 0.776 bp
NEAR_CM, LABEL_CM, AXIS_CM = 0.02, 0.075, 0.15  # 出处见开头
ARC_TOUCH_CM, ARC_TOL, ARC_FAN = 0.1, 0.5, 14.5   # 结点半径 0.07 cm；对称的容差（bp）；汇合的切线差（°，约 15°）


def page_labels(page: pymupdf.Page, draws: list[dict] | None = None) -> list[tuple[str, list[pymupdf.Rect], bool]]:
    """把字分成标注：(字，各字的字形框，是不是轴名)。字形框竖向贴着字形，横向是字宽。

    按 get_texttrace 的 seqno（绘制次序）分：一个 \\node 的字 seqno 相同，相邻两个标注可以连号。
    分式、根号的横线把一个 \\node 隔成几段，前后两段 seqno 差 2、中间那号是 is_bar、上下 4.5pt 内挨着两段，就并成一个。
    轴名是 \\examaxis 画在轴线末端的那个：首段 seqno 前 2 号是黑色实心箭头（又填又描，打点的黑点只填），
    前 3 号是止于箭头的黑色实线，整个标注离箭头 4pt 以内。
    """
    glyphs = {(round(o[0], 1), round(o[1], 1)): box for _, box, o in chars_on(page, pymupdf.TEXT_ACCURATE_BBOXES)}
    draws = {d["seqno"]: d for d in draws or page.get_drawings()}
    spans, box, root, out = page.get_texttrace(), {}, {}, {}
    for span in spans:
        box[span["seqno"]] = box.get(span["seqno"], pymupdf.Rect(span["bbox"])) | span["bbox"]
    for span in spans:
        seq = span["seqno"]
        if seq not in root:
            bar, head, axis = draws.get(seq - 1), draws.get(seq - 2, {}), draws.get(seq - 3, {})
            join = (seq - 2 in root and bar and is_bar(bar, INK_WIDTHS)
                    and all((bar["rect"] + (-1, -4.5, 1, 4.5)).intersects(box[k]) for k in (seq - 2, seq)))
            arrow = (head.get("type") == "fs" and not any(head.get("fill") or (1,))
                     and not any(axis.get("color") or (1,)) and axis.get("dashes") in (None, "", "[] 0"))
            tip = head["rect"] + (-4, -4, 4, 4) if arrow else None
            tip = tip if tip and [it[0] for it in axis["items"]] == ["l"] and any(tip.contains(p) for p in axis["items"][0][1:]) else None
            root[seq] = root[seq - 2] if join else seq
            out.setdefault(root[seq], ["", [], tip, box[seq]])[0] += "/" if join else ""
            out[root[seq]][3] |= box[seq]
        for u, _, o, bbox in span["chars"]:
            if chr(u).strip():
                out[root[seq]][0] += chr(u)
                out[root[seq]][1].append(glyphs.get((round(o[0], 1), round(o[1], 1)), pymupdf.Rect(bbox)))
    return [(text, rects, bool(tip and tip.intersects(hull))) for text, rects, tip, hull in out.values()]


def _at(x: float, y: float, chars: list | None = None) -> str:
    """像素坐标写成「字「…」在 (x cm, y cm)」，不给 chars 只写位置。"""
    point, where = pymupdf.Point(x, y) * 72 / DPI, f"在 ({x / PX_PER_CM:.2f} cm, {y / PX_PER_CM:.2f} cm)"
    return where if chars is None else f"字「{''.join(c for c, box, _ in chars if box.contains(point)) or '?'}」{where}"


def _bezier(p: list, n: int = 48) -> list[tuple[float, float]]:
    return [tuple(sum(w * q[k] for w, q in zip(((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3), p)) for k in (0, 1))
            for t in (i / n for i in range(n + 1))]


def _cross(a, b, c, d) -> pymupdf.Point | None:
    """线段 ab、cd 的交点。"""
    r, s, e = (b[0] - a[0], b[1] - a[1]), (d[0] - c[0], d[1] - c[1]), (c[0] - a[0], c[1] - a[1])
    den = r[0] * s[1] - r[1] * s[0]
    t, u = ((e[0] * s[1] - e[1] * s[0]) / den, (e[0] * r[1] - e[1] * r[0]) / den) if den else (-1, -1)
    return pymupdf.Point(a[0] + t * r[0], a[1] + t * r[1]) if 0 <= t <= 1 and 0 <= u <= 1 else None


def arc_findings(page: pymupdf.Page) -> list[str]:
    """弧不对称、弧交叉、弧贴合、弧可少交，见开头。弧的两端落在结点圈上，两端高差在 ARC_TOUCH_CM 内算同一行。"""
    arcs = [d["items"][0][1:] for d in page.get_drawings()
            if d.get("color") == (1.0, 0.0, 0.0) and not d.get("fill") and [it[0] for it in d["items"]] == ["c"]]
    touch, curves = ARC_TOUCH_CM * 72 / 2.54, [_bezier(p) for p in arcs]
    row, up, fwd = [abs(p[0].y - p[3].y) < touch for p in arcs], [p[1].y < p[0].y for p in arcs], [p[0].x < p[3].x for p in arcs]
    cm = lambda q: f"({q.x * 2.54 / 72:.2f}, {q.y * 2.54 / 72:.2f})"
    name = lambda p: f"{cm(p[0])} 到 {cm(p[3])}"
    heading = lambda end, ctrl: math.degrees(math.atan2(ctrl.y - end.y, ctrl.x - end.x))
    lines = [f"不合 弧不对称：{name(p)} cm 的弧，两端写成 out=θ、in=180-θ（下弧取负）" for p, flat in zip(arcs, row)
             if flat and (abs(p[1].y - p[0].y - p[2].y + p[3].y) > ARC_TOL or abs(p[1].x - p[0].x + p[2].x - p[3].x) > ARC_TOL)]
    tied = []   # 同一行、端点两两交错的弧对；上弧、下弧从结点圈的上下沿出发，同一行的两端高差放到 2 倍
    for (i, p), (j, q) in combinations(enumerate(arcs), 2):
        hits = []
        for h in (_cross(*s, *u) for s in zip(curves[i], curves[i][1:]) for u in zip(curves[j], curves[j][1:])):
            if h is not None and min(abs(h - e) for e in (p[0], p[3], q[0], q[3])) > touch and all(abs(h - k) > 2 for k in hits):
                hits.append(h)
        a, b = sorted((p[0].x, p[3].x)), sorted((q[0].x, q[3].x))
        interleave = row[i] and row[j] and abs(p[0].y - q[0].y) < 2 * touch \
            and min(abs(x - y) for x in a for y in b) > touch and (a[0] < b[0] < a[1] < b[1] or b[0] < a[0] < b[1] < a[1])
        tied += [(i, j)] if interleave else []
        if len(hits) > (interleave and up[i] == up[j]):
            lines.append(f"不合 弧交叉：{name(p)} 的弧和 {name(q)} 的弧在 {cm(hits[0])} cm 相交")
        for (e, c), (f, g) in product(((p[0], p[1]), (p[3], p[2])), ((q[0], q[1]), (q[3], q[2]))):
            if abs(e - f) < touch and (fan := abs((heading(e, c) - heading(f, g) + 180) % 360 - 180)) < ARC_FAN:
                lines.append(f"不合 弧贴合：{name(p)} 的弧和 {name(q)} 的弧在 {cm(e)} cm 汇合，切线只差 {fan:.0f}°，要约 15°")
    ids = sorted({k for pair in tied for k in pair})
    cost = lambda side: (sum(side[i] == side[j] for i, j in tied), sum(side[k] != fwd[k] for k in ids))   # 一样少的照默认侧
    best = min((dict(zip(ids, s)) for s in product((False, True), repeat=len(ids))), key=cost)
    if cost(best)[0] < (now := cost(up)[0]):
        flip = "、".join(name(arcs[k]) for k in ids if best[k] != up[k])
        lines.append(f"不合 弧可少交：同一行同侧端点交错的有 {now} 对，把 {flip} cm 的弧换到另一侧只剩 {cost(best)[0]} 对")
    return lines


def check(pdf: Path, kind: str = "") -> list[str]:
    """kind 是 figure_geometry.KIND 的种类，'flow' 才查弧。"""
    (ink, w, n), (txt, _, _) = (layer(pdf, keep, INK_WIDTHS) for keep in ("graphics", "text"))
    steps, page = reach(ink, txt, w, n, math.ceil(NEAR_CM * PX_PER_CM)), pymupdf.open(pdf)[0]
    chars, lines = chars_on(page), []
    for group in clusters([p for p, step in steps.items() if not step], DPI // 72):
        xs, ys = [x for x, _ in group], [y for _, y in group]
        lines.append(f"不合 压线：{_at((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, chars)}，{len(group)} 个像素")
    for group in clusters(list(steps), DPI // 72):
        x, y = min(group, key=steps.get)
        if steps[x, y]:
            lines.append(f"不合 近距：{_at(x, y, chars)}，离笔画 {(steps[x, y] - 1) / PX_PER_CM:.3f} cm，要 ≥ {NEAR_CM} cm")
    marks = txt.to_bytes(n, "big")
    labels = [(text, [b for b in (inkbox(marks, w, r) for r in rects) if b], axis) for text, rects, axis in page_labels(page)]
    for i, (text1, boxes1, axis1) in enumerate(labels):
        for text2, boxes2, axis2 in labels[i + 1:]:
            space, a, b = min(((gap(a, b), a, b) for a in boxes1 for b in boxes2), default=(math.inf, None, None))
            if space / PX_PER_CM < (need := AXIS_CM if axis1 or axis2 else LABEL_CM):
                where = _at((a[0] + a[2] + b[0] + b[2]) / 4, (a[1] + a[3] + b[1] + b[3]) / 4)
                lines.append(f"不合 字近：「{text1}」和「{text2}」{where}，墨隔 {space / PX_PER_CM:.3f} cm，要 ≥ {need} cm")
    return lines + (arc_findings(page) if kind == "flow" else [])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="查字和笔画相交、贴近，字和字太近")
    parser.add_argument("pdf", type=Path, nargs="+")
    parser.add_argument("--kind", default="")
    args = parser.parse_args(argv)
    bad = False
    for pdf in args.pdf:
        try:
            found = check(pdf, args.kind)
        except Exception as exc:
            print(f"无法读取 {pdf}：{exc}", file=sys.stderr)
            return 2
        print(f"{pdf.name}：" + (f"{len(found)} 处" if found else "通过 压线、近距、字近") + "".join("\n  " + line for line in found))
        bad = bad or bool(found)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
