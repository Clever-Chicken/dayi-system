"""Run after every `hermes update` (Hermes' own python, PYTHONPATH=hermes-agent):
  python check_compat.py
then test_fallback.py <hermes-agent dir> --refusal-only (behaviour of relay_refusal.py; here only its shape is checked).
Checks that what qq-forward-threads relies on still has the same shape. Exit 1 = do not restart
with the plugin enabled until it is fixed (or disable it: plugins.enabled in each config.yaml)."""
import inspect, os, sys
agent = os.path.join(os.environ.get("HERMES_HOME") or os.path.join(os.environ["LOCALAPPDATA"], "hermes"), "hermes-agent")
sys.path.insert(0, agent)
import hermes_bootstrap  # noqa: F401  (sets up Hermes' dependency paths)
ok = True
def check(name, cond):
    global ok
    print(("OK   " if cond else "FAIL ") + name); ok = ok and bool(cond)

from gateway.platforms import base as B
from gateway.session import SessionSource, build_session_key
from gateway.session_identity import replace_source
from gateway.config import Platform
hm = B.BasePlatformAdapter.handle_message
hm = getattr(hm, "__qq_forward_threads_orig__", hm)
check("BasePlatformAdapter.handle_message(self, event) is async", inspect.iscoroutinefunction(hm) and list(inspect.signature(hm).parameters) == ["self", "event"])
src_txt = inspect.getsource(hm)
check("handle_message derives the session key from event.source before the busy check",
      "self._event_session_key(event)" in src_txt and "_active_sessions" in src_txt
      and src_txt.index("_event_session_key(event)") < src_txt.index("_handle_message_while_active"))
s = SessionSource(platform=Platform.QQBOT, chat_id="X", chat_type="dm", user_id="X", profile="bot2")
check("qqbot DM key carries thread_id", build_session_key(replace_source(s, thread_id="fwd-1"), profile="bot2") == "agent:bot2:qqbot:dm:X:fwd-1")
check("qqbot DM key without thread unchanged", build_session_key(s, profile="bot2") == "agent:bot2:qqbot:dm:X")
from plugins.platforms.qqbot import adapter as QA
sig = list(inspect.signature(QA.QQAdapter.send).parameters)
check("QQAdapter.send(self, chat_id, content, reply_to, metadata)", sig[:5] == ["self", "chat_id", "content", "reply_to", "metadata"])
ing = inspect.getsource(QA.QQAdapter._ingest)
check("QQ _ingest still builds the event with message_id and dispatches via handle_message", "message_id=msg_id" in ing and "self.handle_message(event)" in ing)
q = inspect.getsource(QA.QQAdapter._process_quoted_context)
check("quoted replies still start with [Quoted message]:", '"[Quoted message]:' in q)
check("reply anchor for qqbot is the triggering message id", "return getattr(event, \"message_id\", None)" in inspect.getsource(B._reply_anchor_for_event))
from agent import turn_response_check as TR, turn_truncation as TT
dfr = TR._derive_finish_reason
dfr = getattr(dfr, "__wrapped__", dfr)
check("_derive_finish_reason(agent, response, messages)", list(inspect.signature(dfr).parameters) == ["agent", "response", "messages"])
check("_derive_finish_reason reads agent._get_transport() and transport.normalize_response(response)", "agent._get_transport()" in inspect.getsource(dfr) and "transport.normalize_response(response)" in inspect.getsource(dfr))
from agent.transports.types import NormalizedResponse
check("a normalized response has .content and .tool_calls", {"content", "tool_calls"} <= set(getattr(NormalizedResponse, "__annotations__", {})))
from hermes_cli import plugins_loader as PL
check("plugins are loaded as packages (from . import relay_refusal)", "submodule_search_locations=[str(plugin_dir)]" in inspect.getsource(PL))
chk = inspect.getsource(TR.check_api_response)
check("check_api_response: the source calls it by name, tests for content_filter and calls handle_content_policy_refusal",
      "finish_reason = _derive_finish_reason(agent, response, messages)" in chk and 'if finish_reason == "content_filter":' in chk and "handle_content_policy_refusal(" in chk)
check("handle_content_policy_refusal: the source calls _try_activate_fallback", "_try_activate_fallback(" in inspect.getsource(TT.handle_content_policy_refusal))
from agent.usage_pricing import normalize_usage
tot = lambda i, o: normalize_usage({"prompt_tokens": i, "completion_tokens": o, "total_tokens": i + o}, provider="custom", api_mode="chat_completions").total_tokens
check("normalize_usage(usage, provider=, api_mode=).total_tokens counts input and output", (tot(0, 0), tot(9, 0), tot(0, 3), tot(9, 3)) == (0, 9, 3, 12))
sys.exit(0 if ok else 1)
