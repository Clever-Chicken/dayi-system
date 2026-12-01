"""Offline test of set_fallback.py, make_bot5.py and watch_offline.py in throw-away folders (no network,
no real config). Needs Hermes' python for the YAML reader: python test_set_fallback.py <hermes-agent dir>"""
import os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, sys.argv[1]]
AGENT = sys.argv[1]
import hermes_bootstrap  # noqa: F401
import hermes_yaml as yaml
import set_fallback as S
from fallback_plan import CHAINS, KEY_ENV
bad = []
def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok: bad.append(name)

CFG = '''# comment
model:
  # Both work
  default: "gpt-6.2-sol"

  provider: "custom"
  base_url: "https://api.laogou.org/v1"
# =====
  key_env: LAOGOU_KIRO_API_KEY
  supports_vision: true
agent:
  # max turns
  max_turns: 500
  # api_max_retries: 3
  reasoning_effort: "xhigh"
#   # fallback_providers: [...]
display:
  suppress_warning_notifications: false
  busy_input_mode: queue
platforms:
  qqbot:
    enabled: true
    extra:
      dm_policy: allowlist
      allow_from:
        - "ABC"
'''
for nl in ("\n", "\r\n"):
    for bot in CHAINS:
        src = CFG.replace("\n", nl)
        out = S.edit(src, bot)
        d = yaml.safe_load(out)
        check(f"{bot} {nl!r}: model, key_env, retries, chain", d["model"]["key_env"] == KEY_ENV[CHAINS[bot][0]] and d["agent"]["api_max_retries"] == 2
              and [e["key_env"] for e in d["fallback_providers"]] == [KEY_ENV[k] for k in CHAINS[bot][1:]])
        check(f"{bot} {nl!r}: notice muted only for bot4", d["display"]["suppress_warning_notifications"] is (bot == "bot4"))
        check(f"{bot} {nl!r}: line endings kept, comments kept, second apply is a no-op", ("\r\n" in out) == (nl == "\r\n") and "# api_max_retries: 3" in out
              and S.edit(out, bot) == out)
def refused(name, text):
    try: S.edit(text, "bot4"); check(f"refuses {name}", False)
    except SystemExit as e: check(f"refuses {name}", True, str(e)[:70])
refused("a config with its own fallback_providers", CFG + "fallback_providers: []\n")
refused("another base_url", CFG.replace("api.laogou.org", "example.org"))
refused("two model blocks", CFG + "model:\n  default: x\n")
refused("a block without its end mark", S.edit(CFG, "bot4").replace(S.END, "# x"))
refused("no key_env line", CFG.replace("  key_env: LAOGOU_KIRO_API_KEY\n", ""))
mixed = CFG.replace("\n", "\r\n", 14)
out = S.edit(mixed, "bot4")
kept = [l for l in mixed.split("\n") if l.rstrip("\r") and not any(k in l for k in ("default:", "key_env", "suppress_warning"))]
check("mixed line endings: every untouched line keeps its own", all(l in out.split("\n") for l in kept) and S.edit(out, "bot4") == out)
check("no newline at the end of the file", yaml.safe_load(S.edit(CFG.rstrip("\n"), "bot4")) == yaml.safe_load(S.edit(CFG, "bot4")))
check("blank lines at the end", yaml.safe_load(S.edit(CFG + "\n\n\n", "bot4")) == yaml.safe_load(S.edit(CFG, "bot4")))

def mark(d):
    """What set_key.ps1 leaves behind."""
    env = os.path.join(d, ".env")
    if not os.path.exists(env): open(env, "w").write("A=1\n")
    st = os.stat(env)
    open(os.path.join(d, ".qa-keys"), "w", encoding="utf-8-sig").write(f"env {st.st_size} {int(st.st_mtime)}\n" + "\n".join(KEY_ENV.values()))

