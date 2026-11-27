"""会话 6、7、8 的本地图集：改版前后并排，给用户看（决策第 67、81、98 条）。

    python3 -I 群聊/回放/make_gallery.py [--train train-s6b] [--test test-s6b]   → 群聊/回放/图集-会话6.html
    python3 -I 群聊/回放/make_gallery.py --train train-s7 --test test-s7         → 群聊/回放/图集-会话7.html（改前 = s6b）

会话 7 起：--train 是 train-s7 时，页名、标题按「会话7」，改前那栏换成会话 6 图集那一轮（--before s6b，即 train-s6b、test-s6b），
每题一份；也可以用 --name、--before 自己指定。不给 --before 时照会话 6 的口径（下面这段）。
会话 8：--train train-s8 --test test-s8 → 图集-会话8.html，改前 = s7。新一轮只重跑了一部分题时（run.json 的 ids），
页面只放这些题，按 compare.py 的 FOCUS（决策第 98 条「看什么」）分组排，标题旁写这题看什么；改前那栏加整段用时。
会话 8 第二轮：--train train-s9 --test test-s9 → 图集-会话8-s9.html，改前 = s8。标题旁的旗子改成超 5 分钟、超 6 分钟（第 104 条）。

每道题一行：学生原话和题图；改前的回复（测试集取用户打了档的那份，没打的两份都放；训练集取 3931c6dc 那一轮 train-s3a、train-s3b）；
改后的文字和卡片、用时、机检问题。用户批注过的题排前面，然后是旧测试集其余的题，最后是训练集。
页面里有学生照片、昵称和原话，只在本机看：用 serve_gallery.py 在 127.0.0.1 打开，不传任何外部网站。
图片都用相对仓库根目录的路径，页面不内联图片，也不连外网。
"""
import argparse, html, json, re, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "群聊/题集/机检"))
import machine_check as mc  # noqa: E402

BEFORE_TRAIN = ("train-s3a", "train-s3b")   # 3931c6dc 定稿那一轮，40 道分两批跑的
SESSIONS = {"train-s6b": ("会话6", None), "train-s7": ("会话7", "s6b"), "train-s8": ("会话8", "s7"),
            "train-s9": ("会话8-s9", "s8")}   # --train → (页名, 改前那一轮)
BEFORE_NOTE = {"s6b": "会话 6 图集那一轮", "s7": "会话 7 图集那一轮", "s8": "会话 8 图集那一轮"}
sys.path.insert(0, str(HERE))
from compare import FOCUS  # noqa: E402


def load_sets():
    qs = {}
    for name in ("test", "train"):
        for l in open(ROOT / f"群聊/题集/{name}.jsonl", encoding="utf-8"):
            q = json.loads(l)
            qs[q["id"]] = q
    return qs


def meta(label, qid):
    f = HERE / "runs" / label / qid / "meta.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def turn_view(label, qid, i, t):
    """一轮回复：第 1 条文字、卡片路径（相对仓库根）、用时、渲染结果。"""
    d = HERE / "runs" / label / qid / f"t{i}"
    text_f = d / "render" / "text.txt"
    reply_f = d / "reply.txt"
    card = d / "render" / "card.png"
    return {"label": label, "text": text_f.read_text(encoding="utf-8") if text_f.exists() else "",
            "reply": reply_f.read_text(encoding="utf-8") if reply_f.exists() else "",
            "card": str(card.relative_to(ROOT)) if card.exists() else None,
            "text_s": t.get("text_s"), "total_s": t.get("total_s"), "render": t.get("render") or {},
            "error": t.get("error"), "cost": t.get("cost_usd")}


def esc(s):
    return html.escape(s or "")


def img(path, cls="q"):
    return f'<a href="/{esc(path)}" target="_blank"><img class="{cls}" loading="lazy" src="/{esc(path)}" alt=""></a>'


