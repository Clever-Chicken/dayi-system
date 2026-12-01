"""QQ merged-forward -> its own conversation (thread), so several forwards are answered in parallel.

Routing, for QQ direct messages only:
- A message starting with [群聊的聊天记录] / [聊天记录] opens a new thread ``fwd-<hash of msg id>``
  and becomes the chat's latest thread.
- A quoted reply (QQ message_type 103, text starts with ``[Quoted message]:``) joins the thread whose
  stored bot reply contains / best matches the quoted text; no match -> the latest thread.
- Any other plain text (e.g. 精简一下) joins the latest thread.
- Slash commands keep the base session key (so /new, /status act on the base session as before).

How: on load the plugin wraps ``BasePlatformAdapter.handle_message`` (the adapter-level entry that
derives the session key and the busy/queue decision) and, on the first QQ event, the QQ adapter
class's ``send`` (to remember which reply belongs to which thread). Source files are not edited.
Any exception inside the plugin falls back to the original, unmodified behaviour.
Separate from the routing: ``relay_refusal.py`` turns the relay's refusal notice into a fallback switch.
Check after ``hermes update``: ``check_compat.py`` and ``test_fallback.py --refusal-only`` (in hermes/ of the repo).
"""
from __future__ import annotations

import difflib
import functools
import hashlib
import json
import logging
import os
import re
import threading
import time

logger = logging.getLogger(__name__)

_FORWARD_PREFIXES = ("[群聊的聊天记录]", "[聊天记录]")
_QUOTE_PREFIX = "[Quoted message]:"
_MATCH_MIN = 0.6
_MAX_THREADS_PER_CHAT = 60
_MAX_REPLIES_PER_THREAD = 6
_MAX_REPLY_CHARS = 3000
_LATEST_TTL = 3 * 24 * 3600  # a follow-up days later starts fresh instead of joining an old forward
_PATCH_FLAG = "_qq_forward_threads_patched"

_lock = threading.Lock()
_state = {"chats": {}}  # chat_key -> {"latest": tid, "latest_ts": t, "threads": {tid: {"ts": t, "replies": [str]}}}
_msg_thread: dict[str, str] = {}  # inbound QQ msg id -> thread id (for reply capture), bounded
_state_path = None


def _home() -> str:
    return os.environ.get("HERMES_HOME") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "hermes")


def _load_state() -> None:
    global _state_path
    _state_path = os.path.join(_home(), "plugin-state", "qq_forward_threads.json")
    try:
        with open(_state_path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("chats"), dict):
            _state["chats"] = data["chats"]
    except FileNotFoundError:
        pass
    except Exception as exc:
        logger.warning("qq-forward-threads: state file unreadable, starting empty: %s", exc)


def _save_state() -> None:
    if not _state_path:
        return
    try:
        os.makedirs(os.path.dirname(_state_path), exist_ok=True)
        tmp = _state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_state, f, ensure_ascii=False)
        os.replace(tmp, _state_path)
    except Exception as exc:
        logger.warning("qq-forward-threads: could not save state: %s", exc)


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _chat_key(source) -> str:
    return f"{getattr(source, 'profile', None) or 'default'}|{source.chat_id}"


def _quoted_text(text: str) -> str:
    body = text[len(_QUOTE_PREFIX):]
    return body.split("\n\n", 1)[0].strip()


def _match_thread(chat: dict, quoted: str):
    q = _norm(quoted)
    if not q or q == "(image)":
        return None
    best, best_score = None, 0.0
    probe = q[:40]
    for tid, th in chat.get("threads", {}).items():
        for r in th.get("replies", []):
            rn = _norm(r)
            if probe and probe in rn:
                score = 1.0
            else:
                score = difflib.SequenceMatcher(None, q, rn[: int(len(q) * 1.3) + 20]).ratio()
            if score > best_score:
                best, best_score = tid, score
    return best if best_score >= _MATCH_MIN else None


