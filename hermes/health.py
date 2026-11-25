"""Gateway health after a restart: python health.py <old_pid> [<since 'YYYY-MM-DD HH:MM:SS' local>]
PASS needs: new pid alive and != old, gateway_state running, all 4 qqbot platforms connected,
no Traceback in gateway.log/errors.log after <since>, and a plugin marker line from the gateway's own pid (plugin-state/qq_forward_threads.loaded.jsonl)."""
import json, os, re, sys, time
H = os.path.join(os.environ["LOCALAPPDATA"], "hermes")
old_pid, since = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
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
res["all_connected"] = len(plats) >= 4 and all(v.get("state") == "connected" for v in plats.values())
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
res["tracebacks"] = [l[:200] for l in g + e if "Traceback" in l or "qq-forward-threads: routing failed" in l or "qq-forward-threads: not installed" in l][:5]
marks = []
try:
    for l in open(os.path.join(H, "plugin-state", "qq_forward_threads.loaded.jsonl"), encoding="utf-8"):
        try: marks.append(json.loads(l))
        except Exception: pass
except FileNotFoundError:
    pass
# the gateway process itself must have the patch: a marker line from its pid (startup load or a later reload)
res["plugin_active_in_gateway"] = any(str(m.get("pid")) == pid and (m.get("installed_now") or m.get("already_patched")) for m in marks)
res["plugin_loaded"] = res["plugin_active_in_gateway"]
res["PASS"] = bool(res["pid_changed"] and res["pid_alive"] and res["gateway_state"] == "running" and res["all_connected"] and not res["tracebacks"] and res["plugin_loaded"])
print(json.dumps(res, ensure_ascii=False, indent=1))
