"""Offline test of the fallback chains (decision 158), run on the desktop with Hermes' own python:
  python test_fallback.py <hermes-agent dir> [--calc-only | --notices-only | --refusal-only | --forbidden-only]

1. calc: for each bot's planned chain (fallback_plan.py), get_fallback_chain keeps every hop in order and
   should_skip_candidate never skips the next hop. Also the known-bad orders ARE skipped (so the check can fail).
2. sim: a real AIAgent from a throw-away HERMES_HOME talks to a fake server on 127.0.0.1 with FAKE keys. The server fails
   chosen keys (500 / 401 / 402 / 403 / 429 / dropped stream / hang-up) and records which key and model each request carried, so
   "which hop answered, with which key, after how many tries" is measured, not read from code. Checks images survive
   the switch, and whether the switch notice gets past the gateway's gate into the chat (display.suppress_warning_notifications).
   403 comes in the three bodies the relay really sent (out of balance twice, account pool used up); it is tried on bot4's chain
   and on a Gemini primary at effort high (gemini-4-neon-high -> GPT 1: the first two hops the test-group plan proposes; its third,
   GPT 兜底 right after GPT 1, would be dropped by Hermes, see "calc control"; not in fallback_plan.py until the chain is settled).
3. refusal: the relay's refusal notice (HTTP 200, finish_reason stop), without and with qq-forward-threads/relay_refusal.py: without it
   Hermes returns the notice as the final answer (control), with it the next hop answers.
Never reads the real config.yaml or .env; connects only to 127.0.0.1 (socket.connect / connect_ex to another machine raise). Exit 1 if any check fails."""
import base64, json, os, shutil, socket, struct, sys, tempfile, threading, time, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
NOTICES_ONLY = "--notices-only" in sys.argv
REFUSAL_ONLY = "--refusal-only" in sys.argv
FORBIDDEN_ONLY = "--forbidden-only" in sys.argv
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fallback_plan import BASE_URL, CHAINS, RETRIES, chain_entries, entry
agent_dir = sys.argv[1]
sys.path.insert(0, agent_dir)
import hermes_bootstrap  # noqa: F401  (dependency paths of the installed Hermes; before HERMES_HOME is changed)
TMP = tempfile.mkdtemp(prefix="fbtest-")
os.environ["HERMES_HOME"] = TMP
for k in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA"):       # no other tool's credentials (~/.codex, gh, ...) and no real profile either
    os.environ[k] = TMP
_connect = socket.socket.connect
def _local_only(self, addr):
    if isinstance(addr, tuple) and addr[0] not in ("127.0.0.1", "::1", "localhost"):
        OUTSIDE.append(addr[0]); raise OSError("blocked by test_fallback.py: only this machine")
    return _connect(self, addr)
OUTSIDE = []
socket.socket.connect = _local_only
_connect_ex = socket.socket.connect_ex
def _local_only_ex(self, addr):
    if isinstance(addr, tuple) and addr[0] not in ("127.0.0.1", "::1", "localhost"):
        OUTSIDE.append(addr[0]); raise OSError("blocked by test_fallback.py: only this machine")
    return _connect_ex(self, addr)
socket.socket.connect_ex = _local_only_ex
for k in [k for k in os.environ if k.upper().endswith(("_API_KEY", "_TOKEN", "_PROXY", "_SECRET")) or k.upper().endswith("_BASE_URL")]:
    del os.environ[k]
os.environ["NO_PROXY"] = "*"   # with no *_PROXY variable left, Python (and httpx) read the Windows system proxy from the registry instead;
                               # a proxy on 127.0.0.1 passes the connect guard and carries requests elsewhere. NO_PROXY=* turns it off.
bad = []
def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok: bad.append(name)


