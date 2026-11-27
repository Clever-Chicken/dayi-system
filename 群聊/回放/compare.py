"""两轮回放的对照（会话 7 第二步：s6b 对 s7；会话 8：s7 对 s8）。只读 runs/，不改别的统计文件。

    python3 -I 群聊/回放/compare.py --old s6b --new s7 [--out 群聊/回放/回放-s7-对照.md]
    python3 -I 群聊/回放/compare.py --old s7 --new s8 --out 群聊/回放/回放-s8-对照.md
    python3 -I 群聊/回放/compare.py --old s8 --new s9 --out 群聊/回放/回放-s9-对照.md

只比两轮都跑了的题：新一轮只重跑了一部分（s8 是 22 道）时，旧一轮按新一轮的题筛（会话 8 加）。

每轮读 runs/<train|test>-<轮名>/ 下的 meta.json、reply.txt、render/report.json，再用 machine_check.py 的 check() 按现行规则
（v7）重查一遍模型原样回复。列：
- 图的张数；带图、不带图的卡片整段用时和输出 token；超 4 分钟的轮；
- 黑框：每问框一个，并列结果各占一行、行首写标签、各框一个（第 76、89 条）；
- 编号那 10 道：第 1 条的组头、卡片小标题、机检里和编号有关的条目（第 77 条）；
- 写法表违规（第 78 条，原样回复上查）、卡片里的 0_±（第 79 条）；
- test-25 画没画 f(t)；
- 渲染器第一步加的图自动修、Unicode 兜底在这一轮回复上生效了几次（report.json 的 figures[].autofix、unicode_fixes）。
- 会话 8 第二轮：第 1 条的组头按 machine_check.ask_heads()（「1. 识别词：」）认，不再看空行；逐题表的字/行后面加段数
  （空行隔开的段，第 102 条）；超 5 分钟、超 6 分钟单列（第 104 条）。
- 逐题表（会话 8 加）：每题第 1 条的字数和行数、出没出卡片、图、框、整段用时，和新一轮这题的机检条目；按决策第 98 条「看什么」分组。
旧一轮的 report.json 是旧渲染器出的，没有后两项；s6b 用新渲染器重渲染的数在 群聊/render/会话7/README.md。
"""
import argparse, json, re, statistics, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "群聊/题集/机检"))
import machine_check as mc  # noqa: E402

NUMBERED = ["test-19", "test-21", "sim-01", "train-03", "train-23", "sim-02", "train-04", "train-32", "test-03", "test-28"]
NUM_KEYS = ("两问没用", "框：", "题号小标题", "卡片没有小标题", "组内有 1. 2.")
# 决策第 98 条：会话 8 重跑的 21 道各看什么；test-05 是会话 8 补的「一问有几个并列结果」
FOCUS = {
    "该画的画了没有": ["test-08", "train-17", "test-26"],
    "原来画了的有没有退步": ["train-07", "sim-01", "test-25"],
    "并列结果的框": ["test-06", "test-05"],
    "用时": ["test-21", "test-28"],
    "分组和编号": ["train-14", "train-18", "train-04", "train-32", "sim-02"],
    "没图的卡片，防止多画": ["train-08", "test-01", "test-11", "test-18"],
    "只发纯文字，门槛别被带动": ["train-12", "test-23", "train-01"],
}


def sets():
    qs = {}
    for name in ("train", "test"):
        for l in open(ROOT / f"群聊/题集/{name}.jsonl", encoding="utf-8"):
            q = json.loads(l)
            qs[q["id"]] = q
    return qs


def run_ids(tag):
    ids = []
    for part in ("train", "test"):
        ids += json.loads((HERE / "runs" / f"{part}-{tag}" / "run.json").read_text(encoding="utf-8"))["ids"]
    return ids


def load(tag, qs, rawdir, only=None):
    rows = []
    for part in ("train", "test"):
        d = HERE / "runs" / f"{part}-{tag}"
        run = json.loads((d / "run.json").read_text(encoding="utf-8"))
        for qid in run["ids"]:
            if only is not None and qid not in only:
                continue
            f = d / qid / "meta.json"
            if not f.exists():
                rows.append({"id": qid, "missing": True})
                continue
            m = json.loads(f.read_text(encoding="utf-8"))
            q = qs[qid]
            ins, outs = [], []
            for i, (t, turn) in enumerate(zip(m["turns"], q["turns"]["group"]), 1):
                tdir = d / qid / f"t{i}"
                t["reply"] = (tdir / "reply.txt").read_text(encoding="utf-8") if (tdir / "reply.txt").exists() else ""
                rp = tdir / "render" / "report.json"
                t["report"] = json.loads(rp.read_text(encoding="utf-8")) if rp.exists() else {}
                ins.append(("（引用了你上一条回复）\n" if turn.get("quote") == "prev" else "") + (turn["text"] or "（只有图）"))
                outs.append((t.get("model_s", 0), t.get("in", 0), t.get("out", 0), t["reply"]))
            res = mc.check(q, ins, outs, rawdir / f"{part}-{tag}")
            for t, r in zip(m["turns"], res):
                t["mech"] = r["problems"]
            rows.append(m)
    return rows


