"""从 signal-exam-figure-core 拷来，check_overlap.py 用：公式横线归字，渲只留字、只留笔画的两张有墨图，量字离笔画几步和墨框间空白，相邻的命中并成一处。"""
from __future__ import annotations

import math
import re
from pathlib import Path

import pymupdf

DPI = 600
DARK = 128
PX_PER_CM = DPI / 2.54
_INKED = bytes(int(v < DARK) for v in range(256))


def is_bar(path: dict, ink_widths: list[float]) -> bool:
    """TeX 画的公式横线：黑色实线，一段水平直线，线宽不是本家预导言的墨水线宽 ink_widths。"""
    items, width = path["items"], path.get("width") or 1
    return (path.get("dashes") in (None, "", "[] 0") and len(items) == 1 and items[0][0] == "l"
            and abs(items[0][1].y - items[0][2].y) <= 0.01
            and not any(path.get("color") or (0, 0, 0)) and all(abs(width - w) >= 0.01 for w in ink_widths))


def math_rules(page: pymupdf.Page, ink_widths: list[float]) -> list[pymupdf.Rect]:
    """公式横线（根号、分数线）算字不算笔画：is_bar，横线上方 4.5pt、下方 9pt 内的字从左到右把它盖满，中间空当不超过 4pt（运算符两边的空）。
    分数线在分母上方约 4pt，根号横线在根号上方约 1pt，根号里末字是下标时在横线下约 6.7pt（波哥第 657 条）；墨水线宽的线落在字框里不算字。"""
    chars, rules = [box for _, box, _ in chars_on(page)], []
    for path in (path for path in page.get_drawings() if is_bar(path, ink_widths)):
        (_, start, end), width = path["items"][0], path.get("width") or 1
        x0, x1, y = min(start.x, end.x), max(start.x, end.x), start.y
        cover = x0
        for box in sorted((c for c in chars if c.y0 - 9 <= y <= c.y1 + 4.5 and c.x1 > x0 and c.x0 < x1), key=lambda c: c.x0):
            if box.x0 > cover + 4:
                break
            cover = max(cover, box.x1)
        if cover >= x1 - 1.5:
            half = width / 2 + 0.3  # MuPDF 量笔画的框时四周都加半个线宽，两端也加。
            rules.append(pymupdf.Rect(x0, y, x1, y) + (-half, -half, half, half))
    return rules


def layer(pdf: Path, keep: str, ink_widths: list[float]) -> tuple[int, int, int]:
    """PDF 第一页只留字（keep="text"）或只留笔画（公式横线归字）的一张 DPI 图：(有墨记 1、一像素一字节逐行拼成的大整数, 宽, 像素数)。
    三个通道里最暗的一个低于 DARK 算有墨，红线在灰度图里是 129。"""
    page = pymupdf.open(pdf)[0]
    rules = math_rules(page, ink_widths) if keep != "text" else []
    page.add_redact_annot(page.rect, fill=False, cross_out=False)
    graphics, text = ((pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED, pymupdf.PDF_REDACT_TEXT_NONE) if keep == "text"
                      else (pymupdf.PDF_REDACT_LINE_ART_NONE, pymupdf.PDF_REDACT_TEXT_REMOVE))
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=graphics, text=text)
    if rules:
        for rect in rules:
            page.add_redact_annot(rect, fill=False, cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                              text=pymupdf.PDF_REDACT_TEXT_NONE)
    pix = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csRGB, alpha=False)
    s, w = pix.samples.translate(_INKED), pix.width
    return int.from_bytes(s[0::3], "big") | int.from_bytes(s[1::3], "big") | int.from_bytes(s[2::3], "big"), w, w * pix.height


def reach(ink: int, txt: int, w: int, n: int, steps: int) -> dict[tuple[int, int], int]:
    """字的有墨像素离笔画几步：0 是压上；笔画每扩一步（十字、方块交替，近似圆），新碰上的记下步数，扩 steps 步为止。"""
    full, first = (1 << 8 * n) - 1, {}
    for step in range(steps + 1):
        for hit in re.finditer(b"\x01", (txt & ink).to_bytes(n, "big")):
            first.setdefault((hit.start() % w, hit.start() // w), step)
        wide = ink | ink << 8 | ink >> 8
        tall = wide if step % 2 else ink
        ink = (wide | tall << 8 * w | tall >> 8 * w) & full
    return first


def inkbox(mask: bytes, w: int, r: pymupdf.Rect) -> tuple[int, int, int, int] | None:
    """字形框（四周放一像素）里有墨像素的外框，像素，含两端；没有墨给 None。"""
    x0, x1 = max(int(r.x0 * DPI / 72) - 1, 0), min(math.ceil(r.x1 * DPI / 72) + 1, w)
    rows = [(y, row) for y in range(max(int(r.y0 * DPI / 72) - 1, 0), min(math.ceil(r.y1 * DPI / 72) + 1, len(mask) // w))
            if (row := mask[y * w + x0:y * w + x1]).find(1) >= 0]
    return (x0 + min(row.find(1) for _, row in rows), rows[0][0], x0 + max(row.rfind(1) for _, row in rows), rows[-1][0]) if rows else None


def gap(a: tuple[int, ...], b: tuple[int, ...]) -> float:
    """两个墨框间的空白像素：横、竖各数空白列、行，两向都隔开时取斜边。"""
    dx, dy = max(b[0] - a[2], a[0] - b[2]) - 1, max(b[1] - a[3], a[1] - b[3]) - 1
    return math.hypot(max(dx, 0), max(dy, 0))


def chars_on(page: pymupdf.Page, flags: int | None = None) -> list[tuple[str, pymupdf.Rect, tuple[float, float]]]:
    """页上每个非空白字：(字, 字框, 基线起点)。"""
    blocks = page.get_text("rawdict", flags=flags)["blocks"]
    spans = (span for block in blocks for line in block.get("lines", []) for span in line["spans"])
    return [(ch["c"], pymupdf.Rect(ch["bbox"]), ch["origin"]) for span in spans for ch in span["chars"] if ch["c"].strip()]


def clusters(hits: list[tuple[int, int]], cell: int) -> list[list[tuple[int, int]]]:
    """边长 cell 的格子相邻就并成一处，按上、左排。"""
    cells: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for x, y in hits:
        cells.setdefault((x // cell, y // cell), []).append((x, y))
    seen, groups = set(), []
    for start in (c for c in cells if c not in seen):
        seen.add(start)
        stack, group = [start], []
        while stack:
            cx, cy = stack.pop()
            group.extend(cells[(cx, cy)])
            new = [c for c in ((cx + dx, cy + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)) if c in cells and c not in seen]
            seen.update(new)
            stack.extend(new)
        groups.append(group)
    return sorted(groups, key=lambda g: (min(y for _, y in g), min(x for x, _ in g)))
