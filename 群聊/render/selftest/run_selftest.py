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
import card  # noqa: E402
import render_tikz  # noqa: E402
import reply_format  # noqa: E402
import texfilter  # noqa: E402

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
    ("公式后标点接 HTML", "\\(x\\)）\"><img src=x onerror=alert(1)>。\\[y\\]，<script>alert(1)</script>"),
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
    inner = lambda d: re.search(r'<span class="tex inline">.*?(?= 结束)', d, re.S)   # noqa: E731
    d1, d2, d3 = (_dom([f"行内 \\({t}{{1}}{{2}}\\) 结束"]) for t in ("\\dfrac", "\\tfrac", "\\frac"))
    same = bool(inner(d1) and inner(d2)) and inner(d1).group(0) == inner(d2).group(0) == inner(d3).group(0)
    dd = _dom(["单独一行\\[\\dfrac{1}{2}\\]"])
    rows.append({"name": "行内 \\dfrac 按 \\tfrac 排、单独一行不变", "ok": same and re.search(r'data-tex="', dd) is None and "mfrac" in dd and "reset-size6 size3" not in dd})
    # 会话 6：没有圆圈编号；步骤开头的 (1)、（2） 排成分问小标题，正文里不再留编号；(12) 这类不是分问编号，原样留着
    dom = _dom(["(1) 方程两边取 z 变换\\[Y(z)=X(z)\\]", "则有\\[H(z)=1\\]", "（2）极点为\\[z=0.5\\]", "(12) 不是编号"])
    body = dom[dom.find("<body"):]
    pns = re.findall(r'<span class="pn">\(([0-9])\)</span>', body)
    rows.append({"name": "分问编号排成小标题、没有圆圈编号", "ok": pns == ["1", "2"] and body.count('<li class="part">') == 2
                 and 'class="num"' not in body and "（2）" not in body and "(12) 不是编号" in body, "pns": pns})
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
    print("\n".join(["不过：", *bad]) if bad else "全过")
    if a.json:
        a.json.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