def reply_html(v, head):
    r = v["render"]
    bits = [f'<div class="rh">{head}</div>']
    if v.get("error"):
        bits.append(f'<div class="bad">没跑完：{esc(v["error"])}</div>')
    bits.append(f'<pre class="t1">{esc(v["text"])}</pre>')
    if v["card"]:
        bits.append(img(v["card"], "card"))
    elif r.get("has_card"):
        bits.append('<div class="bad">卡片没渲染出来</div>')
    else:
        bits.append('<div class="muted">没有卡片（只发文字）</div>')
    return "".join(bits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", default="train-s6b")
    ap.add_argument("--test", default="test-s6b")
    ap.add_argument("--name", help="页名里的会话名，比如 会话7；默认按 --train 查 SESSIONS")
    ap.add_argument("--before", help="改前那一栏用哪一轮（轮名，比如 s6b → train-s6b、test-s6b）；默认按 --train 查 SESSIONS")
    a = ap.parse_args()
    name0, before0 = SESSIONS.get(a.train, (a.train.split("-", 1)[-1], None))
    a.name = a.name or name0
    a.before = a.before or before0
    out_file = HERE / f"图集-{a.name}.html"
    mech_dir = Path(tempfile.mkdtemp(prefix=f"gallery-{a.name}-mech-"))
    qs = load_sets()
    scores = json.loads((HERE / "打分.json").read_text(encoding="utf-8"))["scores"]
    mp = json.loads((HERE / "盲测/对应.json").read_text(encoding="utf-8"))["map"]
    model_of = {lab: json.loads((HERE / "runs" / lab / "run.json").read_text(encoding="utf-8"))["model"].replace("claude-", "")
                for lab in ("test-sonnet", "test-opus")}

    test_ids = [q for q in qs if q.startswith("test-")]
    train_ids = [q for q in qs if not q.startswith("test-")]
    noted = [q for q in test_ids if (scores.get(q) or {}).get("note")]
    order = noted + [q for q in test_ids if q not in noted] + train_ids
    focus_of = {}
    ran = set()
    for lab in (a.train, a.test):
        f = HERE / "runs" / lab / "run.json"
        if f.exists():
            ran |= set(json.loads(f.read_text(encoding="utf-8"))["ids"])
    if ran and len(ran) < len(qs):   # 只重跑了一部分：只放这些题，按「看什么」分组
        focus_of = {x: what for what, ids in FOCUS.items() for x in ids}
        order = [x for ids in FOCUS.values() for x in ids if x in ran] + sorted(ran - set(focus_of))

    rows, stats = [], {"n": 0, "turns": 0, "over4": [], "over5": [], "bad_parse": [], "cards": 0, "text_only": 0,
                       "total": [], "text": [], "cost": 0.0, "mech": 0, "missing": [], "figs": 0, "fig_turns": 0, "over6": []}
    for qid in order:
        q = qs[qid]
        label = a.test if qid.startswith("test-") else a.train
        m_after = meta(label, qid)
        # 改前
        befores = []
        if a.before:
            lab = f"{'test' if qid.startswith('test-') else 'train'}-{a.before}"
            mb = meta(lab, qid)
            if mb:
                befores += [(f"改前 · sonnet-5-5 · {lab}（{BEFORE_NOTE.get(a.before, a.before)}）· 第 {i} 轮 · 整段 {t.get('total_s')} 秒",
                             turn_view(lab, qid, i, t)) for i, t in enumerate(mb["turns"], 1)]
        elif qid.startswith("test-"):
            sc = scores.get(qid) or {}
            sides = [s for s in "AB" if (sc.get(s) or {}).get("grade")] or ["A", "B"]
            for side in sides:
                lab = mp[qid][side]
                mb = meta(lab, qid)
                g = (sc.get(side) or {}).get("grade")
                head = f"改前 · {model_of[lab]} · " + (f"用户选中，打了「{g}」" if g else "用户没打分")
                befores += [(head, turn_view(lab, qid, i, t)) for i, t in enumerate(mb["turns"], 1)]
        else:
            for lab in BEFORE_TRAIN:
                mb = meta(lab, qid)
                if mb:
                    befores += [(f"改前 · sonnet-5-5 · 3931c6dc（{lab}）· 第 {i} 轮", turn_view(lab, qid, i, t))
                                for i, t in enumerate(mb["turns"], 1)]
                    break
        # 改后
        afters = []
        if m_after:
            stats["n"] += 1
            ins, outs = [], []
            for i, (t, turn) in enumerate(zip(m_after["turns"], q["turns"]["group"]), 1):
                v = turn_view(label, qid, i, t)
                afters.append(v)
                ins.append(("（引用了你上一条回复）\n" if turn.get("quote") == "prev" else "") + (turn["text"] or "（只有图）"))
                outs.append((t.get("model_s", 0), t.get("in", 0), t.get("out", 0), v["reply"]))
            try:
                mech = mc.check(q, ins, outs, mech_dir)
            except Exception as exc:   # noqa: BLE001
                mech = [{"problems": [f"机检出错：{exc}"]}] * len(afters)
            for i, (v, mrow) in enumerate(zip(afters, mech), 1):
                v["mech"] = mrow["problems"]
                stats["turns"] += 1
                stats["mech"] += len(v["mech"])
                if v.get("error"):
                    stats["bad_parse"].append(f"{qid} 第 {i} 轮没跑完")
                    continue
                stats["total"].append(v["total_s"])
                stats["text"].append(v["text_s"])
                stats["cost"] += v.get("cost") or 0
                stats["cards" if v["render"].get("has_card") else "text_only"] += 1
                stats["figs"] += v["render"].get("figs") or 0
                stats["fig_turns"] += 1 if v["render"].get("figs") else 0
                if v["total_s"] > 240:
                    stats["over4"].append(f"{qid} 第 {i} 轮 {v['total_s']} 秒")
                if v["total_s"] > 300:
                    stats["over5"].append(qid)
                if v["total_s"] > 360:
                    stats["over6"].append(qid)
                if not v["render"].get("format_ok") or v["render"].get("errors"):
                    stats["bad_parse"].append(f"{qid} 第 {i} 轮：{v['render'].get('repairs')} {v['render'].get('errors')}")
        else:
            stats["missing"].append(qid)

        # 一行
        turns_in = []
        for k, turn in enumerate(q["turns"]["group"], 1):
            pre = "（引用了上一条回复）" if turn.get("quote") == "prev" else ""
            turns_in.append(f'<div class="turn"><b>第 {k} 轮</b> {esc(pre)}<pre class="stu">{esc(turn["text"])}</pre>'
                            + "".join(img(p) for p in turn["images"]) + "</div>")
        senior = "\n".join(f"{r.get('role')} {r.get('time', '')}：{r.get('text', '')}" for r in q.get("senior_reply") or [])
        note = (scores.get(qid) or {}).get("note")
        flags = []
        for i, v in enumerate(afters, 1):
            if v.get("total_s") and v["total_s"] > 300:   # 第 104 条：超 5 分钟单列，超 6 分钟卡片作废
                flags.append(f'<span class="flag">第 {i} 轮超 {6 if v["total_s"] > 360 else 5} 分钟</span>')
        after_html = []
        for i, v in enumerate(afters, 1):
            r = v["render"]
            tm = f"文字 {v['text_s']} 秒 · 整段 {v['total_s']} 秒" + (f" · 卡片 {r.get('steps')} 步" if r.get("has_card") else "") \
                + (f" · 图 {r.get('figs_ok')}/{r.get('figs')}" if r.get("figs") else "")
            mech = "".join(f"<li>{esc(x)}</li>" for x in v.get("mech", []))
            after_html.append(reply_html(v, f"改后 · sonnet-5-5 · 第 {i} 轮 · {tm}")
                              + (f'<details class="mech"><summary>机检 {len(v["mech"])} 条</summary><ul>{mech}</ul></details>' if mech else
                                 '<div class="muted">机检 0 条</div>'))
        rows.append(f'''<section id="{esc(qid)}">
<h2>{esc(qid)} <span class="intent">{esc(q["intent"])}</span>{f' <span class="focus">看：{esc(focus_of[qid])}</span>' if qid in focus_of else ""} {"".join(flags)}<span class="muted"> {esc(q.get("title", ""))}</span></h2>
{(f'<details class="note"><summary><b>你的批注</b>（较长，点开看）</summary><pre>{esc(note)}</pre></details>' if len(note) > 200
   else f'<div class="note"><b>你的批注</b><pre>{esc(note)}</pre></div>') if note else ""}
<div class="grid">
<div class="col">{"".join(turns_in)}{f'<details><summary>学长当时的回答</summary><pre class="stu">{esc(senior)}</pre></details>' if senior else ""}</div>
<div class="col">{"".join(reply_html(v, h) for h, v in befores) or '<div class="muted">没有改前的回复</div>'}</div>
<div class="col">{"".join(after_html) or '<div class="bad">还没跑</div>'}</div>
</div></section>''')

    def pct(xs, p):
        xs = sorted(xs)
        if not xs:
            return "—"
        k = (len(xs) - 1) * p
        lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
        return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 1)

    toc = " ".join(f'<a href="#{q}">{q}</a>' for q in order)
    summary = f"""<ul>
<li>改后：{stats['n']} 道、{stats['turns']} 轮（训练集 {a.train}，旧测试集 {a.test}；Sonnet 5.5，xhigh）。出卡片 {stats['cards']} 轮，只发文字 {stats['text_only']} 轮；图 {stats['figs']} 张，在 {stats['fig_turns']} 轮里。</li>
<li>整段用时（秒）：中位 {pct(stats['total'], .5)}，p90 {pct(stats['total'], .9)}，最长 {max(stats['total'], default='—')}；文字用时中位 {pct(stats['text'], .5)}。</li>
<li>超 4 分钟：{'；'.join(stats['over4']) or '无'}。超 5 分钟：{'、'.join(stats['over5']) or '无'}。超 6 分钟：{'、'.join(stats['over6']) or '无'}。</li>
<li>解析不了或格式不对：{'；'.join(stats['bad_parse']) or '无'}。机检问题合计 {stats['mech']} 条（每题右栏可展开）。</li>
<li>标价费用合计 {stats['cost']:.2f} 美元。{('还没跑的：' + '、'.join(stats['missing'])) if stats['missing'] else ''}</li>
</ul>"""
    page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{a.name} 改版图集</title>
