"""回放结果的统计：用时分布、token、格式、出图，外加 machine_check.py 的机检规则。

    python3 -I 群聊/回放/stats.py train-s1 [--compare train-high]   → 群聊/回放/回放-<label>.md

用时口径（接口约定「文字先发」）：
- 文字 s：从发出这一轮到流里出现单独一行 <<<CARD 的时刻，插件这时发第 1 条；没有卡片就是模型写完的时刻。
- 整段 s：模型写完 + 在 Mac 上渲染卡片的用时。台式机渲染一张卡片 2.5–4.4 秒，比 Mac 慢 1–2 秒，没加进来。
- 超 4 分钟：整段过 240 秒，列出来；超 5 分钟：整段过 300 秒，单列（第 104 条：卡片 6 分钟内做好照发，超 6 分钟只发文字；新测试集上超 5 分钟的超过 2/30 再议）。
机检规则直接调 群聊/题集/机检/machine_check.py 的 check()（它会把回复再渲染一遍到临时目录，不改那个脚本）。
"""
import argparse, json, statistics, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "群聊/题集/机检"))
import machine_check as mc  # noqa: E402


def load(label):
    d = HERE / "runs" / label
    run = json.loads((d / "run.json").read_text(encoding="utf-8"))
    sets = {}
    for name in ("train", "test", "accept"):
        for l in open(ROOT / f"群聊/题集/{name}.jsonl", encoding="utf-8"):
            q = json.loads(l)
            sets[q["id"]] = q
    rows = []
    for qid in run["ids"]:
        f = d / qid / "meta.json"
        if not f.exists():
            rows.append({"id": qid, "missing": True, "q": sets[qid]})
            continue
        m = json.loads(f.read_text(encoding="utf-8"))
        m["q"] = sets[qid]
        prev_api = 0.0
        for i, t in enumerate(m["turns"], 1):
            t["reply"] = (d / qid / f"t{i}" / "reply.txt").read_text(encoding="utf-8") if (d / qid / f"t{i}" / "reply.txt").exists() else ""
            api = t.get("api_s") or 0.0      # result 里的 duration_api_ms 是整个进程累计的，换成这一轮的
            t["api_turn_s"] = round(api - prev_api, 1)
            prev_api = api
        rows.append(m)
    return run, rows


def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 1)


def dist(xs):
    if not xs:
        return "—"
    return f"中位 {pct(xs, .5)}，p90 {pct(xs, .9)}，最长 {max(xs)}"


def kind_of(t):
    r = t["render"]
    if not r.get("has_card"):
        return "无卡片"
    return "卡片带图" if r.get("figs") else "卡片无图"


