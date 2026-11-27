"""把解析好的卡片排成 HTML（A 样式，样张 群聊/样张/卡片样式.html 第 2 条），用无头 Chrome 截成 375 宽、3 倍的 PNG。只用标准库。

版式（2026-11-27 会话 6，决策第 64 条）：照波哥真题解析，每步是「一行短引导语 + 居中的公式」，不要步骤圆圈编号，
栏宽 343 px（约 25 个字符的公式）。
样式（2026-11-27 会话 7，决策第 70–72、75、77 条）：配色照波哥真题解析成品，正文和公式黑色，竖条和「补充讲解」标签红 #EE0000，
分问小标题紫 #7030A0 加粗；标题行右边是黑色楷体「通信考研波哥」，没有水印；\\boxed 是 1 px 黑框。
小标题两种，认法在 reply_format.heading()：题号「(1) 」（要带空格）和学生的第几问「1. 识别词：」。

安全：
- 步骤文字全部 HTML 转义，只有 \\( \\)、\\[ \\]（和修过的 $ $、$$ $$）里的内容交给 KaTeX，放在 data-tex 属性里，不拼进 HTML。
- KaTeX 用本地文件（katex/），trust: false，maxExpand、maxSize 都设上限；\\href、\\url 和看着像网址的字先删掉。
- 页面是单个自包含文件：KaTeX 的 JS、CSS、字体，图的 PNG 都内联成 data URI；CSP default-src 'none'，不连任何网络。
- Chrome 用临时 user-data-dir，代理指到不存在的端口，超时连子进程一起杀。
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import tempfile
import time
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import reply_format  # noqa: E402
KATEX = HERE / "katex"
WIDTH, SCALE, CHROME_TIMEOUT = 375, 3, 40
FIG_PX_PER_CM = 29.5      # 图按实际尺寸缩到 0.78 倍：12pt 的字在卡片里约 12.5px；太宽的再缩到框宽
FIG_BOX_PX = 325          # 图框里能放的宽（375 − 卡片左右边距 32 − 图框内边距和边线 18）
MAX_HEIGHT = 6000         # 卡片超过这么高（CSS px）只截到这里

if os.name == "nt":
    CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
else:
    CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

_URL = re.compile(r"(?i)\b(?:https?://|ftp://|www\.)[^\s{}\\()<>\"'\u3000-\u303f\uff00-\uffef]+"
                  r"|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|cn|net|org|top|xyz|io|me|cc|vip|info|site|link|club|shop)\b(?:/[^\s]*)?")
_HREF = re.compile(r"\\href\s*\{[^{}]*\}\s*\{([^{}]*)\}")
_URLCMD = re.compile(r"\\url\s*\{[^{}]*\}")
_TAG = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>")
_MATH = re.compile(r"\\\[(.+?)\\\]|\\\((.+?)\\\)|\$\$(.+?)\$\$|(?<![\\$])\$(?!\s)([^$\n]+?)(?<!\s)\$", re.S)
_TAIL = re.compile(r"[，。、；：！？）》」』】,.;:!?)\]]+")   # 不该出现在行首的标点
MIN_SCALE = 0.65          # 超宽公式最多缩到原字号的这么多；再放不下就记进报告（formulas_clipped）


NOTE_DOLLAR = "公式用了 $ 而不是 \\( \\)、\\[ \\]"
NOTE_BOLD = "步骤里有 Markdown 粗体 **，已去掉"
NOTE_UNPAIRED = "有没配对的 \\( \\) 或 \\[ \\]，按文字显示"
FORMAT_NOTES = (NOTE_DOLLAR, NOTE_BOLD, NOTE_UNPAIRED)   # 算格式不对的几种；删网址、HTML 标签是内容问题，只记


def clean(text: str, notes: list[str]) -> str:
    """删网址、\\href、\\url、Markdown 粗体记号；有像 HTML 标签的字就记一笔（照样按文字转义显示）。"""
    out = _HREF.sub(lambda m: m.group(1), text)
    out = _URLCMD.sub("[链接已删]", out)
    out = _URL.sub("[链接已删]", out)
    if out != text:
        notes.append("步骤里有网址或 \\href，已删掉")
    if "**" in out:
        notes.append(NOTE_BOLD)
        out = out.replace("**", "")
    if _TAG.search(out):
        notes.append("步骤里有像 HTML 标签的字，按文字显示")
    return out


def segments(text: str, notes: list[str]) -> list[tuple[str, str]]:
    """[(text|inline|display, 内容)]。$ 写的公式也认，但记一笔（约定是 \\( \\) 和 \\[ \\]）。"""
    out, pos, dollar = [], 0, False
    for m in _MATH.finditer(text):
        if m.start() > pos:
            out.append(("text", text[pos:m.start()]))
        disp, inl, ddisp, dinl = m.groups()
        dollar = dollar or ddisp is not None or dinl is not None
        out.append(("display", (disp or ddisp).strip()) if (disp or ddisp) is not None else ("inline", (inl or dinl).strip()))
        pos = m.end()
    if pos < len(text):
        out.append(("text", text[pos:]))
    if dollar:
        notes.append(NOTE_DOLLAR)
    leftover = "".join(c for k, c in out if k == "text")
    if re.search(r"\\[()\[\]]", leftover):
        notes.append(NOTE_UNPAIRED)
    return out


def part_label(text: str, notes: list[str]) -> tuple[str, str]:
    """步骤开头的小标题（reply_format.heading：题号「(1) 」或学生的第几问「1. 识别词：」）排成紫色加粗的一段 HTML；
    返回 (小标题的 HTML, 去掉小标题后的文字)，不是小标题时 HTML 是空串。识别词里的公式照正文的办法转义、交给 KaTeX。"""
    h = reply_format.heading(text)
    if h is None:
        return "", text
    if h.kind == "part":
        return f'<span class="pn">({h.num})</span>', h.rest
    return f'<span class="pn ask">{h.num}. {_step_html(h.ident, notes)}：</span>', h.rest


def _step_html(text: str, notes: list[str]) -> str:
    parts = [list(p) for p in segments(clean(text, notes), notes)]
    # 紧跟在公式后面的标点（「，」「。」「、」……）挪进公式里，渲染后接在公式最后一段的末尾，免得它单独折到下一行行首。
    # 公式是 inline-block，浏览器在它前后总能断行（CSS Text 3 为了兼容这么规定），标点禁则管不到，所以只能这样粘。
    tails: dict[int, str] = {}
    for i, (kind, content) in enumerate(parts):
        if kind != "text" and i + 1 < len(parts) and parts[i + 1][0] == "text":
            nxt = parts[i + 1][1]
            if kind == "display":
                nxt = nxt.lstrip("\n ")
            m = _TAIL.match(nxt)
            if m:
                tails[i] = m.group(0)
                parts[i + 1][1] = nxt[m.end():]
    buf = []
    for i, (kind, content) in enumerate(parts):
        if kind == "text":
            if i > 0 and parts[i - 1][0] == "display":
                content = content.lstrip("\n ")
            if i + 1 < len(parts) and parts[i + 1][0] == "display":
                content = content.rstrip("\n ")
            buf.append(html.escape(content))
        else:
            tag = "div" if kind == "display" else "span"
            tail = f' data-tail="{html.escape(tails[i], quote=True)}"' if i in tails else ""
            buf.append(f'<{tag} class="tex {kind}" data-tex="{html.escape(content, quote=True)}"{tail}></{tag}>')
    return "".join(buf)


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("不是 PNG")
    return struct.unpack(">II", data[16:24])


def _fig_html(fig: dict) -> str:
    """fig：render_tikz.compile_figure 的结果。失败的图不放。"""
    if not fig.get("ok"):
        return ""
    png = Path(fig["png"])
    w_cm = fig["cm"][0]
    px = min(FIG_BOX_PX, round(w_cm * FIG_PX_PER_CM))
    data = base64.b64encode(png.read_bytes()).decode()
    return f'<div class="fig"><img alt="" style="width:{px}px" src="data:image/png;base64,{data}"></div>'


def _katex_css() -> str:
    css = (KATEX / "katex.min.css").read_text(encoding="utf-8")

    def face(m: re.Match) -> str:
        block = m.group(0)
        woff2 = re.search(r"url\((fonts/[^)]+\.woff2)\)", block)
        if not woff2:
            return ""
        data = base64.b64encode((KATEX / woff2.group(1)).read_bytes()).decode()
        return re.sub(r"src:[^;}]+", f"src:url(data:font/woff2;base64,{data}) format(\"woff2\")", block)
    return re.sub(r"@font-face\{[^}]*\}", face, css)


STYLE = """
:root{--ink:#000;--red:#EE0000;--purple:#7030A0;--line:#D9D9D9}
@font-face{font-family:"BogeKai";src:local("KaiTi"),local("楷体"),local("Kaiti SC Regular"),local("STKaitiSC-Regular"),
  local("STKaiti"),local("KaiTi_GB2312"),local("楷体_GB2312")}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:#fff}
body{width:375px;color:var(--ink);font:15px/1.7 "PingFang SC","Microsoft YaHei","Source Han Sans SC","Noto Sans CJK SC",sans-serif}
.card{position:relative;width:375px;background:#fff;overflow:hidden;padding:22px 16px 20px}
.head{display:flex;align-items:center;justify-content:space-between;border-left:4px solid var(--red);padding-left:10px;line-height:1.4}
.head .tag{display:inline-block;font-size:15px;line-height:1;color:#fff;background:var(--red);border-radius:4px;padding:5px 8px;font-weight:400}
.head .brand{font-family:"BogeKai","Kaiti SC","STKaiti","KaiTi","楷体",serif;font-size:18px;line-height:1;color:#000;font-weight:400;letter-spacing:1px}
.steps{list-style:none;margin:16px 0 0;padding:0}
.steps li{display:block;margin:0 0 10px}
.steps li > div{min-width:0;white-space:pre-line;overflow-wrap:anywhere}
.steps li.part{margin-top:14px}
.steps li.part:first-child{margin-top:0}
.pn{font-weight:700;color:var(--purple);margin-right:6px}
.pn.ask{margin-right:0}
.katex-display{margin:4px 0 8px;overflow:hidden;text-align:center}
.katex .fbox{border-width:1px!important;border-color:#000!important}
.tex.display{white-space:normal}
.tex .tail{font:normal 15px/1 "PingFang SC","Microsoft YaHei","Source Han Sans SC","Noto Sans CJK SC",sans-serif}
.lead{margin-top:14px}
.fig{margin:6px 0 4px;background:#fff;border:1px solid var(--line);border-radius:6px;padding:8px;
  white-space:normal;text-align:center}
.fig img{display:inline-block;max-width:100%;height:auto;vertical-align:top}
"""

SCRIPT = """
(function(){
  var errs=[], srcs=[];
  var els=document.querySelectorAll('.tex');
  for(var i=0;i<els.length;i++){
    var el=els[i], tex=el.getAttribute('data-tex'), disp=el.classList.contains('display');
    // 行内的 \\dfrac 会把行距撑开，按 \\tfrac 排；单独一行的照原样
    var opt={displayMode:disp,throwOnError:true,trust:false,strict:'ignore',maxSize:20,maxExpand:1000,output:'html',
             macros:disp?{}:{'\\\\dfrac':'\\\\tfrac'}};
    try{katex.render(tex,el,opt);}catch(e){
      errs.push(String(e&&e.message||e).slice(0,160));
      opt.throwOnError=false;
      try{katex.render(tex,el,opt);}catch(e2){el.textContent=tex;}
    }
    el.removeAttribute('data-tex');
    srcs.push(tex);
    var tail=el.getAttribute('data-tail');
    if(tail){   // 公式后紧跟的标点接进公式最后一段（.base 不断行），不让它单独落到行首
      el.removeAttribute('data-tail');
      var t=document.createElement('span'); t.className='tail'; t.textContent=tail;
      var bases=el.querySelectorAll('.katex-html > .base');
      (bases.length?bases[bases.length-1]:el).appendChild(t);
    }
  }
  document.body.setAttribute('data-errors',JSON.stringify(errs));
  // 公式比栏宽：.katex-display 是 overflow:hidden，不缩右边就被裁掉。按 .katex-html 的 scrollWidth 和 clientWidth、
  // 右边界和栏的右边界量（同 群聊/回放/check_clip.py），超了就缩这个公式的字号，最多缩到 MIN_SCALE（Python 那边的常量）；还放不下的记 over_px。
  function fit(){
    var out=[];
    for(var i=0;i<els.length;i++){
      var el=els[i], k=el.querySelector('.katex-html');
      if(!k) continue;
      var box=el.closest('li > div')||document.querySelector('.card');
      var over=function(){var r=k.getBoundingClientRect(),b=box.getBoundingClientRect();
                          return Math.max(k.scrollWidth-k.clientWidth,r.right-b.right);};
      var o=over();
      if(o<=1) continue;
      var s=1, disp=el.classList.contains('display');
      if(k.scrollWidth>0&&k.clientWidth>0){s=Math.max(__MIN__,Math.floor(k.clientWidth/k.scrollWidth*100)/100);el.style.fontSize=s+'em';o=over();}
      while(o>1&&s>__MIN__){s=Math.max(__MIN__,Math.round((s-0.03)*100)/100);el.style.fontSize=s+'em';o=over();}
      out.push({display:disp,scale:s,over_px:Math.max(0,Math.round(o)),tex:String(srcs[i]).slice(0,80)});
    }
    document.body.setAttribute('data-fit',JSON.stringify(out));
  }
  function done(){document.body.setAttribute('data-h',String(Math.ceil(document.querySelector('.card').getBoundingClientRect().height)));}
  // 右上角「通信考研波哥」的楷体是本机字体（local()），加载不上会退回别的字体：结果写进 data-brand，报告里能看到
  function brand(){
    if(!(document.fonts&&document.fonts.load)){document.body.setAttribute('data-brand','unknown');return Promise.resolve();}
    return document.fonts.load('18px "BogeKai"','通信考研波哥').then(function(f){document.body.setAttribute('data-brand',f.length?'loaded':'missing');},
                                                         function(){document.body.setAttribute('data-brand','missing');});
  }
  if(document.fonts&&document.fonts.ready){brand().then(function(){return document.fonts.ready;}).then(function(){fit();done();});}else{fit();done();}
})();
""".replace("__MIN__", str(MIN_SCALE))


def build_html(parsed, fig_results: list[dict], notes: list[str]) -> str:
    """parsed：reply_format.Parsed；fig_results：按 parsed.figures() 的次序，每张图的编译结果。"""
    nonce = secrets.token_hex(12)
    it = iter(fig_results)
    lead = "".join(_fig_html(next(it)) for _ in parsed.lead_figures)
    items = []
    for n, step in enumerate(parsed.steps, 1):
        figs = "".join(_fig_html(next(it)) for _ in step.figures)
        label, body = part_label(step.text, notes)
        cls = ' class="part"' if label else ""
        items.append(f'<li{cls}><div>{label}{_step_html(body, notes)}{figs}</div></li>')
    katex_js = (KATEX / "katex.min.js").read_text(encoding="utf-8")
    csp = f"default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data:; script-src 'nonce-{nonce}'"
    return ("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"{csp}\">"
            f"<style>{_katex_css()}</style><style>{STYLE}</style></head><body>"
            "<div class=\"card\"><div class=\"head\"><span class=\"tag\">补充讲解</span><span class=\"brand\">通信考研波哥</span></div>"
            + (f'<div class="lead">{lead}</div>' if lead else "")
            + f"<ol class=\"steps\">{''.join(items)}</ol></div>"
            f"<script nonce=\"{nonce}\">{katex_js}</script><script nonce=\"{nonce}\">{SCRIPT}</script></body></html>")


def _chrome(args: list[str], profile: Path, timeout: float) -> tuple[int, str]:
    cmd = [CHROME, "--headless", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
           "--disable-background-networking", "--disable-sync", "--disable-component-update", "--disable-default-apps",
           "--disable-features=Translate,MediaRouter,OptimizationHints,AutofillServerCommunication",
           "--hide-scrollbars", "--mute-audio", "--proxy-server=127.0.0.1:9", "--proxy-bypass-list=<-loopback>",
           f"--user-data-dir={profile}", *args]
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kw)
    try:
        out, _ = proc.communicate(timeout=timeout)
        return proc.returncode, out.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        from render_tikz import kill_tree
        kill_tree(proc)
        proc.communicate()
        return -9, ""


def rendered_dom(page: str) -> str:
    """自测用：Chrome 跑完 KaTeX 之后的 DOM。"""
    work = Path(tempfile.mkdtemp(prefix="bogecard-"))
    try:
        (src := work / "card.html").write_text(page, encoding="utf-8")
        return _chrome(["--dump-dom", "--virtual-time-budget=8000", src.as_uri()], work / "profile", CHROME_TIMEOUT)[1]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def screenshot(page: str, out_png: Path) -> dict:
    """两趟：第一趟 --dump-dom 读卡片高、公式错误和超宽公式缩了多少，第二趟按这个高截图（页面脚本照样再缩一遍，结果一样）。
    返回 {ok, height, katex_errors, formula_fit, seconds, reason}。formula_fit：比栏宽、缩过字号的公式，
    每个 {display, scale, over_px, tex}，over_px > 1 的是缩到 MIN_SCALE 还放不下、截图里右边仍被裁掉的。"""
    t0 = time.monotonic()
    work = Path(tempfile.mkdtemp(prefix="bogecard-"))
    res: dict = {"ok": False}
    try:
        (src := work / "card.html").write_text(page, encoding="utf-8")
        url = src.as_uri()
        code, dom = _chrome(["--dump-dom", "--virtual-time-budget=8000", url], work / "profile", CHROME_TIMEOUT)
        m = re.search(r'data-h="(\d+)"', dom)
        if not m:
            res["reason"] = f"Chrome 第一趟没读到卡片高（退出码 {code}）"
            return res
        e = re.search(r'data-errors="([^"]*)"', dom)
        res["katex_errors"] = json.loads(html.unescape(e.group(1))) if e else []
        f = re.search(r'data-fit="([^"]*)"', dom)
        res["formula_fit"] = json.loads(html.unescape(f.group(1))) if f else []
        b = re.search(r'data-brand="([a-z]+)"', dom)
        res["brand_font"] = b.group(1) if b else "unknown"   # 右上角楷体：loaded / missing（退回了别的字体）
        height = min(int(m.group(1)), MAX_HEIGHT)
        res["height"] = height
        shot = work / "shot.png"
        code, _ = _chrome([f"--screenshot={shot}", f"--window-size={WIDTH},{height}", f"--force-device-scale-factor={SCALE}",
                           "--virtual-time-budget=8000", url], work / "profile", CHROME_TIMEOUT)
        if not shot.is_file():
            res["reason"] = f"Chrome 第二趟没出截图（退出码 {code}）"
            return res
        res["px"] = list(png_size(shot))
        out_png.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(shot, out_png)
        res.update(ok=True, png=str(out_png))
        return res
    finally:
        res["seconds"] = round(time.monotonic() - t0, 2)
        shutil.rmtree(work, ignore_errors=True)
