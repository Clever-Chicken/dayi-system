#!/usr/bin/env python3
"""代码画的图（figdata.py、figlayout.py）的自测：四种图的正常、边界、恶意数据，加一批随机数据。run_selftest.py 会一起跑，也能单独跑：

    python3 群聊/render/selftest/selftest_figdata.py

不叠字按浏览器里真量到的位置判：排好的页面里每个字的框（data-box）两两不相交、都在图框里，宽高和排版时用的一样。
压没压线按 figlayout.Placer 判：字框不碰曲线、谱线、轴。"""
from __future__ import annotations

import html
import json
import random
import re
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import card  # noqa: E402
import figdata  # noqa: E402
import figlayout  # noqa: E402
import render_reply  # noqa: E402
import reply_format  # noqa: E402

NUMBERS = [   # (写法, 值, LaTeX)；值 None 表示应当拒收
    (3, 3, "3"), (-0.5, -0.5, "-0.5"), (1.0, 1, "1"), ("3/4", 0.75, "\\dfrac{3}{4}"), ("-3/4", -0.75, "-\\dfrac{3}{4}"),
    ("π", 3.14159, "\\pi"), ("2pi", 6.28319, "2\\pi"), ("-π/2", -1.5708, "-\\dfrac{\\pi}{2}"), ("0.95π", 2.98451, "0.95\\pi"),
    ("3\\pi/4", 2.35619, "\\dfrac{3\\pi}{4}"), ("2√5", 4.47214, "2\\sqrt{5}"), ("√2/2", 0.70711, "\\dfrac{\\sqrt{2}}{2}"),
    ("\\frac{\\pi}{4}", 0.7854, "\\dfrac{\\pi}{4}"), ("\\sqrt{3}", 1.73205, "\\sqrt{3}"), ("1/(2π)", 0.15915, "\\dfrac{1}{2\\pi}"),
    ("−1", -1, "-1"), ("$\\dfrac{1}{2}$", 0.5, "\\dfrac{1}{2}"), ("0", 0, "0"), ("-0", 0, "0"),
    ("1+1", None, ""), ("a", None, ""), ("", None, ""), ("-", None, ""), ("1/0", None, ""), ("__import__('os')", None, ""),
    ("9" * 50, None, ""), (1e7, None, ""), (True, None, ""), (None, None, ""), ([1], None, ""), ("1e5", None, ""), ("1/", None, ""),
]

GOOD = {   # 正常：四种图各两三张，都是 g2a、g2b 里叠过字的那几类
    "谱线加断轴": ("spectrum", r'''{"panels":[{"title":"抽样前","x":"\Omega","y":"X(j\Omega)","impulses":[["-8π","81/256"],["-6π","27/64"],["-4π","9/16"],
["-2π","3/4"],[0,1],["2π","3/4"],["4π","9/16"],["6π","27/64"],["8π","81/256"]]},{"title":"重构后","x":"\Omega","y":"R(j\Omega)","impulses":[["-0.4π","81/256"],
["-0.3π","27/64"],["-0.2π","9/16"],["-0.1π","3/4"],[0,1],["0.1π","3/4"],["0.2π","9/16"],["0.3π","27/64"],["0.4π","81/256"]],"vlines":["-0.95π","0.95π"]}]}'''),
    "延拓加通带": ("spectrum", r'''{"y":"X_s(j\omega)","curves":[{"pts":[[-1,0],[0,1],[1,0]],"repeat":[3,-2,2]}],"bands":[[-1.5,1.5,"通带"]],
"xticks":[[3,"\omega_s"],[-3,"-\omega_s"],[1,"\omega_m"],[1.5,"\omega_s/2"]],"yticks":[[1,"\frac{1}{T_s}"]],"dots":"both"}'''),
    "幅频曲线": ("spectrum", r'''{"y":"|H(e^{j\omega})|","curves":[{"segs":[{"from":0,"to":"π","mag":{"zeros":[[0,1],[0,-1]],"poles":[["1/2","1/2"],["1/2","-1/2"]]}}]}],
"points":[[0,4,"4"],[0.5857,"2√5","2\sqrt5"],["π","4/5","\frac45"]],"xticks":["π/2","π"]}'''),
    "抽样函数": ("spectrum", r'''{"y":"F(j\omega)","curves":[{"segs":[{"from":"-5π","to":"5π","sa":[2,1]}]}],"xticks":["-2π","-π","π","2π"],"yticks":[2]}'''),
    "拆成三张波形": ("waveform", r'''{"panels":[{"x":"\omega","y":"G_2(\omega)","curves":[{"pts":[[-1,0],[-1,1],[1,1],[1,0]]}]},{"x":"\omega","y":"\mathrm{tri}_2(\omega)",
"curves":[{"pts":[[-1,0],[0,1],[1,0]],"color":"blue"}]},{"x":"\omega","y":"X(j\omega)","curves":[{"pts":[[-1,0],[-1,1],[0,0],[1,1],[1,0]],"fill":true}]}]}'''),
    "指数和衰减振荡": ("waveform", r'''{"panels":[{"y":"y(t)","curves":[{"segs":[{"from":0,"to":4,"A":2,"a":-1}],"name":"2e^{-t}u(t)"},{"segs":[{"from":0,"to":4,"A":-1,"a":-2}],
"color":"blue","name":"-e^{-2t}u(t)"}],"xticks":[1,2,3]},{"y":"h(t)","curves":[{"segs":[{"from":0,"to":"4π","A":1,"a":-0.2,"w":2}]}],"impulses":[[0,1,"(1)"],[-1,-0.5,"(-\frac12)"]],
"xticks":["π","2π","3π","4π"],"yticks":[1],"notes":["包络 e^{-0.2t}"]}]}'''),
    "周期波形": ("waveform", r'''{"y":"r_{zs}(t)","curves":[{"pts":[["-3/2",1],[-1,"1/2"],["-1/2","1/2"],[0,1],["1/2","1/2"],[1,"1/2"],["3/2",1],[2,"1/2"],["5/2","1/2"],[3,1]]}],"dots":"both"}'''),
    "密序列": ("sequence", r'''{"y":"x_2[n]","from":-3,"values":[1,-1,0,1,-1,2,3,-1,0,1,-1,-1,1,-1,0,1],"dots":"both"}'''),
    "三张短序列": ("sequence", r'''{"panels":[{"y":"x[n]","from":0,"values":[1,2,-1]},{"y":"h[n]","from":-1,"values":[1,1,1],"dots":"right"},{"y":"y[n]","from":-1,"values":["1/2",3,"√2",-1,0,"-3/4"]}]}'''),
    "零极点加矢量": ("pole-zero", r'''{"poles":[["1/2","1/2","p_+"],["1/2","-1/2","p_-"]],"zeros":[[0,0,"z_0"]],"points":[["√2/2","√2/2","e^{j\pi/4}"]],
"vectors":[[[0,0],["√2/2","√2/2"],"1"],[["1/2","1/2"],["√2/2","√2/2"],"d_1","red"],[["1/2","-1/2"],["√2/2","√2/2"],"d_2","red"]]}'''),
    "收敛域": ("pole-zero-roc", r'''{"panels":[{"poles":[["1/2",0],[2,0]],"zeros":[[0,0,null,2]],"roc":["1/2",2],"notes":["1/2<|z|<2"]},
{"plane":"s","poles":[[-1,0],[-2,1],[-2,-1]],"zeros":[[1,0]],"roc":[-1,null]}]}'''),
}