def calc():
    from agent.backend_identity import BackendIdentity, should_skip_candidate
    from hermes_cli.fallback_config import get_fallback_chain
    def walk(first, rest):
        """(hops kept, hops skipped) the way try_activate_fallback walks: each hop is compared with the one that failed."""
        cur, kept, skipped = first, [first], []
        for e in get_fallback_chain({"fallback_providers": rest}):
            ident = lambda x: BackendIdentity.build(provider=x["provider"], model=x["model"], base_url=x["base_url"])
            if should_skip_candidate(ident(e), ident(cur)): skipped.append(e)
            else: kept.append(e); cur = e
        return kept, skipped
    for bot in CHAINS:
        first, *rest = chain_entries(bot)
        kept, skipped = walk(first, rest)
        check(f"calc {bot}: {' -> '.join(CHAINS[bot])}", [e["key_env"] for e in kept] == [e["key_env"] for e in [first, *rest]] and not skipped)
    g1, g2, op = (dict(provider="custom", model=m, base_url=BASE_URL, key_env=k) for m, k in (("gpt-6.2-sol", "A"), ("gpt-6.2-sol", "B"), ("claude-opus-5-5", "C")))
    check("calc control: Opus -> GPT -> GPT drops the third hop", len(walk(op, [g1, g2])[0]) == 2)


# ------------------------------------------------------------------ fake server
HITS, MODE, TRIES = [], {}, {}
# The relay's own words of 2026-12-01 (no student text), only the time changed
SHORT = ("The selected model cannot continue this conversation. Please select a different model, or start a new conversation, or rewind the current "
         "conversation to an earlier point and try a different approach.")
NOTICE = SHORT + (" [Not sent upstream again: the upstream model refused this same conversation 2m ago. Edit or rewind the conversation, start a new one, or "
                  "switch models. 上游模型刚拒绝过这段对话（2m前），本次未再发送上游；请修改或回退对话、新开对话或换用其他模型。]")
# mode -> what the 1st, 2nd, ... request on that key gets (the last one repeats): (text, prompt tokens, completion tokens, finish_reason); prompt None = no usage
REPLIES = {
    "notice": [(NOTICE, 0, 0, "stop")], "other-notice": [(SHORT, 0, 0, "stop")],
    "empty-then-notice": [("", 19010, 0, "stop"), (NOTICE, 0, 0, "stop")],        # as on 2026-12-01: the first try came back empty
    "cut-then-notice": [("PART-ONE ", 9, 3, "length"), (NOTICE, 0, 0, "stop")],
    "echoed": [(NOTICE, 9, 3, "stop")], "no-usage": [(NOTICE, None, 0, "stop")],   # the next three only the text rule can tell apart
    "quoted": [("学生贴了一句英文：「" + NOTICE + "」意思是模型不肯接着聊。", 0, 0, "stop")],
    "opens-with": [(SHORT + " 这句是中转站的提示，答案是 2π。", 0, 0, "stop")], "long": [(NOTICE + " x" * 800, 0, 0, "stop")]}
# HTTP 403 bodies the relay really sent (群聊/回放/runs, 2026-12-02/03): out of balance in two shapes, the account pool used up
FORBIDDEN = {"403-balance": {"error": {"message": "insufficient balance", "type": "billing_error"}},
             "403-balance-code": {"code": "INSUFFICIENT_BALANCE", "message": "Insufficient account balance"},
             "403-exhausted": {"error": {"message": "All available accounts exhausted", "type": "server_error"}}}
# mode -> (HTTP status, body) for the modes that fail before any answer
ERRORS = {code: (int(code), {"error": {"message": msg, "type": "error"}}) for code, msg in
          (("500", "upstream error"), ("401", "invalid api key"), ("402", "insufficient credits"), ("429", "rate limited"))} | {k: (403, v) for k, v in FORBIDDEN.items()}
