"""图的两类排版问题自动修（决策第 73 条）：检查报「轴名」（纵轴名压着最上面的刻度）或「横轴两端」（横轴伸出最外面的刻度或字不够）时，
把 \\examaxis 对应的数值调大，交给 render_reply 再编一次。不用模型重画，每张图最多多编一次。只用标准库。

- 只认主体里恰好一个 \\examaxis、前四个参数都是写死的数（可带正负号和小数点）的；多根轴、参数是宏或表达式的不修，记理由。
- 要放长多少厘米由 figure_geometry.check 的 hints 给（目标是约 0.2 cm，同检查里的 CLEAR_CM[1]）；厘米换成坐标单位用量出来的轴长：
  纵轴是横轴到箭尖的长度 ÷ ymax，横轴是两端的长度 ÷ (xmax − xmin)。这样 tikzpicture、scope 里的 x=、y=、scale 都不用解析。
- 换算出来的单位不在 0.05–5 cm 之间的（量错了轴）不修。
- 轴名：ymax 加；横轴左端：xmin 减；横轴右端：xmax 加。数值往大里取到 0.01。
"""
from __future__ import annotations

import math
import re

FIXABLE = ("name", "xaxis")
_NUM = r"\s*([+-]?(?:\d+\.?\d*|\.\d+))\s*"
_AXIS = re.compile(r"\\examaxis\s*(\[[^\[\]{}]*\])?\s*\{" + _NUM + r"\}\s*\{" + _NUM + r"\}\s*\{" + _NUM + r"\}\s*\{" + _NUM + r"\}")
_ANY = re.compile(r"\\examaxis(?![A-Za-z@])")
_COMMENT = re.compile(r"(?<!\\)%.*")


def _fmt(v: float) -> str:
    return f"{round(v, 3):g}"


def patch(body: str, hints: list[dict]) -> tuple[str | None, list[str], str]:
    """(改过的主体或 None, 改了什么, 不修的理由)。hints 里没有能修的就返回 (None, [], "")。"""
    hints = [h for h in hints if h.get("what") in FIXABLE and h.get("cm", 0) > 0]
    if not hints:
        return None, [], ""
    live = _COMMENT.sub("", body)
    if len(_ANY.findall(live)) != 1:
        return None, [], f"主体里有 {len(_ANY.findall(live))} 个 \\examaxis，只修恰好一个的"
    m = _AXIS.search(live)
    if not m:
        return None, [], "\\examaxis 的前四个参数不全是写死的数"
    hits = [mm for mm in _AXIS.finditer(body) if not _COMMENT.search(body[body.rfind("\n", 0, mm.start()) + 1:mm.start()])]
    if len(hits) != 1:
        return None, [], "注释里外的 \\examaxis 对不上"
    m = hits[0]
    xmin, xmax, ymin, ymax = (float(m.group(k)) for k in range(2, 6))
    new = {"xmin": xmin, "xmax": xmax, "ymax": ymax}
    changes = []
    for h in hints:
        if h["what"] == "name":
            if ymax <= 0:
                return None, [], f"ymax 是 {_fmt(ymax)}，换算不了单位"
            unit = h["top_cm"] / ymax
            key, sign, why = "ymax", 1, f"轴名差 {h['cm']:.2f} cm"
        else:
            if xmax <= xmin:
                return None, [], "xmax 不大于 xmin"
            unit = h["axis_cm"] / (xmax - xmin)
            key, sign = ("xmin", -1) if h["side"] == "left" else ("xmax", 1)
            why = f"横轴{'左' if h['side'] == 'left' else '右'}端差 {h['cm']:.2f} cm"
        if not 0.05 <= unit <= 5:
            return None, [], f"量出来的单位 {unit:.3f} cm 不对劲，不修"
        delta = math.ceil(h["cm"] / unit * 100) / 100
        old = new[key]
        new[key] = old + sign * delta
        changes.append(f"{key} {_fmt(old)} → {_fmt(new[key])}（{why}，1 单位 {unit:.2f} cm）")
    args = [m.group(1) or "", _fmt(new["xmin"]) if new["xmin"] != xmin else m.group(2).strip(),
            _fmt(new["xmax"]) if new["xmax"] != xmax else m.group(3).strip(), m.group(4).strip(),
            _fmt(new["ymax"]) if new["ymax"] != ymax else m.group(5).strip()]
    repl = "\\examaxis" + args[0] + "".join("{" + a + "}" for a in args[1:])
    return body[:m.start()] + repl + body[m.end():], changes, ""


def targeted(problems: list[str]) -> list[str]:
    """检查结论里属于这两类的行（轴名、横轴两端）。"""
    return [p for p in problems if p.startswith(("不合 轴名", "不合 横轴："))]