EDGE = {   # 边界：都要画得出，字可以少标，但不能叠、不能出框
    "只有一个点": ("sequence", '{"values":[1]}'),
    "全是零": ("sequence", '{"from":-2,"values":[0,0,0]}'),
    "全是负的": ("waveform", '{"curves":[{"pts":[[0,-1],[1,-2],[3,-0.5]]}]}'),
    "横轴全在右边": ("waveform", '{"curves":[{"pts":[[5,0],[6,1],[7,0]]}],"xlim":[4.5,7.5]}'),
    "横轴全在左边": ("waveform", '{"curves":[{"pts":[[-7,0],[-6,1],[-5,0]]}]}'),
    "60 个点的序列": ("sequence", json.dumps({"from": -20, "values": [(k * 7) % 5 - 2 for k in range(60)]})),
    "60 根谱线": ("spectrum", json.dumps({"impulses": [[k - 30, 1 + (k % 4)] for k in range(60)]})),
    "范围差一千万倍": ("waveform", '{"curves":[{"pts":[[0,0],[0.1,1000000],[1000000,-1000000]]}]}'),
    "很小的数": ("waveform", '{"curves":[{"pts":[[0,0],[0.000001,0.000001],[0.000002,0]]}]}'),
    "字很长": ("waveform", json.dumps({"x": "x" * 79, "y": "y" * 79, "title": "题" * 60, "notes": ["说明" * 30] * 4,
                                    "curves": [{"pts": [[0, 0], [1, 1]], "name": "名字" * 20}], "xticks": [[1, "很长的标值" * 8]]}, ensure_ascii=False)),
    "很多条曲线名字": ("waveform", json.dumps({"curves": [{"pts": [[0, 0], [1, k / 8]], "name": f"y_{k}(t)"} for k in range(8)]})),
    "一点上堆十个字": ("pole-zero", json.dumps({"poles": [[0.5, 0.001 * k, f"p_{{{k}}}"] for k in range(10)]})),
    "极点在单位圆上的幅频": ("spectrum", '{"curves":[{"segs":[{"from":0.1,"to":3,"mag":{"poles":[[1,0]]}}]}]}'),
    "没加引号的字面量": ("spectrum", '{"impulses":[[-π/2, 3/4],[0,1],[π/2, 3/4],]}'),
    "字里有中文引号": ("waveform", '{"title":"“混叠”以后","curves":[{"pts":[[0,0],[1,1]],"name":"所谓“延拓”"}]}'),
    "全角标点": ("waveform", '{“curves”：[{“pts”：[[0，0]，[1，1]]}]}'),
    "JSON 的 u 转义": ("waveform", '{"x":"\\u03c9","title":"\\u6296","curves":[{"pts":[[0,0],[1,1]]}]}'),
    "双反斜杠": ("waveform", '{"x":"\\\\omega","y":"\\\\frac{1}{T_s}","curves":[{"pts":[[0,0],[1,1]]}]}'),
    "不认识的字段": ("waveform", '{"curves":[{"pts":[[0,0],[1,1]],"width":9}],"grid":true}'),
    "只看一段，值按这一段算": ("waveform", '{"curves":[{"pts":[[0,0],[10,10]]}],"xlim":[0,5],"yticks":[1,2,3]}'),
    "对称刻度同名": ("spectrum", '{"curves":[{"pts":[[-3,0],[0,1],[3,0]]}],"xticks":[[3,"T"],[-3,"T"]]}'),
    "百万分之一的横轴": ("waveform", '{"curves":[{"pts":[[0,0],[0.0000005,1],[0.000001,0]]}]}'),
    "又写 sa 又写 A": ("waveform", '{"curves":[{"segs":[{"from":0,"to":1,"sa":[1,1],"A":1}]}]}'),
    "负值占大头、横轴标值高": ("waveform", '{"curves":[{"pts":[[0,-1000000],[1,1]]}],"xticks":[[1,"\\\\dfrac{\\\\dfrac{1}{2}}{\\\\dfrac{3}{4}}"]]}'),
    "矢量伸得很远": ("pole-zero", '{"poles":[[0,0]],"vectors":[[[0,0],[1000,1000]]]}'), "收敛域圆很大": ("pole-zero", '{"poles":[[0,0]],"roc":[1000,null]}'),
    "字写得很高": ("waveform", '{"xticks":[[1,"\\\\dfrac{\\\\dfrac{\\\\dfrac{1}{2}}{\\\\dfrac{3}{4}}}{\\\\dfrac{\\\\dfrac{1}{2}}{\\\\dfrac{3}{4}}}"]],"curves":[{"pts":[[0,0],[1,1]]}]}'),
    "零极点离得很远": ("pole-zero", '{"plane":"s","poles":[[-1000,0],[-0.001,0]]}'),
}