# Not in fallback_plan.py (the config writer's source) until the user settles the chain (decision 173); move it there then.
GEMINI = {"provider": "custom", "model": "gemini-4-neon-high", "base_url": BASE_URL, "key_env": "LAOGOU_GEMINI_API_KEY"}
def png(n):
    raw = b"".join(b"\0" + bytes([n % 256, 60, 120]) * 32 for _ in range(32))
    c = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + c(b"IHDR", struct.pack(">IIBBBBB", 32, 32, 8, 2, 0, 0, 0)) + c(b"IDAT", zlib.compress(raw)) + c(b"IEND", b"")

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.reply(200, {"object": "list", "data": [{"id": "gpt-6.2-sol"}, {"id": "claude-opus-5-5"}, {"id": GEMINI["model"]}]})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        key = (self.headers.get("Authorization") or "").replace("Bearer ", "")
        imgs = sum(1 for m in body.get("messages", []) if isinstance(m.get("content"), list) for p in m["content"] if p.get("type") == "image_url")
        main = any("PING-MAIN" in json.dumps(m, ensure_ascii=False) for m in body.get("messages", []))
        if main: HITS.append({"key": key, "model": body.get("model"), "images": imgs, "effort": body.get("reasoning_effort"), "t": time.monotonic()})
        mode = MODE.get(key, "ok") if main else "ok"
        if mode in ERRORS:
            return self.reply(*ERRORS[mode])
        if mode == "hangup":       # connection closed without any answer
            self.close_connection = True; self.connection.shutdown(socket.SHUT_RDWR); return
        if main: TRIES[key] = TRIES.get(key, 0) + 1
        plan = REPLIES.get(mode) or [(f"answered by {body.get('model')}", 9, 3, "stop")]
        text, n_in, n_out, finish = plan[min(TRIES.get(key, 1), len(plan)) - 1]
        usage = None if n_in is None else {"prompt_tokens": n_in, "completion_tokens": n_out, "total_tokens": n_in + n_out}
        if not body.get("stream"):
            return self.reply(200, {"id": "x", "object": "chat.completion", "created": 1, "model": body.get("model"), "choices": [
                {"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": text}}], **({"usage": usage} if usage else {})})
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Connection", "close"); self.end_headers()
        chunk = lambda d, f=None: self.wfile.write(("data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 1, "model": body.get("model"),
                                                    "choices": [{"index": 0, "delta": d, "finish_reason": f}]}) + "\n\n").encode())
        if mode == "dropped":      # the 11-29 case: the stream dies before any text
            chunk({"role": "assistant", "content": ""}); self.wfile.flush(); self.close_connection = True; return
        chunk({"role": "assistant", "content": ""}); chunk({"content": text}); chunk({}, finish)
        if usage: self.wfile.write(("data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 1, "model": body.get("model"), "choices": [], "usage": usage}) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush(); self.close_connection = True


def sim():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
    fake = lambda env: "fake-" + env.lower().replace("_", "-")
    img = os.path.join(TMP, "q.png")
    open(img, "wb").write(png(7))
    def run(bot, mode, mute=False, images=False, turns=1, retries=RETRIES, cycles=0, chain=None, effort="xhigh"):
        """bot names the chain in fallback_plan.py; chain= replaces it with hops that are not there yet."""
        hops = [{**e, "base_url": url} for e in (chain or chain_entries(bot))]
        cfg = {"model": {"default": hops[0]["model"], "provider": "custom", "base_url": url, "key_env": hops[0]["key_env"], "supports_vision": True},
               "fallback_providers": hops[1:], "agent": {"api_max_retries": retries, "auto_recovery_cycles": cycles, "reasoning_effort": effort},
               "display": {"suppress_warning_notifications": mute}, "memory": {"memory_enabled": False, "user_profile_enabled": False}}
        open(os.path.join(TMP, "config.yaml"), "w", encoding="utf-8").write(json.dumps(cfg))   # JSON is YAML
        for e in hops: os.environ[e["key_env"]] = fake(e["key_env"])
        MODE.clear(); MODE.update({fake(k): v for k, v in mode.items()}); HITS.clear(); TRIES.clear()
        from hermes_cli.fallback_config import get_fallback_chain
        from hermes_constants import resolve_reasoning_config
        from run_agent import AIAgent
        notices, out = [], []
        agent = AIAgent(base_url=url, api_key=fake(hops[0]["key_env"]), provider="custom", model=hops[0]["model"], quiet_mode=True, platform="qqbot",
                        enabled_toolsets=[], skip_memory=True, skip_context_files=True, skip_background_review=True, max_iterations=3,
                        fallback_model=get_fallback_chain(cfg), reasoning_config=resolve_reasoning_config(cfg, hops[0]["model"]), status_callback=lambda kind, text, *a, **k: notices.append((kind, text)), session_id=f"fb{time.time_ns()}")
        hist = None
        for n in range(turns):
            msg = "PING-MAIN"
            if images:
                msg = [{"type": "text", "text": "PING-MAIN"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(open(img, "rb").read()).decode()}}]
            t0 = time.monotonic()
            r = agent.run_conversation(msg, conversation_history=hist)
            hist = r.get("messages")
            out.append((r.get("final_response"), round(time.monotonic() - t0, 1), json.dumps(hist, ensure_ascii=False, default=str)))
        # The chat only gets what the gateway's own gate lets through (gateway/run_turn_progress.py, same two functions).
        from gateway.warning_notifications import is_warning_status, render_notification
        chat = []
        for kind, text, *_ in notices:
            render_notification(lambda: chat.append((kind, str(text))), platform="qqbot", diagnostic=is_warning_status(kind, text), user_config=cfg)
        return out, [(h["key"].replace("fake-laogou-", "").replace("-api-key", ""), h["model"]) for h in HITS], [h["images"] for h in HITS], [h["effort"] for h in HITS], chat
    short = lambda env: fake(env).replace("fake-laogou-", "").replace("-api-key", "")
    if FORBIDDEN_ONLY:
        forbidden(run, short)
        return srv.shutdown()
    if REFUSAL_ONLY:
        refusal(run, short)
        return srv.shutdown()
    for bot in CHAINS if not NOTICES_ONLY else ():
        hops = chain_entries(bot)
        for dead in range(len(hops) + 1):            # the first `dead` hops all fail
            out, seq, imgs, eff, notes = run(bot, {h["key_env"]: "500" for h in hops[:dead]}, images=(bot == "bot4"))
            order = list(dict.fromkeys(seq))
            want = [(short(h["key_env"]), h["model"]) for h in hops[:dead + 1]]
            ok = order == want
            if dead < len(hops): ok = ok and out[0][0] == f"answered by {hops[dead]['model']}"
            tries = [seq.count(w) for w in want]
            check(f"sim {bot}: first {dead} hop(s) answer 500", ok, f"order={order} tries={tries} {out[0][1]}s")
            if bot == "bot4": check(f"sim {bot}: image kept on every hop ({dead} dead)", all(i == 1 for i in imgs), str(imgs))
            check(f"sim {bot}: reasoning_effort xhigh on every hop ({dead} dead)", set(eff) == {"xhigh"}, str(sorted(set(map(str, eff)))))
    for kind in ("401", "402", "429", "dropped", "hangup") if not NOTICES_ONLY else ():     # 403: forbidden()
        hops = chain_entries("bot4")
        out, seq, *_ = run("bot4", {h["key_env"]: kind for h in hops[:2]})
        want = [(short(h["key_env"]), h["model"]) for h in hops]
        check(f"sim bot4: first two hops '{kind}', third answers", list(dict.fromkeys(seq)) == want and out[0][0] == f"answered by {hops[2]['model']}",
              f"tries={[seq.count(w) for w in want]} {out[0][1]}s")
    hops = chain_entries("bot4")
    for kind in ("500", "dropped", "hangup") if not NOTICES_ONLY else ():     # what api_max_retries really buys: requests per dead hop and seconds
        for n in (1, 2, 3):
            out, seq, *_ = run("bot4", {hops[0]["key_env"]: kind}, retries=n)
            print(f"INFO api_max_retries={n}, primary '{kind}': {seq.count((short(hops[0]['key_env']), hops[0]['model']))} requests on the primary, answered after {out[0][1]}s")
    out, seq, *_ = run("bot4", {hops[0]["key_env"]: "500"}, turns=2)
    check("sim bot4: next message tries the primary again or stays on the fallback, and is answered", all(o[0] and o[0].startswith("answered by") for o in out), f"seq={seq}")
    out, seq, *_ = run("bot4", {h["key_env"]: "500" for h in hops[:2]}, turns=2)
    check("sim bot4: after the third hop answered, the next message is answered too", all(o[0] and o[0].startswith("answered by") for o in out), f"seq={seq}")
    for mute in (False, True):
        out, seq, _, _, notes = run("bot4", {hops[0]["key_env"]: "500"}, mute=mute)
        shown = [a for a in notes if "fallback" in json.dumps(a, ensure_ascii=False, default=str).lower()]
        check(f"sim bot4: switch notice {'hidden' if mute else 'shown'} with suppress_warning_notifications={mute}", bool(shown) != mute,
              f"in the chat: {[str(a)[:90] for a in notes][:4]}")
        out, seq, _, _, notes = run("bot4", {h["key_env"]: "500" for h in hops}, mute=mute, cycles=1)
        wait = [a for a in notes if "retrying automatically" in str(a)]
        check(f"sim bot4: all hops dead, 'retrying automatically' notice {'hidden' if mute else 'shown'}", bool(wait) != mute, f"{out[0][1]}s {str(out[0][0])[:80]!r}")
    if not NOTICES_ONLY: forbidden(run, short); refusal(run, short)
    srv.shutdown()


def forbidden(run, short):
    """HTTP 403 (each real body): on bot4's chain the first two hops 403 and the third answers; on a Gemini primary GPT 1 answers,
    the image and the effort ride along, Gemini is not hammered."""
    hops = chain_entries("bot4")
    for kind in FORBIDDEN:
        out, seq, *_ = run("bot4", {h["key_env"]: kind for h in hops[:2]})
        want = [(short(h["key_env"]), h["model"]) for h in hops]
        check(f"sim bot4: first two hops '{kind}', third answers", list(dict.fromkeys(seq)) == want and out[0][0] == f"answered by {hops[2]['model']}",
              f"tries={[seq.count(w) for w in want]} {out[0][1]}s")
    chain = [GEMINI, entry("gpt1")]
    want = [(short(e["key_env"]), e["model"]) for e in chain]
    for kind in FORBIDDEN:
        out, seq, imgs, eff, _ = run("bot4", {GEMINI["key_env"]: kind}, images=True, chain=chain, effort="high")
        tries = [seq.count(w) for w in want]
        check(f"forbidden: Gemini primary '{kind}', GPT 1 answers", list(dict.fromkeys(seq)) == want and out[0][0] == f"answered by {chain[1]['model']}",
              f"tries={tries} {out[0][1]}s")
        check(f"forbidden: Gemini primary '{kind}', image and effort high on both hops", all(i == 1 for i in imgs) and set(eff) == {"high"}, f"{imgs} {sorted(set(map(str, eff)))}")
        check(f"forbidden: Gemini primary '{kind}', at most {RETRIES + 1} requests on Gemini", 1 <= tries[0] <= RETRIES + 1, f"tries={tries}")
    out, seq, *_ = run("bot4", {e["key_env"]: "403-balance" for e in chain}, chain=chain, effort="high")
    check("forbidden: both hops 403, requests stay bounded and the chat gets some text", 2 <= len(seq) <= 2 * (RETRIES + 1) and bool(out[0][0]), f"{len(seq)} requests")
    print(f"INFO both hops 403: {len(seq)} requests, {out[0][1]}s, the chat gets {str(out[0][0])[:160]!r}")


def refusal(run, short):
    import importlib.util
    from types import SimpleNamespace as NS
    from agent import turn_response_check as TR
    two, three = chain_entries("default"), chain_entries("bot4")              # opus -> gpt2, and gpt1 -> opus -> gpt2
    opus, last = two
    count = lambda seq, e: seq.count((short(e["key_env"]), e["model"]))
    clean = lambda o: isinstance(json.loads(o[2]), list) and not any(w in o[2] for w in ("cannot continue", "Not sent upstream"))      # the returned history
    out, seq, *_ = run("default", {opus["key_env"]: "notice"})
    check("refusal control: without the patch Hermes returns the notice as the answer and asks nobody else", out[0][0] == NOTICE and seq == [(short(opus["key_env"]), opus["model"])], f"{seq}")
    orig = TR._derive_finish_reason
    sys.path.insert(0, os.path.join(HERE, "qq-forward-threads"))
    import relay_refusal as RR
    check("refusal: install wraps once", RR.install() is True and RR.install() is False)
    tail = "请修改或回退对话、新开对话或换用其他模型。"
    for t, yes in ((NOTICE, 1), (NOTICE.replace("2m", "12s"), 1), (NOTICE.replace("2m", "1h5m"), 1), (NOTICE.replace(". ", ".  \n"), 1), (NOTICE.replace("2m", "9s"), 1),
                   (SHORT, 0), (NOTICE[:-1], 0), (NOTICE.replace(" Edit or rewind the conversation, start a new one, or switch models.", ""), 0),
                   (NOTICE.split(" 上游")[0] + "]", 0), (NOTICE.replace(tail, ""), 0), (NOTICE.replace("2m前", "3h前"), 0), (NOTICE.replace("2m", "2x"), 0), (NOTICE.replace("2m", ""), 0),
                   ("", 0), ("  ", 0), ("答案是 2π", 0), (SHORT.split(" Please")[0], 0), ("x" + NOTICE, 0), (NOTICE + " 答案是 2π", 0), (NOTICE + " MEDIA:C:\\x.png", 0),
                   (NOTICE.replace("上游", "C:\\x", 1), 0), (NOTICE.replace("新开对话", "看答案"), 0), (NOTICE.replace("2m ago", "now"), 0), (NOTICE.replace("2m ago.", "2m ago. MEDIA:C:/x"), 0),
                   (NOTICE.replace("2m前", "前"), 0), (NOTICE.replace("2m", "\u0662m"), 0), (NOTICE.upper(), 0), (NOTICE * 3, 0), (None, 0), ([{"text": NOTICE}], 0)):
        if RR.is_relay_notice(t) != bool(yes): check(f"refusal text: {'is' if yes else 'is not'} the notice", False, repr(t)[:160])
    check("refusal text: every wording judged right", not [b for b in bad if b.startswith("refusal text")])

    def derive(reason="stop", content=NOTICE, tools=None, usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}, agent=None, boom=None):
        """The wrapper of a fresh copy of the module around a stand-in for Hermes' function."""
        spec = importlib.util.spec_from_file_location("rr_copy", os.path.join(HERE, "qq-forward-threads", "relay_refusal.py"))
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        def normal(response):
            if boom == "normalizer": raise ValueError("boom")
            return NS(content=content, tool_calls=tools)
        keep, TR._derive_finish_reason = TR._derive_finish_reason, (lambda a, r, ms: reason)
        try:
            m.install()
            if boom == "tokens": m.used_no_tokens = lambda a, r: 1 / 0
            who = NS(provider="custom", api_mode="chat_completions", **(agent or {"model": "m"}), _get_transport=lambda: NS(normalize_response=normal))
            return TR._derive_finish_reason(who, NS(usage=usage), [])
        finally:
            TR._derive_finish_reason = keep
    got = {"notice": derive(), "no .model on the agent": derive(agent={"x": 1}), "usage as an object": derive(usage=NS(prompt_tokens=0, completion_tokens=0, total_tokens=0)),
           "length": derive(reason="length"), "tool calls": derive(tools=[1]), "another text": derive(content="答案是 2π"), "12 tokens": derive(usage={"prompt_tokens": 9, "completion_tokens": 3}),
           "input tokens only": derive(usage={"prompt_tokens": 9, "completion_tokens": 0}), "no usage": derive(usage=None), "empty usage": derive(usage={}), "the normalizer raises": derive(boom="normalizer"), "the token count raises": derive(boom="tokens")}
    want = dict.fromkeys(got, "stop") | {"length": "length"} | dict.fromkeys(["notice", "no .model on the agent", "usage as an object"], "content_filter")
    check("refusal wrapper: relabelled only for the notice, finish 'stop', no tool calls, usage reported and 0", got == want, str({k: v for k, v in got.items() if v != want[k]}))

    for kind in ("notice", "empty-then-notice", "cut-then-notice"):
        for bot, hops in (("default", two), ("bot4", three)):
            mode = {e["key_env"]: "500" for e in hops[:hops.index(opus)]} | {opus["key_env"]: kind}
            out, seq, *_ = run(bot, mode, mute=(bot == "bot4"))
            check(f"refusal {bot} '{kind}': the hop after Opus answers, the notice is in neither the answer nor the history",
                  str(out[0][0]).endswith(f"answered by {last['model']}") and "cannot continue" not in out[0][0] and clean(out[0]) and "answered by" in out[0][2] and seq[-1] == (short(last["key_env"]), last["model"]), f"{seq} {out[0][0]!r:.60} {out[0][1]}s")
            if kind == "cut-then-notice": check(f"refusal {bot} '{kind}': the first half of the answer is kept", out[0][0].startswith("PART-ONE "), f"{out[0][0]!r:.60}")
            if "then" in kind: check(f"refusal {bot} '{kind}': Opus was asked again and got the notice", count(seq, opus) == 2, str(seq))
    out, seq, *_ = run("bot4", {e["key_env"]: "notice" for e in three[:2]})
    check("refusal bot4: GPT 1 and Opus both refuse, the third hop answers", out[0][0] == f"answered by {last['model']}" and seq == [(short(e["key_env"]), e["model"]) for e in three], str(seq))
    for kind in ("quoted", "opens-with", "long", "echoed", "no-usage", "other-notice"):
        out, seq, *_ = run("default", {opus["key_env"]: kind})
        check(f"refusal default '{kind}': stays the answer, nobody else is asked", out[0][0] == REPLIES[kind][0][0] and count(seq, last) == 0, f"{seq} {out[0][0]!r:.50}")
    out, seq, *_ = run("default", {e["key_env"]: "notice" for e in two}, turns=2)
    check("refusal default: every hop refuses: both are asked, Hermes' own safety-filter text (with the notice inside) is the answer, the history stays clean",
          all("safety filter" in o[0] and "cannot continue" in o[0] and clean(o) for o in out) and count(seq, opus) >= 1 and count(seq, last) >= 1, f"{seq} {out[0][0]!r:.60}")
    out, seq, *_ = run("default", {e["key_env"]: "cut-then-notice" for e in two})
    check("refusal default: every hop is cut short and then refuses: ends in an answer, not stuck", bool(out[0][0]) and len(seq) <= 8, f"{len(seq)} requests {out[0][0]!r:.200}")
    out, seq, *_ = run("default", {opus["key_env"]: "notice"}, turns=3)
    check("refusal default: Opus refuses three messages in one conversation, each is asked of Opus once and answered by the fallback",
          all(o[0] == f"answered by {last['model']}" and clean(o) and "answered by" in o[2] for o in out) and seq == [(short(e["key_env"]), e["model"]) for e in two] * 3, f"{[o[1] for o in out]}s")
    out, seq, *_ = run("default", {opus["key_env"]: "notice", last["key_env"]: "500"}, cycles=1)
    check("refusal default: Opus refuses, the last hop answers 500, one recovery cycle: requests stay bounded", 1 <= count(seq, opus) <= 2 and 1 <= count(seq, last) <= 2 * (RETRIES + 1) and "cannot continue" not in out[0][0], f"{seq} {out[0][1]}s {out[0][0]!r:.60}")
    out, seq, *_ = run("default", {})
    check("refusal default: a normal answer is untouched", out[0][0] == f"answered by {opus['model']}" and count(seq, opus) == 1 and len(seq) == 1)
    calls, keep = [], RR.is_relay_notice
    RR.is_relay_notice = lambda text: calls.append(1) or 1 / 0
    out, seq, *_ = run("default", {opus["key_env"]: "notice"})
    check("refusal: an error inside the check (reached) keeps the answer", calls and out[0][0] == NOTICE and len(seq) == 1, f"{len(calls)} calls")
    RR.is_relay_notice, TR._derive_finish_reason = keep, orig


try:
    calc()
    if "--calc-only" not in sys.argv: sim()
finally:
    os.chdir(os.environ.get("TEMP", "/"))
    shutil.rmtree(TMP, ignore_errors=True)
check("nothing asked for another machine", not OUTSIDE, str(sorted(set(OUTSIDE))[:5]))
print("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")
sys.stdout.flush()
os._exit(1 if bad else 0)     # agent threads must not keep the process alive
