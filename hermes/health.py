"""Gateway health after a restart: python health.py <old_pid> [<since 'YYYY-MM-DD HH:MM:SS' local>] [--no-bot5]
PASS needs: new pid alive and != old, gateway_state running, the qqbot platforms of default, bot2, bot3, bot4 (and bot5, once profiles\\bot5 exists, unless --no-bot5) connected,
no Traceback and no failed plugin load in gateway.log/errors.log after <since>, a plugin marker line from the gateway's own pid (plugin-state/qq_forward_threads.loaded.jsonl),
and, once relay_refusal.py is in the default bot's plugin, its marker too. relay_check_failed counts failed checks of that module; they do not fail PASS."""
import json, os, re, sys, time
H = os.path.join(os.environ["LOCALAPPDATA"], "hermes")
args = [x for x in sys.argv[1:] if x != "--no-bot5"]
old_pid, since = args[0], (args[1] if len(args) > 1 else "")
res = {}
try:
    st = json.load(open(os.path.join(H, "gateway_state.json"), encoding="utf-8"))
except Exception as e:
    st = {}; res["state_error"] = str(e)
pid = str(st.get("pid"))
res["pid"] = pid
res["pid_changed"] = pid != str(old_pid)
import subprocess
alive = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
res["pid_alive"] = pid in alive
res["gateway_state"] = st.get("gateway_state")
plats = st.get("platforms") or {}
res["platforms"] = {k: v.get("state") for k, v in plats.items()}
bots = ["default", "bot2", "bot3", "bot4"]
if os.path.exists(os.path.join(H, "profiles", "bot5", "config.yaml")) and "--no-bot5" not in sys.argv: bots.append("bot5")
want = {"qqbot" if p == "default" else f"{p}:qqbot" for p in bots}
res["missing"] = sorted(k for k in want if (plats.get(k) or {}).get("state") != "connected")
res["all_connected"] = not res["missing"] and all(v.get("state") == "connected" for k, v in plats.items() if k != "bot5:qqbot" or "bot5" in bots)
def tail_after(f):
    try: lines = open(os.path.join(H, "logs", f), encoding="utf-8", errors="replace").read().splitlines()
    except FileNotFoundError: return []
    keep, on = [], not since
    for l in lines:
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", l)
        if m and since: on = m.group(1) >= since
        if on: keep.append(l)
    return keep
g, e = tail_after("gateway.log"), tail_after("errors.log")
res["tracebacks"] = [l[:200] for l in g + e if "Traceback" in l or "qq-forward-threads: routing failed" in l or "qq-forward-threads: not installed" in l or "qa-relay-refusal: not installed" in l][:5]
marks = []
try:
    for l in open(os.path.join(H, "plugin-state", "qq_forward_threads.loaded.jsonl"), encoding="utf-8"):
        try: m = json.loads(l)
        except Exception: continue
        if isinstance(m, dict): marks.append(m)
except FileNotFoundError:
    pass
# the gateway process itself must have the patch: a marker line from its pid (startup load or a later reload)
res["plugin_active_in_gateway"] = any(str(m.get("pid")) == pid and (m.get("installed_now") or m.get("already_patched")) for m in marks)
res["plugin_loaded"] = res["plugin_active_in_gateway"]
res["relay_check_failed"] = sum("qa-relay-refusal: check failed" in l for l in g + e)      # shown only: the answer went out unchanged
res["relay_refusal_active"] = any(str(m.get("pid")) == pid and m.get("relay_refusal") for m in marks)
# needed once a plugin with relay_refusal.py (1.1 and later) is in place; older ones do not write this marker
relay_ok = res["relay_refusal_active"] or not os.path.exists(os.path.join(H, "plugins", "qq-forward-threads", "relay_refusal.py"))
res["PASS"] = bool(res["pid_changed"] and res["pid_alive"] and res["gateway_state"] == "running" and res["all_connected"] and not res["tracebacks"] and res["plugin_loaded"] and relay_ok)
print(json.dumps(res, ensure_ascii=False, indent=1))