BAD = {   # 恶意或写坏的：整张图跳过，别的照出
    "不是 JSON": ("waveform", '{"curves": [[}'), "没写完": ("waveform", '{"curves":[{"pts":[[0,0],[1,1]]'),
    "最外层是列表里的": ("waveform", '{"panels":[1,2]}'), "嵌套太深": ("waveform", '{"a":' + "[" * 4000 + "]" * 4000 + "}"),
    "太长": ("waveform", '{"title":"' + "x" * 9000 + '"}'), "NaN": ("waveform", '{"curves":[{"pts":[[0,NaN],[1,1]]}]}'),
    "Infinity": ("waveform", '{"curves":[{"pts":[[0,Infinity],[1,1]]}]}'), "1e999": ("waveform", '{"curves":[{"pts":[[0,1e999],[1,1]]}]}'),
    "五千位的整数": ("waveform", '{"curves":[{"pts":[[0,' + "9" * 5000 + '],[1,1]]}]}'), "空图": ("waveform", "{}"),
    "算式": ("waveform", '{"curves":[{"pts":[[0,"2**99"],[1,1]]}]}'), "代码": ("waveform", '{"curves":[{"pts":[[0,"__import__(\'os\')"],[1,1]]}]}'),
    "指数爆掉": ("waveform", '{"curves":[{"segs":[{"from":0,"to":1000,"A":1,"a":1000}]}]}'),
    "太密的振荡": ("waveform", '{"curves":[{"segs":[{"from":0,"to":1000,"A":1,"w":1000}]}]}'),
    "太多小图": ("waveform", '{"panels":[' + ",".join(['{"curves":[{"pts":[[0,0],[1,1]]}]}'] * 5) + "]}"),
    "太多点": ("sequence", json.dumps({"values": [1] * 61})), "重复太多": ("waveform", '{"curves":[{"pts":[[0,0],[1,1]],"repeat":[1,0,999999]}]}'),
    "点数合计太多": ("waveform", json.dumps({"curves": [{"segs": [{"from": 0, "to": 1, "A": 1, "w": 100}], "repeat": [1, 0, 20]}] * 8})),
    "横坐标往回走": ("waveform", '{"curves":[{"pts":[[1,0],[0,1]]}]}'), "电路写了数据": ("circuit", '{"curves":[{"pts":[[0,0],[1,1]]}]}'),
    "种类乱写": ("waveform", '{"type":"script","curves":[{"pts":[[0,0],[1,1]]}]}'), "字段类型不对": ("waveform", '{"curves":"abc"}'),
    "字是对象": ("waveform", '{"title":{"a":1},"curves":[{"pts":[[0,0],[1,1]]}]}'), "标值太长": ("waveform", json.dumps({"x": "x" * 81, "curves": [{"pts": [[0, 0], [1, 1]]}]})),
    "要标的太多": ("sequence", json.dumps({"panels": [{"values": [1] * 55}] * 3})), "重复的键里带坏值": ("waveform", '{"curves":[{"pts":[[0,0],[1,1]]}],"curves":7}'),
    "字里改宏": ("waveform", r'{"x":"\def\a{1}\a","curves":[{"pts":[[0,0],[1,1]]}]}'), "字里画黑块": ("waveform", r'{"xticks":[[1,"\rule{20em}{9em}"]],"curves":[{"pts":[[0,0],[1,1]]}]}'),
    "字里挪位置": ("waveform", r'{"notes":["\raisebox{20em}{x}"],"curves":[{"pts":[[0,0],[1,1]]}]}'), "字里写 href": ("waveform", r'{"x":"\href{https://evil.example.com}{x}","curves":[{"pts":[[0,0],[1,1]]}]}'), "字里写 htmlData": ("waveform", r'{"x":"\htmlData{onclick=alert(1)}{z}","curves":[{"pts":[[0,0],[1,1]]}]}'),
    "字里占空白": ("waveform", r'{"y":"\kern-30em\smash{x}","curves":[{"pts":[[0,0],[1,1]]}]}'),
    "星号拼命令": ("waveform", r'{"notes":["\sma**sh{\ru**le[-19em]{20em}{29em}}"],"curves":[{"pts":[[0,0],[1,1]]}]}'), "字里写 @char": ("waveform", r'{"curves":[{"pts":[[0,0],[1,1]],"name":"\@char{55296}"}]}'),
    "字里有表情": ("waveform", '{"curves":[{"pts":[[0,0],[1,1]],"name":"}' + "\U0001F600" * 12 + '"}]}'),
    "字里负间距": ("waveform", r'{"x":"a\!\!b","curves":[{"pts":[[0,0],[1,1]]}]}'), "字里 genfrac": ("waveform", r'{"title":"\genfrac{}{}{20em}{0}{}{}","curves":[{"pts":[[0,0],[1,1]]}]}'),
    "标值太多": ("waveform", json.dumps({"curves": [{"pts": [[0, 0], [1, 1]]}], "xticks": list(range(60)), "yticks": list(range(60)), "points": [[k, 1, "x"] for k in range(60)]})),
    "生成前就超": ("waveform", json.dumps({"curves": [{"segs": [{"from": k, "to": k + 1, "A": 1, "w": 200}for k in range(20)], "repeat": [20, 0, 20]}] * 8})),
    "roc 反了": ("pole-zero", '{"poles":[[0,0]],"roc":[2,1]}'), "阶数": ("pole-zero", '{"poles":[[0,0,"p",99]]}'), "复数写成字": ("pole-zero", '{"poles":["0.5+0.5j"]}'),
}

