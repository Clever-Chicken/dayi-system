"""群聊版提示词回放：一道题一道题让模型按群聊版提示词答，再交给会话 1 的渲染入口出卡片。

    python3 -I 群聊/回放/replay.py --set train --label train-s1 [--model claude-sonnet-5-5] [--effort xhigh] [--only train-13,sim-01] [--jobs 6]
    python3 -I 群聊/回放/replay.py --set test --label test-sonnet --model claude-sonnet-5-5
    python3 -I 群聊/回放/replay.py --set train --label train-s1 --render-only     # 不重跑模型，只重新渲染
    python3 -I 群聊/回放/replay.py --backend laogou --set test --label newtest-gpt [--only test-33] [--price 输入,缓存读,输出]
                                                                     # 照 Hermes 调中转站（会话 10，见 laogou.py）
    python3 -I 群聊/回放/replay.py --backend laogou --set accept --label accept-b3 --soul <SOUL-group-lean.md> --price 2,0.1,10
                                                                     # 换版验收 30 道（群聊/题集/accept.jsonl，决策第 157、167 条）

照 回归测试/regress_run.py 的 hermes 变体：claude -p --system-prompt-file SOUL-group.md --tools ""，题图作为真图片块（base64）发，
一轮一轮发；在空的临时目录里跑，不存会话。另加两项：
- --setting-sources ""：不读用户和项目设置。不加的话 claude -p 会把用户的输出风格（Concise）和 advisor 说明塞进上下文，
  和 Hermes 不一样。加了以后上下文里只剩 claude -p 自己的环境段和一段账号提醒（Hermes 也有自己的平台提示，两边都不是纯 SOUL）。
- --include-partial-messages：流式拿字，记「文字写完」的时刻，就是插件读到 <<<CARD、先发第 1 条的时刻（接口约定「文字先发」）。
思考强度：--effort xhigh 对齐 bot4 的 reasoning_effort: xhigh。Hermes 把 reasoning_effort 怎么换成 API 参数没在台式机上核（会话 3 不动台式机），
按名字推断是同一档，结果里照此注明。
引用追问（turn 带 "quote": "prev"）在文字前加一行「（引用了你上一条回复）」，和 machine_check.py 一样；插件真实的写法等会话 4 定。

--backend laogou（会话 10，决策第 132、134 条）：不经 claude -p，照 Hermes 的 custom provider 直接请求中转站
（chat completions、顶层 reasoning_effort、图按 Hermes 的 native 写法、SOUL 后面接 Hermes 那段外壳），细节在 laogou.py。
模型默认 gpt-6.2-sol；一道题的几轮在同一串 messages 里接着发，模型上一轮的回复原样放进 assistant。
key 只从 ~/.config/laogou/key 读，不进命令行和任何输出文件。

每道题输出到 runs/<label>/<id>/：
- meta.json：每轮的用时（文字写完 text_s、模型写完 model_s、渲染 render_s、整段加渲染 total_s）、token（输入、输出、其中思考）、
  费用、是否超 4 分钟 / 5 分钟、render_reply 的 format_ok、图编成几张、错误；
- t<N>/reply.txt：模型原样回复；t<N>/render/：render_reply 的输出（text.txt、card.png、report.json；build/、figs/ 不进 git）；
- stream.jsonl、stderr.txt：原始流，不进 git。
"""
import argparse, base64, hashlib, json, mimetypes, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOUL = Path("/Users/shaohongji/Pictures/skill 中心仓库/skills/signal-systems-qa/dist/SOUL-group.md")
sys.path.insert(0, str(ROOT / "群聊/render"))
from render_reply import render_reply  # noqa: E402
sys.path.insert(0, str(HERE))
import laogou  # noqa: E402

RENDER_LOCK = threading.Semaphore(1)   # 渲染一个一个来，免得几个 Chrome 抢 CPU 把渲染用时拉长
QUOTE_PREFIX = "（引用了你上一条回复）\n"

def bj(fmt):
    """北京时间（这台 Mac 的时区不是北京）。"""
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone(timedelta(hours=8))).strftime(fmt)



def load_set(name):
    return [json.loads(l) for l in open(ROOT / f"群聊/题集/{name}.jsonl", encoding="utf-8")]


