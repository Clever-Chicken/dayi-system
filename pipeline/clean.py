#!/usr/bin/env python3
"""Rebuild the cleaned Q&A record from QQChatExporter HTML exports.

python3 -I clean.py [--exports DIR] [--start 2026-09-22] [--end YYYY-MM-DD] [--packs [--weeks 01,02]]

Steps (decision log 1-14 in ../决策记录.md):
  1. read every group_*.html / friend_*.html in EXPORTS (qce_extract), merge by message id
  2. roles by uin, noise removal, recall handling, repost detection
  3. rule-based thread skeleton per chat
  4. apply reviewed thread boundaries: data/review/week-XX.final.json (written by apply_review.py)
  5. source labels for every 小呆 message vs agent copy segments within +-30 min
  6. render data/days/YYYY-MM-DD.md (thread layer + full layer) and data/threads.jsonl,
     attaching MinerU results (merge_mineru.py)
--packs also writes data/review/week-XX.md + week-XX.keys.json for the reviewer subagents.
All times compared as epoch seconds; Beijing time only for display and day cuts.
State of the last run: days/.state.json (merge_mineru.py re-renders from it).
"""
import argparse
import difflib
import glob
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "data"
sys.path.insert(0, str(HERE))
import qce_extract as qce  # noqa: E402
import merge_mineru  # noqa: E402

BJ = timezone(timedelta(hours=8))
DAYS = DATA / "days"
REVIEW = DATA / "review"
STATE = DAYS / ".state.json"
THREAD_IDS = REVIEW / "thread_ids.json"   # frozen ids: first message id -> thread id; clean.py never writes it
DEFAULT_EXPORTS = "/Users/shaohongji/Documents/QQChatExporter/exports"

# --- people -----------------------------------------------------------------
XIAODAI = "1171910977"   # 小呆学长 / QQ 昵称 许昊龙 (the user)
UIN_ROLE = {
    XIAODAI: "小呆",
    "2380204563": "阿乐",
    "2970632927": "老师",   # 通信考研波哥
    "3224854579": "老师",   # 星星老师
    "3365378479": "老师",   # 27 考研波哥真题班 1 号 (staff account)
    "2952059243": "老师",   # chen27波哥冲刺班 (staff account)
}
SHORT_NAME = {XIAODAI: "小呆学长", "2380204563": "阿乐学长", "2970632927": "通信考研波哥", "3224854579": "星星老师"}
ANSWERERS = {"小呆", "阿乐", "老师"}

# --- text rules ---------------------------------------------------------------
Q_RE = re.compile(r"[?？]|吗|呢|么|咋|怎么|为什么|为啥|是不是|对不对|能不能|可不可以|可以吗|请问|求助|不懂|不明白|不理解|"
                  r"疑问|这题|这道|这一题|这步|哪里|哪个|如何|麻烦|看一下|帮我|有没有|是否|对吗|行吗|学长|老师|波哥")
ACK_RE = re.compile(r"^(好的?|好滴|嗯+|哦+|噢+|ok|okok|谢谢|多谢|感谢|明白|懂了|知道了|收到|了解|可以|对的?|是的|行|稳了|理解了|"
                    r"原来|soga|懂|好嘞|好吧|谢)", re.I)
NEWQ_RE = re.compile(r"这题|这道|这一题|这个题|还有一[题道个]|另外|再问|第[一二三四五六七八九十\d]+[题问]")
WAIT_RE = re.compile(r"稍等|等一下|等等|看一下|看看|写一下|想一下|找一下|算一下|我看下|晚点")
THANKS_RE = re.compile(r"谢|明白|懂了|理解了|知道了|清楚了|会了|收到|好的|ok", re.I)
AD_RE = re.compile(r"拼团|原价|限时活动|tuancode|团购|刷题小程序")
MAIL_RE = re.compile(r"讲义邮寄|邮寄地址|收货昵称")
FRIEND_GREET = re.compile(r"^我们已成功添加为好友|^我是.{0,30}$|^以上是打招呼的内容")
SYS_NOISE = re.compile(r"加入了群聊|邀请.*加入|精华消息|免打扰|^去处理$|戳了戳|临时会话|对方已接收文件|撤回了一条消息")
MATH_CHARS = set("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺⁽⁾ⁿᵗᵏ₀₁₂₃₄₅₆₇₈₉₊₋ₙₖωΩπ∞→∗≤≥≠≈∫Σδ′″½·⋅∑√θφτΣ")

FACE_IMG = re.compile(r'<img[^>]*class="face-emoji[^"]*"[^>]*?alt="([^"]*)"[^>]*>')

WIN_SAME_ASKER = 600        # 同一学生 10 分钟内连续提问
WIN_FOLLOWUP = 1800         # 没带新图、没说「这题/另一题」的追问
WIN_ACK = 2 * 3600
WIN_AT_ANSWERER = 6 * 3600
WIN_AT_PEER = 2 * 3600
WIN_ANSWER_OPEN = 3600
WIN_ANSWER_CONT = 300
WIN_RESEND = 600
WIN_AGENT = 1800             # 前后 30 分钟


def bj(t):
    return datetime.fromtimestamp(t, BJ)


def norm(s):
    s = re.sub(r"\s+", "", s or "")
    s = s.replace("，", ",").replace("。", ".").replace("：", ":").replace("；", ";").replace("（", "(").replace("）", ")")
    s = s.replace("−", "-").replace("“", "\"").replace("”", "\"").replace("「", "\"").replace("」", "\"")
    return s.lower()


def emoji_only(text):
    s = re.sub(r"\[[^\]\n]{1,8}\]|/[^\s/]{1,6}", "", text)
    s = re.sub(r"[\s\U0001F000-\U0001FAFF☀-➿️‍]", "", s)
    return s == ""


# --- 1. load ----------------------------------------------------------------
def load_exports(exports):
    files = sorted(glob.glob(str(Path(exports) / "group_*.html"))) + sorted(glob.glob(str(Path(exports) / "friend_*.html")))
    msgs, ranges, chats = {}, [], {}
    for path in files:
        manifest, raw = qce.load(path)
        base = os.path.basename(path)
        m = re.match(r"(group|friend)_(.+)_(\d+)_\d{8}_\d+\.html", base)
        kind, cname, cid = m.group(1), m.group(2), m.group(3)
        chat = f"{kind}:{cid}"
        chats[chat] = ("群聊 " if kind == "group" else "私聊 ") + cname
        uin_by_uid = {}
        for snd in manifest.get("senders", []):
            mm = re.search(r"nk=(\d+)", snd.get("avatar") or "")
            if mm:
                uin_by_uid[snd["uid"]] = mm.group(1)
        tss = []
        for x in raw:
            x = dict(x)
            x["html"] = FACE_IMG.sub(lambda g: g.group(1) if g.group(1).startswith("[") else "[" + g.group(1).lstrip("/") + "]", x["html"])
            r = qce.parse(x, uin_by_uid)
            if r["id"] in msgs:
                continue
            r["uin"] = r.get("uin") or uin_by_uid.get(r["uid"])
            r["chat"] = chat
            r["t"] = r["ts"] / 1000
            r["export"] = base
            r["native_face_large"] = "native-face-large" in x["html"]
            msgs[r["id"]] = r
            tss.append(r["t"])
        if tss:
            ranges.append({"file": base, "chat": chat, "first": min(tss), "last": max(tss), "n": len(tss)})
    return msgs, ranges, chats


