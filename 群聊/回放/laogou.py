"""replay.py 的第二种跑法：照 Hermes 调 bot4 的方式，直接请求中转站（决策第 132、134 条，会话 10）。

    python3 -I 群聊/回放/replay.py --backend laogou --set test --label newtest-gpt --only test-33,test-48

怎么调，是 2026-11-29 在台式机上只读查 Hermes 源码查出来的（README「会话 10」有出处）：
- 接口：provider 是 custom，走 chat completions（POST <base_url>/chat/completions）。custom 不会被自动升级成 responses
  （run_agent.py `_provider_model_requires_responses_api` 对 custom 返回 False；api.laogou.org 也不在 host 强制表里）。
- 思考强度：custom 的 provider profile 把 `reasoning_effort: xhigh` 放在请求体顶层（plugins/model-providers/custom），
  不放 extra_body。不传 max_tokens、temperature、tools（bot4 的 platform_toolsets.qqbot 是空的）。
- system 角色照旧叫 system：Hermes 只对 gpt-5、codex 改成 developer，gpt-6.2-sol 不改。
- 图：image_input_mode native 时，按原尺寸编成 base64 data URL；content 先放一段文字（学生原话，没有字时是
  「What do you see in this image?」），后面每张图一行「[Image attached at: <本地缓存路径>]」，再接各张图
  （agent/image_routing.py `build_native_content_parts`）。缓存路径照 gateway 的命名 img_<12 位>.jpg 编一个，内容按图的 md5 定。
- 系统提示词：SOUL 后面 Hermes 还接了一段（帮助文档指引、平台提示、当前 profile、开始时间和模型、Windows 运行环境）。
  这段从 bot4 state.db 里 11-29 那次 gpt-6.2-sol 会话的系统提示词原样拷出，存在 hermes外壳.txt；
  去掉了平台提示「你在 QQ 私聊里回复……」（计划会话 4 要覆盖掉它，换成什么会话 4 定），开始时间和模型名按这次运行填。

key 只从 ~/.config/laogou/key 读（权限要是 600），只放进请求头；不进命令行、run.json、meta.json、stderr.txt 和日志，
报错文字里万一带了 key 也先换成 <key>。默认不走环境变量里的代理（这台 Mac 的会话代理会让外部请求失败），--proxy 才走。
中转站前面有 Cloudflare，Python 默认 User-Agent 会被拦（403，error code 1010），所以带一个 OpenAI SDK 式的 UA。
中转站的 usage 只给 token，不给钱；花费按 --price（每百万 token 美元：输入,缓存读,输出）估，没给就不算。
"""
import base64, hashlib, json, mimetypes, os, stat, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
WRAP = HERE / "hermes外壳.txt"
BASE_URL = "https://api.laogou.org/v1"
KEY_FILE = Path("~/.config/laogou/key").expanduser()
UA = "OpenAI/Python 2.8.0"
IMG_CACHE = r"C:\Users\Administrator\AppData\Local\hermes\profiles\bot4\cache\images"
DEFAULT_CAPTION = "What do you see in this image?"


def load_key(path=KEY_FILE):
    p = Path(path).expanduser()
    if not p.exists():
        raise SystemExit(f"没有 key 文件 {p}：请用户自己写进去（权限 600），agent 不经手")
    mode = stat.S_IMODE(p.stat().st_mode)
    if mode & 0o077:
        raise SystemExit(f"{p} 的权限是 {oct(mode)}，别人能读；先 chmod 600")
    key = p.read_text(encoding="utf-8").strip()
    if not key or any(c.isspace() for c in key):
        raise SystemExit(f"{p} 里不是一行 key（空的或带空白），请用户重写")
    return key


def wrap_text():
    return WRAP.read_text(encoding="utf-8")


def system_prompt(soul_text, model, now=None):
    """SOUL + Hermes 接在后面的那段，照 bot4 11-29 的系统提示词拼。"""
    now = now or datetime.now(timezone(timedelta(hours=8)))
    started = f"{now.strftime('%A, %B')} {now.day}, {now.year} (中国标准时间, UTC+08:00)"
    tail = wrap_text().replace("{started}", started).replace("{model}", model)
    return soul_text.strip() + tail


def _img_path(data, ext):
    return IMG_CACHE + "\\img_" + hashlib.md5(data).hexdigest()[:12] + ext


def user_content(turn, root, quote_prefix):
    text = turn["text"]
    if turn.get("quote") == "prev":
        text = quote_prefix + text
    imgs = []
    for p in turn["images"]:
        data = (root / p).read_bytes()
        mt = mimetypes.guess_type(p)[0] or "image/png"
        ext = Path(p).suffix.lower() or ".jpg"
        imgs.append((f"data:{mt};base64,{base64.b64encode(data).decode('ascii')}", f"[Image attached at: {_img_path(data, ext)}]"))
    text = (text or "").strip()
    if not imgs:
        return text
    combined = f"{text or DEFAULT_CAPTION}\n\n" + "\n".join(h for _, h in imgs)
    return [{"type": "text", "text": combined}, *[{"type": "image_url", "image_url": {"url": u}} for u, _ in imgs]]


def price_cost(price, u):
    """price = (输入, 缓存读, 输出) 每百万 token 美元。缓存读的部分不再按输入价算。"""
    if not price:
        return None
    pin, pcache, pout = price
    cached = u.get("cached") or 0
    return round(((u["in"] - cached) * pin + cached * pcache + u["out"] * pout) / 1e6, 5)


