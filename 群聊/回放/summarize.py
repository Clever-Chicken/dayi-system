"""盲测打完分后的汇总：解开 A、B，按模型出答错率、能直接发的比例、分类别结果、token、用时、超时、看错图。

    python3 -I 群聊/回放/summarize.py [--date 2026-11-27]   → 群聊/回放/结果-<北京时间日期>.md

读 打分.json（serve.py 写的）、盲测/对应.json（make_blind.py 写的）、runs/<label>/*/meta.json（replay.py 写的）。
通过标准（决策第 53 条）：每 20 条答错不超过 1 条（答错率 ≤ 5%），能直接发的至少 70%。

口径（2026-11-27 会话 6 改）：用户一般只给两份里较好的那份打档，所以主口径是「选中的回复」：每道题打了档的那份（两份都打了就都算）
各算一份，看答错率和能直接发的比例；一份都没打的题列出来，不补。按模型分开的数只是「这个模型的回复被选中、打了几档」，
不是两个模型在同一批题上的对比。两份都打了档的题另列。

会话 9 加单模型口径（决策第 66、109 条）：

    python3 -I 群聊/回放/summarize.py --single [--date 2026-11-27]   → 群聊/回放/结果-新测试集-<北京时间日期>.md

读 打分-新测试集.json（serve.py --single 写的）、新测试集/来源.json（make_score.py 写的，记着回复出自哪个 label）、
runs/<label>/*/meta.json。每道一份回复，过线照第 66 条：答错不超过 1 道，能直接发至少 21 道（70%）。
文件名多带「新测试集」，免得同一天盖掉第一轮盲测的 结果-<日期>.md。
"""
import argparse, json, statistics, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GRADES = ("能直接发", "要小改", "答错了")

def bj(fmt):
    """北京时间（这台 Mac 的时区不是北京）。"""
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone(timedelta(hours=8))).strftime(fmt)



def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 1)


def ratio(a, b):
    return f"{a}/{b}（{100 * a / b:.0f}%）" if b else "—"


def dist(xs):
    return f"{pct(xs, .5)} / {pct(xs, .9)} / {max(xs)}" if xs else "—"


