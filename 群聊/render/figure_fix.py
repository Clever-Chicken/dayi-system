"""图的排版问题自动修：检查报「轴名」（纵轴名压着最上面的刻度）、「横轴两端」（横轴伸出最外面的刻度或字不够）时（决策第 73 条），
把 \\examaxis 对应的数值调大；报「刻度数」或横轴刻度之间的「字近」时（第 124 条），把 tikzpicture 的横向单位 x=…cm 调大。
交给 render_reply 再编一次。不用模型重画，每张图最多多编一次，几类同时报的合在这一次里改。只用标准库。

- 只认主体里恰好一个 \\examaxis、前四个参数都是写死的数（可带正负号和小数点）的；多根轴、参数是宏或表达式的不修，记理由。
- 轴名、横轴两端：要放长多少厘米由 figure_geometry.check 的 hints 给（目标是约 0.2 cm，同检查里的 CLEAR_CM[1]）；厘米换成坐标单位用
  量出来的轴长：纵轴是横轴到箭尖的长度 ÷ ymax，横轴是两端的长度 ÷ (xmax − xmin)。这样 tikzpicture、scope 里的 x=、y=、scale 都不用解析。
  换算出来的单位不在 0.05–5 cm 之间的（量错了轴）不修。轴名：ymax 加；横轴左端：xmin 减；横轴右端：xmax 加。数值往大里取到 0.01。
- 刻度挤：字不随 x 变宽，只有位置变，横向放大 s 倍后相邻两个数的字框间距 = 原间距 + (s − 1) × 中心距。取让每一对都到 XTICK_CM 的 s。
  - 只改 \\begin{tikzpicture}[…] 里写死的 x=数cm；没写、不是 cm、主体里别处（scope、node）另有 x= 的不改。
  - 横轴（xmin 到 xmax，按量出来的轴长算，先算上同一次对 xmin、xmax 的改动）不超过 WIDTH_CM；放不下就只放到 WIDTH_CM。
    需要值往上取、上限往下取，到 0.001。已经到 WIDTH_CM、一点放不开的不改。
  - 和轴名、横轴两端一起报时：放到 WIDTH_CM 估计最近一对还隔不到 NUM_GAP_CM（检查报「刻度数」的线），这次就不拉宽，只修另两类，
    免得重查还挤、整张退回，连另两类的修也丢了（会话 0 第二轮定的）。只有刻度一类时照样放到 WIDTH_CM 再查。
- 留不留新图由 render_reply.autofix 定：这次真改了的几类（Fix.tried）不再报、问题总数没变多才留。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

FIXABLE = ("name", "xaxis", "xtick")
XTICK_CM, NUM_GAP_CM, WIDTH_CM = 0.15, 0.1, 9.0   # 前两个同 figure_geometry 的 XTICK_CM、NUM_GAP_CM（这里不 import 它，它要 pymupdf）
_NUM = r"\s*([+-]?(?:\d+\.?\d*|\.\d+))\s*"
_AXIS = re.compile(r"\\examaxis\s*(\[[^\[\]{}]*\])?\s*\{" + _NUM + r"\}\s*\{" + _NUM + r"\}\s*\{" + _NUM + r"\}\s*\{" + _NUM + r"\}")
_ANY = re.compile(r"\\examaxis(?![A-Za-z@])")
_COMMENT = re.compile(r"(?<!\\)%.*")
_PIC = re.compile(r"\\begin\s*\{tikzpicture\}\s*\[([^\[\]]*)\]")
_XKEY = re.compile(r"(?<![A-Za-z])x\s*=")                                  # x= 本身；xshift=、xscale= 不算
_XCM = re.compile(r"(?<![A-Za-z])x\s*=\s*(\d+\.?\d*|\.\d+)\s*cm(?![A-Za-z])")
_NEAR = re.compile(r"不合 字近：「(.+?)」和「(.+?)」在 \(([-\d.]+) cm, ([-\d.]+) cm\)")


@dataclass
class Fix:
    body: str | None = None          # 改过的主体；None 是没改
    changes: list[str] = field(default_factory=list)
    why: str = ""                    # 没修、或有一类没修的理由
    tried: set[str] = field(default_factory=set)   # 这次真改了的类（name、xaxis、xtick）


def _fmt(v: float) -> str:
    return f"{round(v, 3):g}"


def _row_near(line: str, rows: list[dict]) -> bool:
    """「字近」这一行说的两个标注是不是都在贴着横轴那一行里：字对得上，位置的纵坐标落在那一行上下 0.1 cm 内。"""
    m = _NEAR.match(line)
    return bool(m) and any(m[1] in h["texts"] and m[2] in h["texts"] and h["y_cm"][0] - 0.1 <= float(m[4]) <= h["y_cm"][1] + 0.1
                           for h in rows)


def kind(line: str, hints: list[dict] = ()) -> str | None:
    """检查结论的一行属于哪类能自动修的：name、xaxis、xtick；都不是给 None。"""
    if line.startswith("不合 轴名"):
        return "name"
    if line.startswith("不合 横轴："):
        return "xaxis"
    if line.startswith("不合 刻度数") or _row_near(line, [h for h in hints if h.get("what") == "xtick"]):
        return "xtick"
    return None


def targeted(problems: list[str], hints: list[dict] = (), kinds=FIXABLE) -> list[str]:
    """检查结论里属于 kinds 这几类的行。横轴刻度之间的「字近」要靠同一次检查的 xtick hint 认。"""
    return [p for p in problems if kind(p, hints) in kinds]


def wanted(problems: list[str], hints: list[dict]) -> list[dict]:
    """检查报了的那几类对应的 hints（xtick 的 hint 只要有一对隔不到 XTICK_CM 就给，报没报要看 problems）。"""
    kinds = {kind(p, hints) for p in problems} - {None}
    return [h for h in hints if h.get("what") in kinds]


def _xtick(body: str, hint: dict, span_old: float, span_new: float, others: bool) -> tuple[str | None, str, str]:
    """横向单位放大：(改过的主体或 None, 改了什么, 不改的理由)。"""
    live = _COMMENT.sub("", body)
    if (n := len(_PIC.findall(live))) != 1:
        return None, "", f"刻度挤没修：主体里有 {n} 个带选项的 tikzpicture，只修恰好一个的"
    pics = [p for p in _PIC.finditer(body) if not _COMMENT.search(body[body.rfind("\n", 0, p.start()) + 1:p.start()])]
    if len(pics) != 1 or "%" in pics[0][1]:
        return None, "", "刻度挤没修：tikzpicture 的选项和注释混在一起，找不准位置"
    opts = pics[0][1]
    xs = list(_XCM.finditer(opts))
    if len(xs) != 1 or len(_XKEY.findall(opts)) != 1:
        return None, "", "刻度挤没修：tikzpicture 选项里没有写死的 x=…cm"
    if len(_XKEY.findall(live)) != 1:
        return None, "", "刻度挤没修：主体里别处另有 x=，只改 tikzpicture 那一个管不全"
    pairs = [(g, d) for g, d in hint["pairs"] if d > 0]
    if not pairs:
        return None, "", "刻度挤没修：量不出相邻两个数的中心距"
    width = hint["axis_cm"] * span_new / span_old          # 先算上这次对 xmin、xmax 的改动
    if not 0.5 <= width <= 30:
        return None, "", f"刻度挤没修：横轴量出来 {width:.2f} cm，不对劲"
    x_old = float(xs[0][1])
    need = max(1 + (XTICK_CM - g) / d for g, d in pairs)
    x_need = math.ceil(x_old * need * 1000 - 1e-6) / 1000
    x_cap = math.floor(x_old * WIDTH_CM / width * 1000 + 1e-6) / 1000
    x_new = min(x_need, x_cap)
    closest = min(g for g, _ in pairs)
    if x_new <= x_old:
        return None, "", f"刻度挤没修：横轴已经 {width:.2f} cm，到 {WIDTH_CM:g} cm 放不开（相邻两个数最近隔 {closest:.2f} cm）"
    s = x_new / x_old
    est = min(g + (s - 1) * d for g, d in pairs)
    if x_new < x_need and others and est < NUM_GAP_CM:
        return None, "", (f"刻度挤没修：放到 {WIDTH_CM:g} cm 估计最近还只隔 {est:.2f} cm，不到 {NUM_GAP_CM:g} cm，"
                          f"这次只修另几类")
    at = pics[0].start(1) + xs[0].start(1)
    new_body = body[:at] + _fmt(x_new) + body[at + len(xs[0][1]):]
    capped = f"，放到 {WIDTH_CM:g} cm 为止只有 {s:.2f} 倍" if x_new < x_need else ""
    change = (f"x {_fmt(x_old)} → {_fmt(x_new)} cm（刻度挤：相邻两个数最近隔 {closest:.2f} cm，要拉宽到 {need:.2f} 倍{capped}；"
              f"横轴 {width:.2f} → {width * s:.2f} cm）")
    return new_body, change, ""


def plan(body: str, hints: list[dict]) -> Fix:
    """按 hints 改主体。hints 只给检查报了的那几类（见 wanted）；里面没有能修的就返回空的 Fix。"""
    hints = [h for h in hints if h.get("what") in FIXABLE and (h["what"] == "xtick" or h.get("cm", 0) > 0)]
    if not hints:
        return Fix()
    live = _COMMENT.sub("", body)
    if len(_ANY.findall(live)) != 1:
        return Fix(why=f"主体里有 {len(_ANY.findall(live))} 个 \\examaxis，只修恰好一个的")
    if not _AXIS.search(live):
        return Fix(why="\\examaxis 的前四个参数不全是写死的数")
    hits = [mm for mm in _AXIS.finditer(body) if not _COMMENT.search(body[body.rfind("\n", 0, mm.start()) + 1:mm.start()])]
    if len(hits) != 1:
        return Fix(why="注释里外的 \\examaxis 对不上")
    m = hits[0]
    xmin, xmax, ymin, ymax = (float(m.group(k)) for k in range(2, 6))
    new = {"xmin": xmin, "xmax": xmax, "ymax": ymax}
    fix = Fix()
    for h in (h for h in hints if h["what"] != "xtick"):
        if h["what"] == "name":
            if ymax <= 0:
                return Fix(why=f"ymax 是 {_fmt(ymax)}，换算不了单位")
            unit = h["top_cm"] / ymax
            key, sign, why = "ymax", 1, f"轴名差 {h['cm']:.2f} cm"
        else:
            if xmax <= xmin:
                return Fix(why="xmax 不大于 xmin")
            unit = h["axis_cm"] / (xmax - xmin)
            key, sign = ("xmin", -1) if h["side"] == "left" else ("xmax", 1)
            why = f"横轴{'左' if h['side'] == 'left' else '右'}端差 {h['cm']:.2f} cm"
        if not 0.05 <= unit <= 5:
            return Fix(why=f"量出来的单位 {unit:.3f} cm 不对劲，不修")
        delta = math.ceil(h["cm"] / unit * 100) / 100
        old = new[key]
        new[key] = old + sign * delta
        fix.changes.append(f"{key} {_fmt(old)} → {_fmt(new[key])}（{why}，1 单位 {unit:.2f} cm）")
        fix.tried.add(h["what"])
    out = body
    if fix.tried:
        args = [m.group(1) or "", _fmt(new["xmin"]) if new["xmin"] != xmin else m.group(2).strip(),
                _fmt(new["xmax"]) if new["xmax"] != xmax else m.group(3).strip(), m.group(4).strip(),
                _fmt(new["ymax"]) if new["ymax"] != ymax else m.group(5).strip()]
        out = body[:m.start()] + "\\examaxis" + args[0] + "".join("{" + a + "}" for a in args[1:]) + body[m.end():]
    if tick := next((h for h in hints if h["what"] == "xtick"), None):
        if xmax <= xmin:
            return Fix(why="xmax 不大于 xmin")
        body2, change, why = _xtick(out, tick, xmax - xmin, new["xmax"] - new["xmin"], bool(fix.tried))
        if body2 is None:
            fix.why = why
        else:
            out = body2
            fix.changes.append(change)
            fix.tried.add("xtick")
    fix.body = out if fix.tried else None
    return fix


def patch(body: str, hints: list[dict]) -> tuple[str | None, list[str], str]:
    """(改过的主体或 None, 改了什么, 不修的理由)。老接口，同 plan。"""
    fix = plan(body, hints)
    return fix.body, fix.changes, fix.why