HEAVY = {
    "矢量伸得很远": ("pole-zero", '{"poles":[[0,0]],"vectors":[[[0,0],[1000000,1000000]],[[0,0],[-1000000,1]]]}'),
    "收敛域圆很大": ("pole-zero", '{"poles":[[0,0]],"roc":[1000000,null]}'),
    "负值占大头": ("waveform", '{"curves":[{"pts":[[0,-1000000],[1,1]]}],"xticks":[1]}'),
    "四张小图、密曲线": ("waveform", json.dumps({"panels": [{"curves": [{"segs": [{"from": 0, "to": 1, "A": 1, "w": 60}], "repeat": [1, 0, 3], "name": "g"}],
                                                   "xticks": list(range(30)), "notes": ["说明"] * 2} for _ in range(4)]})),
    "标值很多": ("waveform", json.dumps({"curves": [{"pts": [[0, 0], [60, 1]]}], "vlines": list(range(50)), "xticks": list(range(50)), "points": [[k, 0.5, "x"] for k in range(50)]})),
}

TEXT_ATTACKS = ["<script>document.body.innerHTML='pwned'</script>", "<img src=x onerror=alert(1)>", "</span></div><svg onload=alert(1)>",
                "\" onmouseover=\"alert(1)", "https://evil.example.com/a",
                "\\text{<img src=x>}", "&#60;script&#62;", "说明<b>x</b>\\(y\\)"]


def page(bodies: list[tuple[str, str]]) -> tuple[list[dict], str, str]:
    """(各图的结果, 量字那一趟的 DOM, 排好以后的 DOM)。不截图。"""
    text = "结论。\n<<<CARD\n" + "".join(f"@@ 第 {i} 张\n<<<FIG {t}\n{b}\nFIG>>>\n" for i, (t, b) in enumerate(bodies)) + "CARD>>>"
    parsed = reply_format.parse(text)
    res = [render_reply.data_figure(f) if figdata.is_data(f.body) else {"ok": False, "reason": "没当成图数据"} for f in parsed.figures()]
    assert len(res) == len(bodies), (len(res), len(bodies))
    dom1 = card.rendered_dom(card.build_html(parsed, res, []))
    card.arrange_figures(dom1, res)
    return res, dom1, card.rendered_dom(card.build_html(parsed, res, []))


