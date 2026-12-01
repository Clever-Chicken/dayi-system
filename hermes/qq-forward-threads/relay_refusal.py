"""A refusal the relay sends as an ordinary answer -> Hermes' own refusal path, so that the next fallback answers.

2026-12-01: the relay answered HTTP 200, finish_reason "stop", 0 output tokens, with an English notice saying that the upstream model
refused this conversation. Hermes took it for the answer, sent it to the chat and stored it. Hermes already has a path for refusals
(finish_reason "content_filter": the next fallback answers, the refused turn is not stored), so this only relabels that one response.

Both must hold, so that no real answer is ever relabelled: the whole reply is the notice (nothing before, between or after it), and the
response reports no output tokens (a student can make a model repeat the sentence, but not make it cost nothing).
Only for replies that are not streamed to the chat as they arrive (QQ: streaming.enabled is false); a streamed notice would be seen.

How: on load the plugin wraps ``agent.turn_response_check._derive_finish_reason``. Source files are not edited. Any exception in
here keeps Hermes' own finish reason. After ``hermes update``: ``check_compat.py``. Behaviour: ``test_fallback.py --refusal-only``.
"""
import functools
import logging
import re

logger = logging.getLogger(__name__)
PATCH_FLAG = "_qa_relay_refusal_patched"
MAX_CHARS = 800
# Fixed words, only the time may vary, so that nobody can smuggle other text (a path, a MEDIA: mark) through as part of the notice.
NOTICE = re.compile(
    r"(?:the selected model cannot continue this conversation\.(?: please select a different model, or start a new conversation, or rewind "
    r"the current conversation to an earlier point and try a different approach\.)?)?"
    r" ?(?:\[not sent upstream again: the upstream model refused this same conversation \d{1,4}[smhd] ago\."
    r"(?: edit or rewind the conversation, start a new one, or switch models\.)?"
    r"(?: [\u4e00-\u9fff\u3000-\u303f\uff00-\uffef0-9smhd ]{0,120})?\])?", re.I)


def is_relay_refusal(text) -> bool:
    if not isinstance(text, str) or len(text) > MAX_CHARS:
        return False
    flat = " ".join(text.replace("﻿", "").replace("​", "").split())
    return bool(flat) and NOTICE.fullmatch(flat) is not None


def costs_nothing(response) -> bool:
    """No output tokens reported. A response without any usage counts as costing nothing: then the text alone decides."""
    usage = getattr(response, "usage", None)
    used = [getattr(usage, name, None) for name in ("completion_tokens", "output_tokens")]
    return not any(isinstance(n, int) and n > 0 for n in used)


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
            if reason == "stop" and costs_nothing(response):
                got = agent._get_transport().normalize_response(response)
                if not got.tool_calls and is_relay_refusal(got.content):
                    logger.warning("qa-relay-refusal: the relay answered with a refusal notice (model=%s), treated as content_filter", agent.model)
                    return "content_filter"
        except Exception as exc:  # never lose an answer because of this check
            logger.warning("qa-relay-refusal: check failed, finish reason kept: %s", type(exc).__name__)
        return reason

    setattr(derive, PATCH_FLAG, True)
    mod._derive_finish_reason = derive
    return True