def msg(turn):
    content = []
    for p in turn["images"]:
        mt = mimetypes.guess_type(p)[0] or "image/png"
        content.append({"type": "image", "source": {"type": "base64", "media_type": mt,
                                                    "data": base64.b64encode((ROOT / p).read_bytes()).decode()}})
    text = turn["text"]
    if turn.get("quote") == "prev":
        text = QUOTE_PREFIX + text
    if text:
        content.append({"type": "text", "text": text})
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}, ensure_ascii=False)


def card_marker_seen(text):
    """插件读到单独一行的 <<<CARD 就先发文字。"""
    return text.startswith("<<<CARD") or "\n<<<CARD" in text


def run_model(q, a, qdir):
    turns = q["turns"]["group"]
    cmd = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--include-partial-messages", "--model", a.model, "--effort", a.effort, "--no-session-persistence",
           "--setting-sources", "", "--system-prompt-file", str(a.soul), "--tools", ""]
    out = []
    with open(qdir / "stderr.txt", "w") as errf, open(qdir / "stream.jsonl", "w", encoding="utf-8") as raw, \
            tempfile.TemporaryDirectory() as cwd:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errf, text=True, cwd=cwd)
        killer = threading.Timer(a.timeout, proc.kill)
        killer.start()
        try:
            for t in turns:
                t0 = time.monotonic()
                proc.stdin.write(msg(t) + "\n"); proc.stdin.flush()
                acc, text_s, think_s, rec = "", None, None, None
                events = {}            # 流里除了 stream_event 以外的事件类型计数（看有没有重试、限流）
                rate = set()
                for l in proc.stdout:
                    now = time.monotonic() - t0
                    raw.write(f"{now:.3f}\t{l}")
                    try:
                        r = json.loads(l)
                    except Exception:
                        continue
                    typ = r.get("type")
                    if typ == "stream_event":
                        e = r.get("event") or {}
                        if e.get("type") == "content_block_delta":
                            d = e.get("delta") or {}
                            if d.get("type") == "text_delta":
                                acc += d.get("text", "")
                                if text_s is None and card_marker_seen(acc):
                                    text_s = now
                        continue
                    key = f"{typ}:{r.get('subtype')}" if r.get("subtype") else typ
                    if key == "system:thinking_tokens":
                        think_s = think_s if think_s is not None else now
                        continue
                    events[key] = events.get(key, 0) + 1
                    if typ == "rate_limit_event":
                        rate.add((r.get("rate_limit_info") or {}).get("status"))
                    if typ == "result":
                        u = r.get("usage") or {}
                        rec = {"text": r.get("result") or "", "model_s": round(now, 1),
                               "text_s": round(text_s if text_s is not None else now, 1),
                               "has_card_marker": text_s is not None,
                               "thinking_start_s": round(think_s, 1) if think_s is not None else None,
                               "api_s": round((r.get("duration_api_ms") or 0) / 1000, 1),
                               "in": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
                               "out": u.get("output_tokens", 0),
                               "thinking": (u.get("output_tokens_details") or {}).get("thinking_tokens"),
                               "cost_usd": r.get("total_cost_usd"), "is_error": bool(r.get("is_error")),
                               "api_error": r.get("api_error_status"), "stop_reason": r.get("stop_reason"),
                               "events": events, "rate_limit": sorted(x for x in rate if x)}
                        break
                if rec is None:
                    now = round(time.monotonic() - t0, 1)
                    rec = {"text": "", "model_s": now, "text_s": round(text_s, 1) if text_s is not None else now,
                           "has_card_marker": text_s is not None, "timed_out": now >= a.timeout - 5,
                           "error": "没有 result 事件（超时被杀或进程退出）", "events": events, "partial_text": acc}
                    out.append(rec)
                    break
                out.append(rec)
            proc.stdin.close()
            raw.write(proc.stdout.read())
            proc.wait(timeout=60)
        finally:
            killer.cancel()
            if proc.poll() is None:
                proc.kill()
    return out, proc.returncode


def run_model_laogou(q, a, qdir):
    """--backend laogou：照 Hermes 拼 messages，一轮一轮发；字段和 run_model 一样，多 cached、first_byte_s。"""
    turns = q["turns"]["group"]
    messages = [{"role": "system", "content": a.system_text}]
    out, api_total = [], 0.0
    deadline = time.monotonic() + a.timeout
    with open(qdir / "stderr.txt", "w") as errf, open(qdir / "stream.jsonl", "w", encoding="utf-8") as raw:
        for t in turns:
            messages.append({"role": "user", "content": laogou.user_content(t, ROOT, QUOTE_PREFIX)})
            rec = a.chat.complete(messages, raw, errf, deadline, card_marker_seen)
            api_total += rec.get("api_s") or rec["model_s"]
            rec["api_s"] = round(api_total, 1)   # 和 claude 跑法一样记累计值，stats.py 再减成每轮的
            out.append(rec)
            if rec.get("error") or rec.get("is_error"):
                break
            messages.append({"role": "assistant", "content": rec["text"]})
    return out, 0