def med(xs):
    return round(statistics.median(xs), 1) if xs else "—"


def summary(rows):
    turns = [(m["id"], i, t) for m in rows if not m.get("missing") for i, t in enumerate(m["turns"], 1) if not t.get("error")]
    fig_t = [t for _, _, t in turns if t["render"].get("figs")]
    card_nofig = [t for _, _, t in turns if t["render"].get("has_card") and not t["render"].get("figs")]
    nocard = [t for _, _, t in turns if not t["render"].get("has_card")]
    box_bad = [(q, i, [p for p in t["mech"] if p.startswith(("框：", "第 1 条里写了"))]) for q, i, t in turns
               if any(p.startswith(("框：", "第 1 条里写了")) for p in t["mech"])]
    table = [(q, i, p) for q, i, t in turns for p in t["mech"] if p.startswith("写法表：")]
    subzero = [(q, i, p) for q, i, t in turns for p in t["mech"] if p.startswith("卡片里 0 的左右极限")]
    autofix = [(q, i, f["autofix"]) for q, i, t in turns for f in (t["report"].get("figures") or []) if f.get("autofix")]
    ufix = [(q, i, u) for q, i, t in turns for u in (t["report"].get("unicode_fixes") or [])]
    return {
        "turns": len(turns), "cards": sum(1 for _, _, t in turns if t["render"].get("has_card")),
        "figs": sum(t["render"].get("figs", 0) for _, _, t in turns),
        "figs_ok": sum(t["render"].get("figs_ok", 0) for _, _, t in turns),
        "fig_turns": len(fig_t),
        "t_fig": med([t["total_s"] for t in fig_t]), "t_card": med([t["total_s"] for t in card_nofig]),
        "t_text": med([t["total_s"] for t in nocard]),
        "o_fig": med([t["out"] for t in fig_t]), "o_card": med([t["out"] for t in card_nofig]),
        "o_text": med([t["out"] for t in nocard]),
        "t_all": med([t["total_s"] for _, _, t in turns]), "t_max": max((t["total_s"] for _, _, t in turns), default="—"),
        "over4": [f"{q} 第 {i} 轮 {t['total_s']} 秒" for q, i, t in turns if t["total_s"] > 240],
        "over5": [f"{q} 第 {i} 轮 {t['total_s']} 秒" for q, i, t in turns if t["total_s"] > 300],
        "over6": [f"{q} 第 {i} 轮 {t['total_s']} 秒" for q, i, t in turns if t["total_s"] > 360],
        "fmt_bad": [f"{q} 第 {i} 轮" for q, i, t in turns if not t["render"].get("format_ok")],
        "box_bad": box_bad, "box_cards": sum(1 for _, _, t in turns if t["render"].get("has_card")),
        "table": table, "subzero": subzero, "autofix": autofix, "ufix": ufix,
        "ufix_turns": len({(q, i) for q, i, _ in ufix}),
        "cost": round(sum(t.get("cost_usd") or 0 for _, _, t in turns), 2),
        "mech": sum(len(t["mech"]) for _, _, t in turns),
    }


def heads_of(t):
    """第 1 条的组头和卡片小标题。"""
    reply = t["reply"]
    copy, steps, _ = mc.split_reply(reply)
    g = []
    for l in mc.ask_heads(copy):   # v9：只认「1. 识别词：」组头
        m = re.match(r"\s*(\d\.\s*[^：:，。]{0,12}[：:])", l)
        g.append(m.group(1) if m else l.strip()[:8] + "…")
    hs = [h.label for h in (mc.heading(x) for x in (steps or [])) if h]
    return g, hs