<style>
:root{{--ink:#3F3E5A;--sea:#8093B4;--cloud:#E4DFED;--coral:#E0525C;--bg:#faf9fc}}
body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,"PingFang SC",sans-serif}}
header{{padding:16px 20px;background:#fff;border-bottom:1px solid var(--cloud)}}
h1{{font-size:20px;margin:0 0 6px}} h2{{font-size:16px;margin:0 0 8px}}
.toc a{{margin-right:6px;font-size:12px;color:var(--sea)}}
section{{background:#fff;margin:14px 16px;padding:14px;border:1px solid var(--cloud);border-radius:10px}}
.grid{{display:grid;grid-template-columns:minmax(260px,1fr) 400px 400px;gap:14px;align-items:start}}
@media (max-width:1100px){{.grid{{grid-template-columns:1fr}}}}
.col{{min-width:0}}
pre{{white-space:pre-wrap;word-break:break-word;margin:4px 0;font:inherit}}
pre.t1{{background:#f3f1f8;border-radius:6px;padding:8px 10px;font-size:15px}}
pre.stu{{color:#555}}
img.q{{max-width:100%;max-height:420px;border:1px solid var(--cloud);border-radius:4px;margin:4px 4px 0 0}}
img.card{{width:375px;max-width:100%;border:1px solid var(--cloud);border-radius:6px;margin-top:6px}}
.rh{{font-size:12px;color:#fff;background:var(--sea);border-radius:4px;padding:2px 8px;display:inline-block;margin-top:8px}}
.col:nth-child(3) .rh{{background:var(--coral)}}
.intent{{font-size:12px;background:var(--cloud);border-radius:4px;padding:1px 6px;font-weight:400}}
.focus{{font-size:12px;background:#e8f0e0;border-radius:4px;padding:1px 6px;font-weight:400}}
.flag{{font-size:12px;background:var(--coral);color:#fff;border-radius:4px;padding:1px 6px;margin-left:6px;font-weight:400}}
.note{{background:#fff6e8;border:1px solid #f3d9a6;border-radius:6px;padding:6px 10px;margin-bottom:8px}}
.muted{{color:#999;font-size:12px}} .bad{{color:var(--coral)}}
details.mech{{font-size:12px;margin-top:4px}}
</style></head><body>
<header><h1>{a.name} 改版图集：改前 / 改后</h1>
<div class="muted">只在本机看（有学生照片和昵称）。左：学生原话和题图；中：{('改前的回复：' + a.before + '，' + BEFORE_NOTE.get(a.before, a.before) + '的那一份') if a.before else '改前的回复（测试集是你打了档的那份）'}；右：改后的第 1 条文字和卡片、用时、机检。你批注过的题排在最前。</div>
{summary}<div class="toc">{toc}</div></header>
{"".join(rows)}
</body></html>"""
    out_file.write_text(page, encoding="utf-8")
    print(out_file.name, stats["n"], "道", stats["turns"], "轮", "超4分钟", len(stats["over4"]), "解析问题", len(stats["bad_parse"]))


if __name__ == "__main__":
    main()