def summarize_report(rep):
    figs = rep.get("figures") or []
    return {"ok": rep.get("ok"), "format_ok": bool(rep.get("format_ok")), "has_card": bool(rep.get("has_card")),
            "steps": rep.get("steps"), "text_chars": rep.get("text_chars"),
            "card_ok": bool((rep.get("card") or {}).get("ok")) if rep.get("has_card") else None,
            "figs_ok": sum(1 for f in figs if f.get("ok")), "figs": len(figs),
            "fig_templates": [f.get("template") for f in figs],
            "fig_fail": [f"{f.get('template')}: {f.get('stage')} {str(f.get('reason'))[:120]}" for f in figs if not f.get("ok")],
            "fig_check_problems": sum(len((f.get("checks") or {}).get("problems") or []) for f in figs),
            "repairs": rep.get("repairs") or [], "errors": rep.get("errors") or [],
            "katex_errors": len(rep.get("katex_errors") or []), "render_s": rep.get("seconds") or 0.0}


def do_render(text, rdir):
    with RENDER_LOCK:
        try:
            rep = render_reply(text, rdir)
        except Exception as exc:   # noqa: BLE001
            rep = {"ok": False, "format_ok": False, "errors": [f"渲染入口抛异常：{type(exc).__name__}: {exc}"[:300]]}
    return summarize_report(rep)


def finish_turn(rec, rsum):
    rec["render"] = rsum
    rec["render_s"] = round(rsum["render_s"], 2)
    rec["total_s"] = round(rec["model_s"] + rsum["render_s"], 1)
    rec["over_4min"] = rec["total_s"] > 240
    rec["over_5min"] = rec["total_s"] > 300
    rec["text_over_4min"] = rec["text_s"] > 240
    rec["text_over_5min"] = rec["text_s"] > 300
    return rec


