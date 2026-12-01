"""Offline test of the fallback chains (decision 158), run on the desktop with Hermes' own python:
  python test_fallback.py <hermes-agent dir> [--calc-only | --notices-only | --refusal-only]

1. calc: for each bot's planned chain (fallback_plan.py), get_fallback_chain keeps every hop in order and
   should_skip_candidate never skips the next hop. Also the known-bad orders ARE skipped (so the check can fail).
2. sim: a real AIAgent from a throw-away HERMES_HOME talks to a fake server on 127.0.0.1 with FAKE keys. The server fails
   chosen keys (500 / 401 / 402 / 429 / dropped stream / hang-up) and records which key and model each request carried, so
   "which hop answered, with which key, after how many tries" is measured, not read from code. Checks images survive
   the switch, and whether the switch notice gets past the gateway's gate into the chat (display.suppress_warning_notifications).
3. refusal: the relay's refusal notice (HTTP 200, finish_reason stop), without and with qq-forward-threads/relay_refusal.py: without it
   Hermes sends the notice to the chat (control), with it the next hop answers.
Never reads the real config.yaml or .env; nothing leaves 127.0.0.1. Exit 1 if any check fails."""
import base64, json, os, shutil, socket, struct, sys, tempfile, threading, time, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
NOTICES_ONLY = "--notices-only" in sys.argv
REFUSAL_ONLY = "--refusal-only" in sys.argv
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fallback_plan import BASE_URL, CHAINS, RETRIES, chain_entries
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
for k in [k for k in os.environ if k.upper().endswith(("_API_KEY", "_TOKEN", "_PROXY", "_SECRET")) or k.upper().endswith("_BASE_URL")]:
    del os.environ[k]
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
HITS, MODE, SEEN = [], {}, {}
# The relay's own words of 2026-12-01 (no student text): the notice, and the bracket it adds when it did not send the request upstream again
NOTICE = ("The selected model cannot continue this conversation. Please select a different model, or start a new conversation, or rewind the current "
          "conversation to an earlier point and try a different approach. [Not sent upstream again: the upstream model refused this same conversation 2m ago. "
          "Edit or rewind the conversation, start a new one, or switch models.]")