class Chat:
    def __init__(self, key, base_url=BASE_URL, model="gpt-6.2-sol", effort="xhigh", use_proxy=False, price=None):
        self.key, self.base_url, self.model, self.effort, self.price = key, base_url.rstrip("/"), model, effort, price
        handlers = [] if use_proxy else [urllib.request.ProxyHandler({})]
        self.opener = urllib.request.build_opener(*handlers)

    def red(self, s):
        return str(s).replace(self.key, "<key>") if self.key else str(s)

    def body(self, messages):
        return {"model": self.model, "messages": messages, "reasoning_effort": self.effort,
                "stream": True, "stream_options": {"include_usage": True}}

    def complete(self, messages, raw, errf, deadline, card_marker_seen, read_timeout=600):
        """流式发一轮，返回和 claude 跑法同样字段的 rec（多 cached、first_byte_s）。raw 记原始 SSE 行（没有 key）。"""
        req = urllib.request.Request(self.base_url + "/chat/completions", data=json.dumps(self.body(messages)).encode(),
                                     headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json",
                                              "Accept": "text/event-stream", "User-Agent": UA})
        t0 = time.monotonic()
        acc, text_s, think_s, first_s, finish, usage, rid = "", None, None, None, None, None, None
        reasoning_chars = 0
        try:
            resp = self.opener.open(req, timeout=read_timeout)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace")[:2000]
            except Exception:   # noqa: BLE001
                pass
            now = round(time.monotonic() - t0, 1)
            errf.write(self.red(f"HTTP {e.code} {e.reason} {body}") + "\n")
            return {"text": "", "model_s": now, "text_s": now, "has_card_marker": False, "is_error": True,
                    "api_error": e.code, "error": self.red(f"HTTP {e.code}：{body[:200]}"), "events": {}, "rate_limit": []}
        except Exception as e:   # noqa: BLE001
            now = round(time.monotonic() - t0, 1)
            errf.write(self.red(f"{type(e).__name__}: {e}") + "\n")
            return {"text": "", "model_s": now, "text_s": now, "has_card_marker": False, "is_error": True,
                    "api_error": None, "error": self.red(f"连不上：{type(e).__name__}: {e}")[:300], "events": {}, "rate_limit": []}
        timed_out = False
        try:
            with resp:
                for line in resp:
                    now = time.monotonic() - t0
                    line = line.decode("utf-8", "replace").rstrip("\r\n")
                    if not line:
                        continue
                    raw.write(f"{now:.3f}\t{line}\n")
                    if first_s is None:
                        first_s = now
                    if time.monotonic() > deadline:
                        timed_out = True
                        break
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        r = json.loads(data)
                    except Exception:   # noqa: BLE001
                        continue
                    if r.get("error"):
                        errf.write(self.red(json.dumps(r["error"], ensure_ascii=False)) + "\n")
                        finish = finish or "error"
                    rid = rid or r.get("id")
                    if r.get("usage"):
                        usage = r["usage"]
                    for ch in r.get("choices") or []:
                        d = ch.get("delta") or {}
                        rc = d.get("reasoning_content") or d.get("reasoning") or ""
                        if rc:
                            reasoning_chars += len(rc) if isinstance(rc, str) else 1
                            think_s = think_s if think_s is not None else now
                        if d.get("content"):
                            acc += d["content"]
                            if text_s is None and card_marker_seen(acc):
                                text_s = now
                        if ch.get("finish_reason"):
                            finish = ch["finish_reason"]
        except Exception as e:   # noqa: BLE001
            now = round(time.monotonic() - t0, 1)
            errf.write(self.red(f"读流时断了：{type(e).__name__}: {e}") + "\n")
            return {"text": "", "model_s": now, "text_s": round(text_s, 1) if text_s is not None else now,
                    "has_card_marker": text_s is not None, "is_error": True, "api_error": None,
                    "error": self.red(f"读流时断了：{type(e).__name__}: {e}")[:300], "events": {}, "rate_limit": [],
                    "partial_text": acc}
        now = time.monotonic() - t0
        if timed_out:
            return {"text": "", "model_s": round(now, 1), "text_s": round(text_s, 1) if text_s is not None else round(now, 1),
                    "has_card_marker": text_s is not None, "timed_out": True, "error": "超时（整道题的时限到了）",
                    "events": {}, "rate_limit": [], "partial_text": acc}
        u = usage or {}
        rec = {"text": acc, "model_s": round(now, 1), "text_s": round(text_s if text_s is not None else now, 1),
               "has_card_marker": text_s is not None,
               "thinking_start_s": round(think_s, 1) if think_s is not None else None,
               "first_byte_s": round(first_s, 1) if first_s is not None else None,
               "api_s": round(now, 1),
               "in": u.get("prompt_tokens", 0), "out": u.get("completion_tokens", 0),
               "thinking": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
               "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
               "reasoning_chars_streamed": reasoning_chars, "response_id": rid,
               "is_error": finish == "error" or not acc, "api_error": None, "stop_reason": finish,
               "usage_missing": usage is None, "events": {}, "rate_limit": []}
        rec["cost_usd"] = price_cost(self.price, rec) if usage else None
        if acc and finish is None:   # 连接关了却没有 finish_reason：流在半截断了，回复不完整，按报错算（replay.py 会重跑一次）
            errf.write("流断了：没有 finish_reason\n")
            rec.update(is_error=True, error="流断了：没有 finish_reason，回复不完整", text="", partial_text=acc)
        if not acc:
            rec["error"] = f"没有回复文字（finish_reason={finish}）"
        return rec