with tempfile.TemporaryDirectory() as home:
    def put(p, text):
        f = os.path.join(home, "config.yaml") if p == "default" else os.path.join(home, "profiles", p, "config.yaml")
        os.makedirs(os.path.dirname(f), exist_ok=True); open(f, "wb").write(text.encode()); return f
    files = {p: put(p, CFG.replace("\n", "\r\n")) for p in ("default", "bot2", "bot3", "bot4")}
    before = {p: open(f, "rb").read() for p, f in files.items()}
    run = lambda *a: subprocess.run([sys.executable, os.path.join(HERE, "set_fallback.py"), *a, "--home", home, "--agent", AGENT], capture_output=True, text=True, encoding="utf-8", errors="replace")
    r = run("plan"); check("plan writes nothing", r.returncode == 0 and all(open(f, "rb").read() == before[p] for p, f in files.items()), r.stderr[-200:])
    check("plan lists the 4 existing bots, not bot5", "===== bot4" in r.stdout and "bot5" not in r.stdout)
    r = run("apply", "--stamp", "t0"); check("apply refused before the keys are set", r.returncode != 0 and "not set yet" in r.stderr and all(open(f, "rb").read() == before[p] for p, f in files.items())
                                             and not os.path.exists(os.path.join(home, "backups")), r.stderr[-120:])
    for f in files.values(): mark(os.path.dirname(f))
    open(os.path.join(os.path.dirname(files["bot2"]), ".env"), "a").write("# edited\n")
    r = run("apply", "--stamp", "t0"); check("apply refused when a .env is not the one the keys were written to", r.returncode != 0 and "bot2: LAOGOU" in r.stderr and "bot3" not in r.stderr, r.stderr[-160:])
    mark(os.path.dirname(files["bot2"]))
    r = run("apply", "--stamp", "t1"); check("apply", r.returncode == 0 and all(open(f, "rb").read() != before[p] for p, f in files.items()), r.stderr[-200:])
    r = run("apply", "--stamp", "t1"); check("same stamp refused", r.returncode != 0)
    r = run("rollback", "--stamp", "t1"); check("rollback is byte-identical", r.returncode == 0 and all(open(f, "rb").read() == before[p] for p, f in files.items()), r.stderr[-200:])
    run("apply", "--stamp", "t2"); open(files["bot3"], "ab").write(b"# touched\r\n")
    after = {p: open(f, "rb").read() for p, f in files.items()}
    r = run("rollback", "--stamp", "t2"); check("rollback refuses a config edited after apply, touches none", r.returncode != 0 and all(open(f, "rb").read() == after[p] for p, f in files.items()))
    r = run("rollback", "--stamp", "t2", "--force"); check("rollback --force", r.returncode == 0 and open(files["bot3"], "rb").read() == before["bot3"])
    put("bot2", CFG.replace("gpt-6.2-sol", "x").replace("custom", "other"))
    keep = {p: open(f, "rb").read() for p, f in files.items()}
    r = run("apply", "--stamp", "t3"); check("one bad bot stops all of them", r.returncode != 0 and all(open(f, "rb").read() == keep[p] for p, f in files.items()) and not os.path.exists(os.path.join(home, "backups", "fallback-t3")))