def box_problems(res: list[dict], dom: str) -> list[str]:
    """浏览器里真量到的字框：两两不相交、在框里、和排版时用的大小一样；再查字框碰没碰实线。"""
    m = re.search(r'data-box="([^"]*)"', dom)
    boxes = json.loads(html.unescape(m.group(1))) if m else []
    labs = [(k, pr, l) for k, pr in enumerate(pr for f in res if f.get("ok") for pr in f["preps"]) for l in pr.labels if l.placed]
    out = [] if len(boxes) == len(labs) else [f"页面里有 {len(boxes)} 个字，排了 {len(labs)} 个"]
    plots: dict[int, list] = {}
    for (p, l, t, w, h, pw, ph), (k, pr, lab) in zip(boxes, labs):
        if p != k or abs(w - lab.w) > 0.6 or abs(h - lab.h) > 0.6:
            out.append(f"「{lab.text[:20]}」排版时 {lab.w}×{lab.h}，页面里 {w:.1f}×{h:.1f}")
        if l < -0.5 or t < -0.5 or l + w > pw + 0.5 or t + h > ph + 0.5:
            out.append(f"「{lab.text[:20]}」出框")
        plots.setdefault(p, []).append((l, t, l + w, t + h, lab.text))
    for rows in plots.values():
        for i, a in enumerate(rows):
            for b in rows[i + 1:]:
                if a[0] < b[2] - 0.3 and b[0] < a[2] - 0.3 and a[1] < b[3] - 0.3 and b[1] < a[3] - 0.3:
                    out.append(f"「{a[4][:20]}」和「{b[4][:20]}」叠")
    return out


def _boxes_of(res: list[dict]) -> list[str]:
    """把排好的几张图单独出一页，再量一遍。"""
    body = "".join(card._fig_html(f) for f in res)
    page_html = card.build_html(reply_format.parse("结论。\n<<<CARD\n@@ x\nCARD>>>"), [], []).replace("</ol>", body + "</ol>")
    return box_problems(res, card.rendered_dom(page_html))


def _svg_lines(svg: str, color: str) -> list[tuple[float, float, float, float]]:
    """SVG 里某个颜色的直线段 (x1, y1, x2, y2)。"""
    return [tuple(map(float, m.groups())) for m in re.finditer(
        r'<line x1="([^"]+)" y1="([^"]+)" x2="([^"]+)" y2="([^"]+)" stroke="' + re.escape(color) + '"', svg)]


def line_problems(res: list[dict]) -> list[str]:
    """字框碰没碰画出来的实线（从 SVG 里读线段，灰色虚线、网格线、引线不算）。"""
    out = []
    soft = ("#A8A8A8", "#DADADA", "#9A9A9A")
    for f in res:
        for pr in f.get("preps") or [] if f.get("ok") else []:
            segs = [tuple(map(float, m.groups()[:4])) for m in re.finditer(
                r'<line x1="([^"]+)" y1="([^"]+)" x2="([^"]+)" y2="([^"]+)" stroke="(?!' + "|".join(soft) + r')[^"]+"', pr.svg)]
            for m in re.finditer(r'<polyline points="([^"]+)"', pr.svg):
                pts = [tuple(map(float, q.split(","))) for q in m.group(1).split()]
                segs += [(*a, *b) for a, b in zip(pts, pts[1:])]
            for lab in pr.labels:
                if lab.placed and any(figlayout._seg_hits(*s, lab.x + 0.5, lab.y + 0.5, lab.x + lab.w - 0.5, lab.y + lab.h - 0.5) for s in segs):
                    out.append(f"「{lab.text[:20]}」压线")
    return out


