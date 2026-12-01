"""Who uses which key, in which order (decision 158). Single source for the config writer, the offline test and the live hop test.
Only the NAMES of the .env variables are here. The keys are in the user's own files on the Mac (~/.config/laogou/opus, gpt1, gpt2) and get
into the bots' .env with switch-gpt/push_keys.py, which the user runs. gpt2 is the last-resort GPT key (GPT 兜底); its variable is called
LAOGOU_GPTBK_API_KEY because the .env files already have an old LAOGOU_GPT2_API_KEY."""
BASE_URL = "https://api.laogou.org/v1"
OPUS, GPT = "claude-opus-5-5", "gpt-6.2-sol"
KEY_ENV = {"opus": "LAOGOU_OPUS_API_KEY", "gpt1": "LAOGOU_GPT1_API_KEY", "gpt2": "LAOGOU_GPTBK_API_KEY"}
MODEL = {"opus": OPUS, "gpt1": GPT, "gpt2": GPT}
# Two hops that differ only in the key must never be neighbours: Hermes drops the second one (same endpoint + model).
CHAINS = {
    "default": ["opus", "gpt2"],
    "bot2": ["opus", "gpt2"],
    "bot3": ["gpt1", "opus", "gpt2"],
    "bot4": ["gpt1", "opus", "gpt2"],
    "bot5": ["gpt2", "opus", "gpt1"],
}
RETRIES = 2                    # agent.api_max_retries (default 3)
MUTE_NOTICE = ("bot4",)        # display.suppress_warning_notifications: true (students see bot4's chat)


def entry(key):
    return {"provider": "custom", "model": MODEL[key], "base_url": BASE_URL, "key_env": KEY_ENV[key]}


def chain_entries(bot):
    return [entry(k) for k in CHAINS[bot]]
