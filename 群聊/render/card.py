"""把解析好的卡片排成 HTML（A 样式，样张 群聊/样张/卡片样式.html 第 2 条），用无头 Chrome 截成 375 宽、3 倍的 PNG。只用标准库。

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
from pathlib import Path

HERE = Path(__file__).resolve().parent
KATEX = HERE / "katex"
WIDTH, SCALE, CHROME_TIMEOUT = 375, 3, 40
FIG_PX_PER_CM = 29.5      # 图按实际尺寸缩到 0.78 倍：12pt 的字在卡片里约 12.5px；太宽的再缩到框宽
FIG_BOX_PX = 289          # 图框里能放的宽（375 − 卡片左右边距 36 − 编号列 32 − 图框内边距和边线 18）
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


def _step_html(text: str, notes: list[str]) -> str:
    parts = segments(clean(text, notes), notes)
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
            buf.append(f'<{tag} class="tex {kind}" data-tex="{html.escape(content, quote=True)}"></{tag}>')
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
:root{--ink:#3F3E5A;--sea:#8093B4;--cloud:#E4DFED;--coral:#E0525C;--wm:#F6D3BD}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:#fff}
body{width:375px;color:var(--ink);font:15px/1.75 "PingFang SC","Microsoft YaHei","Source Han Sans SC","Noto Sans CJK SC",sans-serif}
.card{position:relative;width:375px;background:#fff;overflow:hidden;padding:22px 18px 20px}
.card > *{position:relative;z-index:1}
.card .wm{position:absolute;left:50%;top:50%;z-index:2;pointer-events:none;mix-blend-mode:multiply;
  transform:translate(-50%,-50%) rotate(-45deg);white-space:nowrap;
  font-family:"Kaiti SC","STKaiti","KaiTi",serif;font-size:52px;letter-spacing:6px;color:var(--wm)}
.head{font-weight:600;color:var(--ink);border-left:4px solid var(--coral);padding-left:10px;line-height:1.4}
.head .tag{display:inline-block;font-size:12px;line-height:1;color:#fff;background:var(--coral);
  border-radius:3px;padding:4px 6px;margin-right:8px;font-weight:400;vertical-align:1px}
.steps{list-style:none;margin:16px 0 0;padding:0}
.steps li{display:grid;grid-template-columns:24px 1fr;gap:8px;margin:0 0 10px}
.steps li > div{min-width:0;white-space:pre-line;overflow-wrap:anywhere}
.num{width:22px;height:22px;border-radius:50%;background:var(--sea);color:#fff;font-size:12px;
  display:flex;align-items:center;justify-content:center;margin-top:3px}
.katex-display{margin:6px 0;overflow:hidden}
.tex.display{white-space:normal}
.lead{margin-top:14px}
.fig{margin:6px 0 4px;background:#F8F7FB;border:1px solid var(--cloud);border-radius:8px;padding:8px;
  white-space:normal;text-align:center}
.fig img{display:inline-block;max-width:100%;height:auto;vertical-align:top}
"""

SCRIPT = """
(function(){
  var errs=[];
  var els=document.querySelectorAll('.tex');
  for(var i=0;i<els.length;i++){
    var el=els[i], tex=el.getAttribute('data-tex'), disp=el.classList.contains('display');
    var opt={displayMode:disp,throwOnError:true,trust:false,strict:'ignore',maxSize:20,maxExpand:1000,output:'html'};
    try{katex.render(tex,el,opt);}catch(e){
      errs.push(String(e&&e.message||e).slice(0,160));
      opt.throwOnError=false;
      try{katex.render(tex,el,opt);}catch(e2){el.textContent=tex;}
    }
    el.removeAttribute('data-tex');
  }
  document.body.setAttribute('data-errors',JSON.stringify(errs));
  function done(){document.body.setAttribute('data-h',String(Math.ceil(document.querySelector('.card').getBoundingClientRect().height)));}
  if(document.fonts&&document.fonts.ready){document.fonts.ready.then(done);}else{done();}
})();
"""


def build_html(parsed, fig_results: list[dict], notes: list[str]) -> str:
    """parsed：reply_format.Parsed；fig_results：按 parsed.figures() 的次序，每张图的编译结果。"""
    nonce = secrets.token_hex(12)
    it = iter(fig_results)
    lead = "".join(_fig_html(next(it)) for _ in parsed.lead_figures)
    items = []
    for n, step in enumerate(parsed.steps, 1):
        figs = "".join(_fig_html(next(it)) for _ in step.figures)
        items.append(f'<li><span class="num">{n}</span><div>{_step_html(step.text, notes)}{figs}</div></li>')
    katex_js = (KATEX / "katex.min.js").read_text(encoding="utf-8")
    csp = f"default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data:; script-src 'nonce-{nonce}'"
    return ("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"{csp}\">"
            f"<style>{_katex_css()}</style><style>{STYLE}</style></head><body>"
            "<div class=\"card\"><div class=\"head\"><span class=\"tag\">补充讲解</span>结论怎么来的</div>"
            + (f'<div class="lead">{lead}</div>' if lead else "")
            + f"<ol class=\"steps\">{''.join(items)}</ol><div class=\"wm\">通信考研波哥</div></div>"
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
    """两趟：第一趟 --dump-dom 读卡片高和公式错误，第二趟按这个高截图。返回 {ok, height, katex_errors, seconds, reason}。"""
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