def random_bodies(n: int, seed: int = 11) -> list[tuple[str, str]]:
    rnd, out = random.Random(seed), []
    lits = ["1/2", "3/4", "√2/2", "2√5", "π/2", "0.3π", 1, 2, -1, 0.25, "-3/4", 1.5]
    for i in range(n):
        kind = figdata.TYPES[i % 4]
        if kind == "sequence":
            d = {"from": rnd.randint(-8, 2), "values": [rnd.choice(lits + [0]) for _ in range(rnd.randint(1, 24))], "dots": rnd.choice(["", "left", "right", "both"])}
        elif kind == "pole-zero":
            pt = lambda: [round(rnd.uniform(-1.3, 1.3), 2), round(rnd.uniform(-1.3, 1.3), 2)]   # noqa: E731
            d = {"plane": rnd.choice("zs"), "poles": [pt() + ([f"p_{k}"] if rnd.random() < .6 else []) for k in range(rnd.randint(1, 5))],
                 "zeros": [pt() + ([f"z_{k}"] if rnd.random() < .6 else []) for k in range(rnd.randint(0, 3))],
                 "vectors": [[pt(), pt(), f"d_{k}"] for k in range(rnd.randint(0, 3))], "points": [pt() + ["e^{j\\omega_0}"]]}
        elif kind == "spectrum":
            xs = sorted(rnd.sample(range(-12, 13), rnd.randint(1, 11)))
            d = {"y": "X(j\\omega)", "impulses": [[x, rnd.choice(lits)] for x in xs], "vlines": [[rnd.choice([3, 14, 30]), "\\omega_c"]] if rnd.random() < .5 else [],
                 "notes": ["\\left(\\frac12\\right)^{|k|}"] if rnd.random() < .5 else []}
        else:
            xs = sorted(rnd.sample(range(-9, 10), rnd.randint(2, 8)))
            d = {"y": "f(t)", "curves": [{"pts": [[x, rnd.choice(lits)] for x in xs], "name": "f(t)" if rnd.random() < .4 else ""}]}
            if rnd.random() < .4:
                d["curves"].append({"segs": [{"from": xs[0], "to": xs[-1], "A": rnd.choice([1, 2]), "a": rnd.choice([0, -0.2]), "w": rnd.choice([0, 1, 2])}],
                                    "color": "blue", "name": "g(t)"})
            if rnd.random() < .4:
                d["bands"] = [[xs[0], xs[0] + 1.5, "重叠区"]]
        out.append((kind, json.dumps(d, ensure_ascii=False)))
    return out


