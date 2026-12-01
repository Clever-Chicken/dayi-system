#!/usr/bin/env python3
"""渲染入口：读一段完整的模型群聊回复，按「接口约定」拆出第 1 条文字和卡片，出卡片 PNG 和一份 JSON 报告。

    python3 render_reply.py 回复.txt --out 输出目录 [--no-checks]
    python3 render_reply.py - --out 输出目录 < 回复.txt

输出目录里：
- text.txt：第 1 条文字（复制段），过了一遍 unicode_fix.fix_text 的兜底转写（会话 7 起，决策第 74 条；改了哪些行记在 report.json 的
  unicode_fixes）。别的不删改（删 MEDIA: 和本机路径是插件的事）。
- card.png：卡片，375 宽 3 倍（1125 px 宽）。没有卡片块、或者卡片里没有步骤，就没有这个文件。
- figs/figN.png：每张图单独的 PNG；build/figN.{tex,pdf,log}：编译留下的东西，排错用。
- report.json：见 README.md「报告」。

在 Python 里调：from render_reply import render_reply; report = render_reply(回复文本, Path(输出目录))
核心路径只用标准库（台式机 Hermes 的 Python 没有 pymupdf、PIL）；有 pymupdf 才跑两个检查，没有就在报告里写没跑。
退出码：卡片该出的都出了（或者本来就没有卡片）是 0；格式错到拆不出文字、或卡片没出成是 1。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import card  # noqa: E402
import figdata  # noqa: E402
import figlayout  # noqa: E402
import figure_fix  # noqa: E402
import reply_format  # noqa: E402
import unicode_fix  # noqa: E402
from render_tikz import compile_figure  # noqa: E402

try:
    import pymupdf  # noqa: F401
    HAVE_PYMUPDF = True
except ImportError:
    HAVE_PYMUPDF = False


def run_checks(pdf: Path, template: str, body: str) -> dict:
    """两个检查，只记不拦；任何异常都记下来，不往外抛。fixable：能自动修的三类（轴名、横轴两端、刻度挤）要放多少，见 figure_fix.py。"""
    if not HAVE_PYMUPDF:
        return {"ran": False, "reason": "没装 pymupdf"}
    try:
        import check_overlap
        import figure_geometry
        hints: list[dict] = []
        geo = figure_geometry.check(pdf, template, body, hints=hints)
        ovl = check_overlap.check(pdf, figure_geometry.KIND.get(template, ""))
        found = [l for l in geo if l.startswith(("不合", "警告"))] + ovl
        return {"ran": True, "problems": found, "geometry": geo, "fixable": hints}
    except Exception as exc:   # noqa: BLE001
        return {"ran": False, "reason": f"检查出错：{type(exc).__name__}: {exc}"[:300]}


def autofix(fig, k: int, res: dict, outdir: Path) -> dict:
    """检查报了轴名、横轴两端时调大 \\examaxis 的数值（决策第 73 条），报了刻度数、横轴刻度之间的字近时调大横向单位 x=…cm
    （第 124 条），合在一起再编一次。改好了（编成、这次真改了的几类不再报、问题总数没变多）就换成新图，原图的 build 文件改名成
    figN.orig.*；否则留着原图。结果记进 res["autofix"]；有一类没修时理由也记进 why（留了新图也记）。"""
    checks = res.get("checks") or {}
    hints = checks.pop("fixable", []) if checks.get("ran") else []
    before = list(checks.get("problems") or [])
    if not figure_fix.targeted(before, hints):
        return res
    fix = figure_fix.plan(fig.body, figure_fix.wanted(before, hints))
    info = {"changes": fix.changes, "before": before}
    if fix.body is None:
        res["autofix"] = {**info, "kept": False, "why": fix.why or "没有能修的"}
        return res
    figs, build, stem = outdir / "figs", outdir / "build", f"fig{k}fix"
    res2 = compile_figure(fix.body, fig.template, figs, stem, keep=build)
    info["seconds"] = res2.get("seconds")
    if not res2.get("ok"):
        res["autofix"] = {**info, "kept": False, "why": f"重编没成：{res2.get('stage')} {str(res2.get('reason'))[:150]}"}
        return res
    res2["checks"] = run_checks(build / f"{stem}.pdf", fig.template, fix.body)
    hints2 = res2["checks"].pop("fixable", None) or []
    after = res2["checks"].get("problems") or []
    still = figure_fix.targeted(after, hints2, fix.tried)
    why = ("重编后检查没跑成" if not res2["checks"].get("ran") else
           f"重编后还报：{'；'.join(still)}" if still else
           f"重编后问题从 {len(before)} 处变成 {len(after)} 处" if len(after) > len(before) else "")
    info["after"] = after
    if why:
        (figs / f"{stem}.png").unlink(missing_ok=True)
        res["autofix"] = {**info, "kept": False, "why": "；".join(w for w in (why, fix.why) if w)}
        return res
    if fix.why:
        info["why"] = fix.why
    for ext in (".pdf", ".log", ".tex"):
        if (build / f"fig{k}{ext}").is_file():
            (build / f"fig{k}{ext}").replace(build / f"fig{k}.orig{ext}")
        if (build / f"{stem}{ext}").is_file():
            (build / f"{stem}{ext}").replace(build / f"fig{k}{ext}")
    (figs / f"{stem}.png").replace(figs / f"fig{k}.png")
    res2.update(png=str(figs / f"fig{k}.png"), raw_name=res.get("raw_name"), autofix={**info, "kept": True},
                seconds=round((res.get("seconds") or 0) + (res2.get("seconds") or 0), 2))
    return res2


MAX_DATA_FIGS = 6     # 一张卡片里代码画的图最多几张，多的跳过


def data_figure(fig) -> dict:
    """图数据（JSON）：查字段、取点、备好要标的字；排版在 card.screenshot 量完字的大小以后做。解析不了就跳过这张图。"""
    t0 = time.monotonic()
    res: dict = {"template": fig.template, "kind": "data", "ok": False, "raw_name": fig.raw_name}
    try:
        parsed = figdata.parse(fig.body, fig.template)
        res.update(ok=True, preps=figlayout.prepare(parsed), data_notes=parsed.notes,
                   panels=[p.type for p in parsed.panels])
    except figdata.FigError as exc:
        res.update(stage="data", reason=str(exc)[:200])
    except Exception as exc:   # noqa: BLE001  数据再怪也只丢这一张图
        res.update(stage="data", reason=f"读图数据出错：{type(exc).__name__}")
    res["seconds"] = round(time.monotonic() - t0, 2)
    return res


def render_reply(reply: str, outdir: Path, checks: bool = True) -> dict:
    t0 = time.monotonic()
    outdir.mkdir(parents=True, exist_ok=True)
    parsed = reply_format.parse(reply)
    notes: list[str] = []
    text, fixes = unicode_fix.fix_text(parsed.text)   # 第 1 条发出前的兜底转写（决策第 74 条）
    report: dict = {
        "format_ok": parsed.strict_ok, "repairs": parsed.repairs, "errors": parsed.errors,
        "text_chars": len(text), "has_card": parsed.has_card, "steps": len(parsed.steps),
        "unicode_fixes": fixes,
        "headings": [{"step": n, "kind": h.kind, "label": h.label} for n, st in enumerate(parsed.steps, 1)
                     if (h := reply_format.heading(st.text))],
        "figures": [], "card": None, "notes": notes,
    }
    (outdir / "text.txt").write_text(text, encoding="utf-8")
    fig_results = []
    for k, fig in enumerate(parsed.figures(), 1):
        if figdata.is_data(fig.body):
            n_data = sum(f.get("kind") == "data" for f in fig_results)
            fig_results.append(data_figure(fig) if n_data < MAX_DATA_FIGS else {
                "template": fig.template, "kind": "data", "ok": False, "raw_name": fig.raw_name, "stage": "data",
                "reason": f"一张卡片最多 {MAX_DATA_FIGS} 张代码画的图", "seconds": 0.0})
            continue
        res = compile_figure(fig.body, fig.template, outdir / "figs", f"fig{k}", keep=outdir / "build")
        res["raw_name"] = fig.raw_name
        if res.get("ok") and checks:
            res["checks"] = run_checks(outdir / "build" / f"fig{k}.pdf", fig.template, fig.body)
            res = autofix(fig, k, res, outdir)
            (res.get("checks") or {}).pop("fixable", None)
        fig_results.append(res)
    report["figures"] = fig_results
    if parsed.has_card and (parsed.steps or parsed.lead_figures):
        try:
            rebuild = lambda: card.build_html(parsed, fig_results, notes)   # noqa: E731
            report["card"] = card.screenshot(rebuild(), outdir / "card.png", fig_results, rebuild)
        except Exception as exc:   # noqa: BLE001
            report["card"] = {"ok": False, "reason": f"{type(exc).__name__}: {exc}"[:300], "trace": traceback.format_exc()[-800:]}
    for f in fig_results:   # 排版用的中间对象不进报告
        for pr in f.pop("preps", None) or []:
            f.setdefault("px", []).append([figlayout.W, round(pr.height)])
        f.pop("arranged", None)
    report["notes"] = notes = list(dict.fromkeys(notes))
    bad_notes = [n for n in notes if n in card.FORMAT_NOTES]
    if bad_notes:   # $ 公式、** 粗体、没配对的定界符：照样出卡片，但算没按约定写
        report["format_ok"] = False
        report["repairs"] = parsed.repairs + bad_notes
    report["katex_errors"] = (report["card"] or {}).get("katex_errors", [])
    fit = (report["card"] or {}).get("formula_fit", [])
    report["formulas_shrunk"] = [f for f in fit if f.get("over_px", 0) <= 1]    # 缩小字号后放下了
    report["formulas_clipped"] = [f for f in fit if f.get("over_px", 0) > 1]    # 缩到下限还超宽，右边被裁
    report["seconds"] = round(time.monotonic() - t0, 2)
    report["ok"] = bool(parsed.text) and (not parsed.has_card or bool(report["card"] and report["card"].get("ok")))
    (outdir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8", errors="replace")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="渲染一段群聊回复：拆文字和卡片，出卡片 PNG 和 report.json")
    ap.add_argument("reply", help="回复文件，- 表示从标准输入读")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--no-checks", action="store_true", help="不跑两个检查")
    a = ap.parse_args(argv)
    text = sys.stdin.read() if a.reply == "-" else Path(a.reply).read_text(encoding="utf-8")
    report = render_reply(text, a.out, checks=not a.no_checks)
    brief = {k: report[k] for k in ("ok", "format_ok", "repairs", "errors", "steps", "seconds")}
    brief["unicode_fixes"] = len(report["unicode_fixes"])
    brief["figures"] = [{"template": f["template"], "ok": f["ok"], **({"reason": f["reason"]} if not f["ok"] else {})}
                        for f in report["figures"]]
    print(json.dumps(brief, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