# ---- make_bot5
import make_bot5 as M
with tempfile.TemporaryDirectory() as home:
    src = os.path.join(home, "profiles", "bot2")
    for rel, text in {"config.yaml": CFG.replace("\n", "\r\n"), "SOUL.md": "soul", "profile.yaml": "description: QQ 2\n", ".env": "SECRET=1", "state.db": "db", "memories/m.md": "mem",
                      ".qa-keys": "X", "plugins/qq-forward-threads/__init__.py": "x", "skills/s/SKILL.md": "s", "sessions/a": "a", "pairing/p.json": "p", "auth.lock": ""}.items():
        f = os.path.join(src, rel); os.makedirs(os.path.dirname(f), exist_ok=True); open(f, "wb").write(text.encode())
    run = lambda *a: subprocess.run([sys.executable, os.path.join(HERE, "make_bot5.py"), *a, "--home", home, "--agent", AGENT], capture_output=True, text=True, encoding="utf-8", errors="replace")
    r = run("stage"); st = os.path.join(home, "profiles", ".staging-bot5")
    have = sorted(os.path.relpath(os.path.join(d, f), st).replace(os.sep, "/") for d, _, fs in os.walk(st) for f in fs)
    check("stage copies config, SOUL, plugins, skills only", r.returncode == 0 and have == [".staged", "SOUL.md", "config.yaml", "plugins/qq-forward-threads/__init__.py", "profile.yaml", "skills/s/SKILL.md"], str(have) + r.stderr[-200:])
    d = yaml.safe_load(open(os.path.join(st, "config.yaml"), encoding="utf-8"))
    check("staged config: bot5's chain, nobody else's allowlist, pairing until the user's id is known", d["model"]["key_env"] == KEY_ENV["gpt2"]
          and d["platforms"]["qqbot"]["extra"]["allow_from"] == [] and d["platforms"]["qqbot"]["extra"]["dm_policy"] == "pairing" and [e["key_env"] for e in d["fallback_providers"]] == [KEY_ENV["opus"], KEY_ENV["gpt1"]])
    r = run("publish"); check("publish refused without .env", r.returncode != 0 and not os.path.exists(os.path.join(home, "profiles", "bot5")))
    open(os.path.join(st, ".env"), "w").write("QQ_APP_ID=1\n")
    open(os.path.join(st, ".qa-keys"), "w").write("env 1 1\n" + "\n".join(KEY_ENV.values()))
    r = run("publish"); check("publish refused before the keys are set", r.returncode != 0 and "not set yet" in r.stderr)
    mark(st)
    os.remove(os.path.join(st, ".staged")); r = run("publish"); check("publish refused when staging was cut short", r.returncode != 0 and "not complete" in r.stderr)
    open(os.path.join(st, ".staged"), "w").close()
    r = run("publish"); p5 = os.path.join(home, "profiles", "bot5")
    check("publish renames", r.returncode == 0 and os.path.exists(os.path.join(p5, ".env")) and not os.path.exists(st), r.stderr[-200:])
    r = run("allow", "0123456789ABCDEF0123456789ABCDEF"); d = yaml.safe_load(open(os.path.join(p5, "config.yaml"), encoding="utf-8"))
    check("allow: allowlist with only the user's id", r.returncode == 0 and d["platforms"]["qqbot"]["extra"] == {"dm_policy": "allowlist", "allow_from": ["0123456789ABCDEF0123456789ABCDEF"]}, r.stderr[-200:])
    r = run("allow", "bad id"); check("allow refuses a malformed id", r.returncode != 0)
    r = run("stage"); check("stage refused when bot5 exists", r.returncode != 0)
    check("allow kept a backup of the config", any(d.startswith("bot5-allow-") for d in os.listdir(os.path.join(home, "backups"))))
    r = run("remove", "--stamp", "x"); gone = os.path.join(home, "profiles", ".removed-bot5-x")
    check("remove renames, the keys never leave the folder", r.returncode == 0 and not os.path.exists(p5) and os.path.exists(os.path.join(gone, ".env")) and not any(".env" in fs for _, _, fs in os.walk(os.path.join(home, "backups"))), r.stderr[-200:])
    check("the staging mark is gone from the live folder", not os.path.exists(os.path.join(gone, ".staged")))
    plain = open(os.path.join(src, "config.yaml"), encoding="utf-8").read()
    open(os.path.join(src, "config.yaml"), "w", encoding="utf-8").write(plain.replace("    enabled: true", "    enabled: true\n    home_channel: x")); r = run("stage")
    check("stage refuses unknown settings next to extra", r.returncode != 0 and "home_channel" in r.stderr, r.stderr[-120:])
    open(os.path.join(src, "config.yaml"), "w", encoding="utf-8").write(plain)
    put2 = open(os.path.join(src, "config.yaml"), encoding="utf-8").read().replace("dm_policy: allowlist", "dm_policy: allowlist\n      app_id: \"1\"")
    open(os.path.join(src, "config.yaml"), "w", encoding="utf-8").write(put2); r = run("stage")
    check("stage refuses unknown platform settings in bot2", r.returncode != 0 and "app_id" in r.stderr and not os.path.exists(st), r.stderr[-120:])

# ---- watch_offline
import watch_offline as W
good = {"pid": 1, "gateway_state": "running", "pid_alive": True, "platforms": {p: "connected" for p in ("qqbot", "bot2:qqbot", "bot3:qqbot", "bot4:qqbot", "bot5:qqbot")}}
check("watch: all five connected is fine, any one of them missing is reported by name", W.judge(good) == "" and all(
    W.judge({**good, "platforms": {k: v for k, v in good["platforms"].items() if k != ("qqbot" if b == "default" else f"{b}:qqbot")}}) == f"没连上：{b}" for b in ("default", "bot2", "bot3", "bot4", "bot5")))
check("watch: one bot down, dead pid, stopped, a bot missing from the state are reported by name", W.judge({**good, "platforms": {k: v for k, v in good["platforms"].items() if k != "bot4:qqbot"}}) == "没连上：bot4" and all(W.judge(x) for x in (
    {**good, "platforms": {**good["platforms"], "bot3:qqbot": "retrying"}}, {**good, "pid_alive": False}, {**good, "gateway_state": "stopped"}, {**good, "platforms": None}, None, [])))
def play(seq, gap=600):
    """seq: one entry per run, '' = fine, None = the Mac itself has no network, else the problem. Returns what is notified each time."""
    st, out = {}, []
    for n, p in enumerate(seq):
        st, note = W.step(st, p, now=1e9 + n * gap); out.append(bool(note) and note[0])
    return out
check("watch: two misses hours apart are not in a row", play(["x", "x", "x"], gap=6 * 3600) == [False, False, False])
check("watch: a damaged state file does not crash", W.step({"misses": "a", "told": 3, "since": None, "last": "z"}, "x")[0]["misses"] == 1)
check("watch: one miss is silent, the second in a row notifies, then quiet until it is back", play(["", "x", "", "x", "x", "x", "", ""]) == [False, False, False, False, "down", False, "up", False], str(play(["", "x", "", "x", "x", "x", "", ""])))
check("watch: the Mac being offline neither counts nor resets", play(["x", None, "x", None, ""]) == [False, False, "down", False, "up"])
print("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")
sys.exit(bool(bad))
