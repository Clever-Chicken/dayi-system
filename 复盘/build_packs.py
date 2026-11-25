"""复盘数据包：把 agent 参与过的线程、agent 会话原文、用户追加指令、手写基线整理成给分析员读的 md。

python3 -I 复盘/build_packs.py [--out 复盘/2026-11]
输出：
  packs/A-<线程id>.md   agent 参与的线程：学生原话 + 题图摘要、小呆实际发出（带来源标签）、匹配到的 agent 会话全文
  B-unused.md           agent 会话里没有一条被发出去的（可能整段弃用，也可能发在没导出的私聊）
  C-instructions.md     用户在 Claude / Hermes 会话里追加的指令，按会话排
  D-baseline.json       手写回复的统计基线；D-samples.md 手写回复样本
时间一律北京时间。
"""
import argparse, glob, json, os, random, re, sqlite3, statistics, sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
sys.path.insert(0, str(ROOT / "pipeline"))
import clean  # noqa: E402

BJ = timezone(timedelta(hours=8))
def bj(t): return datetime.fromtimestamp(t, BJ).strftime("%m-%d %H:%M:%S")
def ts_of(s): return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BJ).timestamp()


def claude_sessions():
    """8-char sid -> list of turns {t, role, text}; main chain only, tool results and skill bodies dropped."""
    out = {}
    meta = {}
    tsv = DATA / "raw/claude/dayi_sessions.tsv"
    if tsv.exists():
        lines = tsv.read_text(encoding="utf-8").splitlines()
        hdr = lines[0].split("\t")
        for l in lines[1:]:
            row = dict(zip(hdr, l.split("\t")))
            meta[row["session"][:8]] = row
    for f in sorted(glob.glob(str(DATA / "raw/claude/*/*.jsonl"))):
        sid = os.path.basename(f)[:8]
        if sid in out:
            continue
        turns, cwd = [], ""
        for line in open(f, encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            cwd = r.get("cwd") or cwd
            if r.get("isSidechain") or not r.get("timestamp"):
                continue
            t = datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")).timestamp()
            m = r.get("message") or {}
            c = m.get("content")
            if r.get("type") == "user":
                if isinstance(c, str):
                    turns.append({"t": t, "role": "user", "text": c})
                    continue
                if not isinstance(c, list) or any(x.get("type") == "tool_result" for x in c):
                    continue
                txt = [x["text"] for x in c if x.get("type") == "text"]
                if any(x.startswith("Base directory for this skill") for x in txt):
                    continue
                txt = [x for x in txt if not x.startswith("[Image: source")]
                n_img = sum(1 for x in c if x.get("type") == "image")
                if txt or n_img:
                    turns.append({"t": t, "role": "user", "text": ("[图×%d] " % n_img if n_img else "") + "\n".join(txt)})
            elif r.get("type") == "assistant":
                for x in c or []:
                    if isinstance(x, dict) and x.get("type") == "text" and x["text"].strip():
                        if turns and turns[-1]["role"] == "assistant" and t - turns[-1]["t"] < 600:
                            turns[-1]["text"] += "\n\n" + x["text"]
                        else:
                            turns.append({"t": t, "role": "assistant", "text": x["text"]})
        out[sid] = {"turns": turns, "cwd": cwd, "meta": meta.get(sid, {}), "src": "claude"}
    return out


def hermes_sessions():
    """'prof:sid' -> turns; every state.db copy merged by message id."""
    msgs = defaultdict(dict)
    for db in sorted(glob.glob(str(DATA / "raw/hermes/*/state.db")) + glob.glob(str(DATA / "raw/hermes/snap-*/*/state.db"))):
        prof = Path(db).parent.name
        try:
            con = sqlite3.connect(f"file:{db}?immutable=1", uri=True)
            for mid, sid, role, ts, content in con.execute(
                    "select id, session_id, role, timestamp, content from messages where role in ('user','assistant') and content <> ''"):
                msgs[f"{prof}:{sid}"][mid] = {"t": ts, "role": role, "text": content}
            con.close()
        except sqlite3.Error:
            continue
    out = {}
    for k, d in msgs.items():
        turns = [d[m] for m in sorted(d)]
        out[k] = {"turns": turns, "cwd": "", "meta": {}, "src": "hermes"}
    return out


def render_session(key, s, clip=None):
    L = [f"### 会话 {key}（{s['src']}{'，' + s['meta'].get('note', '') if s['meta'].get('note') else ''}）", ""]
    for tn in s["turns"]:
        txt = tn["text"]
        if clip and len(txt) > clip:
            txt = txt[:clip] + "…（截断）"
        L += [f"[{bj(tn['t'])}] {'用户→agent' if tn['role'] == 'user' else 'agent'}：", "```text", txt.strip(), "```", ""]
    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "复盘/2026-11"))
    a = ap.parse_args()
    out = Path(a.out); (out / "packs").mkdir(parents=True, exist_ok=True)
    rows = [json.loads(l) for l in open(DATA / "threads.jsonl", encoding="utf-8")]
    cs, hs = claude_sessions(), hermes_sessions()
    allsess = {**cs, **hs}

    # --- A: threads with agent-sourced replies
    used = defaultdict(list)
    index = []
    for r in rows:
        labs = {x["msg_id"]: x for x in r["xiaodai_replies"]}
        ag = [x for x in r["xiaodai_replies"] if (x.get("label") or "").startswith(("agent", "疑似"))]
        if not ag:
            continue
        sess = []
        for x in ag:
            m = x.get("match")
            if m:
                used[m["session"]].append(r["id"])
                if m["session"] not in sess:
                    sess.append(m["session"])
        cnt = defaultdict(int)
        for x in ag:
            cnt[x["label"]] += 1
        index.append((r["id"], dict(cnt), r["end_signal"], sess))
        L = [f"# 线程 {r['id']}（{r['chat']}，{r['start']} → {r['end']}）", "",
             f"知识点：{'、'.join(r['topics'])}；结尾信号：{r['end_signal']}；主答：{r['main_role']}", "",
             "## QQ 里的对话（小呆的每条后面标来源）", ""]
        imgs = {i["path"]: i for i in r["images"]}
        for m in r["messages"]:
            tag = ""
            if m["role"] == "小呆":
                x = labs.get(m["id"], {})
                tag = f"  〔{x.get('label') or '无标签'}"
                if x.get("sim") is not None:
                    tag += f" sim={x['sim']}"
                if x.get("match"):
                    tag += f" ← {x['match']['src']} {x['match']['session']} {x['match']['time']}"
                tag += "〕"
            L.append(f"[{m['time'][5:]}] {m['name']}（{m['role']}）：{m['text']}{tag}")
            for p in m.get("images") or []:
                i = imgs.get(p)
                if i:
                    L.append(f"    [图 {i['status']}] {(i.get('text') or i.get('summary') or '')[:400]}")
        L += ["", "## 匹配到的 agent 会话全文", ""]
        for k in sess:
            if k in allsess:
                L += render_session(k, allsess[k])
            else:
                L += [f"（会话 {k} 不在 raw 里）", ""]
        (out / "packs" / f"A-{r['id']}.md").write_text("\n".join(L), encoding="utf-8")

    # --- B: agent sessions none of whose output was sent (in the exported chats)
    xd = []  # (t, thread id, text) of every 小呆 message
    for r in rows:
        for m in r["messages"]:
            if m["role"] == "小呆":
                xd.append((ts_of(m["time"]), r["id"], m["text"]))
    xd.sort()
    B = ["# 没被用上的 agent 会话", "",
         "这些会话没有任何一段和 QQ 导出里小呆的消息对上（相似度 < 0.5）。可能是整段弃用，也可能是发在了没导出的私聊里（私聊 719 在 10-30 之后、11 月其他私聊都缺）。", ""]
    for k, s in sorted(allsess.items(), key=lambda kv: kv[1]["turns"][0]["t"] if kv[1]["turns"] else 0):
        if not s["turns"] or k in used:
            continue
        if s["src"] == "claude":
            if not s["cwd"].endswith("日常对话/答疑") or (s["meta"].get("note") or "").startswith("skill test"):
                continue
        t0, t1 = s["turns"][0]["t"], s["turns"][-1]["t"]
        if s["src"] == "claude" and t0 >= datetime(2026, 11, 24, 17, 30, tzinfo=timezone.utc).timestamp():
            continue  # after the merge: regression / current-prompt sessions, not in this round's data
        near = [x for x in xd if t0 - 600 <= x[0] <= t1 + 1800]
        B += render_session(k, s, clip=1500)
        B += ["小呆同时段在导出里发的消息（会话开始前 10 分钟到结束后 30 分钟）：", ""]
        B += [f"- [{bj(t)}] {tid}：{txt[:200]}" for t, tid, txt in near] or ["- 无"]
        B += ["", "---", ""]
    (out / "B-unused.md").write_text("\n".join(B), encoding="utf-8")

    # --- C: what the user typed to the agents
    C = ["# 用户追加给 agent 的指令", "",
         "每个会话列出用户的每一轮输入（第一轮通常是学生原话 + 图），以及上一轮 agent 复制段的开头，方便看用户在纠正什么。fork/改 prompt 重发的会话在标题里注明。", ""]
    for k, s in sorted(allsess.items(), key=lambda kv: kv[1]["turns"][0]["t"] if kv[1]["turns"] else 0):
        if not s["turns"]:
            continue
        if s["src"] == "claude" and (not s["cwd"].endswith("日常对话/答疑") or (s["meta"].get("note") or "").startswith("skill test")):
            continue
        ut = [tn for tn in s["turns"] if tn["role"] == "user"]
        if s["src"] == "claude" and s["turns"][0]["t"] >= datetime(2026, 11, 24, 17, 30, tzinfo=timezone.utc).timestamp():
            continue
        C += [f"## {k}（{s['src']}{'，' + s['meta'].get('note') if s['meta'].get('note') else ''}，{len(ut)} 轮）", ""]
        prev = ""
        for tn in s["turns"]:
            if tn["role"] == "assistant":
                prev = tn["text"]
                continue
            txt = tn["text"]
            if len(txt) > 600:
                txt = txt[:600] + "…"
            if prev:
                cp = re.split(r"复制给学生[:：]?|—— 复制给学生 ——", prev)
                C += [f"上一轮 agent 复制段开头：{(cp[-1] if len(cp) > 1 else prev).strip()[:160]!r}"]
            C += [f"[{bj(tn['t'])}] 用户：", "```text", txt.strip(), "```", ""]
    (out / "C-instructions.md").write_text("\n".join(C), encoding="utf-8")

    # --- D: hand-written baseline vs what agents produced
    hand, agent_sent = [], []
    for r in rows:
        labs = {x["msg_id"]: x.get("label") for x in r["xiaodai_replies"]}
        for m in r["messages"]:
            if m["role"] != "小呆" or not r["subject"]:
                continue
            txt = re.sub(r"\[图片\]|\[表情\]", "", m["text"] or "").strip()
            if not txt:
                continue
            (hand if labs.get(m["id"]) == "手写" else agent_sent if (labs.get(m["id"]) or "").startswith("agent") else []).append((r["id"], txt))
    # one "reply" = a thread's consecutive 小呆 messages until someone else speaks
    bursts = []
    for r in rows:
        if not r["subject"]:
            continue
        cur = []
        for m in r["messages"]:
            if m["role"] == "小呆":
                cur.append(m)
            elif cur:
                bursts.append((r["id"], cur)); cur = []
        if cur:
            bursts.append((r["id"], cur))
    def nchar(s): return len(re.sub(r"\s", "", s))
    def stats(xs):
        if not xs:
            return {}
        xs = sorted(xs)
        return {"n": len(xs), "p25": xs[len(xs) // 4], "median": statistics.median(xs), "p75": xs[3 * len(xs) // 4], "p90": xs[int(.9 * len(xs))], "max": xs[-1]}
    MATH = clean.MATH_CHARS
    hb = [b for b in bursts if all(m["text"] for m in b[1])]
    D = {
        "手写单条消息字数": stats([nchar(t) for _, t in hand]),
        "agent 来源单条消息字数": stats([nchar(t) for _, t in agent_sent]),
        "一次回复（连续几条）条数": stats([len(b[1]) for b in hb]),
        "一次回复总字数": stats([sum(nchar(m["text"]) for m in b[1]) for b in hb]),
        "手写含公式符号的比例": round(sum(1 for _, t in hand if any(c in MATH for c in t)) / max(1, len(hand)), 3),
        "手写开头前 2 字 top20": sorted(((k, v) for k, v in __import__("collections").Counter(re.sub(r"^@\S+\s*", "", t)[:2] for _, t in hand).items()), key=lambda kv: -kv[1])[:20],
        "手写结尾字符 top10": sorted(((k, v) for k, v in __import__("collections").Counter(t[-1] for _, t in hand if t).items()), key=lambda kv: -kv[1])[:10],
        "手写里的标点": {p: sum(t.count(p) for _, t in hand) for p in "，。？！：；、,.?!~～()（）“”「」—…"},
    }
    (out / "D-baseline.json").write_text(json.dumps(D, ensure_ascii=False, indent=1), encoding="utf-8")
    random.seed(7)
    samp = random.sample([b for b in hb if sum(nchar(m["text"]) for m in b[1]) >= 15], 80)
    S = ["# 手写回复样本（80 段，随机，种子 7；每段是一次连续回复）", ""]
    for tid, b in samp:
        S += [f"## {tid}", ""] + [f"- {m['text']}" for m in b] + [""]
    (out / "D-samples.md").write_text("\n".join(S), encoding="utf-8")

    (out / "packs" / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=0), encoding="utf-8")
    print(json.dumps({"threads": len(index), "sessions_claude": len(cs), "sessions_hermes": len(hs),
                      "unused_listed": sum(1 for l in B if l.startswith('### 会话')),
                      "instr_sessions": sum(1 for l in C if l.startswith('## ')), "hand": len(hand), "agent_sent": len(agent_sent)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
