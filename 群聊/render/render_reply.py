#!/usr/bin/env python3
"""渲染入口：读一段完整的模型群聊回复，按「接口约定」拆出第 1 条文字和卡片，出卡片 PNG 和一份 JSON 报告。

    python3 render_reply.py 回复.txt --out 输出目录 [--no-checks]
    python3 render_reply.py - --out 输出目录 < 回复.txt

输出目录里：
- text.txt：第 1 条文字（复制段），原样，不做任何删改（删 MEDIA: 和本机路径是插件的事）。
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
import reply_format  # noqa: E402
from render_tikz import compile_figure  # noqa: E402

try:
    import pymupdf  # noqa: F401
    HAVE_PYMUPDF = True
except ImportError:
    HAVE_PYMUPDF = False


def run_checks(pdf: Path, template: str, body: str) -> dict:
    """两个检查，只记不拦；任何异常都记下来，不往外抛。"""
    if not HAVE_PYMUPDF:
        return {"ran": False, "reason": "没装 pymupdf"}
    try:
        import check_overlap
        import figure_geometry
        geo = figure_geometry.check(pdf, template, body)
        ovl = check_overlap.check(pdf, figure_geometry.KIND.get(template, ""))
        found = [l for l in geo if l.startswith(("不合", "警告"))] + ovl
        return {"ran": True, "problems": found, "geometry": geo}
    except Exception as exc:   # noqa: BLE001
        return {"ran": False, "reason": f"检查出错：{type(exc).__name__}: {exc}"[:300]}


def render_reply(reply: str, outdir: Path, checks: bool = True) -> dict:
    t0 = time.monotonic()
    outdir.mkdir(parents=True, exist_ok=True)
    parsed = reply_format.parse(reply)
    notes: list[str] = []
    report: dict = {
        "format_ok": parsed.strict_ok, "repairs": parsed.repairs, "errors": parsed.errors,
        "text_chars": len(parsed.text), "has_card": parsed.has_card, "steps": len(parsed.steps),
        "figures": [], "card": None, "notes": notes,
    }
    (outdir / "text.txt").write_text(parsed.text, encoding="utf-8")
    fig_results = []
    for k, fig in enumerate(parsed.figures(), 1):
        res = compile_figure(fig.body, fig.template, outdir / "figs", f"fig{k}", keep=outdir / "build")
        res["raw_name"] = fig.raw_name
        if res.get("ok") and checks:
            res["checks"] = run_checks(outdir / "build" / f"fig{k}.pdf", fig.template, fig.body)
        fig_results.append(res)
    report["figures"] = fig_results
    if parsed.has_card and (parsed.steps or parsed.lead_figures):
        try:
            page = card.build_html(parsed, fig_results, notes)
            report["card"] = card.screenshot(page, outdir / "card.png")
        except Exception as exc:   # noqa: BLE001
            report["card"] = {"ok": False, "reason": f"{type(exc).__name__}: {exc}"[:300], "trace": traceback.format_exc()[-800:]}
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
    (outdir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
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
    brief["figures"] = [{"template": f["template"], "ok": f["ok"], **({"reason": f["reason"]} if not f["ok"] else {})}
                        for f in report["figures"]]
    print(json.dumps(brief, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
