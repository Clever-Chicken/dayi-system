"""A refusal the relay sends as an ordinary answer -> Hermes' own refusal path, so that the next fallback answers.

2026-12-01: the relay answered HTTP 200, finish_reason "stop", in=0 out=0 total=0 tokens, with a notice that the upstream model refused
this conversation. Hermes took it for the answer, sent it to the chat and stored it. Hermes already has a path for refusals
(finish_reason "content_filter": the next fallback answers, the refused turn is not stored), so this only relabels that one response.

All must hold, so that no real answer is relabelled:
- finish reason "stop", no tool calls;
- the reply, apart from whitespace, is exactly the notice (only the time may differ, the same in both places);
- the response reports usage and it adds up to 0 tokens, input included. A model that was made to repeat the notice has used tokens.
Any other wording of the notice goes through as an answer, as it does without this.

Process-wide: one gateway process serves all bots, so the first bot that loads the plugin switches it on for every bot in it; removing
or updating this file takes a gateway restart. Nothing here looks at streaming: where a reply is streamed into the chat as it
arrives (off for QQ, ``streaming.enabled: false``) the notice would be seen before this runs.

How: on load the plugin wraps ``agent.turn_response_check._derive_finish_reason``. Source files are not edited. Any exception in
here keeps Hermes' own finish reason. After ``hermes update``: ``check_compat.py``, then ``test_fallback.py --refusal-only``.
"""
import functools
import logging
import re

logger = logging.getLogger(__name__)
PATCH_FLAG = "_qa_relay_refusal_patched"
AGO = r"(?=[0-9])(?:[0-9]{1,4}d)?(?:[0-9]{1,4}h)?(?:[0-9]{1,4}m)?(?:[0-9]{1,4}s)?"          # seen: 9s, 12s, 2m
NOTICE = re.compile(
    r"The selected model cannot continue this conversation\. Please select a different model, or start a new conversation, or rewind "
    r"the current conversation to an earlier point and try a different approach\."
    r" \[Not sent upstream again: the upstream model refused this same conversation (?P<ago>" + AGO + r") ago\. "
    r"Edit or rewind the conversation, start a new one, or switch models\. "
    r"上游模型刚拒绝过这段对话（(?P=ago)前），本次未再发送上游；请修改或回退对话、新开对话或换用其他模型。\]")


def is_relay_notice(text) -> bool:
    return isinstance(text, str) and NOTICE.fullmatch(" ".join(text.split())) is not None


def used_no_tokens(agent, response) -> bool:
    """The provider reported usage and it is 0 in total (Hermes' own count, the one in its "API call" log line)."""
    from agent.usage_pricing import normalize_usage
    usage = getattr(response, "usage", None)
    return bool(usage) and normalize_usage(usage, provider=agent.provider, api_mode=agent.api_mode).total_tokens == 0


def install() -> bool:
    """Wrap _derive_finish_reason once per process (the gateway loads the plugin once per bot). False: already wrapped."""
    from agent import turn_response_check as mod
    orig = mod._derive_finish_reason
    if getattr(orig, PATCH_FLAG, False):
        return False

    @functools.wraps(orig)
    def derive(agent, response, messages):
        reason = orig(agent, response, messages)
        try:
            if reason == "stop" and used_no_tokens(agent, response):
                got = agent._get_transport().normalize_response(response)
                if not got.tool_calls and is_relay_notice(got.content):
                    logger.warning("qa-relay-refusal: the relay answered with a refusal notice (model=%s), treated as content_filter", getattr(agent, "model", "?"))
                    return "content_filter"
        except Exception as exc:  # never lose an answer because of this check
            logger.warning("qa-relay-refusal: check failed, finish reason kept: %s", type(exc).__name__)
        return reason

    setattr(derive, PATCH_FLAG, True)
    mod._derive_finish_reason = derive
    return True