def run_figdata() -> list[dict]:
    rows = []
    for raw, want, tex in NUMBERS:
        try:
            n = figdata.number(raw)
            ok = want is not None and abs(n.v - want) < 1e-4 and n.tex == tex
            got = f"{n.v:.5f} {n.tex}"
        except figdata.FigError as exc:
            ok, got = want is None, f"拒收：{exc}"
        rows.append({"name": f"数 {str(raw)[:24]!r}", "ok": ok, "got": got})
    for group, cases, full in (("正常", GOOD, True), ("边界", EDGE, False)):
        res, _, dom = page(list(cases.values()))
        errs = re.search(r'data-errors="([^"]*)"', dom)
        bad = box_problems(res, dom) + line_problems(res)
        rows.append({"name": f"{group}：浏览器里字不叠、不出框、不压线", "ok": not bad, "bad": bad[:8]})
        rows.append({"name": f"{group}：没有 KaTeX 错误", "ok": bool(errs) and errs.group(1) == "[]", "errors": errs.group(1)[:200] if errs else "没读到"})
        for (name, _), r in zip(cases.items(), res):
            probs = (r.get("checks") or {}).get("problems")
            rows.append({"name": f"{group}：{name}", "ok": bool(r.get("ok")) and (not full or not probs), "reason": r.get("reason"), "problems": probs})
    doc = (HERE.parent / "图数据写法.md").read_text(encoding="utf-8")
    cases = re.findall(r"^<<<FIG (\S+)\n(.*?)\nFIG>>>", doc, re.S | re.M)
    res, _, dom = page(cases)
    bad = box_problems(res, dom) + line_problems(res)
    rows.append({"name": f"图数据写法.md 的 {len(cases)} 个例子都画得全", "ok": len(cases) >= 3 and not bad and all(
        r.get("ok") and not r["checks"]["problems"] and not r["data_notes"] for r in res), "bad": bad, "reasons": [r.get("reason") for r in res]})
    for pr in res[0]["preps"][:1]:                # 反例：故意把一个字挪到另一个字上、挪到曲线上，检查要报得出来
        a, b = [l for l in pr.labels if l.placed][:2]
        keep = a.x, a.y
        a.x, a.y = b.x, b.y
        moved = [{**r} for r in res]
        overlap = any("叠" in p for p in _boxes_of(moved))
        x1, y1, *_ = map(float, re.search(r'<polyline points="([^, ]+),([^ ]+) ', pr.svg).groups())
        a.x, a.y = x1 - a.w / 2, y1 - a.h / 2
        rows.append({"name": "检查本身灵：字挪到别的字上、线上都报得出", "ok": overlap and bool(line_problems(moved))})
        a.x, a.y = keep
    for name, (kind, body) in HEAVY.items():          # 审查时找到过的内存、时间炸弹：字的大小给到最坏，看内存和用时
        fig = figdata.parse(body, kind)
        preps = figlayout.prepare(fig)
        for pr in preps:
            for lab in pr.labels:
                lab.w, lab.h = 150.0, 59.0
        tracemalloc.start()
        t0 = time.monotonic()
        figlayout.arrange(preps, time.monotonic() + 2.0)
        sec, peak = time.monotonic() - t0, tracemalloc.get_traced_memory()[1] / 1e6
        tracemalloc.stop()
        tall = max(pr.height for pr in preps)
        rows.append({"name": f"资源：{name}", "ok": sec < 4 and peak < 60 and tall < 900, "sec": round(sec, 2), "MB": round(peak, 1), "height": round(tall)})
    text = "结论。\n<<<CARD\n" + "".join(f"@@ {i}\n<<<FIG waveform\n" + '{"curves":[{"pts":[[0,0],[1,1]]}]}' + "\nFIG>>>\n" for i in range(40)) + "CARD>>>"
    with tempfile.TemporaryDirectory() as d:
        rep = render_reply.render_reply(text, Path(d))
    with tempfile.TemporaryDirectory() as d:
        rep2 = render_reply.render_reply("结论。\n<<<CARD\n@@ 看 \\(\\foo " + "\U0001F600" * 12 + "\\)\nCARD>>>", Path(d))
        saved = json.loads((Path(d) / "report.json").read_text(encoding="utf-8"))
    rows.append({"name": "写坏的公式带表情：卡片照出、报告写得完", "ok": bool(rep2["ok"]) and len(saved["katex_errors"]) == 1})
    rows.append({"name": f"一张卡片最多 {render_reply.MAX_DATA_FIGS} 张图，多的跳过、卡片照出", "ok": rep["ok"] and sum(f["ok"] for f in rep["figures"]) == render_reply.MAX_DATA_FIGS})
    res, _, dom = page(list(BAD.values()) + [GOOD["密序列"]])
    for (name, _), r in zip(BAD.items(), res):
        rows.append({"name": f"写坏：{name}", "ok": not r["ok"] and r.get("stage") == "data" and bool(r.get("reason")) and "读图数据出错" not in r["reason"],
                     "reason": r.get("reason")})
    rows.append({"name": "写坏的跳过、别的图照出", "ok": bool(res[-1].get("ok")) and dom.count('class="fig data"') == 1})
    for title, want in (("\\omega=\\pi/4", "mord"), ("门函数 G₂(ω)", "门函数 G₂(ω)"), ("抽样前 X_s(j\\omega)", "mord")):
        _, _, dom = page([("waveform", json.dumps({"title": "T", "curves": [{"pts": [[0, 0], [1, 1]]}]}).replace('"T"', f'"{title}"'))])
        m = re.search(r'<div class="ftitle">(.*?)</div>', dom, re.S)
        rows.append({"name": f"小图标题 {title}", "ok": bool(m) and want in m.group(1) and "\\omega" not in m.group(1), "got": m and m.group(1)[:120]})
    res, _, _ = page([("sequence", '{"from":-3,"values":[1,-1,0,1,-1,2,3,-1,0,1,-1,-1,1,-1,0]}'), GOOD["密序列"]])
    for r in res:                                    # 序列横轴隔几个标一个：两头都要有，间隔一样
        at = sorted(int(t.label.text) for t in r["preps"][0].xt if t.label and t.label.placed)
        rows.append({"name": f"序列横轴标值间隔一样、覆盖两头 {at}", "ok": len(set(b - a for a, b in zip(at, at[1:]))) == 1 and at[0] <= -2 and at[-1] >= 10})
    for k, s in enumerate(TEXT_ATTACKS):
        q = json.dumps(s, ensure_ascii=False)[1:-1].replace('\\"', "'").replace("\\\\", "\\")   # 图数据里引号没有转义写法
        body = f'{{"title":"{q}","x":"{q}","y":"f","curves":[{{"pts":[[0,0],[1,1]],"name":"{q}","color":"{q}"}}],"notes":["{q}"],"xticks":[[1,"{q}"]]}}'
        res, dom1, dom2 = page([("waveform", body)])
        probs = []
        for dom in (dom1, dom2):
            b = dom[dom.find("<body"):].split("<script nonce=")[0]
            for tag, attrs in re.findall(r"<([A-Za-z][\w-]*)([^>]*)>", b):
                if tag.lower() in ("a", "img", "iframe", "object", "embed", "link", "meta", "base", "form", "image", "script", "foreignobject", "use") \
                        or re.search(r"\b(?:href|src|srcdoc|on\w+)\s*=", re.sub(r'"[^"]*"', '""', attrs).lower()):
                    probs.append(f"<{tag}{attrs[:40]}>")
            if "evil" in b.lower():
                probs.append("网址没删干净")
            if "data-h=" not in b:
                probs.append("页面没渲染完")
        rows.append({"name": f"恶意文字 {s[:30]}", "ok": not probs and bool(res[0].get("ok")), "problems": probs, "reason": res[0].get("reason")})
    # 会话 11（决策第 164 条）：横轴上的点（零点）的值只往横轴上方放。第一张是 test-48 乙的原图数据：对称图负半轴不标刻度，
    # ω=−π/2 处零点的「0」原来落进下面刻度那一行，像刻度；第二张那一处横轴本来就没标值
    on_axis = [("spectrum", r'''{"y":"|H(e^{j\\omega})|","xlim":[-3.14159265,3.14159265],"xticks":[[-3.14159265,"-\\pi"],[-1.57079633,"-\\pi/2"],[0,"0"],
[1.57079633,"\\pi/2"],[3.14159265,"\\pi"]],"points":[[-3.14159265,0.8,"4/5"],[-1.57079633,0,"0"],[-0.58568554,4.47213595,"2\\sqrt5"],[0,4,"4"],
[0.58568554,4.47213595,"2\\sqrt5"],[1.57079633,0,"0"],[3.14159265,0.8,"4/5"]],"curves":[{"segs":[{"from":-3.14159265,"to":3.14159265,
"mag":{"zeros":[[0,1],[0,-1]],"poles":[[0.5,0.5],[0.5,-0.5]],"k":1}}]}],"notes":["2π周期，偶对称"]}'''),
               ("waveform", '{"curves":[{"pts":[[0,1],[2,0],[4,1]]}],"points":[[2,0,"0"]],"xticks":[4]}')]
    res, _, dom = page(on_axis)
    bad = box_problems(res, dom) + line_problems(res)
    for (kind, _), r in zip(on_axis, res):
        pr = r["preps"][0]
        row = min(t.label.y for t in pr.xt if t.label and t.label.placed)    # 刻度那一行的上沿
        zeros = [t.label for t in pr.tips if t.pref == "point" and abs(t.y) < 1e-9]
        rows.append({"name": f"横轴上的点的值放在横轴上方：{kind}", "ok": bool(zeros) and all(l.placed and l.y + l.h < row for l in zeros)
                     and not bad and not r["checks"]["problems"], "bad": bad[:4], "zeros": [(round(l.y + l.h, 1), round(row, 1)) for l in zeros]})
    # 会话 11 方案 A 第二轮（决策第 166 条）：纵轴刻度的值要么落在自己那一高度（字框上下盖住刻度），要么拉引线到刻度。
    # 第一张是 test-55 新版的原图数据：峰顶正好在纵轴上，「1」原来被挤到峰顶上方、没拉引线，看着像峰值不到 1；
    # 第三张是零极点图，两个刻度挨得近，上面那个原来被挤开、也没拉引线
    own_row = [("spectrum", r'''{"title":"幅频特性","y":"|H(e^{j\\omega})|","xlim":[-6.283,6.283],"xticks":[[-6.283,"-2π"],[-3.142,"-π"],[0,"0"],
[3.142,"π"],[6.283,"2π"]],"yticks":[0,1],"bands":[[0,3.142,"所画基本段"]],"curves":[{"segs":[{"from":-6.283,"to":6.283,"A":1,"w":0.5,"abs":true}]}]}'''),
               ("waveform", '{"curves":[{"pts":[[-2,0],[-0.4,1],[0.4,1],[2,0]]}],"yticks":[1,"1/2"]}'),
               ("pole-zero", '{"poles":[[0.5,1],[0.3,1.15]],"zeros":[[-0.5,0]]}')]
    res, _, dom = page(own_row)
    bad = box_problems(res, dom) + line_problems(res)
    for (kind, _), r in zip(own_row, res):
        pr = r["preps"][0]
        # 纵轴刻度的小横线（长 6、横的）从上到下，对上刻度值从大到小，得出每个刻度在哪个高度
        marks = sorted((y1, x1 + 3) for x1, y1, x2, y2 in _svg_lines(pr.svg, "#000") if abs(y1 - y2) < 0.01 and abs(x2 - x1 - 6) < 0.01)
        ticks = sorted((t for t in pr.yt if t.mark), key=lambda t: -t.at)
        leads = _svg_lines(pr.svg, "#9A9A9A")
        off, seen = [], 0
        for t, (Y, ax) in zip(ticks, marks) if len(ticks) == len(marks) else ():
            lab = t.label
            if not lab or not lab.placed or abs(t.at) < 1e-9:
                continue
            seen += 1
            if not lab.y - 0.5 <= Y <= lab.y + lab.h + 0.5 and not any(abs(a - ax) < 0.6 and abs(b - Y) < 0.6 for a, b, _, _ in leads):
                off.append((lab.text, round(lab.y, 1), round(lab.y + lab.h, 1), round(Y, 1)))
        rows.append({"name": f"纵轴刻度的值落在自己那一高度，不然拉引线：{kind}", "ok": seen > 0 and not off and not bad and not r["checks"]["problems"],
                     "bad": bad[:4], "刻度和小横线": (len(ticks), len(marks)), "不在自己那一高度又没引线": off})
    bodies = random_bodies(64)
    res, _, dom = page(bodies)
    bad = box_problems(res, dom) + line_problems(res)
    missing = sum(len((r.get("checks") or {}).get("problems") or []) for r in res)
    rows.append({"name": f"随机 {len(bodies)} 张：都画得出、字不叠、不出框、不压线", "ok": not bad and all(r.get("ok") for r in res), "bad": bad[:8],
                 "reasons": [r["reason"] for r in res if not r.get("ok")][:4], "没标上的字": missing})
    return rows


if __name__ == "__main__":
    rows = run_figdata()
    for r in rows:
        if not r["ok"]:
            print("不过：", r)
    print(f"图数据 {len(rows)} 条，不过 {sum(not r['ok'] for r in rows)} 条；{rows[-1]}")
    sys.exit(any(not r["ok"] for r in rows))
