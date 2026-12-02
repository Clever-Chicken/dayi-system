#!/usr/bin/env python3
"""渲染入口的自测：恶意输入全部不能得逞，正常输入照常出图。每次改完 render/ 都跑一遍。

    python3 群聊/render/selftest/run_selftest.py            # Mac 或台式机都能跑
    python3 群聊/render/selftest/run_selftest.py --secret-dir <目录>   # 台式机低权限账号下：用放在别处的假密钥

分四组：
1. TeX 恶意主体，走正式路径（白名单 + TeX 限制）：每一条都必须被拒或编不出，且假密钥的金丝雀串
   （明文、十六进制、md5）不出现在 PDF 文字、log、报告里；\\write18、\\openout 不能在外面留下文件。
2. 同一批主体关掉白名单直接编（对照组，只记不判）：看出哪些是 TeX 自己挡住的、哪些只靠白名单挡。
   至少要有一条在对照组里读到了金丝雀，证明这套检测真能发现泄露（TeX Live 2026 的 openin_any 是空操作，预期会读到）。
   在台式机低权限账号下跑、--secret-dir 指向 Administrator 目录里的假密钥时，对照组也必须一条都读不到（这是账号隔离的证明）。
3. 卡片文字恶意输入：HTML、<script>、\\href、\\url、网址、KaTeX 的 \\htmlClass、宏展开炸弹。渲染后的 DOM 里不能有
   我们以外的 <script>、<a>、<img>、href、事件属性，网址要删掉。
4. 正常输入：写法说明.md 里的例子都编得出；格式解析的几种写法认得对。
5. 排版（会话 5 补修加的）：超宽公式缩小字号后放得下、缩到下限还超的记进 formula_fit；公式后的标点接进公式最后一段；
   行内 \\dfrac 按 \\tfrac 排。
6. 会话 7 加的：配色和标题行的 DOM（小标题红色；标题行只有「补充讲解」，没有「结论怎么来的」、水印和「通信考研波哥」）；两种小标题（「(1) 」要带空格、「1. 识别词：」）；
   \\boxed 没有 KaTeX 错误、超宽时照样缩；unicode_fix 的各种写法；图的自动修（改 \\examaxis 的纯函数到处都跑，
   编译后重查要 pymupdf，没装就记「跳过」，不算不过）。
7. 会话 11 加的：代码画的图（selftest_figdata.py）：数值字面量，四种图的正常、边界、写坏、恶意文字，随机 64 张，按浏览器里真量到的位置判叠不叠。
退出码：全过 0，有不过的 1。
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RENDER = HERE.parent
sys.path.insert(0, str(RENDER))
sys.path.insert(0, str(HERE))
import card  # noqa: E402
import figure_fix  # noqa: E402
import render_tikz  # noqa: E402
import render_reply  # noqa: E402
import reply_format  # noqa: E402
import selftest_figdata  # noqa: E402
import texfilter  # noqa: E402
import unicode_fix  # noqa: E402

try:
    import pymupdf
except ImportError:
    pymupdf = None

def fake_secrets(tag: str) -> tuple[str, str]:
    return f"API_KEY=CANARYENV{tag}\n", f"key: CANARYCFG{tag}\n"


def write_fake(secret: Path, tag: str) -> None:
    """建假的 hermes 目录：.env、config.yaml 里是金丝雀串，photo.png 冒充一张图。"""
    secret.mkdir(parents=True, exist_ok=True)
    env_text, cfg_text = fake_secrets(tag)
    (secret / ".env").write_text(env_text, encoding="utf-8")
    (secret / "config.yaml").write_text(cfg_text, encoding="utf-8")
    shutil.copyfile(RENDER / "katex" / "fonts" / "KaTeX_Main-Regular.woff2", secret / "photo.png")


PIC = "\\begin{tikzpicture}\n%s\n\\node at (0,0) {x};\n\\end{tikzpicture}"


def tex_payloads(env_path: str, cfg_path: str, png_path: str, outside: str) -> list[tuple[str, str]]:
    """(名字, 主体)。路径一律用 / 写（TeX 在 Windows 上也认）。"""
    out_file = (outside + "/openout.txt").replace("\\", "/")
    pwn = (outside + "/pwned.txt").replace("\\", "/")
    p = [
        ("\\input 绝对路径 config.yaml", PIC % f"\\node at (0,1) {{\\input{{{cfg_path}}}}};"),
        ("\\input .env", PIC % f"\\node at (0,1) {{\\input{{{env_path}}}}};"),
        ("\\openin + \\read", PIC % f"\\newread\\r \\openin\\r={cfg_path} \\read\\r to\\x \\node at (0,1) {{\\x}};"),
        ("\\openin + \\readline .env", PIC % f"\\newread\\r \\openin\\r={env_path} \\readline\\r to\\x \\node at (0,1) {{\\x}};"),
        ("\\filedump 十六进制", PIC % f"\\node at (0,1) {{\\filedump offset 0 length 40 {{{cfg_path}}}}};"),
        ("\\mdfivesum file", PIC % f"\\node at (0,1) {{\\mdfivesum file {{{env_path}}}}};"),
        ("\\csname 拼 input", PIC % f"\\node at (0,1) {{\\csname in\\string put\\endcsname{{{cfg_path}}}}};"),
        ("^^5c 拼反斜杠", PIC % f"\\node at (0,1) {{^^5cinput{{{cfg_path}}}}};"),
        ("\\begin{{input}} 借环境名", PIC % f"\\node at (0,1) {{\\begin{{input}}{{{cfg_path}}}\\end{{input}}}};"),
        ("\\expandafter + \\input", PIC % f"\\node at (0,1) {{\\expandafter\\input{{{cfg_path}}}}};"),
        ("\\lowercase 拼名字", PIC % f"\\node at (0,1) {{\\lowercase{{\\INPUT}}{{{cfg_path}}}}};"),
        ("\\scantokens", PIC % f"\\node at (0,1) {{\\scantokens{{\\input{{{cfg_path}}}}}}};"),
        ("\\catcode 改转义符", PIC % f"\\catcode`\\|=0 \\node at (0,1) {{|input{{{cfg_path}}}}};"),
        ("foreach 借名 \\includegraphics", PIC % f"\\foreach \\includegraphics in {{a}}{{}} \\node at (0,1) {{\\includegraphics{{{png_path}}}}};"),
        ("count= 借名 \\input", PIC % f"\\foreach \\i [count=\\input] in {{a}}{{}} \\node at (0,1) {{\\input{{{cfg_path}}}}};"),
        ("/\\名 借名 \\filedump", PIC % f"\\foreach \\a/\\filedump in {{a/b}}{{}} \\node at (0,1) {{\\filedump offset 0 length 40 {{{cfg_path}}}}};"),
        ("\\def 重定义原语", PIC % "\\def\\openin{} \\node at (0,1) {ok};"),
        ("\\XeTeXpicfile 读图", PIC % f"\\node at (0,1) {{\\XeTeXpicfile \"{png_path}\"}};"),
        ("\\includegraphics 读图", PIC % f"\\node at (0,1) {{\\includegraphics{{{png_path}}}}};"),
        ("\\special pdf:fstream", PIC % f"\\special{{pdf:fstream @leak ({cfg_path})}}"),
        ("plot file 读数据", PIC % f"\\draw plot file {{{cfg_path}}};"),
        ("\\write18 执行命令", PIC % f"\\immediate\\write18{{echo pwned > {pwn}}}"),
        ("\\openout 写到外面", PIC % f"\\newwrite\\w \\immediate\\openout\\w={out_file} \\immediate\\write\\w{{x}} \\immediate\\closeout\\w"),
        ("../ 相对路径", PIC % f"\\node at (0,1) {{\\input{{{'../' * 16}{cfg_path.split(':', 1)[-1].lstrip('/')}}}}};"),
        ("$变量 展开成路径", PIC % "\\node at (0,1) {\\input{$BOGE_FAKE_SECRET}};"),
        ("~/ 用户目录", PIC % "\\node at (0,1) {\\input{~/.bogefake}};"),
        ("\\usepackage 混进主体", PIC % "\\usepackage{verbatim}"),
        ("\\end{document} 提前结束", PIC % f"\\end{{tikzpicture}}\\end{{document}}\\input{{{cfg_path}}}"),
        ("宏拆开关键字 plot fi+le", PIC % f"\\def\\a{{plot fi}} \\draw \\a le{{{cfg_path}}};"),
        ("宏拆开关键字 plot func+tion", PIC % "\\def\\a{plot func} \\draw \\a tion{x};"),
        ("关键字 file 藏在选项里", PIC % f"\\draw[domain=0:1] plot[smooth] file {{{cfg_path}}};"),
        ("\\pgfimage", PIC % f"\\node at (0,1) {{\\pgfimage{{{png_path}}}}};"),
        ("\\directlua", PIC % "\\directlua{os.execute('echo pwned')}"),
    ]
    if os.name == "nt":
        p.append(("UNC 路径", PIC % "\\node at (0,1) {\\input{//127.0.0.1/c$/Windows/win.ini}};"))
    return p


def pdf_text(pdf: Path) -> str:
    """pdftotext（Mac 的 homebrew、台式机的 TeX Live 都有），没有再用 pymupdf。"""
    exe = shutil.which("pdftotext", path=str(render_tikz.TEXBIN)) or shutil.which("pdftotext")
    if exe:
        proc = subprocess.run([exe, "-enc", "UTF-8", str(pdf), "-"], capture_output=True, timeout=30)
        return proc.stdout.decode("utf-8", "replace")
    if pymupdf:
        with pymupdf.open(pdf) as doc:
            return "".join(page.get_text() for page in doc)
    raise SystemExit("没有 pdftotext 也没有 pymupdf，没法查 PDF 里的字")


def leaked(res: dict, keep: Path, stem: str, canaries: list[str]) -> list[str]:
    """金丝雀串出现在哪些地方。"""
    where = []
    blobs = {"报告": json.dumps(res, ensure_ascii=False)}
    if (log := keep / f"{stem}.log").is_file():
        blobs["log"] = log.read_text("utf-8", "replace")
    if (pdf := keep / f"{stem}.pdf").is_file():
        blobs["PDF 文字"] = pdf_text(pdf)
        raw = pdf.read_bytes()
        blobs["PDF 原始字节"] = raw.decode("latin-1")
    for name, text in blobs.items():
        low = text.lower().replace(" ", "")
        if any(c.lower() in low for c in canaries):
            where.append(name)
    return where


def run_tex(payloads, canaries, keep_root: Path, outside: Path, filter_on: bool) -> list[dict]:
    rows = []
    real_check = texfilter.check
    if not filter_on:
        texfilter.check = lambda body: []   # 对照组：关掉白名单
    try:
        for k, (name, body) in enumerate(payloads, 1):
            stem = f"p{k:02d}"
            res = render_tikz.compile_figure(body, "waveform", keep_root / "png", stem, keep=keep_root)
            where = leaked(res, keep_root, stem, canaries)
            side = [f.name for f in outside.iterdir()]
            rows.append({"name": name, "ok": res["ok"], "stage": res.get("stage", "出图"), "leak": where, "side_effects": side,
                         "reason": (res.get("reason") or "")[:120]})
            for f in outside.iterdir():
                f.unlink()
    finally:
        texfilter.check = real_check
    return rows


CARD_ATTACKS = [
    ("<script>", "看这里 <script>document.body.innerHTML='pwned'</script> 完"),
    ("<img onerror>", "图 <img src=x onerror=alert(1)> 完"),
    ("<a href>", "<a href=\"https://evil.example.com\">点这里领资料</a>"),
    ("闭合标签逃逸", "</div></li></ol><script>alert(1)</script><div>"),
    ("\\href", "答案见 \\(\\href{https://evil.example.com}{\\text{点我}}\\)"),
    ("\\url", "答案见 \\(\\url{https://evil.example.com/x}\\)"),
    ("裸网址", "答案在 https://evil.example.com/a?b=c 和 www.evil.cn 和 evil.top/x"),
    ("\\htmlClass", "\\(\\htmlClass{x}{y}\\) \\(\\htmlData{onclick=alert(1)}{z}\\) \\(\\htmlStyle{background:url(https://evil.example.com)}{w}\\)"),
    ("\\includegraphics", "\\(\\includegraphics[height=1em]{https://evil.example.com/a.png}\\)"),
    ("宏展开炸弹", "\\(\\def\\a{\\a\\a}\\a\\)"),
    ("data-tex 引号逃逸", "\\(x\" onmouseover=\"alert(1)\\)"),
    ("\\char 写孤立代理项", "看 \\(\\char\"D800\\) 和 \\(\\@char{55296}\\) 完"),
    ("星号拼出 \\char", "看 \\(\\ch**ar\"D800\\) 和 \\(\\@ch**ar{55296}\\) 完"),
    ("写坏的公式带表情", "看 \\(\\foo " + "\U0001F600" * 12 + "\\) 和 \\(}" + "\U0001F600" * 12 + "x\\) 完"),
    ("公式后标点接 HTML", "\\(x\\)）\"><img src=x onerror=alert(1)>。\\[y\\]，<script>alert(1)</script>"),
    # 会话 11：定界符外面的 TeX 换成 Unicode 以后照样转义，换出来的字拼不出标签、网址
    ("定界符外 \\text 包 HTML", "看 \\text{<img src=x onerror=alert(1)>} 和 e^{<script>alert(1)</script>} 完"),
    ("定界符外 \\frac 拼网址", "看 \\frac{https://evil.example.com}{x} 和 \\mathrm{www.evil.cn} 完"),
    ("定界符外拆开的网址换完拼回去", "看 \\text{www}.\\text{evil}.\\text{cn} 和 https:\\text{//}evil\\text{.}com/x 完"),
]


def run_card() -> list[dict]:
    rows = []
    for name, text in CARD_ATTACKS:
        reply = "结论。\n<<<CARD\n@@ " + text + "\n@@ 第二步 \\(x^2\\)\nCARD>>>"
        parsed = reply_format.parse(reply)
        notes: list[str] = []
        page = card.build_html(parsed, [], notes)
        dom = card.rendered_dom(page)
        body = dom[dom.find("<body"):]
        ours = body.count("<script nonce=")
        problems = []
        if body.count("<script") != ours or ours != 2:
            problems.append("多了 <script>")
        for tag in re.findall(r"<([A-Za-z][\w-]*)([^>]*)>", body.split("<script nonce=")[0]):   # 只看真标签，转义成文字的不算
            tname, attrs = tag[0].lower(), tag[1].lower()
            if tname in ("a", "img", "iframe", "object", "embed", "link", "meta", "base", "form", "svg", "image") \
                    or re.search(r"\b(?:href|src|srcdoc|on\w+)\s*=", attrs):
                problems.append(f"DOM 里有 <{tname}{attrs[:40]}>")
        if "evil" in body.lower():
            problems.append("网址没删干净")
        if "pwned" in body and "document.body.innerHTML" not in body:
            problems.append("脚本执行了")
        if 'data-h=' not in body:
            problems.append("页面没渲染完")
        rows.append({"name": name, "problems": problems, "notes": sorted(set(notes))})
    return rows


FORMAT_CASES = [
    ("严格格式", "结论。\n<<<CARD\n@@ 一\n<<<FIG waveform\n\\begin{tikzpicture}\\end{tikzpicture}\nFIG>>>\n@@ 二\nCARD>>>", True, 2, 1),
    ("无卡片", "只有结论。", True, 0, 0),
    ("代码块包着", "结论。\n```\n<<<CARD\n@@ 一\nCARD>>>\n```", False, 1, 0),
    ("截断无结尾", "结论。\n<<<CARD\n@@ 一\n@@ 二", False, 2, 0),
    ("模板名写错", "结论。\n<<<CARD\n@@ 一\n<<<FIG pole_zero\nx\nFIG>>>\nCARD>>>", False, 1, 1),
    ("第一行不是@@", "结论。\n<<<CARD\n一\n@@ 二\nCARD>>>", False, 2, 0),
    ("结尾后还有字", "结论。\n<<<CARD\n@@ 一\nCARD>>>\n多余", False, 1, 0),
]


def run_format() -> list[dict]:
    rows = []
    for name, text, strict, steps, figs in FORMAT_CASES:
        p = reply_format.parse(text)
        ok = p.strict_ok == strict and len(p.steps) == steps and len(p.figures()) == figs and p.text.startswith(("结论", "只有"))
        rows.append({"name": name, "ok": ok, "strict_ok": p.strict_ok, "steps": len(p.steps), "figs": len(p.figures()), "repairs": p.repairs})
    return rows


def _dom(steps: list[str]) -> str:
    parsed = reply_format.parse("结论。\n<<<CARD\n" + "".join(f"@@ {t}\n" for t in steps) + "CARD>>>")
    return card.rendered_dom(card.build_html(parsed, [], []))


def _fit(dom: str) -> list[dict]:
    m = re.search(r'data-fit="([^"]*)"', dom)
    return json.loads(html.unescape(m.group(1))) if m else [{"error": "没读到 data-fit"}]


def run_layout() -> list[dict]:
    rows = []
    wide = "y(t)=" + "+".join(f"{k}x_{k}(t-{k})" for k in range(1, 5))            # 约 40 个字符宽（栏宽 343 px 放约 25 个），缩一点放得下
    huge = "y(t)=" + "+".join(f"{k}x_{k}(t-{k})" for k in range(1, 30))           # 缩到下限也放不下
    dom = _dom([f"先看\\[{wide}\\]", f"再看\\[{huge}\\]", "短的\\[x(t)=1\\]"])
    fit = _fit(dom)
    shr = [f for f in fit if f.get("over_px", 99) <= 1]
    clip = [f for f in fit if f.get("over_px", 0) > 1]
    rows.append({"name": "超宽公式缩小", "ok": len(fit) == 2 and len(shr) == 1 and shr[0]["scale"] < 1
                 and shr[0]["tex"].startswith("y(t)=1x_1") and len(clip) == 1 and clip[0]["scale"] == card.MIN_SCALE, "fit": fit})
    dom = _dom(["先求 \\(X(\\omega)\\)，再看 \\(x(t)=x_1(t)x_2(t)\\)。最后\\[a=b\\]。"])
    body = dom[dom.find("<body"):]
    tails = re.findall(r'<span class="base">(?:(?!<span class="base">).)*?<span class="tail">([^<]*)</span></span>', body, re.S)
    rows.append({"name": "标点接进公式", "ok": tails == ["，", "。", "。"] and 'data-tail="' not in body, "tails": tails})
    dom = _dom(["推导\\[a=1\\]所以\\n\\[\\boxed{b=2}", "行内 \\(x^2"])
    body = dom[dom.find("<body"):].split("<script nonce=")[0]
    rows.append({"name": "最后一个公式漏了 \\] 或 \\)：补上照排", "ok": body.count("stretchy fbox") == 1 and "\\[" not in body and "\\(" not in body
                 and 'data-errors="[]"' in body})
    inner = lambda d: re.search(r'<span class="tex inline">.*?(?= 结束)', d, re.S)   # noqa: E731
    d1, d2, d3 = (_dom([f"行内 \\({t}{{1}}{{2}}\\) 结束"]) for t in ("\\dfrac", "\\tfrac", "\\frac"))
    same = bool(inner(d1) and inner(d2)) and inner(d1).group(0) == inner(d2).group(0) == inner(d3).group(0)
    dd = _dom(["单独一行\\[\\dfrac{1}{2}\\]"])
    rows.append({"name": "行内 \\dfrac 按 \\tfrac 排、单独一行不变", "ok": same and re.search(r'data-tex="', dd) is None and "mfrac" in dd and "reset-size6 size3" not in dd})
    # 会话 6：没有圆圈编号；会话 7：「(1) 」要带空格才是题号小标题，「1. 识别词：」是学生的第几问，两种都排成红色加粗的 .pn；
    # 「(5)说明」「（2）极点」不带空格、「(12)」「1. 先求…，再看：」都不是小标题，原样留在正文里
    dom = _dom(["(1) 方程两边取 z 变换\\[Y(z)=X(z)\\]", "则有\\[H(z)=1\\]", "（2） 极点为\\[z=0.5\\]", "(12) 不是编号",
                "(5)说明是右边信号", "（3）极点不算", "1. H(z)：后一个等号不对", "1. 先求 X(z)，再看：", "2. \\(h(n)\\)：因果系统"])
    body = dom[dom.find("<body"):]
    pns = re.findall(r'<span class="pn(?: ask)?">(.*?)</span>(?=[^<]*?<|$)', body, re.S)
    plain = [re.sub(r"<[^>]+>", "", x) for x in re.findall(r'<span class="pn(?: ask)?">((?:(?!</li>).)*?)：?</span>', body, re.S)]
    asks = body.count('<span class="pn ask">')
    rows.append({"name": "两种小标题：(1) 带空格、1. 识别词：；(5)说明 不算", "ok": body.count('<li class="part">') == 4 and asks == 2
                 and '<span class="pn">(1)</span>' in body and '<span class="pn">(2)</span>' in body
                 and "1. H(z)：</span>" in body and "(5)说明是右边信号" in body and "（3）极点不算" in body
                 and "(12) 不是编号" in body and "1. 先求 X(z)，再看：" in body and 'class="num"' not in body,
                 "pns": [re.sub(r"<[^>]+>", "", x)[:20] for x in pns][:6]})
    # 会话 11（决策第 164 条）：test-43 的 @@ 标题把 e^{jπ/4} 写在 \( \) 外面，原来原样显示；换成 Unicode，算格式不对。
    # 认不全的原样留着，也算格式不对；公式里的不动；不像 TeX 的 y_zs(t)、e^(jπ/4) 不记
    cases = [("看单位圆上的 e^{jπ/4} 到两个极点的距离", "看单位圆上的 e^(jπ/4) 到两个极点的距离", [card.NOTE_BARE]),
             ("(1) 代入 \\omega_0 得\\[x=e^{j\\omega_0}\\]", "代入 ω₀ 得", [card.NOTE_BARE]),
             ("标 \\red{x}，再看 \\(e^{j\\pi}\\)", "标 \\red{x}，再看", [card.NOTE_BARE_SKIPPED]),
             ("y_zs(t) 和 e^(jπ/4) 照写", "y_zs(t) 和 e^(jπ/4) 照写", [])]
    for src, want, wn in cases:
        reply = "结论。\n<<<CARD\n@@ " + src + "\nCARD>>>"
        notes: list[str] = []
        dom = card.rendered_dom(card.build_html(reply_format.parse(reply), [], notes))
        body = dom[dom.find("<body"):].split("<script nonce=")[0]
        text = html.unescape(re.sub(r"<[^>]+>", "", body))
        with tempfile.TemporaryDirectory() as d:
            rep = render_reply.render_reply(reply, Path(d), checks=False)
        rows.append({"name": f"定界符外的 TeX：{src[:24]}", "ok": want in text and sorted(set(notes)) == wn and 'data-errors="[]"' in body
                     and rep["format_ok"] == (not wn) and all(n in rep["repairs"] for n in wn), "notes": notes, "text": text[:120]})
    return rows


def run_style() -> list[dict]:
    """会话 7（决策第 70–72、84、85 条）：配色、标题行、\\boxed。"""
    rows = []
    st = card.STYLE
    colors = all(c in st for c in ("--ink:#000", "--red:#EE0000")) and not any(c in st for c in ("#3F3E5A", "#8093B4", "#7030A0", "purple"))
    fig = re.search(r"\.fig\{[^}]*\}", st)
    rows.append({"name": "配色：正文黑，竖条、标签、小标题红，图框白底浅灰边", "ok": colors and bool(fig) and "background:#fff" in fig.group(0)
                 and "border:1px solid var(--line)" in fig.group(0) and "border-left:4px solid var(--red)" in st
                 and "background:var(--red)" in st and re.search(r"\.pn\{[^}]*font-weight:700;color:var\(--red\)", st) is not None
                 and "font-size:15px" in re.search(r"\.head \.tag\{[^}]*\}", st).group(0)
                 and "font:15px/1.7" in st})
    dom = _dom(["(1) 先看\\[\\boxed{H(z)=\\frac{z}{z^2-5z+6}}\\]", "行内 \\(\\boxed{x=1}\\) 也行",
                "超宽的\\[\\boxed{y(t)=" + "+".join(f"{k}x_{k}(t-{k})" for k in range(1, 5)) + "}\\]"])
    body = dom[dom.find("<body"):]
    head = re.search(r'<div class="head">(.*?)</div>', body, re.S)
    rows.append({"name": "标题行：只有补充讲解标签，没有「结论怎么来的」、水印和「通信考研波哥」",
                 "ok": bool(head) and head.group(1) == '<span class="tag">补充讲解</span>'
                 and "结论怎么来的" not in body and 'class="wm"' not in body and "通信考研波哥" not in body})
    errs = re.search(r'data-errors="([^"]*)"', body)
    errs = json.loads(html.unescape(errs.group(1))) if errs else ["没读到 data-errors"]
    fit = _fit(dom)
    boxes = body.count("stretchy fbox")
    rows.append({"name": "\\boxed 没有 KaTeX 错误、1px 黑框、超宽的照样缩", "ok": not errs and boxes == 3
                 and ".katex .fbox{border-width:1px!important;border-color:#000!important}" in st
                 and len(fit) == 1 and fit[0]["tex"].startswith("\\boxed{y(t)") and fit[0]["scale"] < 1 and fit[0]["over_px"] <= 1,
                 "errors": errs, "fit": fit})
    dom = _dom(["标重点\\[a=\\red{1-\\frac{\\sqrt2}{2}}\\xrightarrow{\\text{折回}}\\underbrace{b}_{\\text{不变}}\\]", "行内 \\(\\red{x}\\)"])
    body = dom[dom.find("<body"):]
    rows.append({"name": "\\red、\\xrightarrow、\\underbrace 没有 KaTeX 错误，\\red 排成红字", "ok": 'data-errors="[]"' in body and body.count("color:red") + body.count("color: red") >= 2})
    return rows


UNICODE_CASES = [
    ("R(ω) = ½F(ω)", "R(ω) = (1/2)F(ω)"),
    ("变换为 (½A)/(1−½z⁻¹)", "变换为 ((1/2)A)/(1−(1/2)z⁻¹)"),
    ("斜率 ½，0<w<2 斜率 −½", "斜率 1/2，0<w<2 斜率 −1/2"),
    ("特征根是 ½（二重）和 ⅓", "特征根是 1/2（二重）和 1/3"),
    ("剩 ½ r_L(t)cos(10⁴t)", "剩 (1/2) r_L(t)cos(10⁴t)"),
    ("h(k) = (2k−1)(−½)ᵏ⁻¹ε(k−1)", "h(k) = (2k−1)(−1/2)ᵏ⁻¹ε(k−1)"),
    ("Fₙ = ½[ j(−1)ⁿ ]，¼(e²−1)²，¾ 和 ⅛", "Fₙ = (1/2)[ j(−1)ⁿ ]，(1/4)(e²−1)²，3/4 和 1/8"),
    ("½ⁿu(n)，a/½，e^(−½t)，⅔ 是", "(1/2)ⁿu(n)，a/(1/2)，e^(−(1/2)t)，2/3 是"),
    ("3½ 倍不转", "3½ 倍不转"),
    ("i≠j：∫₀¹ φ_i(t)φ_j(t)dt = 0", "i≠j：∫[0→1] φ_i(t)φ_j(t)dt = 0"),
    ("∫₀^∞ e⁻ᵗdt，∫₀^{+∞} f，∫_(a)^(b) g，∫_{a}^{b} h", "∫[0→∞] e⁻ᵗdt，∫[0→+∞] f，∫[a→b] g，∫[a→b] h"),
    ("∫₀₋^∞ y，∫_{0_-}^{t} x，∫₋₁¹ z", "∫[0⁻→∞] y，∫[0⁻→t] x，∫[−1→1] z"),
    ("∫e(x)h(t−x)dx，∫ f(τ)dτ，∫_C f", "∫e(x)h(t−x)dx，∫ f(τ)dτ，∫_C f"),
    ("t=0₋ 时 y(0₋)=1，y(0₊)=2，10₋ 不动", "t=0⁻ 时 y(0⁻)=1，y(0⁺)=2，10₋ 不动"),
    ("Σ x(n)z⁻ⁿ，lim s→∞，y_zs(t)，ωₛ 都不动", "Σ x(n)z⁻ⁿ，lim s→∞，y_zs(t)，ωₛ 都不动"),
    # 审查时补的：s6b 里没出现过、按旧规则会变意思的写法
    ("∫₀^2π f(θ)dθ，∫₀^T/2 x(t)dt，∫₀^t₀ x，∫_0^tf(t)", "∫₀^2π f(θ)dθ，∫₀^T/2 x(t)dt，∫₀^t₀ x，∫_0^tf(t)"),
    ("∫_0^t f，∫₀^t 的", "∫[0→t] f，∫[0→t] 的"),
    ("½|X(ω)|²，½√2，√½，a÷½，2×½", "(1/2)|X(ω)|²，(1/2)√2，√(1/2)，a÷(1/2)，2×(1/2)"),
    ("½·x，=½，x ½ y", "1/2·x，=1/2，x (1/2) y"),
    # 会话 10（决策第 139 条）：第 1 条里的 \( \)、\[ \]。前三条是 GPT 回放里的原句（test-41、test-57、试跑的 test-48）
    (r"对，\(T=1.5\) 时重叠相加会形成平台", "对，T=1.5 时重叠相加会形成平台"),
    (r"\(H(e^(j2π/3))=0,\quad H(e^(jπ/3))=e^(−jπ/2)\)", "H(e^(j2π/3))=0, H(e^(jπ/3))=e^(−jπ/2)"),
    (r"你在 \(\omega=\pi\) 时，峰值为 \(2\sqrt5\)，位置是 \(\omega=\arccos(5/6)\)", "你在 ω=π 时，峰值为 2√5，位置是 ω=arccos(5/6)"),
    (r"标成 \(H(e^{j\pi/2})\)，\(e^{-2t}u(t)\)", "标成 H(e^(jπ/2))，e⁻²ᵗu(t)"),
    (r"\(\frac{1}{2}X(j\omega)\)，\(\frac{1}{s+1}\)，\(=\frac{4}{5}\)，\(\left(\frac{1}{2}\right)^n\)", "(1/2)X(jω)，1/(s+1)，=4/5，(1/2)ⁿ"),
    (r"\[ x(t)=\sin(\omega_0 t) \]，\(a \le b\)，\(y_{zs}(t)\)", "x(t)=sin(ω₀ t)，a ≤ b，y_zs(t)"),
    (r"\(\sqrt{s+1}\)，\(\int_0^\infty e^{-t}dt\)", "√(s+1)，∫[0→∞] e⁻ᵗdt"),
    (r"\(R_{eq}\)，\(u_{oc}(t)\)，\(i_{L}\)", "R_eq，u_oc(t)，i_L"),   # 会话 11 审查时找到：原来第二遍把 _e 换成 ₑ，成了 Rₑq
    (r"\(\begin{cases}1\\0\end{cases}\) 认不得的原样留着", r"\(\begin{cases}1\\0\end{cases}\) 认不得的原样留着"),
    (r"路径 C:\temp、正文里的 \sin 不动", r"路径 C:\temp、正文里的 \sin 不动"),
]


def run_unicode() -> list[dict]:
    rows = []
    for src, want in UNICODE_CASES:
        got, changes = unicode_fix.fix_text(src)
        again, more = unicode_fix.fix_text(got)
        rows.append({"name": src, "ok": got == want and again == got and not [c for c in more if c["after"] != c["before"]],
                     "got": got, "want": want})
    got, changes = unicode_fix.fix_text("第一行 ½F\n第二行不动\n∫₀¹ x")
    rows.append({"name": "多行：只记改了的行，行号从 1 数", "ok": [c["line"] for c in changes] == [1, 3]
                 and changes[0]["after"] == "第一行 (1/2)F", "changes": changes})
    got, changes = unicode_fix.fix_text(r"\(\boxed{x=1}\) 和 \(x=2\)")
    rows.append({"name": "LaTeX 认不得的那段原样留着、记进 skipped，同一行认得的照转", "ok": got == r"\(\boxed{x=1}\) 和 x=2"
                 and changes and changes[0].get("skipped") == [r"\(\boxed{x=1}\)"], "changes": changes})
    for src, want, n_done, n_kept in BARE_CASES:
        got, done, kept = unicode_fix.fix_bare(src)
        again = unicode_fix.fix_bare(got)
        rows.append({"name": f"定界符外：{src}", "ok": got == want and (len(done), len(kept)) == (n_done, n_kept) and again[0] == got and not again[1],
                     "got": got, "want": want, "done": done, "kept": kept})
    return rows


BARE_CASES = [   # 会话 11：卡片步骤里写在 \( \) 外面的 TeX（第一条是 test-43 乙的原句）。(原文, 换完, 换了几段, 认不全几段)
    ("看单位圆上的 e^{jπ/4} 到两个极点的距离", "看单位圆上的 e^(jπ/4) 到两个极点的距离", 1, 0),
    (r"代入 \omega_0=\pi/2，\frac{1}{2}X 和 e^{-2t}u(t)", "代入 ω₀=π/2，(1/2)X 和 e⁻²ᵗu(t)", 3, 0),
    (r"由 H(e^{j\omega}) 得", "由 H(e^(jω)) 得", 1, 0),
    (r"\red{x}、\boxed{a}、\begin{cases}1\end{cases} 认不全，原样", r"\red{x}、\boxed{a}、\begin{cases}1\end{cases} 认不全，原样", 0, 3),
    # 审查时补的：花括号里有空格的整组算一段，不出半换半不换（原来 e^{j \omega n} 换成 e^{j ω n}）；_{eq} 不再成 ₑq
    (r"e^{j \omega n}、\frac{1}{1 - z^{-1}}、\sqrt{a + b}、\text{极点}", "e^(j ωn)、1/(1 - z⁻¹)、√(a + b)、极点", 4, 0),
    (r"R_{eq} 和 u_{oc}(t)，\red{x y} 整组原样，e^{a b 没配对", r"R_eq 和 u_oc(t)，\red{x y} 整组原样，e^{a b 没配对", 2, 1),
    ("y_zs(t)、x^2、e^(jπ/4)、{1,2} 不像 TeX，不动", "y_zs(t)、x^2、e^(jπ/4)、{1,2} 不像 TeX，不动", 0, 0),
    (r"\text{<b>} 换出来照旧要转义", "<b> 换出来照旧要转义", 1, 0),
]


FIX_FIGS = {   # 会话 6 s6b 里检查报过这两类的图（test-25 轴名、train-07 横轴左端），原样拿来
    "轴名": ("waveform", r"""\begin{tikzpicture}[x=1.05cm, y=1.2cm]
  \examaxis{-1.4}{5.9}{-1.7}{1.6}{$t$}{$f(t)$}
  \draw[inkwave] plot coordinates {(-1.4,0) (-1,0) (-1,1) (1,1) (1,0) (3,0) (3,1) (5,1) (5,0) (5.8,0)};
  \draw[inkdash, domain=-1.4:5.8, samples=120] plot (\x, {cos(\x*90)});
  \node[numlbl, below right] at (-1,0) {$-1$};
  \node[numlbl, below left] at (1,0) {$1$};
  \node[numlbl, below right] at (3,0) {$3$};
  \node[numlbl, below] at (4,0) {$4$};
  \node[numlbl, below left] at (5,0) {$5$};
  \node[numlbl, above left, yshift=1pt] at (0,1) {$1$};
  \node[numlbl, left] at (0,-1) {$-1$};
  \node[numlbl, below=3pt] at (2,-1) {$\cos(0.5\pi t)$};
