"""Read-only snapshot of all 4 Hermes bots + every image their messages reference.

Run on the Windows desktop with Hermes' own python:
  scp hermes_snapshot.py win:%TEMP%  then  python hermes_snapshot.py
Writes %TEMP%\\hermes_snap\\{default,bot2,bot3,bot4}\\state.db (sqlite backup API, source opened ro),
SOUL.md, and images\\<profile>\\<sha-dir>\\<file>; prints a JSON summary. Never touches .env/config.yaml.
"""
import json, os, re, shutil, sqlite3
h = os.path.join(os.environ["LOCALAPPDATA"], "hermes")
out = os.path.join(os.environ["TEMP"], "hermes_snap")
shutil.rmtree(out, ignore_errors=True)
summary = {}
for p in ["default", "bot2", "bot3", "bot4"]:
    base = h if p == "default" else os.path.join(h, "profiles", p)
    d = os.path.join(out, p); os.makedirs(d, exist_ok=True)
    src = sqlite3.connect("file:" + os.path.join(base, "state.db").replace("\\", "/") + "?mode=ro", uri=True)
    dst = sqlite3.connect(os.path.join(d, "state.db")); src.backup(dst); dst.close()
    paths = set()
    for (c,) in src.execute("select content from messages where content like '%Image attached at:%'"):
        paths.update(re.findall(r"\[Image attached at: ([^\]]+)\]", c or ""))
    src.close()
    n = 0
    for ip in paths:
        alt = os.path.join(base, "cache", "images", ip.replace("\\", "/").split("/")[-1])
        if not os.path.exists(ip) and os.path.exists(alt):
            ip_src = alt
        else:
            ip_src = ip
        if os.path.exists(ip_src):
            rel = os.path.join(os.path.basename(os.path.dirname(ip)), os.path.basename(ip))
            t = os.path.join(out, "images", p, rel); os.makedirs(os.path.dirname(t), exist_ok=True)
            shutil.copy2(ip_src, t); n += 1
    fp = os.path.join(base, "SOUL.md")
    if os.path.exists(fp): shutil.copy2(fp, d)
    summary[p] = {"images_ref": len(paths), "images_copied": n}
print(json.dumps(summary))