def role_of(r):
    if r.get("uin") in UIN_ROLE:
        return UIN_ROLE[r["uin"]]
    if re.search(r"波哥真题班|波哥冲刺班|讲义邮寄客服", r.get("name") or ""):
        return "老师"
    return "同学"


# --- 2. classify ------------------------------------------------------------
_STK = {}


def sticker_like(rel, exports):
    """gif, or max side < 200 px (same cut as mineru_all.py): QQ stickers sent as plain images"""
    if rel not in _STK:
        f = Path(exports) / rel
        if f.suffix.lower() == ".gif":
            _STK[rel] = True
        elif not f.exists():
            _STK[rel] = False
        else:
            try:
                from PIL import Image
                with Image.open(f) as im:
                    _STK[rel] = max(im.size) < 200
            except Exception:
                _STK[rel] = False
    return _STK[rel]


def broadcast(r):
    """announcements / file drops by answerers: never auto-attached to a thread"""
    t = r["text"] or ""
    return "@全体成员" in t or bool(r.get("card")) or (r["files"] and not re.sub(r"\[文件:[^\]]*\]|\s", "", t)) \
        or (r["role"] == "老师" and len(t) > 150 and not r.get("reply"))


def classify(msgs, exports):
    order = sorted(msgs.values(), key=lambda r: (r["t"], r["id"]))
    last_recall = {}
    for r in order:
        r["role"] = role_of(r)
        r["noise"] = None
        k = r["kind"]
        if k == "recall":
            if r["role"] in ("小呆", "阿乐"):
                r["noise"] = None
                r["recall_marker"] = True
                last_recall[r["uid"]] = r["t"]
            else:
                r["noise"] = "学生撤回提示"
            continue
        if k == "system":
            r["noise"] = "系统消息"
            continue
        text = r["text"] or ""
        card = r.get("card") or {}
        if r["chat"].startswith("friend") and FRIEND_GREET.search(text) and not r["images"]:
            r["noise"] = "系统消息"
        elif MAIL_RE.search(text) or MAIL_RE.search(card.get("title") or ""):
            r["noise"] = "讲义邮寄通知"
        elif "红包" in text and len(text) < 30 and r["role"] == "同学" and not r["images"]:
            r["noise"] = "红包"
        elif AD_RE.search(text) and r["role"] == "同学":
            r["noise"] = "广告"
        elif not r["images"] and not r["files"] and not r.get("card") and not r.get("forward") and not r.get("voice") \
                and not r.get("video") and emoji_only(text.replace("[表情]", "")):
            r["noise"] = "表情"
        if r["noise"] is None and r["images"] and not r["files"] and not r.get("card") \
                and emoji_only(text.replace("[表情]", "").replace("[图片]", "")) and all(sticker_like(p, exports) for p in r["images"]):
            r["noise"] = "表情"
        if r["noise"] is None and r["uid"] in last_recall and r["t"] - last_recall[r["uid"]] <= WIN_RESEND:
            r["resend"] = True
            del last_recall[r["uid"]]
    # reposts: a student pasting a long 小呆/阿乐 reply verbatim (decision 10)
    sh = lambda s, k=6: {s[i:i + k] for i in range(max(1, len(s) - k + 1))}
    pool = []
    for r in order:
        if r["noise"] or r["kind"] == "recall":
            continue
        n = norm(r["text"])
        if r["role"] in ("小呆", "阿乐") and len(n) >= 60:
            pool.append((r["t"], sh(n)))
        elif r["role"] == "同学" and len(n) >= 60:
            S = sh(n)
            for t0, A in reversed(pool):
                if r["t"] - t0 > 14 * 86400:
                    break
                if len(S & A) / len(S) >= 0.7:
                    r["repost"] = True
                    break


# --- 3. thread skeleton -----------------------------------------------------
def is_ack(text):
    t = (text or "").strip()
    return len(t) <= 15 and bool(ACK_RE.search(t)) and not re.search(r"[?？吗]", t)


def is_question(r):
    if r["images"] or r["files"]:
        return True
    t = r["text"] or ""
    if is_ack(t):
        return False
    return bool(Q_RE.search(t)) or len(norm(t)) >= 20