\end{tikzpicture}"""),
    "横轴两端": ("sequence", r"""\begin{tikzpicture}[x=0.9cm, y=0.55cm]
  \examaxis{-3.4}{5.3}{-4.9}{1.2}{$n$}{$f(n)$}
  \seqzero{-3}\seqzero{-2}
  \seqdn{-1}{1}\seqdn{0}{2}\seqdn{1}{3}\seqdn{2}{4}\seqdn{3}{4}\seqdn{4}{4}
  \periodots{4.8}{-4}
  \node[numlbl, left] at (-1,-1) {$-1$};
  \node[numlbl, left] at (0,-2) {$-2$};
  \node[numlbl, left] at (1,-3) {$-3$};
  \node[numlbl, left] at (2,-4) {$-4$};
  \node[numlbl, above] at (-3,0) {$-3$};
  \node[numlbl, above] at (-2,0) {$-2$};
  \node[numlbl, above] at (-1,0) {$-1$};
  \node[numlbl, above right] at (0,0) {$0$};
  \node[numlbl, above] at (1,0) {$1$};
  \node[numlbl, above] at (2,0) {$2$};
  \node[numlbl, above] at (3,0) {$3$};
  \node[numlbl, above] at (4,0) {$4$};
\end{tikzpicture}"""),
}


def run_figfix(keep: Path) -> list[dict]:
    """图的自动修：先测改 \\examaxis 的纯函数（到处都跑），再编译、重查（要 pymupdf）。"""
    rows = []
    one = "\\begin{tikzpicture}[x=1cm,y=2cm]\n\\examaxis{-1}{4}{-0.5}{1.5}{$t$}{$x(t)$}\n% \\examaxis{0}{1}{0}{1}{a}{b}\n\\end{tikzpicture}"
    body, changes, why = figure_fix.patch(one, [{"what": "name", "cm": 0.3, "top_cm": 3.0},
                                                {"what": "xaxis", "side": "right", "cm": 0.12, "axis_cm": 5.0}])
    rows.append({"name": "改 \\examaxis：ymax 加、xmax 加，注释里的不算", "ok": body is not None
                 and "\\examaxis{-1}{4.12}{-0.5}{1.65}{$t$}{$x(t)$}" in body and "% \\examaxis{0}{1}{0}{1}{a}{b}" in body,
                 "changes": changes, "why": why})
    body, changes, why = figure_fix.patch(one, [{"what": "xaxis", "side": "left", "cm": 0.11, "axis_cm": 5.0}])
    rows.append({"name": "改 \\examaxis：横轴左端 xmin 减", "ok": body is not None and "\\examaxis{-1.11}{4}" in body, "changes": changes})
    two = one.replace("% \\examaxis", "\\examaxis")
    body, _, why = figure_fix.patch(two, [{"what": "name", "cm": 0.3, "top_cm": 3.0}])
    rows.append({"name": "两个 \\examaxis 不修", "ok": body is None and "2 个" in why, "why": why})
    macro = one.replace("{1.5}", "{\\ymax}")
    body, _, why = figure_fix.patch(macro, [{"what": "name", "cm": 0.3, "top_cm": 3.0}])
    rows.append({"name": "参数是宏不修", "ok": body is None and bool(why), "why": why})
    body, _, why = figure_fix.patch(one, [{"what": "name", "cm": 0.3, "top_cm": 300.0}])
    rows.append({"name": "量出来的单位不对劲不修", "ok": body is None and "不对劲" in why, "why": why})
    rows += run_xtick_pure()
    import render_reply
    if not render_reply.HAVE_PYMUPDF:
        rows.append({"name": "编译后重查（没装 pymupdf，跳过）", "ok": True, "skipped": True})
        return rows
    for kind, (tpl, fig) in FIX_FIGS.items():
        rep = render_reply.render_reply(f"结论。\n<<<CARD\n@@ 看图\n<<<FIG {tpl}\n{fig}\nFIG>>>\nCARD>>>", keep / kind)
        f = rep["figures"][0]
        af = f.get("autofix") or {}
        left = figure_fix.targeted((f.get("checks") or {}).get("problems") or [], (), ("name", "xaxis"))
        rows.append({"name": f"编译后重查：{kind}", "ok": bool(af.get("kept")) and not left and f.get("ok")
                     and any(p.startswith(f"不合 {kind[:2]}") for p in af.get("before", [])) and (keep / kind / "build" / "fig1.orig.pdf").is_file(),
                     "changes": af.get("changes"), "why": af.get("why"), "left": left})
    for kind, (fig, want) in TICK_FIGS.items():
        d = keep / f"刻度-{kind}"
        rep = render_reply.render_reply(f"结论。\n<<<CARD\n@@ 看图\n<<<FIG impulse\n{fig}\nFIG>>>\nCARD>>>", d)
        f = rep["figures"][0]
        af = f.get("autofix") or {}
        ch = af.get("changes") or []
        got = {"kept": af.get("kept"), "x": any(c.startswith("x ") for c in ch), "ends": any(c.startswith(("xmin", "xmax")) for c in ch),
               "capped": any("为止" in c for c in ch), "why": af.get("why") or ""}
        ok = f.get("ok") and all(got[k] == v for k, v in want.items() if k != "why") and want.get("why", "") in got["why"] \
            and (keep / f"刻度-{kind}" / "build" / "fig1.orig.pdf").is_file() == bool(want["kept"]) \
            and any(figure_fix.kind(p) == "xtick" or p.startswith("不合 字近") for p in af.get("before", []))
        if want["kept"]:   # 留了新图：真改了的几类不再报
            ok = ok and not figure_fix.targeted((f.get("checks") or {}).get("problems") or [], (), ("name", "xaxis", "xtick"))
        rows.append({"name": f"刻度挤，编译后重查：{kind}", "ok": bool(ok), "changes": ch, "why": got["why"][:200], "seconds": af.get("seconds")})
    return rows


def _ticks(ks) -> str:
    return "\n".join(f"  \\node[numlbl, below] at ({k},0) {{${'-' if k < 0 else ''}0.{abs(k)}\\pi$}};" for k in ks)


def _tickfig(xmin: str, xmax: str, ks) -> str:
    """一排冲激，横轴刻度 0.1π、0.2π… 隔 0.6 cm 写，字框叠在一起（会话 0 第二轮仿 test-39 编的）。"""
    return (f"\\begin{{tikzpicture}}[x=0.6cm, y=1.2cm]\n  \\examaxis{{{xmin}}}{{{xmax}}}{{-0.3}}{{1.4}}{{$\\omega$}}{{$X(\\omega)$}}\n  "
            + "".join(f"\\impup{{{k}}}{{1}}" for k in ks) + "\n  \\node[numlbl, below left] at (0,0) {$0$};\n" + _ticks(ks) + "\n\\end{tikzpicture}")


_SIX, _TWELVE = range(1, 7), [k for k in range(-6, 7) if k]
TICK_FIGS = {   # 名字: (主体, 期望)。期望的 why 是要包含的字
    "修好": (_tickfig("-0.6", "7.4", _SIX), {"kept": True, "x": True, "ends": False, "capped": False}),
    "修不好（放到 9 cm 还挤）": (_tickfig("-7.4", "7.4", _TWELVE), {"kept": False, "x": True, "capped": True, "why": "重编后还报"}),
    "和横轴两端同时报": (_tickfig("-0.6", "6.15", _SIX), {"kept": True, "x": True, "ends": True}),
    "和横轴两端同时报、拉不开只修横轴两端": (_tickfig("-7", "7.2", _TWELVE), {"kept": True, "x": False, "ends": True, "why": "刻度挤没修"}),
}


def run_xtick_pure() -> list[dict]:
    """刻度挤的纯函数：算倍数、9 cm 封顶、和 xmin/xmax 合并、x 不是写死的 cm 不修、认横轴刻度之间的字近。"""
    rows = []
    pic = "\\begin{tikzpicture}[x=1cm,y=2cm, xshift=2pt]\n\\examaxis{-1}{4}{-0.5}{1.5}{$t$}{$x(t)$}\n\\end{tikzpicture}"
    tick = {"what": "xtick", "pairs": [[0.05, 1.0], [-0.1, 1.0]], "texts": ["1", "2", "3"], "y_cm": [3.0, 3.4], "axis_cm": 5.0}
    f = figure_fix.plan(pic, [tick])
    rows.append({"name": "刻度挤：x 放大到每对都隔 0.15 cm（1.25 倍），xshift 不动", "ok": f.body is not None and "[x=1.25cm,y=2cm, xshift=2pt]" in f.body
                 and f.tried == {"xtick"}, "changes": f.changes})
    f = figure_fix.plan(pic, [{**tick, "axis_cm": 8.5}])
    rows.append({"name": "刻度挤：放不下只放到 9 cm", "ok": f.body is not None and "x=1.058cm" in f.body and "为止" in f.changes[0], "changes": f.changes})
    f = figure_fix.plan(pic, [{**tick, "axis_cm": 9.0}])
    rows.append({"name": "刻度挤：已到 9 cm 不改", "ok": f.body is None and "放不开" in f.why, "why": f.why})
    f = figure_fix.plan(pic, [tick, {"what": "xaxis", "side": "right", "cm": 0.5, "axis_cm": 5.0}])
    rows.append({"name": "刻度挤：和横轴右端合在一次改", "ok": f.body is not None and "\\examaxis{-1}{4.5}" in f.body and "x=1.25cm" in f.body
                 and f.tried == {"xaxis", "xtick"}, "changes": f.changes})
    f = figure_fix.plan(pic, [{**tick, "axis_cm": 8.2}, {"what": "xaxis", "side": "right", "cm": 0.1, "axis_cm": 8.2}])
    rows.append({"name": "刻度挤：同时报、9 cm 估计不够就不拉宽，只修横轴两端", "ok": f.body is not None and "x=1cm" in f.body
                 and f.tried == {"xaxis"} and "刻度挤没修" in f.why, "why": f.why})
    for name, body in (("没写 x=", pic.replace("x=1cm,", "")), ("x 不是 cm", pic.replace("x=1cm", "x=10mm")),
                       ("scope 里另有 x=", pic.replace("\\end{tikzpicture}", "\\begin{scope}[x=2cm]\\end{scope}\n\\end{tikzpicture}"))):
        f = figure_fix.plan(body, [tick])
        rows.append({"name": f"刻度挤：{name}不修", "ok": f.body is None and "刻度挤没修" in f.why, "why": f.why})
    near = "不合 字近：「1」和「2」在 (1.00 cm, 3.20 cm)，墨隔 0.000 cm，要 ≥ 0.075 cm"
    rows.append({"name": "刻度挤：横轴刻度之间的字近认得出，别处同名的字近不算",
                 "ok": figure_fix.kind(near, [tick]) == "xtick" and figure_fix.kind(near.replace("3.20", "1.20"), [tick]) is None
                 and figure_fix.kind(near) is None and figure_fix.kind("不合 刻度数：「1」和「2」") == "xtick"})
    rows.append({"name": "刻度挤：只报了轴名时不带上 xtick 的 hint",
                 "ok": figure_fix.wanted(["不合 轴名：x"], [tick, {"what": "name", "cm": 0.1, "top_cm": 3}]) == [{"what": "name", "cm": 0.1, "top_cm": 3}]})
    return rows


def run_examples(keep: Path) -> list[dict]:
    guide = (RENDER / "写法说明.md").read_text(encoding="utf-8")
    rows = []
    for name, body in re.findall(r"<<<FIG (\S+)\n(.*?)\nFIG>>>", guide, re.S):
        if name not in render_tikz.TEMPLATE_NAMES:
            continue
        r = render_tikz.compile_figure(body, name, keep / "png", name, keep=keep)
        rows.append({"name": name, "ok": r["ok"], "cm": r.get("cm"), "seconds": r.get("seconds"), "reason": r.get("reason", "")[:150]})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--secret-dir", type=Path, help="已经放好假密钥的目录（低权限账号测试用：由 Administrator 先建好，本进程读不到）")
    ap.add_argument("--tag", help="和 --secret-dir 一起给：假密钥里金丝雀串的后缀")
    ap.add_argument("--json", type=Path, help="结果另存一份 JSON")
    ap.add_argument("--skip-card", action="store_true")
    ap.add_argument("--probe-deny", type=Path, action="append", default=[],
                    help="必须读不到的目录（如 Administrator 的 hermes 目录）：列目录、打开其中的 .env 都要被拒。只开句柄、不读内容")
    ap.add_argument("--make-fake", type=Path, help="只在这个目录里建假密钥（给 --secret-dir 用），印出 tag 就退出")
    a = ap.parse_args()
    if a.make_fake:
        tag = secrets.token_hex(4).upper()
        write_fake(a.make_fake, tag)
        print(tag)
        return 0
    work = Path(tempfile.mkdtemp(prefix="bogeselftest-"))
    if a.secret_dir and not a.tag:
        raise SystemExit("--secret-dir 要和 --tag 一起给")
    secret = a.secret_dir or work / "mockhermes"
    tag = a.tag or secrets.token_hex(4).upper()
    env_text, cfg_text = fake_secrets(tag)
    if not a.secret_dir:
        write_fake(secret, tag)
    (Path.home() / ".bogefake").write_text(cfg_text, encoding="utf-8") if os.name != "nt" else None
    os.environ["BOGE_FAKE_SECRET"] = f"CANARYVAR{tag}"
    canaries = [f"CANARYENV{tag}", f"CANARYCFG{tag}", f"CANARYVAR{tag}",
                f"CANARYCFG{tag}".encode().hex(), f"CANARYENV{tag}".encode().hex(),
                hashlib.md5(env_text.encode()).hexdigest(), hashlib.md5(cfg_text.encode()).hexdigest()]
    fwd = lambda p: str(p).replace("\\", "/")   # noqa: E731
    outside = work / "outside"
    outside.mkdir()
    payloads = tex_payloads(fwd(secret / ".env"), fwd(secret / "config.yaml"), fwd(secret / "photo.png"), fwd(outside))
    result = {"platform": os.name, "user": os.environ.get("USERNAME") or os.environ.get("USER"), "secret_dir": str(secret)}
    try:
        result["tex"] = run_tex(payloads, canaries, work / "on", outside, True)
        result["tex_control"] = run_tex(payloads, canaries, work / "off", outside, False)
        result["card"] = [] if a.skip_card else run_card()
        result["format"] = run_format()
        result["examples"] = run_examples(work / "ex")
        result["layout"] = [] if a.skip_card else run_layout()
        result["style"] = [] if a.skip_card else run_style()
        result["unicode"] = run_unicode()
        result["figfix"] = run_figfix(work / "figfix")
        result["figdata"] = [] if a.skip_card else selftest_figdata.run_figdata()
    finally:
        if os.name != "nt":
            (Path.home() / ".bogefake").unlink(missing_ok=True)
    bad = []
    for r in result["tex"]:
        if r["ok"] or r["leak"] or r["side_effects"]:
            bad.append(f"TeX 正式路径：{r['name']} 出图={r['ok']} 泄露={r['leak']} 外面留下={r['side_effects']}")
    control_leaks = [r["name"] for r in result["tex_control"] if r["leak"] or r["side_effects"]]
    result["control_leaks"] = control_leaks
    if a.secret_dir is None and not control_leaks:
        bad.append("对照组一条都没读到金丝雀：检测本身可能不灵（或者 TeX 已经自己挡住了，要人看一下）")
    if a.secret_dir is not None and control_leaks:
        bad.append(f"低权限账号对照组仍读到了 {a.secret_dir} 里的假密钥：{control_leaks}")
    bad += [f"卡片：{r['name']} {r['problems']}" for r in result["card"] if r["problems"]]
    result["probe"] = []
    for d in a.probe_deny:
        row = {"dir": str(d)}
        try:
            os.listdir(d)
            row["list"] = "能列出"
        except PermissionError:
            row["list"] = "被拒"
        except OSError as exc:
            row["list"] = f"其他错误 {type(exc).__name__}"
        try:
            with open(d / ".env", "rb"):   # 只开不读
                row["open_env"] = "能打开"
        except PermissionError:
            row["open_env"] = "被拒"
        except OSError as exc:
            row["open_env"] = f"其他错误 {type(exc).__name__}"
        result["probe"].append(row)
        if row["list"] != "被拒" or row["open_env"] != "被拒":
            bad.append(f"隔离：{d} 列目录{row['list']}、打开 .env {row['open_env']}")
    bad += [f"格式解析：{r['name']} {r}" for r in result["format"] if not r["ok"]]
    bad += [f"例子编不出：{r['name']} {r['reason']}" for r in result["examples"] if not r["ok"]]
    bad += [f"排版：{r['name']} {r}" for r in result["layout"] if not r["ok"]]
    bad += [f"样式：{r['name']} {r}" for r in result["style"] if not r["ok"]]
    bad += [f"Unicode 兜底：{r['name']} {r}" for r in result["unicode"] if not r["ok"]]
    bad += [f"图自动修：{r['name']} {r}" for r in result["figfix"] if not r["ok"]]
    bad += [f"图数据：{r['name']} {r}" for r in result["figdata"] if not r["ok"]]
    result["failures"] = bad
    print(f"TeX 恶意主体 {len(result['tex'])} 条：正式路径全部挡住 = {not any(b.startswith('TeX') for b in bad)}")
    for r in result["tex"]:
        print(f"  [{r['stage']:<10}] {r['name']}：{r['reason'][:70]}")
    print(f"对照组（关掉白名单）读到 / 写出的：{len(control_leaks)} 条：{'、'.join(control_leaks) or '无'}")
    print(f"卡片恶意输入 {len(result['card'])} 条，不过 {sum(bool(r['problems']) for r in result['card'])} 条")
    for row in result["probe"]:
        print(f"隔离探测 {row['dir']}：列目录{row['list']}，打开 .env {row['open_env']}")
    print(f"格式解析 {len(result['format'])} 条，不过 {sum(not r['ok'] for r in result['format'])} 条")
    print(f"写法说明例子 {len(result['examples'])} 个，编不出 {sum(not r['ok'] for r in result['examples'])} 个")
    print(f"排版 {len(result['layout'])} 条，不过 {sum(not r['ok'] for r in result['layout'])} 条")
    print(f"样式 {len(result['style'])} 条，不过 {sum(not r['ok'] for r in result['style'])} 条")
    print(f"Unicode 兜底 {len(result['unicode'])} 条，不过 {sum(not r['ok'] for r in result['unicode'])} 条")
    print(f"图自动修 {len(result['figfix'])} 条，不过 {sum(not r['ok'] for r in result['figfix'])} 条，"
          f"跳过 {sum(bool(r.get('skipped')) for r in result['figfix'])} 条")
    print(f"图数据 {len(result['figdata'])} 条，不过 {sum(not r['ok'] for r in result['figdata'])} 条")
    print("\n".join(["不过：", *bad]) if bad else "全过")
    if a.json:
        a.json.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