def run_one(q, a, outroot):
    qdir = outroot / q["id"]
    qdir.mkdir(parents=True, exist_ok=True)
    res, rc, attempts = None, None, []
    for attempt in range(2):   # 只对 API 报错重试一次；超时不重试，照实记下
        if attempt and a.backend == "laogou":
            time.sleep(15)   # 中转站限流或断流时缓一下再试
        res, rc = (run_model_laogou if a.backend == "laogou" else run_model)(q, a, qdir)
        bad = [r for r in res if r.get("is_error") or r.get("error")]
        if not bad and len(res) == len(q["turns"]["group"]):
            break
        attempts.append({"returncode": rc, "why": [r.get("error") or f"is_error api={r.get('api_error')}" for r in bad]
                         or ["轮数不够"], "timed_out": any(r.get("timed_out") for r in res)})
        if any(r.get("timed_out") for r in res):
            break
    for i, rec in enumerate(res, 1):
        tdir = qdir / f"t{i}"
        tdir.mkdir(exist_ok=True)
        (tdir / "reply.txt").write_text(rec["text"], encoding="utf-8")
        finish_turn(rec, do_render(rec["text"], tdir / "render") if rec["text"] else summarize_report({"errors": ["没有回复"]}))
        del rec["text"]
        if rec.get("partial_text"):
            (tdir / "reply.partial.txt").write_text(rec.pop("partial_text"), encoding="utf-8")
        rec.pop("partial_text", None)
    meta = {"id": q["id"], "set": q.get("set"), "kind": q.get("kind"), "intent": q.get("intent"),
            "backend": a.backend, **({"base_url": a.base_url} if a.backend == "laogou" else {}),
            "model": a.model, "effort": a.effort, "soul": str(a.soul), "returncode": rc,
            "turns_sent": len(q["turns"]["group"]), "failed_attempts": attempts, "turns": res,
            "ran_at": bj("%Y-%m-%d %H:%M:%S")}
    (qdir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


def rerender(q, outroot):
    qdir = outroot / q["id"]
    meta = json.loads((qdir / "meta.json").read_text(encoding="utf-8"))
    for i, rec in enumerate(meta["turns"], 1):
        text = (qdir / f"t{i}" / "reply.txt").read_text(encoding="utf-8")
        finish_turn(rec, do_render(text, qdir / f"t{i}" / "render") if text else summarize_report({"errors": ["没有回复"]}))
    (qdir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True, choices=["train", "test", "accept"], help="群聊/题集/<set>.jsonl")
    ap.add_argument("--label", required=True)
    ap.add_argument("--backend", choices=["claude", "laogou"], default="claude",
                    help="claude：claude -p（原来的跑法）；laogou：照 Hermes 直接请求中转站（laogou.py）")
    ap.add_argument("--model", help="默认 claude 跑法 claude-sonnet-5-5，laogou 跑法 gpt-6.2-sol")
    ap.add_argument("--base-url", default=laogou.BASE_URL, help="只对 laogou")
    ap.add_argument("--key-file", default=str(laogou.KEY_FILE), help="只对 laogou：key 文件（权限 600），不在命令行给 key")
    ap.add_argument("--proxy", action="store_true", help="只对 laogou：走环境变量里的代理（默认直连）")
    ap.add_argument("--price", help="只对 laogou：每百万 token 美元「输入,缓存读,输出」，用来估花费；不给就不算")
    ap.add_argument("--effort", default="xhigh")
    ap.add_argument("--soul", default=str(SOUL))
    ap.add_argument("--only")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--timeout", type=int, default=1200, help="一道题（所有轮）最多跑多少秒，超了杀掉")
    ap.add_argument("--render-only", action="store_true")
    a = ap.parse_args()
    a.soul = Path(a.soul).resolve()
    a.model = a.model or ("gpt-6.2-sol" if a.backend == "laogou" else "claude-sonnet-5-5")
    price = [float(x) for x in a.price.split(",")] if a.price else None
    if price and len(price) != 3:
        ap.error("--price 要写三个数：输入,缓存读,输出")
    if a.backend == "laogou" and not a.render_only:
        a.system_text = laogou.system_prompt(a.soul.read_text(encoding="utf-8"), a.model)
        a.chat = laogou.Chat(laogou.load_key(a.key_file), a.base_url, a.model, a.effort, a.proxy, price)
    qs = load_set(a.set)
    if a.only:
        want = a.only.split(",")
        qs = [q for q in qs if q["id"] in want or q.get("thread_id") in want]
    outroot = HERE / "runs" / a.label
    outroot.mkdir(parents=True, exist_ok=True)
    if not a.render_only:
        head = subprocess.run(["git", "-C", str(a.soul.parents[2]), "rev-parse", "--short=8", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(a.soul.parents[2]), "status", "--porcelain", "--", "signal-systems-qa"],
                               capture_output=True, text=True).stdout.strip()
        extra = ({"backend": "laogou", "base_url": a.base_url, "price_per_mtok": price,
                  "wrap": "hermes外壳.txt", "wrap_md5": hashlib.md5(laogou.WRAP.read_bytes()).hexdigest(),
                  "system_md5": hashlib.md5(a.system_text.encode()).hexdigest(), "proxy": a.proxy}
                 if a.backend == "laogou" else {"backend": "claude"})
        (outroot / "run.json").write_text(json.dumps({"set": a.set, **extra, "model": a.model, "effort": a.effort, "soul": str(a.soul),
                                                      "soul_md5": hashlib.md5(a.soul.read_bytes()).hexdigest(),
                                                      "skill_head": head, "skill_dirty": bool(dirty), "jobs": a.jobs,
                                                      "started": bj("%Y-%m-%d %H:%M:%S"), "ids": [q["id"] for q in qs]},
                                                     ensure_ascii=False, indent=1), encoding="utf-8")
    with ThreadPoolExecutor(a.jobs) as ex:
        futs = {ex.submit(rerender if a.render_only else run_one, *((q, outroot) if a.render_only else (q, a, outroot))): q["id"]
                for q in qs}
        for f in as_completed(futs):
            try:
                m = f.result()
                print(json.dumps({"id": m["id"], "turns": [(t.get("total_s"), t.get("render", {}).get("format_ok"),
                                                             t.get("error")) for t in m["turns"]]}, ensure_ascii=False), flush=True)
            except Exception as exc:   # noqa: BLE001
                print(json.dumps({"id": futs[f], "exception": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