def route(source, text: str, msg_id: str, now: float | None = None):
    """Return the thread id for this inbound QQ DM, or None to keep the base session key."""
    now = now or time.time()
    text = text or ""
    stripped = text.lstrip()
    if stripped.startswith("/"):
        return None
    key = _chat_key(source)
    with _lock:
        chat = _state["chats"].setdefault(key, {"latest": None, "latest_ts": 0, "threads": {}})
        if stripped.startswith(_FORWARD_PREFIXES):
            tid = "fwd-" + hashlib.sha1(str(msg_id or now).encode()).hexdigest()[:10]
            chat["threads"][tid] = {"ts": now, "replies": []}
            chat["latest"], chat["latest_ts"] = tid, now
            if len(chat["threads"]) > _MAX_THREADS_PER_CHAT:
                for old in sorted(chat["threads"], key=lambda t: chat["threads"][t]["ts"])[: -_MAX_THREADS_PER_CHAT]:
                    chat["threads"].pop(old, None)
            reason = "forward"
        elif stripped.startswith(_QUOTE_PREFIX):
            tid = _match_thread(chat, _quoted_text(stripped))
            reason = "quote-match" if tid else "quote-latest"
            if not tid and chat.get("latest") and now - chat.get("latest_ts", 0) < _LATEST_TTL:
                tid = chat["latest"]
        else:
            tid = chat.get("latest") if now - chat.get("latest_ts", 0) < _LATEST_TTL else None
            reason = "follow-up"
        if tid and tid not in chat["threads"]:
            tid = None
        if tid:
            chat["threads"][tid]["ts"] = now
            if msg_id:
                _msg_thread[str(msg_id)] = f"{key}#{tid}"
                if len(_msg_thread) > 500:
                    for k in list(_msg_thread)[:100]:
                        _msg_thread.pop(k, None)
        _save_state()
    logger.info("qq-forward-threads: %s msg=%s -> %s", reason, msg_id, tid or "base")
    return tid


def remember_reply(reply_to, content: str) -> None:
    ref = _msg_thread.get(str(reply_to)) if reply_to else None
    if not ref or not content:
        return
    key, tid = ref.split("#", 1)
    with _lock:
        th = _state["chats"].get(key, {}).get("threads", {}).get(tid)
        if th is None:
            return
        th["replies"] = (th["replies"] + [content[:_MAX_REPLY_CHARS]])[-_MAX_REPLIES_PER_THREAD:]
        _save_state()


def _is_qq_dm(adapter, event) -> bool:
    src = getattr(event, "source", None)
    plat = getattr(getattr(src, "platform", None), "value", "")
    return plat == "qqbot" and getattr(src, "chat_type", None) == "dm" and not getattr(src, "thread_id", None)


def _wrap_send(cls) -> None:
    if getattr(cls.send, _PATCH_FLAG, False):
        return
    orig_send = cls.send

    @functools.wraps(orig_send)
    async def send(self, chat_id, content, reply_to=None, metadata=None, *args, **kwargs):
        try:
            remember_reply(reply_to, content)
        except Exception as exc:
            logger.warning("qq-forward-threads: reply capture failed: %s", exc)
        return await orig_send(self, chat_id, content, reply_to, metadata, *args, **kwargs)

    setattr(send, _PATCH_FLAG, True)
    cls.send = send


def install() -> bool:
    from gateway.platforms.base import BasePlatformAdapter
    from gateway.session_identity import replace_source

    if getattr(BasePlatformAdapter.handle_message, _PATCH_FLAG, False):
        return False
    orig = BasePlatformAdapter.handle_message

    @functools.wraps(orig)
    async def handle_message(self, event):
        try:
            if _is_qq_dm(self, event):
                _wrap_send(type(self))
                tid = route(event.source, getattr(event, "text", ""), getattr(event, "message_id", None))
                if tid:
                    event.source = replace_source(event.source, thread_id=tid)
        except Exception as exc:  # any plugin failure: original behaviour
            logger.warning("qq-forward-threads: routing failed, using base session: %s", exc, exc_info=True)
        return await orig(self, event)

    setattr(handle_message, _PATCH_FLAG, True)
    handle_message.__qq_forward_threads_orig__ = orig
    BasePlatformAdapter.handle_message = handle_message
    return True


def _marker(**info) -> None:
    """Append one line per load to plugin-state/qq_forward_threads.loaded.jsonl (pid makes it checkable)."""
    try:
        path = os.path.join(_home(), "plugin-state", "qq_forward_threads.loaded.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"pid": os.getpid(), "time": time.strftime("%Y-%m-%d %H:%M:%S"), **info}) + "\n")
    except Exception:
        pass


def register(ctx):
    try:
        _load_state()
        from gateway.platforms.base import BasePlatformAdapter
        pre = bool(getattr(BasePlatformAdapter.handle_message, _PATCH_FLAG, False))
        installed = install()
        _marker(already_patched=pre, installed_now=installed)
        if installed:
            logger.info("qq-forward-threads: loaded (forward -> own thread)")
    except Exception as exc:
        _marker(error=str(exc))
        logger.warning("qq-forward-threads: not installed, QQ keeps one session per chat: %s", exc, exc_info=True)
    try:  # separate from the routing above: one failing must not take the other down
        from . import relay_refusal
        installed = relay_refusal.install()
        _marker(relay_refusal="installed" if installed else "already")
        if installed:
            logger.info("qa-relay-refusal: loaded")
    except Exception as exc:
        logger.warning("qa-relay-refusal: not installed: %s", exc, exc_info=True)