def build_threads(msgs):
    threads = []
    by_chat = defaultdict(list)
    for r in msgs.values():
        if r["noise"] is None and not r.get("recall_marker"):
            by_chat[r["chat"]].append(r)
    for chat, rs in by_chat.items():
        rs.sort(key=lambda r: (r["t"], r["id"]))
        names = {}
        mt = {}                      # msg id -> thread dict
        last_of_student = {}         # uid -> thread
        last_of_answerer = {}        # uid -> (t, thread)
        pending = {}                 # answerer uid -> (t, thread) after 稍等/我看一下
        open_threads = []

        def new_thread(first):
            th = {"chat": chat, "msgs": [], "asker_uid": first["uid"], "last_t": first["t"], "first_t": first["t"],
                  "last_asker_t": first["t"], "answered": False, "parts": set(), "last_uid": first["uid"]}
            threads.append(th)
            open_threads.append(th)
            return th

        def add(th, r):
            th["msgs"].append(r["id"])
            mt[r["id"]] = th
            th["last_t"] = max(th["last_t"], r["t"])
            th["last_uid"] = r["uid"]
            if r["role"] in ANSWERERS:
                th["parts"].add(r["uid"])
            if r["uid"] == th["asker_uid"]:
                th["last_asker_t"] = r["t"]
                if r["role"] == "同学":
                    last_of_student[r["uid"]] = th
            elif r["role"] in ANSWERERS or r["role"] == "同学":
                th["answered"] = True

        for r in rs:
            names[r["name"]] = r["uid"]
            role = r["role"]
            th = None
            # 1. reply
            rp = r.get("reply")
            if rp and rp.get("to"):
                if rp["to"] in mt:
                    th = mt[rp["to"]]
                elif rp["to"] in msgs:
                    q = msgs[rp["to"]]
                    if q["chat"] == chat and q["noise"] is None and q["role"] == "同学" and q["uid"] != r["uid"] \
                            and q["t"] <= r["t"]:
                        th = new_thread(q)
                        add(th, q)
            # 2. @
            if th is None and r.get("at"):
                for a in r["at"]:
                    a = a.lstrip("@").strip()
                    if re.search(r"小呆|阿乐|波哥|星星老师|许昊龙", a):
                        continue
                    uid = names.get(a) or next((u for n, u in names.items() if n and (n.startswith(a) or a.startswith(n))), None)
                    if uid and uid != r["uid"] and uid in last_of_student:
                        cand = last_of_student[uid]
                        win = WIN_AT_ANSWERER if role in ANSWERERS else WIN_AT_PEER
                        if r["t"] - cand["last_t"] <= win:
                            th = cand
                            break
            # 3. student
            if th is None and role == "同学":
                lt = last_of_student.get(r["uid"])
                if lt and (r["t"] - lt["last_asker_t"] <= WIN_SAME_ASKER
                           or (r["t"] - lt["last_t"] <= WIN_FOLLOWUP and not r["images"]
                               and not NEWQ_RE.search(r["text"] or ""))):   # 追问
                    th = lt
                elif is_question(r):
                    th = new_thread(r)
                elif lt and r["t"] - lt["last_t"] <= WIN_ACK and is_ack(r["text"]):
                    th = lt
            # 4. answerer without reply/@
            if th is None and role in ANSWERERS and not broadcast(r):
                la = last_of_answerer.get(r["uid"])
                pd = pending.get(r["uid"])
                win = WIN_ANSWER_OPEN if chat.startswith("group") else 12 * 3600   # 私聊只有一个提问人
                live = [t for t in open_threads if r["t"] - t["last_t"] <= win]
                # threads this answerer is in whose asker spoke last: they are waiting for him
                waiting = [t for t in live if r["uid"] in t["parts"] and t["last_uid"] == t["asker_uid"]]
                since = la[0] if la else 0
                fresh = [t for t in live if not t["answered"] and t["first_t"] > since]
                unans = [t for t in live if not t["answered"]]
                if la and r["t"] - la[0] <= 60:                       # multi-part answer
                    th = la[1]
                elif la and r["t"] - la[0] <= WIN_ANSWER_CONT and not fresh:
                    th = la[1]
                elif pd and r["t"] - pd[0] <= WIN_ANSWER_OPEN:         # after 稍等/我看一下
                    th = pd[1]
                elif fresh:                                            # a new question since he last spoke
                    th = max(fresh, key=lambda t: t["last_t"])
                elif waiting:                                          # his thread, asker spoke last
                    th = max(waiting, key=lambda t: t["last_asker_t"])
                elif la and r["t"] - la[0] <= WIN_ANSWER_CONT:
                    th = la[1]
                elif unans:
                    th = max(unans, key=lambda t: t["last_t"])
                elif live and (r["t"] - max(t["last_t"] for t in live) <= 900 or not chat.startswith("group")):
                    th = max(live, key=lambda t: t["last_t"])
            if th is not None:
                add(th, r)
                if role in ANSWERERS:
                    last_of_answerer[r["uid"]] = (r["t"], th)
                    if len(r["text"] or "") <= 20 and WAIT_RE.search(r["text"] or ""):
                        pending[r["uid"]] = (r["t"], th)
                    elif pending.get(r["uid"], (0, None))[1] is th and len(norm(r["text"])) >= 20:
                        pending.pop(r["uid"], None)
            open_threads[:] = [t for t in open_threads if r["t"] - t["last_t"] <= 12 * 3600]
    out = []
    for th in threads:
        if not th["msgs"]:
            continue
        ids = sorted(set(th["msgs"]), key=lambda i: (msgs[i]["t"], i))
        out.append({"chat": th["chat"], "msgs": ids})
    return out


# --- 4. reviewed boundaries -----------------------------------------------
def apply_finals(threads, msgs):
    finals = sorted(REVIEW.glob("week-*.final.json"))
    poor, topics_by_anchor, reposts = set(), {}, set()
    if not finals:
        return threads, poor
    reviewed, add = set(), []
    for f in finals:
        d = json.loads(f.read_text(encoding="utf-8"))
        reviewed |= set(d["reviewed_msgs"])
        poor |= set(d.get("poor_ocr", []))
        reposts |= set(d.get("reposts", []))
        for t in d["threads"]:
            ids = [i for i in t["msgs"] if i in msgs]
            if ids:
                add.append({"chat": msgs[ids[0]]["chat"], "msgs": sorted(ids, key=lambda i: (msgs[i]["t"], i)),
                            "topics": t.get("topics", []), "subject": t.get("subject"), "reviewed": True,
                            "review_note": t.get("note")})
    for i in reposts:
        if i in msgs:
            msgs[i]["repost"] = True
    keep = []
    for th in threads:
        ids = [i for i in th["msgs"] if i not in reviewed]
        if ids:
            keep.append({**th, "msgs": ids})
    return keep + add, poor