def cell(t):
    """逐题表一格：第 1 条字/行、卡片和图、框、整段用时。"""
    copy, steps, _ = mc.split_reply(t["reply"])
    cl = [l for l in copy.splitlines() if l.strip()]
    r = t["render"]
    card = "无卡片" if steps is None else ("卡片·" + ("、".join(r.get("fig_templates") or []) or "无图"))
    body = "\n".join(steps or [])
    nb = len(mc.BOXED.findall(body))
    labeled = sum(1 for d in mc.DISPLAY_RE.findall(body) if mc.PARALLEL_BOX.match(d))
    box = "—" if steps is None else (f"{nb}（标签 {labeled}）" if labeled else str(nb))
    return {"len": f"{mc.nows(copy)}/{len(cl)}/{len(mc.paragraphs(copy))}段", "card": card, "box": box, "sec": str(t.get("total_s", "—"))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", default="s6b")
    ap.add_argument("--new", default="s7")
    ap.add_argument("--out", default=str(HERE / "回放-s7-对照.md"))
    a = ap.parse_args()
    qs = sets()
    raw = Path(tempfile.mkdtemp(prefix="compare-"))
    common = set(run_ids(a.new)) & set(run_ids(a.old))
    old, new = load(a.old, qs, raw, common), load(a.new, qs, raw, common)
    so, sn = summary(old), summary(new)
    by_o = {m["id"]: m for m in old if not m.get("missing")}
    by_n = {m["id"]: m for m in new if not m.get("missing")}
    O, N = a.old, a.new
    out = [f"# 回放对照：{O} → {N}", "",
           f"脚本 `compare.py`。比两轮都跑了的 {len(by_n)} 道（{sum(len(m['turns']) for m in new if not m.get('missing'))} 轮），Sonnet 5.5、xhigh。"
           "机检按现行规则（`machine_check.py`）"
           "在模型原样回复上重查，所以 {O} 的条目数和它当时的 `回放-*-{O}.md` 不一样。".replace("{O}", O), "",
           "## 总表", "",
           f"| 项 | {O} | {N} |", "|---|---|---|",
           f"| 轮数（出卡片） | {so['turns']}（{so['cards']}） | {sn['turns']}（{sn['cards']}） |",
           f"| 图（编成/写了），带图的轮 | {so['figs_ok']}/{so['figs']}，{so['fig_turns']} 轮 | {sn['figs_ok']}/{sn['figs']}，{sn['fig_turns']} 轮 |",
           f"| 整段用时中位（秒）：带图卡片 / 无图卡片 / 只发文字 | {so['t_fig']} / {so['t_card']} / {so['t_text']} | {sn['t_fig']} / {sn['t_card']} / {sn['t_text']} |",
           f"| 输出 token 中位（含思考）：带图卡片 / 无图卡片 / 只发文字 | {so['o_fig']} / {so['o_card']} / {so['o_text']} | {sn['o_fig']} / {sn['o_card']} / {sn['o_text']} |",
           f"| 整段用时中位 / 最长（秒） | {so['t_all']} / {so['t_max']} | {sn['t_all']} / {sn['t_max']} |",
           f"| 超 4 分钟 / 超 5 分钟 / 超 6 分钟 | {len(so['over4'])} / {len(so['over5'])} / {len(so['over6'])} | {len(sn['over4'])} / {len(sn['over5'])} / {len(sn['over6'])} |",
           f"| 严格格式不对 | {len(so['fmt_bad'])} | {len(sn['fmt_bad'])} |",
           f"| 框不对的卡片（每问一个，并列结果各框一个；共几张卡片） | {len(so['box_bad'])}（{so['box_cards']}） | {len(sn['box_bad'])}（{sn['box_cards']}） |",
           f"| 写法表违规（第 1 条，原样回复） | {len(so['table'])} | {len(sn['table'])} |",
           f"| 卡片里 0 的左右极限写成下标 | {len(so['subzero'])} | {len(sn['subzero'])} |",
           f"| 图自动修（试了 / 留下新图） | {len(so['autofix'])} / {sum(1 for *_, x in so['autofix'] if x.get('kept'))} | {len(sn['autofix'])} / {sum(1 for *_, x in sn['autofix'] if x.get('kept'))} |",
           f"| Unicode 兜底改的行（轮） | {len(so['ufix'])}（{so['ufix_turns']}） | {len(sn['ufix'])}（{sn['ufix_turns']}） |",
           f"| 机检条目合计（现行规则） | {so['mech']} | {sn['mech']} |",
           f"| 标价费用（美元） | {so['cost']} | {sn['cost']} |", ""]
    if O == "s6b" and not so["autofix"] and not so["ufix"]:
        out += [f"{O} 的 report.json 是旧渲染器出的，没有图自动修和兜底转写；用新渲染器重渲染 {O} 是：图自动修试 6 张、留下 6 张，"
                "兜底转写改 10 轮 16 行（`群聊/render/会话7/README.md`）。", ""]
    out += ["超 5 分钟（第 104 条起单列；超 6 分钟卡片作废）：", ""] + [f"- {N}：{x}" for x in sn["over5"]] + [f"- {O}：{x}" for x in so["over5"]] + (["- 都没有"] if not sn["over5"] and not so["over5"] else []) + [""]
    out += ["超 4 分钟：", ""] + [f"- {N}：{x}" for x in sn["over4"]] + [f"- {O}：{x}" for x in so["over4"]] + (["- 都没有"] if not sn["over4"] and not so["over4"] else []) + [""]

    out += ["## 框不对的", ""]
    for tag, s in ((N, sn), (O, so)):
        out += [f"{tag}：", ""] + [f"- {q} 第 {i} 轮：{'；'.join(p)}" for q, i, p in s["box_bad"]] + (["- 无"] if not s["box_bad"] else []) + [""]

    out += [f"## 编号那几道", "", f"| 题 | {O} 第 1 条组头 | {O} 卡片小标题 | {N} 第 1 条组头 | {N} 卡片小标题 | {N} 编号相关机检 |", "|---|---|---|---|---|---|"]
    for qid in [x for x in NUMBERED if x in by_n]:
        cells = []
        for by in (by_o, by_n):
            m = by.get(qid)
            if not m:
                cells += ["没跑", "没跑"]
                continue
            g, h = heads_of(m["turns"][0])
            cells += ["、".join(g) or "不分组", "、".join(h) or "无"]
        mn = by_n.get(qid)
        rel = [p for t in (mn["turns"] if mn else []) for p in t["mech"] if any(k in p for k in NUM_KEYS)]
        out.append(f"| {qid} | " + " | ".join(c.replace("|", "｜") for c in cells) + f" | {'；'.join(rel).replace('|', '｜') or '无'} |")
    out += [""]

    out += ["## 写法表违规（第 1 条）", ""]
    for tag, s in ((N, sn), (O, so)):
        kinds = {}
        for _, _, p in s["table"]:
            k = p.split("：")[1]
            kinds[k] = kinds.get(k, 0) + 1
        out += [f"{tag}：{len(s['table'])} 处" + ("（" + "，".join(f"{k} {v}" for k, v in kinds.items()) + "）" if kinds else ""), ""]
        out += [f"- {q} 第 {i} 轮：{p}" for q, i, p in s["table"]] + [""]
    out += ["卡片里 0 的左右极限写成下标：", ""]
    for tag, s in ((N, sn), (O, so)):
        out += [f"- {tag}：" + ("；".join(f"{q} 第 {i} 轮 {p.split('：', 1)[1]}" for q, i, p in s["subzero"]) or "无")]
    out += [""]

    out += ["## test-25 的 f(t)", ""]
    for tag, by in ((O, by_o), (N, by_n)):
        m = by.get("test-25")
        if m:
            r = m["turns"][0]["render"]
            out.append(f"- {tag}：图 {r.get('figs_ok')}/{r.get('figs')}，模板 {'、'.join(r.get('fig_templates') or []) or '无'}")
    out += [""]

    out += [f"## {N} 上的图自动修和 Unicode 兜底", ""]
    out += [f"- {q} 第 {i} 轮 图自动修：{'留下新图' if x.get('kept') else '没留'}，{x.get('changes') or x.get('why') or ''}" for q, i, x in sn["autofix"]] or ["- 图自动修：没触发"]
    out += [f"- {q} 第 {i} 轮 兜底：{u.get('before')} → {u.get('after')}" for q, i, u in sn["ufix"]] or ["- 兜底转写：没触发"]
    out += [""]

    out += ["## 逐题", "", "字/行/段是第 1 条（兜底转写前的原样回复；行不算空行，段是空行隔开的）；框写个数，带标签的并列框写成「2（标签）」；用时是整段（模型写完加 Mac 渲染）。", ""]
    seen = set()
    for what, ids in list(FOCUS.items()) + [("其他", sorted(set(by_n) - {x for v in FOCUS.values() for x in v}))]:
        ids = [x for x in ids if x in by_n]
        if not ids:
            continue
        out += [f"### {what}", "", f"| 题 | {O} 字/行/段 | {N} 字/行/段 | {O} 卡片·图 | {N} 卡片·图 | {O} 框 | {N} 框 | {O} 秒 | {N} 秒 | {N} 机检 |",
                "|---|---|---|---|---|---|---|---|---|---|"]
        for qid in ids:
            seen.add(qid)
            cells = []
            for by in (by_o, by_n):
                m = by.get(qid)
                cells.append([cell(t) for t in m["turns"]] if m else None)
            def col(k):
                return [" / ".join(c[k] for c in cs) if cs else "没跑" for cs in cells]
            mech = "；".join(p for t in by_n[qid]["turns"] for p in t["mech"]).replace("|", "｜") or "无"
            out.append(f"| {qid} | " + " | ".join(col("len") + col("card") + col("box") + col("sec")) + f" | {mech} |")
        out += [""]

    out += ["## 带图的轮", ""]
    for tag, rows in ((O, old), (N, new)):
        lst = [f"{m['id']}（{'、'.join(t['render'].get('fig_templates') or [])}，{t['total_s']} 秒）" for m in rows if not m.get("missing")
               for t in m["turns"] if not t.get("error") and t["render"].get("figs")]
        out += [f"- {tag}：" + ("；".join(lst) or "无")]
    out += [""]
    Path(a.out).write_text("\n".join(out), encoding="utf-8")
    print(Path(a.out).name, json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in sn.items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
