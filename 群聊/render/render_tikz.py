#!/usr/bin/env python3
r"""把一张图的 TikZ 主体编成 PNG（透明底），给卡片用。只用标准库。

主体是模型写在 <<<FIG 模板名 … FIG>>> 里的整段 \begin{tikzpicture}[…] … \end{tikzpicture}（电路是 circuitikz）。
本脚本套上 standalone 文档和 templates/tikz-preamble.tex，在一个新建的临时目录里编译：

- 先过 texfilter.check（白名单），不过就不编，结果里写理由。TeX Live 2026 起 openin_any 是空操作，读文件只能靠白名单挡。
- xelatex -no-shell-escape，环境变量 openout_any=p、openin_any=p（后者已无效，照决定照设）、shell_escape=f，
  子进程的环境变量从白名单拷，不带父进程（gateway）里的 key。
- 工作目录、输出目录都是临时目录，预导言拷进去，不用 TEXINPUTS。
- xelatex、pdftocairo 都有超时，超时连子进程一起杀。
- 图的宽高从 log 里读（包装层在主体外量盒子），太大的不出 PNG；PNG 分辨率按尺寸定，长边不超过 MAX_PX。

原来波哥画图 skill 里的锁审、图审、Word 定宽（图高补到档、同组等高、ω 印成 w、函数名改斜体）都去掉了：
卡片里的公式是 KaTeX，图里也照常写 \omega，两边一致。
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "templates"
sys.path.insert(0, str(HERE))
import texfilter  # noqa: E402

TEMPLATE_NAMES = ("waveform", "spectrum", "phase", "sequence", "impulse", "pole-zero", "pole-zero-roc",
                  "signal-flow-graph", "block-diagram", "circuit", "nocarry")
TEX_TIMEOUT, PNG_TIMEOUT = 40, 20          # 秒；冷启动的 xelatex 在台式机上要十几秒
MAX_CM, MAX_PX, MAX_DPI = 40.0, 2400, 450  # 超过 MAX_CM 的图不出 PNG
PT_PER_CM = 72.27 / 2.54

IS_WIN = os.name == "nt"
if IS_WIN:
    TEXBIN = Path(r"C:\texlive\2026\bin\windows")
    FONTDIR, KAITI = "C:/Windows/Fonts/", "simkai.ttf"
else:
    TEXBIN = Path("/Library/TeX/texbin")
    FONTDIR, KAITI = "/Applications/Microsoft Word.app/Contents/Resources/DFonts/", "Kaiti.ttf"
PDFTOCAIRO = shutil.which("pdftocairo", path=str(TEXBIN)) or shutil.which("pdftocairo") or "pdftocairo"

# 子进程只拿这些环境变量。HOME / USERPROFILE 留着，字体缓存在用户目录里，换掉的话每次都重建缓存。
_ENV_KEEP = ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR",
             "SystemRoot", "SYSTEMROOT", "windir", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
             "HOMEDRIVE", "HOMEPATH", "USERNAME", "PATHEXT", "COMSPEC", "NUMBER_OF_PROCESSORS",
             "PROCESSOR_ARCHITECTURE", "OS", "ProgramData", "ProgramFiles", "SystemDrive")


def tex_env(workdir: Path) -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    system = r"C:\Windows\System32;C:\Windows" if IS_WIN else "/usr/bin:/bin:/usr/sbin:/sbin"
    env.update(PATH=os.pathsep.join([str(TEXBIN), str(Path(PDFTOCAIRO).parent), system]),
               TEMP=str(workdir), TMP=str(workdir),
               openout_any="p", openin_any="p", shell_escape="f")
    return env


# plot file、plot function 是 TikZ 路径里的关键字，不是控制序列，用宏拆开（\\def\\a{plot fi}\\a le{…}）就能绕过白名单的正则，
# 所以在 TeX 里把读数据文件、调 gnuplot 的入口直接改成报错。
NO_FILES = ("\\def\\pgfplotxyfile#1{\\errmessage{BOGE-NO-FILE}}\\def\\pgfplotxyzfile#1{\\errmessage{BOGE-NO-FILE}}"
            "\\def\\pgfplotgnuplot{\\errmessage{BOGE-NO-FILE}}\n")


def wrap(body: str) -> str:
    """standalone 文档：先查自定义名字原来没有定义，再把主体放进盒子量尺寸。"""
    clash = "".join(f"\\ifdefined\\{n}\\errmessage{{BOGE-NAME-CLASH {n}}}\\fi\n" for n in texfilter.must_be_undefined(body))
    return ("\\documentclass[border=2pt]{standalone}\n"
            f"\\newcommand{{\\bogefontdir}}{{{FONTDIR}}}\n\\newcommand{{\\bogekaiti}}{{{KAITI}}}\n"
            "\\input{tikz-preamble}\n" + NO_FILES + "\\newsavebox\\bogefigbox\n\\begin{document}\n" + clash +
            "\\sbox\\bogefigbox{%\n" + body.strip() + "\n}%\n"
            "\\typeout{BOGEFIG-SIZE:\\the\\wd\\bogefigbox:\\the\\ht\\bogefigbox:\\the\\dp\\bogefigbox}%\n"
            "\\usebox\\bogefigbox\n\\end{document}\n")


def run(cmd: list[str], cwd: Path, env: dict, timeout: float) -> tuple[int, str]:
    """跑子进程，超时连同它的子进程一起杀。返回 (退出码, 输出末尾)；超时退出码记 -9。"""
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if IS_WIN else {"start_new_session": True}
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, **kw)
    try:
        out, _ = proc.communicate(timeout=timeout)
        return proc.returncode, out.decode("utf-8", "replace")[-3000:]
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        proc.communicate()
        return -9, f"超时（{timeout} 秒）"


def kill_tree(proc: subprocess.Popen) -> None:
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass


def first_error(log: str) -> str:
    """log 里第一处 ! 开头的错误和后面两行。"""
    lines = log.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("!"):
            return " / ".join(x.strip() for x in lines[i:i + 3] if x.strip())[:400]
    return ""


def compile_figure(body: str, template: str, outdir: Path, stem: str = "fig", keep: Path | None = None) -> dict:
    """编一张图。返回结果字典：ok、png（成功时）、cm（宽、高）、seconds、reason（失败时）、filtered（白名单理由）。
    keep 给了的话，把 PDF 和 log 拷过去（检查和排错用）。"""
    t0 = time.monotonic()
    res: dict = {"template": template, "ok": False}
    problems = texfilter.check(body)
    if problems:
        res.update(stage="filter", reason="白名单不过：" + "；".join(problems[:6]), seconds=round(time.monotonic() - t0, 2))
        return res
    work = Path(tempfile.mkdtemp(prefix="bogefig-"))
    try:
        shutil.copyfile(TEMPLATES / "tikz-preamble.tex", work / "tikz-preamble.tex")
        (work / "fig.tex").write_text(wrap(body), encoding="utf-8")
        env = tex_env(work)
        code, out = run([str(TEXBIN / ("xelatex.exe" if IS_WIN else "xelatex")), "-no-shell-escape",
                         "-interaction=nonstopmode", "-halt-on-error", "-jobname=fig", "fig.tex"], work, env, TEX_TIMEOUT)
        log = (work / "fig.log").read_text("utf-8", "replace") if (work / "fig.log").is_file() else out
        res["tex_seconds"] = round(time.monotonic() - t0, 2)
        if keep:
            keep.mkdir(parents=True, exist_ok=True)
            for name in ("fig.pdf", "fig.log", "fig.tex"):
                if (work / name).is_file():
                    shutil.copyfile(work / name, keep / f"{stem}{Path(name).suffix}")
        pdf = work / "fig.pdf"
        if code or not pdf.is_file():
            tail = out.strip().splitlines()
            res.update(stage="xelatex", reason=first_error(log) or (tail[-1] if tail else "") or f"xelatex 退出码 {code}")
            return res
        size = re.findall(r"BOGEFIG-SIZE:([\d.]+)pt:([\d.]+)pt:([\d.]+)pt", log)
        if not size:
            res.update(stage="size", reason="log 里没读到图的尺寸")
            return res
        wd, ht, dp = map(float, size[-1])
        w_cm, h_cm = (wd + 4) / PT_PER_CM, (ht + dp + 4) / PT_PER_CM   # standalone 四周各 2pt
        res["cm"] = [round(w_cm, 2), round(h_cm, 2)]
        if max(w_cm, h_cm) > MAX_CM:
            res.update(stage="size", reason=f"图 {w_cm:.1f}×{h_cm:.1f} cm，超过 {MAX_CM} cm，不出图")
            return res
        dpi = int(min(MAX_DPI, MAX_PX / (max(w_cm, h_cm) / 2.54)))
        code, out = run([PDFTOCAIRO, "-png", "-transp", "-singlefile", "-r", str(dpi), "fig.pdf", "fig"], work, env, PNG_TIMEOUT)
        png = work / "fig.png"
        if code or not png.is_file():
            res.update(stage="pdftocairo", reason=out.strip()[-300:] or f"pdftocairo 退出码 {code}")
            return res
        outdir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(png, outdir / f"{stem}.png")
        res.update(ok=True, png=str(outdir / f"{stem}.png"), dpi=dpi)
        return res
    finally:
        res["seconds"] = round(time.monotonic() - t0, 2)
        shutil.rmtree(work, ignore_errors=True)


def template_body(name: str) -> str:
    """模板文件里的 tikzpicture / circuitikz 那一段（当例子、自测用）。"""
    text = (TEMPLATES / f"{name}.tex").read_text(encoding="utf-8")
    m = re.search(r"\\begin\{(tikzpicture|circuitikz)\}.*?\\end\{\1\}", text, re.S)
    return m.group(0) if m else ""


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json
    ap = argparse.ArgumentParser(description="编一张 TikZ 主体（文件里是整段 tikzpicture）成 PNG")
    ap.add_argument("body", type=Path, nargs="?")
    ap.add_argument("--template", default="waveform", choices=TEMPLATE_NAMES)
    ap.add_argument("--templates-selftest", action="store_true", help="把 11 个模板各编一遍")
    ap.add_argument("--out", type=Path, default=Path("render-out"))
    a = ap.parse_args(argv)
    if a.templates_selftest:
        bad = 0
        for name in TEMPLATE_NAMES:
            r = compile_figure(template_body(name), name, a.out, name, keep=a.out / "build")
            bad += not r["ok"]
            print(json.dumps(r, ensure_ascii=False))
        return 1 if bad else 0
    r = compile_figure(a.body.read_text(encoding="utf-8"), a.template, a.out, a.body.stem, keep=a.out / "build")
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