# --- 5. source labels --------------------------------------------------------
def load_agent_segments():
    segs = []
    excl = set()
    tsv = DATA / "raw/claude/dayi_sessions.tsv"
    if tsv.exists():
        lines = tsv.read_text(encoding="utf-8").splitlines()
        hdr = lines[0].split("\t")
        for line in lines[1:]:
            row = dict(zip(hdr, line.split("\t")))
            if (row.get("note") or "").startswith("skill test run"):
                excl.add(row["session"][:8])
    exf = ROOT / "回归测试/excluded_sessions.txt"
    if exf.exists():
        excl |= {l.strip()[:8] for l in exf.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")}
    cutoff = datetime(2026, 11, 24, 17, 30, tzinfo=timezone.utc).timestamp()
    seen = set()
    files = sorted(glob.glob(str(DATA / "raw/claude/*/*.jsonl")))
    for f in files:
        sid = os.path.basename(f)[:8]
        if sid in excl or sid in seen:
            continue
        seen.add(sid)
        first_t, cwds, blocks = None, set(), []
        for line in open(f, encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("cwd"):
                cwds.add(r["cwd"])
            ts = r.get("timestamp")
            if not ts:
                continue
            t = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
            first_t = t if first_t is None else min(first_t, t)
            if r.get("type") == "assistant" and not r.get("isSidechain"):
                for c in r.get("message", {}).get("content", []) or []:
                    if isinstance(c, dict) and c.get("type") == "text":
                        blocks.append((t, c["text"]))
        if first_t and first_t >= cutoff and any(c.endswith("日常对话/答疑") for c in cwds):
            continue
        for t, txt in blocks:
            for m in re.finditer(r"复制给学生[:：]?\s*\n+```[a-z]*\n(.*?)```", txt, re.S):
                segs.append({"t": t, "text": m.group(1).strip(), "src": "claude", "session": sid})
            # the explanation too: 小呆 sometimes pastes from it instead of the copy block
            body = re.sub(r"复制给学生[:：]?\s*\n+```[a-z]*\n.*?```", "", txt, flags=re.S)
            for para in re.split(r"\n\s*\n", body):
                if len(norm(para)) >= 8:
                    segs.append({"t": t, "text": para.strip(), "src": "claude-正文", "session": sid})
    # Hermes: every state.db copy (old snapshot + newer snap-*), merged by (profile, message id)
    hm = {}
    for db in sorted(glob.glob(str(DATA / "raw/hermes/*/state.db")) + glob.glob(str(DATA / "raw/hermes/snap-*/*/state.db"))):
        prof = Path(db).parent.name
        try:
            con = sqlite3.connect(f"file:{db}?immutable=1", uri=True)
            for mid, sid, ts, content in con.execute(
                    "select id, session_id, timestamp, content from messages where role='assistant' and content <> ''"):
                hm[(prof, mid)] = (sid, ts, content)
            con.close()
        except sqlite3.Error:
            continue
    for (prof, mid), (sid, ts, content) in hm.items():
        parts = re.split(r"^\s*—— 复制给学生 ——\s*$", content, flags=re.M)
        if len(parts) > 1:
            segs.append({"t": ts, "text": parts[-1].strip(), "src": "hermes", "session": f"{prof}:{sid}"})
        for para in re.split(r"\n\s*\n", parts[0]):
            if len(norm(para)) >= 8:
                segs.append({"t": ts, "text": para.strip(), "src": "hermes-正文", "session": f"{prof}:{sid}"})
    segs.sort(key=lambda s: s["t"])
    return segs


def coverage(a, b):
    """share of a's characters found, in order, in b (runs of >= 3 chars only, so stray
    common characters in a long paragraph do not count)"""
    if not a:
        return 0.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(x.size for x in sm.get_matching_blocks() if x.size >= 3) / len(a)


def label_sources(msgs, segs):
    import bisect
    ts = [s["t"] for s in segs]
    nseg = [norm(s["text"]) for s in segs]
    for r in msgs.values():
        if r["role"] != "小呆" or r["noise"] or r.get("recall_marker"):
            continue
        n = norm(re.sub(r"\[图片\]|\[表情\]|\[文件:[^\]]*\]", "", r["text"] or ""))
        if not n:
            continue
        lo, hi = bisect.bisect_left(ts, r["t"] - WIN_AGENT), bisect.bisect_right(ts, r["t"] + WIN_AGENT)
        best = {True: (0.0, None), False: (0.0, None)}      # True: copy segments, False: 正文
        for i in range(lo, hi):
            is_copy = not segs[i]["src"].endswith("正文")
            c = coverage(n, nseg[i])
            if c > best[is_copy][0]:
                best[is_copy] = (c, i)
        lab = {}
        if hi > lo:
            # decision 7: compare with copy segments first; the explanation only when that fails
            c, i = best[True] if best[True][0] >= 0.5 or best[False][0] < 0.5 else best[False]
            lab = {"basis": "相似度", "sim": round(c, 2), "candidates": hi - lo}
            if len(n) < 6:
                lab["label"] = "手写"
                lab["basis"] = "短句"
            elif c >= 0.9:
                lab["label"] = "agent原样"
            elif c >= 0.5:
                lab["label"] = "agent改过"
            else:
                lab["label"] = "手写"
            if c >= 0.5 and len(n) >= 6:
                s = segs[i]
                lab["match"] = {"src": s["src"], "session": s["session"], "time": bj(s["t"]).strftime("%m-%d %H:%M:%S")}
        else:
            k = sum(1 for ch in r["text"] if ch in MATH_CHARS)
            if len(n) >= 6 and k >= 3 and k / max(1, len(n)) >= 0.02:
                lab = {"label": "疑似agent", "basis": "公式符号", "math_chars": k}
            else:
                lab = {"label": "手写", "basis": "无对照" if len(n) >= 6 else "短句", "math_chars": k}
        r["source"] = lab


# --- thread attributes -------------------------------------------------------
def describe(th, msgs):
    rs = [msgs[i] for i in th["msgs"]]
    first = rs[0]
    asker = first["uid"]
    resp = [r for r in rs if r["uid"] != asker]
    ans = [r for r in resp if r["role"] in ANSWERERS]
    roles = []
    for r in resp:
        if r["role"] not in roles:
            roles.append(r["role"])
    main = ans[0]["role"] if ans else (resp[0]["role"] if resp else "无人回复")
    fr = (ans or resp or [None])[0]
    last = rs[-1]
    if not resp:
        end = "无人回复"
    elif last["uid"] == asker:
        end = "致谢/明白" if THANKS_RE.search(last["text"] or "") and len(last["text"] or "") <= 30 else "追问未答"
    elif last["role"] in ANSWERERS:
        end = "答后无回应"
    else:
        end = "同学收尾"
    imgs = []
    for r in rs:
        if r["uid"] == asker:
            imgs += r["images"]
    return {
        "asker": {"name": first["name"], "uin": first.get("uin"), "role": first["role"]},
        "roles": roles or ["无人回复"], "main_role": main,
        "first_reply_min": round((fr["t"] - first["t"]) / 60, 1) if fr else None,
        "first_reply_by": (fr and fr["role"]) or None,
        "end_signal": end,
        "control_group": main == "阿乐",
        "repost": bool(first.get("repost")),
        "asker_images": imgs,
    }


def number_threads(threads, msgs):
    """Threads holding a frozen anchor keep its id (after a merge the earliest anchor wins);
    the rest are numbered after the day's highest frozen id, so backfills never shift old ids."""
    threads.sort(key=lambda th: (msgs[th["msgs"][0]]["t"], th["msgs"][0]))
    frozen = json.loads(THREAD_IDS.read_text(encoding="utf-8")) if THREAD_IDS.exists() else {}
    cnt = Counter()
    for tid in frozen.values():
        day, n = tid.split("-")
        cnt[day] = max(cnt[day], int(n))
    for th in threads:
        old = next((frozen[i] for i in th["msgs"] if i in frozen), None)   # msgs are in time order
        if old:
            th["id"] = old
        else:
            day = bj(msgs[th["msgs"][0]]["t"]).strftime("%m%d")
            cnt[day] += 1
            th["id"] = f"{day}-{cnt[day]:02d}"
        for i in th["msgs"]:
            msgs[i]["thread"] = th["id"]


# --- state --------------------------------------------------------------------
def save_state(state):
    DAYS.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def load_state():
    return json.loads(STATE.read_text(encoding="utf-8"))


# --- 6. render ----------------------------------------------------------------
WD = "一二三四五六日"


def disp_name(r):
    return SHORT_NAME.get(r.get("uin")) or r["name"]


def esc_md(s):
    return s


# spans between export files whose group msgSeq was checked to be continuous (quiet nights, not gaps):
# 6592 (10-30 21:58) | 6593..6715 on 10-31 | 6716 (11-01 08:44)
VERIFIED = {"group:1098560946": [("2026-10-30 21:58", "2026-11-01 08:45")]}


def gaps_for(state):
    """holes between export ranges per chat, plus what to backfill"""
    out = defaultdict(list)
    by = defaultdict(list)
    for x in state["ranges"]:
        by[x["chat"]].append((x["first"], x["last"]))
    for chat, spans in VERIFIED.items():
        if chat in by:
            by[chat] += [tuple(datetime.strptime(x, "%Y-%m-%d %H:%M").replace(tzinfo=BJ).timestamp() for x in sp) for sp in spans]
    start = datetime.strptime(state["start"], "%Y-%m-%d").replace(tzinfo=BJ).timestamp()
    end = (datetime.strptime(state["end"], "%Y-%m-%d").replace(tzinfo=BJ) + timedelta(days=1)).timestamp()
    for chat, rr in by.items():
        rr.sort()
        cur = start
        for a, b in rr:
            if a - cur > 3600:
                out[chat].append((cur, a))
            cur = max(cur, b)
        if end - cur > 6 * 3600:
            out[chat].append((cur, end))
    return out


def fmt_hm(t):
    return bj(t).strftime("%m-%d %H:%M")


def render(state):
    msgs = state["msgs"]
    threads = state["threads"]
    exports = state["exports"]
    mu = merge_mineru.MinerU(exports)
    poor = set(state.get("poor_ocr", []))
    DAYS.mkdir(exist_ok=True)
    link = DAYS / "resources"
    if not link.exists() and not link.is_symlink():
        os.symlink(str(Path(exports) / "resources"), link)
    img_cache = {}

    def img(p):
        if p not in img_cache:
            img_cache[p] = mu.info(p)
            if img_cache[p].get("md5") in poor:
                img_cache[p]["poor_ocr"] = True
        return img_cache[p]

    th_by_id = {th["id"]: th for th in threads}
    desc = {th["id"]: describe(th, msgs) for th in threads}
    gaps = gaps_for(state)
    # threads.jsonl
    with open(DATA / "threads.jsonl", "w", encoding="utf-8") as fh:
        for th in threads:
            d = desc[th["id"]]
            rs = [msgs[i] for i in th["msgs"]]
            rec = {
                "id": th["id"], "chat": state["chats"][th["chat"]], "date": bj(rs[0]["t"]).strftime("%Y-%m-%d"),
                "start": bj(rs[0]["t"]).strftime("%Y-%m-%d %H:%M:%S"), "end": bj(rs[-1]["t"]).strftime("%Y-%m-%d %H:%M:%S"),
                "asker": d["asker"], "reply_roles": d["roles"], "main_role": d["main_role"],
                "first_reply_min": d["first_reply_min"], "end_signal": d["end_signal"],
                "control_group_阿乐": d["control_group"], "repost": d["repost"],
                "topics": th.get("topics", []), "subject": th.get("subject"), "reviewed": bool(th.get("reviewed")),
                "xiaodai_replies": [{"msg_id": r["id"], "time": r["time_bj"], **(r.get("source") or {})}
                                    for r in rs if r["role"] == "小呆" and not r.get("recall_marker")],
                "images": [{**img(p), "msg_id": r["id"]} for r in rs for p in r["images"]],
                "messages": [{"id": r["id"], "time": r["time_bj"], "name": disp_name(r), "role": r["role"],
                              "text": r["text"], "reply_to": (r.get("reply") or {}).get("to"),
                              "images": r["images"], "flags": [f for f in ("repost", "resend") if r.get(f)]} for r in rs],
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    # day files
    start = datetime.strptime(state["start"], "%Y-%m-%d")
    end = datetime.strptime(state["end"], "%Y-%m-%d")
    by_day = defaultdict(list)
    for r in msgs.values():
        by_day[bj(r["t"]).strftime("%Y-%m-%d")].append(r)
    th_by_day = defaultdict(list)
    for th in threads:
        th_by_day[bj(msgs[th["msgs"][0]]["t"]).strftime("%Y-%m-%d")].append(th)
    d = start
    written = 0
    while d <= end:
        ds = d.strftime("%Y-%m-%d")
        day0 = datetime.strptime(ds, "%Y-%m-%d").replace(tzinfo=BJ).timestamp()
        day1 = day0 + 86400
        rs = sorted(by_day.get(ds, []), key=lambda r: (r["chat"], r["t"], r["id"]))
        kept = [r for r in rs if r["noise"] is None]
        ths = th_by_day.get(ds, [])
        L = [f"# {ds} 周{WD[d.weekday()]} 答疑记录", ""]
        L.append("时间全部是北京时间。线程编号 `MMDD-NN` 按线程开始时间编，后来补导出的线程接着当天最后一个号往后编；线程层是摘要，原文在下面的全量层。")
        L.append("")
        notes = []
        for chat, gl in gaps.items():
            for a, b in gl:
                if a < day1 and b > day0:
                    notes.append(f"{state['chats'][chat]}：{fmt_hm(max(a, day0))} 到 {fmt_hm(min(b, day1))} 没有导出数据。")
        if notes:
            L.append("**数据缺口**：" + " ".join(notes))
            L.append("私聊 10-30 以后的记录不补（用户 2026-11-30 定）。群聊有缺口时，补导出后重跑 `python3 -I pipeline/clean.py`。")
            L.append("")
        cnt = Counter(desc[t["id"]]["main_role"] for t in ths if not desc[t["id"]]["repost"])
        nrep = sum(1 for t in ths if desc[t["id"]]["repost"])
        L.append(f"全量层 {len(kept)} 条（去噪 {len(rs) - len(kept)} 条）；线程 {len(ths)} 个："
                 + "、".join(f"{k} {v}" for k, v in sorted(cnt.items(), key=lambda kv: -kv[1]))
                 + (f"；转贴 {nrep}" if nrep else ""))
        L.append("")
        L.append("## 线程层")
        L.append("")
        if not ths:
            L.append("（无）")
            L.append("")
        for th in ths:
            dd = desc[th["id"]]
            trs = [msgs[i] for i in th["msgs"]]
            tags = []
            if dd["control_group"]:
                tags.append("对照组·阿乐")
            if dd["repost"]:
                tags.append("转贴")
            if th.get("subject") is False:
                tags.append("非学科")
            chat_tag = "" if th["chat"].startswith("group") else f"｜{state['chats'][th['chat']]}"
            frm = f"首次回复 {dd['first_reply_min']} 分钟" if dd["first_reply_min"] is not None else "无人回复"
            L.append(f"### {th['id']}｜{bj(trs[0]['t']).strftime('%H:%M')}｜{dd['asker']['name']}{chat_tag}"
                     + (f"｜{'、'.join(tags)}" if tags else ""))
            L.append("")
            L.append(f"- 回复人：{'、'.join(dd['roles'])}（主答 {dd['main_role']}）；{frm}；结尾：{dd['end_signal']}")
            L.append(f"- 消息 {len(trs)} 条，{bj(trs[0]['t']).strftime('%H:%M')}–{bj(trs[-1]['t']).strftime('%m-%d %H:%M' if bj(trs[-1]['t']).strftime('%Y-%m-%d') != ds else '%H:%M')}")
            if th.get("topics"):
                L.append(f"- 知识点：{'、'.join(th['topics'])}")
            q = next((r for r in trs if r["uid"] == trs[0]["uid"] and (r["text"] or "").strip() not in ("", "[图片]")), None)
            if q:
                qt = re.sub(r"\s+", " ", q["text"].replace("[图片]", "")).strip()
                L.append(f"- 提问：{qt[:120]}{'…' if len(qt) > 120 else ''}")
            for p in dd["asker_images"]:
                info = img(p)
                st = info["status"]
                extra = ""
                if st == "已解析":
                    extra = f"：{info['summary']}" + ("（识别差）" if info.get("poor_ocr") else "") + (f"（旋转 {info['rot']}°）" if info.get("rot") else "")
                elif st == "无文字" and info.get("poor_ocr"):
                    extra = "（识别差）"
                L.append(f"- 题图 [{Path(p).name[:12]}]({p})｜{st}{extra}")
            xs = [msgs[i].get("source", {}).get("label") for i in th["msgs"] if msgs[i]["role"] == "小呆" and msgs[i].get("source")]
            if xs:
                L.append(f"- 小呆回复来源：" + "、".join(f"{k} {v}" for k, v in Counter(xs).items()))
            L.append("")
        L.append("## 全量层")
        L.append("")
        cur_chat = None
        for r in rs:
            if r["noise"]:
                continue
            if r["chat"] != cur_chat:
                cur_chat = r["chat"]
                L.append(f"### {state['chats'][cur_chat]}")
                L.append("")
            hhmm = bj(r["t"]).strftime("%H:%M:%S")
            if r.get("recall_marker"):
                L.append(f"*{hhmm} {disp_name(r)} 撤回了一条消息*")
                L.append("")
                continue
            tags = []
            if r.get("thread"):
                tags.append(f"`{r['thread']}`")
            if r.get("resend"):
                tags.append("`撤回→重发`")
            if r.get("repost"):
                tags.append("`转贴`")
            if r.get("source"):
                tags.append(f"`{r['source']['label']}`")
            role = "" if r["role"] == "同学" else f"（{r['role']}）"
            L.append(f"**{hhmm} {disp_name(r)}**{role} " + " ".join(tags))
            rp = r.get("reply")
            if rp:
                q = msgs.get(rp.get("to"))
                qt = re.sub(r"\s+", " ", rp.get("text") or "") or ("[图片]" if rp.get("images") or (q and q["images"]) else "")
                when = bj(q["t"]).strftime("%m-%d %H:%M") if q else "?"
                L.append(f"> ↩ 回复 {disp_name(q) if q else rp.get('name')} {when}：{qt[:80]}{'…' if len(qt) > 80 else ''}")
                L.append("")
            body = r["text"] or ""
            imgs = list(r["images"])
            parts = body.split("[图片]")
            out = []
            for k, part in enumerate(parts):
                out.append(part)
                if k < len(parts) - 1:
                    p = imgs.pop(0) if imgs else None
                    if p:
                        info = img(p)
                        out.append(f"![]({p})" + ("（图缺失）" if info["status"] == "图缺失" else ""))
            for p in imgs:
                info = img(p)
                out.append(f"\n![]({p})" + ("（图缺失）" if info["status"] == "图缺失" else ""))
            text = "".join(out).strip()
            if r.get("card"):
                c = r["card"]
                text = f"[卡片] {c.get('title') or ''} {c.get('url') or ''}".rstrip()
            if r.get("forward"):
                text += "\n[合并转发] " + " / ".join(f"{x.get('sender') or ''}: {x.get('text') or ''}" for x in r["forward"])[:300]
            if r.get("voice"):
                text += "\n[语音]"
            L.append(text if text else "（空）")
            L.append("")
        (DAYS / f"{ds}.md").write_text("\n".join(L).rstrip() + "\n", encoding="utf-8")
        written += 1
        d += timedelta(days=1)
    return written


# --- review packs ---------------------------------------------------------
def week_of(t, start):
    s0 = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=BJ).timestamp()
    if bj(t).strftime("%Y-%m-%d") == "2026-11-24":
        return 9              # reviewed with week 09 (11-17 .. 11-24), so week 10 is 11-25 .. 11-30
    return int((t - s0) // (7 * 86400)) + 1


PACK_HEAD = """# 答疑线程复核包 week-{wk}（{d0} 到 {d1}，北京时间）

你是复核员，复核 QQ 答疑群（和私聊）这段时间的规则切分结果。只输出一个 JSON 文件 `{json_path}`，不改任何别的文件。
{part_note}

## 背景

- 群是考研「信号与系统」答疑群。答疑人：小呆学长（用户本人）、阿乐学长（和小呆隔天值班）、老师（通信考研波哥、星星老师和助教号）。其余都是同学。
- 线程 = 一个同学的一个问题，从提问到答完。规则切分的依据：引用回复、@、同一同学 10 分钟内连续发的消息、题图加紧随的文字；答疑人没有引用也没有 @ 的回复，挂到最近一个没人回的线程上。这一步会出错，你来修。
- 下面「消息流」按时间列出本周全部有效消息（已去掉表情、入群、学生撤回、广告、讲义邮寄通知）。每行开头 `m数字` 是消息键，`[线程号]` 是它当前所属的线程，`[-]` 表示不在任何线程里。`↩m数字` 表示引用了那条消息。图片写成 `{{i数字 文件类型 字数: MinerU 识别摘要}}`，`字数` 是 MinerU 识别出的字符数，摘要只给前 60 字。
- 超过 150 字的消息只给前 150 字，后面标 `…(共 N 字)`，答疑人的长回复也一样。判断边界不需要全文。

## 你要做的

1. **线程边界**。逐个线程看：
   - 一个线程里混了两个不相干的问题（同一同学隔了很久问新题，或两个同学的问题被并在一起）：拆开（split 或 move）。
   - 同一个问题被切成了两个线程（比如答疑人隔了几小时才回、没引用）：合并（merge）。
   - 答疑人的回复挂错了线程：move 到对的线程。
   - `[-]` 的消息其实是某个线程的提问、追问或回答：move 进去；是一个新问题：new。
   - 闲聊、通知、考试安排、作业链接这类不是学科问题的线程：不用删，在 threads 里标 `"subject": false`。学习规划、复习方法类问题也算 `"subject": false`。
   - 同学原样转贴学长以前的长回复：用 repost 标出那条消息。
2. **知识点**。给每个 `"subject": true` 的线程标 1–3 个知识点，用教材章节里的叫法，比如：零输入响应、零状态响应、冲激响应、卷积、傅里叶级数、傅里叶变换性质、抽样定理、调制解调、拉氏变换、拉氏反变换、系统函数、零极点与稳定性、信号流图与梅森公式、状态方程、z 变换、z 反变换、收敛域、离散系统频响、DFT、滤波器、电路 s 域模型、全通与最小相位系统。不确定的线程给一个最接近的就行。
3. **手写识别差**。题图是手写照片（学生自己写的步骤），而且 MinerU 摘要明显丢字、乱码、丢负号下标的，把图片键放进 `poor_ocr`。印刷题、截图不算。先看摘要和上下文判断（同学说「我这样写」「我的步骤」多半是手写）；拿不准的可以用 Read 打开图片文件看（路径见文末「图片路径」），每份包最多开 15 张。

## 输出格式

写到 `{json_path}`，严格 JSON：

```json
{{
  "week": "{wk}",
  "ops": [
    {{"op": "merge", "into": "0923-01", "from": ["0923-02"]}},
    {{"op": "split", "thread": "0923-03", "at": "m140"}},
    {{"op": "move", "msgs": ["m150", "m151"], "to": "0923-04"}},
    {{"op": "move", "msgs": ["m152"], "to": null}},
    {{"op": "new", "msgs": ["m160", "m161"]}},
    {{"op": "repost", "msgs": ["m170"]}}
  ],
  "threads": {{
    "0923-01": {{"subject": true, "topics": ["零输入响应"]}},
    "0923-03b": {{"subject": true, "topics": ["卷积"]}},
    "new-1": {{"subject": true, "topics": ["z 变换"]}},
    "0923-05": {{"subject": false, "topics": []}}
  }},
  "poor_ocr": ["i12"],
  "notes": "一两句话说明拿不准的地方，没有就空字符串"
}}
```

规则：
- ops 按顺序执行。`split` 把该线程里从 `at` 那条（含）往后的消息切成新线程，新线程键是原键加 `b`（再切一次是 `c`，依此类推）。`new` 产生的线程键依次是 `new-1`、`new-2`……。`move` 的 `to` 可以是已有线程、split 或 new 产生的键；`null` 表示移出线程。`merge` 之后 `from` 里的键不再存在。
- `threads` 必须覆盖执行完 ops 之后剩下的**每一个**线程（包括没改动的），每个都给 `subject` 和 `topics`。
- 没有要改的边界时 `ops` 写 `[]`。不要编造消息键或线程键。
- 只动本份包里出现的消息键和线程键。线程开始在别的份里的消息不在本份，不能 merge 或 move 过去；看到这种跨份的问题写进 `notes`。
- 写完自己检查：JSON 能被解析；threads 的键和执行 ops 之后的线程一一对应。

"""


PACK_LIMIT = 120_000      # chars per pack file; larger weeks are cut by day into a/b/c
PACK_TEXT_MAX = 150
PACK_IMG_MAX = 60


def _clip(s, n):
    return s if len(s) <= n else s[:n] + f"…(共 {len(s)} 字)"


def _pack_week(state, w, rs, mu, assume_parsed=False):
    """lines and per-day sizes for one week; rs sorted by time"""
    msgs = state["msgs"]
    th_by_id = {th["id"]: th for th in state["threads"]}
    mkey = {r["id"]: f"m{k + 1}" for k, r in enumerate(rs)}
    ikey, ipath = {}, {}
    rows = []                     # (anchor day, msg id, line)
    for r in rs:
        tid = r.get("thread") or "-"
        anchor = msgs[th_by_id[tid]["msgs"][0]]["t"] if tid in th_by_id else r["t"]
        rp = (r.get("reply") or {}).get("to")
        ref = f" ↩{mkey[rp]}" if rp in mkey else (" ↩(更早消息)" if rp else "")
        text = _clip(re.sub(r"\s*\n\s*", " / ", (r["text"] or "").strip()), PACK_TEXT_MAX)
        imgs = []
        for p in r["images"]:
            info = mu.info(p)
            k = ikey.setdefault(p, f"i{len(ikey) + 1}")
            ipath[k] = {"path": p, "md5": info.get("md5")}
            ext = Path(p).suffix.lstrip(".").lower()
            if info["status"] == "已解析":
                imgs.append(f"{{{k} {ext} {info['chars']}字: {info['summary'].rstrip('…')[:PACK_IMG_MAX]}{'…' if len(info['summary'].rstrip('…')) > PACK_IMG_MAX else ''}}}")
            elif assume_parsed and info["status"] == "未解析":       # size estimate before MinerU finishes
                imgs.append(f"{{{k} {ext} 300字: {'字' * PACK_IMG_MAX}…}}")
            else:
                imgs.append(f"{{{k} {ext} {info['status']}}}")
        chat = "" if r["chat"].startswith("group") else "〔私聊〕"
        line = (f"{mkey[r['id']]} [{tid}] {bj(r['t']).strftime('%m-%d %H:%M:%S')} {chat}{disp_name(r)}({r['role']}){ref}: "
                f"{text} {' '.join(imgs)}").rstrip()
        rows.append((bj(anchor).strftime("%Y-%m-%d"), r, line))
    return mkey, ikey, ipath, rows


def _split_days(sizes, limit):
    """contiguous day groups: fewest groups that each fit under limit, then the most even split
    (a week has at most 8 days, so try every cut set). A single day over the limit stays one group."""
    from itertools import combinations
    days = sorted(sizes)
    n = len(days)
    for k in range(1, n + 1):
        best = None
        for cuts in combinations(range(1, n), k - 1):
            bounds = (0,) + cuts + (n,)
            groups = [days[bounds[i]:bounds[i + 1]] for i in range(k)]
            worst = max(sum(sizes[d] for d in g) for g in groups)
            if best is None or worst < best[0]:
                best = (worst, groups)
        if best[0] <= limit or k == n:
            return best[1]


def write_packs(state, weeks=None, dry=False, assume_parsed=False):
    """weeks: set like {"03"}; dry: only return sizes; assume_parsed: estimate with every image summarised"""
    msgs = state["msgs"]
    REVIEW.mkdir(exist_ok=True)
    start = state["start"]
    th_by_id = {th["id"]: th for th in state["threads"]}
    mu = merge_mineru.MinerU(state["exports"])
    exports_img = Path(state["exports"]) / "resources/images"
    wk_msgs = defaultdict(list)
    s0 = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=BJ).timestamp()
    for r in msgs.values():
        if r["noise"] or r.get("recall_marker"):
            continue
        t0 = msgs[th_by_id[r["thread"]]["msgs"][0]]["t"] if r.get("thread") in th_by_id else r["t"]
        if t0 >= s0:
            wk_msgs[week_of(t0, start)].append(r)
    out = []
    for w in sorted(wk_msgs):
        wk = f"{w:02d}"
        if weeks and wk not in weeks:
            continue
        if not weeks and not dry and list(REVIEW.glob(f"week-{wk}*.final.json")):
            continue   # already reviewed; pass --weeks to regenerate it anyway
        rs = sorted(wk_msgs[w], key=lambda r: (r["t"], r["id"]))
        mkey, ikey, ipath, rows = _pack_week(state, w, rs, mu, assume_parsed)
        # per-day sizes: message lines + thread-list lines + image-path lines
        tids_by_day = defaultdict(list)
        for day, r, _ in rows:
            if r.get("thread") and r["thread"] not in tids_by_day[day]:
                tids_by_day[day].append(r["thread"])
        def tline(tid):
            d = describe(th_by_id[tid], msgs)
            ks = [mkey[i] for i in th_by_id[tid]["msgs"] if i in mkey]
            return f"- {tid}｜提问 {d['asker']['name']}｜回复 {'、'.join(d['roles'])}｜{len(ks)} 条：{' '.join(ks)}"
        img_of = {p: k for p, k in ikey.items()}
        sizes = defaultdict(int)
        for day, r, line in rows:
            sizes[day] += len(line) + 1 + sum(len(Path(p).name) + 8 for p in r["images"])
        for day, ts in tids_by_day.items():
            sizes[day] += sum(len(tline(t)) + 1 for t in ts)
        head_len = len(PACK_HEAD) + 600
        groups = _split_days({d: v for d, v in sizes.items()}, PACK_LIMIT - head_len)
        parts = [("" if len(groups) == 1 else "abcdefgh"[i], g) for i, g in enumerate(groups)]
        if not dry:
            for f in list(REVIEW.glob(f"week-{wk}.md")) + list(REVIEW.glob(f"week-{wk}[a-z].md")) + \
                    list(REVIEW.glob(f"week-{wk}.keys.json")) + list(REVIEW.glob(f"week-{wk}[a-z].keys.json")):
                f.unlink()
        for suf, days in parts:
            name = f"{wk}{suf}"
            dset = set(days)
            prow = [(r, line) for day, r, line in rows if day in dset]
            tids = [t for d in days for t in tids_by_day.get(d, [])]
            pimgs = []
            for r, _ in prow:
                for p in r["images"]:
                    if img_of[p] not in pimgs:
                        pimgs.append(img_of[p])
            d0, d1 = datetime.strptime(days[0], "%Y-%m-%d").strftime("%m-%d"), datetime.strptime(days[-1], "%Y-%m-%d").strftime("%m-%d")
            note = "" if not suf else (f"\n本周（week-{wk}）太长，按天切成 {len(parts)} 份，这是第 {'abcdefgh'.index(suf) + 1} 份"
                                       f"（week-{name}，{d0} 到 {d1}）。消息键在整周里编号，所以本份的 m 编号可能不从 m1 开始。\n")
            jp = str(REVIEW / f"week-{name}.json")
            body = PACK_HEAD.format(wk=name, d0=d0, d1=d1, json_path=jp, part_note=note)
            body += f"## 线程清单（{len(tids)} 个）\n\n" + "\n".join(tline(t) for t in tids) + "\n\n## 消息流\n\n" \
                    + "\n".join(line for _, line in prow) + "\n\n## 图片路径\n\n" + f"目录 `{exports_img}/`，文件名：\n\n" \
                    + "\n".join(f"- {k}: {Path(ipath[k]['path']).name}" for k in pimgs) + "\n"
            if not dry:
                (REVIEW / f"week-{name}.md").write_text(body, encoding="utf-8")
                keys = {"week": name, "generated": datetime.now(BJ).isoformat(timespec="seconds"), "days": days,
                        "msgs": {mkey[r["id"]]: r["id"] for r, _ in prow},
                        "threads": {tid: [mkey[i] for i in th_by_id[tid]["msgs"] if i in mkey] for tid in tids},
                        "images": {k: ipath[k] for k in pimgs}}
                (REVIEW / f"week-{name}.keys.json").write_text(json.dumps(keys, ensure_ascii=False, indent=0), encoding="utf-8")
            out.append((name, len(prow), len(tids), len(body)))
    return out


# --- main ---------------------------------------------------------------------
def build(exports, start, end):
    msgs, ranges, chats = load_exports(exports)
    classify(msgs, exports)
    threads = build_threads(msgs)
    threads, poor = apply_finals(threads, msgs)
    number_threads(threads, msgs)
    segs = load_agent_segments()
    label_sources(msgs, segs)
    end = end or bj(max(r["t"] for r in msgs.values())).strftime("%Y-%m-%d")
    s0 = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=BJ).timestamp()
    s1 = (datetime.strptime(end, "%Y-%m-%d").replace(tzinfo=BJ) + timedelta(days=1)).timestamp()
    for r in msgs.values():
        r["in_range"] = s0 <= r["t"] < s1
    return {"exports": str(exports), "start": start, "end": end, "msgs": msgs, "threads": threads,
            "ranges": ranges, "chats": chats, "poor_ocr": sorted(poor), "n_agent_segments": len(segs),
            "agent_segments_by_src": dict(Counter(s["src"] for s in segs))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exports", default=DEFAULT_EXPORTS)
    ap.add_argument("--start", default="2026-09-22")
    ap.add_argument("--end", default="", help="default: day of the newest exported message")
    ap.add_argument("--packs", action="store_true", help="also write data/review/week-XX.md + keys")
    ap.add_argument("--weeks", default="", help="with --packs: comma list like 01,02")
    ap.add_argument("--pack-limit", type=int, default=PACK_LIMIT, help="max chars per pack file (default 120000)")
    ap.add_argument("--pack-estimate", action="store_true",
                    help="print pack sizes as if MinerU had summarised every image; writes no packs")
    a = ap.parse_args()
    globals()["PACK_LIMIT"] = a.pack_limit
    state = build(a.exports, a.start, a.end)
    save_state(state)
    n = render(state)
    msgs = state["msgs"]
    ths = state["threads"]
    desc = [describe(t, msgs) for t in ths]
    summary = {
        "messages": len(msgs), "noise": dict(Counter(r["noise"] for r in msgs.values() if r["noise"])),
        "threads": len(ths), "main_role": dict(Counter(d["main_role"] for d in desc if not d["repost"])),
        "repost_threads": sum(d["repost"] for d in desc),
        "source_labels": dict(Counter(r["source"]["label"] for r in msgs.values() if r.get("source"))),
        "agent_segments": state["agent_segments_by_src"], "day_files": n,
    }
    if a.packs:
        summary["packs"] = write_packs(state, set(a.weeks.split(",")) if a.weeks else None)
    if a.pack_estimate:
        summary["pack_estimate"] = {"now": write_packs(state, set(a.weeks.split(",")) if a.weeks else None, dry=True),
                                    "after_mineru": write_packs(state, set(a.weeks.split(",")) if a.weeks else None,
                                                                dry=True, assume_parsed=True)}
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
