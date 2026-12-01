"""Mac side: notice when the bots on the desktop are offline (decision 161). Every 10 minutes one read-only look over ssh; two misses in a
row pop up one macOS notification, one more when they are back. Standard library only.

  python3 -I hermes/watch_offline.py              one look (what the LaunchAgent runs)
  python3 -I hermes/watch_offline.py --print      one look, print it, no notification, no state
  python3 -I hermes/watch_offline.py --test       pop up a test notification
  python3 -I hermes/watch_offline.py --install    write and load ~/Library/LaunchAgents/com.dayi.hermes-watch.plist (ask the user first)
  python3 -I hermes/watch_offline.py --uninstall

It reads gateway_state.json and whether that pid is alive, nothing else; no keys, no chats. If the Mac itself has no network the look is
skipped (neither counted nor reset). The copy that runs is ~/Library/Application Support/hermes-watch/watch_offline.py, because launchd
may not read ~/Documents without a privacy prompt."""
import json, os, plistlib, shutil, socket, subprocess, sys, time
LABEL = "com.dayi.hermes-watch"
DIR = os.path.expanduser("~/Library/Application Support/hermes-watch")
STATE = os.path.join(DIR, "state.json")
PLIST = os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")
LOG = os.path.expanduser("~/Library/Logs/hermes-watch.log")
HOST, EVERY, MISSES = "win", 600, 2
BOTS = ("default", "bot2", "bot3", "bot4")      # must be connected; add "bot5" once it is live, then --install again
STALE = 3 * EVERY              # a miss older than this does not count as "in a row" (the Mac slept in between)
PS = ("$s = Get-Content -Raw -Encoding UTF8 \"$env:LOCALAPPDATA\\hermes\\gateway_state.json\" | ConvertFrom-Json; "
      "$p = @{}; foreach ($x in $s.platforms.PSObject.Properties) { $p[$x.Name] = $x.Value.state }; "
      "@{ pid = $s.pid; gateway_state = $s.gateway_state; pid_alive = [bool](Get-Process -Id $s.pid -ErrorAction SilentlyContinue); platforms = $p } | ConvertTo-Json -Compress")


def look():
    """(state dict or None, why not)"""
    try:
        r = subprocess.run(["/usr/bin/ssh", "-o", "BatchMode=yes", "-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "ClearAllForwardings=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2", HOST, PS],
                           capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, "ssh 超时"
    if r.returncode:
        return None, "连不上台式机"
    try:
        line = next(l for l in reversed(r.stdout.splitlines()) if l.strip().startswith("{"))
        return json.loads(line), ""
    except (StopIteration, ValueError):
        return None, "读不到 gateway 状态"


def judge(st):
    """'' when everything is connected, else what is wrong."""
    if not isinstance(st, dict):
        return "读不到 gateway 状态"
    if st.get("gateway_state") != "running" or not st.get("pid_alive"):
        return "gateway 没在跑"
    plats = st.get("platforms") if isinstance(st.get("platforms"), dict) else {}
    down = [b for b in BOTS if plats.get("qqbot" if b == "default" else f"{b}:qqbot") != "connected"]
    return "没连上：" + "、".join(down) if down else ""


def step(state, problem, now=None):
    """(new state, None or ('down'|'up', text)). problem: '' fine, None look skipped, else what is wrong."""
    now = time.time() if now is None else now
    s = {"misses": 0, "told": False, "since": "", "last": 0.0}
    s.update({k: v for k, v in state.items() if k in s and isinstance(v, (int, float) if k in ("misses", "last") else type(s[k]))})
    if problem is None:
        return s, None
    if problem:
        if not s["told"] and now - s["last"] > STALE:
            s["misses"], s["since"] = 0, ""
        s["misses"], s["last"] = int(s["misses"]) + 1, now
        s["since"] = s["since"] or time.strftime("%m-%d %H:%M", time.localtime(now))
        if s["misses"] >= MISSES and not s["told"]:
            s["told"] = True
            return s, ("down", f"{problem}（{s['since']} 起）")
        return s, None
    note = ("up", "机器人都连上了") if s["told"] else None
    return {"misses": 0, "told": False, "since": "", "last": 0.0}, note


def mac_online():
    for host, port in (("223.5.5.5", 53), ("1.1.1.1", 53), ("www.apple.com", 443)):
        try:
            socket.create_connection((host, port), timeout=4).close()
            return True
        except OSError:
            continue
    return False


def notify(title, text):
    """True when macOS took it."""
    quote = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    try:
        r = subprocess.run(["/usr/bin/osascript", "-e", f"display notification {quote(text)} with title {quote(title)} sound name \"Basso\""], timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def main(argv):
    if "--test" in argv:
        notify("答疑机器人", "这是一条测试提醒"); return
    if "--install" in argv:
        os.makedirs(DIR, exist_ok=True)
        dst = os.path.join(DIR, "watch_offline.py")
        shutil.copyfile(os.path.abspath(__file__), dst)
        with open(PLIST, "wb") as fh:
            plistlib.dump({"Label": LABEL, "ProgramArguments": ["/usr/bin/python3", "-I", dst], "StartInterval": EVERY, "RunAtLoad": True,
                           "StandardOutPath": LOG, "StandardErrorPath": LOG}, fh)
        subprocess.run(["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
        for _ in range(5):                   # right after bootout launchd may still be busy
            r = subprocess.run(["/bin/launchctl", "bootstrap", f"gui/{os.getuid()}", PLIST], capture_output=True, text=True)
            if r.returncode == 0:
                break
            time.sleep(1)
        print("装好了" if r.returncode == 0 else f"launchctl 报错：{r.stderr.strip()}"); return
    if "--uninstall" in argv:
        subprocess.run(["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
        for f in (PLIST, STATE, os.path.join(DIR, "watch_offline.py")):
            if os.path.exists(f): os.remove(f)
        print("已撤掉"); return
    st, why = look()
    problem = why or judge(st)
    if problem and st is None and not mac_online():
        problem = None
    if "--print" in argv:
        print(json.dumps({"state": st, "problem": problem}, ensure_ascii=False)); return
    try:
        old = json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    new, note = step(old if isinstance(old, dict) else {}, problem)
    if note and not notify("答疑机器人" + ("掉线" if note[0] == "down" else "恢复"), note[1]):
        new["told"] = not new["told"]        # it was not shown: try again next time
    os.makedirs(DIR, exist_ok=True)
    with open(STATE + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(new, fh, ensure_ascii=False)
    os.replace(STATE + ".tmp", STATE)
    if problem != "" or note:
        print(time.strftime("%Y-%m-%d %H:%M:%S"), "跳过（Mac 没网）" if problem is None else problem or "恢复", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