def mech(m, rawdir):
    """machine_check 的规则：按它要的格式拼 ins、outs。"""
    q = m["q"]
    ins, outs = [], []
    for t, turn in zip(m["turns"], q["turns"]["group"]):
        inp = ("（引用了你上一条回复）\n" if turn.get("quote") == "prev" else "") + (turn["text"] or "（只有图）")
        ins.append(inp)
        outs.append((t["model_s"], t.get("in", 0), t.get("out", 0), t["reply"]))
    try:
        return mc.check(q, ins, outs, rawdir)
    except Exception as exc:   # noqa: BLE001
        return [{"turn": i + 1, "problems": [f"机检出错：{type(exc).__name__}: {exc}"]} for i in range(len(outs))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("label")
    ap.add_argument("--compare", help="另一组同题的回放（比如 high 对照），并排列用时和 token")
    ap.add_argument("--no-mech", action="store_true")
    ap.add_argument("--out", help="写到别的文件（默认 回放-<label>.md）；拿新机检规则重算旧轮次时用，免得改掉已提交的那份")
    a = ap.parse_args()
    run, rows = load(a.label)
    rawdir = Path(tempfile.mkdtemp(prefix=f"stats-{a.label}-"))
    turns = []
    for m in rows:
        if m.get("missing"):
            continue
        mres = [] if a.no_mech else mech(m, rawdir)
        for i, t in enumerate(m["turns"]):
            t["mech"] = mres[i]["problems"] if i < len(mres) else []
            turns.append((m, i + 1, t))

    ok_turns = [(m, i, t) for m, i, t in turns if not t.get("error")]
    tot = [t["total_s"] for _, _, t in ok_turns]
    txt = [t["text_s"] for _, _, t in ok_turns]
    out = [f"# 群聊回放 {a.label}", "",
           f"题集 {run['set']}，模型 {run['model']}，思考 {run['effort']}，提示词 `{Path(run.get('soul', 'SOUL-group.md')).name}` md5 `{run.get('soul_md5')}`"
           f"（skill 仓库 {run.get('skill_head')}{'，有未提交改动' if run.get('skill_dirty') else ''}），并发 {run.get('jobs')}，开跑 {run['started']}（北京时间）。",
           "", ("跑法 `replay.py --backend laogou`（照 Hermes 直接请求中转站 " + str(run.get("base_url")) + "），" if run.get("backend") == "laogou" else "")
           + "脚本 `replay.py`，统计 `stats.py`。用时口径见 `stats.py` 开头：文字 s 是插件能发第 1 条的时刻，整段 s 是模型写完加 Mac 渲染。", ""]

    # 总体
    n_q = len([m for m in rows if not m.get("missing")])
    errs = [(m, i, t) for m, i, t in turns if t.get("error")]
    over4 = [(m, i, t) for m, i, t in ok_turns if t["over_4min"]]
    over5 = [(m, i, t) for m, i, t in ok_turns if t["over_5min"]]
    txt5 = [(m, i, t) for m, i, t in ok_turns if t["text_over_5min"]]
    fmt_bad = [(m, i, t) for m, i, t in ok_turns if not t["render"]["format_ok"]]
    figs = sum(t["render"]["figs"] for _, _, t in ok_turns)
    figs_ok = sum(t["render"]["figs_ok"] for _, _, t in ok_turns)
    cost = [t.get("cost_usd") or 0 for _, _, t in ok_turns]
    out += ["## 总体", "",
            f"- {n_q} 道题，{len(turns)} 轮；没跑完的 {len(errs)} 轮。",
            f"- 整段用时（秒）：{dist(tot)}；超 4 分钟 {len(over4)} 轮，超 5 分钟 {len(over5)} 轮。",
            f"- 文字用时（秒）：{dist(txt)}；文字就超 5 分钟的 {len(txt5)} 轮。",
            f"- token 平均：输入 {round(statistics.mean(t['in'] for _, _, t in ok_turns))}，"
            f"输出 {round(statistics.mean(t['out'] for _, _, t in ok_turns))}（其中思考 {round(statistics.mean((t.get('thinking') or 0) for _, _, t in ok_turns))}）。"
            + (f"按每百万 token 美元（输入, 缓存读, 输出）= {run.get('price_per_mtok')} 估的费用平均 {statistics.mean(cost):.3f} 美元一轮，"
             f"合计 {sum(cost):.2f}（中转站只给 token，实际扣的另算）。" if run.get("backend") == "laogou" else
             f"claude -p 报的标价费用平均 {statistics.mean(cost):.3f} 美元一轮（中转站的价另算）。"),
            f"- render_reply 严格格式 {len(ok_turns) - len(fmt_bad)}/{len(ok_turns)} 轮；图 {figs_ok}/{figs} 张编成；"
            f"卡片 {sum(1 for _, _, t in ok_turns if t['render']['has_card'])} 轮。",
            ""]

    # 按类别、按卡片类型
    def group_table(keyf, title):
        g = {}
        for m, i, t in ok_turns:
            g.setdefault(keyf(m, i, t), []).append(t)
        lines = [f"### {title}", "", "| 组 | 轮 | 整段中位 s | 整段 p90 s | 最长 s | 超 4 分钟 | 超 5 分钟 | 输出 token 中位 | 思考 token 中位 |", "|---|---|---|---|---|---|---|---|---|"]
        for k in sorted(g, key=lambda k: -statistics.median(t["total_s"] for t in g[k])):
            ts = g[k]
            lines.append(f"| {k} | {len(ts)} | {pct([t['total_s'] for t in ts], .5)} | {pct([t['total_s'] for t in ts], .9)} | "
                         f"{max(t['total_s'] for t in ts)} | {sum(t['over_4min'] for t in ts)} | {sum(t['over_5min'] for t in ts)} | "
                         f"{pct([t['out'] for t in ts], .5)} | {pct([(t.get('thinking') or 0) for t in ts], .5)} |")
        return lines + [""]

    out += ["## 用时分布", ""]
    out += group_table(lambda m, i, t: kind_of(t), "按卡片类型")
    out += group_table(lambda m, i, t: m["q"]["intent"], "按提问类别")
    out += group_table(lambda m, i, t: ("+".join(sorted(set(t["render"]["fig_templates"]))) or "无图"), "按图的模板")

    bins = [(0, 60), (60, 120), (120, 180), (180, 240), (240, 300), (300, 10 ** 6)]
    out += ["### 整段用时直方", "", "| 区间 s | 轮 |", "|---|---|"]
    for lo, hi in bins:
        out.append(f"| {lo}–{hi if hi < 10 ** 6 else '∞'} | {sum(1 for x in tot if lo <= x < hi)} |")
    out.append("")

    if over4:
        out += ["### 超过 4 分钟的轮", "", "| id | 轮 | 类别 | 卡片 | 图 | 文字 s | 整段 s | 输出/思考 token | 流里的重试、限流 |", "|---|---|---|---|---|---|---|---|---|"]
        for m, i, t in sorted(over4, key=lambda x: -x[2]["total_s"]):
            r = t["render"]
            ev = {k: v for k, v in (t.get("events") or {}).items() if k not in ("system:init", "system:status", "assistant", "rate_limit_event", "system:post_turn_summary", "result:success")}
            out.append(f"| {m['id']} | {i} | {m['q']['intent']} | {r.get('steps') or '—'} 步 | {'+'.join(r['fig_templates']) or '—'} | {t['text_s']} | {t['total_s']} | "
                       f"{t['out']}/{t.get('thinking')} | {json.dumps(ev, ensure_ascii=False) if ev else '无'}，限流 {','.join(t.get('rate_limit') or []) or '—'} |")
        out.append("")

    # 对照
    if a.compare:
        _, rows2 = load(a.compare)
        by2 = {m["id"]: m for m in rows2 if not m.get("missing")}
        out += [f"## 和 {a.compare} 对照", "", "| id | 轮 | 本组整段 s | 对照整段 s | 本组输出/思考 | 对照输出/思考 | 本组卡片/图 | 对照卡片/图 |", "|---|---|---|---|---|---|---|---|"]
        for m, i, t in turns:
            m2 = by2.get(m["id"])
            if not m2 or i > len(m2["turns"]):
                continue
            t2 = m2["turns"][i - 1]
            out.append(f"| {m['id']} | {i} | {t.get('total_s')} | {t2.get('total_s')} | {t.get('out')}/{t.get('thinking')} | {t2.get('out')}/{t2.get('thinking')} | "
                       f"{t['render'].get('steps') or '—'}/{t['render'].get('figs')} | {t2['render'].get('steps') or '—'}/{t2['render'].get('figs')} |")
        out.append("")

    # 逐题
    out += ["## 逐题", "", "| id | 类别 | 轮 | 文字 s | 整段 s | 渲染 s | 输入/输出/思考 token | format_ok | 卡片步 | 图 编成/写了 | 第 1 条字数 | 机检问题 |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for m, i, t in turns:
        r = t["render"]
        if t.get("error"):
            out.append(f"| {m['id']} | {m['q']['intent']} | {i} | — | {t['model_s']}（没跑完） | — | — | — | — | — | — | {t['error']} |")
            continue
        out.append(f"| {m['id']} | {m['q']['intent']} | {i} | {t['text_s']} | {t['total_s']} | {t['render_s']} | {t['in']}/{t['out']}/{t.get('thinking')} | "
                   f"{'是' if r['format_ok'] else '**否**'} | {r.get('steps') or '—'} | {str(r['figs_ok']) + '/' + str(r['figs']) if r['figs'] else '—'} | "
                   f"{r.get('text_chars')} | {len(t['mech'])} |")
    out.append("")

    out += ["## 解析不了或格式不对的", ""]
    bad = [f"- {m['id']} 第 {i} 轮：format_ok 否；repairs {r['repairs']}；errors {r['errors']}" for m, i, t in fmt_bad for r in [t["render"]]]
    bad += [f"- {m['id']} 第 {i} 轮：图没编成 {f}" for m, i, t in ok_turns for f in t["render"]["fig_fail"]]
    bad += [f"- {m['id']} 第 {i} 轮：卡片没渲染出来" for m, i, t in ok_turns if t["render"]["has_card"] and not t["render"]["card_ok"]]
    bad += [f"- {m['id']} 第 {i} 轮：写坏的公式 {t['render']['katex_errors']} 处" for m, i, t in ok_turns if t["render"]["katex_errors"]]
    bad += [f"- {m['id']} 第 {i} 轮：没跑完（{t['error']}）" for m, i, t in errs]
    out += (bad or ["- 无"]) + [""]

    out += ["## 机检问题（machine_check.py 的规则）", ""]
    det = [f"- {m['id']} 第 {i} 轮：{p}" for m, i, t in turns for p in t["mech"]]
    out += (det or ["- 无"]) + [""]
    dest = Path(a.out) if a.out else HERE / f"回放-{a.label}.md"
    dest.write_text("\n".join(out), encoding="utf-8")
    print(dest.name, len(turns), "轮", len(det), "条机检问题", len(bad), "条解析/出图问题")


if __name__ == "__main__":
    main()