def main_single(a):
    """新测试集单模型打分的汇总（会话 9）。"""
    src = json.loads((HERE / "新测试集/来源.json").read_text(encoding="utf-8"))
    label = src["label"]
    run = json.loads((HERE / "runs" / label / "run.json").read_text(encoding="utf-8"))
    scores = json.loads((HERE / "打分-新测试集.json").read_text(encoding="utf-8")).get("scores", {})
    qs = {json.loads(l)["id"]: json.loads(l) for l in open(ROOT / "群聊/题集/test.jsonl", encoding="utf-8")}
    assert list(qs) == src["ids"], "test.jsonl 的题和打分页的题对不上，先重跑 make_score.py"
    metas = {qid: json.loads((HERE / "runs" / label / qid / "meta.json").read_text(encoding="utf-8")) for qid in qs}
    turn = {qid: m["turns"][-1] for qid, m in metas.items()}
    grade = {qid: (scores.get(qid) or {}).get("grade") for qid in qs}
    notes = {qid: scores[qid]["note"] for qid in qs if (scores.get(qid) or {}).get("note", "").strip()}
    misread = [qid for qid in qs if (scores.get(qid) or {}).get("misread")]
    unfinished = [qid for qid in qs if not grade[qid]]
    n = len(qs) - len(unfinished)
    ok, fix, bad = (sum(1 for g in grade.values() if g == k) for k in GRADES)
    need_ok = -(-7 * len(qs) // 10)   # 70% 向上取整：30 道要 21 道
    p_bad, p_ok = bad <= 1, ok >= need_ok
    passed = p_bad and p_ok and not unfinished
    out = [f"# 新测试集验收结果 {a.date}", "",
           f"新测试集 30 道真题（test-31～test-60，会话 9 用新种子抽的，和训练集不重叠），{run['model']} 每道答一次，思考 {run['effort']}，"
           f"label `{label}`，提示词 md5 `{run.get('soul_md5')}`（skill 仓库 {run.get('skill_head')}）。"
           "用户在 `打分-新测试集.html` 上逐道打档，分数在 `打分-新测试集.json`。",
           f"汇总时间 {bj('%Y-%m-%d %H:%M')}（北京时间），由 `summarize.py --single` 生成。", "",
           "## 结论", "",
           f"**{'过线' if passed else '没过线'}**：能直接发 {ok}/{len(qs)}，要小改 {fix}，答错 {bad}"
           + (f"，{len(unfinished)} 道没打：{'、'.join(unfinished)}" if unfinished else "") + "。", "",
           "- 过线标准（第 66 条）：答错不超过 1 道，能直接发至少 21 道（70%）。",
           "",
           "| 项 | 结果 | 标准 | 达到没有 |", "|---|---|---|---|",
           f"| 答错 | {bad} 道 | ≤ 1 道 | {'是' if p_bad else '否'} |",
           f"| 能直接发 | {ratio(ok, len(qs))} | ≥ {need_ok} 道（70%） | {'是' if p_ok else '否'} |",
           f"| 要小改 | {ratio(fix, len(qs))} | — | — |",
           f"| 看错图 | {len(misread)} 道{'：' + '、'.join(misread) if misread else ''} | — | — |", ""]
    if not passed:
        out += ["没过线时按第 109 条：再挑一轮候选，不进会话 4。", ""]
    else:
        out += ["过线后计划里的下一步是会话 4 接群部署，等用户点头再开（要用户在场，红线照 AGENTS.md）。", ""]

    out += ["## 分类别", "", "| 类别 | 题数 | 能直接发 | 要小改 | 答错了 | 没打 |", "|---|---|---|---|---|---|"]
    for it in SIX_ORDER + sorted({q["intent"] for q in qs.values()} - set(SIX_ORDER)):
        ids = [qid for qid in qs if qs[qid]["intent"] == it]
        if ids:
            out.append(f"| {it} | {len(ids)} | " + " | ".join(str(sum(1 for qid in ids if grade[qid] == k)) for k in GRADES)
                       + f" | {sum(1 for qid in ids if not grade[qid])} |")
    out.append("")

    ts = [turn[qid] for qid in qs]
    ok_t = [t for t in ts if not t.get("error")]
    tx, tt = [t["text_s"] for t in ok_t], [t["total_s"] for t in ok_t]
    over4 = [qid for qid in qs if turn[qid].get("total_s", 0) > 240]
    over5 = [qid for qid in qs if turn[qid].get("total_s", 0) > 300]
    over6 = [qid for qid in qs if turn[qid].get("total_s", 0) > 360]
    costs = [t.get("cost_usd") or 0 for m in metas.values() for t in m["turns"]]
    figs = sum(t["render"]["figs"] for t in ok_t)
    out += ["## 用时、token、费用", "",
            "用时口径同 `stats.py`：文字是插件能发第 1 条的时刻，整段是模型写完加 Mac 渲染卡片（台式机渲染慢 1–2 秒，没加）。"
            "时限照第 104 条：第 1 条写完就发；卡片 6 分钟内做好照发，超 6 分钟只发文字；新测试集上超 5 分钟的超过 2/30 再议。"
            "费用是 claude -p 报的标价，中转站实际扣的另算。", "",
            "| 项 | 数 |", "|---|---|",
            f"| 文字用时 中位 / p90 / 最长（秒） | {dist(tx)} |",
            f"| 整段用时 中位 / p90 / 最长（秒） | {dist(tt)} |",
            f"| 超 4 分钟 | {len(over4)} 道{'：' + '、'.join(over4) if over4 else ''} |",
            f"| **超 5 分钟** | {len(over5)}/{len(qs)}{'：' + '、'.join(over5) if over5 else ''}（超过 2/30 再议：{'是' if len(over5) > 2 else '否'}） |",
            f"| 超 6 分钟（卡片作废） | {len(over6)} 道{'：' + '、'.join(over6) if over6 else ''} |",
            f"| 输入 token 平均 | {round(statistics.mean(t['in'] for t in ok_t))} |",
            f"| 输出 token 平均（含思考） | {round(statistics.mean(t['out'] for t in ok_t))} |",
            f"| 思考 token 平均 | {round(statistics.mean((t.get('thinking') or 0) for t in ok_t))} |",
            f"| 费用 平均 / 合计（美元） | {statistics.mean(costs):.3f} / {sum(costs):.2f} |",
            f"| 出卡片 / 只发文字 | {sum(1 for t in ok_t if t['render']['has_card'])} / {sum(1 for t in ok_t if not t['render']['has_card'])} |",
            f"| 严格格式不对 | {sum(1 for t in ok_t if not t['render']['format_ok'])} |",
            f"| 图编成 / 写了 | {sum(t['render']['figs_ok'] for t in ok_t)}/{figs} |", ""]
    if over5:
        out += ["超 5 分钟的单列：", ""]
        for qid in over5:
            t = turn[qid]
            out.append(f"- {qid}（{qs[qid]['intent']}）：文字 {t['text_s']} 秒，整段 {t['total_s']} 秒，思考 {t.get('thinking')} token，"
                       f"图 {t['render']['figs']} 张，打了「{grade[qid] or '没打'}」")
        out.append("")
    by_grade = {k: [t for qid, t in turn.items() if grade[qid] == k] for k in GRADES}
    out += ["按档看用时（整段中位，秒）：" + "，".join(f"{k} {pct([t['total_s'] for t in v], .5)}（{len(v)} 道）"
                                             for k, v in by_grade.items() if v) + "。", ""]

    out += ["## 逐题", "", "| id | 类别 | 档 | 卡片 / 图 | 整段 s | 批注 |", "|---|---|---|---|---|---|"]
    for qid in qs:
        t = turn[qid]
        card = ("卡片" + (f"，{t['render']['figs']} 张图" if t["render"]["figs"] else "")) if t["render"]["has_card"] else "只发文字"
        out.append(f"| {qid} | {qs[qid]['intent']} | {(grade[qid] or '没打') + ('，看错图' if qid in misread else '')} | {card} | "
                   f"{t.get('total_s')} | {'有，见下' if qid in notes else ''} |")
    out.append("")
    if notes:
        out += ["## 用户批注", "", "原样引用 `打分-新测试集.json` 里的 note。", ""]
        for qid, note in notes.items():
            out += [f"### {qid}（{qs[qid]['intent']}，{grade[qid]}）", ""] + ["> " + l if l.strip() else ">" for l in note.strip().splitlines()] + [""]
    f = HERE / f"结果-新测试集-{a.date}.md"
    f.write_text("\n".join(out), encoding="utf-8")
    print(f.name, f"打完 {n}/{len(qs)}", "过线" if passed else "没过线")


SIX_ORDER = ["看不懂解析", "核对自己的做法", "求思路或解法", "概念判断", "核实材料有无错误", "作答规范"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d"))
    ap.add_argument("--single", action="store_true", help="新测试集单模型打分（会话 9）")
    a = ap.parse_args()
    if a.single:
        return main_single(a)
    mp = json.loads((HERE / "盲测/对应.json").read_text(encoding="utf-8"))
    scores = json.loads((HERE / "打分.json").read_text(encoding="utf-8")).get("scores", {}) if (HERE / "打分.json").exists() else {}
    # 会话 9 起旧测试集并进了 train.jsonl、test.jsonl 换成新测试集，盲测的题号从对应表取
    allq = {json.loads(l)["id"]: json.loads(l) for name in ("train", "test")
            for l in open(ROOT / f"群聊/题集/{name}.jsonl", encoding="utf-8")}
    qs = {qid: allq[qid] for qid in mp["map"]}
    labels = mp["labels"]
    runs = {lab: json.loads((HERE / "runs" / lab / "run.json").read_text(encoding="utf-8")) for lab in labels}
    name = {lab: runs[lab]["model"] for lab in labels}
    metas = {lab: {qid: json.loads((HERE / "runs" / lab / qid / "meta.json").read_text(encoding="utf-8")) for qid in qs} for lab in labels}

    # 每道题每个模型的分：打了档的那份才算（用户一般只给较好的那份打档）
    per = {lab: {} for lab in labels}
    notes, unfinished, both = {}, [], []
    for qid in qs:
        s = scores.get(qid) or {}
        if s.get("note"):
            notes[qid] = s["note"]
        graded = [side for side in "AB" if (s.get(side) or {}).get("grade")]
        if not graded:
            unfinished.append(qid)
            continue
        if len(graded) == 2:
            both.append(qid)
        for side in graded:
            per[mp["map"][qid][side]][qid] = s[side]
    sel = [v["grade"] for lab in labels for v in per[lab].values()]   # 选中的回复，每份一条

    done = len(qs) - len(unfinished)
    out = [f"# 群聊盲测结果 {a.date}", "",
           f"测试集 30 道真题，{' 和 '.join(name[l] for l in labels)} 各答一遍，思考 {runs[labels[0]]['effort']}，"
           f"提示词 md5 `{runs[labels[0]].get('soul_md5')}`（skill 仓库 {runs[labels[0]].get('skill_head')}）。"
           f"A、B 按固定种子 {mp['seed']} 打乱，对应关系在 `盲测/对应.json`，打分时页面上看不到。用户在 `打分.html` 上打的分在 `打分.json`。",
           f"汇总时间 {bj('%Y-%m-%d %H:%M')}（北京时间），由 `summarize.py` 生成。", ""]
    # 主口径：选中的回复
    n = len(sel)
    ok, fix, bad = (sum(1 for x in sel if x == k) for k in GRADES)
    p1, p2 = bool(n) and bad / n <= 0.05, bool(n) and ok / n >= 0.70
    out += ["## 结论", "",
            f"**{'过了' if p1 and p2 else '第一轮没过'}（选中的回复能直接发 {100 * ok / n:.0f}%）**" + ("" if p1 and p2 else "，这 30 道并入训练集（决策第 62、69 条）。"), "",
            "- 用户一般只给两份里较好的那份打档，所以按「选中的回复」算：每道题打了档的那份各算一份"
            f"（{len(both)} 道两份都打了，两份都算）。{done} 道打了，{len(unfinished)} 道一份都没打：{'、'.join(unfinished) or '无'}，不补。",
            "- 通过标准（第 53 条）：每 20 条答错不超过 1 条（答错率 ≤ 5%），能直接发的至少 70%。", "",
            "| 口径 | 份数 | 能直接发 | 要小改 | 答错了 | 答错率 ≤ 5% | 能直接发 ≥ 70% | 过没过 |", "|---|---|---|---|---|---|---|---|",
            f"| 选中的回复 | {n} | {ratio(ok, n)} | {ratio(fix, n)} | {ratio(bad, n)} | {'是' if p1 else '否'} | {'是' if p2 else '否'} | "
            f"{'**过**' if p1 and p2 else '没过'} |", ""]
    out += ["按模型分开：每行是这个模型的回复被选中、打了档的份数和档次。两个模型被选中的题不一样，不能当同题对比。", "",
            "| 模型 | 被选中 | 能直接发 | 要小改 | 答错了 |", "|---|---|---|---|---|"]
    for lab in labels:
        g = [v["grade"] for v in per[lab].values()]
        n = len(g)
        ok, fix, bad = (sum(1 for x in g if x == k) for k in GRADES)
        out.append(f"| {name[lab]} | {n} | {ratio(ok, n)} | {ratio(fix, n)} | {ratio(bad, n)} |")
    out.append("")
    if both:
        out += ["两份都打了档的题：" + "；".join(
            f"{qid}（" + "，".join(f"{name[lab]} {per[lab][qid]['grade']}" for lab in labels) + "）" for qid in both) + "。", ""]

    # 分类别
    intents = sorted({q["intent"] for q in qs.values()})
    out += ["## 分类别", "", "选中的回复一栏是 能直接发 / 要小改 / 答错了；后两栏是这一类里各模型被选中几份。", "",
            "| 类别 | 题数 | 打了的题 | 选中的回复 | " + " | ".join(f"{name[l]} 被选中" for l in labels) + " |",
            "|---|---|---|---|" + "---|" * len(labels)]
    for it in intents:
        ids = [qid for qid in qs if qs[qid]["intent"] == it]
        g = [per[lab][qid]["grade"] for lab in labels for qid in ids if qid in per[lab]]
        cells = [str(sum(1 for qid in ids if qid in per[lab])) for lab in labels]
        out.append(f"| {it} | {len(ids)} | {sum(1 for qid in ids if qid not in unfinished)} | "
                   + " / ".join(str(sum(1 for x in g if x == k)) for k in GRADES) + " | " + " | ".join(cells) + " |")
    out.append("")

    # token、用时、费用（30 道全算，不管打没打）
    out += ["## token、用时、费用", "",
            "30 道全算（和打没打分无关）。用时口径同 `stats.py`：文字是插件能发第 1 条的时刻，整段是模型写完加 Mac 渲染卡片；"
            "超 4 分钟按第 50 条只发文字，超 5 分钟超过总上限。费用是 claude -p 报的标价，中转站实际扣的另算。", "",
            "| 模型 | 输入 token 平均 | 输出 token 平均 | 其中思考 | 文字用时 中位 / p90 / 最长 s | 整段用时 中位 / p90 / 最长 s | 超 4 分钟 | 超 5 分钟 | 文字就超 5 分钟 | 出卡片 | 格式不对 | 图编成 | 费用平均（美元/题） |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for lab in labels:
        ts = [t for m in metas[lab].values() for t in m["turns"]]
        ok_t = [t for t in ts if not t.get("error")]
        tx = [t["text_s"] for t in ok_t]
        tt = [t["total_s"] for t in ok_t]
        figs = sum(t["render"]["figs"] for t in ok_t)
        out.append(f"| {name[lab]} | {round(statistics.mean(t['in'] for t in ok_t))} | {round(statistics.mean(t['out'] for t in ok_t))} | "
                   f"{round(statistics.mean((t.get('thinking') or 0) for t in ok_t))} | {pct(tx, .5)} / {pct(tx, .9)} / {max(tx)} | "
                   f"{pct(tt, .5)} / {pct(tt, .9)} / {max(tt)} | {sum(t['over_4min'] for t in ok_t)} | {sum(t['over_5min'] for t in ok_t)} | "
                   f"{sum(t['text_over_5min'] for t in ok_t)} | {sum(1 for t in ok_t if t['render']['has_card'])} | "
                   f"{sum(1 for t in ok_t if not t['render']['format_ok'])} | {sum(t['render']['figs_ok'] for t in ok_t)}/{figs} | "
                   f"{statistics.mean((t.get('cost_usd') or 0) for t in ok_t):.3f} |")
        if len(ok_t) < len(ts):
            out.append(f"| {name[lab]} 没跑完 | {len(ts) - len(ok_t)} 道 |" + " |" * 11)
    out.append("")

    # 看错图
    out += ["## 看错图的题", ""]
    mis = []
    for qid in qs:
        hit = [name[lab] for lab in labels if (per[lab].get(qid) or {}).get("misread")]
        if hit:
            mis.append(f"- {qid}（{qs[qid]['intent']}，{len(qs[qid]['images'])} 张图）：{'、'.join(hit)}" + (f"。备注：{notes[qid]}" if qid in notes else ""))
    out += (mis or ["- 没有勾看错图的"]) + [""]
    out += ["第 51 条：看错图的如果多是印刷体、公式密的解析页，再考虑只对这类图加 MinerU（第二版）。", ""]

    # 逐题
    out += ["## 逐题", "", "| id | 类别 | " + " | ".join(name[l] for l in labels) + " | 备注 |", "|---|---|" + "---|" * len(labels) + "---|"]
    for qid in qs:
        cells = []
        for lab in labels:
            v = per[lab].get(qid)
            t = metas[lab][qid]["turns"][-1]
            tm = f"{t.get('total_s')} s"
            cells.append(f"{v['grade'] + ('，看错图' if v.get('misread') else '') if v else '没打'}（{tm}）")
        out.append(f"| {qid} | {qs[qid]['intent']} | " + " | ".join(cells) + f" | {'有，见下' if qid in notes else ''} |")
    out.append("")
    if notes:   # 批注可能有多行，放表外原样引
        out += ["## 用户批注", "", "原样引用 `打分.json` 里的 note（批注写在题上，不分 A、B；说的是哪一份要看批注本身和这道打了档的那份）。", ""]
        for qid, note in notes.items():
            out += [f"### {qid}（{qs[qid]['intent']}）", ""] + ["> " + l if l.strip() else ">" for l in note.strip().splitlines()] + [""]
    f = HERE / f"结果-{a.date}.md"
    f.write_text("\n".join(out), encoding="utf-8")
    print(f.name, f"打完 {done}/30")


if __name__ == "__main__":
    main()