REFUSALS = {"refused": NOTICE, "refused-first": NOTICE.split(" [")[0], "refused-cached": "[Not sent upstream again: the upstream model refused this same conversation 2m ago.]",
            "echoed": NOTICE, "opens-with": "The selected model cannot continue this conversation. 这句是中转站的提示，答案是 2π。", "quoted": "学生贴了一句英文：「" + NOTICE + "」意思是模型不肯接着聊。", "long": NOTICE + " x" * 800}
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
    def do_GET(self): self.reply(200, {"object": "list", "data": [{"id": "gpt-6.2-sol"}, {"id": "claude-opus-5-5"}]})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        key = (self.headers.get("Authorization") or "").replace("Bearer ", "")
        imgs = sum(1 for m in body.get("messages", []) if isinstance(m.get("content"), list) for p in m["content"] if p.get("type") == "image_url")
        main = any("PING-MAIN" in json.dumps(m, ensure_ascii=False) for m in body.get("messages", []))
        if main: HITS.append({"key": key, "model": body.get("model"), "images": imgs, "effort": body.get("reasoning_effort"), "t": time.monotonic()})
        mode = MODE.get(key, "ok") if main else "ok"
        if mode in ("500", "401", "402", "429"):
            msg = {"500": "upstream error", "401": "invalid api key", "402": "insufficient credits", "429": "rate limited"}[mode]
            return self.reply(int(mode), {"error": {"message": msg, "type": "error"}})
        if mode == "hangup":       # connection closed without any answer
            self.close_connection = True; self.connection.shutdown(socket.SHUT_RDWR); return
        text = REFUSALS.get(mode) or f"answered by {body.get('model')}"
        used = 0 if mode.startswith("refused") or mode == "empty-then-refused" else 3       # the relay reports 0 output tokens for its notice
        if mode == "empty-then-refused":         # the first try came back empty, the retry got the notice
            SEEN[key] = SEEN.get(key, 0) + 1
            text = "" if SEEN[key] == 1 else NOTICE
        usage = {"prompt_tokens": 9 if used else 0, "completion_tokens": used, "total_tokens": 9 + used if used else 0}
        if not body.get("stream"):
            return self.reply(200, {"id": "x", "object": "chat.completion", "created": 1, "model": body.get("model"), "choices": [
                {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}], "usage": usage})
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Connection", "close"); self.end_headers()
        chunk = lambda d, f=None: self.wfile.write(("data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 1, "model": body.get("model"),
                                                    "choices": [{"index": 0, "delta": d, "finish_reason": f}]}) + "\n\n").encode())
        if mode == "dropped":      # the 11-29 case: the stream dies before any text
            chunk({"role": "assistant", "content": ""}); self.wfile.flush(); self.close_connection = True; return
        chunk({"role": "assistant", "content": ""}); chunk({"content": text}); chunk({}, "stop")
        self.wfile.write(("data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 1, "model": body.get("model"), "choices": [], "usage": usage}) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush(); self.close_connection = True


def sim():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
    fake = lambda env: "fake-" + env.lower().replace("_", "-")
    img = os.path.join(TMP, "q.png")
    open(img, "wb").write(png(7))
    def run(bot, mode, mute=False, images=False, turns=1, retries=RETRIES, cycles=0):
        hops = [{**e, "base_url": url} for e in chain_entries(bot)]
        cfg = {"model": {"default": hops[0]["model"], "provider": "custom", "base_url": url, "key_env": hops[0]["key_env"], "supports_vision": True},
               "fallback_providers": hops[1:], "agent": {"api_max_retries": retries, "auto_recovery_cycles": cycles, "reasoning_effort": "xhigh"},
               "display": {"suppress_warning_notifications": mute}, "memory": {"memory_enabled": False, "user_profile_enabled": False}}
        open(os.path.join(TMP, "config.yaml"), "w", encoding="utf-8").write(json.dumps(cfg))   # JSON is YAML
        for e in hops: os.environ[e["key_env"]] = fake(e["key_env"])
        MODE.clear(); MODE.update({fake(k): v for k, v in mode.items()}); HITS.clear(); SEEN.clear()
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
    for kind in ("401", "402", "429", "dropped", "hangup") if not NOTICES_ONLY else ():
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
    if not NOTICES_ONLY: refusal(run, short)
    srv.shutdown()


def refusal(run, short):
    hops = chain_entries("default")                   # opus -> gpt2, and bot4: gpt1 -> opus -> gpt2
    first = {hops[0]["key_env"]: "refused"}
    out, seq, *_ = run("default", first)
    check("refusal control: without the patch Hermes sends the notice as the answer, no switch", out[0][0] == NOTICE and len(set(seq)) == 1, f"{out[0][0]!r:.70}")
    sys.path.insert(0, os.path.join(HERE, "qq-forward-threads"))
    import relay_refusal
    real = NOTICE[:-1] + " 上游模型刚拒绝过这段对话（2m前），本次未再发送上游；请修改或回退对话、新开对话或换用其他模型。]"
    is_notice = relay_refusal.is_relay_refusal
    check("refusal text: the notice, with and without its Chinese half, in other spacing", all(is_notice(t) for t in (NOTICE, real, "\ufeff" + real, real.replace(". ", ".  \n"), NOTICE.upper())))
    check("refusal text: anything besides the notice is not the notice", not any(is_notice(t) for t in (
        "", "  ", "答案是 2π", "x" + NOTICE, NOTICE + " 答案是 2π", NOTICE + " MEDIA:C:\\x.png", real.replace("上游", "C:\\x", 1),
        NOTICE.replace("2m ago", "now"), NOTICE.replace("2m ago.", "2m ago. MEDIA:C:/x"), None, ["list"], NOTICE * 3)))
    usage = lambda **k: type("R", (), {"usage": type("U", (), k)()})()
    free = relay_refusal.costs_nothing
    check("refusal usage: 0 or missing tokens count as free, any output token does not",
          free(usage(completion_tokens=0)) and free(usage()) and free(type("R", (), {})()) and free(usage(output_tokens=0)) and not free(usage(completion_tokens=3)) and not free(usage(output_tokens=1)))
    check("refusal: install wraps once", relay_refusal.install() is True and relay_refusal.install() is False)
    for kind in ("refused", "refused-first", "refused-cached", "empty-then-refused"):
        for bot in ("default", "bot4"):
            h = chain_entries(bot)
            opus = next(e for e in h if e["model"].startswith("claude"))
            mode = {e["key_env"]: "500" for e in h[:h.index(opus)]} | {opus["key_env"]: kind}
            out, seq, _, _, notes = run(bot, mode, mute=(bot == "bot4"))
            good = h[h.index(opus) + 1]
            check(f"refusal {bot} '{kind}': the hop after Opus answers, the notice is not in the answer or the history",
                  out[0][0] == f"answered by {good['model']}" and seq[-1][0] == short(good["key_env"]) and "cannot continue" not in out[0][2] + str(notes) and "Not sent upstream" not in out[0][2] + str(notes),
                  f"order={list(dict.fromkeys(seq))} {out[0][1]}s")
            if kind == "empty-then-refused":
                check(f"refusal {bot} '{kind}': Opus was asked again and got the notice", seq.count((short(opus["key_env"]), opus["model"])) >= 2, str(seq))
    out, seq, *_ = run("bot4", {e["key_env"]: "refused" for e in chain_entries("bot4")[:2]})
    check("refusal bot4: GPT 1 and Opus both refuse, the third hop answers", out[0][0] == "answered by gpt-6.2-sol" and list(dict.fromkeys(seq)) == [(short(e["key_env"]), e["model"]) for e in chain_entries("bot4")], f"{seq}")
    for kind in ("quoted", "long", "echoed", "opens-with"):
        out, seq, *_ = run("default", {hops[0]["key_env"]: kind})
        check(f"refusal default '{kind}': an answer that is not only the notice stays the answer", out[0][0] == REFUSALS[kind].strip() and len(set(seq)) == 1, f"{out[0][0]!r:.50}")
    out, seq, *_ = run("default", {e["key_env"]: "refused" for e in hops}, turns=2)
    check("refusal default: every hop refuses, every message gets Hermes' own refusal text and both hops are asked",
          all(o[0] and o[0].startswith("⚠") for o in out) and [x[0] for x in seq].count(short(hops[1]["key_env"])) >= 2, f"seq={seq} {out[0][0]!r:.70}")
    check("refusal default: the refused turn is not in the returned history", all("cannot continue" not in o[2] for o in out))
    out, seq, *_ = run("default", {hops[0]["key_env"]: "refused"}, turns=3)
    check("refusal default: Opus keeps refusing, three messages in one conversation are all answered by the fallback",
          all(o[0] == f"answered by {hops[1]['model']}" for o in out), f"seq={seq} {[o[1] for o in out]}s")
    out, seq, *_ = run("default", {}, turns=1)
    check("refusal default: a normal answer is untouched", out[0][0] == f"answered by {hops[0]['model']}" and len(seq) == 1)
    relay_refusal.is_relay_refusal = lambda text: 1 / 0
    out, *_ = run("default", {})
    check("refusal: an error inside the check keeps the answer", out[0][0] == f"answered by {hops[0]['model']}")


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
